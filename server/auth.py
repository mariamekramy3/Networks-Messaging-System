import hashlib
import hmac
import secrets

from datetime import datetime, timezone, timedelta

from fastapi import APIRouter, Request, Depends

from server.models import (
    RegisterRequest,
    LoginRequest,
    PrivateConversationRequest
)

from server.repositories import (
    create_user,
    get_user_by_username,
    save_session,
    get_user_by_token,
    get_users,
    get_conversations,
    create_private_conversation,
    get_history
)


router = APIRouter(prefix="/api")

PASSWORD_ITERATIONS = 600_000
SESSION_DURATION_HOURS = 24


class APIError(Exception):
    def __init__(self, status_code, code, detail):
        self.status_code = status_code
        self.code = code
        self.detail = detail



def hash_password(password):
    """create a SHA256 password hash"""

    salt = secrets.token_bytes(16)

    hashed = hashlib.pbkdf2_hmac(
        "sha256",
        password.encode("utf-8"),
        salt,
        PASSWORD_ITERATIONS
    )

    return (
        f"{PASSWORD_ITERATIONS}$"
        f"{salt.hex()}$"
        f"{hashed.hex()}"
    )


def verify_password(password, stored_hash):
    """verify a password without exposing the original"""

    try:
        iterations, salt_hex, hash_hex = stored_hash.split("$")

        calculated = hashlib.pbkdf2_hmac(
            "sha256",
            password.encode("utf-8"),
            bytes.fromhex(salt_hex),
            int(iterations)
        )

        return hmac.compare_digest(
            calculated.hex(),
            hash_hex
        )

    except (ValueError, TypeError):
        return False



def authenticate_user(token: str):
    """shared authentication for HTTP and WebSocket"""

    return get_user_by_token(token)


def require_user(request: Request):
    """Identify the caller using their Bearer token."""

    authorization = request.headers.get(
        "Authorization", ""
    )

    if not authorization.startswith("Bearer "):
        raise APIError(
            401,
            "AUTH_FAILED",
            "Missing or invalid authentication token"
        )

    token = authorization.removeprefix("Bearer ")

    user = authenticate_user(token)

    if user is None:
        raise APIError(
            401,
            "AUTH_FAILED",
            "Authentication failed"
        )

    return user



@router.post("/register", status_code=201)
def register(data: RegisterRequest):

    username = data.username.strip()

    if not username:
        raise APIError(
            400,
            "INVALID_FORMAT",
            "Username cannot be empty"
        )

    user = create_user(
        username,
        hash_password(data.password)
    )

    if user is None:
        raise APIError(
            409,
            "USERNAME_TAKEN",
            "Username already exists"
        )

    return user


@router.post("/login")
def login(data: LoginRequest):

    user = get_user_by_username(
        data.username.strip()
    )

    if user is None or not verify_password(
        data.password,
        user["password_hash"]
    ):
        raise APIError(
            401,
            "AUTH_FAILED",
            "Incorrect username or password"
        )

    token = secrets.token_urlsafe(32)

    expires_at = (
        datetime.now(timezone.utc)
        + timedelta(hours=SESSION_DURATION_HOURS)
    ).isoformat()

    save_session(
        token,
        user["user_id"],
        expires_at
    )

    return {
        "token": token,
        "user_id": user["user_id"],
        "username": user["username"]
    }



@router.get("/users")
def list_users(user=Depends(require_user)):

    return get_users(user["user_id"])



@router.get("/conversations")
def list_conversations(user=Depends(require_user)):

    return get_conversations(user["user_id"])


@router.post("/conversations")
def start_conversation(
    data: PrivateConversationRequest,
    user=Depends(require_user)
):

    conversation = create_private_conversation(
        user["user_id"],
        data.with_user_id
    )

    if conversation is None:
        raise APIError(
            400,
            "INVALID_FORMAT",
            "Invalid conversation participant"
        )

    return conversation



@router.get("/history/{conversation_id}")
def conversation_history(
    conversation_id: int,
    user=Depends(require_user)
):

    history = get_history(
        user["user_id"],
        conversation_id
    )

    if history is None:
        raise APIError(
            403,
            "NOT_A_MEMBER",
            "Not in this conversation"
        )

    return history