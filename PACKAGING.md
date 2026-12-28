# Void Engine desktop packaging

Void Engine is packaged as a dedicated Electron desktop application. The existing React/Vite frontend, FastAPI backend and llama.cpp inference runtime are retained.

## Windows installer

GitHub Actions builds a Windows x64 NSIS installer named similar to `Void Engine Setup 0.1.0.exe`. It includes the frontend, packaged FastAPI backend and CPU-only llama.cpp server. GGUF model weights are downloaded after installation and stored in the user's application-data directory.

## Build

The workflow `.github/workflows/desktop-build.yml` builds on native Windows and Ubuntu runners. It compiles llama.cpp, packages FastAPI with PyInstaller, builds the React frontend and packages Electron with electron-builder.

Open GitHub Actions and run **Void Engine desktop installers**. Download the `void-engine-windows-installers` artifact from the successful Windows job. Extract the artifact ZIP to obtain the installer executable.

## Notes

- The first release uses CPU-only llama.cpp. CUDA acceleration is not bundled.
- Model weights are not included in the installer.
- The API binds to loopback only.
- User database, downloaded models and runtime logs are stored under Electron's per-user application data directory.
- These artifacts are not signed with a Windows code-signing certificate. Windows SmartScreen may show an unknown-publisher warning.
