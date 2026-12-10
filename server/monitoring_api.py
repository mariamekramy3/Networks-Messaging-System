
from fastapi import APIRouter

from server.connection_manager import manager
from server.message_service import get_metrics
from server.notifier import notifier
from server.repositories import get_username

router = APIRouter()


@router.get("/api/metrics")
def api_metrics():
    websocket_clients = [
        {
            "username": get_username(user_id) or f"user{user_id}",
            "protocol": "websocket"
        }
        for user_id in manager.active
    ]

    http_clients = [
        {
            "username": get_username(user_id) or f"user{user_id}",
            "protocol": "http"
        }
        for user_id in notifier.active_user_ids()
    ]

    clients = websocket_clients + http_clients

    result = get_metrics()
    result["active_connections"] = len(clients)
    result["clients"] = clients

    return result
