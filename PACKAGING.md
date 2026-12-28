# Void Engine desktop packaging

The repository contains a Tauri v2 desktop shell, a PyInstaller backend entry point, platform-specific binary staging conventions and a GitHub Actions release workflow.

## First release targets

| Platform | Installer | Bundled inference runtime |
|---|---|---|
| Windows x64 | NSIS setup `.exe` | llama.cpp CPU build |
| Linux x64 | `.deb` and `.AppImage` | llama.cpp CPU build |

Builds run on native Windows and Linux runners. They do not cross-compile Windows binaries on Linux.

The initial pipeline deliberately ships a CPU llama.cpp runtime. NVIDIA hardware detection remains available, but a CPU-only llama.cpp executable does not enable CUDA inference. CUDA-enabled runtime builds should be added as separately tested variants.

GGUF weights are not bundled. They are downloaded/imported after installation and stored in the OS application-data directory. The SQLite database, models and runtime logs are kept outside the installation directory so app updates do not delete user data.

## Architecture

- `app/src-tauri/`: Tauri desktop shell and sidecar configuration.
- `backend/void_backend.py`: PyInstaller backend entry point.
- `runtime/llama.cpp`: llama.cpp source submodule.
- `.github/workflows/desktop-release.yml`: native Windows/Linux builds and GitHub Release publishing.

The desktop shell starts FastAPI on `127.0.0.1:8000`, matching the current frontend API default. It supplies the database, model directory, runtime binary and log paths. It also terminates the backend process group when the desktop app exits. The frontend retries the local session endpoint briefly while the sidecar is starting.

## Local Ubuntu build

Install Tauri's Linux prerequisites:

```bash
sudo apt update
sudo apt install -y libwebkit2gtk-4.1-dev build-essential curl wget file \
  libxdo-dev libssl-dev libayatana-appindicator3-dev librsvg2-dev \
  cmake ninja-build patchelf
```

Install Node.js 22, Rust stable and Python 3.12. Then run from the repository root:

```bash
git submodule update --init --recursive
cmake -S runtime/llama.cpp -B runtime/llama.cpp/build -G Ninja -DCMAKE_BUILD_TYPE=Release -DBUILD_SHARED_LIBS=OFF -DGGML_NATIVE=OFF -DGGML_CUDA=OFF -DGGML_VULKAN=OFF -DLLAMA_CURL=OFF -DLLAMA_BUILD_TESTS=OFF -DLLAMA_BUILD_EXAMPLES=OFF
cmake --build runtime/llama.cpp/build --target llama-server --parallel 2

cd backend
python -m pip install . pyinstaller pytest
python -m pytest -q
pyinstaller --noconfirm --clean --onefile --name void-backend --paths . --paths src --collect-all uvicorn --collect-all gguf --collect-all pynvml --collect-submodules backend --hidden-import cpuinfo --hidden-import main --distpath dist --workpath build/pyinstaller --specpath build/pyinstaller void_backend.py
cd ..

TARGET="$(rustc -vV | sed -n 's/^host: //p')"
mkdir -p app/src-tauri/binaries app/src-tauri/resources/runtime
cp backend/dist/void-backend "app/src-tauri/binaries/void-backend-$TARGET"
cp -a runtime/llama.cpp/build/bin/. app/src-tauri/resources/runtime/
chmod +x "app/src-tauri/binaries/void-backend-$TARGET" app/src-tauri/resources/runtime/llama-server

cd app
npm ci
npx --yes @tauri-apps/cli@^2 icon public/void-icon.png --output src-tauri/icons
npm run desktop:build -- --bundles deb,appimage
```

The generated Linux installers are under `app/src-tauri/target/release/bundle/`.

## Local Windows build

Use Windows x64 with Visual Studio C++ Build Tools, CMake, Ninja, Node.js 22, Rust stable and Python 3.12. Open an **x64 Native Tools PowerShell** (so `cl.exe` is available), then run from the repository root:

```powershell
git submodule update --init --recursive
cmake -S runtime/llama.cpp -B runtime/llama.cpp/build -G Ninja -DCMAKE_BUILD_TYPE=Release -DBUILD_SHARED_LIBS=OFF -DGGML_NATIVE=OFF -DGGML_CUDA=OFF -DGGML_VULKAN=OFF -DLLAMA_CURL=OFF -DLLAMA_BUILD_TESTS=OFF -DLLAMA_BUILD_EXAMPLES=OFF
cmake --build runtime/llama.cpp/build --target llama-server --parallel 2

Push-Location backend
python -m pip install . pyinstaller pytest
python -m pytest -q
pyinstaller --noconfirm --clean --onefile --name void-backend --paths . --paths src --collect-all uvicorn --collect-all gguf --collect-all pynvml --collect-submodules backend --hidden-import cpuinfo --hidden-import main --distpath dist --workpath build/pyinstaller --specpath build/pyinstaller void_backend.py
Pop-Location

$target = (rustc -vV | Select-String '^host:').ToString().Split(' ')[1]
New-Item -ItemType Directory -Force app/src-tauri/binaries | Out-Null
New-Item -ItemType Directory -Force app/src-tauri/resources/runtime | Out-Null
Copy-Item backend/dist/void-backend.exe "app/src-tauri/binaries/void-backend-$target.exe"
Copy-Item runtime/llama.cpp/build/bin/* app/src-tauri/resources/runtime/ -Recurse

Push-Location app
npm ci
npx --yes @tauri-apps/cli@^2 icon public/void-icon.png --output src-tauri/icons
npm run desktop:build -- --bundles nsis
Pop-Location
```

The Windows installer is under `app/src-tauri/target/release/bundle/nsis/`.

## Development mode

The Tauri shell does not start the packaged sidecar in debug mode. Run FastAPI in one terminal:

```bash
cd backend
uv sync
uv run uvicorn main:app --host 127.0.0.1 --port 8000
```

Then launch the desktop UI in another terminal:

```bash
cd app
npm ci
npm run desktop:dev
```

For inference, build llama.cpp and set `VOID_LLAMA_SERVER` to that local executable before starting FastAPI. The backend starts without loading a model; download/import a GGUF model in the UI before starting inference.

## GitHub Releases

The workflow runs on version tags and can also be started manually from the GitHub Actions tab. Pull requests also build both native installer targets for validation.

```bash
git tag v0.1.0
git push origin v0.1.0
```

A tagged build publishes the Windows installer, Linux DEB, Linux AppImage and `SHA256SUMS.txt`. A manual workflow run or pull request uploads build artifacts to the Actions run instead of publishing a Release.

## Release checks

1. Test installers on clean Windows and Ubuntu machines.
2. Verify first launch, API health, hardware detection, model download, runtime start/stop, streaming chat, restart and uninstall.
3. Test CPU-only and NVIDIA machines. This first pipeline uses CPU inference until a CUDA-enabled llama.cpp build is separately packaged.
4. Keep model weights out of the installer and preserve the application-data directory on updates.
5. Sign Windows installers before broad public distribution; unsigned installers can trigger SmartScreen warnings.
