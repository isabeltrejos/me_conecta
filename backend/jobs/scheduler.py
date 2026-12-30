import logging
from typing import Optional

from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.cron import CronTrigger
from apscheduler.triggers.interval import IntervalTrigger

from api.service import store_service
from core.config import get_app_tz, get_settings

logger = logging.getLogger(__name__)

_scheduler: Optional[AsyncIOScheduler] = None


async def watchdog_job() -> None:
    try:
        triggered = await store_service.run_watchdog_tick()
        if triggered:
            logger.info("Watchdog detectó %s orden(es) con exceso de permanencia", len(triggered))
    except Exception as exc:
        logger.warning("Error ejecutando watchdog job: %s", exc)


async def daily_plan_job() -> None:
    try:
        if not store_service.technicians:
            return
        await store_service.run_solver(trigger="SCHEDULED_DAILY_PLAN")
        logger.info("Planificación maestra diaria (06:00) ejecutada")
    except Exception as exc:
        logger.warning("Error ejecutando planificación diaria: %s", exc)


def start_scheduler() -> Optional[AsyncIOScheduler]:
    global _scheduler
    settings = get_settings()
    if not settings.enable_scheduler:
        return None
    if _scheduler is not None and _scheduler.running:
        return _scheduler

    tz = get_app_tz()
    scheduler = AsyncIOScheduler(timezone=tz)
    scheduler.add_job(
        watchdog_job,
        trigger=IntervalTrigger(seconds=max(10, settings.watchdog_interval_seconds)),
        id="meconecta_watchdog",
        replace_existing=True,
        max_instances=1,
        coalesce=True,
    )
    scheduler.add_job(
        daily_plan_job,
        trigger=CronTrigger(hour=6, minute=0, timezone=tz),
        id="meconecta_daily_plan",
        replace_existing=True,
        max_instances=1,
        coalesce=True,
    )
    scheduler.start()
    _scheduler = scheduler
    return scheduler


def stop_scheduler() -> None:
    global _scheduler
    if _scheduler is not None:
        try:
            _scheduler.shutdown(wait=False)
        except Exception:
            pass
        _scheduler = None
