# Void Engine desktop packaging

Void Engine is packaged as a dedicated Electron desktop application. The existing React/Vite frontend, FastAPI backend and llama.cpp inference runtime are retained.

## Installers

GitHub Actions builds:
- Windows x64: NSIS setup executable (.exe)
- Linux x64: Debian package (.deb) and AppImage

The first inference runtime is CPU-only. CUDA acceleration is not included in these installers. GGUF model weights are downloaded or imported after installation and stored in the user's application-data directory.

## Build pipeline

The workflow \`.github/workflows/desktop-build.yml\` builds native artifacts on Windows and Ubuntu runners. It compiles llama.cpp, packages FastAPI with PyInstaller, builds the React frontend and packages Electron with electron-builder.

Run it from GitHub Actions using **Void Engine desktop installers → Run workflow**. The generated files are available as workflow artifacts for 30 days.

## Local development

1. Install Node.js 22, Python 3.12+, CMake and Ninja.
2. Build the backend executable with PyInstaller from \`backend/\`.
3. Build llama.cpp and place its \`llama-server\` executable under \`runtime/llama.cpp/build/bin/\`.
4. Run \`npm ci\` and \`npm run desktop:dev\` from \`app/\`.

The desktop application stores its database, models and logs in Electron's per-user application data directory. It binds the local API to loopback only.
