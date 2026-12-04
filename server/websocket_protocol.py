import json

from fastapi import APIRouter, WebSocket, WebSocketDisconnect

from server.connection_manager import manager
from server.message_service import authenticate_user, process_message
from server.metrics import metrics
router = APIRouter()


@router.websocket("/ws")
async def websocket_endpoint(ws: WebSocket, token: str = ""):
    user = authenticate_user(token)
    if user is None:
        await ws.accept()
        await ws.send_json({"type": "ERROR", "code": "AUTH_FAILED", "detail": "Bad token"})
        await ws.close()
        return

    user_id = user["user_id"]
    await manager.connect(user_id, ws)
    metrics.record_connection()
    try:
        while True:
            raw = await ws.receive_text()
            try:
                data = json.loads(raw)
            except json.JSONDecodeError:
                await manager.send_to_user(user_id, {"type": "ERROR", "code": "INVALID_FORMAT",
                                                     "detail": "Not valid JSON"})
                continue

            msg_type = data.get("type")
            if msg_type == "SEND_MESSAGE":
                result = await process_message(user_id, data)
                if result["type"] == "ERROR":
                    await manager.send_to_user(user_id, result)
            elif msg_type == "PING":
                await manager.send_to_user(user_id, {"type": "PONG"})
            else:
                await manager.send_to_user(user_id, {"type": "ERROR", "code": "INVALID_FORMAT",
                                                     "detail": f"Unknown type {msg_type}"})
    except WebSocketDisconnect:
        pass
    finally:
        manager.disconnect(user_id, ws)