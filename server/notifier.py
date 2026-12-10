import asyncio


class Notifier:
    """Wake-up signal for HTTP long polling. The database stays the source of truth."""

    def __init__(self):
        self._waiters: dict[int, set[asyncio.Event]] = {}

    def subscribe(self, user_id: int) -> asyncio.Event:
        ev = asyncio.Event()
        self._waiters.setdefault(user_id, set()).add(ev)
        return ev

    def unsubscribe(self, user_id: int, ev: asyncio.Event) -> None:
        waiters = self._waiters.get(user_id)
        if waiters:
            waiters.discard(ev)
            if not waiters:
                del self._waiters[user_id]

    def notify(self, user_id: int) -> None:
        for ev in list(self._waiters.get(user_id, ())):
            ev.set()

    def count(self) -> int:
        return sum(len(waiters) for waiters in self._waiters.values())
    def active_user_ids(self) -> set[int]:
        return {
            user_id
            for user_id, waiters in self._waiters.items()
            if waiters
        }
notifier = Notifier()
