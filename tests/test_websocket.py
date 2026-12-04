import uuid

from fastapi.testclient import TestClient

from server.main import app

client = TestClient(app)


def new_id() -> str:
    return str(uuid.uuid4())


def send(ws, content: str, client_id: str | None = None) -> str:
    """Send a SEND_MESSAGE and return the client_message_id used."""
    cid = client_id or new_id()
    ws.send_json({
        "type": "SEND_MESSAGE",
        "client_message_id": cid,
        "conversation_id": 1,
        "content": content,
    })
    return cid


def test_bad_token_is_rejected():
    with client.websocket_connect("/ws?token=99") as ws:
        reply = ws.receive_json()
        assert reply["type"] == "ERROR"
        assert reply["code"] == "AUTH_FAILED"


def test_ping_gets_pong():
    with client.websocket_connect("/ws?token=1") as ws:
        ws.send_json({"type": "PING"})
        assert ws.receive_json()["type"] == "PONG"


def test_invalid_json_gets_error():
    with client.websocket_connect("/ws?token=1") as ws:
        ws.send_text("this is not json")
        reply = ws.receive_json()
        assert reply["type"] == "ERROR"
        assert reply["code"] == "INVALID_FORMAT"


def test_missing_field_gets_error():
    with client.websocket_connect("/ws?token=1") as ws:
        ws.send_json({"type": "SEND_MESSAGE", "conversation_id": 1})
        reply = ws.receive_json()
        assert reply["type"] == "ERROR"
        assert reply["code"] == "INVALID_FORMAT"


def test_message_is_acked_and_delivered():
    with client.websocket_connect("/ws?token=1") as ws1, \
         client.websocket_connect("/ws?token=2") as ws2:
        cid = send(ws1, "hello from user1")

        ack = ws1.receive_json()
        assert ack["type"] == "ACK"
        assert ack["client_message_id"] == cid

        msg = ws2.receive_json()
        assert msg["type"] == "NEW_MESSAGE"
        assert msg["content"] == "hello from user1"
        assert msg["sender_id"] == 1
        assert msg["message_id"] == ack["message_id"]


def test_duplicate_is_not_saved_or_delivered_twice():
    with client.websocket_connect("/ws?token=1") as ws1, \
         client.websocket_connect("/ws?token=2") as ws2:
        cid = send(ws1, "only once please")
        ack1 = ws1.receive_json()

        send(ws1, "only once please", client_id=cid)  # same id = a retry
        ack2 = ws1.receive_json()
        assert ack2["type"] == "ACK"
        assert ack2["message_id"] == ack1["message_id"]  # same message, not a new one

        # A different message afterwards: user2 must see the original, then this one
        send(ws1, "sentinel")
        ws1.receive_json()

        first = ws2.receive_json()
        second = ws2.receive_json()
        assert first["content"] == "only once please"
        assert second["content"] == "sentinel"  # no duplicate in between


def test_offline_user_gets_missed_messages_on_sync():
    # user2 is offline the whole time user1 sends
    with client.websocket_connect("/ws?token=1") as ws1:
        send(ws1, "before marker")
        marker = ws1.receive_json()["message_id"]

        send(ws1, "missed one")
        ws1.receive_json()
        send(ws1, "missed two")
        ws1.receive_json()

    with client.websocket_connect("/ws?token=2") as ws2:
        ws2.send_json({"type": "SYNC", "last_message_id": marker})
        reply = ws2.receive_json()
        assert reply["type"] == "SYNC_RESULT"
        contents = [m["content"] for m in reply["messages"]]
        assert contents == ["missed one", "missed two"]  # in order, no extras


def test_closing_one_client_does_not_break_others():
    with client.websocket_connect("/ws?token=1") as ws1:
        with client.websocket_connect("/ws?token=3"):
            pass  # user3 connects and then disconnects

        with client.websocket_connect("/ws?token=2") as ws2:
            send(ws1, "still working")
            assert ws1.receive_json()["type"] == "ACK"
            assert ws2.receive_json()["content"] == "still working"


def test_metrics_endpoint_has_expected_fields():
    data = client.get("/metrics").json()
    for key in ("active_connections", "messages_total", "messages_per_second",
                "avg_processing_ms", "duplicates_blocked"):
        assert key in data