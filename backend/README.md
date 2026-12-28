# Void Engine Backend

FastAPI control plane for the Void local-AI desktop application. The first release supports one active `llama.cpp` server and GGUF models. It discovers model files from Hugging Face, estimates compatibility, manages local model files, supervises inference, streams chat and stores conversations/settings in SQLite.

## 1. Requirements

- Python 3.12+
- `uv`
- A `llama-server` binary built for the host (CUDA/Vulkan build when available; CPU build otherwise)
- A GGUF model, or download/import one through the API

## 2. Install and run

From this `backend/` directory:

```bash
uv sync
uv run uvicorn main:app --host 127.0.0.1 --port 8000
```

The backend binds to loopback. Do not expose it on `0.0.0.0` or a public interface. Interactive API docs are at `/docs`.

The server starts without loading a model. Fetch `GET /session` first and send its token in the `X-Void-Token` header on every other API request. The token changes on each backend launch. Set `VOID_API_TOKEN` only when the desktop shell needs to provide a fixed launch token. `uv sync` creates/updates `uv.lock`; commit that generated lockfile in your repository to pin the resolved dependency versions.

## 3. Runtime configuration

| Variable | Default | Purpose |
|---|---|---|
| `VOID_LLAMA_SERVER` | `../runtime/llama.cpp/build/bin/llama-server` | Runtime executable |
| `VOID_MODEL_PATH` | `../models/gguf/gemma-4-12b/gemma-4-12B-it-Q4_0.gguf` | Fallback model path when no installed model is selected |
| `VOID_RUNTIME_HOST` | `127.0.0.1` | llama-server bind host |
| `VOID_RUNTIME_PORT` | `0` | `0` selects an available port |
| `VOID_CONTEXT_SIZE` | `4096` | Default context size |
| `VOID_THREADS` | auto | CPU thread count |
| `VOID_GPU_LAYERS` | `0` | Default GPU offload layer count |
| `VOID_STARTUP_TIMEOUT` | `180` | Runtime readiness timeout, seconds |
| `VOID_RUNTIME_LOG` | `backend/logs/llama-server.log` | Runtime log location |
| `MODEL_DOWNLOAD_DIR` | `backend/models` | Download/import model storage |
| `VOID_DATABASE_PATH` | `backend/chat_history.db` | SQLite database file |
| `HF_TOKEN` | unset | Optional Hugging Face token for gated/private repositories |
| `VOID_CORS_ORIGINS` | Tauri localhost origins | Comma-separated allowed desktop origins |

## 4. Main API

All routes below except `/`, `/health`, and `/session` require `X-Void-Token`.

### System and hardware

- `GET /health` — process health (no token)
- `GET /session` — current local API token (no token)
- `GET /hardware/` — hardware profile
- `GET /capabilities` — runtime and backend feature capabilities
- `GET /monitoring` — CPU/RAM/GPU snapshot
- `GET /monitoring/events` — resource snapshots over SSE
- `GET /diagnostics` — diagnostic summary
- `GET /diagnostics/export` — ZIP containing diagnostics metadata; no chat history or prompts

### Catalogue, recommendations and models

- `GET /models/discover?search=llama&limit=10` — discover Hugging Face GGUF repositories
- `GET /models/catalogue/{publisher}/{repo}` — inspect one repository
- `POST /models/recommendations` — rank supplied catalogue records against supplied/current hardware
- `GET /models/recommendations/discover?search=llama&limit=10&context_length=4096` — discover and rank in one call
- `POST /models/download` — start a background download; returns a `job_id`
- `GET /models/download/{job_id}` — download status and byte counts
- `GET /models/download/{job_id}/events` — progress updates over SSE
- `POST /models/download/{job_id}/cancel` — cancel; partial file is kept for a future Range resume
- `GET /models/installed` — installed model registry
- `POST /models/refresh` — check whether installed Hugging Face files have changed or become unavailable
- `POST /models/download/cleanup` — remove abandoned partial downloads while preserving active jobs
- `POST /models/import` — import an existing local `.gguf` file
- `DELETE /models/{model_id}` — uninstall a registered model and its file

