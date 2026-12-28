"""Model discovery, installation, import and local model management."""
from __future__ import annotations

import asyncio
import hashlib
import os
import re
import shutil
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath
from urllib.parse import quote

import httpx
from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from backend import database
from backend.compatibility_engine.catalogue import HuggingFaceCatalogue
from backend.compatibility_engine.schemas import HardwareInput, ModelRecord, RecommendationRequest
from backend.compatibility_engine.recommender import recommend
from backend.hardware.detector import detect_hardware

router = APIRouter(prefix="/models", tags=["Models"])


def _model_dir() -> Path:
    path = Path(os.getenv("MODEL_DOWNLOAD_DIR", Path(__file__).resolve().parents[3] / "models"))
    path.mkdir(parents=True, exist_ok=True)
    return path.resolve()


def _catalogue(request: Request) -> HuggingFaceCatalogue:
    service = getattr(request.app.state, "hf_catalogue", None)
    if service is None:
        service = HuggingFaceCatalogue(token=os.getenv("HF_TOKEN"))
        request.app.state.hf_catalogue = service
    return service


@router.get("/discover", response_model=list[ModelRecord])
@router.get("", response_model=list[ModelRecord])
async def discover_models(request: Request, search: str | None = None,
                          limit: int = Query(10, ge=1, le=10),
                          sort: str = Query("downloads", pattern="^(downloads|likes|lastModified)$")):
    try:
        return await _catalogue(request).discover(search=search, limit=limit, sort=sort)
    except httpx.HTTPError as exc:
        raise HTTPException(502, f"Hugging Face discovery failed: {exc}") from exc


@router.get("/catalogue/{repo_id:path}", response_model=ModelRecord)
async def get_catalogue_model(repo_id: str, request: Request):
    try:
        return await _catalogue(request).get_model(repo_id)
    except ValueError as exc:
        raise HTTPException(404, str(exc)) from exc
    except httpx.HTTPError as exc:
        raise HTTPException(502, f"Hugging Face lookup failed: {exc}") from exc


@router.post("/recommendations")
async def model_recommendations(payload: RecommendationRequest, request: Request):
    if payload.hardware is not None:
        hardware = payload.hardware
    else:
        runtime_capabilities = await request.app.state.runtime_manager.acceleration_capabilities()
        profile = await asyncio.to_thread(detect_hardware, runtime_capabilities)
        hardware = HardwareInput.model_validate(profile.model_dump())
    return recommend(payload.models, hardware, context_length=payload.context_length)


@router.get("/recommendations/discover")
async def discover_and_recommend(request: Request, search: str | None = None,
                                 limit: int = Query(10, ge=1, le=10),
                                 context_length: int = Query(4096, ge=512, le=131072)):
    try:
        models = await _catalogue(request).discover(search=search, limit=limit)
        runtime_capabilities = await request.app.state.runtime_manager.acceleration_capabilities()
        profile = await asyncio.to_thread(detect_hardware, runtime_capabilities)
        hardware = HardwareInput.model_validate(profile.model_dump())
        return recommend(models, hardware, context_length=context_length)
    except httpx.HTTPError as exc:
        raise HTTPException(502, f"Recommendation discovery failed: {exc}") from exc


class DownloadRequest(BaseModel):
    repo_id: str = Field(min_length=3, max_length=200)
    filename: str = Field(min_length=1, max_length=500)
    size_bytes: int | None = Field(default=None, gt=0)
    sha256: str | None = Field(default=None, pattern=r"^[a-fA-F0-9]{64}$")
    name: str | None = None
    architecture: str | None = None
    quantization: str | None = None
    context_length: int | None = None
    license: str | None = None
    source_revision: str | None = None
    license_accepted: bool = False


def _safe_relative_filename(value: str) -> Path:
    posix = PurePosixPath(value)
    if posix.is_absolute() or "\\" in value or ":" in value or not value.lower().endswith(".gguf") or any(part in {"", ".", ".."} for part in posix.parts):
        raise HTTPException(400, "Select a valid relative GGUF filename.")
    return Path(*posix.parts)


