"""Collect and aggregate a machine's hardware profile.

This module intentionally has no FastAPI dependency. API routes and other
callers can use detect_hardware() as a normal Python function.
"""
from __future__ import annotations

from collections.abc import Callable
from typing import Any

from . import acceleration, cpu, gpu, memory, storage, system_info
from .schemas import (
    AccelerationInfo,
    CPUInfo,
    DetectionIssue,
    GPUInfo,
    HardwareProfile,
    MemoryInfo,
    StorageInfo,
    SystemInfo,
)


def _collect(
    component: str,
    collector: Callable[[], dict[str, Any]],
    issues: list[DetectionIssue],
) -> dict[str, Any]:
    try:
        return collector()
    except Exception as exc:
        # A failure in one optional provider must not hide other hardware data.
        issues.append(
            DetectionIssue(
                component=component,
                error=f"{type(exc).__name__}: {exc}",
            )
        )
        return {}


def detect_hardware(runtime_capabilities: dict[str, bool | None] | None = None) -> HardwareProfile:
    """Return a validated snapshot of the host's hardware information."""
    issues: list[DetectionIssue] = []

    system_data = _collect("system", system_info, issues)
    cpu_info = _collect("cpu", cpu.cpu_data, issues)
    memory_info = _collect("memory", memory.memory_data, issues)
    gpu_info = _collect("gpu", gpu.gpu_data, issues)
    storage_info = _collect("storage", storage.available_storage, issues)
    acceleration_info = _collect(
        "acceleration",
        lambda: acceleration.acceleration_data(runtime_capabilities),
        issues,
    )

    return HardwareProfile(
        system=SystemInfo(**system_data),
        cpu=CPUInfo(**cpu_info),
        memory=MemoryInfo(**memory_info),
        gpu=GPUInfo(**gpu_info),
        storage=StorageInfo(**storage_info),
        acceleration=AccelerationInfo(**acceleration_info),
        issues=issues,
    )
