import sqlite3
import hashlib

from datetime import datetime, timezone

from server.database import database_connection


def utc_now():
    """return a UTC timestamp in ISO format"""
    return datetime.now(timezone.utc).isoformat()


def create_user(username, password_hash):
    """register a new user and return none if the username exists"""

    with database_connection() as conn:
        try:
            cursor = conn.execute("""
                INSERT INTO users (
                    username,
                    password_hash,
                    created_at
                )
                VALUES (?, ?, ?)
            """, (
                username,
                password_hash,
                utc_now()
            ))

            return {
                "user_id": cursor.lastrowid,
                "username": username
            }

        except sqlite3.IntegrityError:
            return None


def get_user_by_username(username):
    with database_connection() as conn:
        row = conn.execute("""
            SELECT user_id, username, password_hash
            FROM users
            WHERE username = ?
        """, (username,)).fetchone()

        return dict(row) if row else None


def get_username(user_id):
    with database_connection() as conn:
        row = conn.execute("""
            SELECT username
            FROM users
            WHERE user_id = ?
        """, (user_id,)).fetchone()

        return row["username"] if row else None


def get_users(user_id):
    """return all registered users except the caller"""

    with database_connection() as conn:
        rows = conn.execute("""
            SELECT user_id, username
            FROM users
            WHERE user_id != ?
            ORDER BY username
        """, (user_id,)).fetchall()

        return [dict(row) for row in rows]

def hash_token(token):
    return hashlib.sha256(
        token.encode("utf-8")
    ).hexdigest()


def save_session(token, user_id, expires_at):
    with database_connection() as conn:
        conn.execute("""
            INSERT INTO sessions (
                token_hash,
                user_id,
                expires_at
            )
            VALUES (?, ?, ?)
        """, (
            hash_token(token),
            user_id,
            expires_at
        ))


def get_user_by_token(token):
    """return the authenticated user or none"""

    if not isinstance(token, str) or not token:
        return None

    with database_connection() as conn:
        row = conn.execute("""
            SELECT u.user_id, u.username
            FROM sessions AS s

            JOIN users AS u
                ON s.user_id = u.user_id

            WHERE s.token_hash = ?
              AND s.expires_at > ?
        """, (
            hash_token(token),
            utc_now()
        )).fetchone()

        return dict(row) if row else None

def _conversation_object(conn, conversation_id, user_id):
    """Build the conversation format expected by Student 3."""

    row = conn.execute("""
        SELECT conversation_id, type, name
        FROM conversations
        WHERE conversation_id = ?
    """, (conversation_id,)).fetchone()

    if row is None:
        return None

    members = conn.execute("""
        SELECT u.user_id, u.username
        FROM conversation_members AS cm

        JOIN users AS u
            ON cm.user_id = u.user_id

        WHERE cm.conversation_id = ?
        ORDER BY u.user_id
    """, (conversation_id,)).fetchall()

    member_ids = [
        member["user_id"]
        for member in members
    ]

    if user_id not in member_ids:
        return None

    name = row["name"]

    if row["type"] == "private":
        name = next(
            (
                member["username"]
                for member in members
                if member["user_id"] != user_id
            ),
            ""
        )

    return {
        "conversation_id": row["conversation_id"],
        "type": row["type"],
        "name": name,
        "member_ids": member_ids
    }


def get_conversation_members(conversation_id):
    """Return user IDs belonging to a conversation."""

    with database_connection() as conn:
        rows = conn.execute("""
            SELECT user_id
            FROM conversation_members
            WHERE conversation_id = ?
            ORDER BY user_id
        """, (conversation_id,)).fetchall()

        return [row["user_id"] for row in rows]


def get_conversations(user_id):
    """Return every private and group chat of the user."""

    with database_connection() as conn:
        rows = conn.execute("""
            SELECT conversation_id
            FROM conversation_members
            WHERE user_id = ?
            ORDER BY conversation_id
        """, (user_id,)).fetchall()

        return [
            _conversation_object(
                conn,
                row["conversation_id"],
                user_id
            )
            for row in rows
        ]


def create_private_conversation(user_id, with_user_id):
    """return an existing private chat or create a new one"""

    if user_id == with_user_id:
        return None

    with database_connection() as conn:

        conn.execute("BEGIN IMMEDIATE")

        users = conn.execute("""
            SELECT COUNT(*) AS total
            FROM users
            WHERE user_id IN (?, ?)
        """, (user_id, with_user_id)).fetchone()

        if users["total"] != 2:
            return None

        existing = conn.execute("""
            SELECT c.conversation_id
            FROM conversations AS c

            JOIN conversation_members AS m1
                ON c.conversation_id = m1.conversation_id

            JOIN conversation_members AS m2
                ON c.conversation_id = m2.conversation_id

            WHERE c.type = 'private'
              AND m1.user_id = ?
              AND m2.user_id = ?
        """, (user_id, with_user_id)).fetchone()

        if existing:
            return _conversation_object(
                conn,
                existing["conversation_id"],
                user_id
            )

        cursor = conn.execute("""
            INSERT INTO conversations (
                type, name, created_by
            )
            VALUES ('private', NULL, ?)
        """, (user_id,))

        conversation_id = cursor.lastrowid

        conn.executemany("""
            INSERT INTO conversation_members (
                conversation_id, user_id
            )
            VALUES (?, ?)
        """, [
            (conversation_id, user_id),
            (conversation_id, with_user_id)
        ])

        return _conversation_object(
            conn,
            conversation_id,
            user_id
        )

