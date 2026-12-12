"""Benchmark for the messaging server. Run it against a LIVE server.

    python tests/benchmark.py http://localhost:8000

Experiments (message size 100 bytes, one clock for sender and receiver):
  1. Delivery latency: WebSocket vs HTTP long polling
  2. Throughput with 2, 4 and 8 concurrent senders (WebSocket)
  3. Delivery completion time: private chat vs group of 3 vs group of 5
Prints markdown tables and writes docs/performance_results.csv.
"""
import asyncio
import csv
import json
import statistics
import sys
import time
import uuid
from pathlib import Path

import httpx
import websockets

BASE = (sys.argv[1] if len(sys.argv) > 1 else "http://localhost:8000").rstrip("/")
WS_BASE = BASE.replace("https://", "wss://").replace("http://", "ws://")
PASSWORD = "bench-password-123"
PAYLOAD = "x" * 100              # every message body is 100 bytes
WARMUP = 3                       # discarded messages at the start of each run
LATENCY_SAMPLES = 50
GROUP_SAMPLES = 20
THROUGHPUT_MESSAGES_EACH = 20
THROUGHPUT_TRIALS = 3

now = time.perf_counter
RESULTS: list[dict] = []


# ---------- helpers ----------
def check(r, what: str):
    """Fail with the server's own explanation instead of a bare status code."""
    if r.status_code >= 300:
        raise RuntimeError(f"{what} failed: {r.status_code} {r.text}")


def summarize(experiment: str, setting: str, values: list[float]) -> dict:
    v = sorted(values)
    row = {
        "experiment": experiment, "setting": setting, "n": len(v),
        "mean": statistics.mean(v), "median": statistics.median(v),
        "p95": v[min(len(v) - 1, int(0.95 * len(v)))],
        "min": v[0], "max": v[-1],
        "stdev": statistics.stdev(v) if len(v) > 1 else 0.0,
    }
    RESULTS.append(row)
    return row


def auth(user: dict) -> dict:
    return {"Authorization": f"Bearer {user['token']}"}


async def make_user(http, prefix: str) -> dict:
    name = f"{prefix}_{uuid.uuid4().hex[:6]}"
    r = await http.post("/api/register", json={"username": name, "password": PASSWORD})
    check(r, "register")
    r = await http.post("/api/login", json={"username": name, "password": PASSWORD})
    check(r, "login")
    body = r.json()
    return {"name": name, "token": body["token"], "id": body["user_id"]}


def conv_id_of(body: dict) -> int:
    for key in ("conversation_id", "id", "group_id"):
        if key in body:
            return body[key]
    nested = body.get("conversation") or body.get("group")
    if isinstance(nested, dict):
        return conv_id_of(nested)
    raise RuntimeError(f"Cannot find the conversation id in: {body}")


async def private_conv(http, creator: dict, other: dict) -> int:
    payload = {"type": "private", "with_user_id": other["id"]}
    r = await http.post("/api/conversations", json=payload, headers=auth(creator))
    check(r, "create private conversation")
    return conv_id_of(r.json())


async def make_group(http, owner: dict, members: list[dict], name: str) -> int:
    ids = [m["id"] for m in members]
    if owner["id"] not in ids:
        ids.append(owner["id"])  # harmless if create_group adds the creator itself
    r = await http.post("/api/groups", json={"name": name, "member_ids": ids},
                        headers=auth(owner))
    check(r, "create group")
    return conv_id_of(r.json())


