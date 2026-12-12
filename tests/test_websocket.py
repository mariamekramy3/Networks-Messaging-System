import time
import uuid

import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from server import websocket_protocol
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


def auth_header(user: dict) -> dict:
    return {"Authorization": f"Bearer {user['token']}"}


def private_conversation(creator: dict, other: dict) -> int:
    r = client.post("/api/conversations", json={"type": "private", "with_user_id": other["user_id"]},
                    headers=auth_header(creator))
    assert r.status_code in (200, 201), r.text
    body = r.json()
    conv_id = body.get("conversation_id", body.get("id"))
    assert conv_id is not None, f"unexpected conversation response: {body}"
    return conv_id


def connect(user: dict):
    return client.websocket_connect(f"/ws?token={user['token']}")


def send(ws, conv_id: int, content: str, client_id: str | None = None) -> str:
    cid = client_id or str(uuid.uuid4())
    ws.send_json({"type": "SEND_MESSAGE", "client_message_id": cid,
                  "conversation_id": conv_id, "content": content})
    return cid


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
    return private_conversation(alice, bob)


# ---------- authentication ----------
def test_invalid_token_is_rejected():
    with client.websocket_connect("/ws?token=not-a-real-token") as ws:
        reply = ws.receive_json()
        assert reply["type"] == "ERROR"
        assert reply["code"] == "AUTH_FAILED"


def test_numeric_legacy_tokens_no_longer_work():
    with client.websocket_connect("/ws?token=1") as ws:
        assert ws.receive_json()["code"] == "AUTH_FAILED"


# ---------- basic protocol ----------
def test_ping_gets_pong(alice):
    with connect(alice) as ws:
        ws.send_json({"type": "PING"})
        assert ws.receive_json()["type"] == "PONG"


def test_invalid_json_gets_error(alice):
    with connect(alice) as ws:
        ws.send_text("this is not json")
        reply = ws.receive_json()
        assert reply["code"] == "INVALID_FORMAT"


def test_json_that_is_not_an_object_gets_error(alice):
    with connect(alice) as ws:
        ws.send_text("[1, 2, 3]")
        assert ws.receive_json()["code"] == "INVALID_FORMAT"


def test_invalid_conversation_id_gets_error(alice):
    with connect(alice) as ws:
        ws.send_json({"type": "SEND_MESSAGE", "client_message_id": "x",
                      "conversation_id": -5, "content": "hi"})
        assert ws.receive_json()["code"] == "INVALID_FORMAT"


def test_empty_content_gets_error(alice, conv_ab):
    with connect(alice) as ws:
        send(ws, conv_ab, "   ")
        assert ws.receive_json()["code"] == "INVALID_FORMAT"


# ---------- messaging ----------
def test_message_is_acked_and_delivered_with_real_username(alice, bob, conv_ab):
    with connect(alice) as ws_a, connect(bob) as ws_b:
        cid = send(ws_a, conv_ab, "hello from alice")

        ack = ws_a.receive_json()
        assert ack["type"] == "ACK"
        assert ack["client_message_id"] == cid

        msg = ws_b.receive_json()
        assert msg["type"] == "NEW_MESSAGE"
        assert msg["content"] == "hello from alice"
        assert msg["sender_id"] == alice["user_id"]
        assert msg["sender_name"] == alice["username"]
        assert msg["message_id"] == ack["message_id"]
        assert msg["timestamp"] == ack["timestamp"]


def test_exactly_one_ack_per_send(alice, bob, conv_ab):
    with connect(alice) as ws_a, connect(bob):
        send(ws_a, conv_ab, "one ack please")
        assert ws_a.receive_json()["type"] == "ACK"
        ws_a.send_json({"type": "PING"})
        assert ws_a.receive_json()["type"] == "PONG"  # a second ACK would show up here


def test_duplicate_is_not_saved_or_delivered_twice(alice, bob, conv_ab):
    with connect(alice) as ws_a, connect(bob) as ws_b:
        cid = send(ws_a, conv_ab, "only once please")
        ack1 = ws_a.receive_json()

        send(ws_a, conv_ab, "only once please", client_id=cid)  # a retry
        ack2 = ws_a.receive_json()
        assert ack2 == ack1  # same message_id AND same timestamp

        send(ws_a, conv_ab, "sentinel")
        ws_a.receive_json()

        first = ws_b.receive_json()
        second = ws_b.receive_json()
        assert first["content"] == "only once please"
        assert second["content"] == "sentinel"  # nothing duplicated in between


