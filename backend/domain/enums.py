from enum import StrEnum


class VehicleType(StrEnum):
    MOTO = "moto"
    CAMIONETA = "camioneta"


class TechStatus(StrEnum):
    IDLE = "idle"
    EN_ROUTE = "en_route"
    ON_SITE = "on_site"
    DELAYED = "delayed"
    ON_LUNCH = "on_lunch"
    OFFLINE = "offline"


class OrderType(StrEnum):
    INSTALLATION = "installation"
    SUPPORT = "support"
    RELOCATION = "relocation"


class PropertyType(StrEnum):
    CASA = "casa"
    APARTAMENTO = "apartamento"
    LOCAL_PYME = "local_pyme"


class Priority(StrEnum):
    STANDARD = "standard"
    VIP_PYME = "vip_pyme"


class GeoConfidence(StrEnum):
    HIGH = "high"
    MEDIUM = "medium"
    VERIFIED_GPS = "verified_gps"


class OrderState(StrEnum):
    PENDING = "pending"
    ASSIGNED = "assigned"
    EN_ROUTE = "en_route"
    ON_SITE = "on_site"
    DELAYED = "delayed"
    COMPLETED = "completed"
    CANCELLED = "cancelled"


class DispatchEventType(StrEnum):
    GPS_PING = "GPS_PING"
    STATUS_CHANGED = "STATUS_CHANGED"
    TECH_DELAY_REPORTED = "TECH_DELAY_REPORTED"
    DWELL_THRESHOLD_EXCEEDED = "DWELL_THRESHOLD_EXCEEDED"
    PIN_CHECK_REQUIRED = "PIN_CHECK_REQUIRED"
    PIN_VERIFIED = "PIN_VERIFIED"
    ORDER_CANCELLED = "ORDER_CANCELLED"
    URGENT_ORDER_CREATED = "URGENT_ORDER_CREATED"
    REOPTIMIZATION_APPLIED = "REOPTIMIZATION_APPLIED"


class NotificationChannel(StrEnum):
    WHATSAPP_SIM = "whatsapp_sim"
    WEBHOOK = "webhook"
