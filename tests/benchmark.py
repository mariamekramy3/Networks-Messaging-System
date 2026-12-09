
import asyncio
import json
import time
import statistics
import uuid

import httpx
import websockets


HTTP_URL = "http://127.0.0.1:8000/api/messages"
WS_URL = "ws://127.0.0.1:8000/ws?token=1"

HEADERS = {"Authorization": "Bearer 1"}

NUM_MESSAGES = 50
CONVERSATION_ID = 1


def print_results(protocol, latencies, total_time):
    print(f"\n--- {protocol} Results ---")
    print(f"Messages sent: {len(latencies)}")
    print(f"Average latency: {statistics.mean(latencies):.3f} ms")
    print(f"Minimum latency: {min(latencies):.3f} ms")
    print(f"Maximum latency: {max(latencies):.3f} ms")
    print(f"Total time: {total_time:.3f} seconds")
    print(f"Throughput: {len(latencies) / total_time:.2f} messages/second")


async def benchmark_http():
    latencies = []

    async with httpx.AsyncClient(timeout=30) as client:
        start_total = time.perf_counter()

        for _ in range(NUM_MESSAGES):
            data = {
                "client_message_id": str(uuid.uuid4()),
                "conversation_id": CONVERSATION_ID,
                "content": "HTTP benchmark message"
            }

            start = time.perf_counter()

            response = await client.post(
                HTTP_URL,
                headers=HEADERS,
                json=data
            )

            elapsed = (time.perf_counter() - start) * 1000

            if response.status_code != 200:
                raise RuntimeError(f"HTTP error: {response.text}")

            latencies.append(elapsed)

        total_time = time.perf_counter() - start_total

    print_results("HTTP", latencies, total_time)


async def benchmark_websocket():
    latencies = []

    async with websockets.connect(WS_URL) as ws:
        start_total = time.perf_counter()

        for _ in range(NUM_MESSAGES):
            data = {
                "type": "SEND_MESSAGE",
                "client_message_id": str(uuid.uuid4()),
                "conversation_id": CONVERSATION_ID,
                "content": "WebSocket benchmark message"
            }

            start = time.perf_counter()

            await ws.send(json.dumps(data))
            response = json.loads(await ws.recv())

            elapsed = (time.perf_counter() - start) * 1000

            if response.get("type") != "ACK":
                raise RuntimeError(f"WebSocket error: {response}")

            latencies.append(elapsed)

        total_time = time.perf_counter() - start_total

    print_results("WebSocket", latencies, total_time)


async def main():
    print(f"Running benchmark with {NUM_MESSAGES} messages per protocol...")

    await benchmark_http()
    await benchmark_websocket()

    print("\nBenchmark completed!")


if __name__ == "__main__":
    asyncio.run(main())
