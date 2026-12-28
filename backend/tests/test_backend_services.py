from __future__ import annotations

from fastapi.testclient import TestClient


def make_client(monkeypatch, tmp_path):
    monkeypatch.setenv("VOID_DATABASE_PATH", str(tmp_path / "void-test.db"))
    monkeypatch.setenv("MODEL_DOWNLOAD_DIR", str(tmp_path / "models"))
    from main import app
    return TestClient(app)


def auth(client):
    token = client.get("/session").json()["token"]
    return {"X-Void-Token": token}


def test_session_token_protects_api(monkeypatch, tmp_path):
    with make_client(monkeypatch, tmp_path) as client:
        assert client.get("/health").status_code == 200
        assert client.get("/hardware/").status_code == 401
        assert client.get("/hardware/", headers=auth(client)).status_code == 200


def test_conversation_crud_and_message_persistence(monkeypatch, tmp_path):
    with make_client(monkeypatch, tmp_path) as client:
        headers = auth(client)
        created = client.post("/conversations", headers=headers,
                              json={"user_id": 7, "title": "Test chat"})
        assert created.status_code == 200
        conversation_id = created.json()["id"]
        detail = client.get(f"/conversations/{conversation_id}?user_id=7", headers=headers)
        assert detail.status_code == 200
        renamed = client.patch(f"/conversations/{conversation_id}", headers=headers,
                               json={"user_id": 7, "title": "Renamed"})
        assert renamed.json()["title"] == "Renamed"
        deleted = client.delete(f"/conversations/{conversation_id}?user_id=7", headers=headers)
        assert deleted.json()["status"] == "deleted"
        assert client.get(f"/conversations/{conversation_id}?user_id=7", headers=headers).status_code == 404


def test_settings_are_persisted(monkeypatch, tmp_path):
    with make_client(monkeypatch, tmp_path) as client:
        headers = auth(client)
        saved = client.patch("/settings", headers=headers,
                             json={"context_size": 4096, "gpu_layers": 24, "temperature": 0.5})
        assert saved.status_code == 200
        assert saved.json()["settings"]["gpu_layers"] == 24
        assert client.get("/settings", headers=headers).json()["settings"]["temperature"] == 0.5


def test_import_and_uninstall_model(monkeypatch, tmp_path):
    model_file = tmp_path / "tiny.gguf"
    model_file.write_bytes(b"GGUF" + b"\0" * 64)
    with make_client(monkeypatch, tmp_path) as client:
        headers = auth(client)
        imported = client.post("/models/import", headers=headers, json={"path": str(model_file)})
        assert imported.status_code == 200
        model_id = imported.json()["id"]
        assert client.get("/models/installed", headers=headers).json()["models"]
        removed = client.delete(f"/models/{model_id}", headers=headers)
        assert removed.status_code == 200
        assert not list((tmp_path / "models").rglob("*.gguf"))


def test_download_rejects_traversal(monkeypatch, tmp_path):
    with make_client(monkeypatch, tmp_path) as client:
        response = client.post("/models/download", headers=auth(client),
                               json={"repo_id": "owner/model", "filename": "../../bad.gguf"})
        assert response.status_code == 400


def test_capabilities_and_monitoring(monkeypatch, tmp_path):
    with make_client(monkeypatch, tmp_path) as client:
        headers = auth(client)
        assert client.get("/capabilities", headers=headers).json()["features"]["streaming_chat"]
        snapshot = client.get("/monitoring", headers=headers)
        assert snapshot.status_code == 200
        assert "memory" in snapshot.json()
        assert client.get("/diagnostics", headers=headers).status_code == 200


