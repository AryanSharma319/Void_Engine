"""Create a diagnostics bundle without conversation contents."""
import io
import json
import platform
import zipfile
import asyncio
from fastapi import APIRouter, Request
from fastapi.responses import StreamingResponse
from backend.hardware.detector import detect_hardware

router = APIRouter(prefix="/diagnostics", tags=["Diagnostics"])

@router.get("")
async def diagnostics(request: Request):
    manager = request.app.state.runtime_manager
    runtime = await manager.status()
    runtime_capabilities = await manager.acceleration_capabilities()
    hardware = await asyncio.to_thread(detect_hardware, runtime_capabilities)
    return {"application": "Void Engine", "version": "0.2.0", "platform": platform.platform(),
            "python": platform.python_version(), "hardware": hardware.model_dump(),
            "runtime": runtime, "privacy": "Conversation contents are not included."}

@router.get("/export")
async def export_diagnostics(request: Request):
    payload = await diagnostics(request)
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("diagnostics.json", json.dumps(payload, indent=2, default=str))
        # Conversation history, prompts and runtime logs are deliberately omitted.
    buffer.seek(0)
    return StreamingResponse(buffer, media_type="application/zip",
                             headers={"Content-Disposition": "attachment; filename=void-diagnostics.zip"})
