"""
benchmark.py - measures the numbers for the report's performance section.

Needs a RUNNING server. Use a throw-away database so the benchmark users do not
end up in your real one (PowerShell):

    $env:NETWORKS_DB_PATH = "$env:TEMP\bench.db"
    python -m uvicorn server.main:app --port 8000

then, in a second terminal, from the project root:

    python tests/benchmark.py

It prints three result tables to paste into the report:
  1. Protocol comparison: time until the sender gets its ACK (WebSocket vs HTTP)
  2. Delivery latency: send -> recipient receives it (WebSocket push vs HTTP long poll)
  3. Scalability: 2, 5, 10 and 20 simultaneous WebSocket clients sending into one group

Everything runs on one machine (localhost), so it measures server and protocol
cost, not Wi-Fi distance. Say so in the report.
"""
import asyncio
import json
import statistics
import time
import uuid

import httpx
import websockets

BASE = "http://127.0.0.1:8000"
WS_BASE = "ws://127.0.0.1:8000"

SAMPLES = 50                    # messages per protocol in tests 1 and 2
CLIENT_COUNTS = [2, 5, 10, 20]  # simultaneous clients in test 3
MESSAGES_PER_CLIENT = 20        # messages each client sends in test 3
PAYLOAD = "x" * 100             # message size: 100 characters
PASSWORD = "bench-password-123"


# ---------- small helpers ----------
def percentile(values, p):
    ordered = sorted(values)
    return ordered[max(0, int(round(p * len(ordered))) - 1)]


def summary(values):
    return (len(values), statistics.mean(values), statistics.median(values),
            percentile(values, 0.95), min(values), max(values))


def print_table(title, rows):
    print(f"\n### {title}")
    print("| Case | Samples | Mean (ms) | Median (ms) | P95 (ms) | Min (ms) | Max (ms) |")
    print("|---|---|---|---|---|---|---|")
    for name, values in rows:
        n, mean, median, p95, low, high = summary(values)
        print(f"| {name} | {n} | {mean:.2f} | {median:.2f} | {p95:.2f} | {low:.2f} | {high:.2f} |")


def auth(user):
    return {"Authorization": f"Bearer {user['token']}"}


def body(conv, text):
    return {"client_message_id": str(uuid.uuid4()), "conversation_id": conv, "content": text}


async def make_user(http, prefix):
    username = f"{prefix}_{uuid.uuid4().hex[:8]}"
    r = await http.post("/api/register", json={"username": username, "password": PASSWORD})
    r.raise_for_status()
    r = await http.post("/api/login", json={"username": username, "password": PASSWORD})
    r.raise_for_status()
    data = r.json()
    return {"id": data["user_id"], "name": username, "token": data["token"]}


class WsClient:
    """One WebSocket connection with a background reader, so incoming frames never pile up."""

    def __init__(self, user):
        self.user = user
        self.ws = None
        self.task = None
        self.acks = {}   # client_message_id -> future resolved with the arrival time of the ACK
        self.inbox = {}  # message content -> future resolved with the arrival time of the NEW_MESSAGE

    async def connect(self):
        self.ws = await websockets.connect(f"{WS_BASE}/ws?token={self.user['token']}")
        self.task = asyncio.create_task(self._read())

    async def _read(self):
        try:
            async for raw in self.ws:
                m = json.loads(raw)
                now = time.perf_counter()
                if m.get("type") == "ACK":
                    self._resolve(self.acks, m["client_message_id"], now)
                elif m.get("type") == "NEW_MESSAGE":
                    self._resolve(self.inbox, m["content"], now)
        except websockets.exceptions.ConnectionClosed:
            pass

    @staticmethod
    def _resolve(table, key, now):
        fut = table.get(key)
        if fut and not fut.done():
            fut.set_result(now)

    def expect(self, text):
        """Start waiting for a message with this exact content (call BEFORE it is sent)."""
        fut = asyncio.get_running_loop().create_future()
        self.inbox[text] = fut
        return fut

    async def send(self, conv, text):
        """Send one message; returns (time it was sent, future resolved when its ACK arrives)."""
        cid = str(uuid.uuid4())
        fut = asyncio.get_running_loop().create_future()
        self.acks[cid] = fut
        t0 = time.perf_counter()
        await self.ws.send(json.dumps({"type": "SEND_MESSAGE", "client_message_id": cid,
                                       "conversation_id": conv, "content": text}))
        return t0, fut

    async def close(self):
        await self.ws.close()
        await self.task


