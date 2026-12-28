"""Pydantic response models for hardware discovery."""
from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field


class SystemInfo(BaseModel):
    os: str | None = None
    release: str | None = None
    version: str | None = None
    machine: str | None = None
    architecture: tuple[str, str] | None = None


class CPUInfo(BaseModel):
    name: str | None = None
    physical_cores: int | None = None
    logical_cores: int | None = None
    current_frequency_mhz: float | None = None
    max_frequency_mhz: float | None = None
    min_frequency_mhz: float | None = None


class MemoryInfo(BaseModel):
    total_gib: float | None = None
    available_gib: float | None = None
    used_gib: float | None = None
    percent_used: float | None = None


class StorageInfo(BaseModel):
    path: str | None = None
    total_gib: float | None = None
    used_gib: float | None = None
    available_gib: float | None = None
    percent_used: float | None = None


class GPUDevice(BaseModel):
    model_config = ConfigDict(extra="allow")

    index: int | None = None
    vendor: str | None = None
    name: str | None = None
    uuid: str | None = None
    pci_bus_id: str | None = None
    driver_version: str | None = None
    memory_total_gib: float | None = None
    memory_used_gib: float | None = None
    memory_free_gib: float | None = None


class GPUInfo(BaseModel):
    status: str = "unknown"
    provider: str | None = None
    reason: str | None = None
    fallback_reason: str | None = None
    devices: list[GPUDevice] = Field(default_factory=list)


class BackendCapability(BaseModel):
    status: str
    available: bool | None = None


class AccelerationInfo(BaseModel):
    runtime_checked: bool = False
    backends: dict[str, BackendCapability] = Field(default_factory=dict)
    available_backends: list[str] = Field(default_factory=list)
    default_fallback: str = "cpu"
    note: str | None = None


class DetectionIssue(BaseModel):
    component: str
    error: str


class HardwareProfile(BaseModel):
    system: SystemInfo
    cpu: CPUInfo
    memory: MemoryInfo
    gpu: GPUInfo
    storage: StorageInfo
    acceleration: AccelerationInfo
    issues: list[DetectionIssue] = Field(default_factory=list)
