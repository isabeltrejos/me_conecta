from datetime import datetime, time, timedelta, timezone

import pytest

from domain.enums import OrderState, Priority, TechStatus, VehicleType
from optimizer.solver import SolverOrder, SolverService, SolverTechnician
from routing.valhalla_client import RoutingService


def _day(hour: int, minute: int = 0) -> datetime:
    return datetime(2026, 12, 15, hour, minute, tzinfo=timezone.utc)


def _make_tech(
    tid: str,
    vehicle: VehicleType = VehicleType.MOTO,
    heights: bool = False,
    max_routers: int = 6,
    home_zone: str = "sabaneta",
    shift_end: time = time(17, 0),
    lunch_start: time = time(12, 30),
    lunch_duration_min: int = 60,
) -> SolverTechnician:
    return SolverTechnician(
        id=tid,
        name=f"Tech {tid}",
        vehicle_type=vehicle,
        has_heights_cert=heights,
        max_routers=max_routers,
        home_zone=home_zone,
        shift_start=time(8, 0),
        shift_end=shift_end,
        lunch_start=lunch_start,
        lunch_duration_min=lunch_duration_min,
        start_lat=6.1515,
        start_lng=-75.6166,
        status=TechStatus.IDLE,
    )


def _make_order(
    oid: str,
    lat: float = 6.1520,
    lng: float = -75.6160,
    zone: str = "sabaneta",
    requires_heights: bool = False,
    requires_van: bool = False,
    routers_needed: int = 1,
    duration_min: int = 60,
    tw_start_h: int = 8,
    tw_end_h: int = 17,
    priority: Priority = Priority.STANDARD,
) -> SolverOrder:
    return SolverOrder(
        id=oid,
        priority=priority,
        requires_heights=requires_heights,
        requires_van=requires_van,
        routers_needed=routers_needed,
        lat=lat,
        lng=lng,
        zone=zone,
        time_window_start=_day(tw_start_h),
        time_window_end=_day(tw_end_h),
        estimated_duration_min=duration_min,
    )


@pytest.mark.asyncio
async def test_heights_and_van_hard_constraints():
    solver = SolverService(RoutingService(offline_mode=True))
    techs = [
        _make_tech("t_moto", vehicle=VehicleType.MOTO, heights=False),
        _make_tech("t_van_heights", vehicle=VehicleType.CAMIONETA, heights=True),
    ]
    orders = [
        _make_order("o_heights", requires_heights=True),
        _make_order("o_van", requires_van=True),
        _make_order("o_impossible", requires_heights=True, requires_van=True, routers_needed=10),
    ]
    # t_van_heights tiene max_routers=6, así que o_impossible (10 routers) no cabe
    out = await solver.solve(techs, orders, reference_now=_day(6))
    by_id = {a.order_id: a for a in out.assignments}

    assert by_id["o_heights"].assigned_tech_id == "t_van_heights"
    assert by_id["o_van"].assigned_tech_id == "t_van_heights"
    assert by_id["o_impossible"].state == OrderState.PENDING
    assert by_id["o_impossible"].assigned_tech_id is None
    assert by_id["o_impossible"].needs_attention is True
    assert by_id["o_impossible"].attention_reason is not None


@pytest.mark.asyncio
async def test_max_routers_capacity_respected():
    solver = SolverService(RoutingService(offline_mode=True))
    techs = [_make_tech("t1", max_routers=3)]
    orders = [
        _make_order("o1", routers_needed=2, duration_min=45),
        _make_order("o2", routers_needed=2, duration_min=45),
    ]
    out = await solver.solve(techs, orders, reference_now=_day(6))
    assigned = [a for a in out.assignments if a.state == OrderState.ASSIGNED]
    pending = [a for a in out.assignments if a.state == OrderState.PENDING]

    assert len(assigned) == 1
    assert len(pending) == 1
    assert pending[0].needs_attention is True
    assert "routers" in (pending[0].attention_reason or "").lower()


@pytest.mark.asyncio
async def test_lunch_break_and_shift_end_enforced():
    solver = SolverService(RoutingService(offline_mode=True))
    techs = [
        _make_tech(
            "t1",
            shift_end=time(14, 30),
            lunch_start=time(12, 30),
            lunch_duration_min=60,
        )
    ]
    # Tres órdenes de 90 min desde las 08:00 -> 270 min + traslados + 60 min almuerzo.
    # Dos caben (ej. 08:00..09:30 y 09:35..11:05, o cruzando almuerzo hasta <= 14:30);
    # la tercera de 180 min no cabe antes de 14:30.
    orders = [
        _make_order("o1", duration_min=150, tw_start_h=8, tw_end_h=12),
        _make_order("o2", duration_min=120, tw_start_h=11, tw_end_h=15),
        _make_order("o3", duration_min=180, tw_start_h=11, tw_end_h=16),
    ]
    out = await solver.solve(techs, orders, reference_now=_day(6))
    lunch_s = _day(12, 30)
    lunch_e = _day(13, 30)
    shift_end = _day(14, 30)

    for a in out.assignments:
        if a.state == OrderState.ASSIGNED:
            assert a.scheduled_start_at is not None and a.scheduled_end_at is not None
            assert a.scheduled_end_at <= shift_end
            # No puede solaparse con [12:30, 13:30)
            overlaps_lunch = a.scheduled_start_at < lunch_e and a.scheduled_end_at > lunch_s
            assert not overlaps_lunch

    assert len(out.unassigned_order_ids) >= 1
