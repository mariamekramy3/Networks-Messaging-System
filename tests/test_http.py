"""Tests for Protocol B: HTTP messaging and long polling.

Every test uses freshly registered users with real logins, so nothing depends on
leftover data. Waiting for the 25 s long-poll timeout is avoided on purpose: each
sync here either has messages ready or is woken by a new message.
"""
import asyncio
import time
import uuid

import httpx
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


def message_body(conv_id: int, content: str, client_id: str | None = None) -> dict:
    return {"client_message_id": client_id or str(uuid.uuid4()),
            "conversation_id": conv_id, "content": content}


def post_message(user: dict, conv_id: int, content: str, client_id: str | None = None):
    return client.post("/api/messages", headers=auth(user),
                       json=message_body(conv_id, content, client_id))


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
def conv_ab(alice, bob):
    r = client.post("/api/conversations", headers=auth(alice),
                    json={"type": "private", "with_user_id": bob["user_id"]})
    assert r.status_code == 200, r.text
    return r.json()["conversation_id"]


# ---------- authentication ----------
def test_send_requires_token(conv_ab):
    r = client.post("/api/messages", json=message_body(conv_ab, "hi"))
    assert r.status_code == 401
    assert r.json()["code"] == "AUTH_FAILED"


def test_send_rejects_bad_token(conv_ab):
    r = client.post("/api/messages", headers={"Authorization": "Bearer not-a-real-token"},
                    json=message_body(conv_ab, "hi"))
    assert r.status_code == 401
    assert r.json()["code"] == "AUTH_FAILED"


def test_sync_requires_token():
    r = client.get("/api/sync", params={"last_message_id": 0})
    assert r.status_code == 401
    assert r.json()["code"] == "AUTH_FAILED"


# ---------- sending ----------
def test_send_returns_ack(alice, conv_ab):
    cid = str(uuid.uuid4())
    r = post_message(alice, conv_ab, "hello over http", cid)
    assert r.status_code == 200
    ack = r.json()
    assert ack["type"] == "ACK"
    assert ack["client_message_id"] == cid
    assert isinstance(ack["message_id"], int)
    assert "timestamp" in ack


def test_resend_with_same_client_id_is_saved_once(alice, conv_ab):
    cid = str(uuid.uuid4())
    first = post_message(alice, conv_ab, "only once", cid).json()
    second = post_message(alice, conv_ab, "only once", cid).json()
    assert first["message_id"] == second["message_id"]  # same message, not a new one
    history = client.get(f"/api/history/{conv_ab}", headers=auth(alice)).json()
    assert sum(1 for m in history if m["content"] == "only once") == 1


def test_non_member_cannot_send(carol, conv_ab):
    r = post_message(carol, conv_ab, "let me in")
    assert r.status_code == 403
    assert r.json()["code"] == "NOT_A_MEMBER"


def test_missing_field_gets_400(alice, conv_ab):
    r = client.post("/api/messages", headers=auth(alice),
                    json={"conversation_id": conv_ab, "content": "no client id"})
    assert r.status_code == 400
    assert r.json()["code"] == "INVALID_FORMAT"


def test_blank_content_gets_400(alice, conv_ab):
    r = post_message(alice, conv_ab, "   ")
    assert r.status_code == 400
    assert r.json()["code"] == "INVALID_FORMAT"


# ---------- receiving (sync) ----------
def test_sync_returns_missed_messages_in_order_without_waiting(alice, bob, conv_ab):
    first = post_message(alice, conv_ab, "missed one").json()
    post_message(alice, conv_ab, "missed two")
    start = time.perf_counter()
    r = client.get("/api/sync", params={"last_message_id": first["message_id"] - 1}, headers=auth(bob))
    assert r.status_code == 200
    assert [m["content"] for m in r.json()["messages"]] == ["missed one", "missed two"]
    assert time.perf_counter() - start < 5  # answered at once; it did not wait for the long-poll timeout


def test_sync_excludes_own_messages(alice, bob, conv_ab):
    mine = post_message(alice, conv_ab, "alice says").json()
    post_message(bob, conv_ab, "bob says")
    r = client.get("/api/sync", params={"last_message_id": mine["message_id"] - 1}, headers=auth(alice))
    assert [m["content"] for m in r.json()["messages"]] == ["bob says"]


def test_sync_rejects_negative_cursor(alice):
    r = client.get("/api/sync", params={"last_message_id": -1}, headers=auth(alice))
    assert r.status_code == 400
    assert r.json()["code"] == "INVALID_FORMAT"


def test_special_characters_arrive_exactly_as_typed(alice, bob, conv_ab):
    text = 'مرحبا "quotes" {braces} | pipe \\ backslash \\n typed-as-characters\nsecond line'
    ack = post_message(alice, conv_ab, text).json()
    r = client.get("/api/sync", params={"last_message_id": ack["message_id"] - 1}, headers=auth(bob))
    assert [m["content"] for m in r.json()["messages"]] == [text]


# ---------- the long poll itself ----------
async def make_user_async(ac: httpx.AsyncClient, prefix: str) -> dict:
    username = f"{prefix}_{uuid.uuid4().hex[:8]}"
    r = await ac.post("/api/register", json={"username": username, "password": PASSWORD})
    assert r.status_code == 201, r.text
    r = await ac.post("/api/login", json={"username": username, "password": PASSWORD})
    assert r.status_code == 200, r.text
    body = r.json()
    return {"username": username, "token": body["token"], "user_id": body["user_id"]}


@pytest.mark.asyncio
async def test_long_poll_is_held_open_then_woken_by_a_new_message():
    """The poll must wait while nothing is new, then return as soon as a message arrives."""
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test", timeout=30) as ac:
        alice = await make_user_async(ac, "alice")
        bob = await make_user_async(ac, "bob")
        r = await ac.post("/api/conversations", headers=auth(alice),
                          json={"type": "private", "with_user_id": bob["user_id"]})
        conv = r.json()["conversation_id"]

        first = await ac.post("/api/messages", headers=auth(alice), json=message_body(conv, "first"))
        cursor = first.json()["message_id"]

        poll = asyncio.create_task(
            ac.get("/api/sync", params={"last_message_id": cursor}, headers=auth(bob)))
        await asyncio.sleep(0.5)
        assert not poll.done()  # nothing new yet, so the server is holding the request open

        await ac.post("/api/messages", headers=auth(alice), json=message_body(conv, "second"))
        response = await asyncio.wait_for(poll, timeout=5)  # woken by the new message
        assert [m["content"] for m in response.json()["messages"]] == ["second"]
