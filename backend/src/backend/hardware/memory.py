"""System memory information collection."""
import psutil


_GIB = 1024 ** 3


def memory_data() -> dict:
    memory = psutil.virtual_memory()
    return {
        "total_gib": round(memory.total / _GIB, 2),
        "available_gib": round(memory.available / _GIB, 2),
        "used_gib": round(memory.used / _GIB, 2),
        "percent_used": memory.percent,
    }
