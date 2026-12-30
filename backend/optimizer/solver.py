from dataclasses import dataclass, field
from datetime import datetime, time, timedelta, timezone
from typing import Optional

from ortools.constraint_solver import pywrapcp, routing_enums_pb2

from core.config import get_app_tz, get_settings
from domain.enums import OrderState, Priority, TechStatus, VehicleType
from domain.state_machine import ACTIVE_ORDER_STATES
from routing.valhalla_client import RoutingService, _haversine_m


@dataclass
class SolverTechnician:
    id: str
    name: str
    vehicle_type: VehicleType
    has_heights_cert: bool
    max_routers: int
    home_zone: str
    shift_start: time
    shift_end: time
    lunch_start: time
    lunch_duration_min: int
    start_lat: float
    start_lng: float
    current_lat: Optional[float] = None
    current_lng: Optional[float] = None
    status: TechStatus = TechStatus.IDLE


@dataclass
class SolverOrder:
    id: str
    priority: Priority
    requires_heights: bool
    requires_van: bool
    routers_needed: int
    lat: float
    lng: float
    zone: Optional[str]
    time_window_start: datetime
    time_window_end: datetime
    estimated_duration_min: int
    state: OrderState = OrderState.PENDING
    assigned_tech_id: Optional[str] = None
    sequence_index: Optional[int] = None
    is_frozen: bool = False
    actual_start_at: Optional[datetime] = None
    scheduled_start_at: Optional[datetime] = None
    scheduled_end_at: Optional[datetime] = None
    needs_attention: bool = False
    attention_reason: Optional[str] = None


@dataclass
class OrderAssignmentResult:
    order_id: str
    state: OrderState
    assigned_tech_id: Optional[str]
    sequence_index: Optional[int]
    is_frozen: bool
    scheduled_start_at: Optional[datetime]
    scheduled_end_at: Optional[datetime]
    needs_attention: bool
    attention_reason: Optional[str] = None


@dataclass
class SolveOutput:
    assignments: list[OrderAssignmentResult] = field(default_factory=list)
    unassigned_order_ids: list[str] = field(default_factory=list)
    matrix_sources: dict[str, str] = field(default_factory=dict)
    changes_summary: list[str] = field(default_factory=list)


# Pesos de la función objetivo (unidades comparables a minutos de costo)
DROP_PENALTY_STANDARD = 100_000
DROP_PENALTY_VIP = 250_000
LATE_PENALTY_PER_MIN_STANDARD = 40
LATE_PENALTY_PER_MIN_VIP = 150
SOFT_ZONE_PENALTY = 25
STABILITY_PENALTY = 45
SPAN_COST_PER_MIN = 1


