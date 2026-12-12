"""Cross-protocol tests: a WebSocket user and an HTTP user share the same chats."""
import uuid

import pytest
from fastapi.testclient import TestClient

from server.main import app

client = TestClient(app)
PASSWORD = "test-password-123"


# ---------- helpers ----------
def new_id() -> str:
    return str(uuid.uuid4())


def make_user(prefix: str) -> dict:
    username = f"{prefix}_{uuid.uuid4().hex[:8]}"
    r = client.post("/api/register", json={"username": username, "password": PASSWORD})
    assert r.status_code == 201, r.text
    r = client.post("/api/login", json={"username": username, "password": PASSWORD})
    assert r.status_code == 200, r.text
    body = r.json()
    return {"username": username, "token": body["token"], "user_id": body["user_id"]}


def auth(user: dict) -> dict:
    return {"Authorization": f"Bearer {user['token']}"}


def create_test_group(creator: dict, other: dict) -> int:
    response = client.post("/api/groups", headers=auth(creator),
                           json={"name": "Integration Test Group", "member_ids": [other["user_id"]]})
    assert response.status_code == 201, response.text
    return response.json()["conversation_id"]


@pytest.fixture(scope="module")
def alice():
    return make_user("alice")


@pytest.fixture(scope="module")
def bob():
    return make_user("bob")


# ---------- tests ----------
def test_http_rejects_missing_authentication():
    response = client.post("/api/messages",
                           json={"client_message_id": new_id(), "conversation_id": 1, "content": "test"})
    assert response.status_code == 401
    assert response.json()["code"] == "AUTH_FAILED"


def test_http_message_and_duplicate_prevention(alice, bob):
    conversation_id = create_test_group(alice, bob)
    data = {"client_message_id": new_id(), "conversation_id": conversation_id,
            "content": "HTTP integration test"}

    first = client.post("/api/messages", headers=auth(alice), json=data)
    second = client.post("/api/messages", headers=auth(alice), json=data)

    assert first.status_code == 200
    assert second.status_code == 200
    assert first.json()["type"] == "ACK"
    assert first.json()["message_id"] == second.json()["message_id"]


def test_http_message_reaches_websocket_client(alice, bob):
    conversation_id = create_test_group(alice, bob)

    with client.websocket_connect(f"/ws?token={bob['token']}") as ws:
        response = client.post("/api/messages", headers=auth(alice),
                               json={"client_message_id": new_id(),
                                     "conversation_id": conversation_id,
                                     "content": "HTTP to WebSocket"})
        assert response.status_code == 200
        message = ws.receive_json()

        assert message["type"] == "NEW_MESSAGE"
        assert message["content"] == "HTTP to WebSocket"
        assert message["sender_name"] == alice["username"]


def test_websocket_message_appears_in_http_sync(alice, bob):
    conversation_id = create_test_group(alice, bob)

    with client.websocket_connect(f"/ws?token={alice['token']}") as ws:
        ws.send_json({"type": "SEND_MESSAGE", "client_message_id": new_id(),
                      "conversation_id": conversation_id, "content": "WebSocket to HTTP"})
        ack = ws.receive_json()
        assert ack["type"] == "ACK"

    response = client.get("/api/sync", params={"last_message_id": ack["message_id"] - 1},
                          headers=auth(bob))
    assert response.status_code == 200
    matching = [m for m in response.json()["messages"] if m["content"] == "WebSocket to HTTP"]
    assert len(matching) == 1
