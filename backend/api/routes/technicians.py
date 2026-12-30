from fastapi import APIRouter, Depends, HTTPException

from api.routes.auth import verify_operator_pin_if_required
from api.schemas import GpsPingIn, OrderDelayIn, OrderStatusIn, TechStatusIn
from api.service import store_service

router = APIRouter(
    prefix="/api",
    tags=["technicians"],
    dependencies=[Depends(verify_operator_pin_if_required)],
)


@router.get("/technicians")
async def list_technicians() -> dict:
    state = store_service.get_state()
    return {"technicians": state.technicians}


@router.get("/technicians/{tech_id}/orders")
async def list_tech_orders(tech_id: str) -> dict:
    if tech_id not in store_service.technicians:
        raise HTTPException(status_code=404, detail="Técnico no encontrado")
    state = store_service.get_state()
    orders = [o for o in state.orders if o.assigned_tech_id == tech_id and o.state != "cancelled"]
    return {"technician_id": tech_id, "orders": orders}


@router.post("/technicians/{tech_id}/gps")
async def post_tech_gps(tech_id: str, body: GpsPingIn) -> dict:
    result = await store_service.record_gps_ping(
        tech_id=tech_id,
        lat=body.lat,
        lng=body.lng,
        accuracy_m=body.accuracy_m,
    )
    if result is None:
        raise HTTPException(status_code=404, detail="Técnico no encontrado")
    return result


@router.post("/technicians/{tech_id}/status")
async def post_tech_status(tech_id: str, body: TechStatusIn) -> dict:
    try:
        tech = await store_service.set_tech_status(tech_id, body.status)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if tech is None:
        raise HTTPException(status_code=404, detail="Técnico no encontrado")
    return {"technician": tech}


@router.post("/orders/{order_id}/status")
async def post_order_status(order_id: str, body: OrderStatusIn) -> dict:
    try:
        order = await store_service.update_order_status(
            order_id=order_id,
            target_state=body.state,
            lat=body.lat,
            lng=body.lng,
            accuracy_m=body.accuracy_m,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if order is None:
        raise HTTPException(status_code=404, detail="Orden no encontrada")
    return {"order": order}


@router.post("/orders/{order_id}/delay")
async def post_order_delay(order_id: str, body: OrderDelayIn) -> dict:
    try:
        res = await store_service.report_order_delay(
            order_id=order_id,
            extra_min_hint=body.extra_min_hint,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if res is None:
        raise HTTPException(status_code=404, detail="Orden no encontrada")
    return res
