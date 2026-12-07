from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from server.message_service import get_metrics
from server.websocket_protocol import router as ws_router

app = FastAPI(title="Real-Time Messaging Server")
app.include_router(ws_router)
app.mount("/app", StaticFiles(directory=Path(__file__).parent.parent / "client", html=True), name="client")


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