Example download request:

```json
{
  "repo_id": "publisher/model-GGUF",
  "filename": "model-Q4_K_M.gguf",
  "license_accepted": true
}
```

The backend re-checks the repository and selected filename against Hugging Face before starting. It takes size, SHA-256, licence and model metadata from that response rather than trusting client-supplied values. If a licence is declared, the user must review it and explicitly set `license_accepted: true`. Downloads are stored under a repository-specific directory, use a `.part` file, resume when the server supports HTTP Range, verify the expected size/checksum when supplied, and enter the SQLite registry only after completion.

### Runtime

- `POST /runtime/start` — start the configured fallback model, or pass `{"model_id":"publisher/repo::model.gguf","context_size":4096,"gpu_layers":20}` to select an installed model
- `GET /runtime/status` — process, health and active model status
- `POST /runtime/stop` — stop the runtime and cancel active generation
- `POST /runtime/cancel` — cancel only the active generation

The runtime accepts one generation at a time in v1. Runtime settings can be persisted with `PATCH /settings`; selected model/context/thread/GPU-layer values are used on the next start.

### Chat and conversations

- `POST /chat/stream` — SSE streaming chat; request body accepts `user_id`, `conv_id` or `conversation_id` (`-1` creates a conversation), `content` or `message`, optional `model_id`, `system_prompt`, `max_tokens`, `temperature`, and `top_p`
- `POST /chat/` — non-streaming JSON chat for simple clients
- `POST /chat/stop` — cancel current generation
- `GET /conversations` / `POST /conversations` — list/create
- `GET /conversations/{id}` — conversation and message history
- `PATCH /conversations/{id}` — rename
- `DELETE /conversations/{id}` — delete conversation and messages
- `GET /chat/users/{user_id}/conversations` — compatibility endpoint

SSE events use JSON in the `data:` field. `type` is `token`, `done`, or `error`. The backend stores the user message before generation and stores the assistant message after a successful completed response.

### Settings

- `GET /settings` — persisted settings
- `PATCH /settings` — update model/runtime/generation preferences

## 5. SQLite data

The SQLite database stores conversations, messages, installed model records and settings. Existing `chat_history.db` conversation tables are upgraded in place; the default path remains `backend/chat_history.db` so the first prototype's chat data is not abandoned. Use `VOID_DATABASE_PATH` to select another database file.

## 6. Tests

```bash
uv run pytest -q
uv run ruff check .
```

The test suite covers compatibility classification, API session protection, conversation/settings persistence, model import/uninstall, mocked download verification/registration, source-revision checks, partial cleanup, context trimming, monitoring/diagnostics and a fake-server runtime lifecycle. Live Hugging Face transfers and a real llama-server startup still require a network connection, an actual model and a platform-built runtime binary. See `BACKEND_STATUS.md` for the precise completion boundary.

## 7. Important limitations in this first backend release

- The catalogue searches Hugging Face directly, with a 10-minute in-memory cache, bounded metadata concurrency and retry/backoff for rate limits. An editorially curated featured-model list has not been seeded yet.
- Compatibility and memory numbers are estimates, not performance guarantees.
- The initial GPU telemetry provider detects NVIDIA GPUs; AMD/Intel telemetry needs platform-specific providers.
- GGUF import metadata is read through the `gguf` package. NVIDIA telemetry uses NVML bindings when available and falls back to `nvidia-smi`.
- The download manager supports resume when the Hub/CDN honors HTTP Range requests; it cannot force resume on a server that does not.
- Only one llama.cpp runtime and one active generation are supported at a time. Speculative-decoding draft files (including DFlash) are identified and rejected as standalone models; paired draft/target execution is not implemented.
- Authentication is a per-launch local token intended for the desktop app/loopback boundary, not a replacement for remote-user authentication. Keep the server on loopback.
- Tauri/React frontend, sidecar packaging, installer builds and release automation are separate project phases and are not part of this backend directory.
