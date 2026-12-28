"""Lightweight resource snapshots and Server-Sent Events monitoring."""
import asyncio
import json
from datetime import datetime, timezone

from fastapi import APIRouter, Request
from fastapi.responses import StreamingResponse
import psutil

from backend.hardware.gpu import gpu_data

router = APIRouter(prefix="/monitoring", tags=["Monitoring"])


def snapshot() -> dict:
    """Collect a resource snapshot; this function performs synchronous I/O."""
    memory = psutil.virtual_memory()
    result = {
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "cpu_percent": psutil.cpu_percent(interval=None),
        "memory": {
            "total_bytes": memory.total,
            "available_bytes": memory.available,
            "used_bytes": memory.used,
            "percent": memory.percent,
        },
    }
    try:
        gpu = gpu_data()
        result["gpus"] = gpu.get("devices", [])
        result["gpu_status"] = gpu.get("status", "unknown")
    except Exception as exc:
        result["gpus"] = []
        result["gpu_status"] = "unavailable"
        result["gpu_error"] = str(exc)
    return result


@router.get("")
async def get_snapshot():
    return await asyncio.to_thread(snapshot)


@router.get("/events")
async def monitor_events(request: Request, interval: float = 1.0):
    interval = min(max(interval, 0.5), 10.0)

    async def stream():
        while not await request.is_disconnected():
            current = await asyncio.to_thread(snapshot)
            yield f"data: {json.dumps(current)}\\n\\n"
            await asyncio.sleep(interval)

    return StreamingResponse(
        stream(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )
