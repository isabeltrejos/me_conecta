import asyncio
import time as monotonic_time
import uuid
from datetime import date as Date, datetime, time, timedelta, timezone
from typing import Any, Optional

from api.realtime import realtime_hub, send_webhook_notification
from api.schemas import (
    CreateOrderIn,
    DispatchStateOut,
    InjectEventIn,
    PlanResultOut,
    ServiceOrderOut,
    SimulatorSeedIn,
    TechnicianOut,
)
from core.config import get_app_tz, get_settings
from core.persistence import DispatchRepository
from core.redis_client import RedisStateManager
from domain.enums import (
    DispatchEventType,
    GeoConfidence,
    OrderState,
    OrderType,
    Priority,
    PropertyType,
    TechStatus,
    VehicleType,
)
from domain.rules import parse_hints, resolve_default_priority
from domain.state_machine import (
    ACTIVE_ORDER_STATES,
    derive_tech_status,
    is_order_frozen,
    validate_order_transition,
)
from domain.zones_data import INITIAL_ZONES, classify_zone
from ml.predictor import DurationPredictor
from optimizer.solver import SolverOrder, SolverService, SolverTechnician
from routing.geocoding import GeocodingService
from routing.valhalla_client import RoutingService, _haversine_m
from simulator.generator import SimCustomer, SimOrder, SimTechnician, generate_synthetic_scenario


