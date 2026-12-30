import asyncio
import json
import logging
import time as monotonic_time
import uuid
from datetime import datetime, timezone
from typing import Any, Optional

from sqlalchemy import func, select, text
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from core.database import AsyncSessionLocal
from domain.enums import (
    GeoConfidence,
    OrderState,
    OrderType,
    Priority,
    PropertyType,
    TechStatus,
    VehicleType,
)
from domain.models import (
    Customer,
    DispatchEvent,
    GeocodingCache,
    NotificationLog,
    ServiceOrder,
    Technician,
    Zone,
)
from domain.zones_data import INITIAL_ZONES
from simulator.generator import SimCustomer, SimOrder, SimTechnician

logger = logging.getLogger(__name__)


class DispatchRepository:
    """
    Repositorio asíncrono PostgreSQL/PostGIS con circuit breaker.
    Si Postgres no está disponible (tests unitarios o dev sin Docker),
    degrada de forma segura sin interrumpir la operación en memoria.
    """

    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession] | None = None,
        offline_mode: bool = False,
    ) -> None:
        self._session_factory = session_factory or AsyncSessionLocal
        self.offline_mode = offline_mode
        self._retry_after: float = 0.0

    def _can_try(self) -> bool:
        return (not self.offline_mode) and monotonic_time.monotonic() >= self._retry_after

    def _mark_down(self, exc: Exception) -> None:
        logger.debug("PostgreSQL no disponible temporalmente: %s", exc)
        self._retry_after = monotonic_time.monotonic() + 15.0

    async def check_connection(self) -> bool:
        if not self._can_try():
            return False
        try:
            async def _ping() -> bool:
                async with self._session_factory() as session:
                    await session.execute(text("SELECT 1"))
                return True

            return await asyncio.wait_for(_ping(), timeout=1.2)
        except Exception as exc:
            self._mark_down(exc)
            return False

    async def ensure_zones_seeded(self) -> bool:
        """Si la tabla PostGIS `zones` está vacía, inserta los 6 polígonos iniciales."""
        if not self._can_try():
            return False
        try:
            async with self._session_factory() as session:
                count = await session.scalar(select(func.count()).select_from(Zone))
                if count and count >= len(INITIAL_ZONES):
                    return True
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
                for z in INITIAL_ZONES:
                    await session.execute(
                        sql,
                        {
                            "code": z.code,
                            "name": z.name,
                            "geojson": json.dumps(
                                {"type": "Polygon", "coordinates": [z.coordinates]}
                            ),
                            "center_lat": z.center_lat,
                            "center_lng": z.center_lng,
                            "historical_avg_min": z.historical_avg_min,
                        },
                    )
                await session.commit()
                return True
        except Exception as exc:
            self._mark_down(exc)
            return False

    async def classify_zone_postgis(self, lat: float, lng: float) -> tuple[bool, Optional[str]]:
        """
        Clasifica (lat, lng) en su zona usando PostGIS ST_Covers.
        Retorna (consultado_ok, zone_code). Si consultado_ok=False, el caller debe usar Shapely.
        """
        if not self._can_try():
            return False, None
        try:
            sql = text(
                """
                SELECT code
                FROM zones
                WHERE ST_Covers(polygon, ST_SetSRID(ST_MakePoint(:lng, :lat), 4326))
                LIMIT 1
                """
            )
            async with self._session_factory() as session:
                res = await session.execute(sql, {"lat": lat, "lng": lng})
                row = res.first()
                return True, (str(row[0]) if row else None)
        except Exception as exc:
            self._mark_down(exc)
            return False, None

    async def get_zones_geojson(self) -> Optional[dict[str, Any]]:
        """Obtiene la FeatureCollection GeoJSON de `zones` desde PostGIS."""
        if not self._can_try():
            return None
        try:
            sql = text(
                """
                SELECT code, name, center_lat, center_lng, historical_avg_min,
                       ST_AsGeoJSON(polygon) AS geom_json
                FROM zones
                ORDER BY code
                """
            )
            async with self._session_factory() as session:
                rows = (await session.execute(sql)).mappings().all()
                if not rows:
                    return None
                features = [
                    {
                        "type": "Feature",
                        "properties": {
                            "code": r["code"],
                            "name": r["name"],
                            "center_lat": r["center_lat"],
                            "center_lng": r["center_lng"],
                            "historical_avg_min": r["historical_avg_min"],
                        },
                        "geometry": json.loads(r["geom_json"]),
                    }
                    for r in rows
                ]
                return {"type": "FeatureCollection", "features": features}
        except Exception as exc:
            self._mark_down(exc)
            return None

    async def get_cached_geocode(
        self, query_normalized: str
    ) -> Optional[tuple[float, float, str]]:
        """Busca una dirección normalizada en la tabla `geocoding_cache`."""
        if not self._can_try():
            return None
        try:
            async with self._session_factory() as session:
                row = await session.get(GeocodingCache, query_normalized)
                if row is None:
                    return None
                return row.lat, row.lng, row.source
        except Exception as exc:
            self._mark_down(exc)
            return None

    async def save_cached_geocode(
        self, query_normalized: str, lat: float, lng: float, source: str
    ) -> bool:
        """Guarda o actualiza una entrada en la tabla `geocoding_cache`."""
        if not self._can_try():
            return False
        try:
            stmt = pg_insert(GeocodingCache).values(
                query_normalized=query_normalized,
                lat=lat,
                lng=lng,
                source=source,
                created_at=datetime.now(timezone.utc),
            )
            stmt = stmt.on_conflict_do_update(
                index_elements=["query_normalized"],
                set_={
                    "lat": stmt.excluded.lat,
                    "lng": stmt.excluded.lng,
                    "source": stmt.excluded.source,
                },
            )
            async with self._session_factory() as session:
                await session.execute(stmt)
                await session.commit()
            return True
        except Exception as exc:
            self._mark_down(exc)
            return False

    async def load_snapshot(
        self,
    ) -> Optional[
        tuple[
            list[SimTechnician],
            list[SimCustomer],
            list[SimOrder],
            list[dict[str, Any]],
            list[dict[str, Any]],
        ]
    ]:
        """Carga el estado operativo persistido en PostgreSQL al iniciar el servicio."""
        if not self._can_try():
            return None
        try:
            async with self._session_factory() as session:
                tech_rows = (await session.execute(select(Technician))).scalars().all()
                cust_rows = (await session.execute(select(Customer))).scalars().all()
                order_rows = (await session.execute(select(ServiceOrder))).scalars().all()
                event_rows = (
                    await session.execute(
                        select(DispatchEvent).order_by(DispatchEvent.timestamp.desc()).limit(200)
                    )
                ).scalars().all()
                notif_rows = (
                    await session.execute(
                        select(NotificationLog).order_by(NotificationLog.created_at.desc()).limit(200)
                    )
                ).scalars().all()

            cust_by_id = {str(c.id): c for c in cust_rows}

            techs = [
                SimTechnician(
                    id=str(t.id),
                    name=t.name,
                    vehicle_type=VehicleType(t.vehicle_type),
                    has_heights_cert=t.has_heights_cert,
                    max_routers=t.max_routers,
                    home_zone=t.home_zone,
                    shift_start=t.shift_start,
                    shift_end=t.shift_end,
                    lunch_start=t.lunch_start,
                    lunch_duration_min=t.lunch_duration_min,
                    start_lat=t.start_lat,
                    start_lng=t.start_lng,
                    current_lat=t.current_lat if t.current_lat is not None else t.start_lat,
                    current_lng=t.current_lng if t.current_lng is not None else t.start_lng,
                    status=TechStatus(t.status),
                    speed_factor=t.speed_factor,
                )
                for t in tech_rows
            ]

            custs = [
                SimCustomer(
                    id=str(c.id),
                    name=c.name,
                    phone_whatsapp=c.phone_whatsapp,
                    document_id=c.document_id or "",
                    address_raw=c.verified_address_raw or "",
                    address_hint=c.verified_address_hint or "",
                    lat=c.verified_lat or 0.0,
                    lng=c.verified_lng or 0.0,
                )
                for c in cust_rows
            ]

            orders = []
            for o in order_rows:
                cust = cust_by_id.get(str(o.customer_id))
                orders.append(
                    SimOrder(
                        id=str(o.id),
                        tracking_code=o.tracking_code,
                        customer_id=str(o.customer_id),
                        customer_name=cust.name if cust else "Cliente",
                        customer_phone=cust.phone_whatsapp if cust else "",
                        order_type=OrderType(o.order_type),
                        property_type=PropertyType(o.property_type) if o.property_type else None,
                        priority=Priority(o.priority),
                        requires_heights=o.requires_heights,
                        requires_van=o.requires_van,
                        routers_needed=o.routers_needed,
                        address_raw=o.address_raw,
                        address_hint=o.address_hint,
                        observations=o.observations,
                        lat=o.lat,
                        lng=o.lng,
                        geo_confidence=GeoConfidence(o.geo_confidence),
                        zone=o.zone,
                        time_window_start=o.time_window_start,
                        time_window_end=o.time_window_end,
                        estimated_duration_min=o.estimated_duration_min,
                        state=OrderState(o.state),
                        assigned_tech_id=str(o.assigned_tech_id) if o.assigned_tech_id else None,
                        sequence_index=o.sequence_index,
                        is_frozen=o.is_frozen,
                        scheduled_start_at=o.scheduled_start_at,
                        scheduled_end_at=o.scheduled_end_at,
                        actual_start_at=o.actual_start_at,
                        actual_end_at=o.actual_end_at,
                        needs_attention=o.needs_attention,
                        attention_reason=o.attention_reason,
                    )
                )

            events = [
                {
                    "event_id": str(ev.event_id),
                    "timestamp": ev.timestamp.isoformat(),
                    "event_type": ev.event_type,
                    "payload": ev.payload,
                }
                for ev in event_rows
            ]
            notifications = [
                {
                    "id": str(n.id),
                    "order_id": str(n.order_id) if n.order_id else None,
                    "customer_id": str(n.customer_id) if n.customer_id else None,
                    "channel": n.channel,
                    "event_type": n.event_type,
                    "message": n.message,
                    "payload": n.payload,
                    "status": n.status,
                    "created_at": n.created_at.isoformat(),
                }
                for n in notif_rows
            ]
            return techs, custs, orders, events, notifications
        except Exception as exc:
            self._mark_down(exc)
            return None

    async def upsert_technician(self, t: SimTechnician) -> None:
        if not self._can_try():
            return
        try:
            async with self._session_factory() as session:
                await session.merge(
                    Technician(
                        id=uuid.UUID(t.id),
                        name=t.name,
                        vehicle_type=t.vehicle_type.value,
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
                        status=t.status.value,
                        speed_factor=t.speed_factor,
                    )
                )
                await session.commit()
        except Exception as exc:
            self._mark_down(exc)

    async def upsert_customer(self, c: SimCustomer) -> None:
        if not self._can_try():
            return
        try:
            async with self._session_factory() as session:
                await session.merge(
                    Customer(
                        id=uuid.UUID(c.id),
                        name=c.name,
                        phone_whatsapp=c.phone_whatsapp,
                        document_id=c.document_id or None,
                        verified_address_raw=c.address_raw or None,
                        verified_address_hint=c.address_hint or None,
                        verified_lat=c.lat,
                        verified_lng=c.lng,
                        verified_at=datetime.now(timezone.utc),
                    )
                )
                await session.commit()
        except Exception as exc:
            self._mark_down(exc)

    async def upsert_order(self, o: SimOrder) -> None:
        if not self._can_try():
            return
        try:
            async with self._session_factory() as session:
                await session.merge(self._to_order_model(o))
                await session.commit()
        except Exception as exc:
            self._mark_down(exc)

    async def upsert_orders_batch(self, orders: list[SimOrder]) -> None:
        if not self._can_try() or not orders:
            return
        try:
            async with self._session_factory() as session:
                for o in orders:
                    await session.merge(self._to_order_model(o))
                await session.commit()
        except Exception as exc:
            self._mark_down(exc)

    async def insert_event(self, ev: dict[str, Any]) -> None:
        if not self._can_try():
            return
        try:
            async with self._session_factory() as session:
                await session.merge(
                    DispatchEvent(
                        event_id=uuid.UUID(ev["event_id"]),
                        timestamp=datetime.fromisoformat(ev["timestamp"]),
                        event_type=ev["event_type"],
                        payload=ev.get("payload", {}),
                    )
                )
                await session.commit()
        except Exception as exc:
            self._mark_down(exc)

    async def insert_notification(self, n: dict[str, Any]) -> None:
        if not self._can_try():
            return
        try:
            async with self._session_factory() as session:
                await session.merge(
                    NotificationLog(
                        id=uuid.UUID(n["id"]),
                        order_id=uuid.UUID(n["order_id"]) if n.get("order_id") else None,
                        customer_id=uuid.UUID(n["customer_id"]) if n.get("customer_id") else None,
                        channel=n.get("channel", "whatsapp_sim"),
                        event_type=n["event_type"],
                        message=n["message"],
                        payload=n.get("payload", {}),
                        status=n.get("status", "simulated"),
                        created_at=datetime.fromisoformat(n["created_at"]),
                    )
                )
                await session.commit()
        except Exception as exc:
            self._mark_down(exc)

    async def replace_seed_data(
        self,
        techs: list[SimTechnician],
        custs: list[SimCustomer],
        orders: list[SimOrder],
    ) -> None:
        """Persiste de forma atómica un escenario semilla del simulador en PostgreSQL."""
        if not self._can_try():
            return
        try:
            async with self._session_factory() as session:
                await session.execute(text("DELETE FROM notification_logs"))
                await session.execute(text("DELETE FROM dispatch_events"))
                await session.execute(text("DELETE FROM service_orders"))
                await session.execute(text("DELETE FROM customers"))
                await session.execute(text("DELETE FROM technicians"))
                for t in techs:
                    session.add(
                        Technician(
                            id=uuid.UUID(t.id),
                            name=t.name,
                            vehicle_type=t.vehicle_type.value,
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
                            status=t.status.value,
                            speed_factor=t.speed_factor,
                        )
                    )
                for c in custs:
                    session.add(
                        Customer(
                            id=uuid.UUID(c.id),
                            name=c.name,
                            phone_whatsapp=c.phone_whatsapp,
                            document_id=c.document_id or None,
                            verified_address_raw=c.address_raw or None,
                            verified_address_hint=c.address_hint or None,
                            verified_lat=c.lat,
                            verified_lng=c.lng,
                            verified_at=datetime.now(timezone.utc),
                        )
                    )
                for o in orders:
                    session.add(self._to_order_model(o))
                await session.commit()
        except Exception as exc:
            self._mark_down(exc)

    @staticmethod
    def _to_order_model(o: SimOrder) -> ServiceOrder:
        return ServiceOrder(
            id=uuid.UUID(o.id),
            tracking_code=o.tracking_code,
            customer_id=uuid.UUID(o.customer_id),
            order_type=o.order_type.value,
            property_type=o.property_type.value if o.property_type else None,
            priority=o.priority.value,
            requires_heights=o.requires_heights,
            requires_van=o.requires_van,
            routers_needed=o.routers_needed,
            address_raw=o.address_raw,
            address_hint=o.address_hint,
            observations=o.observations,
            lat=o.lat,
            lng=o.lng,
            geo_confidence=o.geo_confidence.value,
            zone=o.zone,
            time_window_start=o.time_window_start,
            time_window_end=o.time_window_end,
            estimated_duration_min=o.estimated_duration_min,
            scheduled_start_at=o.scheduled_start_at,
            scheduled_end_at=o.scheduled_end_at,
            actual_start_at=o.actual_start_at,
            actual_end_at=o.actual_end_at,
            state=o.state.value,
            assigned_tech_id=uuid.UUID(o.assigned_tech_id) if o.assigned_tech_id else None,
            sequence_index=o.sequence_index,
            is_frozen=o.is_frozen,
            needs_attention=o.needs_attention,
            attention_reason=o.attention_reason,
        )