class WSClient:
    """One WebSocket connection with a listener and a 4-second heartbeat."""

    def __init__(self, user: dict):
        self.user = user
        self.ws = None
        self.msg_waiters: dict[str, asyncio.Future] = {}
        self.ack_waiters: dict[str, asyncio.Future] = {}
        self.tasks: list[asyncio.Task] = []

    async def open(self) -> "WSClient":
        self.ws = await websockets.connect(f"{WS_BASE}/ws?token={self.user['token']}")
        self.tasks = [asyncio.create_task(self._listen()), asyncio.create_task(self._ping())]
        return self

    async def _listen(self):
        try:
            async for raw in self.ws:
                t = now()
                m = json.loads(raw)
                kind = m.get("type")
                if kind == "NEW_MESSAGE":
                    fut = self.msg_waiters.pop(m.get("content"), None)
                    if fut and not fut.done():
                        fut.set_result(t)
                elif kind == "ACK":
                    fut = self.ack_waiters.pop(m.get("client_message_id"), None)
                    if fut and not fut.done():
                        fut.set_result(t)
                elif kind == "ERROR":
                    print("  server error:", m)
        except Exception:
            pass

    async def _ping(self):
        try:
            while True:
                await asyncio.sleep(4)
                await self.ws.send(json.dumps({"type": "PING"}))
        except Exception:
            pass

    def expect_message(self, content: str) -> asyncio.Future:
        fut = asyncio.get_running_loop().create_future()
        self.msg_waiters[content] = fut
        return fut

    async def send(self, conv: int, content: str) -> asyncio.Future:
        """Sends a message; the returned future resolves when the ACK arrives."""
        cid = str(uuid.uuid4())
        fut = asyncio.get_running_loop().create_future()
        self.ack_waiters[cid] = fut
        await self.ws.send(json.dumps({"type": "SEND_MESSAGE", "client_message_id": cid,
                                       "conversation_id": conv, "content": content}))
        return fut

    async def close(self):
        for t in self.tasks:
            t.cancel()
        try:
            await self.ws.close()
        except Exception:
            pass


def new_content(tag: str) -> str:
    return f"{tag}-{uuid.uuid4().hex[:8]}-{PAYLOAD}"


# ---------- experiment 1: latency, WebSocket vs HTTP ----------
async def latency_ws(a: dict, b: dict, conv: int) -> list[float]:
    A, B = await WSClient(a).open(), await WSClient(b).open()
    values = []
    try:
        for i in range(WARMUP + LATENCY_SAMPLES):
            content = new_content("ws")
            fut = B.expect_message(content)
            t0 = now()
            await A.send(conv, content)
            t1 = await asyncio.wait_for(fut, 10)
            if i >= WARMUP:
                values.append((t1 - t0) * 1000)
    finally:
        await A.close()
        await B.close()
    return values


async def latency_http(http, a: dict, b: dict, conv: int) -> list[float]:
    waiting: dict[str, asyncio.Future] = {}

    async def poll():
        last = 0
        while True:
            r = await http.get("/api/sync", params={"last_message_id": last},
                               headers=auth(b), timeout=35)
            t = now()
            check(r, "sync")
            body = r.json()
            msgs = body.get("messages", []) if isinstance(body, dict) else body
            for m in msgs:
                last = max(last, m["message_id"])
                fut = waiting.pop(m["content"], None)
                if fut and not fut.done():
                    fut.set_result(t)

    task = asyncio.create_task(poll())
    values = []
    try:
        for i in range(WARMUP + LATENCY_SAMPLES):
            content = new_content("http")
            fut = asyncio.get_running_loop().create_future()
            waiting[content] = fut
            t0 = now()
            r = await http.post("/api/messages", headers=auth(a), json={
                "client_message_id": str(uuid.uuid4()),
                "conversation_id": conv, "content": content})
            check(r, "send message")
            t1 = await asyncio.wait_for(fut, 10)
            if i >= WARMUP:
                values.append((t1 - t0) * 1000)
    finally:
        task.cancel()
    return values


