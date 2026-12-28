"""Persisted application and generation settings."""
from datetime import datetime, timezone
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, ConfigDict, Field
from backend import database

router = APIRouter(prefix="/settings", tags=["Settings"])

class SettingsUpdate(BaseModel):
    model_config = ConfigDict(extra="allow")
    active_model_id: str | None = None
    context_size: int | None = Field(default=None, ge=512, le=131072)
    threads: int | None = Field(default=None, ge=1, le=512)
    gpu_layers: int | None = Field(default=None, ge=0, le=999)
    temperature: float | None = Field(default=None, ge=0, le=2)
    top_p: float | None = Field(default=None, gt=0, le=1)
    max_tokens: int | None = Field(default=None, ge=1, le=32768)
    system_prompt: str | None = None

@router.get("")
async def get_settings():
    return {"settings": database.get_settings()}

@router.patch("")
async def patch_settings(payload: SettingsUpdate):
    values = payload.model_dump(exclude_unset=True)
    if values.get("active_model_id") is not None and not database.get_model(values["active_model_id"]):
        raise HTTPException(404, "Selected model is not installed.")
    settings = database.update_settings(values, datetime.now(timezone.utc).isoformat())
    return {"settings": settings}
