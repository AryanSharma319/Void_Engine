# Backend completion status

This release completes the first backend MVP scope for the Void project. It does not claim that the entire desktop product is finished.

## Implemented

- Runtime adapter for `llama.cpp`: validated launch configuration, dynamic port, readiness polling, health/status, process cleanup, log capture, streaming and generation cancellation.
- Hardware detection: CPU, RAM, storage, NVIDIA telemetry where available, runtime accelerator-device query via the configured llama.cpp binary, and resource monitoring endpoints. If the runtime probe cannot be completed, GPU backend availability is reported as unknown rather than guessed.
- Catalogue and compatibility: Hugging Face GGUF discovery, model/file metadata, quantization hints, memory estimates, explainable fit classifications and recommendation ranking.
- Model lifecycle: repository/file revalidation, licence acknowledgement, disk-space check, resumable `.part` downloads when HTTP Range is supported, progress SSE, size/SHA-256/GGUF-header validation, atomic move, installed registry, local import, source revision refresh, stale partial cleanup and uninstall.
- Application services: SQLite persistence, conversation CRUD/history, system prompt, approximate context trimming, streamed and non-streamed chat, stop/cancel, settings, diagnostics and OpenAPI.
- Local security: loopback-only request checks, per-launch API token and restricted CORS origins.
- Quality baseline: API/service tests, fake-runtime lifecycle test, Ruff configuration and GitHub Actions workflow. Monitoring collection runs in worker threads so synchronous telemetry calls do not block the FastAPI event loop.

## Remaining product/integration work

- A hand-curated/featured repository list has not been seeded; discovery currently searches Hugging Face directly.
- Live Hugging Face discovery/download has not been exercised in this environment. Download behavior is covered with a mocked HTTP response.
- The real user's `llama-server` binary and GGUF model were not available for a live end-to-end run. Runtime lifecycle is tested against a local fake server.
- AMD/Intel GPU telemetry is not implemented; NVIDIA NVML/`nvidia-smi` is supported.
- Context trimming uses a conservative character-to-token approximation; it is not a tokenizer.
- Tauri/React UI, desktop sidecar orchestration, installer packaging, release automation and full offline end-to-end testing are outside the backend deliverable.

## Validation performed

- `24` automated tests passed.
- Python compilation passed.
- FastAPI OpenAPI generation exposed `38` routes.
- Session-protected hardware API returned HTTP 200 with the session token.

The current environment could not reach PyPI to regenerate the previously stale lockfile. The old lockfile was intentionally not shipped because it did not contain all declared dependencies. Run `uv sync` in a network-enabled checkout to generate a correct `uv.lock`, then commit it.


## Release hygiene and state correctness

- Active model selection is committed to application state and settings only after runtime startup succeeds.
- Python virtual environments, bytecode caches, local SQLite databases, model files, logs and partial downloads are excluded from the source archive.
- Pydantic is declared as a direct dependency because application modules import it directly.
- `uv.lock` is retained and should be checked with `uv lock --check` after dependency changes in a network-enabled development environment.
