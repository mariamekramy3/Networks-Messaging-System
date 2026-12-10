import time

from server.auth import authenticate_user  # noqa: F401  (re-exported for other modules)
from server.connection_manager import manager
from server.metrics import metrics
from server.notifier import notifier
from server.repositories import (
    get_conversation_members,
    get_missed_messages,  # noqa: F401  (re-exported for other modules)
    get_username,
    save_message,
)


def get_metrics() -> dict:
    active_clients = manager.count() + notifier.count()
    return metrics.snapshot(active_clients)


def _error(code: str, detail: str) -> dict:
    metrics.record_error()
    return {"type": "ERROR", "code": code, "detail": detail}


async def notify_recipients(message: dict, member_ids: list[int]) -> None:
    for uid in member_ids:
        if uid != message["sender_id"]:
            await manager.send_to_user(uid, message)  # WebSocket users
            notifier.notify(uid)                      # wakes HTTP long polls


async def process_message(user_id: int, data: dict) -> dict:
    """Validate, check membership, save, deliver to the others, and RETURN the ACK
    (or an ERROR). The caller sends the result: the WebSocket handler over the socket,
    the HTTP endpoint as the HTTP response."""
    start = time.perf_counter()

    # 1. Validate
    if not isinstance(data, dict):
        return _error("INVALID_FORMAT", "Message must be a JSON object")
    content = data.get("content")
    conv_id = data.get("conversation_id")
    client_id = data.get("client_message_id")

    if isinstance(conv_id, bool) or not isinstance(conv_id, int) or conv_id <= 0:
        return _error("INVALID_FORMAT", "conversation_id must be a positive integer")
    if not isinstance(content, str) or not content.strip():
        return _error("INVALID_FORMAT", "content must be a non-empty string")
    if not isinstance(client_id, str) or not client_id.strip():
        return _error("INVALID_FORMAT", "client_message_id must be a non-empty string")

    try:
        # 2-3. Members and authorization
        members = get_conversation_members(conv_id)
        if user_id not in members:
            return _error("NOT_A_MEMBER", "Not in this conversation")

        # 4. Save (committed before this returns); never ACK an unsaved message
        saved = save_message(conv_id, user_id, content, client_id)
        sender_name = get_username(user_id)
    except Exception:
        return _error("SERVER_ERROR", "Could not process the message")

    # 5. ACK built from the database values only
    ack = {"type": "ACK", "client_message_id": client_id,
           "message_id": saved["message_id"], "timestamp": saved["timestamp"]}

    # 6-7. Deliver once; a duplicate just returns the original ACK
    if saved["duplicate"]:
        metrics.record_duplicate()
    else:
        message = {"type": "NEW_MESSAGE", "message_id": saved["message_id"],
                   "conversation_id": conv_id, "sender_id": user_id,
                   "sender_name": sender_name, "content": content,
                   "timestamp": saved["timestamp"]}
        await notify_recipients(message, members)
        metrics.record_message((time.perf_counter() - start) * 1000)

    return ack