def test_chat_sse_saves_user_and_assistant_messages(monkeypatch, tmp_path):
    with make_client(monkeypatch, tmp_path) as client:
        headers = auth(client)
        manager = client.app.state.runtime_manager

        async def fake_chat_stream(messages, **kwargs):
            yield "Hello"
            yield " from Void"

        manager.chat_stream = fake_chat_stream
        response = client.post("/chat/stream", headers=headers,
                               json={"user_id": 3, "conv_id": -1, "content": "Hi"})
        assert response.status_code == 200
        assert '"content": "Hello"' in response.text
        assert '"type": "done"' in response.text
        conversations = client.get("/conversations?user_id=3", headers=headers).json()["conversations"]
        conversation_id = conversations[0]["id"]
        messages = client.get(f"/conversations/{conversation_id}?user_id=3", headers=headers).json()["messages"]
        assert [message["role"] for message in messages] == ["user", "assistant"]
        assert messages[-1]["content"] == "Hello from Void"


def test_cors_preflight_does_not_require_session_token(monkeypatch, tmp_path):
    with make_client(monkeypatch, tmp_path) as client:
        response = client.options("/chat/stream", headers={
            "Origin": "tauri://localhost",
            "Access-Control-Request-Method": "POST",
            "Access-Control-Request-Headers": "content-type,x-void-token",
        })
        assert response.status_code == 200


def test_download_job_streams_verifies_and_registers(monkeypatch, tmp_path):
    import asyncio
    from backend import database
    from backend.routes import models as model_routes

    monkeypatch.setenv("VOID_DATABASE_PATH", str(tmp_path / "download-test.db"))
    monkeypatch.setenv("MODEL_DOWNLOAD_DIR", str(tmp_path / "models"))
    database.create_database()
    body = b"GGUF-test-payload"

    class FakeResponse:
        status_code = 200
        headers = {"content-length": str(len(body))}
        def raise_for_status(self):
            return None
        async def __aenter__(self):
            return self
        async def __aexit__(self, *args):
            return None
        async def aiter_bytes(self, chunk_size):
            yield body[:5]
            yield body[5:]

    class FakeClient:
        def __init__(self, *args, **kwargs):
            pass
        async def __aenter__(self):
            return self
        async def __aexit__(self, *args):
            return None
        def stream(self, *args, **kwargs):
            return FakeResponse()

    monkeypatch.setattr(model_routes.httpx, "AsyncClient", FakeClient)
    digest = __import__("hashlib").sha256(body).hexdigest()
    payload = model_routes.DownloadRequest(repo_id="owner/model", filename="model.gguf",
                                           size_bytes=len(body), sha256=digest)
    destination = tmp_path / "models" / "owner--model" / "model.gguf"
    job = {"status": "queued", "downloaded_bytes": 0, "total_bytes": len(body)}
    asyncio.run(model_routes._download_job(job, payload, destination))
    assert job["status"] == "completed"
    assert destination.read_bytes() == body
    assert database.get_model("owner/model::model.gguf")["sha256"] == digest


def test_llama_cpp_runtime_start_stream_and_stop(tmp_path):
    import asyncio
    from backend.runtime import LlamaCppAdapter, LlamaCppConfig, RuntimeStatus

    fake_server = tmp_path / "fake-llama-server"
    fake_server.write_text('''#!/usr/bin/env python3
import json, sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
args = sys.argv
port = int(args[args.index("--port") + 1])
class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200); self.end_headers(); self.wfile.write(b"ok")
    def do_POST(self):
        size = int(self.headers.get("Content-Length", "0")); self.rfile.read(size)
        self.send_response(200); self.send_header("Content-Type", "text/event-stream")
        self.end_headers()
        self.wfile.write(b'data: {"choices":[{"delta":{"content":"hello"}}]}\\n\\n')
        self.wfile.write(b'data: [DONE]\\n\\n'); self.wfile.flush()
    def log_message(self, *args): pass
ThreadingHTTPServer(("127.0.0.1", port), Handler).serve_forever()
''')
    fake_server.chmod(0o755)
    model_file = tmp_path / "dummy.gguf"
    model_file.write_bytes(b"GGUF")

    async def exercise():
        adapter = LlamaCppAdapter(LlamaCppConfig(binary_path=fake_server, model_path=model_file,
            startup_timeout=5, health_poll_interval=0.05), log_path=tmp_path / "runtime.log")
        info = await adapter.start()
        assert info.status == RuntimeStatus.RUNNING
        output = "".join([part async for part in adapter.chat_stream([{"role": "user", "content": "hi"}])])
        assert output == "hello"
        await adapter.stop()
        assert adapter.info.status == RuntimeStatus.STOPPED
    asyncio.run(exercise())


