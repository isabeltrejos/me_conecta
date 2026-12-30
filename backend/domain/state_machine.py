from typing import Iterable
from domain.enums import OrderState, TechStatus

ACTIVE_ORDER_STATES: frozenset[OrderState] = frozenset(
    {OrderState.EN_ROUTE, OrderState.ON_SITE, OrderState.DELAYED}
)

TERMINAL_ORDER_STATES: frozenset[OrderState] = frozenset(
    {OrderState.COMPLETED, OrderState.CANCELLED}
)

VALID_ORDER_TRANSITIONS: dict[OrderState, frozenset[OrderState]] = {
    OrderState.PENDING: frozenset({OrderState.ASSIGNED, OrderState.CANCELLED}),
    OrderState.ASSIGNED: frozenset(
        {OrderState.PENDING, OrderState.EN_ROUTE, OrderState.CANCELLED}
    ),
    OrderState.EN_ROUTE: frozenset(
        {OrderState.ON_SITE, OrderState.DELAYED, OrderState.CANCELLED}
    ),
    OrderState.ON_SITE: frozenset(
        {OrderState.DELAYED, OrderState.COMPLETED, OrderState.CANCELLED}
    ),
    OrderState.DELAYED: frozenset(
        {OrderState.COMPLETED, OrderState.CANCELLED}
    ),
    OrderState.COMPLETED: frozenset(),
    OrderState.CANCELLED: frozenset(),
}


def validate_order_transition(current: OrderState, target: OrderState) -> None:
    """Valida que la transición de estado de la orden sea permitida según spec_2."""
    if current == target:
        return
    allowed = VALID_ORDER_TRANSITIONS.get(current, frozenset())
    if target not in allowed:
        raise ValueError(
            f"Transición de orden inválida: '{current}' -> '{target}'."
        )


def is_order_frozen(state: OrderState, sequence_index: int | None) -> bool:
    """
    Regla exacta de ventana congelada (spec_3):
    - Órdenes activas (en_route, on_site, delayed) -> congeladas.
    - Siguiente orden inmediata asignada (state == assigned y sequence_index == 0) -> congelada.
    - Órdenes pending o assigned con sequence_index >= 1 -> reoptimizables.
    """
    if state in ACTIVE_ORDER_STATES:
        return True
    if state == OrderState.ASSIGNED and sequence_index == 0:
        return True
    return False


def derive_tech_status(
    tech_orders_states: Iterable[OrderState],
    is_on_lunch: bool = False,
    is_offline: bool = False,
) -> TechStatus:
    """Sincroniza Technician.status a partir de sus órdenes activas y estado operativo."""
    if is_offline:
        return TechStatus.OFFLINE
    states = set(tech_orders_states)
    if OrderState.DELAYED in states:
        return TechStatus.DELAYED
    if OrderState.ON_SITE in states:
        return TechStatus.ON_SITE
    if OrderState.EN_ROUTE in states:
        return TechStatus.EN_ROUTE
    if is_on_lunch:
        return TechStatus.ON_LUNCH
    return TechStatus.IDLE
