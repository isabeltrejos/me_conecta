import hmac
import time
from collections import defaultdict, deque

from fastapi import APIRouter, Header, HTTPException, Request, WebSocket
from pydantic import BaseModel, Field

from core.config import get_settings

router = APIRouter(prefix="/api/auth", tags=["auth"])

# Rate limit simple en memoria para evitar fuerza bruta sobre el PIN (por IP)
_MAX_FAILED_ATTEMPTS = 5
_WINDOW_SECONDS = 60.0
_failed_attempts: dict[str, deque[float]] = defaultdict(deque)


def _prune_attempts(key: str, now: float) -> deque[float]:
    q = _failed_attempts[key]
    while q and (now - q[0]) > _WINDOW_SECONDS:
        q.popleft()
    return q


def reset_pin_rate_limit() -> None:
    """Limpia el estado de intentos fallidos (útil en tests)."""
    _failed_attempts.clear()


class PinVerifyIn(BaseModel):
    pin: str = Field(min_length=1, max_length=64)


def verify_operator_pin_if_required(x_operator_pin: str | None = Header(default=None)) -> None:
    """Dependencia opcional para exigir X-Operator-Pin cuando se active en despliegue."""
    settings = get_settings()
    if not settings.require_operator_pin_header:
        return
    if not x_operator_pin or not hmac.compare_digest(x_operator_pin, settings.operator_pin):
        raise HTTPException(status_code=401, detail="PIN de operador inválido o faltante")


async def verify_ws_pin_if_required(websocket: WebSocket) -> bool:
    """Valida query param ?pin=... o header X-Operator-Pin en WebSockets si está habilitado."""
    settings = get_settings()
    if not settings.require_operator_pin_header:
        return True
    provided = websocket.query_params.get("pin") or websocket.headers.get("x-operator-pin")
    if not provided or not hmac.compare_digest(provided, settings.operator_pin):
        await websocket.close(code=1008, reason="PIN de operador inválido o faltante")
        return False
    return True


@router.post("/verify-pin")
async def verify_pin(body: PinVerifyIn, request: Request) -> dict:
    client_ip = request.client.host if request.client else "unknown"
    now = time.monotonic()
    attempts = _prune_attempts(client_ip, now)
    if len(attempts) >= _MAX_FAILED_ATTEMPTS:
        raise HTTPException(
            status_code=429,
            detail="Demasiados intentos fallidos. Espera un minuto antes de reintentar.",
        )

    expected = get_settings().operator_pin
    ok = hmac.compare_digest(body.pin.strip(), expected)
    if not ok:
        attempts.append(now)
        raise HTTPException(status_code=401, detail="PIN incorrecto")

    attempts.clear()
    return {"ok": True}
