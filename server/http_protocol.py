
import asyncio

from fastapi import APIRouter, Header
from fastapi.responses import JSONResponse
from pydantic import BaseModel

from server.group_service import create_group, get_user_groups
from server.message_service import (
    authenticate_user,
    process_message,
    get_missed_messages,
)
from server.notifier import notifier


router = APIRouter()


class MessageRequest(BaseModel):
    client_message_id: str
    conversation_id: int
    content: str


@router.post("/api/messages")
async def send_http_message(
    message: MessageRequest,
    authorization: str | None = Header(default=None, alias="Authorization")
):
    # 1. Check authentication header
    if not authorization or not authorization.startswith("Bearer "):
        return JSONResponse(
            status_code=401,
            content={
                "type": "ERROR",
                "code": "AUTH_FAILED",
                "detail": "Missing or invalid authentication token"
            }
        )

    # 2. Authenticate user
    token = authorization.removeprefix("Bearer ")
    user = authenticate_user(token)

    if user is None:
        return JSONResponse(
            status_code=401,
            content={
                "type": "ERROR",
                "code": "AUTH_FAILED",
                "detail": "Authentication failed"
            }
        )

    # 3. Process message using the shared messaging service
    result = await process_message(
        user["user_id"],
        message.model_dump()
    )

    # 4. Handle errors
    if result["type"] == "ERROR":
        status_code = 403 if result["code"] == "NOT_A_MEMBER" else 400

        return JSONResponse(
            status_code=status_code,
            content=result
        )

    # 5. Return acknowledgement
    return result


@router.get("/api/sync")
async def sync_messages(
    last_message_id: int = 0,
    authorization: str | None = Header(default=None, alias="Authorization")
):
    # 1. Authenticate user
    if not authorization or not authorization.startswith("Bearer "):
        return JSONResponse(
            status_code=401,
            content={
                "type": "ERROR",
                "code": "AUTH_FAILED",
                "detail": "Missing or invalid authentication token"
            }
        )

    token = authorization.removeprefix("Bearer ")
    user = authenticate_user(token)

    if user is None:
        return JSONResponse(
            status_code=401,
            content={
                "type": "ERROR",
                "code": "AUTH_FAILED",
                "detail": "Authentication failed"
            }
        )

    # 2. Validate cursor
    if last_message_id < 0:
        return JSONResponse(
            status_code=400,
            content={
                "type": "ERROR",
                "code": "INVALID_FORMAT",
                "detail": "last_message_id must be >= 0"
            }
        )

    user_id = user["user_id"]

    # 3. Check for messages immediately
    messages = get_missed_messages(user_id, last_message_id)

    if messages:
        return {"messages": messages}

    # 4. Subscribe to notifications
    event = notifier.subscribe(user_id)

    try:
        # Check again after subscribing to avoid missing a message
        messages = get_missed_messages(user_id, last_message_id)

        if not messages:
            try:
                await asyncio.wait_for(event.wait(), timeout=25)
            except asyncio.TimeoutError:
                pass

        # 5. Return messages received while waiting
        messages = get_missed_messages(user_id, last_message_id)

        return {"messages": messages}

    finally:
        notifier.unsubscribe(user_id, event)


class GroupRequest(BaseModel):
    name: str
    member_ids: list[int]


@router.post("/api/groups", status_code=201)
async def create_group_endpoint(
    group: GroupRequest,
    authorization: str | None = Header(default=None, alias="Authorization")
):
    # 1. Authenticate user
    if not authorization or not authorization.startswith("Bearer "):
        return JSONResponse(
            status_code=401,
            content={
                "type": "ERROR",
                "code": "AUTH_FAILED",
                "detail": "Missing or invalid authentication token"
            }
        )

    token = authorization.removeprefix("Bearer ")
    user = authenticate_user(token)

    if user is None:
        return JSONResponse(
            status_code=401,
            content={
                "type": "ERROR",
                "code": "AUTH_FAILED",
                "detail": "Authentication failed"
            }
        )

    # 2. Create group
    result = create_group(
        group.name,
        group.member_ids,
        user["user_id"]
    )

    if result is None:
        return JSONResponse(
            status_code=400,
            content={
                "type": "ERROR",
                "code": "INVALID_FORMAT",
                "detail": "Group name and member IDs are required"
            }
        )

    return result


@router.get("/api/groups")
async def list_groups_endpoint(
    authorization: str | None = Header(default=None, alias="Authorization")
):
    # 1. Authenticate user
    if not authorization or not authorization.startswith("Bearer "):
        return JSONResponse(
            status_code=401,
            content={
                "type": "ERROR",
                "code": "AUTH_FAILED",
                "detail": "Missing or invalid authentication token"
            }
        )

    token = authorization.removeprefix("Bearer ")
    user = authenticate_user(token)

    if user is None:
        return JSONResponse(
            status_code=401,
            content={
                "type": "ERROR",
                "code": "AUTH_FAILED",
                "detail": "Authentication failed"
            }
        )

    return {"groups": get_user_groups(user["user_id"])}