def test_non_member_cannot_send_to_private_conversation(carol, conv_ab):
    with connect(carol) as ws:
        send(ws, conv_ab, "let me in")
        reply = ws.receive_json()
        assert reply["type"] == "ERROR"
        assert reply["code"] == "NOT_A_MEMBER"


def test_unknown_conversation_is_rejected(alice):
    with connect(alice) as ws:
        send(ws, 999999, "hello?")
        assert ws.receive_json()["code"] == "NOT_A_MEMBER"


def test_message_is_persisted_in_history(alice, conv_ab):
    with connect(alice) as ws:
        send(ws, conv_ab, "persisted text 42")
        ws.receive_json()
    r = client.get(f"/api/history/{conv_ab}", headers=auth_header(alice))
    assert r.status_code == 200
    assert "persisted text 42" in r.text


# ---------- groups ----------
def test_group_message_reaches_all_members(alice, bob, carol):
    r = client.post("/api/groups", headers=auth_header(alice),
                    json={"name": "test group", "member_ids": [bob["user_id"], carol["user_id"]]})
    assert r.status_code == 201, r.text
    group_id = r.json()["conversation_id"]
    with connect(alice) as ws_a, connect(bob) as ws_b, connect(carol) as ws_c:
        send(ws_a, group_id, "hello group")
        assert ws_a.receive_json()["type"] == "ACK"
        assert ws_b.receive_json()["content"] == "hello group"
        assert ws_c.receive_json()["content"] == "hello group"


# ---------- offline sync ----------
def test_offline_user_gets_missed_messages_on_sync(alice, bob, conv_ab):
    with connect(alice) as ws_a:  # bob is offline the whole time
        send(ws_a, conv_ab, "before marker")
        marker = ws_a.receive_json()["message_id"]
        send(ws_a, conv_ab, "missed one")
        ws_a.receive_json()
        send(ws_a, conv_ab, "missed two")
        ws_a.receive_json()

    with connect(bob) as ws_b:
        ws_b.send_json({"type": "SYNC", "last_message_id": marker})
        reply = ws_b.receive_json()
        assert reply["type"] == "SYNC_RESULT"
        assert [m["content"] for m in reply["messages"]] == ["missed one", "missed two"]
        assert all(m["sender_name"] == alice["username"] for m in reply["messages"])


def test_invalid_sync_cursor_gets_error(alice):
    with connect(alice) as ws:
        ws.send_json({"type": "SYNC", "last_message_id": "abc"})
        assert ws.receive_json()["code"] == "INVALID_FORMAT"


# ---------- connection handling ----------
def test_silent_connection_is_closed_by_heartbeat_timeout(alice, monkeypatch):
    monkeypatch.setattr(websocket_protocol, "HEARTBEAT_TIMEOUT", 1)  # 1s instead of 10s
    with connect(alice) as ws:
        time.sleep(1.6)
        with pytest.raises(WebSocketDisconnect):
            ws.receive_json()


def test_closing_one_client_does_not_break_others(alice, bob, carol, conv_ab):
    with connect(alice) as ws_a:
        with connect(carol):
            pass  # carol connects, then disconnects
        with connect(bob) as ws_b:
            send(ws_a, conv_ab, "still working")
            assert ws_a.receive_json()["type"] == "ACK"
            assert ws_b.receive_json()["content"] == "still working"


def test_second_device_disconnect_keeps_first_device(alice, bob, conv_ab):
    with connect(bob) as ws_b1:
        with connect(bob):
            pass  # bob's second device leaves
        with connect(alice) as ws_a:
            send(ws_a, conv_ab, "for bob's first device")
            ws_a.receive_json()
            assert ws_b1.receive_json()["content"] == "for bob's first device"


# ---------- metrics ----------
def test_metrics_endpoint_has_expected_fields():
    data = client.get("/metrics").json()
    for key in ("active_connections", "messages_total", "messages_per_second",
                "avg_processing_ms", "duplicates_blocked"):
        assert key in data