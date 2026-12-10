from pathlib import Path        # Path helps work with file and folder locations, like "the folder this file lives in".
from fastapi import FastAPI     # FastAPI is the main tool that turns Python code into a web server.
from fastapi.responses import FileResponse      # FileResponse lets the server answer a request by sending back a file (here, an HTML page).
from fastapi.staticfiles import StaticFiles     # StaticFiles lets the server hand out a whole folder of files (HTML, CSS, JS) without writing code for each one.
from server.monitoring_api import router as monitoring_router

from server.message_service import get_metrics      # Brings in the get_metrics function from Student 1's message_service.py. It returns the server's statistics.
from server.websocket_protocol import router as ws_router       # Brings in the WebSocket part from websocket_protocol.py.
from fastapi import Request

from fastapi.responses import JSONResponse

from fastapi.exceptions import RequestValidationError

from server.database import init_db

from server.auth import (
    router as auth_router,
    APIError,
    authenticate_user
)
app = FastAPI(title="Real-Time Messaging Server")       # Creates the server and stores it in a variable called app.
app.include_router(ws_router)       # Plugs the WebSocket part into the server. This is how phones can connect to /ws and chat.
init_db()
app.include_router(auth_router)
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

@app.exception_handler(APIError)
async def api_error_handler(
    request: Request,
    exc: APIError
):
    return JSONResponse(
        status_code=exc.status_code,
        content={
            "type": "ERROR",
            "code": exc.code,
            "detail": exc.detail
        }
    )


@app.exception_handler(RequestValidationError)
async def validation_error_handler(
    request: Request,
    exc: RequestValidationError
):
    return JSONResponse(
        status_code=400,
        content={
            "type": "ERROR",
            "code": "INVALID_FORMAT",
            "detail": "Invalid or missing request fields"
        }
    )

@app.middleware("http")
async def check_api_authentication(
    request: Request,
    call_next
):
    path = request.url.path.rstrip("/")

    public_routes = {
        "/api/register",
        "/api/login",
        "/api/metrics"
    }

    if path.startswith("/api/") and path not in public_routes:

        authorization = request.headers.get(
            "Authorization", ""
        )

        if (
            not authorization.startswith("Bearer ")
            or authenticate_user(
                authorization.removeprefix("Bearer ")
            ) is None
        ):
            return JSONResponse(
                status_code=401,
                content={
                    "type": "ERROR",
                    "code": "AUTH_FAILED",
                    "detail": "Missing or invalid authentication token"
                }
            )

    return await call_next(request)