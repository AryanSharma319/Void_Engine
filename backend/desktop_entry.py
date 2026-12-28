"""Packaged FastAPI entry point for the Void Engine desktop application."""
import os
import uvicorn
from main import app

if __name__ == "__main__":
    uvicorn.run(
        app,
        host=os.getenv("VOID_API_HOST", "127.0.0.1"),
        port=int(os.getenv("VOID_API_PORT", "8000")),
        log_level="warning",
        access_log=False,
    )
