"""Disk capacity information for the filesystem containing the app."""
from __future__ import annotations

import os
import psutil


_GIB = 1024 ** 3


def available_storage(path: str | None = None) -> dict:
    # The current working directory is portable across Windows, Linux and macOS.
    target = path or os.getcwd()
    usage = psutil.disk_usage(target)
    return {
        "path": os.path.abspath(target),
        "total_gib": round(usage.total / _GIB, 2),
        "used_gib": round(usage.used / _GIB, 2),
        "available_gib": round(usage.free / _GIB, 2),
        "percent_used": usage.percent,
    }
