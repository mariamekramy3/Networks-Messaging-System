# CSEN 503 — Real-Time Client-Server Messaging System

A local-network chat system. One laptop runs a FastAPI server, and phones chat with each other through a mobile-friendly web app in their browser. No app install is needed.

**Team:** Mariam Ekramy, Maryam Breik, Sara Elesseily, Arwa Sakr

## Features

- **Two application-layer protocols:** WebSocket and HTTP long polling. Users can switch between them from a dropdown, and users on different protocols can chat with each other.
- **Reliable delivery:** no message loss or duplication. Unacknowledged messages are kept in an outbox and resent, and duplicates are blocked by a `client_message_id`.
- **Offline sync:** missed messages are delivered automatically when a phone reconnects.
- **Registration and persistent storage:** accounts and message history are stored in SQLite and survive server restarts. Passwords are hashed with PBKDF2.
- **Group chat:** create groups with several members; each group has its own chat log.
- **Live server dashboard:** active connections, messages per second, processing time, duplicates blocked, errors and uptime.

## Repository Structure

```
server/                    FastAPI backend
├── main.py                App setup, routes, serves the client at /app
├── connection_manager.py  Tracks open WebSocket connections
├── websocket_protocol.py  Protocol A: WebSocket handler
├── http_protocol.py       Protocol B: HTTP long-polling endpoints
├── message_service.py     Shared message pipeline for both protocols
├── group_service.py       Group creation and membership
├── metrics.py             Live statistics collector
├── monitoring_api.py      Metrics endpoint
├── database.py            SQLite connection and initialization
├── schema.sql             Database tables
├── models.py              Data models
├── auth.py                Registration, login, password hashing, sessions
└── repositories.py        Database queries

client/                    Web app (HTML, CSS, JavaScript)
├── login.html, register.html, index.html, dashboard.html
├── css/style.css
└── js/                    auth.js, websocket.js, http.js, chat.js, groups.js, dashboard.js

tests/                     Automated tests and benchmark
```

## Requirements

- Python 3.10 or newer
- A laptop and phones on the same Wi-Fi network or hotspot, with client isolation turned off

## How to Run

1. Install the dependencies:
   ```bash
   pip install -r requirements.txt
   ```
2. Start the server from the project root so it accepts connections from other devices:
   ```bash
   uvicorn server.main:app --host 0.0.0.0 --port 8000
   ```
3. Find the laptop's local IP address (`ipconfig` on Windows, `ifconfig` or `ip addr` on macOS/Linux).
4. On each phone, open:
   ```
   http://<laptop-ip>:8000/app/login.html
   ```
5. Register an account, log in, and start chatting. The server dashboard is at `http://<laptop-ip>:8000/app/dashboard.html`.

## Running the Tests

```bash
pytest tests/
```

## HTTP Long Polling and Monitoring

The messaging system supports HTTP long polling to allow clients to receive new messages without continuously sending requests.

- Clients can wait up to 25 seconds for new messages.
- A notification mechanism wakes waiting clients when new messages arrive.
- The system checks for messages before and after subscribing to notifications to reduce missed-message race conditions.
- The `/api/metrics` endpoint provides monitoring information, including active connections, message counts, processing time, errors, and connected clients.
