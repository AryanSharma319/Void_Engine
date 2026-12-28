from __future__ import annotations

from collections.abc import Iterable, Mapping


_SUPPORTED_BACKENDS = ("cuda", "vulkan", "metal", "sycl", "opencl", "cpu")


def acceleration_data(
    runtime_capabilities: Mapping[str, bool | None] | Iterable[str] | None = None,
) -> dict:
    """
    Normalize capabilities reported by the actual inference runtime.

    Mapping values may be True (available), False (not available), or None
    (could not be determined). A sequence means those named backends were
    reported as available. None means GPU backend availability is unknown.
    """
    if runtime_capabilities is None:
        reported = None
    elif isinstance(runtime_capabilities, Mapping):
        reported = {
            str(name).lower(): (
                value if isinstance(value, bool) or value is None else bool(value)
            )
            for name, value in runtime_capabilities.items()
        }
    else:
        reported = {str(name).lower(): True for name in runtime_capabilities}

    backends = {}
    for backend in _SUPPORTED_BACKENDS:
        if backend == "cpu":
            state = "available"
        elif reported is None or reported.get(backend) is None:
            state = "unknown"
        else:
            state = "available" if reported.get(backend) else "unavailable"

        backends[backend] = {
            "status": state,
            "available": state == "available" if state != "unknown" else None,
        }

    available = [
        name for name, details in backends.items()
        if details["status"] == "available"
    ]
    return {
        "runtime_checked": reported is not None,
        "backends": backends,
        "available_backends": available,
        "default_fallback": "cpu",
        "note": (
            "GPU backend availability is based on llama.cpp's own device listing. "
            "GPU presence or driver installation alone does not prove that the "
            "active llama.cpp binary can use that backend."
        ),
    }
