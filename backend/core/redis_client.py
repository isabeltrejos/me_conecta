import asyncio
import json
import time
from typing import Any, Optional
import redis.asyncio as aioredis

from core.config import get_settings


class RedisStateManager:
    """Gestiona estado caliente en Redis, cooldown de reoptimización y fallback local."""

    def __init__(self, redis_url: Optional[str] = None, offline_mode: bool = False) -> None:
        self._url = redis_url or get_settings().redis_url
        self._offline_mode = offline_mode
        self._client: Optional[aioredis.Redis] = None
        self._local_last_reopt: float = 0.0
        self._retry_after: float = 0.0

    async def get_client(self) -> Optional[aioredis.Redis]:
        if self._offline_mode:
            return None
        now = time.monotonic()
        if self._client is None:
            if now < self._retry_after:
                return None
            try:
                client = aioredis.from_url(
                    self._url,
                    decode_responses=True,
                    socket_connect_timeout=0.4,
                    socket_timeout=0.4,
                )
                await asyncio.wait_for(client.ping(), timeout=0.6)
                self._client = client
            except Exception:
                self._client = None
                self._retry_after = now + 15.0
        return self._client

    async def can_reoptimize(self, cooldown_seconds: Optional[int] = None) -> bool:
        """Verifica si ya transcurrió el cooldown entre reoptimizaciones automáticas."""
        cooldown = cooldown_seconds or get_settings().reopt_cooldown_seconds
        client = await self.get_client()
        if client is not None:
            try:
                exists = await client.exists("meconecta:reopt_cooldown")
                return exists == 0
            except Exception:
                pass
        return (time.monotonic() - self._local_last_reopt) >= cooldown

    async def mark_reoptimized(self, cooldown_seconds: Optional[int] = None) -> None:
        """Registra una ejecución de reoptimización e inicia la ventana de cooldown."""
        cooldown = cooldown_seconds or get_settings().reopt_cooldown_seconds
        self._local_last_reopt = time.monotonic()
        client = await self.get_client()
        if client is not None:
            try:
                await client.set("meconecta:reopt_cooldown", "1", ex=cooldown)
            except Exception:
                pass

    async def set_tech_gps(self, tech_id: str, payload: dict[str, Any], ttl_seconds: int = 3600) -> None:
        """Persiste en caliente la última telemetría GPS del técnico en Redis."""
        client = await self.get_client()
        if client is not None:
            try:
                await client.set(
                    f"meconecta:tech:gps:{tech_id}",
                    json.dumps(payload),
                    ex=ttl_seconds,
                )
            except Exception:
                pass

    async def close(self) -> None:
        if self._client is not None:
            await self._client.aclose()
            self._client = None
