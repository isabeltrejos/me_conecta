from datetime import datetime, time, timezone

import pytest

from domain.enums import OrderState, Priority, TechStatus, VehicleType
from optimizer.solver import SolverOrder, SolverService, SolverTechnician
from routing.valhalla_client import RoutingService


def _day(hour: int, minute: int = 0) -> datetime:
    return datetime(2026, 12, 15, hour, minute, tzinfo=timezone.utc)


@pytest.mark.asyncio
async def test_frozen_active_and_next_order_never_reassigned():
    """
    La orden activa (on_site) y la siguiente inmediata (assigned, sequence_index=0)
    permanecen congeladas con t1 aunque entre t2 justo al lado de la orden congelada.
    La orden en sequence_index=1 sí puede reasignarse.
    """
    solver = SolverService(RoutingService(offline_mode=True))

    t1 = SolverTechnician(
        id="t1",
        name="Tech 1",
        vehicle_type=VehicleType.MOTO,
        has_heights_cert=True,
        max_routers=6,
        home_zone="sabaneta",
        shift_start=time(8, 0),
        shift_end=time(17, 0),
        lunch_start=time(12, 30),
        lunch_duration_min=60,
        start_lat=6.1515,
        start_lng=-75.6166,
        current_lat=6.1515,
        current_lng=-75.6166,
        status=TechStatus.ON_SITE,
    )
    # t2 está en Laureles, justo al lado de o_next y o_tail
    t2 = SolverTechnician(
        id="t2",
        name="Tech 2",
        vehicle_type=VehicleType.MOTO,
        has_heights_cert=True,
        max_routers=6,
        home_zone="laureles",
        shift_start=time(8, 0),
        shift_end=time(17, 0),
        lunch_start=time(12, 30),
        lunch_duration_min=60,
        start_lat=6.2446,
        start_lng=-75.5952,
        current_lat=6.2446,
        current_lng=-75.5952,
        status=TechStatus.IDLE,
    )

    o_active = SolverOrder(
        id="o_active",
        priority=Priority.STANDARD,
        requires_heights=False,
        requires_van=False,
        routers_needed=1,
        lat=6.1520,
        lng=-75.6160,
        zone="sabaneta",
        time_window_start=_day(8),
        time_window_end=_day(12),
        estimated_duration_min=90,
        state=OrderState.ON_SITE,
        assigned_tech_id="t1",
        sequence_index=None,
        is_frozen=True,
        actual_start_at=_day(8, 30),
    )
    # o_next está congelada con t1 (sequence_index=0) aunque está en Laureles
    o_next = SolverOrder(
        id="o_next",
        priority=Priority.STANDARD,
        requires_heights=False,
        requires_van=False,
        routers_needed=1,
        lat=6.2450,
        lng=-75.5950,
        zone="laureles",
        time_window_start=_day(10),
        time_window_end=_day(16),
        estimated_duration_min=60,
        state=OrderState.ASSIGNED,
        assigned_tech_id="t1",
        sequence_index=0,
        is_frozen=True,
    )
    # o_tail tiene sequence_index=1 (NO congelada) y está en Laureles -> t2 está al lado y libre
    o_tail = SolverOrder(
        id="o_tail",
        priority=Priority.VIP_PYME,
        requires_heights=False,
        requires_van=False,
        routers_needed=1,
        lat=6.2448,
        lng=-75.5951,
        zone="laureles",
        time_window_start=_day(9),
        time_window_end=_day(11),
        estimated_duration_min=60,
        state=OrderState.ASSIGNED,
        assigned_tech_id="t1",
        sequence_index=1,
        is_frozen=False,
    )

    out = await solver.solve(
        [t1, t2],
        [o_active, o_next, o_tail],
        reference_now=_day(9, 0),
    )
    by_id = {a.order_id: a for a in out.assignments}

    assert by_id["o_active"].assigned_tech_id == "t1"
    assert by_id["o_active"].is_frozen is True
    assert by_id["o_next"].assigned_tech_id == "t1"
    assert by_id["o_next"].sequence_index == 0
    assert by_id["o_next"].is_frozen is True
    # o_tail (sequence_index >= 1) debe pasar a t2 para cumplir la ventana VIP en Laureles
    assert by_id["o_tail"].assigned_tech_id == "t2"
    assert by_id["o_tail"].sequence_index == 0