class DispatchStoreService:
    """
    Servicio de aplicación para despacho, optimización, simulación y consultas.
    Mantiene el estado operativo en memoria para Fase 1 con sincronización lista
    para Redis/PostgreSQL y Valhalla.
    """

    def __init__(self) -> None:
        self.repository = DispatchRepository()
        self.redis_manager = RedisStateManager()
        self.routing_service = RoutingService(redis_manager=self.redis_manager)
        self.geocoding_service = GeocodingService(repository=self.repository)
        self.duration_predictor = DurationPredictor()
        self.solver_service = SolverService(routing_service=self.routing_service)

        self.technicians: dict[str, SimTechnician] = {}
        self.customers: dict[str, SimCustomer] = {}
        self.orders: dict[str, SimOrder] = {}
        self.events: list[dict[str, Any]] = []
        self.notifications: list[dict[str, Any]] = []
        self._order_counter = 2000
        self._solver_lock = asyncio.Lock()
        self._last_gps_ping: dict[str, tuple[float, float, float]] = {}  # tech_id -> (mono, lat, lng)
        self._tech_location_updated_at: dict[str, str] = {}
        self._tech_accuracy_m: dict[str, float | None] = {}

    async def classify_zone_async(self, lat: float, lng: float) -> Optional[str]:
        """Clasifica coordenadas usando PostGIS ST_Covers; cae a Shapely si DB no está disponible."""
        ok, zone_code = await self.repository.classify_zone_postgis(lat, lng)
        if ok:
            return zone_code
        return classify_zone(lat, lng)

    async def hydrate_from_db(self) -> bool:
        """Sincroniza zonas e hidrata estado operativo desde PostgreSQL al arrancar."""
        online = await self.repository.check_connection()
        if not online:
            return False
        await self.repository.ensure_zones_seeded()
        snapshot = await self.repository.load_snapshot()
        if snapshot is None:
            return False
        techs, custs, orders, events, notifications = snapshot
        if techs or custs or orders:
            self.technicians = {t.id: t for t in techs}
            self.customers = {c.id: c for c in custs}
            self.orders = {o.id: o for o in orders}
            self.events = events
            self.notifications = notifications
            # Avanzar contador de tracking_code para evitar colisiones
            max_num = self._order_counter
            for o in orders:
                if o.tracking_code.startswith("MEC-"):
                    try:
                        max_num = max(max_num, int(o.tracking_code.split("-", 1)[1]))
                    except ValueError:
                        pass
            self._order_counter = max_num
        return True

    def _record_event(self, event_type: DispatchEventType, payload: dict[str, Any]) -> dict[str, Any]:
        ev = {
            "event_id": str(uuid.uuid4()),
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "event_type": event_type.value,
            "payload": payload,
        }
        self.events.insert(0, ev)
        self.events = self.events[:200]
        if not self.repository.offline_mode:
            try:
                loop = asyncio.get_running_loop()
                loop.create_task(self.repository.insert_event(ev))
            except RuntimeError:
                pass
        return ev

    def _record_notification(
        self, order: SimOrder, event_type: str, message: str
    ) -> dict[str, Any]:
        notif = {
            "id": str(uuid.uuid4()),
            "order_id": order.id,
            "customer_id": order.customer_id,
            "channel": "whatsapp_sim",
            "event_type": event_type,
            "message": message,
            "payload": {"tracking_code": order.tracking_code, "phone": order.customer_phone},
            "status": "simulated",
            "created_at": datetime.now(timezone.utc).isoformat(),
        }
        self.notifications.insert(0, notif)
        self.notifications = self.notifications[:200]
        return notif

    async def _emit_notification(
        self, order: SimOrder, event_type: str, message: str
    ) -> dict[str, Any]:
        notif = self._record_notification(order, event_type, message)
        status = await send_webhook_notification(
            {
                "event_type": event_type,
                "order_id": order.id,
                "tracking_code": order.tracking_code,
                "customer_phone": order.customer_phone,
                "message": message,
                "created_at": notif["created_at"],
            }
        )
        if status != "simulated":
            notif["channel"] = "webhook"
            notif["status"] = status
        await self.repository.insert_notification(notif)
        await realtime_hub.broadcast_console("NOTIFICATION_LOGGED", notif)
        return notif

    async def _emit_alert(self, alert_type: str, payload: dict[str, Any]) -> None:
        await realtime_hub.broadcast_console(
            "ALERT_RAISED",
            {
                "type": alert_type,
                "timestamp": datetime.now(timezone.utc).isoformat(),
                "payload": payload,
            },
        )

    async def _emit_tech_route(self, tech_id: str) -> None:
        orders = sorted(
            [
                self._to_order_out(o).model_dump(mode="json")
                for o in self.orders.values()
                if o.assigned_tech_id == tech_id and o.state != OrderState.CANCELLED
            ],
            key=lambda x: (
                0 if x["state"] in ("delayed", "on_site", "en_route") else (1 if x["state"] == "assigned" else 2),
                x["sequence_index"] if x["sequence_index"] is not None else 999,
            ),
        )
        await realtime_hub.send_tech(
            tech_id,
            "ROUTE_UPDATED",
            {"tech_id": tech_id, "orders": orders},
        )

    def _sync_tech_status(self, tech_id: str) -> TechStatus | None:
        tech = self.technicians.get(tech_id)
        if not tech:
            return None
        states = [
            o.state
            for o in self.orders.values()
            if o.assigned_tech_id == tech_id and o.state != OrderState.CANCELLED
        ]
        new_status = derive_tech_status(
            states,
            is_on_lunch=tech.status == TechStatus.ON_LUNCH,
            is_offline=tech.status == TechStatus.OFFLINE,
        )
        tech.status = new_status
        return new_status

    def _used_routers_for_tech(self, tech_id: str) -> int:
        return sum(
            o.routers_needed
            for o in self.orders.values()
            if o.assigned_tech_id == tech_id and o.state != OrderState.CANCELLED
        )

    def _to_tech_out(self, t: SimTechnician) -> TechnicianOut:
        return TechnicianOut(
            id=t.id,
            name=t.name,
            vehicle_type=t.vehicle_type,
            has_heights_cert=t.has_heights_cert,
            max_routers=t.max_routers,
            used_routers=self._used_routers_for_tech(t.id),
            home_zone=t.home_zone,
            shift_start=t.shift_start,
            shift_end=t.shift_end,
            lunch_start=t.lunch_start,
            lunch_duration_min=t.lunch_duration_min,
            start_lat=t.start_lat,
            start_lng=t.start_lng,
            current_lat=t.current_lat,
            current_lng=t.current_lng,
            status=t.status,
            speed_factor=t.speed_factor,
        )

    @staticmethod
    def _to_order_out(o: SimOrder) -> ServiceOrderOut:
        return ServiceOrderOut(
            id=o.id,
            tracking_code=o.tracking_code,
            customer_id=o.customer_id,
            customer_name=o.customer_name,
            customer_phone=o.customer_phone,
            order_type=o.order_type,
            property_type=o.property_type,
            priority=o.priority,
            requires_heights=o.requires_heights,
            requires_van=o.requires_van,
            routers_needed=o.routers_needed,
            address_raw=o.address_raw,
            address_hint=o.address_hint,
            observations=o.observations,
            lat=o.lat,
            lng=o.lng,
            geo_confidence=o.geo_confidence,
            zone=o.zone,
            time_window_start=o.time_window_start,
            time_window_end=o.time_window_end,
            estimated_duration_min=o.estimated_duration_min,
            scheduled_start_at=o.scheduled_start_at,
            scheduled_end_at=o.scheduled_end_at,
            state=o.state,
            assigned_tech_id=o.assigned_tech_id,
            sequence_index=o.sequence_index,
            is_frozen=o.is_frozen,
            needs_attention=o.needs_attention,
            attention_reason=o.attention_reason,
        )

    def get_state(self) -> DispatchStateOut:
        settings = get_settings()
        techs = [self._to_tech_out(t) for t in self.technicians.values()]
        orders = sorted(
            [self._to_order_out(o) for o in self.orders.values()],
            key=lambda x: (
                x.assigned_tech_id or "zzzz",
                x.sequence_index if x.sequence_index is not None else 999,
                x.time_window_start,
            ),
        )
        exceptions = [o for o in orders if o.needs_attention]
        assigned_count = sum(
            1
            for o in orders
            if o.state in (OrderState.ASSIGNED, OrderState.EN_ROUTE, OrderState.ON_SITE, OrderState.DELAYED)
        )
        pending_count = sum(1 for o in orders if o.state == OrderState.PENDING)
        return DispatchStateOut(
            depot={
                "name": settings.depot_name,
                "lat": settings.depot_lat,
                "lng": settings.depot_lng,
            },
            technicians=techs,
            orders=orders,
            exceptions=exceptions,
            events=self.events[:50],
            notifications=self.notifications[:50],
            metrics={
                "total_orders": len(orders),
                "assigned_orders": assigned_count,
                "pending_orders": pending_count,
                "exceptions_count": len(exceptions),
                "active_technicians": sum(
                    1 for t in techs if t.status != TechStatus.OFFLINE
                ),
            },
        )

    async def seed(self, req: SimulatorSeedIn) -> PlanResultOut | DispatchStateOut:
        techs, custs, orders = generate_synthetic_scenario(
            num_techs=req.num_techs,
            num_orders=req.num_orders,
            seed=req.seed,
        )
        self.technicians = {t.id: t for t in techs}
        self.customers = {c.id: c for c in custs}
        self.orders = {o.id: o for o in orders}
        self.events.clear()
        self.notifications.clear()
        self._last_gps_ping.clear()
        self._tech_location_updated_at.clear()
        self._tech_accuracy_m.clear()

        await self.repository.replace_seed_data(techs, custs, orders)

        if req.auto_plan:
            return await self.run_solver(trigger="SIMULATOR_SEED")
        return self.get_state()

    async def run_solver(
        self,
        trigger: str = "MANUAL",
        reference_now: datetime | None = None,
        enforce_cooldown: bool = False,
    ) -> PlanResultOut:
        async with self._solver_lock:
            if enforce_cooldown:
                allowed = await self.redis_manager.can_reoptimize()
                if not allowed:
                    state = self.get_state()
                    return PlanResultOut(
                        trigger=f"{trigger}_COOLDOWN_SKIPPED",
                        assigned_count=state.metrics["assigned_orders"],
                        unassigned_count=state.metrics["pending_orders"],
                        matrix_sources={},
                        changes_summary=["Reoptimización omitida por cooldown activo"],
                        state=state,
                    )

            solver_techs = [
                SolverTechnician(
                    id=t.id,
                    name=t.name,
                    vehicle_type=t.vehicle_type,
                    has_heights_cert=t.has_heights_cert,
                    max_routers=t.max_routers,
                    home_zone=t.home_zone,
                    shift_start=t.shift_start,
                    shift_end=t.shift_end,
                    lunch_start=t.lunch_start,
                    lunch_duration_min=t.lunch_duration_min,
                    start_lat=t.start_lat,
                    start_lng=t.start_lng,
                    current_lat=t.current_lat,
                    current_lng=t.current_lng,
                    status=t.status,
                )
                for t in self.technicians.values()
            ]
            solver_orders = [
                SolverOrder(
                    id=o.id,
                    priority=o.priority,
                    requires_heights=o.requires_heights,
                    requires_van=o.requires_van,
                    routers_needed=o.routers_needed,
                    lat=o.lat,
                    lng=o.lng,
                    zone=o.zone,
                    time_window_start=o.time_window_start,
                    time_window_end=o.time_window_end,
                    estimated_duration_min=o.estimated_duration_min,
                    state=o.state,
                    assigned_tech_id=o.assigned_tech_id,
                    sequence_index=o.sequence_index,
                    is_frozen=o.is_frozen,
                    actual_start_at=o.actual_start_at,
                    scheduled_start_at=o.scheduled_start_at,
                    scheduled_end_at=o.scheduled_end_at,
                    needs_attention=o.needs_attention,
                    attention_reason=o.attention_reason,
                )
                for o in self.orders.values()
            ]

            app_tz = get_app_tz()
            ref = reference_now
            if ref is None:
                now_local = datetime.now(app_tz)
                today_local = now_local.date()
                has_today = any(
                    (
                        o.time_window_start.replace(tzinfo=app_tz)
                        if o.time_window_start.tzinfo is None
                        else o.time_window_start.astimezone(app_tz)
                    ).date()
                    == today_local
                    for o in solver_orders
                )
                if has_today or not solver_orders:
                    ref = now_local.replace(hour=6, minute=0, second=0, microsecond=0)
                else:
                    earliest = min(
                        (
                            o.time_window_start.replace(tzinfo=app_tz)
                            if o.time_window_start.tzinfo is None
                            else o.time_window_start.astimezone(app_tz)
                        )
                        for o in solver_orders
                    )
                    ref = earliest.replace(hour=6, minute=0, second=0, microsecond=0)

            out = await self.solver_service.solve(
                technicians=solver_techs,
                orders=solver_orders,
                reference_now=ref,
            )

            affected_techs: set[str] = set()
            reassigned_notifications: list[tuple[SimOrder, str, str]] = []
            for res in out.assignments:
                order = self.orders.get(res.order_id)
                if not order:
                    continue
                prev_tech = order.assigned_tech_id
                order.state = res.state
                order.assigned_tech_id = res.assigned_tech_id
                order.sequence_index = res.sequence_index
                order.is_frozen = res.is_frozen
                order.scheduled_start_at = res.scheduled_start_at
                order.scheduled_end_at = res.scheduled_end_at
                order.needs_attention = res.needs_attention
                order.attention_reason = res.attention_reason

                if prev_tech:
                    affected_techs.add(prev_tech)
                if res.assigned_tech_id:
                    affected_techs.add(res.assigned_tech_id)

                if prev_tech and res.assigned_tech_id and prev_tech != res.assigned_tech_id:
                    tech_name = self.technicians[res.assigned_tech_id].name
                    reassigned_notifications.append(
                        (
                            order,
                            "REASSIGNED",
                            f"Hola {order.customer_name}, tu técnico cambió a {tech_name}. Nueva estimación: {order.scheduled_start_at.strftime('%H:%M') if order.scheduled_start_at else 'pendiente'}.",
                        )
                    )

            for order, ev_t, msg in reassigned_notifications:
                await self._emit_notification(order, ev_t, msg)

            await self.repository.upsert_orders_batch(list(self.orders.values()))

            self._record_event(
                DispatchEventType.REOPTIMIZATION_APPLIED,
                {
                    "trigger": trigger,
                    "changes_summary": out.changes_summary,
                    "unassigned_orders": out.unassigned_order_ids,
                    "matrix_sources": out.matrix_sources,
                },
            )
            await self.redis_manager.mark_reoptimized()

            await realtime_hub.broadcast_console(
                "REOPTIMIZATION_APPLIED",
                {
                    "trigger": trigger,
                    "changes_summary": out.changes_summary,
                    "unassigned_orders": out.unassigned_order_ids,
                    "matrix_sources": out.matrix_sources,
                },
            )
            for oid in out.unassigned_order_ids:
                uo = self.orders.get(oid)
                if uo and uo.needs_attention:
                    await self._emit_alert(
                        "NEEDS_ATTENTION",
                        {
                            "order_id": uo.id,
                            "tracking_code": uo.tracking_code,
                            "reason": uo.attention_reason,
                        },
                    )
            for tid in affected_techs:
                await self._emit_tech_route(tid)

            state = self.get_state()
            return PlanResultOut(
                trigger=trigger,
                assigned_count=state.metrics["assigned_orders"],
                unassigned_count=len(out.unassigned_order_ids),
                matrix_sources=out.matrix_sources,
                changes_summary=out.changes_summary,
                state=state,
            )

    def lookup_customer(self, query: str) -> dict[str, Any] | None:
        q = query.strip()
        for c in self.customers.values():
            if c.document_id == q or c.phone_whatsapp == q:
                return {
                    "id": c.id,
                    "name": c.name,
                    "phone_whatsapp": c.phone_whatsapp,
                    "document_id": c.document_id,
                    "verified_address_raw": c.address_raw,
                    "verified_address_hint": c.address_hint,
                    "verified_lat": c.lat,
                    "verified_lng": c.lng,
                }
        return None

    def get_slot_availability(
        self,
        zone: str | None,
        priority: Priority,
        date_str: str | None = None,
    ) -> list[dict[str, Any]]:
        """Heurística rápida de cupos por zona, fecha y franja horaria."""
        app_tz = get_app_tz()
        target_date: Date | None = None
        if date_str:
            try:
                target_date = Date.fromisoformat(date_str)
            except ValueError:
                target_date = None

        zone_techs = [
            t
            for t in self.technicians.values()
            if t.status != TechStatus.OFFLINE and (not zone or t.home_zone == zone)
        ]
        if not zone_techs:
            zone_techs = [t for t in self.technicians.values() if t.status != TechStatus.OFFLINE]

        morning_cap_min = len(zone_techs) * 240
        afternoon_cap_min = len(zone_techs) * 240

        def _local_start(o: SimOrder) -> datetime:
            return (
                o.time_window_start.replace(tzinfo=app_tz)
                if o.time_window_start.tzinfo is None
                else o.time_window_start.astimezone(app_tz)
            )

        filtered = [
            o
            for o in self.orders.values()
            if o.state != OrderState.CANCELLED
            and (not zone or o.zone == zone)
            and (target_date is None or _local_start(o).date() == target_date)
        ]

        morning_used = sum(
            o.estimated_duration_min for o in filtered if _local_start(o).hour < 12
        )
        afternoon_used = sum(
            o.estimated_duration_min for o in filtered if _local_start(o).hour >= 12
        )

        slots = [
            {
                "id": "morning",
                "label": "Mañana (8:00 a. m. – 12:00 m.)",
                "start_hour": 8,
                "end_hour": 12,
                "available": morning_used < morning_cap_min or len(zone_techs) == 0,
                "remaining_capacity_min": max(0, morning_cap_min - morning_used),
            },
            {
                "id": "afternoon",
                "label": "Tarde (1:00 p. m. – 5:00 p. m.)",
                "start_hour": 13,
                "end_hour": 17,
                "available": afternoon_used < afternoon_cap_min or len(zone_techs) == 0,
                "remaining_capacity_min": max(0, afternoon_cap_min - afternoon_used),
            },
        ]
        if priority == Priority.VIP_PYME:
            slots.append(
                {
                    "id": "pyme_2h",
                    "label": "Ventana 2h Pyme (9:00 a. m. – 11:00 a. m.)",
                    "start_hour": 9,
                    "end_hour": 11,
                    "available": morning_used < morning_cap_min or len(zone_techs) == 0,
                    "remaining_capacity_min": max(0, morning_cap_min - morning_used),
                }
            )
        return slots

    async def create_order(self, req: CreateOrderIn) -> dict[str, Any]:
        geo = await self.geocoding_service.geocode(
            address_raw=req.address_raw,
            explicit_lat=req.lat,
            explicit_lng=req.lng,
            pin_adjusted=req.pin_adjusted,
        )
        zone = await self.classify_zone_async(geo.lat, geo.lng)
        hints = parse_hints(req.observations, req.address_hint)
        effective_heights = req.requires_heights or hints.suggests_heights
        effective_van = req.requires_van or hints.suggests_van
        priority = resolve_default_priority(req.order_type, req.property_type, req.priority)

        pred = self.duration_predictor.predict(
            order_type=req.order_type,
            requires_heights=effective_heights,
            requires_van=effective_van,
            routers_needed=req.routers_needed,
            observations=req.observations,
            address_hint=req.address_hint,
        )

        self._order_counter += 1
        existing_customer: SimCustomer | None = None
        for c in self.customers.values():
            if c.phone_whatsapp == req.phone_whatsapp or (
                req.document_id and c.document_id == req.document_id
            ):
                existing_customer = c
                break

        if existing_customer is not None:
            # Reutiliza la identidad sin sobrescribir nombre ni dirección verificada
            # desde un formulario público no autenticado.
            cust_id = existing_customer.id
        else:
            cust_id = str(uuid.uuid4())
            self.customers[cust_id] = SimCustomer(
                id=cust_id,
                name=req.customer_name,
                phone_whatsapp=req.phone_whatsapp,
                document_id=req.document_id or "",
                address_raw=req.address_raw,
                address_hint=req.address_hint,
                lat=geo.lat,
                lng=geo.lng,
            )

        order_id = str(uuid.uuid4())
        tracking_code = f"MEC-{self._order_counter}"
        order = SimOrder(
            id=order_id,
            tracking_code=tracking_code,
            customer_id=cust_id,
            customer_name=req.customer_name,
            customer_phone=req.phone_whatsapp,
            order_type=req.order_type,
            property_type=req.property_type,
            priority=priority,
            requires_heights=effective_heights,
            requires_van=effective_van,
            routers_needed=req.routers_needed,
            address_raw=req.address_raw,
            address_hint=req.address_hint,
            observations=req.observations,
            lat=geo.lat,
            lng=geo.lng,
            geo_confidence=geo.confidence,
            zone=zone,
            time_window_start=req.time_window_start,
            time_window_end=req.time_window_end,
            estimated_duration_min=pred.estimated_duration_min,
        )
        self.orders[order_id] = order
        if existing_customer is None:
            await self.repository.upsert_customer(self.customers[cust_id])
        await self.repository.upsert_order(order)

        if geo.confidence == GeoConfidence.MEDIUM:
            self._record_event(
                DispatchEventType.PIN_CHECK_REQUIRED,
                {"order_id": order_id, "tracking_code": tracking_code},
            )
            await self._emit_alert(
                "PIN_CHECK_REQUIRED",
                {
                    "order_id": order_id,
                    "tracking_code": tracking_code,
                    "geo_confidence": geo.confidence.value,
                },
            )
            await self._emit_notification(
                order,
                "PIN_CHECK_LINK",
                f"Hola {req.customer_name}, confirma la ubicación exacta de tu servicio {tracking_code} aquí: /portal/track/{tracking_code}",
            )
        else:
            await self._emit_notification(
                order,
                "ORDER_CREATED",
                f"Hola {req.customer_name}, recibimos tu solicitud {tracking_code}.",
            )

        await realtime_hub.broadcast_console(
            "ORDER_UPDATED",
            self._to_order_out(self.orders[order_id]).model_dump(mode="json"),
        )

        if req.is_urgent_today and self.technicians:
            self._record_event(
                DispatchEventType.URGENT_ORDER_CREATED,
                {"order_id": order_id, "zone": zone, "priority": priority.value},
            )
            await self.run_solver(trigger="URGENT_ORDER_CREATED")

        return {
            "order": self._to_order_out(self.orders[order_id]),
            "tracking_url": f"/portal/track/{tracking_code}",
            "pin_check_required": geo.confidence == GeoConfidence.MEDIUM,
            "detected_hints": hints.matched_hints,
        }

    def get_by_tracking(self, tracking_code: str) -> ServiceOrderOut | None:
        for o in self.orders.values():
            if o.tracking_code == tracking_code:
                return self._to_order_out(o)
        return None

    async def update_pin(self, tracking_code: str, lat: float, lng: float) -> ServiceOrderOut | None:
        for o in self.orders.values():
            if o.tracking_code == tracking_code:
                o.lat = lat
                o.lng = lng
                o.geo_confidence = GeoConfidence.VERIFIED_GPS
                o.zone = await self.classify_zone_async(lat, lng)
                await self.repository.upsert_order(o)
                self._record_event(
                    DispatchEventType.PIN_VERIFIED,
                    {"order_id": o.id, "lat": lat, "lng": lng},
                )
                order_out = self._to_order_out(o)
                await realtime_hub.broadcast_console(
                    "ORDER_UPDATED", order_out.model_dump(mode="json")
                )
                if o.assigned_tech_id:
                    await self._emit_tech_route(o.assigned_tech_id)
                return order_out
        return None

    async def cancel_order(self, order_id: str) -> ServiceOrderOut | None:
        order = self.orders.get(order_id)
        if not order:
            return None
        validate_order_transition(order.state, OrderState.CANCELLED)
        prev_tech = order.assigned_tech_id
        order.state = OrderState.CANCELLED
        order.is_frozen = False
        order.assigned_tech_id = None
        order.sequence_index = None
        order.needs_attention = False
        order.attention_reason = None
        await self.repository.upsert_order(order)
        self._record_event(DispatchEventType.ORDER_CANCELLED, {"order_id": order_id})
        if prev_tech:
            self._reindex_tech_queue(prev_tech)
            self._sync_tech_status(prev_tech)
            await self._emit_tech_route(prev_tech)
            tech = self.technicians.get(prev_tech)
            if tech:
                await realtime_hub.broadcast_console(
                    "TECH_UPDATED", self._to_tech_out(tech).model_dump(mode="json")
                )
        await realtime_hub.broadcast_console(
            "ORDER_UPDATED", self._to_order_out(order).model_dump(mode="json")
        )
        if self.technicians:
            await self.run_solver(trigger="ORDER_CANCELLED")
        return self._to_order_out(order)

    def _reindex_tech_queue(self, tech_id: str) -> None:
        assigned = sorted(
            [
                o
                for o in self.orders.values()
                if o.assigned_tech_id == tech_id and o.state == OrderState.ASSIGNED
            ],
            key=lambda x: (
                x.sequence_index if x.sequence_index is not None else 999,
                x.time_window_start,
            ),
        )
        for idx, o in enumerate(assigned):
            o.sequence_index = idx
            o.is_frozen = is_order_frozen(o.state, o.sequence_index)

    async def manual_assign(self, order_id: str, tech_id: str) -> ServiceOrderOut | None:
        order = self.orders.get(order_id)
        tech = self.technicians.get(tech_id)
        if not order or not tech:
            return None

        if order.state in (OrderState.COMPLETED, OrderState.CANCELLED):
            raise ValueError(f"No se puede asignar una orden en estado '{order.state}'.")
        if order.is_frozen and order.assigned_tech_id and order.assigned_tech_id != tech_id:
            raise ValueError("La orden está congelada y no puede reasignarse manualmente.")
        if order.state != OrderState.ASSIGNED:
            validate_order_transition(order.state, OrderState.ASSIGNED)
        if tech.status == TechStatus.OFFLINE:
            raise ValueError("El técnico seleccionado está fuera de turno (offline).")
        if order.requires_heights and not tech.has_heights_cert:
            raise ValueError("El técnico no cuenta con certificado de trabajo en alturas.")
        if order.requires_van and tech.vehicle_type != VehicleType.CAMIONETA:
            raise ValueError("La orden requiere camioneta.")

        current_used = sum(
            o.routers_needed
            for o in self.orders.values()
            if o.assigned_tech_id == tech_id
            and o.id != order.id
            and o.state != OrderState.CANCELLED
        )
        if current_used + order.routers_needed > tech.max_routers:
            raise ValueError(
                f"Capacidad de routers excedida ({current_used + order.routers_needed}/{tech.max_routers})."
            )

        prev_tech_id = order.assigned_tech_id
        prev_state = order.state
        existing_seq = [
            o.sequence_index
            for o in self.orders.values()
            if o.assigned_tech_id == tech_id
            and o.id != order.id
            and o.state == OrderState.ASSIGNED
            and o.sequence_index is not None
        ]
        next_seq = (max(existing_seq) + 1) if existing_seq else 0
        order.assigned_tech_id = tech_id
        order.state = OrderState.ASSIGNED
        order.sequence_index = next_seq
        order.is_frozen = is_order_frozen(order.state, order.sequence_index)
        order.needs_attention = False
        order.attention_reason = None

        if prev_tech_id and prev_tech_id != tech_id:
            self._reindex_tech_queue(prev_tech_id)
            await self._emit_tech_route(prev_tech_id)
        self._reindex_tech_queue(tech_id)
        await self.repository.upsert_orders_batch(list(self.orders.values()))

        self._record_event(
            DispatchEventType.STATUS_CHANGED,
            {
                "order_id": order.id,
                "tech_id": tech_id,
                "from_state": prev_state.value,
                "to_state": OrderState.ASSIGNED.value,
                "manual": True,
            },
        )
        order_out = self._to_order_out(order)
        await self.repository.upsert_order(order)
        if tech_id and tech_id in self.technicians:
            await self.repository.upsert_technician(self.technicians[tech_id])
        await realtime_hub.broadcast_console("ORDER_UPDATED", order_out.model_dump(mode="json"))
        await self._emit_tech_route(tech_id)
        return order_out

    async def record_gps_ping(
        self,
        tech_id: str,
        lat: float,
        lng: float,
        accuracy_m: float | None = None,
    ) -> dict[str, Any] | None:
        tech = self.technicians.get(tech_id)
        if not tech:
            return None

        now_mono = monotonic_time.monotonic()
        now_iso = datetime.now(timezone.utc).isoformat()
        last = self._last_gps_ping.get(tech_id)
        if last is not None:
            last_mono, last_lat, last_lng = last
            elapsed_s = now_mono - last_mono
            dist_m = _haversine_m(last_lat, last_lng, lat, lng)
            if elapsed_s < 2.0 and dist_m < 3.0:
                return {
                    "accepted": True,
                    "deduplicated": True,
                    "tech_id": tech_id,
                    "lat": tech.current_lat,
                    "lng": tech.current_lng,
                    "updated_at": self._tech_location_updated_at.get(tech_id, now_iso),
                }

        tech.current_lat = lat
        tech.current_lng = lng
        self._last_gps_ping[tech_id] = (now_mono, lat, lng)
        self._tech_location_updated_at[tech_id] = now_iso
        self._tech_accuracy_m[tech_id] = accuracy_m

        payload = {
            "tech_id": tech_id,
            "lat": lat,
            "lng": lng,
            "accuracy_m": accuracy_m,
            "updated_at": now_iso,
        }
        await self.redis_manager.set_tech_gps(tech_id, payload)
        await self.repository.upsert_technician(tech)
        await realtime_hub.broadcast_console("GPS_PING", payload)
        return {"accepted": True, "deduplicated": False, **payload}

    async def set_tech_status(
        self, tech_id: str, target_status: TechStatus
    ) -> TechnicianOut | None:
        tech = self.technicians.get(tech_id)
        if not tech:
            return None
        has_active = any(
            o.assigned_tech_id == tech_id and o.state in ACTIVE_ORDER_STATES
            for o in self.orders.values()
        )
        if has_active and target_status in (TechStatus.IDLE, TechStatus.ON_LUNCH, TechStatus.OFFLINE):
            raise ValueError(
                "No se puede cambiar a ese estado mientras el técnico tiene una orden activa."
            )
        tech.status = target_status
        await self.repository.upsert_technician(tech)
        tech_out = self._to_tech_out(tech)
        await realtime_hub.broadcast_console("TECH_UPDATED", tech_out.model_dump(mode="json"))
        return tech_out

    async def update_order_status(
        self,
        order_id: str,
        target_state: OrderState,
        lat: float | None = None,
        lng: float | None = None,
        accuracy_m: float | None = None,
    ) -> ServiceOrderOut | None:
        order = self.orders.get(order_id)
        if not order:
            return None
        if target_state == OrderState.CANCELLED:
            return await self.cancel_order(order_id)

        validate_order_transition(order.state, target_state)
        if target_state == OrderState.EN_ROUTE and order.assigned_tech_id:
            other_active = any(
                o.id != order.id
                and o.assigned_tech_id == order.assigned_tech_id
                and o.state in ACTIVE_ORDER_STATES
                for o in self.orders.values()
            )
            if other_active:
                raise ValueError(
                    "El técnico ya tiene otra orden activa. Complétala antes de iniciar una nueva ruta."
                )
        prev_state = order.state
        now_local = datetime.now(get_app_tz())

        order.state = target_state
        if target_state == OrderState.EN_ROUTE:
            order.sequence_index = None
            order.is_frozen = True
            if order.assigned_tech_id:
                self._reindex_tech_queue(order.assigned_tech_id)
            await self._emit_notification(
                order,
                "TECH_EN_ROUTE",
                f"Hola {order.customer_name}, tu técnico va en camino para la orden {order.tracking_code}.",
            )
        elif target_state == OrderState.ON_SITE:
            order.sequence_index = None
            order.is_frozen = True
            order.actual_start_at = order.actual_start_at or now_local
            if lat is not None and lng is not None:
                order.lat = lat
                order.lng = lng
                order.geo_confidence = GeoConfidence.VERIFIED_GPS
                order.zone = await self.classify_zone_async(lat, lng)
                if order.assigned_tech_id:
                    await self.record_gps_ping(order.assigned_tech_id, lat, lng, accuracy_m)
        elif target_state == OrderState.COMPLETED:
            order.actual_end_at = now_local
            order.sequence_index = None
            order.is_frozen = False
            order.needs_attention = False
            order.attention_reason = None
            if order.assigned_tech_id:
                self._reindex_tech_queue(order.assigned_tech_id)
            await self._emit_notification(
                order,
                "ORDER_COMPLETED",
                f"Hola {order.customer_name}, tu servicio {order.tracking_code} fue completado. ¡Gracias por elegir MeConecta!",
            )

        tech_id = order.assigned_tech_id
        if tech_id:
            self._sync_tech_status(tech_id)
            tech = self.technicians.get(tech_id)
            if tech:
                await realtime_hub.broadcast_console(
                    "TECH_UPDATED", self._to_tech_out(tech).model_dump(mode="json")
                )

        self._record_event(
            DispatchEventType.STATUS_CHANGED,
            {
                "order_id": order.id,
                "tech_id": tech_id,
                "from_state": prev_state.value,
                "to_state": target_state.value,
            },
        )
        order_out = self._to_order_out(order)
        await self.repository.upsert_order(order)
        if tech_id and tech_id in self.technicians:
            await self.repository.upsert_technician(self.technicians[tech_id])
        await realtime_hub.broadcast_console("ORDER_UPDATED", order_out.model_dump(mode="json"))
        if tech_id:
            await self._emit_tech_route(tech_id)
        return order_out

    async def report_order_delay(
        self,
        order_id: str,
        extra_min_hint: int | None = None,
    ) -> dict[str, Any] | None:
        order = self.orders.get(order_id)
        if not order:
            return None
        if order.state in (OrderState.COMPLETED, OrderState.CANCELLED, OrderState.PENDING):
            raise ValueError(f"No se puede reportar retraso en estado '{order.state}'.")
        if order.state == OrderState.ASSIGNED and order.assigned_tech_id:
            other_active = any(
                o.id != order.id
                and o.assigned_tech_id == order.assigned_tech_id
                and o.state in ACTIVE_ORDER_STATES
                for o in self.orders.values()
            )
            if other_active:
                raise ValueError(
                    "El técnico ya tiene otra orden activa en curso."
                )

        extra = extra_min_hint if extra_min_hint is not None else 45
        order.estimated_duration_min += extra
        order.state = OrderState.DELAYED
        order.sequence_index = None
        order.is_frozen = True
        if extra_min_hint is None:
            order.needs_attention = True
            order.attention_reason = "Técnico reportó retraso sin tiempo estimado"
        if order.assigned_tech_id and order.assigned_tech_id in self.technicians:
            tech = self.technicians[order.assigned_tech_id]
            tech.status = TechStatus.DELAYED
            self._reindex_tech_queue(tech.id)
            await realtime_hub.broadcast_console(
                "TECH_UPDATED", self._to_tech_out(tech).model_dump(mode="json")
            )

        payload = {
            "order_id": order.id,
            "tracking_code": order.tracking_code,
            "tech_id": order.assigned_tech_id,
            "extra_min_hint": extra_min_hint,
        }
        self._record_event(DispatchEventType.TECH_DELAY_REPORTED, payload)
        await self._emit_alert("TECH_DELAY_REPORTED", payload)
        if order.needs_attention:
            await self._emit_alert(
                "NEEDS_ATTENTION",
                {
                    "order_id": order.id,
                    "tracking_code": order.tracking_code,
                    "reason": order.attention_reason,
                },
            )
        await self._emit_notification(
            order,
            "ETA_UPDATED",
            f"Hola {order.customer_name}, tu servicio {order.tracking_code} presenta un retraso estimado de +{extra} min. Estamos ajustando la ruta.",
        )
        await realtime_hub.broadcast_console(
            "ORDER_UPDATED", self._to_order_out(order).model_dump(mode="json")
        )
        await self.repository.upsert_order(order)
        plan_res = await self.run_solver(trigger="TECH_DELAY_REPORTED", enforce_cooldown=True)
        return {"order": self._to_order_out(order), "reoptimization": plan_res}

    async def run_watchdog_tick(
        self, reference_now: datetime | None = None
    ) -> list[str]:
        """Evalúa órdenes en sitio y dispara alerta + reoptimización si exceden umbral."""
        settings = get_settings()
        app_tz = get_app_tz()
        now = reference_now or datetime.now(app_tz)
        if now.tzinfo is None:
            now = now.replace(tzinfo=app_tz)

        triggered_ids: list[str] = []
        for order in list(self.orders.values()):
            if order.state != OrderState.ON_SITE or order.actual_start_at is None:
                continue
            started = order.actual_start_at
            if started.tzinfo is None:
                started = started.replace(tzinfo=app_tz)
            elapsed_min = (now - started).total_seconds() / 60.0
            threshold = max(
                order.estimated_duration_min * settings.watchdog_dwell_multiplier,
                order.estimated_duration_min + settings.watchdog_dwell_min_margin,
            )
            if elapsed_min > threshold:
                order.state = OrderState.DELAYED
                order.is_frozen = True
                if not order.needs_attention:
                    order.needs_attention = True
                    order.attention_reason = (
                        f"Permanencia excedida ({int(elapsed_min)} min vs {order.estimated_duration_min} min estimados)"
                    )
                if order.assigned_tech_id and order.assigned_tech_id in self.technicians:
                    tech = self.technicians[order.assigned_tech_id]
                    tech.status = TechStatus.DELAYED
                    await realtime_hub.broadcast_console(
                        "TECH_UPDATED", self._to_tech_out(tech).model_dump(mode="json")
                    )
                payload = {
                    "order_id": order.id,
                    "tracking_code": order.tracking_code,
                    "tech_id": order.assigned_tech_id,
                    "elapsed_min": round(elapsed_min, 1),
                    "estimated_min": order.estimated_duration_min,
                }
                self._record_event(DispatchEventType.DWELL_THRESHOLD_EXCEEDED, payload)
                await self._emit_alert("DWELL_THRESHOLD_EXCEEDED", payload)
                await realtime_hub.broadcast_console(
                    "ORDER_UPDATED", self._to_order_out(order).model_dump(mode="json")
                )
                await self.repository.upsert_order(order)
                triggered_ids.append(order.id)

        if triggered_ids and self.technicians:
            await self.run_solver(
                trigger="DWELL_THRESHOLD_EXCEEDED",
                reference_now=now,
                enforce_cooldown=True,
            )
        return triggered_ids

    async def inject_event(self, req: InjectEventIn) -> PlanResultOut | DispatchStateOut:
        if req.event_type == "NEW_TECH":
            settings = get_settings()
            tid = str(uuid.uuid4())
            self.technicians[tid] = SimTechnician(
                id=tid,
                name=f"Técnico Refuerzo {len(self.technicians) + 1}",
                vehicle_type=VehicleType.MOTO,
                has_heights_cert=True,
                max_routers=6,
                home_zone=req.zone or "sabaneta",
                shift_start=time(8, 0),
                shift_end=time(17, 0),
                lunch_start=time(12, 30),
                lunch_duration_min=60,
                start_lat=settings.depot_lat,
                start_lng=settings.depot_lng,
                current_lat=settings.depot_lat,
                current_lng=settings.depot_lng,
                status=TechStatus.IDLE,
            )
            await self.repository.upsert_technician(self.technicians[tid])
            return await self.run_solver(trigger="NEW_TECH")

        if req.event_type == "TECH_DELAY_REPORTED" and req.order_id:
            res = await self.report_order_delay(req.order_id, req.extra_min_hint)
            if res is not None:
                return res["reoptimization"]
            return self.get_state()

        if req.event_type == "ORDER_CANCELLED" and req.order_id:
            await self.cancel_order(req.order_id)
            return self.get_state()

        if req.event_type == "URGENT_ORDER_CREATED":
            zone_code = req.zone or "sabaneta"
            zone_def = next((z for z in INITIAL_ZONES if z.code == zone_code), INITIAL_ZONES[0])
            now = datetime.now(get_app_tz()).replace(hour=9, minute=0, second=0, microsecond=0)
            await self.create_order(
                CreateOrderIn(
                    customer_name="Pyme Urgente Simulada",
                    phone_whatsapp="+573009998877",
                    order_type=OrderType.SUPPORT,
                    property_type=PropertyType.LOCAL_PYME,
                    priority=Priority.VIP_PYME,
                    address_raw=f"Calle Principal, {zone_def.name}",
                    address_hint="Urgente simulado",
                    lat=zone_def.center_lat,
                    lng=zone_def.center_lng,
                    pin_adjusted=True,
                    time_window_start=now,
                    time_window_end=now + timedelta(hours=2),
                    is_urgent_today=True,
                )
            )
            return self.get_state()

        return self.get_state()


store_service = DispatchStoreService()
