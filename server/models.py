from typing import Literal

from pydantic import BaseModel, Field, StrictStr, StrictInt


class RegisterRequest(BaseModel):
    username: StrictStr = Field(
        min_length=1,
        max_length=50
    )

    password: StrictStr = Field(
        min_length=1,
        max_length=128
    )


class LoginRequest(BaseModel):
    username: StrictStr = Field(
        min_length=1,
        max_length=50
    )

    password: StrictStr = Field(
        min_length=1,
        max_length=128
    )


class PrivateConversationRequest(BaseModel):
    type: Literal["private"]

    with_user_id: StrictInt