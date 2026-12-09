import time
from datetime import datetime, timezone
from server.group_service import get_group_members
from server.connection_manager import manager
from server.metrics import metrics
import asyncio

# ---------- TEMP stand-ins for Student 2's database (replace later) ----------
_messages: list[dict] = []
_seen: dict[tuple, dict] = {}
# Shared notification system for HTTP long polling
_poll_conditions: dict[int, asyncio.Condition] = {}
_poll_versions: dict[int, int] = {}


def get_poll_condition(user_id: int) -> asyncio.Condition:
    if user_id not in _poll_conditions:
        _poll_conditions[user_id] = asyncio.Condition()
        _poll_versions[user_id] = 0

    return _poll_conditions[user_id]


def get_poll_version(user_id: int) -> int:
    get_poll_condition(user_id)
    return _poll_versions[user_id]

# Track HTTP clients that have recently used long polling
_http_clients: dict[int, float] = {}


def record_http_client(user_id: int) -> None:
    _http_clients[user_id] = time.time()

async def notify_pollers(member_ids: list[int]) -> None:
    for user_id in member_ids:
        condition = get_poll_condition(user_id)

        async with condition:
            _poll_versions[user_id] += 1
            condition.notify_all()

def authenticate_user(token: str):
    if token in {"1", "2", "3", "4"}:
        return {"user_id": int(token), "username": f"user{token}"}
    return None


def get_conversation_members(conversation_id: int) -> list[int]:
    group_members = get_group_members(conversation_id)

    if group_members is not None:
        return group_members

    # Temporary fallback for conversations not yet connected to the database
    return [1, 2, 3, 4]


def get_missed_messages(user_id: int, last_message_id: int) -> list[dict]:
    missed = []

    for m in _messages:
        if (
            m["message_id"] > last_message_id
            and m["sender_id"] != user_id
            and user_id in get_conversation_members(m["conversation_id"])
        ):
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
            await manager.send_to_user(uid, message)


async def process_message(
    user_id: int,
    data: dict,
    send_ws_ack: bool = True
) -> dict:
    """Validate, save, ACK the sender, then deliver to the others."""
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
    if send_ws_ack:
        await manager.send_to_user(user_id, ack)

    if saved["duplicate"]:
        metrics.record_duplicate()
    else:  # then deliver (never twice)
        message = {"type": "NEW_MESSAGE", "message_id": saved["message_id"],
                   "conversation_id": conv_id, "sender_id": user_id,
                   "sender_name": f"user{user_id}", "content": content,
                   "timestamp": saved["timestamp"]}
        await notify_pollers(members)
        await notify_recipients(message, members)
        metrics.record_message((time.perf_counter() - start) * 1000)

    return ack