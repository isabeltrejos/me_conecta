from datetime import datetime, time
from typing import Any, Literal, Optional
from pydantic import BaseModel, Field, model_validator

from domain.enums import (
    GeoConfidence,
    OrderState,
    OrderType,
    Priority,
    PropertyType,
    TechStatus,
    VehicleType,
)


class HealthResponse(BaseModel):
    status: str
    app_name: str
    postgres_online: bool
    valhalla_online: bool
    redis_online: bool
    depot: dict[str, Any]


class TechnicianOut(BaseModel):
    id: str
    name: str
    vehicle_type: VehicleType
    has_heights_cert: bool
    max_routers: int
    used_routers: int = 0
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
    speed_factor: float


class ServiceOrderOut(BaseModel):
    id: str
    tracking_code: str
    customer_id: str
    customer_name: str
    customer_phone: str
    order_type: OrderType
    property_type: Optional[PropertyType]
    priority: Priority
    requires_heights: bool
    requires_van: bool
    routers_needed: int
    address_raw: str
    address_hint: str
    observations: Optional[str]
    lat: float
    lng: float
    geo_confidence: GeoConfidence
    zone: Optional[str]
    time_window_start: datetime
    time_window_end: datetime
    estimated_duration_min: int
    scheduled_start_at: Optional[datetime]
    scheduled_end_at: Optional[datetime]
    state: OrderState
    assigned_tech_id: Optional[str]
    sequence_index: Optional[int]
    is_frozen: bool
    needs_attention: bool
    attention_reason: Optional[str]


class DispatchStateOut(BaseModel):
    depot: dict[str, Any]
    technicians: list[TechnicianOut]
    orders: list[ServiceOrderOut]
    exceptions: list[ServiceOrderOut]
    events: list[dict[str, Any]]
    notifications: list[dict[str, Any]]
    metrics: dict[str, Any]


class PlanResultOut(BaseModel):
    trigger: str
    assigned_count: int
    unassigned_count: int
    matrix_sources: dict[str, str]
    changes_summary: list[str]
    state: DispatchStateOut


class CreateOrderIn(BaseModel):
    customer_name: str = Field(min_length=2)
    phone_whatsapp: str = Field(min_length=7)
    document_id: Optional[str] = None
    order_type: OrderType
    property_type: Optional[PropertyType] = None
    priority: Optional[Priority] = None
    requires_heights: bool = False
    requires_van: bool = False
    routers_needed: int = Field(default=1, ge=1, le=10)
    address_raw: str = Field(min_length=3)
    address_hint: str = ""
    observations: Optional[str] = None
    lat: Optional[float] = None
    lng: Optional[float] = None
    pin_adjusted: bool = False
    time_window_start: datetime
    time_window_end: datetime
    is_urgent_today: bool = False

    @model_validator(mode="after")
    def validate_time_window(self) -> "CreateOrderIn":
        if self.time_window_end <= self.time_window_start:
            raise ValueError("time_window_end debe ser posterior a time_window_start")
        if (self.lat is None) != (self.lng is None):
            raise ValueError("Debe enviar tanto lat como lng, o ninguno")
        return self


class PinUpdateIn(BaseModel):
    lat: float
    lng: float


class ManualAssignIn(BaseModel):
    tech_id: str


class SimulatorSeedIn(BaseModel):
    num_techs: int = Field(default=4, ge=1, le=20)
    num_orders: int = Field(default=12, ge=1, le=60)
    seed: int = 42
    auto_plan: bool = True


class InjectEventIn(BaseModel):
    event_type: Literal["URGENT_ORDER_CREATED", "TECH_DELAY_REPORTED", "ORDER_CANCELLED", "NEW_TECH"]
    order_id: Optional[str] = None
    tech_id: Optional[str] = None
    extra_min_hint: Optional[int] = None
    zone: Optional[str] = "sabaneta"


class GpsPingIn(BaseModel):
    lat: float = Field(ge=-90.0, le=90.0)
    lng: float = Field(ge=-180.0, le=180.0)
    accuracy_m: Optional[float] = Field(default=None, ge=0.0)


class TechStatusIn(BaseModel):
    status: TechStatus


class OrderStatusIn(BaseModel):
    state: OrderState
    lat: Optional[float] = Field(default=None, ge=-90.0, le=90.0)
    lng: Optional[float] = Field(default=None, ge=-180.0, le=180.0)
    accuracy_m: Optional[float] = Field(default=None, ge=0.0)

    @model_validator(mode="after")
    def validate_coords_pair(self) -> "OrderStatusIn":
        if (self.lat is None) != (self.lng is None):
            raise ValueError("Debe enviar tanto lat como lng, o ninguno")
        return self


class OrderDelayIn(BaseModel):
    extra_min_hint: Optional[Literal[30, 60]] = None
