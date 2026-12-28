import asyncio
import json
import ipaddress
import logging
import socket
import subprocess
import re
import time
import os
from collections.abc import AsyncIterator
from dataclasses import dataclass
from enum import Enum
from pathlib import Path
from typing import Any

import httpx

logger = logging.getLogger(__name__)


class RuntimeErrorBase(Exception):
    """Base runtime exception."""


class RuntimeNotRunningError(RuntimeErrorBase):
    pass


class RuntimeStartupError(RuntimeErrorBase):
    pass


class RuntimeProcessError(RuntimeErrorBase):
    pass


class RuntimeStatus(str, Enum):
    STOPPED = "stopped"
    STARTING = "starting"
    RUNNING = "running"
    STOPPING = "stopping"
    FAILED = "failed"


@dataclass(frozen=True)
class RuntimeCapabilities:
    runtime_name: str
    supported_formats: tuple[str, ...]
    supports_streaming: bool = True
    supports_gpu_offload: bool = True
    supports_cancellation: bool = True


@dataclass
class RuntimeInfo:
    status: RuntimeStatus = RuntimeStatus.STOPPED
    pid: int | None = None
    host: str | None = None
    port: int | None = None
    model_path: str | None = None
    started_at: float | None = None
    last_error: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "status": self.status.value,
            "pid": self.pid,
            "host": self.host,
            "port": self.port,
            "model_path": self.model_path,
            "started_at": self.started_at,
            "last_error": self.last_error,
        }


@dataclass
class LlamaCppConfig:
    binary_path: Path
    model_path: Path
    host: str = "127.0.0.1"
    port: int = 0
    context_size: int = 4096
    threads: int | None = None
    gpu_layers: int = 0
    startup_timeout: float = 90.0
    health_poll_interval: float = 0.5
    shutdown_timeout: float = 10.0
    extra_args: tuple[str, ...] = ()

    def validate(self) -> None:
        if self.host != "localhost":
            try:
                if not ipaddress.ip_address(self.host).is_loopback:
                    raise ValueError("llama-server must bind to a loopback address")
            except ValueError as exc:
                if "does not appear to be an IPv4 or IPv6 address" in str(exc):
                    raise ValueError("host must be localhost or a loopback IP address") from exc
                raise
        if not self.binary_path.is_file():
            raise FileNotFoundError(f"llama-server binary not found: {self.binary_path}")
        if not os.access(self.binary_path, os.X_OK):
            raise PermissionError(f"llama-server is not executable: {self.binary_path}")
        if not self.model_path.is_file():
            raise FileNotFoundError(f"GGUF model not found: {self.model_path}")
        if self.model_path.suffix.lower() != ".gguf":
            raise ValueError(f"Selected model is not a .gguf file: {self.model_path}")
        with self.model_path.open("rb") as model_file:
            if model_file.read(4) != b"GGUF":
                raise ValueError(
                    f"Selected model does not have a valid GGUF header: {self.model_path}"
                )
        if re.search(
            r"(?:^|[._-])(?:dflash|draft)(?:[._-]|$)",
            self.model_path.stem,
            re.IGNORECASE,
        ):
            raise ValueError(
                "The selected GGUF is a speculative-decoding draft model. "
                "Void currently supports standalone target models only; "
                "DFlash requires a paired target model and draft-model runtime configuration."
            )
        if not 0 <= self.port <= 65535:
            raise ValueError("port must be between 0 and 65535")
        if self.context_size <= 0:
            raise ValueError("context_size must be positive")
        if self.threads is not None and self.threads <= 0:
            raise ValueError("threads must be positive")
        if self.gpu_layers < 0:
            raise ValueError("gpu_layers cannot be negative")


