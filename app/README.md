# Void Engine — Frontend

A React + TypeScript desktop-oriented frontend for the supplied Void Engine FastAPI backend. It is runnable independently in a browser for development and structured to be embedded in a Tauri v2 shell later.

## Requirements
- Node.js 20.19+ (or a current supported LTS) and npm
- Existing Void Engine backend running on `http://127.0.0.1:8000`

## Run
```bash
npm install
npm run dev
```
Open `http://127.0.0.1:5173`. Set a different backend base URL under Settings if needed.

Production build:
```bash
npm run build
npm run preview
```

## Backend integration contract (inspected from backend 0.2.0)
- Public bootstrap: `GET /health`, `GET /session`; protected requests use `X-Void-Token`.
- System: `GET /hardware/`, `GET /capabilities`, `GET /diagnostics`, `GET /monitoring`, `GET /monitoring/events`.
- Models: `GET /models/discover`, `GET /models/catalogue/{repo_id}`, `GET /models/recommendations/discover`, `GET /models/installed`, `POST /models/download`, `GET /models/download/{job_id}/events`, `POST /models/download/{job_id}/cancel`, `POST /models/import`, `DELETE /models/{model_id}`.
- Runtime: `GET /runtime/status`, `POST /runtime/start`, `POST /runtime/stop`, `POST /runtime/cancel`.
- Chat: `POST /chat/stream`, `POST /chat/stop`; stream events are JSON in SSE `data:` records: `token`, `done`, `error`.
- Conversations: `GET/POST /conversations`, `GET/PATCH/DELETE /conversations/{id}`.
- Settings: `GET/PATCH /settings`.
- Diagnostics export: `GET /diagnostics/export`.

The frontend does not invent backend endpoints. It uses the actual schema field names from the supplied code, including `conv_id`, `content`, `temperature`, `top_p`, `max_tokens`, `context_size`, `threads`, and `gpu_layers`.

## Important backend limitations / integration notes
1. The backend's `GET /models/recommendations/discover` response is used to show compatibility classifications and reasons alongside discovered catalogue entries. The model explorer keeps the model catalogue authoritative; if recommendation lookup fails, compatibility is displayed as unavailable.
2. Import currently requires an absolute path that is readable by the backend process. A browser frontend cannot browse the user's local filesystem. This is a development limitation; Tauri's file dialog/plugin should provide a selected path once the desktop shell is added.
3. Download job state is held in backend memory and is lost when the backend restarts. The UI persists a local list of job IDs in browser localStorage, but cannot recover a job after backend restart.
4. The backend does not expose a setting to change model storage path. Settings explains this rather than pretending the control works.
5. The backend has no general model-detail endpoint beyond catalogue lookup; model cards use actual Hub metadata.
6. Runtime start is blocked in the UI while another model is running. Stop the current runtime before loading a different model.
7. The current backend only exposes temperature, top_p and max_tokens for generation; top_k, batch size and micro-batch size are not exposed by the supplied schemas and are therefore omitted.
8. Browser development origin `http://127.0.0.1:5173` is not in the backend's default CORS allowlist. Add it to `VOID_CORS_ORIGINS` when running the browser dev server, e.g. `VOID_CORS_ORIGINS=http://127.0.0.1:5173,http://localhost:1420,tauri://localhost,http://tauri.localhost,https://tauri.localhost`. Do not broaden CORS to arbitrary origins. The production Tauri origins are already listed in the backend.
9. `GET /monitoring/events` in the supplied `monitoring.py` yields a literal escaped `\n\n` sequence instead of actual SSE frame delimiters. The monitor page uses this endpoint as specified and will report a stream error until that backend formatting is corrected. This was not changed because the instruction was to preserve the backend.
10. The backend middleware requires a valid session token for `/monitoring/events`; the frontend uses fetch streaming rather than native EventSource because EventSource cannot set the required custom header.

## Test status
- Source-level API routes and Pydantic request/response schemas inspected.
- TypeScript production build: run `npm run build` after dependency installation.
- Live backend integration and runtime inference require the backend dependencies, llama-server binary and a local GGUF model; those cannot be verified from the source archive alone.

## Architecture
- `services/api.ts`: session bootstrap, authenticated JSON client, SSE chat parser.
- `pages/`: dashboard, explorer, installed models, downloads, chat, monitor, settings and diagnostics.
- `components/`: shared shell and UI primitives.
- `stores/ui.ts`: small Zustand store for toast and sidebar state.
- TanStack Query manages backend/server state; Zustand is limited to local UI state.
