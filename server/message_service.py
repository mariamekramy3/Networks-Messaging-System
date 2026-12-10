import time
from datetime import datetime, timezone

from server.connection_manager import manager
from server.metrics import metrics
from server.notifier import notifier
from server.auth import authenticate_user

from server.repositories import (
    get_conversation_members,
    get_missed_messages,
    save_message,
    get_username
)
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

    if (
    not isinstance(content, str)
    or not content.strip()
    or type(conv_id) is not int
    or conv_id <= 0
    or not isinstance(client_id, str)
    or not client_id.strip()
    ):
        metrics.record_error()

        return {
            "type": "ERROR",
            "code": "INVALID_FORMAT",
            "detail": "Invalid content, conversation_id or client_message_id"
        }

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
                   "sender_name": get_username(user_id), "content": content,
                   "timestamp": saved["timestamp"]}
        await notify_recipients(message, members)
        metrics.record_message((time.perf_counter() - start) * 1000)

    return ack