# Catalogue and compatibility engine

This document is now a focused reference for the catalogue and compatibility subsystem. The complete backend API, runtime configuration, model download lifecycle and persistence instructions are documented in [`README.md`](README.md).

## Discovery

`GET /models/discover` searches Hugging Face repositories and inspects their metadata. Only repositories containing GGUF files are returned. Model properties that the Hub does not expose are left unknown and accompanied by metadata warnings; the backend does not invent parameter counts, context sizes or architecture values.

## Compatibility

`POST /models/recommendations` evaluates catalogue records against a supplied hardware profile or the current host. `GET /models/recommendations/discover` performs both operations in one request.

The outcomes are:

- `fits`: estimated requirements fit in system memory, or the selected file can be placed fully in reported free VRAM with the required host overhead.
- `partial_gpu_offload`: system memory appears sufficient, but free VRAM is insufficient for full GPU placement.
- `not_recommended`: available disk/system memory is insufficient or key size information is missing.

GGUF file size is a first-order proxy for weight memory. KV-cache and runtime overhead are estimates, not guarantees. Exact memory depends on model architecture, context length, cache data type, runtime settings and offload behavior.

## Model file lifecycle

Use the file selected from a catalogue record with `POST /models/download`. The endpoint returns a job ID; poll `GET /models/download/{job_id}` or subscribe to `/models/download/{job_id}/events` for progress. Downloads use a `.part` file, resume with HTTP Range when supported, verify the expected size and optional SHA-256, and are registered only after completion. See the main README for the full endpoint contract.
