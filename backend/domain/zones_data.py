from dataclasses import dataclass
from typing import Any, Optional
from shapely.geometry import Point, Polygon, shape


@dataclass(frozen=True)
class ZoneDefinition:
    code: str
    name: str
    center_lat: float
    center_lng: float
    coordinates: list[list[float]]  # [lng, lat] GeoJSON ring
    historical_avg_min: float


INITIAL_ZONES: list[ZoneDefinition] = [
    ZoneDefinition(
        code="sabaneta",
        name="Sabaneta",
        center_lat=6.1515,
        center_lng=-75.6166,
        coordinates=[
            [-75.625, 6.135],
            [-75.590, 6.135],
            [-75.590, 6.168],
            [-75.625, 6.168],
            [-75.625, 6.135],
        ],
        historical_avg_min=65.0,
    ),
    ZoneDefinition(
        code="la_estrella",
        name="La Estrella",
        center_lat=6.1577,
        center_lng=-75.6435,
        coordinates=[
            [-75.665, 6.135],
            [-75.625, 6.135],
            [-75.625, 6.168],
            [-75.665, 6.168],
            [-75.665, 6.135],
        ],
        historical_avg_min=72.0,
    ),
    ZoneDefinition(
        code="itagui",
        name="Itagüí",
        center_lat=6.1719,
        center_lng=-75.6114,
        coordinates=[
            [-75.645, 6.168],
            [-75.598, 6.168],
            [-75.598, 6.205],
            [-75.645, 6.205],
            [-75.645, 6.168],
        ],
        historical_avg_min=68.0,
    ),
    ZoneDefinition(
        code="envigado",
        name="Envigado",
        center_lat=6.1759,
        center_lng=-75.5917,
        coordinates=[
            [-75.598, 6.168],
            [-75.550, 6.168],
            [-75.550, 6.192],
            [-75.598, 6.192],
            [-75.598, 6.168],
        ],
        historical_avg_min=70.0,
    ),
    ZoneDefinition(
        code="el_poblado",
        name="El Poblado",
        center_lat=6.2102,
        center_lng=-75.5707,
        coordinates=[
            [-75.588, 6.192],
            [-75.540, 6.192],
            [-75.540, 6.235],
            [-75.588, 6.235],
            [-75.588, 6.192],
        ],
        historical_avg_min=78.0,
    ),
    ZoneDefinition(
        code="laureles",
        name="Laureles",
        center_lat=6.2446,
        center_lng=-75.5952,
        coordinates=[
            [-75.615, 6.225],
            [-75.588, 6.225],
            [-75.588, 6.265],
            [-75.615, 6.265],
            [-75.615, 6.225],
        ],
        historical_avg_min=74.0,
    ),
]

_ZONE_SHAPES: dict[str, Polygon] = {
    z.code: Polygon(z.coordinates) for z in INITIAL_ZONES
}


def classify_zone(lat: float, lng: float) -> Optional[str]:
    """Clasifica (lat, lng) en el código de zona correspondiente usando Shapely."""
    pt = Point(lng, lat)
    for zone_code, poly in _ZONE_SHAPES.items():
        if poly.covers(pt):
            return zone_code
    return None


def zones_as_geojson() -> dict[str, Any]:
    """Retorna FeatureCollection GeoJSON de las zonas iniciales para PostGIS y MapLibre."""
    features = []
    for z in INITIAL_ZONES:
        features.append(
            {
                "type": "Feature",
                "properties": {
                    "code": z.code,
                    "name": z.name,
                    "center_lat": z.center_lat,
                    "center_lng": z.center_lng,
                    "historical_avg_min": z.historical_avg_min,
                },
                "geometry": {
                    "type": "Polygon",
                    "coordinates": [z.coordinates],
                },
            }
        )
    return {"type": "FeatureCollection", "features": features}


def zone_polygon_from_geojson(geojson: dict[str, Any]) -> Polygon:
    """Convierte un objeto GeoJSON Polygon a Shapely Polygon."""
    return shape(geojson)
