from datetime import timedelta, timezone, tzinfo
from functools import lru_cache
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Configuración centralizada del backend MeConecta."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_name: str = "MeConecta Dispatch API"
    app_timezone: str = "America/Bogota"
    cors_origins: str = "http://localhost:5173,http://127.0.0.1:5173"
    database_url: str = "postgresql+asyncpg://meconecta:meconecta@localhost:5432/meconecta"
    sync_database_url: str = "postgresql+psycopg://meconecta:meconecta@localhost:5432/meconecta"
    redis_url: str = "redis://localhost:6379/0"

    valhalla_url: str = "http://localhost:8002"
    valhalla_timeout_seconds: float = 8.0
    photon_url: str = "https://photon.komoot.io/api"

    # Sede / bodega base por defecto en Sabaneta
    depot_lat: float = 6.1515
    depot_lng: float = -75.6166
    depot_name: str = "Sede Base Sabaneta"

    # Optimizador y Watchdog
    solver_time_limit_seconds: int = 5
    reopt_cooldown_seconds: int = 45
    watchdog_interval_seconds: int = 60
    watchdog_dwell_multiplier: float = 1.15
    watchdog_dwell_min_margin: int = 15

    # Notificaciones y acceso MVP
    notification_webhook_url: str = ""
    operator_pin: str = "1234"
    require_operator_pin_header: bool = False
    enable_scheduler: bool = True

    def get_cors_origins(self) -> list[str]:
        """Retorna la lista limpia de orígenes CORS permitidos."""
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]


@lru_cache
def get_settings() -> Settings:
    """Retorna la instancia cacheada de configuración."""
    return Settings()


def get_app_tz() -> tzinfo:
    """Retorna la zona horaria operativa (con fallback seguro UTC-5)."""
    tz_name = get_settings().app_timezone
    try:
        return ZoneInfo(tz_name)
    except ZoneInfoNotFoundError:
        return timezone(timedelta(hours=-5))
