"""Hugging Face Hub discovery for downloadable GGUF model repositories.

The catalogue is metadata-only: it never downloads model weights during discovery.
Results are cached in-process and Hub requests use bounded retries/backoff.
"""
from __future__ import annotations

import asyncio
import re
from pathlib import Path
import time
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from typing import Any
from urllib.parse import quote

import httpx

from ..schemas import ModelFile, ModelRecord

API = "https://huggingface.co"
CACHE_TTL_SECONDS = 600
MAX_DISCOVERY_LIMIT = 10
MAX_METADATA_CONCURRENCY = 3
MAX_HTTP_ATTEMPTS = 4

QUANT_RE = re.compile(
    r"(IQ[1-4]_[A-Z0-9_]+|Q[2-8]_[A-Z0-9_]+|F16|F32|BF16|Q[2-8]K(?:_[A-Z0-9]+)?)",
    re.IGNORECASE,
)
DRAFT_FILE_RE = re.compile(r"(?:^|[._-])(?:dflash|draft)(?:[._-]|$)", re.IGNORECASE)


def _quantization(filename: str, repo_id: str = "") -> str | None:
    matches = QUANT_RE.findall(f"{filename} {repo_id}".upper())
    return matches[-1].upper() if matches else None


def _bytes(value: Any) -> int | None:
    try:
        number = int(value)
        return number if number >= 0 else None
    except (TypeError, ValueError):
        return None


def _parameter_count(
    config: dict, card: dict, repo_id: str
) -> tuple[int | None, str | None]:
    candidates = (
        config.get("num_parameters"),
        config.get("num_params"),
        card.get("num_parameters"),
        card.get("parameter_count"),
    )
    for value in candidates:
        if isinstance(value, (int, float)) and value > 0:
            return int(value), None

    text = " ".join(
        (repo_id, str(card.get("base_model", "")), str(card.get("model_name", "")))
    )
    match = re.search(r"(?<![A-Z0-9])(\d+(?:\.\d+)?)\s*([BM])\b", text, re.I)
    if match:
        amount = float(match.group(1))
        multiplier = 1_000_000_000 if match.group(2).upper() == "B" else 1_000_000
        return int(amount * multiplier), match.group(0).strip()
    return None, None


def _context_length(config: dict) -> int | None:
    for key in ("max_position_embeddings", "max_sequence_length", "n_ctx", "model_max_length"):
        value = config.get(key)
        if isinstance(value, (int, float)) and 0 < value < 10_000_000:
            return int(value)
    return None


def _retry_delay(response: httpx.Response, attempt: int) -> float:
    """Respect Retry-After (seconds or HTTP date), otherwise use exponential backoff."""
    value = response.headers.get("Retry-After")
    if value:
        try:
            return min(30.0, max(1.0, float(value)))
        except ValueError:
            try:
                retry_at = parsedate_to_datetime(value)
                if retry_at.tzinfo is None:
                    retry_at = retry_at.replace(tzinfo=timezone.utc)
                seconds = (retry_at - datetime.now(timezone.utc)).total_seconds()
                return min(30.0, max(1.0, seconds))
            except (TypeError, ValueError, OverflowError):
                pass
    return min(30.0, 2.0 ** attempt)


