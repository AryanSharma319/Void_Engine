# Integration notes

## Structure
This backend follows the API-first layout from the supplied backend2 archive while retaining the original package layout:
`hardware/`, `compatibility_engine/`, `runtime/`, `routes/`, `database.py`, and `llm_client.py`.

## Restored unchanged from the original backend
All original hardware modules are byte-for-byte preserved:
- hardware/__init__.py
- hardware/acceleration.py
- hardware/cpu.py
- hardware/detector.py
- hardware/gpu.py
- hardware/memory.py
- hardware/schemas.py
- hardware/storage.py

The original `llm_client.py` and `test_llm.py` are also included.

## Extended rather than discarded
The API routes, runtime management, compatibility engine, database layer, and application entry point use the API-first implementation from backend2. The database keeps the original conversation helper functions as compatibility wrappers while adding model/settings persistence.

## Installation
The original `uv.lock` was not copied because it describes the old dependency set and would be stale against this backend's `pyproject.toml`. Run `uv sync` in this directory to resolve and create a matching lockfile.

## Runtime verification boundary
Source compilation and archive integrity can be checked locally. Actual GPU telemetry, Hugging Face transfers, and llama-server inference require the target machine, network, model, and llama-server binary.
