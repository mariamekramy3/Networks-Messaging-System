# Protocol Specification (v0.2)

## 1. General rules
- All messages are JSON objects with a "type" field.
- Field names use snake_case.
- IDs: `client_message_id` is a UUID made by the client; `message_id` is an integer made by the database.
- Timestamps are ISO 8601 strings in UTC.

## 2. Authentication
1. The user registers or logs in over HTTP:
   - POST /api/register  { username, password }
   - POST /api/login     { username, password }  ->  { token, user_id }
2. The client keeps the token and uses it for everything else:
   - WebSocket: ws://SERVER_IP:8000/ws?token=TOKEN
   - HTTP: header "Authorization: Bearer TOKEN"
3. The server finds the sender from the token. It never trusts a sender field sent by the client.

## 3. Messages: Client -> Server
| type          | fields                                                    |
|---------------|-----------------------------------------------------------|
| SEND_MESSAGE  | client_message_id, conversation_id, content               |
| SYNC          | last_message_id                                           |
| ACK_DELIVERED | message_id                                                |
| PING          | (none)                                                    |

## 4. Messages: Server -> Client
| type        | fields                                                                          |
|-------------|---------------------------------------------------------------------------------|
| ACK         | client_message_id, message_id, timestamp                                        |
| NEW_MESSAGE | message_id, conversation_id, sender_id, sender_name, content, timestamp         |
| SYNC_RESULT | messages (list of NEW_MESSAGE objects, oldest first)                            |
| PONG        | (none)                                                                          |
| ERROR       | code, detail                                                                    |

## 5. Error codes
| code              | meaning                                         |
|-------------------|-------------------------------------------------|
| AUTH_FAILED       | missing, wrong, or expired token                |
| INVALID_FORMAT    | bad JSON or missing field                       |
| NOT_A_MEMBER      | user is not in that conversation                |
| DUPLICATE_MESSAGE | same client_message_id already saved (ACK resent) |
| SERVER_ERROR      | unexpected failure                              |

## 6. Delivery rules (no loss, no duplicates)
1. Client sends SEND_MESSAGE with a new client_message_id.
2. Server saves it in the database first.
3. Server sends ACK to the sender, then NEW_MESSAGE to the other members.
4. If the client gets no ACK, it resends with the SAME client_message_id.
5. If that id is already saved, the server returns the existing ACK and creates nothing new.
6. The client ignores any NEW_MESSAGE whose message_id it already displayed.

## 7. Sync after reconnect
1. Client sends SYNC with the last message_id it stored (0 if none).
2. Server replies with SYNC_RESULT containing every newer message the user may see, oldest first.
3. Messages arriving during the sync are delivered normally; the client skips duplicates by message_id.

## 8. Shared Python functions
```python
# Student 2 (database.py / repositories.py / auth.py)
save_message(conversation_id: int, sender_id: int, content: str, client_message_id: str) -> dict
    # returns {"message_id": int, "timestamp": str, "duplicate": bool}
get_missed_messages(user_id: int, last_message_id: int) -> list[dict]
authenticate_user(token: str) -> dict | None
    # returns {"user_id": int, "username": str} or None
get_conversation_members(conversation_id: int) -> list[int]
    # returns user ids

# Student 1 (message_service.py)
process_message(user_id: int, data: dict) -> dict
    # validates, saves, notifies; returns the ACK dict
notify_recipients(message: dict, member_ids: list[int]) -> None
get_metrics() -> dict
    # {"active_connections": int, "messages_total": int, "messages_per_second": float, "avg_latency_ms": float}

# Student 4 (group_service.py)
create_group(creator_id: int, name: str, member_ids: list[int]) -> int
    # returns conversation_id
```

## 9. HTTP endpoints (Student 4)
| method | endpoint                | purpose                          |
|--------|-------------------------|----------------------------------|
| POST   | /api/register           | create account                   |
| POST   | /api/login              | get token                        |
| POST   | /api/messages           | send a message (same fields as SEND_MESSAGE) |
| GET    | /api/sync?last_message_id=N | long poll for new messages   |
| GET    | /api/conversations      | list the user's conversations    |
| GET    | /api/history/{conversation_id} | full history              |
| POST   | /api/groups             | create a group                   |
| GET    | /api/metrics            | server statistics                |