"""Conservative, explainable memory estimates for GGUF models."""
from __future__ import annotations
from .schemas import ModelRecord

GIB = 1024 ** 3

def estimate_memory(model: ModelRecord, selected_file=None, context_length: int = 4096) -> dict:
    file = selected_file or (model.files[0] if model.files else None)
    size = file.size_bytes if file else None
    if size is None:
        return {"known": False, "reason": "Selected GGUF file size is unavailable."}
    # GGUF file size is a practical first-order proxy for resident weight memory.
    # Add allocator/runtime headroom. It is an estimate, not a measured RSS value.
    weights_gib = size / GIB
    weight_ram_gib = weights_gib * 1.12
    # Approximate KV cache for a conventional decoder-only transformer.
    # Exact calculation requires layer count, KV heads, head dimension and cache dtype.
    # Use 0.5 GiB per 4k tokens as a conservative generic planning allowance.
    kv_gib = max(0.25, context_length / 4096 * 0.5)
    total_ram = weight_ram_gib + kv_gib + 1.0
    return {
        "known": True,
        "weight_gib": round(weights_gib, 2),
        "weight_ram_gib": round(weight_ram_gib, 2),
        "kv_cache_gib": round(kv_gib, 2),
        "total_ram_gib": round(total_ram, 2),
        "assumptions": [
            "GGUF file size is used as a first-order proxy for model weight memory.",
            "12% weight-memory overhead and 1 GiB runtime/system headroom are planning allowances.",
            "KV cache uses a generic 0.5 GiB per 4k-token allowance because exact architecture/KV tensor metadata is not guaranteed by the Hub.",
            "Actual usage varies with context, KV-cache type, batch size, runtime version and offload strategy.",
        ],
    }
