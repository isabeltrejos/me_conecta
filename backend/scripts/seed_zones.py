"""Carga idempotente de las 6 zonas GeoJSON iniciales en PostgreSQL/PostGIS."""

import asyncio
import json

from sqlalchemy import text

from core.database import AsyncSessionLocal
from domain.zones_data import INITIAL_ZONES


async def seed_zones() -> int:
    """Inserta o actualiza los polígonos de cobertura inicial en la tabla `zones`."""
    sql = text(
        """
        INSERT INTO zones (code, name, polygon, center_lat, center_lng, historical_avg_min)
        VALUES (
            :code,
            :name,
            ST_SetSRID(ST_GeomFromGeoJSON(:geojson), 4326),
            :center_lat,
            :center_lng,
            :historical_avg_min
        )
        ON CONFLICT (code) DO UPDATE SET
            name = EXCLUDED.name,
            polygon = EXCLUDED.polygon,
            center_lat = EXCLUDED.center_lat,
            center_lng = EXCLUDED.center_lng,
            historical_avg_min = EXCLUDED.historical_avg_min
        """
    )

    async with AsyncSessionLocal() as session:
        for z in INITIAL_ZONES:
            geojson = json.dumps(
                {"type": "Polygon", "coordinates": [z.coordinates]}
            )
            await session.execute(
                sql,
                {
                    "code": z.code,
                    "name": z.name,
                    "geojson": geojson,
                    "center_lat": z.center_lat,
                    "center_lng": z.center_lng,
                    "historical_avg_min": z.historical_avg_min,
                },
            )
        await session.commit()
    return len(INITIAL_ZONES)


if __name__ == "__main__":
    count = asyncio.run(seed_zones())
    print(f"Zonas sincronizadas en PostGIS: {count}")
