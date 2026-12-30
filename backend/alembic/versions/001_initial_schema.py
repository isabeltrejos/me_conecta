"""Initial MeConecta schema with PostGIS zones and core dispatch tables."""

from alembic import op
import geoalchemy2
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "001_initial_schema"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("CREATE EXTENSION IF NOT EXISTS postgis")

    op.create_table(
        "zones",
        sa.Column("code", sa.String(length=64), primary_key=True),
        sa.Column("name", sa.String(length=128), nullable=False),
        sa.Column(
            "polygon",
            geoalchemy2.types.Geometry(geometry_type="POLYGON", srid=4326),
            nullable=False,
        ),
        sa.Column("center_lat", sa.Float(), nullable=False),
        sa.Column("center_lng", sa.Float(), nullable=False),
        sa.Column("historical_avg_min", sa.Float(), nullable=False, server_default="65.0"),
    )

    op.create_table(
        "technicians",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("name", sa.String(length=128), nullable=False),
        sa.Column("vehicle_type", sa.String(length=32), nullable=False),
        sa.Column("has_heights_cert", sa.Boolean(), nullable=False, server_default="false"),
        sa.Column("max_routers", sa.Integer(), nullable=False, server_default="6"),
        sa.Column("home_zone", sa.String(length=64), nullable=False, server_default="sabaneta"),
        sa.Column("shift_start", sa.Time(), nullable=False),
        sa.Column("shift_end", sa.Time(), nullable=False),
        sa.Column("lunch_start", sa.Time(), nullable=False),
        sa.Column("lunch_duration_min", sa.Integer(), nullable=False, server_default="60"),
        sa.Column("start_lat", sa.Float(), nullable=False),
        sa.Column("start_lng", sa.Float(), nullable=False),
        sa.Column("current_lat", sa.Float(), nullable=True),
        sa.Column("current_lng", sa.Float(), nullable=True),
        sa.Column("location_accuracy_m", sa.Float(), nullable=True),
        sa.Column("location_updated_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("status", sa.String(length=32), nullable=False, server_default="idle"),
        sa.Column("speed_factor", sa.Float(), nullable=False, server_default="1.0"),
    )

    op.create_table(
        "customers",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("name", sa.String(length=160), nullable=False),
        sa.Column("phone_whatsapp", sa.String(length=32), nullable=False),
        sa.Column("document_id", sa.String(length=32), nullable=True),
        sa.Column("verified_address_raw", sa.String(length=255), nullable=True),
        sa.Column("verified_address_hint", sa.String(length=255), nullable=True),
        sa.Column("verified_lat", sa.Float(), nullable=True),
        sa.Column("verified_lng", sa.Float(), nullable=True),
        sa.Column("verified_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_customers_phone_whatsapp", "customers", ["phone_whatsapp"])
    op.create_index("ix_customers_document_id", "customers", ["document_id"])

    op.create_table(
        "service_orders",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("tracking_code", sa.String(length=24), nullable=False, unique=True),
        sa.Column("customer_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("customers.id"), nullable=False),
        sa.Column("order_type", sa.String(length=32), nullable=False),
        sa.Column("property_type", sa.String(length=32), nullable=True),
        sa.Column("priority", sa.String(length=32), nullable=False),
        sa.Column("requires_heights", sa.Boolean(), nullable=False, server_default="false"),
        sa.Column("requires_van", sa.Boolean(), nullable=False, server_default="false"),
        sa.Column("routers_needed", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("address_raw", sa.String(length=255), nullable=False),
        sa.Column("address_hint", sa.String(length=255), nullable=False, server_default=""),
        sa.Column("observations", sa.Text(), nullable=True),
        sa.Column("lat", sa.Float(), nullable=False),
        sa.Column("lng", sa.Float(), nullable=False),
        sa.Column("geo_confidence", sa.String(length=32), nullable=False),
        sa.Column("zone", sa.String(length=64), nullable=True),
        sa.Column("time_window_start", sa.DateTime(timezone=True), nullable=False),
        sa.Column("time_window_end", sa.DateTime(timezone=True), nullable=False),
        sa.Column("estimated_duration_min", sa.Integer(), nullable=False),
        sa.Column("scheduled_start_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("scheduled_end_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("actual_start_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("actual_end_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("state", sa.String(length=32), nullable=False, server_default="pending"),
        sa.Column("assigned_tech_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("technicians.id"), nullable=True),
        sa.Column("sequence_index", sa.Integer(), nullable=True),
        sa.Column("is_frozen", sa.Boolean(), nullable=False, server_default="false"),
        sa.Column("needs_attention", sa.Boolean(), nullable=False, server_default="false"),
        sa.Column("attention_reason", sa.String(length=255), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_service_orders_tracking_code", "service_orders", ["tracking_code"], unique=True)

    op.create_table(
        "dispatch_events",
        sa.Column("event_id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("timestamp", sa.DateTime(timezone=True), nullable=False),
        sa.Column("event_type", sa.String(length=64), nullable=False),
        sa.Column("payload", postgresql.JSONB(), nullable=False),
    )
    op.create_index("ix_dispatch_events_event_type", "dispatch_events", ["event_type"])

    op.create_table(
        "notification_logs",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("order_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("customer_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("channel", sa.String(length=32), nullable=False),
        sa.Column("event_type", sa.String(length=64), nullable=False),
        sa.Column("message", sa.Text(), nullable=False),
        sa.Column("payload", postgresql.JSONB(), nullable=False),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )

    op.create_table(
        "geocoding_cache",
        sa.Column("query_normalized", sa.String(length=255), primary_key=True),
        sa.Column("lat", sa.Float(), nullable=False),
        sa.Column("lng", sa.Float(), nullable=False),
        sa.Column("source", sa.String(length=32), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )


def downgrade() -> None:
    op.drop_table("geocoding_cache")
    op.drop_table("notification_logs")
    op.drop_index("ix_dispatch_events_event_type", table_name="dispatch_events")
    op.drop_table("dispatch_events")
    op.drop_index("ix_service_orders_tracking_code", table_name="service_orders")
    op.drop_table("service_orders")
    op.drop_index("ix_customers_document_id", table_name="customers")
    op.drop_index("ix_customers_phone_whatsapp", table_name="customers")
    op.drop_table("customers")
    op.drop_table("technicians")
    op.drop_table("zones")