# ---------- 1. ACK latency: WebSocket vs HTTP ----------
async def bench_ack_latency(http, alice, conv):
    ws = WsClient(alice)
    await ws.connect()
    ws_times = []
    for _ in range(SAMPLES):
        t0, fut = await ws.send(conv, PAYLOAD)
        ws_times.append((await asyncio.wait_for(fut, 10) - t0) * 1000)
    await ws.close()

    http_times = []
    for _ in range(SAMPLES):
        t0 = time.perf_counter()
        r = await http.post("/api/messages", headers=auth(alice), json=body(conv, PAYLOAD))
        http_times.append((time.perf_counter() - t0) * 1000)
        r.raise_for_status()
    return ws_times, http_times


# ---------- 2. Delivery latency: sender -> recipient ----------
async def bench_delivery(http, alice, bob, conv):
    sender, receiver = WsClient(alice), WsClient(bob)
    await sender.connect()
    await receiver.connect()
    ws_times = []
    for i in range(SAMPLES):
        text = f"ws-{i}-{uuid.uuid4().hex}"
        arrived = receiver.expect(text)
        t0, ack = await sender.send(conv, text)
        ws_times.append((await asyncio.wait_for(arrived, 10) - t0) * 1000)
        await asyncio.wait_for(ack, 10)
    await sender.close()
    await receiver.close()

    warmup = await http.post("/api/messages", headers=auth(alice), json=body(conv, "warm-up"))
    cursor = warmup.json()["message_id"]

    async def timed_poll(since):
        r = await http.get("/api/sync", params={"last_message_id": since}, headers=auth(bob))
        return r, time.perf_counter()

    http_times = []
    for i in range(SAMPLES):
        poll = asyncio.create_task(timed_poll(cursor))
        await asyncio.sleep(0.05)  # let the poll reach the server and start waiting
        t0 = time.perf_counter()
        r = await http.post("/api/messages", headers=auth(alice), json=body(conv, f"http-{i}"))
        r.raise_for_status()
        response, t1 = await asyncio.wait_for(poll, 30)
        messages = response.json()["messages"]
        if messages:
            http_times.append((t1 - t0) * 1000)
            cursor = max(m["message_id"] for m in messages)
    return ws_times, http_times


# ---------- 3. Scalability: many simultaneous WebSocket clients ----------
async def bench_scalability(http, users):
    results = []
    for n in CLIENT_COUNTS:
        members = users[:n]
        r = await http.post("/api/groups", headers=auth(members[0]),
                            json={"name": f"bench-{n}", "member_ids": [u["id"] for u in members[1:]]})
        r.raise_for_status()
        conv = r.json()["conversation_id"]

        clients = [WsClient(u) for u in members]
        for c in clients:
            await c.connect()

        async def run(c):
            latencies = []
            for _ in range(MESSAGES_PER_CLIENT):
                t0, fut = await c.send(conv, PAYLOAD)
                latencies.append((await asyncio.wait_for(fut, 30) - t0) * 1000)
            return latencies

        start = time.perf_counter()
        per_client = await asyncio.gather(*(run(c) for c in clients))
        elapsed = time.perf_counter() - start
        for c in clients:
            await c.close()

        latencies = [x for part in per_client for x in part]
        results.append((n, len(latencies), len(latencies) / elapsed, latencies))
    return results


async def main():
    async with httpx.AsyncClient(base_url=BASE, timeout=60) as http:
        print("Creating users (password hashing makes this take a few seconds)...")
        users = await asyncio.gather(*(make_user(http, f"bench{i}") for i in range(max(CLIENT_COUNTS))))
        alice, bob = users[0], users[1]
        r = await http.post("/api/conversations", headers=auth(alice),
                            json={"type": "private", "with_user_id": bob["id"]})
        r.raise_for_status()
        conv = r.json()["conversation_id"]

        print(f"Setup: {len(PAYLOAD)}-character messages, {SAMPLES} samples per protocol, "
              f"client and server on the same machine.")

        ws_t, http_t = await bench_ack_latency(http, alice, conv)
        print_table("1. Time until the sender receives its ACK", [("WebSocket", ws_t), ("HTTP POST", http_t)])

        ws_t, http_t = await bench_delivery(http, alice, bob, conv)
        print_table("2. Delivery latency, sender to recipient",
                    [("WebSocket push", ws_t), ("HTTP long poll", http_t)])

        rows = await bench_scalability(http, users)
        print(f"\n### 3. Scalability ({MESSAGES_PER_CLIENT} messages per client, one group, WebSocket)")
        print("| Clients | Messages | Throughput (msg/s) | Mean ACK (ms) | P95 ACK (ms) |")
        print("|---|---|---|---|---|")
        for n, total, rate, lat in rows:
            print(f"| {n} | {total} | {rate:.1f} | {statistics.mean(lat):.2f} | {percentile(lat, 0.95):.2f} |")
        print("\nBenchmark completed.")


if __name__ == "__main__":
    asyncio.run(main())
