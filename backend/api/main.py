from contextlib import asynccontextmanager
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from api.routes import dispatch, health, orders, simulator, technicians, zones
from api.service import store_service
from core.config import get_settings


@asynccontextmanager
async def lifespan(app: FastAPI):
    yield
    await store_service.redis_manager.close()


settings = get_settings()
app = FastAPI(title=settings.app_name, version="0.1.0", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.get_cors_origins(),
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(health.router)
app.include_router(zones.router)
app.include_router(dispatch.router)
app.include_router(orders.router)
app.include_router(technicians.router)
app.include_router(simulator.router)
