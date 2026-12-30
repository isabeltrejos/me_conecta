from fastapi import APIRouter, HTTPException
from api.schemas import DispatchStateOut, ManualAssignIn, PlanResultOut
from api.service import store_service

router = APIRouter(prefix="/api", tags=["dispatch"])


@router.get("/dispatch/state", response_model=DispatchStateOut)
async def get_dispatch_state() -> DispatchStateOut:
    return store_service.get_state()


@router.post("/dispatch/plan-day", response_model=PlanResultOut)
async def plan_day() -> PlanResultOut:
    return await store_service.run_solver(trigger="MANUAL_PLAN_DAY")


@router.post("/dispatch/reoptimize", response_model=PlanResultOut)
async def reoptimize() -> PlanResultOut:
    return await store_service.run_solver(trigger="MANUAL_REOPTIMIZE")


@router.post("/orders/{order_id}/assign")
async def assign_order_manual(order_id: str, body: ManualAssignIn) -> dict:
    try:
        updated = store_service.manual_assign(order_id, body.tech_id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if not updated:
        raise HTTPException(status_code=404, detail="Orden o técnico no encontrado")
    return {"order": updated}


@router.post("/orders/{order_id}/cancel")
async def cancel_order(order_id: str) -> dict:
    try:
        updated = await store_service.cancel_order(order_id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if not updated:
        raise HTTPException(status_code=404, detail="Orden no encontrada")
    return {"order": updated}


@router.get("/notifications")
async def list_notifications() -> dict:
    return {"notifications": store_service.notifications}
