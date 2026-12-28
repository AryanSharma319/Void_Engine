from backend.compatibility_engine.schemas import ModelFile, ModelRecord, HardwareInput
from backend.compatibility_engine.analyzer import analyze_model
from backend.compatibility_engine.recommender import recommend

def model(repo="publisher/test-model", size=2 * 1024**3):
    return ModelRecord(
        id=repo, name=repo.split("/")[-1], publisher="publisher",
        files=[ModelFile(filename="model-Q4_K_M.gguf", size_bytes=size,
                         download_url="https://huggingface.co/example/model.gguf",
                         quantization="Q4_K_M")],
        source_url=f"https://huggingface.co/{repo}",
    )

def hardware(ram=16, vram=0, disk=100, backend="unavailable"):
    devices = []
    if vram:
        devices = [{"name": "Test GPU", "memory_total_gib": vram,
                    "memory_free_gib": vram, "memory_used_gib": 0}]
    return HardwareInput(
        cpu={"name": "Test CPU", "logical_cores": 8},
        memory={"available_gib": ram, "total_gib": ram},
        gpu={"devices": devices},
        storage={"available_gib": disk},
        acceleration={"backends": {"cuda": {"status": backend},
                                   "vulkan": {"status": "unavailable"}}},
    )

def test_model_fits_system_ram():
    result = analyze_model(model(), hardware(ram=16))
    assert result.status == "fits"
    assert result.recommended_file.filename.endswith(".gguf")
    assert result.estimated_total_ram_gib > result.estimated_weight_memory_gib

def test_model_rejected_when_ram_and_vram_insufficient():
    result = analyze_model(model(size=12 * 1024**3), hardware(ram=4))
    assert result.status == "not_recommended"

def test_partial_gpu_offload_classification():
    result = analyze_model(model(size=8 * 1024**3),
                           hardware(ram=24, vram=4, backend="available"))
    assert result.status == "partial_gpu_offload"

def test_full_gpu_fit_classification():
    result = analyze_model(model(size=2 * 1024**3),
                           hardware(ram=16, vram=12, backend="available"))
    assert result.status == "fits"

def test_recommender_orders_fitting_before_rejected():
    good = model("publisher/small", 2 * 1024**3)
    bad = model("publisher/large", 30 * 1024**3)
    result = recommend([bad, good], hardware(ram=16))
    assert result.results[0].model_id == good.id
    assert result.total_models_evaluated == 2


def test_full_gpu_fit_does_not_require_all_weights_in_system_ram():
    result = analyze_model(model(size=6 * 1024**3),
                           hardware(ram=4, vram=12, backend="available"))
    assert result.status == "fits"
    assert any("fully GPU" in reason or "fit in reported free VRAM" in reason
               for reason in result.reasons)



def test_draft_only_model_is_not_recommended_as_standalone():
    draft = ModelRecord(
        id="publisher/dflash-model",
        name="dflash-model",
        publisher="publisher",
        files=[
            ModelFile(
                filename="dflash-model-Q4_K_M.gguf",
                size_bytes=230 * 1024**2,
                download_url="https://huggingface.co/example/dflash.gguf",
                quantization="Q4_K_M",
                model_role="draft",
            )
        ],
        source_url="https://huggingface.co/publisher/dflash-model",
    )
    result = analyze_model(draft, hardware(ram=16, vram=8, backend="available"))
    assert result.status == "not_recommended"
    assert result.recommended_file is None
    assert "draft files" in result.reasons[0]
