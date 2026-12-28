"""HTTP endpoints for host hardware information."""
import asyncio

from fastapi import APIRouter, Request

from backend.hardware.detector import detect_hardware
from backend.hardware.schemas import HardwareProfile


router = APIRouter(prefix="/hardware", tags=["Hardware"])


@router.get("/", response_model=HardwareProfile)
async def get_hardware(request: Request) -> HardwareProfile:
    """Return host hardware plus capabilities of the configured llama.cpp build."""
    manager = request.app.state.runtime_manager
    runtime_capabilities = await manager.acceleration_capabilities()
    return await asyncio.to_thread(detect_hardware, runtime_capabilities)