async def _download_job(job: dict, payload: DownloadRequest, destination: Path) -> None:
    partial = destination.with_name(destination.name + ".part")
    file_moved = False
    try:
        _safe_relative_filename(payload.filename)
        destination.parent.mkdir(parents=True, exist_ok=True)
        url = f"https://huggingface.co/{quote(payload.repo_id, safe='/')}/resolve/main/{quote(payload.filename, safe='/')}"
        headers = {}
        if token := os.getenv("HF_TOKEN"):
            headers["Authorization"] = f"Bearer {token}"
        offset = partial.stat().st_size if partial.exists() else 0
        if offset:
            headers["Range"] = f"bytes={offset}-"
        job.update(status="downloading", downloaded_bytes=offset, total_bytes=payload.size_bytes, error=None)

        async with httpx.AsyncClient(timeout=httpx.Timeout(60, read=None), follow_redirects=True) as client:
            async with client.stream("GET", url, headers=headers) as response:
                if response.status_code == 404:
                    raise RuntimeError("The selected GGUF file was not found on Hugging Face.")
                response.raise_for_status()
                # A server that ignores Range requires restarting the partial file.
                append = offset > 0 and response.status_code == 206
                if append:
                    content_range = response.headers.get("content-range", "")
                    match = re.match(r"bytes (\d+)-\d+/(?:\d+|\*)", content_range)
                    if not match or int(match.group(1)) != offset:
                        raise RuntimeError("The server returned an invalid byte range; retry the download.")
                if not append:
                    offset = 0
                content_length = response.headers.get("content-length")
                if payload.size_bytes is None and content_length and response.status_code == 200:
                    job["total_bytes"] = int(content_length)
                expected = payload.size_bytes or job.get("total_bytes")
                if expected:
                    free = shutil.disk_usage(destination.parent).free
                    if free < max(0, expected - offset):
                        raise RuntimeError(f"Not enough disk space. Need approximately {expected - offset} more bytes.")
                digest = hashlib.sha256()
                if append:
                    with partial.open("rb") as existing:
                        for block in iter(lambda: existing.read(1024 * 1024), b""):
                            digest.update(block)
                mode = "ab" if append else "wb"
                with partial.open(mode) as output:
                    async for chunk in response.aiter_bytes(1024 * 1024):
                        output.write(chunk)
                        digest.update(chunk)
                        job["downloaded_bytes"] = output.tell()
                if payload.size_bytes and partial.stat().st_size != payload.size_bytes:
                    raise RuntimeError(f"Downloaded size mismatch: expected {payload.size_bytes}, got {partial.stat().st_size}.")
                if payload.sha256 and digest.hexdigest().lower() != payload.sha256.lower():
                    partial.unlink(missing_ok=True)
                    raise RuntimeError("SHA-256 verification failed. The downloaded file was not installed.")
                with partial.open("rb") as downloaded_file:
                    if downloaded_file.read(4) != b"GGUF":
                        partial.unlink(missing_ok=True)
                        raise RuntimeError("The downloaded file does not have a valid GGUF header.")

        partial.replace(destination)
        file_moved = True
        model_id = payload.repo_id + "::" + payload.filename
        database.upsert_model({
            "id": model_id, "name": payload.name or Path(payload.filename).stem,
            "publisher": payload.repo_id.split("/")[0], "source_url": f"https://huggingface.co/{payload.repo_id}",
            "filename": str(destination.relative_to(_model_dir())), "path": str(destination),
            "size_bytes": destination.stat().st_size, "sha256": payload.sha256,
            "architecture": payload.architecture, "quantization": payload.quantization,
            "context_length": payload.context_length, "license": payload.license,
            "source_revision": payload.source_revision,
            "added_at": datetime.now(timezone.utc).isoformat(),
        })
        job.update(status="completed", downloaded_bytes=destination.stat().st_size,
                   path=str(destination), model_id=model_id)
        file_moved = False
    except asyncio.CancelledError:
        job.update(status="cancelled", error="Download cancelled.")
        raise
    except Exception as exc:
        if file_moved:
            destination.unlink(missing_ok=True)
        # Keep .part files so the next attempt can resume if the server supports Range.
        job.update(status="failed", error=str(exc))


