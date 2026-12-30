from shapely.geometry import Polygon

from domain.enums import OrderType, Priority, PropertyType
from domain.rules import estimate_duration_fallback, parse_hints, resolve_default_priority
from domain.zones_data import INITIAL_ZONES, classify_zone, zones_as_geojson


def test_six_valhalla_aburra_zones_non_overlapping_and_classify():
    assert len(INITIAL_ZONES) == 6
    polys = {z.code: Polygon(z.coordinates) for z in INITIAL_ZONES}

    # Verificar que no haya solapamientos interiores entre polígonos
    codes = list(polys.keys())
    for i in range(len(codes)):
        for j in range(i + 1, len(codes)):
            assert not polys[codes[i]].overlaps(polys[codes[j]])
            assert not polys[codes[i]].contains(polys[codes[j]])

    # Centros conocidos de cada sector
    assert classify_zone(6.1515, -75.6166) == "sabaneta"
    assert classify_zone(6.1577, -75.6435) == "la_estrella"
    assert classify_zone(6.1719, -75.6114) == "itagui"
    assert classify_zone(6.1759, -75.5917) == "envigado"
    assert classify_zone(6.2102, -75.5707) == "el_poblado"
    assert classify_zone(6.2446, -75.5952) == "laureles"
    assert classify_zone(4.7110, -74.0721) is None  # Bogotá fuera de cobertura

    fc = zones_as_geojson()
    assert fc["type"] == "FeatureCollection"
    assert len(fc["features"]) == 6


def test_hint_parser_and_priority_and_duration():
    hints = parse_hints("Apartamento en 3er piso, sin ducto interno, acceso por techo")
    assert hints.suggests_heights is True
    assert "techo" in hints.matched_hints
    assert "sin ducto" in hints.matched_hints

    assert (
        resolve_default_priority(OrderType.INSTALLATION, PropertyType.LOCAL_PYME)
        == Priority.VIP_PYME
    )
    assert (
        resolve_default_priority(OrderType.INSTALLATION, PropertyType.CASA)
        == Priority.STANDARD
    )

    dur = estimate_duration_fallback(
        OrderType.INSTALLATION, requires_heights=True, requires_van=True, routers_needed=2
    )
    assert dur == 75 + 15 + 10 + 10


def test_hint_parser_long_ladder_does_not_require_van():
    hints = parse_hints("Se requiere escalera larga para acceder al poste")
    assert hints.suggests_heights is True
    assert hints.suggests_van is False
