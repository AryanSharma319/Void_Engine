"""Rank catalogue models using the compatibility analyzer."""
from .schemas import HardwareInput, ModelRecord, RecommendationResponse
from .analyzer import analyze_model

def recommend(models: list[ModelRecord], hardware: HardwareInput, *, context_length: int = 4096) -> RecommendationResponse:
    results = [analyze_model(model, hardware, context_length=context_length) for model in models]
    order = {"fits": 0, "partial_gpu_offload": 1, "not_recommended": 2}
    results.sort(key=lambda r: (order.get(r.status, 9), -r.score,
                                r.recommended_file.size_bytes if r.recommended_file and r.recommended_file.size_bytes else 10**30))
    return RecommendationResponse(
        hardware_summary={
            "available_ram_gib": hardware.memory.get("available_gib"),
            "gpu_devices": hardware.gpu.get("devices", []),
            "available_backends": hardware.acceleration.get("available_backends", []),
            "free_disk_gib": hardware.storage.get("available_gib"),
            "context_length": context_length,
        },
        results=results, total_models_evaluated=len(results),
    )
