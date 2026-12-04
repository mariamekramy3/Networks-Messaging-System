from fastapi import WebSocket


class ConnectionManager:
    def __init__(self):
        self.active: dict[int, WebSocket] = {}

    async def connect(self, user_id: int, ws: WebSocket) -> None:
        await ws.accept()
        self.active[user_id] = ws

    def disconnect(self, user_id: int, ws: WebSocket) -> None:
        # Only remove if it's still the same socket (user may have reconnected)
        if self.active.get(user_id) is ws:
            del self.active[user_id]

    async def send_to_user(self, user_id: int, data: dict) -> bool:
        ws = self.active.get(user_id)
        if ws is None:
            return False
        try:
            await ws.send_json(data)
            return True
        except Exception:
            # Dead socket: clean it up, don't affect anyone else
            self.disconnect(user_id, ws)
            return False

    def count(self) -> int:
        return len(self.active)


manager = ConnectionManager()