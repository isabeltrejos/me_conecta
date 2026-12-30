import asyncio
import re
from dataclasses import dataclass
from typing import Any, Optional
import httpx

from core.config import get_settings
from domain.enums import GeoConfidence
from domain.zones_data import INITIAL_ZONES

COORD_PATTERN = re.compile(r"^\s*(-?\d+(?:\.\d+)?)\s*,\s*(-?\d+(?:\.\d+)?)\s*$")


@dataclass(frozen=True)
class GeocodeResult:
    lat: float
    lng: float
    confidence: GeoConfidence
    source: str  # "direct_coords" | "cache" | "photon" | "zone_fallback"


class GeocodingService:
    """Geocodificación vía API pública de Photon + caché local y respaldo por zona."""

    def __init__(
        self,
        photon_url: str | None = None,
        offline_mode: bool = False,
        repository: Optional[Any] = None,
    ) -> None:
        settings = get_settings()
        self.photon_url = photon_url or settings.photon_url
        self.offline_mode = offline_mode
        self.repository = repository
        self._memory_cache: dict[str, GeocodeResult] = {}

    @staticmethod
    def normalize_query(address_raw: str) -> str:
        return re.sub(r"\s+", " ", address_raw.strip().lower())

    async def geocode(
        self,
        address_raw: str,
        explicit_lat: float | None = None,
        explicit_lng: float | None = None,
        pin_adjusted: bool = False,
    ) -> GeocodeResult:
        if explicit_lat is not None and explicit_lng is not None:
            return GeocodeResult(
                lat=explicit_lat,
                lng=explicit_lng,
                confidence=GeoConfidence.VERIFIED_GPS if pin_adjusted else GeoConfidence.HIGH,
                source="direct_coords",
            )

        coord_match = COORD_PATTERN.match(address_raw)
        if coord_match:
            return GeocodeResult(
                lat=float(coord_match.group(1)),
                lng=float(coord_match.group(2)),
                confidence=GeoConfidence.HIGH,
                source="direct_coords",
            )

        norm = self.normalize_query(address_raw)
        if norm in self._memory_cache:
            return self._memory_cache[norm]

        # Caché persistente en PostgreSQL (geocoding_cache)
        if self.repository is not None:
            cached = await self.repository.get_cached_geocode(norm)
            if cached is not None:
                c_lat, c_lng, _src = cached
                res = GeocodeResult(
                    lat=c_lat,
                    lng=c_lng,
                    confidence=GeoConfidence.MEDIUM,
                    source="cache",
                )
                self._memory_cache[norm] = res
                return res

        if not self.offline_mode:
            try:
                async def _query_photon():
                    async with httpx.AsyncClient(timeout=httpx.Timeout(3.0, connect=0.5)) as client:
                        resp = await client.get(
                            self.photon_url,
                            params={
                                "q": f"{address_raw}, Valle de Aburrá, Antioquia, Colombia",
                                "lat": 6.17,
                                "lon": -75.60,
                                "limit": 1,
                            },
                        )
                        resp.raise_for_status()
                        return resp.json().get("features", [])

                features = await asyncio.wait_for(_query_photon(), timeout=2.0)
                if features:
                    coords = features[0]["geometry"]["coordinates"]
                    res = GeocodeResult(
                        lat=float(coords[1]),
                        lng=float(coords[0]),
                        confidence=GeoConfidence.MEDIUM,
                        source="photon",
                    )
                    self._memory_cache[norm] = res
                    if self.repository is not None:
                        await self.repository.save_cached_geocode(norm, res.lat, res.lng, "photon")
                    return res
            except Exception:
                pass

        # Fallback por coincidencia de nombre de municipio/sector en la dirección
        for z in INITIAL_ZONES:
            if z.name.lower() in norm or z.code.replace("_", " ") in norm:
                res = GeocodeResult(
                    lat=z.center_lat,
                    lng=z.center_lng,
                    confidence=GeoConfidence.MEDIUM,
                    source="zone_fallback",
                )
                self._memory_cache[norm] = res
                return res

        settings = get_settings()
        return GeocodeResult(
            lat=settings.depot_lat,
            lng=settings.depot_lng,
            confidence=GeoConfidence.MEDIUM,
            source="zone_fallback",
        )
