from fastapi import APIRouter
from api.schemas import InjectEventIn, SimulatorSeedIn
from api.service import store_service

router = APIRouter(prefix="/api/simulator", tags=["simulator"])


@router.post("/seed")
async def seed_simulator(body: SimulatorSeedIn | None = None) -> dict:
    req = body or SimulatorSeedIn()
    res = await store_service.seed(req)
    return {"result": res}


@router.post("/inject-event")
async def inject_event(body: InjectEventIn) -> dict:
    res = await store_service.inject_event(body)
    return {"result": res}