@router.post("/download", status_code=202)
async def start_download(payload: DownloadRequest, request: Request):
    if not re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", payload.repo_id):
        raise HTTPException(400, "Invalid Hugging Face repository ID.")
    relative = _safe_relative_filename(payload.filename)
    try:
        catalogue_record = await _catalogue(request).get_model(payload.repo_id)
    except ValueError as exc:
        raise HTTPException(404, str(exc)) from exc
    except httpx.HTTPError as exc:
        raise HTTPException(502, f"Could not verify the Hugging Face model: {exc}") from exc
    selected_file = next((item for item in catalogue_record.files if item.filename == payload.filename), None)
    if selected_file is None:
        raise HTTPException(404, "That GGUF file is not listed in the selected repository.")
    if selected_file.model_role == "draft":
        raise HTTPException(
            422,
            "This GGUF is a speculative-decoding draft model, not a standalone chat model. "
            "Draft/target model pairing is not supported by the current Void runtime.",
        )
    if catalogue_record.license and not payload.license_accepted:
        raise HTTPException(400, detail={"message": "This model declares a licence. Review its model card/licence and set license_accepted=true to continue.", "license": catalogue_record.license, "source_url": catalogue_record.source_url})
    # Size, checksum, licence and descriptive metadata come from the Hub response,
    # not from client-supplied values.
    payload = payload.model_copy(update={
        "size_bytes": selected_file.size_bytes, "sha256": selected_file.sha256,
        "name": catalogue_record.name, "architecture": catalogue_record.architecture,
        "quantization": selected_file.quantization, "context_length": catalogue_record.context_length,
        "license": catalogue_record.license, "source_revision": catalogue_record.revision,
    })
    repo_folder = payload.repo_id.replace("/", "--") + "-" + hashlib.sha256(payload.repo_id.encode()).hexdigest()[:10]
    destination = (_model_dir() / repo_folder / relative).resolve()
    if _model_dir() not in destination.parents:
        raise HTTPException(400, "Invalid download destination.")
    if destination.exists():
        return {"status": "already_downloaded", "path": str(destination), "size_bytes": destination.stat().st_size}
    jobs = request.app.state.download_jobs
    for existing in jobs.values():
        if existing.get("target") == str(destination) and existing.get("status") in {"queued", "downloading"}:
            return {"job_id": existing["id"], "status": existing["status"],
                    "events": f"/models/download/{existing['id']}/events"}
    job_id = uuid.uuid4().hex
    job = {"id": job_id, "status": "queued", "downloaded_bytes": 0,
           "total_bytes": payload.size_bytes, "target": str(destination), "created_at": time.time()}
    jobs[job_id] = job
    job["task"] = asyncio.create_task(_download_job(job, payload, destination))
    return {"job_id": job_id, "status": "queued", "events": f"/models/download/{job_id}/events"}


@router.get("/download/{job_id}")
async def download_status(job_id: str, request: Request):
    job = request.app.state.download_jobs.get(job_id)
    if not job:
        raise HTTPException(404, "Download job not found.")
    return {key: value for key, value in job.items() if key != "task"}