def _find_free_port(host: str) -> int:
    """Return an OS-assigned free TCP port (subject to a small bind race)."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind((host, 0))
        return int(sock.getsockname()[1])


class LlamaCppAdapter:
    """Starts, health-checks, streams from, and stops llama-server."""

    def __init__(
        self,
        config: LlamaCppConfig,*,
        log_path: Path = Path("logs/llama-server.log"),
        http_timeout: float = 30.0,) -> None:
        self.config = config
        self.log_path = Path(log_path)
        self.http_timeout = http_timeout
        self.info = RuntimeInfo()

        self._process: asyncio.subprocess.Process | None = None
        self._log_handle = None
        self._client: httpx.AsyncClient | None = None
        self._lock = asyncio.Lock()
        self._active_generation: asyncio.Task | None = None

    def capabilities(self) -> RuntimeCapabilities:
        return RuntimeCapabilities(
            runtime_name="llama.cpp",
            supported_formats=("GGUF",),
        )

    def detect_acceleration_backends(self) -> dict[str, bool | None]:
        """
        Ask this exact llama.cpp binary which devices it exposes.

        llama.cpp's --list-devices output is the source of truth here; NVML
        telemetry alone cannot establish that this binary was built with CUDA.
        A failed/unsupported probe returns unknown rather than guessing.
        """
        backends = ("cuda", "vulkan", "metal", "sycl", "opencl")
        try:
            result = subprocess.run(
                [str(self.config.binary_path), "--list-devices"],
                capture_output=True,
                text=True,
                timeout=10,
                check=False,
            )
        except (OSError, subprocess.TimeoutExpired):
            return {name: None for name in backends}

        output = f"{result.stdout or ''}\n{result.stderr or ''}"
        if result.returncode != 0:
            return {name: None for name in backends}

        # Device labels in llama.cpp commonly include CUDA0, Vulkan0,
        # SYCL0, Metal, or OpenCL. Match backend names as tokens, not GPU
        # vendor names, to avoid treating an NVIDIA card as proof of CUDA.
        lowered = output.lower()
        detected = {}
        for name in backends:
            pattern = rf"(?<![a-z0-9]){re.escape(name)}(?:[0-9]|\b)"
            detected[name] = bool(re.search(pattern, lowered))
        return detected

    @property
    def base_url(self) -> str:
        if self.info.port is None:
            raise RuntimeNotRunningError("Runtime has no assigned port.")
        return f"http://{self.config.host}:{self.info.port}"

    def _build_command(self, port: int) -> list[str]:
        command = [
            str(self.config.binary_path),
            "--model", str(self.config.model_path),
            "--host", self.config.host,
            "--port", str(port),
            "--ctx-size", str(self.config.context_size),
            "--n-gpu-layers", str(self.config.gpu_layers),
        ]
        if self.config.threads is not None:
            command.extend(["--threads", str(self.config.threads)])
        command.extend(self.config.extra_args)
        return command

    async def start(self) -> RuntimeInfo:
        async with self._lock:
            if self._process is not None:
                # Reuse a healthy process, but clean up an exited or unhealthy one
                # before replacing its process/client/log handles.
                if self._process.returncode is None and await self.health():
                    return self.info
                await self._stop_process_locked()
            elif self._client is not None or self._log_handle is not None:
                # Defensive cleanup in case a previous startup was only partially
                # completed and did not leave a Process object behind.
                await self._stop_process_locked()

            self.config.validate()
            self.info.status = RuntimeStatus.STARTING
            self.info.last_error = None

            try:
                port = self.config.port or _find_free_port(self.config.host)
                self.info.host = self.config.host
                self.info.port = port
                self.info.model_path = str(self.config.model_path)

                # File-system failures must be handled as startup failures too.
                self.log_path.parent.mkdir(parents=True, exist_ok=True)
                self._log_handle = self.log_path.open("ab", buffering=0)

                self._process = await asyncio.create_subprocess_exec(
                    *self._build_command(port),
                    stdout=self._log_handle,
                    stderr=asyncio.subprocess.STDOUT,
                )
                self.info.pid = self._process.pid
                self.info.started_at = time.time()
                # Streaming responses can legitimately pause while the model is
                # generating. Keep connection establishment bounded, but do not
                # impose a short read timeout between streamed tokens.
                self._client = httpx.AsyncClient(
                    timeout=httpx.Timeout(
                        self.http_timeout,
                        connect=2.0,
                        read=None,
                    )
                )
                await self._wait_until_ready()
                self.info.status = RuntimeStatus.RUNNING
                return self.info
            except Exception as exc:
                self.info.status = RuntimeStatus.FAILED
                self.info.last_error = str(exc)
                await self._stop_process_locked()
                self.info.status = RuntimeStatus.FAILED
                self.info.last_error = str(exc)
                if isinstance(exc, RuntimeStartupError):
                    raise
                raise RuntimeStartupError(f"Could not start llama-server: {exc}") from exc

    async def _wait_until_ready(self) -> None:
        deadline = asyncio.get_running_loop().time() + self.config.startup_timeout
        while asyncio.get_running_loop().time() < deadline:
            if self._process is None:
                break
            if self._process.returncode is not None:
                raise RuntimeStartupError(
                    f"llama-server exited during startup "
                    f"(code {self._process.returncode}); inspect {self.log_path}"
                )
            if await self.health():
                return
            await asyncio.sleep(self.config.health_poll_interval)

        raise RuntimeStartupError(
            f"llama-server did not become ready within "
            f"{self.config.startup_timeout}s; inspect {self.log_path}"
        )

    async def health(self) -> bool:
        if self._process is None or self._process.returncode is not None:
            return False
        if self._client is None or self.info.port is None:
            return False
        try:
            response = await self._client.get(f"{self.base_url}/health")
            return response.status_code == 200
        except httpx.HTTPError:
            return False

    async def chat_stream(
        self,
        messages: list[dict[str, Any]],
        *,
        model: str = "local-model",
        temperature: float = 0.7,
        top_p: float = 0.9,
        max_tokens: int = 512,
    ) -> AsyncIterator[str]:
        if not await self.health():
            raise RuntimeNotRunningError("llama-server is not running or healthy.")
        if self._client is None:
            raise RuntimeNotRunningError("Runtime HTTP client is unavailable.")

        payload = {
            "model": model,
            "messages": messages,
            "temperature": temperature,
            "top_p": top_p,
            "max_tokens": max_tokens,
            "stream": True,
        }

        self._active_generation = asyncio.current_task()
        try:
            async with self._client.stream(
                "POST",
                f"{self.base_url}/v1/chat/completions",
                json=payload,
                headers={"Accept": "text/event-stream"},
            ) as response:
                response.raise_for_status()
                async for line in response.aiter_lines():
                    if not line or not line.startswith("data:"):
                        continue
                    data = line[5:].strip()
                    if data == "[DONE]":
                        break
                    try:
                        event = json.loads(data)
                    except json.JSONDecodeError:
                        logger.warning("Ignoring malformed SSE event from llama-server")
                        continue
                    choices = event.get("choices") or []
                    if choices:
                        delta = choices[0].get("delta") or {}
                        content = delta.get("content")
                        if content:
                            yield content
        except httpx.HTTPStatusError as exc:
            raise RuntimeProcessError(
                f"Chat request failed ({exc.response.status_code}): "
                f"{exc.response.text[:500]}"
            ) from exc
        except httpx.HTTPError as exc:
            raise RuntimeProcessError(f"Runtime connection failed: {exc}") from exc
        finally:
            self._active_generation = None

    async def cancel_generation(self) -> bool:
        task = self._active_generation
        if task is None or task.done():
            return False
        task.cancel()
        return True

    async def _stop_process_locked(self) -> None:
        process = self._process
        if process is not None and process.returncode is None:
            self.info.status = RuntimeStatus.STOPPING
            try:
                process.terminate()
            except ProcessLookupError:
                # The child may have exited between the returncode check and
                # terminate(). Waiting below still collects its exit status.
                pass

            try:
                await asyncio.wait_for(
                    process.wait(), timeout=self.config.shutdown_timeout
                )
            except asyncio.TimeoutError:
                logger.warning("llama-server did not stop gracefully; killing it.")
                try:
                    process.kill()
                except ProcessLookupError:
                    pass
                await process.wait()

        # Release resources even when the child exited unexpectedly or startup
        # failed before all resources were initialized.
        self._process = None

        if self._client is not None:
            try:
                await self._client.aclose()
            finally:
                self._client = None

        if self._log_handle is not None:
            try:
                self._log_handle.close()
            finally:
                self._log_handle = None

        self.info.pid = None
        self.info.status = RuntimeStatus.STOPPED

    async def stop(self) -> None:
        async with self._lock:
            if self._process is None:
                self.info.status = RuntimeStatus.STOPPED
                return
            await self._stop_process_locked()

    async def shutdown(self) -> None:
        await self.stop()