def test_download_requires_acknowledgement_for_declared_license(monkeypatch, tmp_path):
    from backend.compatibility_engine.schemas import ModelFile, ModelRecord
    from backend.routes import models as model_routes

    class FakeCatalogue:
        async def get_model(self, repo_id):
            return ModelRecord(id=repo_id, name="Demo", publisher="owner", license="apache-2.0",
                source_url=f"https://huggingface.co/{repo_id}",
                files=[ModelFile(filename="demo.gguf", size_bytes=4,
                    sha256=None, download_url="https://huggingface.co/file", quantization="Q4_K_M")])

    monkeypatch.setattr(model_routes, "_catalogue", lambda request: FakeCatalogue())
    with make_client(monkeypatch, tmp_path) as client:
        response = client.post("/models/download", headers=auth(client),
            json={"repo_id": "owner/model", "filename": "demo.gguf"})
        assert response.status_code == 400
        assert response.json()["detail"]["license"] == "apache-2.0"


def test_context_budget_keeps_newest_messages():
    from backend.routes.chat import _fit_context
    messages = [
        {"role": "system", "content": "system"},
        {"role": "user", "content": "old " * 100},
        {"role": "assistant", "content": "old answer " * 100},
        {"role": "user", "content": "latest question"},
    ]
    fitted = _fit_context(messages, context_size=512, max_tokens=128)
    assert fitted[0]["role"] == "system"
    assert fitted[-1]["content"] == "latest question"
    assert len(fitted) < len(messages)


def test_chat_accepts_knowledge_guide_field_names(monkeypatch, tmp_path):
    with make_client(monkeypatch, tmp_path) as client:
        headers = auth(client)
        manager = client.app.state.runtime_manager

        async def fake_chat_stream(messages, **kwargs):
            yield "ok"

        manager.chat_stream = fake_chat_stream
        response = client.post("/chat/", headers=headers,
            json={"user_id": 11, "conversation_id": -1, "message": "hello"})
        assert response.status_code == 200
        assert response.json()["response"] == "ok"
        assert response.json()["conversation_id"] is not None


def test_refresh_detects_changed_huggingface_revision(monkeypatch, tmp_path):
    from datetime import datetime, timezone
    from backend import database
    from backend.compatibility_engine.schemas import ModelFile, ModelRecord
    from backend.routes import models as model_routes

    class FakeCatalogue:
        async def get_model(self, repo_id):
            return ModelRecord(id=repo_id, name="Demo", publisher="owner", revision="new-revision",
                source_url=f"https://huggingface.co/{repo_id}",
                files=[ModelFile(filename="demo.gguf", size_bytes=8, sha256="b" * 64,
                    download_url="https://huggingface.co/demo")])

    monkeypatch.setattr(model_routes, "_catalogue", lambda request: FakeCatalogue())
    with make_client(monkeypatch, tmp_path) as client:
        model_path = tmp_path / "models" / "demo.gguf"
        model_path.parent.mkdir(parents=True)
        model_path.write_bytes(b"GGUFdata")
        database.upsert_model({"id": "owner/model::demo.gguf", "name": "Demo", "publisher": "owner",
            "source_url": "https://huggingface.co/owner/model", "filename": "demo.gguf",
            "path": str(model_path), "size_bytes": 8, "sha256": "a" * 64,
            "architecture": None, "quantization": "Q4_K_M", "context_length": None,
            "license": None, "source_revision": "old-revision",
            "added_at": datetime.now(timezone.utc).isoformat()})
        response = client.post("/models/refresh", headers=auth(client))
        assert response.status_code == 200
        assert response.json()["results"][0]["status"] == "update_available"


