
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from fastapi.exceptions import RequestValidationError

from server.database import init_db
from server.auth import (
    router as auth_router,
    APIError,
    authenticate_user
)
from server.http_protocol import router as http_router
from server.websocket_protocol import router as ws_router
from server.monitoring_api import router as monitoring_router
from server.message_service import get_metrics


app = FastAPI(title="Real-Time Messaging Server")

# Initialize the database
init_db()

# Register application routers
app.include_router(ws_router)
app.include_router(auth_router)
app.include_router(http_router)
app.include_router(monitoring_router)

# Serve the client application
app.mount(
    "/app",
    StaticFiles(
        directory=Path(__file__).parent.parent / "client",
        html=True
    ),
    name="client"
)


@app.get("/")
def root():
    return {
        "status": "running",
        "message": "Messaging server is up"
    }


@app.get("/test")
def test_page():
    return FileResponse(
        Path(__file__).parent / "test_client.html"
    )


@app.get("/metrics")
def metrics_endpoint():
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
        authorization = request.headers.get("Authorization", "")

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
