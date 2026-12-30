import random
import uuid
from dataclasses import dataclass
from datetime import datetime, time, timedelta

from core.config import get_app_tz, get_settings
from domain.enums import (
    GeoConfidence,
    OrderState,
    OrderType,
    Priority,
    PropertyType,
    TechStatus,
    VehicleType,
)
from domain.rules import estimate_duration_fallback
from domain.zones_data import INITIAL_ZONES, classify_zone


@dataclass
class SimTechnician:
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
    current_lat: float
    current_lng: float
    status: TechStatus
    speed_factor: float = 1.0


@dataclass
class SimCustomer:
    id: str
    name: str
    phone_whatsapp: str
    document_id: str
    address_raw: str
    address_hint: str
    lat: float
    lng: float


@dataclass
class SimOrder:
    id: str
    tracking_code: str
    customer_id: str
    customer_name: str
    customer_phone: str
    order_type: OrderType
    property_type: PropertyType | None
    priority: Priority
    requires_heights: bool
    requires_van: bool
    routers_needed: int
    address_raw: str
    address_hint: str
    observations: str | None
    lat: float
    lng: float
    geo_confidence: GeoConfidence
    zone: str | None
    time_window_start: datetime
    time_window_end: datetime
    estimated_duration_min: int
    state: OrderState = OrderState.PENDING
    assigned_tech_id: str | None = None
    sequence_index: int | None = None
    is_frozen: bool = False
    scheduled_start_at: datetime | None = None
    scheduled_end_at: datetime | None = None
    actual_start_at: datetime | None = None
    actual_end_at: datetime | None = None
    needs_attention: bool = False
    attention_reason: str | None = None


_SAMPLE_ADDRESSES: dict[str, list[tuple[str, str]]] = {
    "sabaneta": [
        ("Calle 75 Sur # 43A-20, Sabaneta", "Frente al Parque de Sabaneta"),
        ("Carrera 45 # 71 Sur-15, Sabaneta", "Edificio de ladrillo rojo, portería 1"),
        ("Calle 67 Sur # 48-30, Aves María, Sabaneta", "Al lado de la panadería"),
        ("Carrera 43A # 60 Sur-50, Vegas, Sabaneta", "Local esquina primer piso"),
        ("Calle 77 Sur # 40-12, La Doctora, Sabaneta", "Casa portón café, 3er piso"),
    ],
    "envigado": [
        ("Calle 37 Sur # 43-18, Envigado", "Cerca al parque principal"),
        ("Carrera 43A # 32 Sur-40, Envigado", "Torre B apartamento 402"),
    ],
    "itagui": [
        ("Calle 50 # 49-22, Itagüí", "A dos cuadras del parque"),
        ("Carrera 52 # 44-10, Itagüí", "Bodega portón azul"),
    ],
    "la_estrella": [
        ("Carrera 60 # 79 Sur-30, La Estrella", "Frente a la iglesia"),
    ],
    "el_poblado": [
        ("Calle 10 # 41-35, El Poblado", "Local Pyme segundo nivel"),
    ],
    "laureles": [
        ("Circular 4 # 70-18, Laureles", "Primer parque, edificio blanco"),
    ],
}

_TECH_NAMES = [
    "Carlos Ramírez",
    "Andrés Montoya",
    "Julián Restrepo",
    "Mateo Gómez",
    "Sebastián Vélez",
    "Camila Ríos",
]


def _random_point_in_zone(rng: random.Random, zone_code: str) -> tuple[float, float]:
    zone = next(z for z in INITIAL_ZONES if z.code == zone_code)
    lngs = [p[0] for p in zone.coordinates]
    lats = [p[1] for p in zone.coordinates]
    min_lng, max_lng = min(lngs), max(lngs)
    min_lat, max_lat = min(lats), max(lats)
    # Margen interior para caer limpio dentro del polígono
    lat = rng.uniform(min_lat + 0.003, max_lat - 0.003)
    lng = rng.uniform(min_lng + 0.003, max_lng - 0.003)
    return round(lat, 6), round(lng, 6)