@router.get("/download/{job_id}/events")
async def download_events(job_id: str, request: Request):
    job = request.app.state.download_jobs.get(job_id)
    if not job:
        raise HTTPException(404, "Download job not found.")
    async def events():
        previous = None
        while True:
            if await request.is_disconnected():
                break
            state = {key: value for key, value in job.items() if key != "task"}
            if state != previous:
                import json
                yield f"data: {json.dumps(state)}\n\n"
                previous = state
            if state["status"] in {"completed", "failed", "cancelled"}:
                break
            await asyncio.sleep(0.5)
    return StreamingResponse(events(), media_type="text/event-stream", headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


@router.post("/download/{job_id}/cancel")
async def cancel_download(job_id: str, request: Request):
    job = request.app.state.download_jobs.get(job_id)
    if not job:
        raise HTTPException(404, "Download job not found.")
    task = job.get("task")
    if task and not task.done():
        task.cancel()
        job.update(status="cancelled", error="Download cancelled.")
        return {"status": "cancellation_requested", "job_id": job_id}
    return {"status": job.get("status", "unknown"), "job_id": job_id}


@router.post("/refresh")
async def refresh_installed_models(request: Request):
    """Check whether installed Hub sources have changed or disappeared."""
    results = []
    for installed in database.list_models():
        if not installed.get("source_url") or installed.get("publisher") == "local":
            continue
        repo_id = installed["id"].split("::", 1)[0]
        filename = installed["id"].split("::", 1)[1] if "::" in installed["id"] else None
        try:
            current = await _catalogue(request).get_model(repo_id)
        except Exception as exc:
            results.append({"model_id": installed["id"], "status": "unavailable", "reason": str(exc)})
            continue
        current_file = next((item for item in current.files if item.filename == filename), None)
        if current_file is None:
            results.append({"model_id": installed["id"], "status": "file_unavailable"})
            continue
        changed = current.revision != installed.get("source_revision") or (
            current_file.sha256 and installed.get("sha256") and current_file.sha256 != installed["sha256"]
        )
        results.append({"model_id": installed["id"], "status": "update_available" if changed else "up_to_date",
                        "installed_revision": installed.get("source_revision"),
                        "current_revision": current.revision,
                        "current_sha256": current_file.sha256})
    return {"results": results}


@router.post("/download/cleanup")
async def cleanup_partial_downloads(request: Request):
    """Remove abandoned .part files while leaving active downloads untouched."""
    active = {job.get("target") + ".part" for job in request.app.state.download_jobs.values()
              if job.get("status") in {"queued", "downloading"} and job.get("target")}
    removed = []
    for partial in _model_dir().rglob("*.part"):
        if str(partial) not in active:
            partial.unlink(missing_ok=True)
            removed.append(str(partial))
    return {"removed_count": len(removed), "removed": removed}


@router.get("/installed")
async def installed_models():
    # Remove stale registry entries whose files were manually deleted.
    records = database.list_models()
    valid = []
    for record in records:
        if Path(record["path"]).is_file():
            valid.append(record)
        else:
            database.delete_model(record["id"])
    return {"models": valid}


def _read_gguf_metadata(path: Path) -> dict:
    """Read a few useful GGUF fields when the optional gguf reader is installed."""
    try:
        from gguf import GGUFReader
        reader = GGUFReader(str(path))
        def value(key):
            field = reader.fields.get(key)
            if field is None:
                return None
            try:
                item = field.contents()
                if hasattr(item, "tolist"):
                    item = item.tolist()
                if isinstance(item, list):
                    item = item[0] if item else None
                if isinstance(item, bytes):
                    return item.decode("utf-8", errors="replace")
                return item
            except Exception:
                return None
        return {"name": value("general.name"),
                "architecture": value("general.architecture"),
                "quantization": value("general.file_type"),
                "context_length": value("llama.context_length")}
    except Exception:
        return {}


class ImportRequest(BaseModel):
    path: str = Field(min_length=1, max_length=2000)
    name: str | None = None


@router.post("/import")
async def import_model(payload: ImportRequest):
    source = Path(payload.path).expanduser().resolve()
    if not source.is_file() or source.suffix.lower() != ".gguf":
        raise HTTPException(400, "The selected path must be an existing GGUF file.")
    if re.search(r"(?:^|[._-])(?:dflash|draft)(?:[._-]|$)", source.stem, re.IGNORECASE):
        raise HTTPException(
            422,
            "This file appears to be a speculative-decoding draft model. "
            "The current Void runtime only loads standalone target models.",
        )
    with source.open("rb") as source_file:
        if source_file.read(4) != b"GGUF":
            raise HTTPException(400, "The selected file does not have a valid GGUF header.")
    model_dir = _model_dir() / "imported"
    model_dir.mkdir(parents=True, exist_ok=True)
    destination = model_dir / source.name
    if source != destination:
        if destination.exists():
            raise HTTPException(409, "A file with this name is already imported.")
        shutil.copy2(source, destination)
    model_id = f"local::{destination.name}"
    metadata = _read_gguf_metadata(destination)
    local_hash = hashlib.sha256()
    with destination.open("rb") as model_file:
        for block in iter(lambda: model_file.read(1024 * 1024), b""):
            local_hash.update(block)
    database.upsert_model({"id": model_id, "name": payload.name or metadata.get("name") or source.stem, "publisher": "local",
        "source_url": None, "filename": str(destination.relative_to(_model_dir())), "path": str(destination),
        "size_bytes": destination.stat().st_size, "sha256": local_hash.hexdigest(), "architecture": metadata.get("architecture"),
        "quantization": metadata.get("quantization"), "context_length": metadata.get("context_length"), "license": None,
        "source_revision": None, "added_at": datetime.now(timezone.utc).isoformat()})
    return database.get_model(model_id)


@router.delete("/{model_id:path}")
async def uninstall_model(model_id: str, request: Request):
    record = database.get_model(model_id)
    if not record:
        raise HTTPException(404, "Installed model not found.")
    path = Path(record["path"]).resolve()
    runtime_info = request.app.state.runtime_manager.adapter.info
    if runtime_info.model_path and Path(runtime_info.model_path).resolve() == path and runtime_info.status.value in {"running", "starting"}:
        raise HTTPException(409, "Stop the active runtime before uninstalling this model.")
    model_root = _model_dir()
    if model_root not in path.parents:
        raise HTTPException(400, "Refusing to delete a model outside the configured model directory.")
    path.unlink(missing_ok=True)
    database.delete_model(model_id)
    saved = database.get_settings()
    if saved.get("active_model_id") == model_id:
        database.update_settings({"active_model_id": None}, datetime.now(timezone.utc).isoformat())
        request.app.state.active_model_id = None
    return {"status": "uninstalled", "model_id": model_id}
