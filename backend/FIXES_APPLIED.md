# Void Engine backend fixes

## What changed

- Rebuilt `compatibility_engine/catalogue/huggingface.py` to remove a malformed
  indentation/syntax fragment and add bounded retries, `Retry-After` handling,
  a 10-minute in-memory catalogue/model cache, and a maximum of three concurrent
  metadata lookups.
- Kept discovery requests to 10 repositories per call, including the combined
  recommendations/discovery endpoint.
- Added a `model_role` field to catalogue file metadata (`target` or `draft`).
  DFlash/draft GGUF files are no longer treated as standalone inference models.
- Prevented draft-only repositories from receiving a positive compatibility
  recommendation; prevented draft files from being downloaded/imported as
  standalone models in the current release.
- Added runtime-side validation for executable llama-server, GGUF extension,
  GGUF magic header, and DFlash/draft filename detection. This gives a useful
  error before spawning llama-server instead of waiting for a context failure.
- Corrected the acceleration backend output/token matching in the runtime probe.
- Clarified the external llama.cpp binary path in `main.py`. The expected default
  remains `../runtime/llama.cpp/build/bin/llama-server`, and `VOID_LLAMA_SERVER`
  can override it.

## Runtime directory

The separate project-level `runtime/` directory was not included in the upload,
so its llama.cpp source/build files were not modified or repackaged. The backend
continues to use the existing binary at:

`<project-root>/runtime/llama.cpp/build/bin/llama-server`

Do not replace or delete your existing `runtime/` directory when applying this
backend update.

## Hugging Face token

Optional read token:

```bash
export HF_TOKEN="hf_your_read_token"
```

Set it in the same terminal/session used to start FastAPI. Never put it in the
React frontend or commit it to Git.

## Validation

Python syntax compilation passed for all changed Python modules. The backend
suite passed 26 tests when the local-child-process runtime integration test was
excluded. That one test could not establish its loopback test server in this
execution environment, so a real `llama-server` startup has not been certified
here. Run the full test suite on your Ubuntu machine:

```bash
uv run pytest -q
```
