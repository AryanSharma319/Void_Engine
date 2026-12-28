"""Frozen executable entry point for the Void Engine FastAPI backend."""
from __future__ import annotations

import os
import sys
from pathlib import Path

# The backend uses a src/ package layout. Keep source execution and PyInstaller
# analysis pointed at the same package directory.
_BACKEND_DIR = Path(__file__).resolve().parent
_SOURCE_DIR = _BACKEND_DIR / "src"
if _SOURCE_DIR.is_dir():
    sys.path.insert(0, str(_SOURCE_DIR))

import uvicorn  # noqa: E402
from main import app  # noqa: E402


def main() -> None:
    host = os.environ.get("VOID_API_HOST", "127.0.0.1")
    port = int(os.environ.get("VOID_API_PORT", "8000"))
    log_level = os.environ.get("VOID_API_LOG_LEVEL", "info").lower()
    uvicorn.run(app, host=host, port=port, log_level=log_level)


if __name__ == "__main__":
    main()
