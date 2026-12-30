from fastapi import APIRouter, Depends, HTTPException
from api.routes.auth import verify_operator_pin_if_required
from api.schemas import DispatchStateOut, ManualAssignIn, PlanResultOut
from api.service import store_service

router = APIRouter(prefix="/api", tags=["dispatch"])


@router.get("/dispatch/state", response_model=DispatchStateOut, dependencies=[Depends(verify_operator_pin_if_required)])
async def get_dispatch_state() -> DispatchStateOut:
    return store_service.get_state()


@router.post("/dispatch/plan-day", response_model=PlanResultOut, dependencies=[Depends(verify_operator_pin_if_required)])
async def plan_day() -> PlanResultOut:
    return await store_service.run_solver(trigger="MANUAL_PLAN_DAY")


@router.post("/dispatch/reoptimize", response_model=PlanResultOut, dependencies=[Depends(verify_operator_pin_if_required)])
async def reoptimize() -> PlanResultOut:
    return await store_service.run_solver(trigger="MANUAL_REOPTIMIZE")


@router.post("/orders/{order_id}/assign", dependencies=[Depends(verify_operator_pin_if_required)])
async def assign_order_manual(order_id: str, body: ManualAssignIn) -> dict:
    try:
        updated = await store_service.manual_assign(order_id, body.tech_id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if not updated:
        raise HTTPException(status_code=404, detail="Orden o técnico no encontrado")
    return {"order": updated}


@router.post("/orders/{order_id}/cancel", dependencies=[Depends(verify_operator_pin_if_required)])
async def cancel_order(order_id: str) -> dict:
    try:
        updated = await store_service.cancel_order(order_id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if not updated:
        raise HTTPException(status_code=404, detail="Orden no encontrada")
    return {"order": updated}


@router.get("/notifications", dependencies=[Depends(verify_operator_pin_if_required)])
async def list_notifications() -> dict:
    return {"notifications": store_service.notifications}
