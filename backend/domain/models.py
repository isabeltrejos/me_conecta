import uuid
from datetime import datetime, time, timezone
from typing import Optional

from geoalchemy2 import Geometry
from sqlalchemy import Boolean, DateTime, Float, ForeignKey, Integer, String, Text, Time
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from core.database import Base
from domain.enums import (
    GeoConfidence,
    NotificationChannel,
    OrderState,
    OrderType,
    Priority,
    PropertyType,
    TechStatus,
    VehicleType,
)


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class Zone(Base):
    __tablename__ = "zones"

    code: Mapped[str] = mapped_column(String(64), primary_key=True)
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    polygon: Mapped[object] = mapped_column(Geometry("POLYGON", srid=4326), nullable=False)
    center_lat: Mapped[float] = mapped_column(Float, nullable=False)
    center_lng: Mapped[float] = mapped_column(Float, nullable=False)
    historical_avg_min: Mapped[float] = mapped_column(Float, default=65.0, nullable=False)


class Technician(Base):
    __tablename__ = "technicians"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    vehicle_type: Mapped[str] = mapped_column(String(32), default=VehicleType.MOTO.value, nullable=False)
    has_heights_cert: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    max_routers: Mapped[int] = mapped_column(Integer, default=6, nullable=False)
    home_zone: Mapped[str] = mapped_column(String(64), default="sabaneta", nullable=False)

    shift_start: Mapped[time] = mapped_column(Time, default=time(8, 0), nullable=False)
    shift_end: Mapped[time] = mapped_column(Time, default=time(17, 0), nullable=False)
    lunch_start: Mapped[time] = mapped_column(Time, default=time(12, 30), nullable=False)
    lunch_duration_min: Mapped[int] = mapped_column(Integer, default=60, nullable=False)

    start_lat: Mapped[float] = mapped_column(Float, nullable=False)
    start_lng: Mapped[float] = mapped_column(Float, nullable=False)
    current_lat: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    current_lng: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    location_accuracy_m: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    location_updated_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)

    status: Mapped[str] = mapped_column(String(32), default=TechStatus.IDLE.value, nullable=False)
    speed_factor: Mapped[float] = mapped_column(Float, default=1.0, nullable=False)

    orders: Mapped[list["ServiceOrder"]] = relationship(back_populates="assigned_tech")


class Customer(Base):
    __tablename__ = "customers"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    name: Mapped[str] = mapped_column(String(160), nullable=False)
    phone_whatsapp: Mapped[str] = mapped_column(String(32), index=True, nullable=False)
    document_id: Mapped[Optional[str]] = mapped_column(String(32), index=True, nullable=True)
    verified_address_raw: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    verified_address_hint: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    verified_lat: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    verified_lng: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    verified_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)

    orders: Mapped[list["ServiceOrder"]] = relationship(back_populates="customer")


class ServiceOrder(Base):
    __tablename__ = "service_orders"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    tracking_code: Mapped[str] = mapped_column(String(24), unique=True, index=True, nullable=False)
    customer_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("customers.id"), nullable=False
    )

    order_type: Mapped[str] = mapped_column(String(32), default=OrderType.INSTALLATION.value, nullable=False)
    property_type: Mapped[Optional[str]] = mapped_column(String(32), default=PropertyType.CASA.value, nullable=True)
    priority: Mapped[str] = mapped_column(String(32), default=Priority.STANDARD.value, nullable=False)

    requires_heights: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    requires_van: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    routers_needed: Mapped[int] = mapped_column(Integer, default=1, nullable=False)

    address_raw: Mapped[str] = mapped_column(String(255), nullable=False)
    address_hint: Mapped[str] = mapped_column(String(255), default="", nullable=False)
    observations: Mapped[Optional[str]] = mapped_column(Text, nullable=True)

    lat: Mapped[float] = mapped_column(Float, nullable=False)
    lng: Mapped[float] = mapped_column(Float, nullable=False)
    geo_confidence: Mapped[str] = mapped_column(
        String(32), default=GeoConfidence.MEDIUM.value, nullable=False
    )
    zone: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)

    time_window_start: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    time_window_end: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)

    estimated_duration_min: Mapped[int] = mapped_column(Integer, nullable=False)
    scheduled_start_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    scheduled_end_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    actual_start_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    actual_end_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)

    state: Mapped[str] = mapped_column(String(32), default=OrderState.PENDING.value, nullable=False)
    assigned_tech_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        UUID(as_uuid=True), ForeignKey("technicians.id"), nullable=True
    )
    sequence_index: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    is_frozen: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)

    needs_attention: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    attention_reason: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)

    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False
    )

    customer: Mapped["Customer"] = relationship(back_populates="orders")
    assigned_tech: Mapped[Optional["Technician"]] = relationship(back_populates="orders")


class DispatchEvent(Base):
    __tablename__ = "dispatch_events"

    event_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    timestamp: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    event_type: Mapped[str] = mapped_column(String(64), index=True, nullable=False)
    payload: Mapped[dict] = mapped_column(JSONB, default=dict, nullable=False)


class NotificationLog(Base):
    __tablename__ = "notification_logs"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    order_id: Mapped[Optional[uuid.UUID]] = mapped_column(UUID(as_uuid=True), nullable=True)
    customer_id: Mapped[Optional[uuid.UUID]] = mapped_column(UUID(as_uuid=True), nullable=True)
    channel: Mapped[str] = mapped_column(
        String(32), default=NotificationChannel.WHATSAPP_SIM.value, nullable=False
    )
    event_type: Mapped[str] = mapped_column(String(64), nullable=False)
    message: Mapped[str] = mapped_column(Text, nullable=False)
    payload: Mapped[dict] = mapped_column(JSONB, default=dict, nullable=False)
    status: Mapped[str] = mapped_column(String(32), default="simulated", nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)


class GeocodingCache(Base):
    __tablename__ = "geocoding_cache"

    query_normalized: Mapped[str] = mapped_column(String(255), primary_key=True)
    lat: Mapped[float] = mapped_column(Float, nullable=False)
    lng: Mapped[float] = mapped_column(Float, nullable=False)
    source: Mapped[str] = mapped_column(String(32), default="photon", nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
