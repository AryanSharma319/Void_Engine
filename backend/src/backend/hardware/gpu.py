from __future__ import annotations

import csv
import shutil
import subprocess
from typing import Any


_BYTES_PER_GIB = 1024 ** 3


def _decode(value: Any) -> str | None:
    """Convert NVML's bytes/string values into normal Python strings."""
    if value is None:
        return None
    if isinstance(value, bytes):
        return value.decode("utf-8", errors="replace").strip()
    return str(value).strip()


def _nvml_gpu_data() -> dict:
    """Query NVIDIA devices using NVML. Always shuts NVML down after use."""
    try:
        import pynvml
    except ImportError:
        return {
            "status": "unavailable",
            "provider": None,
            "reason": "NVML Python binding is not installed",
            "devices": [],
        }

    initialized = False
    try:
        pynvml.nvmlInit()
        initialized = True
        devices = []

        count = pynvml.nvmlDeviceGetCount()
        for index in range(count):
            handle = pynvml.nvmlDeviceGetHandleByIndex(index)
            name = _decode(pynvml.nvmlDeviceGetName(handle))
            memory = pynvml.nvmlDeviceGetMemoryInfo(handle)

            try:
                driver_version = _decode(pynvml.nvmlSystemGetDriverVersion())
            except Exception:
                driver_version = None

            try:
                uuid = _decode(pynvml.nvmlDeviceGetUUID(handle))
            except Exception:
                uuid = None

            try:
                pci = pynvml.nvmlDeviceGetPciInfo(handle)
                pci_bus_id = _decode(getattr(pci, "busId", None))
            except Exception:
                pci_bus_id = None

            devices.append({
                "index": index,
                "vendor": "NVIDIA",
                "name": name,
                "uuid": uuid,
                "pci_bus_id": pci_bus_id,
                "driver_version": driver_version,
                "memory_total_gib": round(memory.total / _BYTES_PER_GIB, 2),
                "memory_used_gib": round(memory.used / _BYTES_PER_GIB, 2),
                "memory_free_gib": round(memory.free / _BYTES_PER_GIB, 2),
            })

        return {
            "status": "available" if devices else "no_devices",
            "provider": "NVML",
            "reason": None if devices else "NVML is available but reports no NVIDIA GPUs",
            "devices": devices,
        }

    except Exception as exc:
        return {
            "status": "error",
            "provider": "NVML",
            "reason": f"NVML query failed: {type(exc).__name__}: {exc}",
            "devices": [],
        }
    finally:
        if initialized:
            try:
                pynvml.nvmlShutdown()
            except Exception:
                pass


def _nvidia_smi_gpu_data() -> dict:
    """Fallback NVIDIA query when NVML's Python binding is unavailable."""
    executable = shutil.which("nvidia-smi")
    if not executable:
        return {
            "status": "unavailable",
            "provider": None,
            "reason": "nvidia-smi was not found on PATH",
            "devices": [],
        }

    query = (
        "index,name,uuid,pci.bus_id,memory.total,memory.used,"
        "memory.free,driver_version"
    )
    try:
        result = subprocess.run(
            [executable, f"--query-gpu={query}", "--format=csv,noheader,nounits"],
            capture_output=True,
            text=True,
            timeout=5,
            check=True,
        )

        devices = []
        for row in csv.reader(result.stdout.splitlines(), skipinitialspace=True):
            if len(row) < 8:
                continue
            try:
                total = float(row[4])
                used = float(row[5])
                free = float(row[6])
                index = int(row[0])
            except ValueError:
                continue

            devices.append({
                "index": index,
                "vendor": "NVIDIA",
                "name": row[1].strip(),
                "uuid": row[2].strip() or None,
                "pci_bus_id": row[3].strip() or None,
                "driver_version": row[7].strip() or None,
                # nvidia-smi reports these memory values in MiB.
                "memory_total_gib": round(total / 1024, 2),
                "memory_used_gib": round(used / 1024, 2),
                "memory_free_gib": round(free / 1024, 2),
            })

        return {
            "status": "available" if devices else "no_devices",
            "provider": "nvidia-smi",
            "reason": None if devices else "nvidia-smi reports no NVIDIA GPUs",
            "devices": devices,
        }

    except subprocess.TimeoutExpired:
        reason = "nvidia-smi timed out"
    except subprocess.CalledProcessError as exc:
        reason = (exc.stderr or "nvidia-smi returned an error").strip()
    except Exception as exc:
        reason = f"{type(exc).__name__}: {exc}"

    return {
        "status": "error",
        "provider": "nvidia-smi",
        "reason": reason,
        "devices": [],
    }


def gpu_data() -> dict:
    """
    Return a normalized GPU report.

    Current implementation provides NVIDIA telemetry. An unavailable NVIDIA
    provider does NOT prove that the machine has no GPU: AMD/Intel discovery
    needs additional platform-specific providers.
    """
    report = _nvml_gpu_data()

    # If NVML is missing or fails, try the command-line provider.
    if report["status"] in {"unavailable", "error"}:
        fallback = _nvidia_smi_gpu_data()
        if fallback["status"] in {"available", "no_devices"}:
            return fallback
        if report["status"] == "unavailable":
            report["reason"] = (
                "NVIDIA telemetry unavailable (NVML and nvidia-smi unavailable). "
                "AMD/Intel GPU discovery is not implemented by this provider."
            )
        else:
            report["fallback_reason"] = fallback["reason"]

    return report