import asyncio
from fastapi import APIRouter, Header, HTTPException
from pydantic import BaseModel
from fastapi.responses import JSONResponse
from server.group_service import create_group, get_user_groups
from server.message_service import (
    authenticate_user,
    process_message,
    get_missed_messages,
    get_poll_condition,
    get_poll_version,
    record_http_client
)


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
    # 1. Check the authentication header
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

    # 2. Authenticate the user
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

    # 3. Process the message using the shared messaging service
    result = await process_message(
        user["user_id"],
        message.model_dump(),
        send_ws_ack=False
    )

    # 4. Handle errors returned by the messaging service
    if result["type"] == "ERROR":
        status_code = 403 if result["code"] == "NOT_A_MEMBER" else 400

        return JSONResponse(
            status_code=status_code,
            content=result
        )

    # 5. Return the acknowledgement through HTTP
    return result


@router.get("/api/sync")
async def sync_messages(
    last_message_id: int = 0,
    authorization: str | None = Header(default=None, alias="Authorization")
):
    # 1. Authenticate the user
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

    # 2. Validate the cursor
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
    record_http_client(user_id)

    # 3. Get the shared notification condition and current version
    condition = get_poll_condition(user_id)
    version = get_poll_version(user_id)

    # 4. Check for messages immediately
    messages = get_missed_messages(user_id, last_message_id)

    if messages:
        return {"messages": messages}

    # 5. Wait for a new message, up to 25 seconds
    try:
        async with condition:
            # Check whether a notification arrived before we started waiting
            if get_poll_version(user_id) == version:
                await asyncio.wait_for(condition.wait(), timeout=25)

    except asyncio.TimeoutError:
        pass

    # 6. Return any messages received while waiting
    messages = get_missed_messages(user_id, last_message_id)

    return {"messages": messages}

class GroupRequest(BaseModel):
    name: str
    member_ids: list[int]


@router.post("/api/groups", status_code=201)
async def create_group_endpoint(
    group: GroupRequest,
    authorization: str | None = Header(default=None, alias="Authorization")
):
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