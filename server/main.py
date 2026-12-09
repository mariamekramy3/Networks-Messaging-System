from pathlib import Path        # Path helps work with file and folder locations, like "the folder this file lives in".
from fastapi import FastAPI     # FastAPI is the main tool that turns Python code into a web server.
from fastapi.responses import FileResponse      # FileResponse lets the server answer a request by sending back a file (here, an HTML page).
from fastapi.staticfiles import StaticFiles     # StaticFiles lets the server hand out a whole folder of files (HTML, CSS, JS) without writing code for each one.
from server.monitoring_api import router as monitoring_router

from server.message_service import get_metrics      # Brings in the get_metrics function from Student 1's message_service.py. It returns the server's statistics.
from server.websocket_protocol import router as ws_router       # Brings in the WebSocket part from websocket_protocol.py.
from server.http_protocol import router as http_router

app = FastAPI(title="Real-Time Messaging Server")       # Creates the server and stores it in a variable called app.
app.include_router(ws_router)       # Plugs the WebSocket part into the server. This is how phones can connect to /ws and chat.
app.include_router(http_router)
app.include_router(monitoring_router)
app.mount("/app", StaticFiles(directory=Path(__file__).parent.parent / "client", html=True), name="client")
# app.mount("/app", ...): attach something at the address /app.
# html=True: if someone opens a folder address, show its index.html


@app.get("/")
def root():
    return {"status": "running", "message": "Messaging server is up"}


@app.get("/test")
def test_page():
    # Temporary page for testing; Student 3 builds the real UI
    return FileResponse(Path(__file__).parent / "test_client.html")

@app.get("/metrics")
def metrics_endpoint():
    # Temporary: Student 4 will build the real /api/metrics later
    return get_metrics()