def generate_synthetic_scenario(
    num_techs: int = 4,
    num_orders: int = 12,
    seed: int = 42,
    reference_date: datetime | None = None,
) -> tuple[list[SimTechnician], list[SimCustomer], list[SimOrder]]:
    """
    Genera flota y órdenes sintéticas centradas en Sabaneta y el sur/occidente
    del Valle de Aburrá para validar restricciones y rutas en Fase 1/2.
    """
    rng = random.Random(seed)
    settings = get_settings()
    app_tz = get_app_tz()
    ref = reference_date
    if ref is None:
        ref = datetime.now(app_tz)
    elif ref.tzinfo is None:
        ref = ref.replace(tzinfo=app_tz)
    else:
        ref = ref.astimezone(app_tz)
    base_day = ref.replace(hour=0, minute=0, second=0, microsecond=0)

    zone_weights = [
        "sabaneta",
        "sabaneta",
        "sabaneta",
        "envigado",
        "itagui",
        "la_estrella",
        "el_poblado",
        "laureles",
    ]

    technicians: list[SimTechnician] = []
    for i in range(num_techs):
        is_van = i == (num_techs - 1) and num_techs >= 3
        vehicle_type = VehicleType.CAMIONETA if is_van else VehicleType.MOTO
        home_zone = "sabaneta" if i < 2 else zone_weights[i % len(zone_weights)]
        lunch_minute = 0 if i % 2 == 0 else 30
        lunch_hour = 12 if i % 2 == 0 else 12
        technicians.append(
            SimTechnician(
                id=str(uuid.uuid5(uuid.NAMESPACE_DNS, f"tech-{seed}-{i}")),
                name=_TECH_NAMES[i % len(_TECH_NAMES)],
                vehicle_type=vehicle_type,
                has_heights_cert=(i % 2 == 0 or is_van),
                max_routers=12 if is_van else 6,
                home_zone=home_zone,
                shift_start=time(8, 0),
                shift_end=time(17, 0),
                lunch_start=time(lunch_hour, lunch_minute),
                lunch_duration_min=60,
                start_lat=settings.depot_lat,
                start_lng=settings.depot_lng,
                current_lat=settings.depot_lat,
                current_lng=settings.depot_lng,
                status=TechStatus.IDLE,
                speed_factor=1.0,
            )
        )

    customers: list[SimCustomer] = []
    orders: list[SimOrder] = []

    for idx in range(num_orders):
        zone_code = zone_weights[idx % len(zone_weights)]
        lat, lng = _random_point_in_zone(rng, zone_code)
        detected_zone = classify_zone(lat, lng) or zone_code
        addr_raw, addr_hint = rng.choice(_SAMPLE_ADDRESSES[zone_code])

        cust_id = str(uuid.uuid5(uuid.NAMESPACE_DNS, f"cust-{seed}-{idx}"))
        doc_id = f"1036{100000 + idx}"
        phone = f"+57300{2000000 + idx}"
        cust_name = f"Cliente Prueba {idx + 1}"
        customers.append(
            SimCustomer(
                id=cust_id,
                name=cust_name,
                phone_whatsapp=phone,
                document_id=doc_id,
                address_raw=addr_raw,
                address_hint=addr_hint,
                lat=lat,
                lng=lng,
            )
        )

        order_type = [OrderType.INSTALLATION, OrderType.SUPPORT, OrderType.RELOCATION][idx % 3]
        prop_type = (
            PropertyType.LOCAL_PYME
            if idx % 5 == 0
            else (PropertyType.APARTAMENTO if idx % 2 == 0 else PropertyType.CASA)
        )
        priority = (
            Priority.VIP_PYME
            if (order_type == OrderType.INSTALLATION and prop_type == PropertyType.LOCAL_PYME)
            or idx % 6 == 0
            else Priority.STANDARD
        )
        requires_heights = idx % 4 == 0
        requires_van = idx % 7 == 0
        routers_needed = 2 if prop_type == PropertyType.LOCAL_PYME else 1

        if priority == Priority.VIP_PYME:
            start_h = 9 if idx % 2 == 0 else 14
            tw_start = base_day + timedelta(hours=start_h)
            tw_end = tw_start + timedelta(hours=2)
        elif idx % 2 == 0:
            tw_start = base_day + timedelta(hours=8)
            tw_end = base_day + timedelta(hours=12)
        else:
            tw_start = base_day + timedelta(hours=13)
            tw_end = base_day + timedelta(hours=17)

        est_min = estimate_duration_fallback(
            order_type=order_type,
            requires_heights=requires_heights,
            requires_van=requires_van,
            routers_needed=routers_needed,
        )

        orders.append(
            SimOrder(
                id=str(uuid.uuid5(uuid.NAMESPACE_DNS, f"order-{seed}-{idx}")),
                tracking_code=f"MEC-{1000 + idx}",
                customer_id=cust_id,
                customer_name=cust_name,
                customer_phone=phone,
                order_type=order_type,
                property_type=prop_type,
                priority=priority,
                requires_heights=requires_heights,
                requires_van=requires_van,
                routers_needed=routers_needed,
                address_raw=addr_raw,
                address_hint=addr_hint,
                observations="3er piso sin ducto" if requires_heights else None,
                lat=lat,
                lng=lng,
                geo_confidence=GeoConfidence.HIGH,
                zone=detected_zone,
                time_window_start=tw_start,
                time_window_end=tw_end,
                estimated_duration_min=est_min,
            )
        )

    return technicians, customers, orders
