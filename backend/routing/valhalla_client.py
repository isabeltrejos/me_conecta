import asyncio
import hashlib
import json
import math
import time
from collections import OrderedDict
from dataclasses import dataclass
from typing import Sequence

import httpx

from core.config import get_settings
from core.redis_client import RedisStateManager
from domain.enums import VehicleType


@dataclass(frozen=True)
class MatrixResult:
    durations_sec: list[list[int]]
    distances_m: list[list[int]]
    source: str  # "valhalla" | "cache" | "fallback_haversine"


def _haversine_m(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    r = 6_371_000.0
    phi1, phi2 = math.radians(lat1), math.radians(lat2)
    d_phi = math.radians(lat2 - lat1)
    d_lam = math.radians(lng2 - lng1)
    a = math.sin(d_phi / 2) ** 2 + math.cos(phi1) * math.cos(phi2) * math.sin(d_lam / 2) ** 2
    return 2 * r * math.atan2(math.sqrt(a), math.sqrt(1 - a))


class RoutingService:
    """Cliente Valhalla (/sources_to_targets) con caché y respaldo geodésico urbano."""

    def __init__(
        self,
        valhalla_url: str | None = None,
        timeout_seconds: float | None = None,
        redis_manager: RedisStateManager | None = None,
        offline_mode: bool = False,
        max_cache_size: int = 128,
    ) -> None:
        settings = get_settings()
        self.valhalla_url = (valhalla_url or settings.valhalla_url).rstrip("/")
        self.timeout_seconds = timeout_seconds or settings.valhalla_timeout_seconds
        self.redis_manager = redis_manager
        self.offline_mode = offline_mode
        self.max_cache_size = max(1, max_cache_size)
        self._local_cache: OrderedDict[str, MatrixResult] = OrderedDict()
        self._retry_after: float = 0.0
        self._health_retry_after: float = 0.0

    @staticmethod
    def costing_for_vehicle(vehicle_type: VehicleType) -> str:
        return "motorcycle" if vehicle_type == VehicleType.MOTO else "auto"

    @staticmethod
    def _cache_key(coords: Sequence[tuple[float, float]], costing: str) -> str:
        rounded = [(round(lat, 5), round(lng, 5)) for lat, lng in coords]
        raw = json.dumps({"costing": costing, "coords": rounded}, separators=(",", ":"))
        digest = hashlib.sha256(raw.encode("utf-8")).hexdigest()[:24]
        return f"meconecta:matrix:{costing}:{digest}"

    async def get_matrix(
        self,
        coords: Sequence[tuple[float, float]],
        vehicle_type: VehicleType = VehicleType.MOTO,
    ) -> MatrixResult:
        """Retorna matriz NxN de tiempos (s) y distancias (m) entre coordenadas."""
        n = len(coords)
        if n == 0:
            return MatrixResult(durations_sec=[], distances_m=[], source="valhalla")
        if n == 1:
            return MatrixResult(durations_sec=[[0]], distances_m=[[0]], source="valhalla")

        costing = self.costing_for_vehicle(vehicle_type)
        key = self._cache_key(coords, costing)

        if key in self._local_cache:
            self._local_cache.move_to_end(key)
            cached = self._local_cache[key]
            return MatrixResult(cached.durations_sec, cached.distances_m, source="cache")

        if self.redis_manager is not None:
            client = await self.redis_manager.get_client()
            if client is not None:
                try:
                    raw = await client.get(key)
                    if raw:
                        data = json.loads(raw)
                        return MatrixResult(
                            durations_sec=data["durations_sec"],
                            distances_m=data["distances_m"],
                            source="cache",
                        )
                except Exception:
                    pass

        now = time.monotonic()
        if self.offline_mode or now < self._retry_after:
            result = self._fallback_matrix(coords, vehicle_type)
        else:
            try:
                result = await asyncio.wait_for(
                    self._fetch_valhalla(coords, costing),
                    timeout=self.timeout_seconds,
                )
            except Exception:
                self._retry_after = now + 15.0
                result = self._fallback_matrix(coords, vehicle_type)

        self._local_cache[key] = result
        self._local_cache.move_to_end(key)
        while len(self._local_cache) > self.max_cache_size:
            self._local_cache.popitem(last=False)
        if self.redis_manager is not None and result.source == "valhalla":
            client = await self.redis_manager.get_client()
            if client is not None:
                try:
                    await client.set(
                        key,
                        json.dumps(
                            {
                                "durations_sec": result.durations_sec,
                                "distances_m": result.distances_m,
                            }
                        ),
                        ex=3600,
                    )
                except Exception:
                    pass
        return result

    async def _fetch_valhalla(
        self, coords: Sequence[tuple[float, float]], costing: str
    ) -> MatrixResult:
        locations = [{"lat": lat, "lon": lng} for lat, lng in coords]
        payload = {
            "sources": locations,
            "targets": locations,
            "costing": costing,
        }
        timeout = httpx.Timeout(self.timeout_seconds, connect=min(1.0, self.timeout_seconds))
        async with httpx.AsyncClient(timeout=timeout) as client:
            resp = await client.post(f"{self.valhalla_url}/sources_to_targets", json=payload)
            resp.raise_for_status()
            body = resp.json()

        n = len(coords)
        durations = [[0] * n for _ in range(n)]
        distances = [[0] * n for _ in range(n)]
        for row_idx, row in enumerate(body.get("sources_to_targets", [])):
            for col_idx, cell in enumerate(row):
                if row_idx == col_idx:
                    continue
                t = cell.get("time")
                d_km = cell.get("distance")
                if t is None or d_km is None:
                    # Fallback puntual si Valhalla no conecta un par aislado
                    dist_m = int(_haversine_m(*coords[row_idx], *coords[col_idx]) * 1.35)
                    speed_mps = 8.5 if costing == "motorcycle" else 6.8
                    durations[row_idx][col_idx] = max(60, int(dist_m / speed_mps))
                    distances[row_idx][col_idx] = dist_m
                else:
                    durations[row_idx][col_idx] = max(1, int(round(float(t))))
                    distances[row_idx][col_idx] = max(1, int(round(float(d_km) * 1000.0)))

        return MatrixResult(durations_sec=durations, distances_m=distances, source="valhalla")

    @staticmethod
    def _fallback_matrix(
        coords: Sequence[tuple[float, float]], vehicle_type: VehicleType
    ) -> MatrixResult:
        """Respaldo determinístico urbano (sinuosidad 1.35x; moto ~30 km/h, camioneta ~24 km/h)."""
        n = len(coords)
        durations = [[0] * n for _ in range(n)]
        distances = [[0] * n for _ in range(n)]
        speed_mps = 8.33 if vehicle_type == VehicleType.MOTO else 6.67

        for i in range(n):
            for j in range(n):
                if i == j:
                    continue
                road_m = int(round(_haversine_m(*coords[i], *coords[j]) * 1.35))
                sec = max(60, int(round(road_m / speed_mps)))
                distances[i][j] = road_m
                durations[i][j] = sec

        return MatrixResult(
            durations_sec=durations,
            distances_m=distances,
            source="fallback_haversine",
        )

    async def health_check(self) -> bool:
        if self.offline_mode or time.monotonic() < self._health_retry_after:
            return False
        try:
            async def _ping() -> bool:
                async with httpx.AsyncClient(timeout=httpx.Timeout(1.0, connect=0.5)) as client:
                    resp = await client.get(f"{self.valhalla_url}/status")
                    return resp.status_code == 200

            return await asyncio.wait_for(_ping(), timeout=1.0)
        except Exception:
            self._health_retry_after = time.monotonic() + 15.0
            return False