class SolverService:
    """Optimizador VRPTW basado en Google OR-Tools con ventana congelada y soft constraints."""

    def __init__(self, routing_service: RoutingService | None = None) -> None:
        self.routing_service = routing_service or RoutingService()

    @staticmethod
    def _to_min(day_start: datetime, dt: datetime) -> int:
        return int(round((dt - day_start).total_seconds() / 60.0))

    @staticmethod
    def _time_to_min(t: time) -> int:
        return t.hour * 60 + t.minute

    @staticmethod
    def _infer_unassigned_reason(
        order: SolverOrder,
        active_techs: list[SolverTechnician],
        remaining_routers: dict[str, int],
    ) -> str:
        if not active_techs:
            return "No hay técnicos activos disponibles en turno"
        capable = active_techs
        if order.requires_heights:
            capable = [t for t in capable if t.has_heights_cert]
            if not capable:
                return "Sin técnico disponible con certificado de trabajo en alturas"
        if order.requires_van:
            capable = [t for t in capable if t.vehicle_type == VehicleType.CAMIONETA]
            if not capable:
                return "Sin camioneta disponible para requerimiento de vehículo"
        if all(remaining_routers.get(t.id, 0) < order.routers_needed for t in capable):
            return "Capacidad de routers agotada en técnicos compatibles"
        return "No cabe en ventanas horarias ni jornada (shift_end) sin violar restricciones duras"

    async def solve(
        self,
        technicians: list[SolverTechnician],
        orders: list[SolverOrder],
        reference_now: datetime | None = None,
        time_limit_seconds: int | None = None,
    ) -> SolveOutput:
        settings = get_settings()
        limit_sec = time_limit_seconds or settings.solver_time_limit_seconds

        app_tz = get_app_tz()
        if reference_now is None:
            now = datetime.now(app_tz)
            tz_ref = app_tz
        elif reference_now.tzinfo is None:
            now = reference_now.replace(tzinfo=app_tz)
            tz_ref = app_tz
        else:
            now = reference_now
            tz_ref = reference_now.tzinfo
        day_start = now.replace(hour=0, minute=0, second=0, microsecond=0)
        target_date = day_start.date()
        now_min = max(0, self._to_min(day_start, now))

        def to_local(dt: datetime) -> datetime:
            return dt.replace(tzinfo=tz_ref) if dt.tzinfo is None else dt.astimezone(tz_ref)

        # Ignorar técnicos offline
        active_techs = [t for t in technicians if t.status != TechStatus.OFFLINE]
        tech_by_id = {t.id: t for t in active_techs}

        results: dict[str, OrderAssignmentResult] = {}
        changes_summary: list[str] = []

        # 1. Separar órdenes terminales, de otros días, congeladas y reoptimizables
        frozen_active_by_tech: dict[str, SolverOrder] = {}
        frozen_next_by_tech: dict[str, SolverOrder] = {}
        completed_routers_by_tech: dict[str, int] = {t.id: 0 for t in active_techs}
        free_orders: list[SolverOrder] = []

        for o in orders:
            tw_s_local = to_local(o.time_window_start)
            tw_e_local = to_local(o.time_window_end)
            if o.state in (OrderState.COMPLETED, OrderState.CANCELLED):
                if (
                    o.state == OrderState.COMPLETED
                    and o.assigned_tech_id in completed_routers_by_tech
                    and tw_s_local.date() == target_date
                ):
                    completed_routers_by_tech[o.assigned_tech_id] += o.routers_needed
                results[o.id] = OrderAssignmentResult(
                    order_id=o.id,
                    state=o.state,
                    assigned_tech_id=o.assigned_tech_id,
                    sequence_index=o.sequence_index,
                    is_frozen=False,
                    scheduled_start_at=o.scheduled_start_at,
                    scheduled_end_at=o.scheduled_end_at,
                    needs_attention=False,
                )
                continue

            is_active = o.state in ACTIVE_ORDER_STATES
            # Mantener intactas las órdenes no activas programadas para otros días
            if not is_active and tw_s_local.date() != target_date and tw_e_local.date() != target_date:
                results[o.id] = OrderAssignmentResult(
                    order_id=o.id,
                    state=o.state,
                    assigned_tech_id=o.assigned_tech_id,
                    sequence_index=o.sequence_index,
                    is_frozen=o.is_frozen,
                    scheduled_start_at=o.scheduled_start_at,
                    scheduled_end_at=o.scheduled_end_at,
                    needs_attention=o.needs_attention,
                    attention_reason=o.attention_reason,
                )
                continue

            is_next_frozen = (
                o.state == OrderState.ASSIGNED
                and o.assigned_tech_id in tech_by_id
                and (o.is_frozen or o.sequence_index == 0)
            )
            if is_active and o.assigned_tech_id in tech_by_id:
                frozen_active_by_tech[o.assigned_tech_id] = o
            elif is_next_frozen and o.assigned_tech_id is not None:
                # Si hubiese más de una marcada accidentalmente, solo la primera queda como next_frozen
                if o.assigned_tech_id not in frozen_next_by_tech:
                    frozen_next_by_tech[o.assigned_tech_id] = o
                else:
                    free_orders.append(o)
            else:
                free_orders.append(o)

        # 2. Calcular estado inicial de cada técnico después de sus órdenes congeladas
        tech_start_coords: list[tuple[float, float]] = []
        tech_start_min: list[int] = []
        remaining_routers: dict[str, int] = {}

        # Coordenadas necesarias para consultar matrices si hay órdenes congeladas
        # Primero procesamos los tiempos de la cabecera congelada usando Valhalla/fallback
        frozen_coords_needed: list[tuple[float, float]] = []
        for t in active_techs:
            lat = t.current_lat if t.current_lat is not None else t.start_lat
            lng = t.current_lng if t.current_lng is not None else t.start_lng
            frozen_coords_needed.append((lat, lng))
            if t.id in frozen_active_by_tech:
                ao = frozen_active_by_tech[t.id]
                frozen_coords_needed.append((ao.lat, ao.lng))
            if t.id in frozen_next_by_tech:
                no = frozen_next_by_tech[t.id]
                frozen_coords_needed.append((no.lat, no.lng))

        # Consultamos matrices por tipo de vehículo para todas las coordenadas involucradas
        all_coords: list[tuple[float, float]] = []
        coord_to_idx: dict[tuple[float, float], int] = {}

        def register_coord(lat: float, lng: float) -> int:
            key = (round(lat, 6), round(lng, 6))
            if key not in coord_to_idx:
                coord_to_idx[key] = len(all_coords)
                all_coords.append(key)
            return coord_to_idx[key]

        for c in frozen_coords_needed:
            register_coord(c[0], c[1])
        for o in free_orders:
            register_coord(o.lat, o.lng)
        # Punto dummy de fin (no aporta travel time, usamos índice 0 pero travel=0 hacia ends)
        if not all_coords:
            register_coord(settings.depot_lat, settings.depot_lng)

        matrix_sources: dict[str, str] = {}
        matrices: dict[VehicleType, list[list[int]]] = {}
        needed_types = {t.vehicle_type for t in active_techs}
        for vtype in needed_types:
            m = await self.routing_service.get_matrix(all_coords, vtype)
            matrices[vtype] = m.durations_sec
            matrix_sources[vtype.value] = m.source

        def travel_minutes(vtype: VehicleType, c1: tuple[float, float], c2: tuple[float, float]) -> int:
            k1 = (round(c1[0], 6), round(c1[1], 6))
            k2 = (round(c2[0], 6), round(c2[1], 6))
            if k1 == k2:
                return 0
            i1 = coord_to_idx.get(k1)
            i2 = coord_to_idx.get(k2)
            if i1 is None or i2 is None:
                road_m = _haversine_m(k1[0], k1[1], k2[0], k2[1]) * 1.35
                speed_mps = 8.33 if vtype == VehicleType.MOTO else 6.67
                return max(1, int(round(road_m / speed_mps / 60.0)))
            sec = matrices[vtype][i1][i2]
            return max(1, int(round(sec / 60.0)))

        for t in active_techs:
            used_routers = completed_routers_by_tech.get(t.id, 0)
            shift_start_m = self._time_to_min(t.shift_start)
            cur_min = max(shift_start_m, now_min)
            cur_loc = (
                t.current_lat if t.current_lat is not None else t.start_lat,
                t.current_lng if t.current_lng is not None else t.start_lng,
            )
            lunch_s = self._time_to_min(t.lunch_start)
            lunch_e = lunch_s + t.lunch_duration_min

            if t.id in frozen_active_by_tech:
                ao = frozen_active_by_tech[t.id]
                used_routers += ao.routers_needed
                if ao.state == OrderState.EN_ROUTE:
                    tr = travel_minutes(t.vehicle_type, cur_loc, (ao.lat, ao.lng))
                    arr = cur_min + tr
                    start_m = max(arr, self._to_min(day_start, to_local(ao.time_window_start)))
                else:
                    # on_site o delayed: ya inició en actual_start_at o ahora
                    if ao.actual_start_at is not None:
                        start_m = self._to_min(day_start, to_local(ao.actual_start_at))
                    elif ao.scheduled_start_at is not None:
                        start_m = self._to_min(day_start, to_local(ao.scheduled_start_at))
                    else:
                        start_m = cur_min
                end_m = max(cur_min, start_m + ao.estimated_duration_min)
                cur_min = end_m
                cur_loc = (ao.lat, ao.lng)
                results[ao.id] = OrderAssignmentResult(
                    order_id=ao.id,
                    state=ao.state,
                    assigned_tech_id=t.id,
                    sequence_index=None,
                    is_frozen=True,
                    scheduled_start_at=day_start + timedelta(minutes=start_m),
                    scheduled_end_at=day_start + timedelta(minutes=end_m),
                    needs_attention=ao.needs_attention,
                    attention_reason=ao.attention_reason,
                )

            if t.id in frozen_next_by_tech:
                no = frozen_next_by_tech[t.id]
                used_routers += no.routers_needed
                tr = travel_minutes(t.vehicle_type, cur_loc, (no.lat, no.lng))
                arr = cur_min + tr
                # Si la visita choca con el almuerzo, se programa después del almuerzo
                if arr < lunch_e and (arr + no.estimated_duration_min) > lunch_s and cur_min <= lunch_s:
                    arr = max(arr, lunch_e + tr if cur_min < lunch_s else lunch_e)
                elif lunch_s <= arr < lunch_e:
                    arr = lunch_e
                tw_s = self._to_min(day_start, to_local(no.time_window_start))
                start_m = max(arr, tw_s)
                end_m = start_m + no.estimated_duration_min
                shift_end_m = self._time_to_min(t.shift_end)
                overflows = end_m > shift_end_m
                cur_min = end_m
                cur_loc = (no.lat, no.lng)
                preserved_attention = overflows or no.needs_attention
                preserved_reason = (
                    "Orden congelada excede fin de jornada por retraso previo"
                    if overflows
                    else no.attention_reason
                )
                results[no.id] = OrderAssignmentResult(
                    order_id=no.id,
                    state=OrderState.ASSIGNED,
                    assigned_tech_id=t.id,
                    sequence_index=0,
                    is_frozen=True,
                    scheduled_start_at=day_start + timedelta(minutes=start_m),
                    scheduled_end_at=day_start + timedelta(minutes=end_m),
                    needs_attention=preserved_attention,
                    attention_reason=preserved_reason,
                )

            tech_start_coords.append(cur_loc)
            tech_start_min.append(cur_min)
            remaining_routers[t.id] = max(0, t.max_routers - used_routers)

        # Filtrar órdenes imposibles de antemano (ningún técnico cumple habilidades/vehículo/routers/jornada)
        eligible_orders: list[SolverOrder] = []
        unassigned_ids: list[str] = []
        max_day_min = 24 * 60
        for o in free_orders:
            compatible = [
                t
                for t in active_techs
                if (not o.requires_heights or t.has_heights_cert)
                and (not o.requires_van or t.vehicle_type == VehicleType.CAMIONETA)
                and remaining_routers.get(t.id, 0) >= o.routers_needed
            ]
            if not compatible:
                reason = self._infer_unassigned_reason(o, active_techs, remaining_routers)
                results[o.id] = OrderAssignmentResult(
                    order_id=o.id,
                    state=OrderState.PENDING,
                    assigned_tech_id=None,
                    sequence_index=None,
                    is_frozen=False,
                    scheduled_start_at=None,
                    scheduled_end_at=None,
                    needs_attention=True,
                    attention_reason=reason,
                )
                unassigned_ids.append(o.id)
                continue

            tw_s_raw = self._to_min(day_start, to_local(o.time_window_start))
            max_shift_end = max(self._time_to_min(t.shift_end) for t in compatible)
            if tw_s_raw > max_day_min or tw_s_raw + o.estimated_duration_min > max_shift_end:
                results[o.id] = OrderAssignmentResult(
                    order_id=o.id,
                    state=OrderState.PENDING,
                    assigned_tech_id=None,
                    sequence_index=None,
                    is_frozen=False,
                    scheduled_start_at=None,
                    scheduled_end_at=None,
                    needs_attention=True,
                    attention_reason="Ventana horaria excede la jornada laboral disponible",
                )
                unassigned_ids.append(o.id)
            else:
                eligible_orders.append(o)

        free_orders = eligible_orders

        # Si no hay órdenes reoptimizables o no hay técnicos activos, retornamos resultado directo
        if not free_orders or not active_techs:
            return SolveOutput(
                assignments=list(results.values()),
                unassigned_order_ids=unassigned_ids,
                matrix_sources=matrix_sources,
                changes_summary=changes_summary,
            )

        # 3. Construir modelo OR-Tools para free_orders
        num_vehicles = len(active_techs)
        num_orders = len(free_orders)
        # Nodos: [0..num_vehicles-1] = starts de técnicos,
        #        [num_vehicles..2*num_vehicles-1] = dummy ends (open routes),
        #        [2*num_vehicles .. 2*num_vehicles + num_orders - 1] = órdenes libres
        end_offset = num_vehicles
        order_offset = 2 * num_vehicles
        total_nodes = order_offset + num_orders

        starts = list(range(num_vehicles))
        ends = [end_offset + v for v in range(num_vehicles)]

        manager = pywrapcp.RoutingIndexManager(total_nodes, num_vehicles, starts, ends)
        routing = pywrapcp.RoutingModel(manager)

        def node_coord(node: int) -> tuple[float, float] | None:
            if node < num_vehicles:
                return tech_start_coords[node]
            if node < order_offset:
                return None  # dummy end
            return (
                free_orders[node - order_offset].lat,
                free_orders[node - order_offset].lng,
            )

        def node_service_min(node: int) -> int:
            if node >= order_offset:
                return free_orders[node - order_offset].estimated_duration_min
            return 0

        # Callbacks de tránsito y costo por vehículo
        for v, tech in enumerate(active_techs):
            vtype = tech.vehicle_type

            def make_cost_cb(v_idx: int, t_obj: SolverTechnician, vt: VehicleType):
                def cost_cb(from_index: int, to_index: int) -> int:
                    fn = manager.IndexToNode(from_index)
                    tn = manager.IndexToNode(to_index)
                    if fn == tn or tn < order_offset:
                        return 0
                    c_from = node_coord(fn)
                    c_to = node_coord(tn)
                    assert c_from is not None and c_to is not None
                    tr = travel_minutes(vt, c_from, c_to)
                    order = free_orders[tn - order_offset]
                    cost = tr
                    if order.zone and order.zone != t_obj.home_zone:
                        cost += SOFT_ZONE_PENALTY
                    if order.assigned_tech_id is not None and order.assigned_tech_id != t_obj.id:
                        cost += STABILITY_PENALTY
                    return cost

                return cost_cb

            cost_cb_idx = routing.RegisterTransitCallback(make_cost_cb(v, tech, vtype))
            routing.SetArcCostEvaluatorOfVehicle(cost_cb_idx, v)

        # Dimensión de Tiempo (en minutos desde medianoche)
        time_cbs = []
        for v, tech in enumerate(active_techs):
            vtype = tech.vehicle_type

            def make_time_cb(vt: VehicleType):
                def time_cb(from_index: int, to_index: int) -> int:
                    fn = manager.IndexToNode(from_index)
                    tn = manager.IndexToNode(to_index)
                    if fn == tn:
                        return 0
                    service = node_service_min(fn)
                    if tn < order_offset:
                        return service  # hacia dummy end no hay viaje
                    c_from = node_coord(fn)
                    c_to = node_coord(tn)
                    assert c_from is not None and c_to is not None
                    return service + travel_minutes(vt, c_from, c_to)

                return time_cb

            time_cbs.append(routing.RegisterTransitCallback(make_time_cb(vtype)))

        max_day_min = 24 * 60
        routing.AddDimensionWithVehicleTransitAndCapacity(
            time_cbs,
            600,  # slack máx (permite esperas por ventana y almuerzo)
            [max_day_min] * num_vehicles,
            False,
            "Time",
        )
        time_dim = routing.GetDimensionOrDie("Time")
        time_dim.SetGlobalSpanCostCoefficient(SPAN_COST_PER_MIN)

        # Fijar inicio y shift_end por técnico + almuerzo duro
        node_visit_transit = [node_service_min(n) for n in range(total_nodes)]
        for v, tech in enumerate(active_techs):
            s_idx = routing.Start(v)
            e_idx = routing.End(v)
            shift_end_m = self._time_to_min(tech.shift_end)
            start_m = tech_start_min[v]

            lunch_s = self._time_to_min(tech.lunch_start)
            lunch_e = lunch_s + tech.lunch_duration_min
            if lunch_s <= start_m < lunch_e:
                start_m = lunch_e

            if start_m > shift_end_m:
                start_m = shift_end_m

            time_dim.CumulVar(s_idx).SetRange(start_m, shift_end_m)
            time_dim.CumulVar(e_idx).SetRange(start_m, shift_end_m)

            # Agregar bloqueo duro de almuerzo si aún no ha ocurrido
            if start_m <= lunch_s and lunch_e <= shift_end_m and tech.lunch_duration_min > 0:
                lunch_break = routing.solver().FixedDurationIntervalVar(
                    lunch_s,
                    lunch_s,
                    tech.lunch_duration_min,
                    False,
                    f"lunch_{v}",
                )
                time_dim.SetBreakIntervalsOfVehicle([lunch_break], v, node_visit_transit)

        # Dimensión de Capacidad de Routers
        def demand_cb(from_index: int) -> int:
            n = manager.IndexToNode(from_index)
            if n >= order_offset:
                return free_orders[n - order_offset].routers_needed
            return 0

        demand_cb_idx = routing.RegisterUnaryTransitCallback(demand_cb)
        routing.AddDimensionWithVehicleCapacity(
            demand_cb_idx,
            0,
            [remaining_routers[t.id] for t in active_techs],
            True,
            "Routers",
        )

        # Restricciones por orden: habilidades, vehículo, ventanas blandas y disyunción
        for i, order in enumerate(free_orders):
            node = order_offset + i
            idx = manager.NodeToIndex(node)

            disallowed_vehicles = [
                v
                for v, t in enumerate(active_techs)
                if not (
                    (not order.requires_heights or t.has_heights_cert)
                    and (not order.requires_van or t.vehicle_type == VehicleType.CAMIONETA)
                    and remaining_routers[t.id] >= order.routers_needed
                )
            ]
            if disallowed_vehicles:
                routing.VehicleVar(idx).RemoveValues(disallowed_vehicles)

            tw_s = max(0, min(max_day_min, self._to_min(day_start, to_local(order.time_window_start))))
            tw_e = max(
                tw_s,
                min(max_day_min, self._to_min(day_start, to_local(order.time_window_end))),
            )
            time_dim.CumulVar(idx).SetMin(tw_s)

            late_weight = (
                LATE_PENALTY_PER_MIN_VIP
                if order.priority == Priority.VIP_PYME
                else LATE_PENALTY_PER_MIN_STANDARD
            )
            time_dim.SetCumulVarSoftUpperBound(idx, tw_e, late_weight)

            drop_penalty = (
                DROP_PENALTY_VIP if order.priority == Priority.VIP_PYME else DROP_PENALTY_STANDARD
            )
            routing.AddDisjunction([idx], drop_penalty)

        # Parámetros de búsqueda
        search_params = pywrapcp.DefaultRoutingSearchParameters()
        search_params.first_solution_strategy = (
            routing_enums_pb2.FirstSolutionStrategy.PARALLEL_CHEAPEST_INSERTION
        )
        search_params.local_search_metaheuristic = (
            routing_enums_pb2.LocalSearchMetaheuristic.GUIDED_LOCAL_SEARCH
        )
        search_params.time_limit.seconds = max(1, int(limit_sec))

        solution = routing.SolveWithParameters(search_params)

        if solution is None:
            for o in free_orders:
                reason = self._infer_unassigned_reason(o, active_techs, remaining_routers)
                results[o.id] = OrderAssignmentResult(
                    order_id=o.id,
                    state=OrderState.PENDING,
                    assigned_tech_id=None,
                    sequence_index=None,
                    is_frozen=False,
                    scheduled_start_at=None,
                    scheduled_end_at=None,
                    needs_attention=True,
                    attention_reason=reason,
                )
                unassigned_ids.append(o.id)
            return SolveOutput(
                assignments=list(results.values()),
                unassigned_order_ids=unassigned_ids,
                matrix_sources=matrix_sources,
                changes_summary=changes_summary,
            )

        assigned_set: set[str] = set()
        for v, tech in enumerate(active_techs):
            idx = routing.Start(v)
            # Si el técnico ya tiene una orden next_frozen en sequence_index=0,
            # las órdenes nuevas/libres empiezan en sequence_index=1; si no, empiezan en 0.
            next_seq = 1 if tech.id in frozen_next_by_tech else 0

            while not routing.IsEnd(idx):
                idx = solution.Value(routing.NextVar(idx))
                if routing.IsEnd(idx):
                    break
                node = manager.IndexToNode(idx)
                if node < order_offset:
                    continue
                order = free_orders[node - order_offset]
                assigned_set.add(order.id)

                sched_start_m = solution.Min(time_dim.CumulVar(idx))
                sched_end_m = sched_start_m + order.estimated_duration_min
                frozen_flag = next_seq == 0

                if order.assigned_tech_id and order.assigned_tech_id != tech.id:
                    changes_summary.append(
                        f"Orden {order.id} reasignada a {tech.name}"
                    )
                elif order.assigned_tech_id is None:
                    changes_summary.append(
                        f"Orden {order.id} asignada a {tech.name} (seq={next_seq})"
                    )

                results[order.id] = OrderAssignmentResult(
                    order_id=order.id,
                    state=OrderState.ASSIGNED,
                    assigned_tech_id=tech.id,
                    sequence_index=next_seq,
                    is_frozen=frozen_flag,
                    scheduled_start_at=day_start + timedelta(minutes=sched_start_m),
                    scheduled_end_at=day_start + timedelta(minutes=sched_end_m),
                    needs_attention=False,
                )
                remaining_routers[tech.id] = max(0, remaining_routers[tech.id] - order.routers_needed)
                next_seq += 1

        for o in free_orders:
            if o.id not in assigned_set:
                reason = self._infer_unassigned_reason(o, active_techs, remaining_routers)
                results[o.id] = OrderAssignmentResult(
                    order_id=o.id,
                    state=OrderState.PENDING,
                    assigned_tech_id=None,
                    sequence_index=None,
                    is_frozen=False,
                    scheduled_start_at=None,
                    scheduled_end_at=None,
                    needs_attention=True,
                    attention_reason=reason,
                )
                unassigned_ids.append(o.id)

        return SolveOutput(
            assignments=list(results.values()),
            unassigned_order_ids=unassigned_ids,
            matrix_sources=matrix_sources,
            changes_summary=changes_summary,
        )
