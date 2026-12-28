"""Typed data contracts shared by the catalogue and compatibility engine."""
from __future__ import annotations
from typing import Literal
from pydantic import BaseModel, Field, ConfigDict

class ModelFile(BaseModel):
    filename: str
    size_bytes: int | None = None
    sha256: str | None = None
    download_url: str
    quantization: str | None = None
    format: str = "GGUF"
    # Draft files require a paired target model; they are not standalone chat models.
    model_role: Literal["target", "draft"] = "target"

class ModelRecord(BaseModel):
    model_config = ConfigDict(extra="ignore")
    id: str
    name: str
    publisher: str
    description: str | None = None
    architecture: str | None = None
    parameter_count: int | None = None
    parameter_count_label: str | None = None
    context_length: int | None = None
    format: str = "GGUF"
    quantization: str | None = None
    total_download_size_bytes: int | None = None
    files: list[ModelFile] = Field(default_factory=list)
    downloads: int = 0
    likes: int = 0
    license: str | None = None
    tags: list[str] = Field(default_factory=list)
    source_url: str
    last_modified: str | None = None
    revision: str | None = None
    metadata_warnings: list[str] = Field(default_factory=list)

class HardwareInput(BaseModel):
    """Accepts the existing HardwareProfile JSON returned by GET /hardware."""
    model_config = ConfigDict(extra="allow")
    system: dict = Field(default_factory=dict)
    cpu: dict = Field(default_factory=dict)
    memory: dict = Field(default_factory=dict)
    gpu: dict = Field(default_factory=dict)
    storage: dict = Field(default_factory=dict)
    acceleration: dict = Field(default_factory=dict)

class CompatibilityResult(BaseModel):
    model_id: str
    model_name: str
    status: str
    score: float
    recommended_file: ModelFile | None = None
    estimated_weight_memory_gib: float | None = None
    estimated_kv_cache_gib: float | None = None
    estimated_total_ram_gib: float | None = None
    estimated_gpu_memory_gib: float | None = None
    estimated_gpu_offload_percent: float = 0
    reasons: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    assumptions: list[str] = Field(default_factory=list)

class RecommendationResponse(BaseModel):
    hardware_summary: dict
    results: list[CompatibilityResult]
    total_models_evaluated: int


class RecommendationRequest(BaseModel):
    models: list[ModelRecord]
    hardware: HardwareInput | None = None
    context_length: int = Field(default=4096, ge=512, le=131072)
