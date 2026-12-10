import uuid

import pytest

from fastapi.testclient import TestClient

from server.main import app
from server import database

from server.auth import authenticate_user

from server.repositories import (
    save_message,
    get_missed_messages,
    get_conversation_members,
    get_history,
    create_group
)


@pytest.fixture
def client(tmp_path, monkeypatch):

    monkeypatch.setattr(
        database,
        "DB_PATH",
        tmp_path / "test.db"
    )

    database.init_db()

    with TestClient(app) as test_client:
        yield test_client


def register_user(client, username):

    response = client.post(
        "/api/register",
        json={
            "username": username,
            "password": "password123"
        }
    )

    assert response.status_code == 201

    return response.json()


def login_user(client, username):

    response = client.post(
        "/api/login",
        json={
            "username": username,
            "password": "password123"
        }
    )

    assert response.status_code == 200

    return response.json()


def auth_header(token):
    return {
        "Authorization": f"Bearer {token}"
    }


def private_chat(client, token, other_user_id):

    response = client.post(
        "/api/conversations",
        headers=auth_header(token),
        json={
            "type": "private",
            "with_user_id": other_user_id
        }
    )

    assert response.status_code == 200

    return response.json()["conversation_id"]


def test_registration(client):

    user = register_user(client, "Alice")

    assert user["username"] == "Alice"
    assert isinstance(user["user_id"], int)
    assert "password_hash" not in user


def test_duplicate_username(client):

    register_user(client, "Alice")

    response = client.post(
        "/api/register",
        json={
            "username": "Alice",
            "password": "differentpassword"
        }
    )

    assert response.status_code == 409
    assert response.json()["code"] == "USERNAME_TAKEN"


def test_password_not_stored_in_plaintext(client):

    register_user(client, "Alice")

    with database.database_connection() as conn:
        row = conn.execute("""
            SELECT password_hash
            FROM users
            WHERE username = ?
        """, ("Alice",)).fetchone()

        assert row["password_hash"] != "password123"


def test_login_and_token(client):

    user = register_user(client, "Alice")
    session = login_user(client, "Alice")

    authenticated = authenticate_user(
        session["token"]
    )

    assert authenticated["user_id"] == user["user_id"]
    assert authenticated["username"] == "Alice"


def test_wrong_password(client):

    register_user(client, "Alice")

    response = client.post(
        "/api/login",
        json={
            "username": "Alice",
            "password": "wrong"
        }
    )

    assert response.status_code == 401
    assert response.json()["code"] == "AUTH_FAILED"


def test_missing_token(client):

    response = client.get("/api/users")

    assert response.status_code == 401
    assert response.json()["code"] == "AUTH_FAILED"


def test_users_excludes_caller(client):

    register_user(client, "Alice")
    bob = register_user(client, "Bob")

    alice = login_user(client, "Alice")

    response = client.get(
        "/api/users",
        headers=auth_header(alice["token"])
    )

    assert response.status_code == 200
    assert response.json() == [bob]


def test_private_conversation_not_duplicated(client):

    register_user(client, "Alice")
    bob = register_user(client, "Bob")

    alice = login_user(client, "Alice")

    first = private_chat(
        client,
        alice["token"],
        bob["user_id"]
    )

    second = private_chat(
        client,
        alice["token"],
        bob["user_id"]
    )

    assert first == second


def test_duplicate_message(client):

    alice = register_user(client, "Alice")
    bob = register_user(client, "Bob")

    session = login_user(client, "Alice")

    conversation_id = private_chat(
        client,
        session["token"],
        bob["user_id"]
    )

    client_id = str(uuid.uuid4())

    first = save_message(
        conversation_id,
        alice["user_id"],
        "Hello Bob",
        client_id
    )

    second = save_message(
        conversation_id,
        alice["user_id"],
        "Hello Bob",
        client_id
    )

    assert first["duplicate"] is False
    assert second["duplicate"] is True

    assert first["message_id"] == second["message_id"]
    assert first["timestamp"] == second["timestamp"]

    history = get_history(
        bob["user_id"],
        conversation_id
    )

    assert len(history) == 1


def test_group_membership(client):

    alice = register_user(client, "Alice")
    bob = register_user(client, "Bob")
    charlie = register_user(client, "Charlie")

    group = create_group(
        "Networks Team",
        [bob["user_id"], charlie["user_id"]],
        alice["user_id"]
    )

    assert group["type"] == "group"

    members = get_conversation_members(
        group["conversation_id"]
    )

    assert set(members) == {
        alice["user_id"],
        bob["user_id"],
        charlie["user_id"]
    }


def test_missed_messages_across_conversations(client):

    alice = register_user(client, "Alice")
    bob = register_user(client, "Bob")
    charlie = register_user(client, "Charlie")
    outsider = register_user(client, "Outsider")

    session = login_user(client, "Alice")

    conversation_id = private_chat(
        client,
        session["token"],
        bob["user_id"]
    )

    group = create_group(
        "Networks Team",
        [bob["user_id"], charlie["user_id"]],
        alice["user_id"]
    )

    save_message(
        conversation_id,
        alice["user_id"],
        "Private message",
        str(uuid.uuid4())
    )

    save_message(
        group["conversation_id"],
        charlie["user_id"],
        "Group message",
        str(uuid.uuid4())
    )

    save_message(
        conversation_id,
        bob["user_id"],
        "Bob's own message",
        str(uuid.uuid4())
    )

    messages = get_missed_messages(
        bob["user_id"],
        0
    )

    assert [m["content"] for m in messages] == [
        "Private message",
        "Group message"
    ]

    assert get_missed_messages(
        outsider["user_id"],
        0
    ) == []


def test_unauthorized_history(client):

    alice = register_user(client, "Alice")
    bob = register_user(client, "Bob")

    register_user(client, "Charlie")

    alice_session = login_user(client, "Alice")
    charlie_session = login_user(client, "Charlie")

    conversation_id = private_chat(
        client,
        alice_session["token"],
        bob["user_id"]
    )

    response = client.get(
        f"/api/history/{conversation_id}",
        headers=auth_header(
            charlie_session["token"]
        )
    )

    assert response.status_code == 403
    assert response.json()["code"] == "NOT_A_MEMBER"


def test_database_persistence(client):

    user = register_user(client, "Alice")

    session = login_user(client, "Alice")

    database.init_db()

    authenticated = authenticate_user(
        session["token"]
    )

    assert authenticated["user_id"] == user["user_id"]

def test_message_persistence(client):

    alice = register_user(client, "Alice")
    bob = register_user(client, "Bob")

    session = login_user(client, "Alice")

    conversation_id = private_chat(
        client,
        session["token"],
        bob["user_id"]
    )

    client_id = str(uuid.uuid4())

    saved = save_message(
        conversation_id,
        alice["user_id"],
        "Persistent message",
        client_id
    )

    database.init_db()

    history = get_history(
        bob["user_id"],
        conversation_id
    )

    assert len(history) == 1

    assert history[0]["content"] == "Persistent message"

    assert history[0]["message_id"] == saved["message_id"]

    repeated = save_message(
        conversation_id,
        alice["user_id"],
        "Persistent message",
        client_id
    )

    assert repeated["duplicate"] is True

    assert repeated["message_id"] == saved["message_id"]

    assert repeated["timestamp"] == saved["timestamp"]