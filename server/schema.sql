CREATE TABLE IF NOT EXISTS users (
    user_id INTEGER PRIMARY KEY AUTOINCREMENT,
    username TEXT NOT NULL UNIQUE,
    password_hash TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS sessions (
    token_hash TEXT PRIMARY KEY,
    user_id INTEGER NOT NULL,
    expires_at TEXT NOT NULL,

    FOREIGN KEY (user_id)
        REFERENCES users(user_id)
        ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS conversations (
    conversation_id INTEGER PRIMARY KEY AUTOINCREMENT,

    type TEXT NOT NULL
        CHECK (type IN ('private', 'group')),

    name TEXT,
    created_by INTEGER NOT NULL,

    FOREIGN KEY (created_by)
        REFERENCES users(user_id)
);

CREATE TABLE IF NOT EXISTS conversation_members (
    conversation_id INTEGER NOT NULL,
    user_id INTEGER NOT NULL,

    PRIMARY KEY (conversation_id, user_id),

    FOREIGN KEY (conversation_id)
        REFERENCES conversations(conversation_id)
        ON DELETE CASCADE,

    FOREIGN KEY (user_id)
        REFERENCES users(user_id)
        ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS messages (
    message_id INTEGER PRIMARY KEY AUTOINCREMENT,
    conversation_id INTEGER NOT NULL,
    sender_id INTEGER NOT NULL,
    client_message_id TEXT NOT NULL,
    content TEXT NOT NULL,
    timestamp TEXT NOT NULL,

    UNIQUE (sender_id, client_message_id),

    FOREIGN KEY (conversation_id, sender_id)
        REFERENCES conversation_members(
            conversation_id, user_id
        )
);

CREATE INDEX IF NOT EXISTS idx_messages_conversation
ON messages(conversation_id, message_id);

CREATE INDEX IF NOT EXISTS idx_members_user
ON conversation_members(user_id, conversation_id);

CREATE INDEX IF NOT EXISTS idx_sessions_user
ON sessions(user_id);