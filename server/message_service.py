import time
from datetime import datetime, timezone

from server.connection_manager import manager
from server.metrics import metrics
from server.notifier import notifier

# ---------- TEMP stand-ins for Student 2's database (replace later) ----------
_messages: list[dict] = []
_seen: dict[tuple, dict] = {}


def authenticate_user(token: str):
    if token in {"1", "2", "3", "4"}:
        return {"user_id": int(token), "username": f"user{token}"}
    return None


def get_conversation_members(conversation_id: int) -> list[int]:
    return [1, 2, 3, 4]


def get_missed_messages(user_id: int, last_message_id: int) -> list[dict]:
    """TEMP: returns messages from others with id > last_message_id, oldest first."""
    missed = []
    for m in _messages:
        if m["message_id"] > last_message_id and m["sender_id"] != user_id:
            missed.append({
                "type": "NEW_MESSAGE",
                "message_id": m["message_id"],
                "conversation_id": m["conversation_id"],
                "sender_id": m["sender_id"],
                "sender_name": f"user{m['sender_id']}",
                "content": m["content"],
                "timestamp": m["timestamp"],
            })
    return missed


def save_message(conversation_id, sender_id, content, client_message_id) -> dict:
    key = (sender_id, client_message_id)
    if key in _seen:
        return {**_seen[key], "duplicate": True}
    result = {
        "message_id": len(_messages) + 1,
        "timestamp": datetime.now(timezone.utc).isoformat(),
    }
    _messages.append({**result, "conversation_id": conversation_id,
                      "sender_id": sender_id, "content": content})
    _seen[key] = result
    return {**result, "duplicate": False}
# -----------------------------------------------------------------------------


def get_metrics() -> dict:
    return metrics.snapshot(manager.count())


async def notify_recipients(message: dict, member_ids: list[int]) -> None:
    for uid in member_ids:
        if uid != message["sender_id"]:
            await manager.send_to_user(uid, message)  # WebSocket users
            notifier.notify(uid)                      # wakes HTTP long polls


async def process_message(user_id: int, data: dict) -> dict:
    """Validate, save, deliver to the others, and RETURN the ACK (or an ERROR).

    The caller sends the result back: the WebSocket handler over the socket,
    the HTTP endpoint as the HTTP response.
    """
    start = time.perf_counter()

    content = data.get("content")
    conv_id = data.get("conversation_id")
    client_id = data.get("client_message_id")

    if not content or conv_id is None or not client_id:
        metrics.record_error()
        return {"type": "ERROR", "code": "INVALID_FORMAT",
                "detail": "content, conversation_id and client_message_id are required"}

    members = get_conversation_members(conv_id)
    if user_id not in members:
        metrics.record_error()
        return {"type": "ERROR", "code": "NOT_A_MEMBER", "detail": "Not in this conversation"}

    saved = save_message(conv_id, user_id, content, client_id)  # save FIRST

    ack = {"type": "ACK", "client_message_id": client_id,
           "message_id": saved["message_id"], "timestamp": saved["timestamp"]}

    if saved["duplicate"]:
        metrics.record_duplicate()
    else:  # deliver (never twice)
        message = {"type": "NEW_MESSAGE", "message_id": saved["message_id"],
                   "conversation_id": conv_id, "sender_id": user_id,
                   "sender_name": f"user{user_id}", "content": content,
                   "timestamp": saved["timestamp"]}
        await notify_recipients(message, members)
        metrics.record_message((time.perf_counter() - start) * 1000)

    return ack