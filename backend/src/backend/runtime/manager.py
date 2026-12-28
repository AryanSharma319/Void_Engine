import asyncio
from pathlib import Path
from collections.abc import AsyncIterator
from typing import Any

from .llama_cpp import (
    LlamaCppAdapter,
    RuntimeInfo,
    RuntimeStatus,
)


class RuntimeManager:
    """Coordinates one active inference runtime for the v1 application."""

    def __init__(self, adapter: LlamaCppAdapter) -> None:
        self.adapter = adapter
        self._lock = asyncio.Lock()
        self._generation_lock = asyncio.Lock()

    async def configure(self, *, model_path: str | None = None, context_size: int | None = None,
                        threads: int | None = None, gpu_layers: int | None = None) -> None:
        """Update runtime settings. A running server is stopped before changes apply."""
        async with self._lock:
            config = self.adapter.config
            updates = {}
            if model_path is not None:
                updates["model_path"] = Path(model_path).expanduser().resolve()
            if context_size is not None:
                updates["context_size"] = context_size
            if threads is not None:
                updates["threads"] = threads
            if gpu_layers is not None:
                updates["gpu_layers"] = gpu_layers
            changed = any(getattr(config, key) != value for key, value in updates.items())
            if changed and self.adapter.info.status.value != "stopped":
                await self.adapter.stop()
            for key, value in updates.items():
                setattr(config, key, value)

    async def cancel_generation(self) -> bool:
        return await self.adapter.cancel_generation()

    async def acceleration_capabilities(self) -> dict[str, bool | None]:
        """Query capabilities from the configured llama.cpp executable."""
        return await asyncio.to_thread(self.adapter.detect_acceleration_backends)

    async def start(self) -> RuntimeInfo:
        async with self._lock:
            return await self.adapter.start()

    async def status(self) -> dict[str, Any]:
        info = self.adapter.info
        healthy = await self.adapter.health()

        if info.status == RuntimeStatus.RUNNING and not healthy:
            info.status = RuntimeStatus.FAILED
            info.last_error = info.last_error or (
                "Runtime process exited or failed its health check."
            )

        result = info.to_dict()
        result["healthy"] = healthy
        result["capabilities"] = self.adapter.capabilities().__dict__
        return result

    async def chat_stream(
        self,
        messages: list[dict[str, Any]],
        *,
        model: str = "local-model",
        temperature: float = 0.7,
        top_p: float = 0.9,
        max_tokens: int = 512,
    ) -> AsyncIterator[str]:
        # llama-server is configured for one active generation at a time in v1.
        async with self._generation_lock:
            async for chunk in self.adapter.chat_stream(
                messages,
                model=model,
                temperature=temperature,
                top_p=top_p,
                max_tokens=max_tokens,
            ):
                yield chunk

    async def stop(self) -> None:
        await self.cancel_generation()
        async with self._lock:
            await self.adapter.stop()

    async def shutdown(self) -> None:
        await self.stop()