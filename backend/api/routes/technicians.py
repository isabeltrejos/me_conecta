from fastapi import APIRouter, HTTPException
from api.service import store_service

router = APIRouter(prefix="/api", tags=["technicians"])


@router.get("/technicians")
async def list_technicians() -> dict:
    state = store_service.get_state()
    return {"technicians": state.technicians}


@router.get("/technicians/{tech_id}/orders")
async def list_tech_orders(tech_id: str) -> dict:
    if tech_id not in store_service.technicians:
        raise HTTPException(status_code=404, detail="Técnico no encontrado")
    state = store_service.get_state()
    orders = [o for o in state.orders if o.assigned_tech_id == tech_id]
    return {"technician_id": tech_id, "orders": orders}
