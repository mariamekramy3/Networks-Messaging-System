"""Tests for group chat: creation, membership, delivery, offline sync and isolation."""
import uuid

import pytest
from fastapi.testclient import TestClient

from server.main import app

client = TestClient(app)
PASSWORD = "test-password-123"


# ---------- helpers ----------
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


def connect(user: dict):
    return client.websocket_connect(f"/ws?token={user['token']}")


def send(ws, conv_id: int, content: str) -> None:
    ws.send_json({"type": "SEND_MESSAGE", "client_message_id": str(uuid.uuid4()),
                  "conversation_id": conv_id, "content": content})


def create_group(creator: dict, name: str, members: list):
    return client.post("/api/groups", headers=auth(creator),
                       json={"name": name, "member_ids": [m["user_id"] for m in members]})


# ---------- fixtures ----------
@pytest.fixture(scope="module")
def alice():
    return make_user("alice")


@pytest.fixture(scope="module")
def bob():
    return make_user("bob")


@pytest.fixture(scope="module")
def carol():
    return make_user("carol")


@pytest.fixture(scope="module")
def dave():
    return make_user("dave")  # never joins the group


@pytest.fixture(scope="module")
def group(alice, bob, carol):
    r = create_group(alice, "Study Group", [bob, carol])
    assert r.status_code == 201, r.text
    return r.json()


# ---------- creating groups ----------
def test_create_group_returns_the_conversation(alice, bob, carol, group):
    assert group["type"] == "group"
    assert group["name"] == "Study Group"
    assert set(group["member_ids"]) == {alice["user_id"], bob["user_id"], carol["user_id"]}  # creator included


def test_group_creation_requires_a_token(bob):
    r = client.post("/api/groups", json={"name": "x", "member_ids": [bob["user_id"]]})
    assert r.status_code == 401


def test_group_needs_a_name(alice, bob):
    r = create_group(alice, "   ", [bob])
    assert r.status_code == 400
    assert r.json()["code"] == "INVALID_FORMAT"


def test_group_needs_at_least_one_other_member(alice):
    r = create_group(alice, "Lonely", [])
    assert r.status_code == 400


def test_group_with_unknown_member_is_rejected(alice):
    r = client.post("/api/groups", headers=auth(alice),
                    json={"name": "Ghosts", "member_ids": [999999]})
    assert r.status_code == 400


# ---------- listing ----------
def test_group_is_listed_for_every_member(alice, bob, carol, group):
    for user in (alice, bob, carol):
        convs = client.get("/api/conversations", headers=auth(user)).json()
        match = [c for c in convs if c["conversation_id"] == group["conversation_id"]]
        assert len(match) == 1
        assert match[0]["type"] == "group"
        assert match[0]["name"] == "Study Group"  # a group keeps its own name for everyone


def test_groups_endpoint_lists_only_groups(alice, bob, group):
    r = client.post("/api/conversations", headers=auth(alice),
                    json={"type": "private", "with_user_id": bob["user_id"]})
    private_id = r.json()["conversation_id"]
    groups = client.get("/api/groups", headers=auth(alice)).json()["groups"]
    ids = [g["conversation_id"] for g in groups]
    assert group["conversation_id"] in ids
    assert private_id not in ids
    assert all(g["type"] == "group" for g in groups)


# ---------- delivery ----------
def test_group_message_reaches_all_members(alice, bob, carol, group):
    conv = group["conversation_id"]
    with connect(alice) as ws_a, connect(bob) as ws_b, connect(carol) as ws_c:
        send(ws_a, conv, "hello group")
        assert ws_a.receive_json()["type"] == "ACK"
        for ws in (ws_b, ws_c):
            msg = ws.receive_json()
            assert msg["type"] == "NEW_MESSAGE"
            assert msg["content"] == "hello group"
            assert msg["conversation_id"] == conv
            assert msg["sender_name"] == alice["username"]


def test_offline_member_gets_a_group_message_exactly_once(alice, carol, group):
    conv = group["conversation_id"]
    text = f"missed while offline {uuid.uuid4().hex}"
    with connect(alice) as ws_a:  # carol is offline the whole time
        send(ws_a, conv, text)
        assert ws_a.receive_json()["type"] == "ACK"

    with connect(carol) as ws_c:
        ws_c.send_json({"type": "SYNC", "last_message_id": 0})
        reply = ws_c.receive_json()
        assert reply["type"] == "SYNC_RESULT"
        assert len([m for m in reply["messages"] if m["content"] == text]) == 1


# ---------- isolation ----------
def test_outsider_cannot_send_to_the_group(dave, group):
    r = client.post("/api/messages", headers=auth(dave),
                    json={"client_message_id": str(uuid.uuid4()),
                          "conversation_id": group["conversation_id"], "content": "let me in"})
    assert r.status_code == 403
    assert r.json()["code"] == "NOT_A_MEMBER"


def test_outsider_cannot_read_the_group_history(dave, group):
    r = client.get(f"/api/history/{group['conversation_id']}", headers=auth(dave))
    assert r.status_code == 403
    assert r.json()["code"] == "NOT_A_MEMBER"


def test_group_messages_never_appear_in_a_private_chat(alice, bob, group):
    r = client.post("/api/conversations", headers=auth(alice),
                    json={"type": "private", "with_user_id": bob["user_id"]})
    private_id = r.json()["conversation_id"]
    text = f"group only {uuid.uuid4().hex}"
    with connect(alice) as ws_a:
        send(ws_a, group["conversation_id"], text)
        assert ws_a.receive_json()["type"] == "ACK"

    private_history = client.get(f"/api/history/{private_id}", headers=auth(alice)).json()
    group_history = client.get(f"/api/history/{group['conversation_id']}", headers=auth(alice)).json()
    assert all(m["content"] != text for m in private_history)
    assert any(m["content"] == text for m in group_history)