# ---------- experiment 2: throughput ----------
async def throughput(http, pool: list[dict], clients_n: int) -> float:
    sink, senders = pool[0], pool[1:1 + clients_n]
    convs = [await private_conv(http, s, sink) for s in senders]
    S = await WSClient(sink).open()
    clients = [await WSClient(s).open() for s in senders]

    async def worker(cl: WSClient, conv: int):
        for _ in range(THROUGHPUT_MESSAGES_EACH):
            fut = await cl.send(conv, new_content("tp"))
            await asyncio.wait_for(fut, 10)  # next send only after the ACK

    try:
        t0 = now()
        await asyncio.gather(*(worker(c, cv) for c, cv in zip(clients, convs)))
        elapsed = now() - t0
    finally:
        for c in clients + [S]:
            await c.close()
    return clients_n * THROUGHPUT_MESSAGES_EACH / elapsed


# ---------- experiment 3: private vs group ----------
async def group_latency(http, pool: list[dict], size: int) -> list[float]:
    owner, members = pool[0], pool[1:size]
    conv = await make_group(http, owner, members, f"bench group {size}")
    O = await WSClient(owner).open()
    R = [await WSClient(m).open() for m in members]
    values = []
    try:
        for i in range(WARMUP + GROUP_SAMPLES):
            content = new_content("grp")
            futs = [r.expect_message(content) for r in R]
            t0 = now()
            await O.send(conv, content)
            times = await asyncio.wait_for(asyncio.gather(*futs), 10)
            if i >= WARMUP:
                values.append((max(times) - t0) * 1000)  # until the LAST member has it
    finally:
        for c in [O] + R:
            await c.close()
    return values


# ---------- output ----------
def print_tables():
    def table(title, names, unit):
        print(f"\n### {title}\n")
        print(f"| Setting | n | Mean ({unit}) | Median | 95th pct | Min | Max | Std dev |")
        print("|---|---|---|---|---|---|---|---|")
        for r in RESULTS:
            if r["experiment"] in names:
                print(f"| {r['setting']} | {r['n']} | {r['mean']:.2f} | {r['median']:.2f} | "
                      f"{r['p95']:.2f} | {r['min']:.2f} | {r['max']:.2f} | {r['stdev']:.2f} |")

    table("Delivery latency (sender to receiver)", {"latency"}, "ms")
    table("Throughput (messages per second, mean over trials)", {"throughput"}, "msg/s")
    table("Delivery completion time (until last member has the message)", {"group"}, "ms")

    out = Path(__file__).resolve().parent.parent / "docs" / "performance_results.csv"
    out.parent.mkdir(exist_ok=True)
    with open(out, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(RESULTS[0].keys()))
        w.writeheader()
        w.writerows(RESULTS)
    print(f"\nRaw results saved to {out}")


async def main():
    print(f"Benchmarking {BASE}")
    async with httpx.AsyncClient(base_url=BASE, timeout=40) as http:
        print("Creating 9 users (password hashing is slow on purpose, please wait)...")
        pool = [await make_user(http, f"bench{i}") for i in range(9)]
        a, b = pool[0], pool[1]
        conv = await private_conv(http, a, b)

        print("Experiment 1: latency, WebSocket...")
        summarize("latency", "WebSocket, 1 sender, 1 receiver",
                  await latency_ws(a, b, conv))
        print("Experiment 1: latency, HTTP long polling...")
        summarize("latency", "HTTP long polling, 1 sender, 1 receiver",
                  await latency_http(http, a, b, conv))

        for c in (2, 4, 8):
            print(f"Experiment 2: throughput with {c} concurrent senders...")
            trials = [await throughput(http, pool, c) for _ in range(THROUGHPUT_TRIALS)]
            summarize("throughput", f"WebSocket, {c} senders "
                      f"({c * THROUGHPUT_MESSAGES_EACH} msgs per trial)", trials)

        print("Experiment 3: private vs group...")
        summarize("group", "Private chat (1 recipient), WebSocket",
                  await latency_ws(a, b, conv))
        for size in (3, 5):
            summarize("group", f"Group of {size} ({size - 1} recipients), WebSocket",
                      await group_latency(http, pool, size))

    print_tables()


if __name__ == "__main__":
    asyncio.run(main())
