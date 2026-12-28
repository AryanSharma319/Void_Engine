"""Hardware discovery package."""
import platform


def system_info() -> dict:
    info = platform.uname()
    return {
        "os": info.system,
        "release": info.release,
        "version": info.version,
        "machine": info.machine,
        "architecture": platform.architecture(),
    }