def save_message(
    conversation_id,
    sender_id,
    content,
    client_message_id
):
    """save a new message or return its original ACK details"""

    with database_connection() as conn:

        conn.execute("BEGIN IMMEDIATE")

        member = conn.execute("""
            SELECT 1
            FROM conversation_members
            WHERE conversation_id = ?
              AND user_id = ?
        """, (
            conversation_id,
            sender_id
        )).fetchone()

        if member is None:
            raise PermissionError(
                "Not in this conversation"
            )

        
        existing = conn.execute("""
            SELECT message_id, timestamp
            FROM messages
            WHERE sender_id = ?
              AND client_message_id = ?
        """, (
            sender_id,
            client_message_id
        )).fetchone()

        if existing:
            return {
                "message_id": existing["message_id"],
                "timestamp": existing["timestamp"],
                "duplicate": True
            }

        timestamp = utc_now()

        cursor = conn.execute("""
            INSERT INTO messages (
                conversation_id,
                sender_id,
                client_message_id,
                content,
                timestamp
            )
            VALUES (?, ?, ?, ?, ?)
        """, (
            conversation_id,
            sender_id,
            client_message_id,
            content,
            timestamp
        ))

        return {
            "message_id": cursor.lastrowid,
            "timestamp": timestamp,
            "duplicate": False
        }

def get_history(user_id, conversation_id):
    """return full conversation history, oldest first"""

    with database_connection() as conn:

        member = conn.execute("""
            SELECT 1
            FROM conversation_members
            WHERE user_id = ?
              AND conversation_id = ?
        """, (
            user_id,
            conversation_id
        )).fetchone()

        if member is None:
            return None

        rows = conn.execute("""
            SELECT
                'NEW_MESSAGE' AS type,
                m.message_id,
                m.conversation_id,
                m.sender_id,
                u.username AS sender_name,
                m.content,
                m.timestamp

            FROM messages AS m

            JOIN users AS u
                ON m.sender_id = u.user_id

            WHERE m.conversation_id = ?

            ORDER BY m.message_id ASC
        """, (conversation_id,)).fetchall()

        return [dict(row) for row in rows]


def get_missed_messages(user_id, last_message_id):
    """get missed incoming messages across all chats"""

    with database_connection() as conn:

        rows = conn.execute("""
            SELECT
                'NEW_MESSAGE' AS type,
                m.message_id,
                m.conversation_id,
                m.sender_id,
                u.username AS sender_name,
                m.content,
                m.timestamp

            FROM messages AS m

            JOIN users AS u
                ON m.sender_id = u.user_id

            JOIN conversation_members AS cm
                ON m.conversation_id = cm.conversation_id

            WHERE cm.user_id = ?
              AND m.message_id > ?
              AND m.sender_id != ?

            ORDER BY m.message_id ASC
        """, (
            user_id,
            last_message_id,
            user_id
        )).fetchall()

        return [dict(row) for row in rows]

def create_group(name, member_ids, creator_id):
    """Create a persistent group and include its creator."""

    if not isinstance(name, str) or not name.strip():
        return None

    if not isinstance(member_ids, list):
        return None

    if any(type(uid) is not int for uid in member_ids):
        return None

    members = sorted(set([creator_id] + member_ids))

    if len(members) < 2:
        return None

    with database_connection() as conn:

        for uid in members:
            exists = conn.execute("""
                SELECT user_id
                FROM users
                WHERE user_id = ?
            """, (uid,)).fetchone()

            if exists is None:
                return None

        cursor = conn.execute("""
            INSERT INTO conversations (
                type, name, created_by
            )
            VALUES ('group', ?, ?)
        """, (name.strip(), creator_id))

        conversation_id = cursor.lastrowid

        conn.executemany("""
            INSERT INTO conversation_members (
                conversation_id, user_id
            )
            VALUES (?, ?)
        """, [
            (conversation_id, uid)
            for uid in members
        ])

        return _conversation_object(
            conn,
            conversation_id,
            creator_id
        )


def get_user_groups(user_id):
    """return all group conversations belonging to a user"""

    return [
        conversation
        for conversation in get_conversations(user_id)
        if conversation["type"] == "group"
    ]