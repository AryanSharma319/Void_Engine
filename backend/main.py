"""FastAPI application entry point for Void Engine."""
import asyncio
import os
import ipaddress
import secrets
from contextlib import asynccontextmanager
from pathlib import Path
from fastapi.openapi.utils import get_openapi

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware

from backend import database
from backend.routes.chat import router as chat_router
from backend.routes.conversations import router as conversations_router
from backend.routes.diagnostics import router as diagnostics_router
from backend.routes.hardware_detector import router as hardware_router
from backend.routes.models import router as models_router
from backend.routes.monitoring import router as monitoring_router
from backend.routes.runtime import router as runtime_router
from backend.routes.settings import router as settings_router
from backend.runtime import LlamaCppAdapter, LlamaCppConfig, RuntimeManager


def build_runtime_manager() -> RuntimeManager:
    backend_root = Path(__file__).resolve().parent
    project_root = backend_root.parent
    # The llama.cpp checkout/build lives beside backend/, not inside it.
    # VOID_LLAMA_SERVER can override this for another local build.
    binary_path = Path(
        os.getenv(
            "VOID_LLAMA_SERVER",
            str(project_root / "runtime" / "llama.cpp" / "build" / "bin" / "llama-server"),
        )
    ).expanduser().resolve()
    model_path = Path(
        os.getenv(
            "VOID_MODEL_PATH",
            str(project_root / "models" / "gguf" / "gemma-4-12b" / "gemma-4-12B-it-Q4_0.gguf"),
        )
    ).expanduser().resolve()
    config = LlamaCppConfig(
        binary_path=binary_path,
        model_path=model_path,
        host=os.getenv("VOID_RUNTIME_HOST", "127.0.0.1"),
        port=int(os.getenv("VOID_RUNTIME_PORT", "0")),
        context_size=int(os.getenv("VOID_CONTEXT_SIZE", "4096")),
        threads=int(os.environ["VOID_THREADS"]) if os.getenv("VOID_THREADS") else None,
        gpu_layers=int(os.getenv("VOID_GPU_LAYERS", "0")),
        startup_timeout=float(os.getenv("VOID_STARTUP_TIMEOUT", "180")),
    )
    log_path = Path(os.getenv("VOID_RUNTIME_LOG", backend_root / "logs/llama-server.log")).expanduser()
    return RuntimeManager(LlamaCppAdapter(config, log_path=log_path))


@asynccontextmanager
async def lifespan(app: FastAPI):
    database.create_database()
    app.state.runtime_manager = build_runtime_manager()
    app.state.download_jobs = {}
    app.state.session_token = os.getenv("VOID_API_TOKEN") or secrets.token_urlsafe(32)
    app.state.active_model_id = None
    try:
        yield
    finally:
        for job in app.state.download_jobs.values():
            task = job.get("task")
            if task and not task.done():
                task.cancel()
        await asyncio.gather(*(job["task"] for job in app.state.download_jobs.values() if job.get("task")), return_exceptions=True)
        await app.state.runtime_manager.shutdown()
        catalogue = getattr(app.state, "hf_catalogue", None)
        if catalogue is not None:
            await catalogue.close()


app = FastAPI(
    title="Void Engine API",
    description="Local-first model discovery, management and inference backend.",
    version="0.2.0",
    lifespan=lifespan,
)
@app.middleware("http")
async def local_session_auth(request, call_next):
    # Reject non-loopback clients even if someone accidentally binds Uvicorn publicly.
    if request.client and request.client.host:
        try:
            if not ipaddress.ip_address(request.client.host).is_loopback:
                from fastapi.responses import JSONResponse
                return JSONResponse({"detail": "Void API only accepts loopback connections."}, status_code=403)
        except ValueError:
            pass  # Test clients and local socket transports may not expose an IP literal.
    # A per-launch token protects loopback APIs from cross-site browser requests.
    if request.url.path in {"/", "/health", "/session", "/docs", "/openapi.json", "/redoc"}:
        return await call_next(request)
    expected = getattr(request.app.state, "session_token", None)
    supplied = request.headers.get("X-Void-Token")
    if expected and supplied != expected:
        from fastapi.responses import JSONResponse
        return JSONResponse({"detail": "Missing or invalid local session token. Fetch GET /session first."}, status_code=401)
    return await call_next(request)


for route in (hardware_router, models_router, runtime_router, chat_router,
              conversations_router, settings_router, monitoring_router, diagnostics_router):
    app.include_router(route)

# Only the local Tauri development/production origins are allowed by default.
allowed_origins = [item.strip() for item in os.getenv(
    "VOID_CORS_ORIGINS",
    "http://localhost:1420,http://127.0.0.1:5173,tauri://localhost,http://tauri.localhost,https://tauri.localhost",
).split(",") if item.strip()]
app.add_middleware(CORSMiddleware, allow_origins=allowed_origins,
                   allow_credentials=False, allow_methods=["GET", "POST", "PATCH", "DELETE", "OPTIONS"],
                   allow_headers=["Content-Type", "X-Void-Token"])


@app.get("/")
async def home():
    return {"application": "Void Engine", "status": "operational", "version": app.version}


@app.get("/health")
async def health():
    return {"status": "healthy"}


@app.get("/session")
async def get_session(request: Request):
    """Return this backend launch's token to the local desktop client."""
    return {"token": request.app.state.session_token, "header": "X-Void-Token"}


@app.get("/capabilities")
async def capabilities(request: Request):
    runtime = request.app.state.runtime_manager.adapter.capabilities()
    return {"runtime": runtime.__dict__, "model_formats": ["GGUF"],
            "features": {"streaming_chat": True, "generation_cancellation": True,
                         "model_download_progress": True, "model_import": True,
                         "resource_monitoring": True}}

def custom_openapi():
    if app.openapi_schema:
        return app.openapi_schema

    openapi_schema = get_openapi(
        title=app.title,
        version=app.version,
        description=app.description,
        routes=app.routes,
    )

    # Tell Swagger that Void uses a custom token header.
    openapi_schema.setdefault("components", {})
    openapi_schema["components"].setdefault("securitySchemes", {})

    openapi_schema["components"]["securitySchemes"]["VoidSessionToken"] = {
        "type": "apiKey",
        "in": "header",
        "name": "X-Void-Token",
        "description": "Enter the token obtained from GET /session.",
    }

    # Apply authentication to protected endpoints only.
    public_paths = {"/", "/health", "/session"}

    for path, methods in openapi_schema["paths"].items():
        for operation in methods.values():
            if path not in public_paths:
                operation["security"] = [{"VoidSessionToken": []}]

    app.openapi_schema = openapi_schema
    return app.openapi_schema


app.openapi = custom_openapi
