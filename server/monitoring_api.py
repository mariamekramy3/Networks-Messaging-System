import time

from fastapi import APIRouter

from server.connection_manager import manager
from server.message_service import get_metrics, _http_clients

router = APIRouter()


@router.get("/api/metrics")
def api_metrics():
    now = time.time()

    # HTTP clients active within the last 15 seconds
    active_http = {
        user_id: timestamp
        for user_id, timestamp in _http_clients.items()
        if now - timestamp <= 15
    }

    websocket_clients = [
        {
            "username": f"user{user_id}",
            "protocol": "websocket"
        }
        for user_id in manager.active
    ]

    http_clients = [
        {
            "username": f"user{user_id}",
            "protocol": "http"
        }
        for user_id in active_http
    ]

    clients = websocket_clients + http_clients

    result = get_metrics()
    result["active_connections"] = len(clients)
    result["clients"] = clients

    return result