def test_partial_download_cleanup_preserves_active_job(monkeypatch, tmp_path):
    with make_client(monkeypatch, tmp_path) as client:
        headers = auth(client)
        model_root = tmp_path / "models"
        active = model_root / "active.gguf.part"
        stale = model_root / "stale.gguf.part"
        model_root.mkdir(parents=True, exist_ok=True)
        active.write_bytes(b"partial")
        stale.write_bytes(b"partial")
        client.app.state.download_jobs = {"active": {"target": str(active)[:-5], "status": "downloading"}}
        response = client.post("/models/download/cleanup", headers=headers)
        assert response.json()["removed_count"] == 1
        assert active.exists()
        assert not stale.exists()


def test_runtime_acceleration_probe_parses_llama_device_list(monkeypatch, tmp_path):
    import subprocess
    from backend.runtime import LlamaCppAdapter, LlamaCppConfig

    binary = tmp_path / "llama-server"
    binary.write_text("#!/bin/sh\\nexit 0\\n")
    binary.chmod(0o755)
    model = tmp_path / "model.gguf"
    model.write_bytes(b"GGUF")
    adapter = LlamaCppAdapter(LlamaCppConfig(binary_path=binary, model_path=model))

    class Result:
        returncode = 0
        stdout = "Available devices:\\n CUDA0: NVIDIA GeForce RTX\\n CPU: system memory"
        stderr = ""

    monkeypatch.setattr(subprocess, "run", lambda *args, **kwargs: Result())
    result = adapter.detect_acceleration_backends()
    assert result["cuda"] is True
    assert result["vulkan"] is False


def test_runtime_acceleration_probe_returns_unknown_when_unsupported(monkeypatch, tmp_path):
    import subprocess
    from backend.runtime import LlamaCppAdapter, LlamaCppConfig

    binary = tmp_path / "llama-server"
    binary.write_text("#!/bin/sh\\nexit 0\\n")
    binary.chmod(0o755)
    model = tmp_path / "model.gguf"
    model.write_bytes(b"GGUF")
    adapter = LlamaCppAdapter(LlamaCppConfig(binary_path=binary, model_path=model))

    def fail(*args, **kwargs):
        raise subprocess.TimeoutExpired(cmd=args[0], timeout=10)

    monkeypatch.setattr(subprocess, "run", fail)
    assert all(value is None for value in adapter.detect_acceleration_backends().values())


def test_monitoring_snapshot_runs_in_worker_thread(monkeypatch, tmp_path):
    import threading
    from backend.routes import monitoring

    main_thread = threading.get_ident()
    observed = []

    def fake_snapshot():
        observed.append(threading.get_ident())
        return {"ok": True}

    monkeypatch.setattr(monitoring, "snapshot", fake_snapshot)
    with make_client(monkeypatch, tmp_path) as client:
        response = client.get("/monitoring", headers=auth(client))
        assert response.status_code == 200
        assert observed and observed[-1] != main_thread



def test_runtime_rejects_dflash_draft_as_standalone(monkeypatch, tmp_path):
    from backend.runtime import LlamaCppConfig

    binary = tmp_path / "llama-server"
    binary.write_text("#!/bin/sh\\nexit 0\\n")
    binary.chmod(0o755)
    draft = tmp_path / "dflash-Qwen-Q4_K_M.gguf"
    draft.write_bytes(b"GGUF" + b"\\0" * 32)

    config = LlamaCppConfig(binary_path=binary, model_path=draft)
    try:
        config.validate()
    except ValueError as exc:
        assert "speculative-decoding draft model" in str(exc)
    else:
        raise AssertionError("DFlash draft model must not be accepted as a standalone target")


def test_runtime_config_rejects_invalid_gguf_header(tmp_path):
    from backend.runtime import LlamaCppConfig

    binary = tmp_path / "llama-server"
    binary.write_text("#!/bin/sh\\nexit 0\\n")
    binary.chmod(0o755)
    invalid = tmp_path / "not-a-model.gguf"
    invalid.write_bytes(b"not GGUF")

    config = LlamaCppConfig(binary_path=binary, model_path=invalid)
    try:
        config.validate()
    except ValueError as exc:
        assert "valid GGUF header" in str(exc)
    else:
        raise AssertionError("Invalid GGUF header must be rejected")