class HuggingFaceCatalogue:
    """Rate-limit-conscious, cached access to the Hugging Face Hub API."""

    def __init__(
        self,
        *,
        token: str | None = None,
        timeout: float = 25.0,
        cache_ttl: float = CACHE_TTL_SECONDS,
        metadata_concurrency: int = MAX_METADATA_CONCURRENCY,
    ) -> None:
        headers = {"User-Agent": "Void-Local-AI-Platform/0.2"}
        if token:
            headers["Authorization"] = f"Bearer {token}"

        self.client = httpx.AsyncClient(
            headers=headers,
            timeout=timeout,
            follow_redirects=True,
        )
        self._cache_ttl = max(0.0, cache_ttl)
        self._metadata_concurrency = max(1, min(metadata_concurrency, 3))
        self._discover_cache: dict[tuple, tuple[float, list[ModelRecord]]] = {}
        self._model_cache: dict[str, tuple[float, ModelRecord]] = {}
        self._discover_lock = asyncio.Lock()
        self._model_locks: dict[str, asyncio.Lock] = {}

    async def close(self) -> None:
        await self.client.aclose()

    async def _get_json(self, url: str, params: dict | None = None) -> Any:
        last_error: Exception | None = None
        for attempt in range(MAX_HTTP_ATTEMPTS):
            try:
                response = await self.client.get(url, params=params)
            except (httpx.TimeoutException, httpx.TransportError) as exc:
                last_error = exc
                if attempt == MAX_HTTP_ATTEMPTS - 1:
                    raise
                await asyncio.sleep(min(30.0, 2.0 ** attempt))
                continue

            if response.status_code in (429, 500, 502, 503, 504):
                last_error = httpx.HTTPStatusError(
                    f"Hugging Face returned HTTP {response.status_code}",
                    request=response.request,
                    response=response,
                )
                if attempt == MAX_HTTP_ATTEMPTS - 1:
                    response.raise_for_status()
                await asyncio.sleep(_retry_delay(response, attempt))
                continue

            response.raise_for_status()
            return response.json()

        if last_error:
            raise last_error
        raise RuntimeError("Hugging Face request failed after retries.")

    async def discover(
        self,
        *,
        search: str | None = None,
        limit: int = MAX_DISCOVERY_LIMIT,
        sort: str = "downloads",
        include_non_gguf: bool = False,
    ) -> list[ModelRecord]:
        limit = max(1, min(limit, MAX_DISCOVERY_LIMIT))
        cache_key = (search.strip() if search else None, limit, sort, include_non_gguf)

        cached = self._discover_cache.get(cache_key)
        if cached and time.monotonic() - cached[0] < self._cache_ttl:
            return list(cached[1])

        async with self._discover_lock:
            cached = self._discover_cache.get(cache_key)
            if cached and time.monotonic() - cached[0] < self._cache_ttl:
                return list(cached[1])

            params: dict[str, Any] = {
                "limit": limit,
                "sort": sort,
                "direction": "-1",
            }
            if search:
                params["search"] = search.strip()
            if not include_non_gguf:
                params["filter"] = "gguf"

            try:
                rows = await self._get_json(f"{API}/api/models", params=params)
                semaphore = asyncio.Semaphore(self._metadata_concurrency)

                async def inspect(row: dict) -> ModelRecord | None:
                    repo_id = row.get("id")
                    if not repo_id:
                        return None
                    async with semaphore:
                        try:
                            return await self.get_model(repo_id, use_cache=True)
                        except httpx.HTTPStatusError as exc:
                            # A deleted/private repository can be skipped. A rate
                            # limit or Hub outage must reach the caller, not vanish.
                            if exc.response.status_code in (401, 403, 404, 422):
                                return None
                            raise

                records = await asyncio.gather(*(inspect(row) for row in rows))
                result = [record for record in records if record is not None]
                self._discover_cache[cache_key] = (time.monotonic(), result)
                return list(result)
            except (httpx.HTTPError, ValueError):
                # Keep the last known catalogue usable during a temporary Hub
                # outage or rate limit. Do not extend its expiry.
                if cached:
                    return list(cached[1])
                raise

    async def get_model(self, repo_id: str, *, use_cache: bool = True) -> ModelRecord:
        cached = self._model_cache.get(repo_id)
        if use_cache and cached and time.monotonic() - cached[0] < self._cache_ttl:
            return cached[1]

        lock = self._model_locks.setdefault(repo_id, asyncio.Lock())
        async with lock:
            cached = self._model_cache.get(repo_id)
            if use_cache and cached and time.monotonic() - cached[0] < self._cache_ttl:
                return cached[1]

            info = await self._get_json(
                f"{API}/api/models/{quote(repo_id, safe='/')}",
                {"blobs": "true"},
            )
            record = await self._record(info)
            if record is None:
                raise ValueError(f"{repo_id} does not contain a downloadable GGUF file.")
            self._model_cache[repo_id] = (time.monotonic(), record)
            return record

    async def _record(self, info: dict) -> ModelRecord | None:
        repo_id = info["id"]
        siblings = info.get("siblings") or []
        gguf_files = [
            item for item in siblings
            if str(item.get("rfilename", "")).lower().endswith(".gguf")
            and "mmproj" not in Path(str(item.get("rfilename", ""))).name.lower()
        ]
        if not gguf_files:
            return None

        card = info.get("cardData") or {}
        config: dict = info.get("config") or {}
        config_file = next(
            (item for item in siblings if item.get("rfilename") == "config.json"),
            None,
        )
        if config_file and not config:
            try:
                config = await self._get_json(
                    f"{API}/{quote(repo_id, safe='/')}/resolve/main/config.json"
                )
            except (httpx.HTTPError, ValueError):
                config = {}

        files: list[ModelFile] = []
        for item in gguf_files:
            filename = item["rfilename"]
            lfs = item.get("lfs") or {}
            size = _bytes(item.get("size")) or _bytes(lfs.get("size"))
            oid = lfs.get("oid") or item.get("blobId")
            sha = None
            if isinstance(oid, str):
                candidate = oid.split(":", 1)[-1]
                if len(candidate) == 64 and all(
                    char in "0123456789abcdefABCDEF" for char in candidate
                ):
                    sha = candidate.lower()

            role = "draft" if DRAFT_FILE_RE.search(Path(filename).name) else "target"
            files.append(
                ModelFile(
                    filename=filename,
                    size_bytes=size,
                    sha256=sha,
                    download_url=(
                        f"{API}/{repo_id}/resolve/main/{quote(filename, safe='/')}"
                    ),
                    quantization=_quantization(filename, repo_id),
                    model_role=role,
                )
            )

        files.sort(key=lambda item: (item.model_role == "draft", item.size_bytes is None,
                                     item.size_bytes or 0))
        total = sum(item.size_bytes for item in files if item.size_bytes is not None)
        params, params_label = _parameter_count(config, card, repo_id)

        safe_meta = info.get("safetensors") or {}
        if params is None:
            safe_total = safe_meta.get("total")
            if isinstance(safe_total, (int, float)) and safe_total > 0:
                params = int(safe_total)
                params_label = "Hugging Face safetensors parameter metadata"
            else:
                parameter_map = safe_meta.get("parameters") or {}
                if isinstance(parameter_map, dict):
                    total_params = sum(
                        value for value in parameter_map.values()
                        if isinstance(value, (int, float)) and value > 0
                    )
                    if total_params:
                        params = int(total_params)
                        params_label = "Hugging Face safetensors parameter metadata"

        architecture = None
        architectures = config.get("architectures")
        if isinstance(architectures, list) and architectures:
            architecture = str(architectures[0])
        architecture = architecture or config.get("model_type") or card.get("library_name")

        warnings = []
        if not architecture:
            warnings.append("Architecture was not exposed by the repository config/card.")
        if params is None:
            warnings.append(
                "Parameter count is unknown; it is not reliably exposed by the Hub for this repository."
            )
        if any(item.size_bytes is None for item in files):
            warnings.append("Hub metadata did not provide a size for every GGUF file.")
        if files and all(item.model_role == "draft" for item in files):
            warnings.append(
                "This repository only exposes speculative-decoding draft files; "
                "the current Void runtime requires a standalone target model."
            )

        return ModelRecord(
            id=repo_id,
            name=repo_id.split("/")[-1],
            publisher=repo_id.split("/")[0],
            description=card.get("description") or card.get("summary"),
            architecture=str(architecture) if architecture else None,
            parameter_count=params,
            parameter_count_label=params_label,
            context_length=_context_length(config),
            quantization=next(
                (item.quantization for item in files if item.model_role == "target"),
                files[0].quantization,
            ),
            total_download_size_bytes=total or None,
            files=files,
            downloads=int(info.get("downloads") or 0),
            likes=int(info.get("likes") or 0),
            license=card.get("license"),
            tags=info.get("tags") or [],
            source_url=f"{API}/{repo_id}",
            last_modified=info.get("lastModified"),
            revision=info.get("sha"),
            metadata_warnings=warnings,
        )
