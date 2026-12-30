from fastapi import APIRouter, WebSocket, WebSocketDisconnect

from api.realtime import realtime_hub
from api.routes.auth import verify_ws_pin_if_required

router = APIRouter(tags=["websocket"])


@router.websocket("/ws/console")
async def ws_console(websocket: WebSocket) -> None:
    if not await verify_ws_pin_if_required(websocket):
        return
    await realtime_hub.connect_console(websocket)
    try:
        while True:
            # Mantiene la conexión abierta; acepta pings keep-alive desde el navegador.
            data = await websocket.receive_text()
            if data == "ping":
                await websocket.send_json({"type": "PONG", "payload": {}})
    except WebSocketDisconnect:
        pass
    finally:
        await realtime_hub.disconnect_console(websocket)


@router.websocket("/ws/technician/{tech_id}")
async def ws_technician(websocket: WebSocket, tech_id: str) -> None:
    if not await verify_ws_pin_if_required(websocket):
        return
    await realtime_hub.connect_tech(tech_id, websocket)
    try:
        while True:
            data = await websocket.receive_text()
            if data == "ping":
                await websocket.send_json({"type": "PONG", "payload": {}})
    except WebSocketDisconnect:
        pass
    finally:
        await realtime_hub.disconnect_tech(tech_id, websocket)
