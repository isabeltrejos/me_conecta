import asyncio
import json
import logging
from typing import Any, Optional
from urllib.parse import urlparse

import httpx
from fastapi import WebSocket

from core.config import get_settings
from core.redis_client import RedisStateManager

logger = logging.getLogger(__name__)

REDIS_CHANNEL = "meconecta:realtime"


class RealtimeHub:
    """Gestiona WebSockets nativos de FastAPI con Pub/Sub opcional en Redis."""

    def __init__(self, redis_manager: Optional[RedisStateManager] = None) -> None:
        self._redis_manager = redis_manager
        self._console_clients: set[WebSocket] = set()
        self._tech_clients: dict[str, set[WebSocket]] = {}
        self._listener_task: Optional[asyncio.Task[None]] = None
        self._lock = asyncio.Lock()

    def attach_redis(self, redis_manager: RedisStateManager) -> None:
        self._redis_manager = redis_manager

    async def start_redis_listener(self) -> None:
        """Inicia la suscripción Redis Pub/Sub si Redis está disponible."""
        if self._redis_manager is None or self._listener_task is not None:
            return
        client = await self._redis_manager.get_client()
        if client is None:
            return
        self._listener_task = asyncio.create_task(self._redis_listen_loop())

    async def stop_redis_listener(self) -> None:
        if self._listener_task is not None:
            self._listener_task.cancel()
            try:
                await self._listener_task
            except asyncio.CancelledError:
                pass
            self._listener_task = None

    async def _redis_listen_loop(self) -> None:
        if self._redis_manager is None:
            return
        client = await self._redis_manager.get_client()
        if client is None:
            return
        pubsub = client.pubsub()
        try:
            await pubsub.subscribe(REDIS_CHANNEL)
            async for message in pubsub.listen():
                if message.get("type") != "message":
                    continue
                raw = message.get("data")
                if not isinstance(raw, str):
                    continue
                try:
                    envelope = json.loads(raw)
                except json.JSONDecodeError:
                    continue
                target = envelope.get("target")
                event_msg = envelope.get("message")
                if not isinstance(event_msg, dict):
                    continue
                if target == "console":
                    await self._deliver_console(event_msg)
                elif isinstance(target, str) and target.startswith("tech:"):
                    await self._deliver_tech(target[5:], event_msg)
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            logger.debug("Redis Pub/Sub detenido: %s", exc)
        finally:
            try:
                await pubsub.unsubscribe(REDIS_CHANNEL)
                await pubsub.aclose()
            except Exception:
                pass

    async def connect_console(self, ws: WebSocket) -> None:
        await ws.accept()
        async with self._lock:
            self._console_clients.add(ws)

    async def disconnect_console(self, ws: WebSocket) -> None:
        async with self._lock:
            self._console_clients.discard(ws)

    async def connect_tech(self, tech_id: str, ws: WebSocket) -> None:
        await ws.accept()
        async with self._lock:
            self._tech_clients.setdefault(tech_id, set()).add(ws)

    async def disconnect_tech(self, tech_id: str, ws: WebSocket) -> None:
        async with self._lock:
            bucket = self._tech_clients.get(tech_id)
            if bucket is not None:
                bucket.discard(ws)
                if not bucket:
                    self._tech_clients.pop(tech_id, None)

    async def _deliver_console(self, message: dict[str, Any]) -> None:
        async with self._lock:
            clients = list(self._console_clients)
        stale: list[WebSocket] = []
        for ws in clients:
            try:
                await ws.send_json(message)
            except Exception:
                stale.append(ws)
        if stale:
            async with self._lock:
                for ws in stale:
                    self._console_clients.discard(ws)

    async def _deliver_tech(self, tech_id: str, message: dict[str, Any]) -> None:
        async with self._lock:
            clients = list(self._tech_clients.get(tech_id, set()))
        stale: list[WebSocket] = []
        for ws in clients:
            try:
                await ws.send_json(message)
            except Exception:
                stale.append(ws)
        if stale:
            async with self._lock:
                bucket = self._tech_clients.get(tech_id)
                if bucket is not None:
                    for ws in stale:
                        bucket.discard(ws)
                    if not bucket:
                        self._tech_clients.pop(tech_id, None)

    async def _publish(self, target: str, message: dict[str, Any]) -> None:
        # Si el listener de Redis está activo, publicamos vía Pub/Sub para evitar duplicados.
        if self._listener_task is not None and not self._listener_task.done() and self._redis_manager is not None:
            client = await self._redis_manager.get_client()
            if client is not None:
                try:
                    await client.publish(
                        REDIS_CHANNEL,
                        json.dumps({"target": target, "message": message}),
                    )
                    return
                except Exception:
                    pass
        if target == "console":
            await self._deliver_console(message)
        elif target.startswith("tech:"):
            await self._deliver_tech(target[5:], message)

    async def broadcast_console(self, event_type: str, payload: dict[str, Any]) -> None:
        await self._publish("console", {"type": event_type, "payload": payload})

    async def send_tech(self, tech_id: str, event_type: str, payload: dict[str, Any]) -> None:
        await self._publish(f"tech:{tech_id}", {"type": event_type, "payload": payload})

    def has_console_clients(self) -> bool:
        return bool(self._console_clients)


realtime_hub = RealtimeHub()


async def send_webhook_notification(payload: dict[str, Any]) -> str:
    """
    Envía notificación opcional a NOTIFICATION_WEBHOOK_URL.
    Retorna "simulated" si no hay webhook configurado, o "sent" / "failed".
    """
    url = get_settings().notification_webhook_url.strip()
    if not url:
        return "simulated"
    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        logger.warning("URL de webhook inválida ignorada: esquema no permitido")
        return "failed"
    try:
        timeout = httpx.Timeout(3.0, connect=1.0)
        async with httpx.AsyncClient(timeout=timeout) as client:
            resp = await client.post(url, json=payload)
            return "sent" if 200 <= resp.status_code < 300 else "failed"
    except Exception as exc:
        logger.warning("Fallo enviando webhook de notificación: %s", exc)
        return "failed"
