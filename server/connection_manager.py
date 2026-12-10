from fastapi import WebSocket


class ConnectionManager:
    def __init__(self):
        self.active: dict[int, set[WebSocket]] = {}

    async def connect(self, user_id: int, ws: WebSocket) -> None:
        await ws.accept()
        self.active.setdefault(user_id, set()).add(ws)

    def disconnect(self, user_id: int, ws: WebSocket) -> None:
        sockets = self.active.get(user_id)
        if sockets:
            sockets.discard(ws)  # only THIS socket
            if not sockets:
                del self.active[user_id]

    async def send_to_user(self, user_id: int, data: dict) -> bool:
        delivered = False
        for ws in list(self.active.get(user_id, ())):
            try:
                await ws.send_json(data)
                delivered = True
            except Exception:
                self.disconnect(user_id, ws)  # dead socket, nobody else affected
        return delivered

    def count(self) -> int:
        return sum(len(s) for s in self.active.values())


manager = ConnectionManager()