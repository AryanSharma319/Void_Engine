"""Runtime lifecycle and active model configuration endpoints."""
from pathlib import Path
from datetime import datetime, timezone
from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field
from backend import database
from backend.runtime import RuntimeStartupError

router = APIRouter(prefix="/runtime", tags=["Runtime"])


class RuntimeStartRequest(BaseModel):
    model_id: str | None = None
    context_size: int | None = Field(default=None, ge=512, le=131072)
    threads: int | None = Field(default=None, ge=1, le=512)
    gpu_layers: int | None = Field(default=None, ge=0, le=999)


@router.post("/start")
async def start_runtime(request: Request, payload: RuntimeStartRequest | None = None):
    manager = request.app.state.runtime_manager
    payload = payload or RuntimeStartRequest()
    try:
        saved = database.get_settings()
        model_id = payload.model_id or saved.get("active_model_id")
        options = {key: value for key, value in payload.model_dump().items() if key != "model_id" and value is not None}
        for key in ("context_size", "threads", "gpu_layers"):
            if key not in options and saved.get(key) is not None:
                options[key] = saved[key]
        if model_id:
            model = database.get_model(model_id)
            if not model or not Path(model["path"]).is_file():
                raise HTTPException(404, "Installed model not found. Download or import it first.")
            options["model_path"] = model["path"]
        await manager.configure(**options)
        info = await manager.start()

        # Commit the selected model only after llama-server reports successful
        # startup. A failed startup must not leave a false active-model record.
        if model_id:
            request.app.state.active_model_id = model_id
            database.update_settings(
                {"active_model_id": model_id},
                datetime.now(timezone.utc).isoformat(),
            )
        result = info.to_dict()
        result["healthy"] = await manager.adapter.health()
        result["active_model_id"] = getattr(request.app.state, "active_model_id", None)
        return result
    except HTTPException:
        raise
    except (FileNotFoundError, ValueError) as exc:
        raise HTTPException(400, str(exc)) from exc
    except RuntimeStartupError as exc:
        # configure() may have stopped the previous process before attempting
        # the new model. Do not leave an old or failed model marked as active.
        request.app.state.active_model_id = None
        database.update_settings(
            {"active_model_id": None},
            datetime.now(timezone.utc).isoformat(),
        )
        raise HTTPException(503, str(exc)) from exc


@router.get("/status")
async def runtime_status(request: Request):
    result = await request.app.state.runtime_manager.status()
    result["active_model_id"] = getattr(request.app.state, "active_model_id", None)
    return result


@router.post("/stop")
async def stop_runtime(request: Request):
    await request.app.state.runtime_manager.stop()
    return {"status": "stopped"}


@router.post("/cancel")
async def cancel_generation(request: Request):
    cancelled = await request.app.state.runtime_manager.cancel_generation()
    return {"status": "cancellation_requested" if cancelled else "no_active_generation"}
