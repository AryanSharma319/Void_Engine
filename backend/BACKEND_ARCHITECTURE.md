# Void backend: how the pieces work

This backend is the application's **control plane**. It does not implement Transformer inference. It discovers model files, checks hardware, stores application state, starts `llama-server`, and forwards chat requests to it.

## Request path

```text
Tauri / React desktop app
        | HTTP + SSE (X-Void-Token)
        v
FastAPI (main.py)
        |-- hardware detector + compatibility engine
        |-- Hugging Face catalogue + model manager
        |-- SQLite persistence
        |-- runtime manager
                 | subprocess + localhost HTTP
                 v
          llama-server
                 |
                 v
             GGUF file
```

The frontend must call the backend, not `llama-server` directly. This keeps runtime-specific details out of the UI and leaves room for another runtime adapter later.

## Important directories

| Location | Responsibility |
|---|---|
| `main.py` | Creates FastAPI, configures services, starts/stops background resources, registers routes and applies local-session security. |
| `src/backend/hardware/` | Detects CPU, RAM, storage, GPU telemetry and acceleration backends. |
| `src/backend/compatibility_engine/` | Defines catalogue schemas, queries Hugging Face, estimates memory and ranks model files. |
| `src/backend/runtime/llama_cpp.py` | Builds the `llama-server` command, supervises its process, checks health and streams its OpenAI-compatible response. |
| `src/backend/runtime/manager.py` | Exposes a small runtime-management surface and serializes generation for the v1 single-runtime design. |
| `src/backend/routes/` | HTTP request/response handling. Routes call services; they should not implement model inference themselves. |
| `src/backend/database.py` | SQLite access for conversations, messages, installed models and settings. |
| `tests/` | Unit and API tests, including a fake local server for runtime lifecycle tests. |

## Model lifecycle

1. `GET /models/discover` asks the Hugging Face Hub for repositories containing GGUF files.
2. `GET /models/catalogue/{publisher}/{repo}` returns details and candidate files.
3. `POST /models/recommendations` or `/models/recommendations/discover` compares file sizes and context requirements with detected hardware.
4. `POST /models/download` re-checks the repository/file metadata and licence, then starts a background transfer.
5. The downloader streams into a `.part` file, reports byte progress, resumes with HTTP Range when supported, checks size and SHA-256 when available, and checks the GGUF magic header.
6. Only after validation does it atomically move the file and write the installed-model record to SQLite.
7. `POST /runtime/start` receives the installed `model_id`; the runtime manager configures and launches `llama-server` against that path.
8. `POST /runtime/stop` stops the server; `DELETE /models/{model_id}` removes the model file and registry entry after the runtime is stopped.

A download job lives in memory while the backend is running. Its partial `.part` file remains on disk after cancellation or interruption; starting the same download again resumes when the remote server honors Range requests.

## Chat lifecycle

1. The chat route checks the conversation and persists the new user message.
2. It loads the conversation history and adds the system prompt.
3. It trims older turns to fit a conservative context budget. Token counting here is approximate; llama.cpp remains authoritative.
4. `RuntimeManager` forwards the messages to the active adapter.
5. `LlamaCppAdapter` sends an OpenAI-compatible streaming request to `llama-server` and yields text chunks.
6. FastAPI sends each chunk to the desktop client as an SSE `token` event.
7. On completion, the assistant response is persisted and a `done` event is sent. On Stop, the active request is cancelled and any generated partial text is saved.

## Persistence

SQLite stores:

- `conversations`: conversation identity, title and timestamps.
- `messages`: ordered system/user/assistant messages.
- `installed_models`: local file path, source, size, checksum and available metadata.
- `settings`: JSON values for selected model and runtime/generation preferences.

The default database path is the backend's `chat_history.db`, preserving the earlier prototype database. The database file itself is not included in the source ZIP.

## Local security and privacy

- The backend should be launched on `127.0.0.1` only.
- `GET /session` returns a per-launch token. Other API calls require `X-Void-Token`.
- CORS is restricted to the Tauri development/production origins by default.
- Chat history and prompts are stored locally. The diagnostics export omits chat history, prompts and runtime logs.
- Network access is used for Hugging Face discovery and model downloads. Inference after download is local.

## Deliberate v1 boundaries

- One active `llama.cpp` runtime and one active generation.
- GGUF models only.
- NVIDIA GPU telemetry; AMD/Intel GPU telemetry is not implemented yet.
- Compatibility values are estimates, not guarantees.
- A download can resume only when the Hub/CDN supports HTTP Range requests.
- Desktop UI, Tauri sidecar packaging, installers, release automation and full offline end-to-end testing are separate phases.
