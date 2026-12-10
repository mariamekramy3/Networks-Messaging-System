import asyncio
import json

from fastapi import APIRouter, WebSocket, WebSocketDisconnect

from server.connection_manager import manager
from server.message_service import (
    authenticate_user,
    get_missed_messages,
    process_message,
)
from server.metrics import metrics

router = APIRouter()

HEARTBEAT_TIMEOUT = 10  # seconds of silence before the server closes the socket


def _error(code: str, detail: str) -> dict:
    return {"type": "ERROR", "code": code, "detail": detail}


@router.websocket("/ws")
async def websocket_endpoint(ws: WebSocket, token: str = ""):
    user = authenticate_user(token)
    if user is None:
        await ws.accept()
        await ws.send_json(_error("AUTH_FAILED", "Bad token"))
        await ws.close()
        return

    user_id = user["user_id"]
    await manager.connect(user_id, ws)
    metrics.record_connection()
    try:
        while True:
            try:
                raw = await asyncio.wait_for(ws.receive_text(), timeout=HEARTBEAT_TIMEOUT)
            except asyncio.TimeoutError:
                try:
                    await ws.close(code=1000)
                except Exception:
                    pass  # cleanup still happens in finally
                break

            try:
                data = json.loads(raw)
            except json.JSONDecodeError:
                await ws.send_json(_error("INVALID_FORMAT", "Not valid JSON"))
                continue
            if not isinstance(data, dict):
                await ws.send_json(_error("INVALID_FORMAT", "Message must be a JSON object"))
                continue

            msg_type = data.get("type")
            if msg_type == "SEND_MESSAGE":
                # ACK or ERROR, returned by the shared service, sent exactly once
                await ws.send_json(await process_message(user_id, data))
            elif msg_type == "SYNC":
                last_id = data.get("last_message_id", 0)
                if isinstance(last_id, bool) or not isinstance(last_id, int) or last_id < 0:
                    await ws.send_json(_error("INVALID_FORMAT",
                                              "last_message_id must be an integer >= 0"))
                    continue
                missed = get_missed_messages(user_id, last_id)
                await ws.send_json({"type": "SYNC_RESULT", "messages": missed})
            elif msg_type == "PING":
                await ws.send_json({"type": "PONG"})
            else:
                await ws.send_json(_error("INVALID_FORMAT", f"Unknown type {msg_type}"))
    except (WebSocketDisconnect, RuntimeError):
        pass  # client left, or the socket was already closed
    finally:
        manager.disconnect(user_id, ws)