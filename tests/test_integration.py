
import uuid

from fastapi.testclient import TestClient
from server.main import app

client = TestClient(app)


def new_id():
    return str(uuid.uuid4())


def create_test_group():
    response = client.post(
        "/api/groups",
        headers={"Authorization": "Bearer 1"},
        json={
            "name": "Integration Test Group",
            "member_ids": [2]
        }
    )
    assert response.status_code == 201
    return response.json()["conversation_id"]


def test_http_rejects_missing_authentication():
    response = client.post(
        "/api/messages",
        json={
            "client_message_id": new_id(),
            "conversation_id": 1,
            "content": "test"
        }
    )
    assert response.status_code == 401
    assert response.json()["code"] == "AUTH_FAILED"


def test_http_message_and_duplicate_prevention():
    conversation_id = create_test_group()
    message_id = new_id()

    data = {
        "client_message_id": message_id,
        "conversation_id": conversation_id,
        "content": "HTTP integration test"
    }

    headers = {"Authorization": "Bearer 1"}

    first = client.post("/api/messages", headers=headers, json=data)
    second = client.post("/api/messages", headers=headers, json=data)

    assert first.status_code == 200
    assert second.status_code == 200
    assert first.json()["type"] == "ACK"
    assert first.json()["message_id"] == second.json()["message_id"]


def test_http_message_reaches_websocket_client():
    conversation_id = create_test_group()

    with client.websocket_connect("/ws?token=2") as ws:
        response = client.post(
            "/api/messages",
            headers={"Authorization": "Bearer 1"},
            json={
                "client_message_id": new_id(),
                "conversation_id": conversation_id,
                "content": "HTTP to WebSocket"
            }
        )

        assert response.status_code == 200
        message = ws.receive_json()

        assert message["type"] == "NEW_MESSAGE"
        assert message["content"] == "HTTP to WebSocket"


def test_websocket_message_appears_in_http_sync():
    conversation_id = create_test_group()

    with client.websocket_connect("/ws?token=1") as ws:
        ws.send_json({
            "type": "SEND_MESSAGE",
            "client_message_id": new_id(),
            "conversation_id": conversation_id,
            "content": "WebSocket to HTTP"
        })

        ack = ws.receive_json()
        assert ack["type"] == "ACK"

    response = client.get(
        f"/api/sync?last_message_id=0",
        headers={"Authorization": "Bearer 2"}
    )

    assert response.status_code == 200
    messages = response.json()["messages"]

    matching = [
        message for message in messages
        if message["content"] == "WebSocket to HTTP"
    ]

    assert len(matching) == 1
