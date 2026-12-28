"""Evaluate one catalogue model against the existing hardware detector schema."""
from __future__ import annotations
import re
from .schemas import HardwareInput, ModelRecord, CompatibilityResult
from .memory_estimator import estimate_memory, GIB

def _gib(value):
    try:
        return float(value) if value is not None else None
    except (TypeError, ValueError):
        return None

def analyze_model(model: ModelRecord, hardware: HardwareInput, *, context_length: int = 4096) -> CompatibilityResult:
    reasons, warnings, assumptions = [], [], []
    if not model.files:
        return CompatibilityResult(model_id=model.id, model_name=model.name, status="not_recommended",
            score=0, reasons=["No downloadable GGUF file was found."])

    # DFlash/draft GGUFs are auxiliary speculative-decoding models, not
    # standalone chat models. Do not recommend them as ordinary load targets.
    target_files = [
        item for item in model.files
        if item.model_role != "draft"
        and not re.search(
            r"(?:^|[._-])(?:dflash|draft)(?:[._-]|$)",
            item.filename.rsplit("/", 1)[-1],
            re.IGNORECASE,
        )
    ]
    if not target_files:
        return CompatibilityResult(
            model_id=model.id,
            model_name=model.name,
            status="not_recommended",
            score=0,
            reasons=[
                "This repository only contains speculative-decoding draft files. "
                "The current runtime requires a standalone target model."
            ],
            warnings=["Draft-model pairing is not implemented in this Void release."],
        )

    known_files = [f for f in target_files if f.size_bytes]
    if not known_files:
        selected = target_files[0]
    else:
        # Prefer the largest (usually higher-quality) quantization that fits the
        # available host RAM budget. If none fit, retain the smallest for diagnosis.
        available_ram_hint = _gib((hardware.memory or {}).get("available_gib"))
        kv_hint = max(0.25, context_length / 4096 * 0.5)
        candidate_budgets = []
        if available_ram_hint is not None:
            candidate_budgets.append(max(0, (available_ram_hint - kv_hint - 1.0) / 1.12 * GIB))
        # A fully GPU-offloaded model still needs host memory for the process,
        # mappings and runtime. Do not require all weights to fit in system RAM.
        devices_hint = (hardware.gpu or {}).get("devices") or []
        free_vram_hint = max((_gib(g.get("memory_free_gib")) or 0 for g in devices_hint), default=0)
        accel_hint = (hardware.acceleration or {}).get("backends") or {}
        gpu_supported_hint = any(
            (accel_hint.get(name) or {}).get("status") == "available"
            for name in ("cuda", "vulkan")
        )
        if gpu_supported_hint and free_vram_hint > kv_hint:
            candidate_budgets.append(max(0, free_vram_hint - kv_hint) * GIB)
        budget_bytes = max(candidate_budgets, default=0)
        fitting = [f for f in known_files if f.size_bytes <= budget_bytes]
        selected = max(fitting, key=lambda f: f.size_bytes) if fitting else min(
            known_files, key=lambda f: f.size_bytes
        )
    estimate = estimate_memory(model, selected, context_length)
    if not estimate["known"]:
        return CompatibilityResult(model_id=model.id, model_name=model.name, status="not_recommended",
            score=0, recommended_file=selected, reasons=[estimate["reason"]],
            warnings=["A model with unknown file size cannot be safely assessed."])
    memory = hardware.memory or {}
    available_ram = _gib(memory.get("available_gib"))
    gpu_devices = (hardware.gpu or {}).get("devices") or []
    # Do not add VRAM across cards: separate GPUs do not form one memory pool
    # unless a runtime-specific multi-GPU split is explicitly configured.
    free_vram = max((_gib(g.get("memory_free_gib")) or 0 for g in gpu_devices), default=0)
    storage_free = _gib((hardware.storage or {}).get("available_gib"))
    accel = (hardware.acceleration or {}).get("backends") or {}
    cuda = (accel.get("cuda") or {}).get("status") == "available"
    vulkan = (accel.get("vulkan") or {}).get("status") == "available"
    gpu_backend = cuda or vulkan
    weight = estimate["weight_gib"]
    required_ram = estimate["total_ram_gib"]
    kv = estimate["kv_cache_gib"]
    reasons.append(f"Smallest known GGUF file: {selected.filename} ({weight:.2f} GiB).")
    if available_ram is None:
        warnings.append("Available system RAM was not reported.")
        cpu_fit = False
        gpu_host_fit = False
    else:
        cpu_fit = available_ram >= required_ram
        gpu_host_fit = available_ram >= max(2.0, kv + 1.0)
        reasons.append(f"Available RAM: {available_ram:.2f} GiB; estimated CPU/RAM requirement: {required_ram:.2f} GiB.")
    if storage_free is not None:
        if storage_free < weight * 1.05:
            reasons.append(f"Insufficient disk space: {storage_free:.2f} GiB free; approximately {weight * 1.05:.2f} GiB needed.")
            disk_fit = False
        else:
            disk_fit = True
            reasons.append(f"Disk space: {storage_free:.2f} GiB available.")
    else:
        disk_fit = True
        warnings.append("Free disk space was not reported; installation capacity cannot be verified.")
    gpu_percent = 0.0
    gpu_mem_est = None
    gpu_fit = False
    if gpu_devices:
        if not gpu_backend:
            warnings.append("A GPU is detected, but no supported CUDA/Vulkan backend is confirmed by the runtime.")
        elif free_vram > 0:
            gpu_mem_est = round(weight + kv, 2)
            gpu_percent = min(100.0, max(0.0, free_vram / max(weight, 0.001) * 100))
            gpu_fit = free_vram >= gpu_mem_est
            reasons.append(f"Free VRAM: {free_vram:.2f} GiB across detected GPUs; full-GPU estimate: {gpu_mem_est:.2f} GiB.")
        else:
            warnings.append("GPU VRAM telemetry is unavailable.")
    else:
        warnings.append("No supported discrete GPU telemetry was found; CPU inference remains the fallback.")
    if not disk_fit:
        status, score = "not_recommended", 0.0
    elif gpu_fit and gpu_host_fit:
        status, score = "fits", 97.0
        reasons.append("Estimated weights and KV cache fit in reported free VRAM; host RAM is sufficient for runtime overhead and model mappings.")
    elif cpu_fit and gpu_devices and gpu_backend and free_vram > 0:
        status, score = "partial_gpu_offload", 82.0
        gpu_percent = min(99.0, gpu_percent)
        reasons.append("System RAM appears sufficient; available VRAM is insufficient for full GPU placement, so partial GPU offload is the expected path.")
    elif cpu_fit:
        status, score = "fits", 75.0
        reasons.append("Estimated memory fits system RAM; CPU inference is the conservative supported path.")
    else:
        status, score = "not_recommended", 10.0
        reasons.append("Reported available system RAM is below the estimated CPU inference requirement.")
    if model.parameter_count is None:
        warnings.append("Parameter count is unknown; recommendation is based primarily on the actual GGUF file size.")
    if model.context_length is None:
        warnings.append("Model context length was not available; assessment uses the requested context length.")
    assumptions.extend(estimate.get("assumptions", []))
    assumptions.append(f"Assessment context length: {context_length} tokens.")
    return CompatibilityResult(
        model_id=model.id, model_name=model.name, status=status, score=score,
        recommended_file=selected, estimated_weight_memory_gib=estimate["weight_ram_gib"],
        estimated_kv_cache_gib=kv, estimated_total_ram_gib=required_ram,
        estimated_gpu_memory_gib=gpu_mem_est,
        estimated_gpu_offload_percent=round(gpu_percent, 1),
        reasons=reasons, warnings=warnings, assumptions=assumptions,
    )
