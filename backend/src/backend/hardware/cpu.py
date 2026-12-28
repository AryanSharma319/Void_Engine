"""CPU information collection."""
from __future__ import annotations

import psutil
from cpuinfo import get_cpu_info


def cpu_data() -> dict:
    info = get_cpu_info()
    frequency = psutil.cpu_freq()

    return {
        "name": info.get("brand_raw") or info.get("brand"),
        "physical_cores": psutil.cpu_count(logical=False),
        "logical_cores": psutil.cpu_count(logical=True),
        "current_frequency_mhz": frequency.current if frequency else None,
        "max_frequency_mhz": frequency.max if frequency else None,
        "min_frequency_mhz": frequency.min if frequency else None,
    }
