from fastapi import APIRouter, Depends, HTTPException, Query
from api.routes.auth import verify_operator_pin_if_required
from api.schemas import CreateOrderIn, PinUpdateIn
from api.service import store_service
from domain.enums import Priority

router = APIRouter(prefix="/api", tags=["orders"])


@router.get("/customers/lookup", dependencies=[Depends(verify_operator_pin_if_required)])
async def lookup_customer(query: str = Query(..., min_length=3)) -> dict:
    customer = store_service.lookup_customer(query)
    return {"found": customer is not None, "customer": customer}


@router.get("/slots/availability")
async def slots_availability(
    zone: str | None = None,
    date: str | None = Query(default=None, description="Fecha operativa YYYY-MM-DD"),
    priority: Priority = Priority.STANDARD,
) -> dict:
    return {
        "zone": zone,
        "date": date,
        "priority": priority.value,
        "slots": store_service.get_slot_availability(zone, priority, date_str=date),
    }


@router.post("/orders")
async def create_order(body: CreateOrderIn) -> dict:
    return await store_service.create_order(body)


@router.get("/orders/track/{tracking_code}")
async def track_order(tracking_code: str) -> dict:
    order = store_service.get_by_tracking(tracking_code)
    if not order:
        raise HTTPException(status_code=404, detail="Código de seguimiento no encontrado")
    return {"order": order}


@router.patch("/orders/track/{tracking_code}/pin")
async def update_order_pin(tracking_code: str, body: PinUpdateIn) -> dict:
    order = await store_service.update_pin(tracking_code, body.lat, body.lng)
    if not order:
        raise HTTPException(status_code=404, detail="Código de seguimiento no encontrado")
    return {"order": order}
