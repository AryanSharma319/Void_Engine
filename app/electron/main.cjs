const { app, BrowserWindow } = require('electron');
const { spawn } = require('node:child_process');
const path = require('node:path');
const http = require('node:http');
const fs = require('node:fs');

let backend;
let frontendServer;
let mainWindow;
const isDev = !app.isPackaged;
const FRONTEND_PORT = 4173;
const BACKEND_PORT = 8000;

function waitForBackend(url, timeoutMs = 90000) {
  const started = Date.now();
  return new Promise((resolve, reject) => {
    const check = () => {
      http.get(url, (res) => {
        res.resume();
        if (res.statusCode === 200) return resolve();
        retry();
      }).on('error', retry);
    };
    const retry = () => {
      if (Date.now() - started > timeoutMs) return reject(new Error('Void Engine backend did not start in time.'));
      setTimeout(check, 500);
    };
    check();
  });
}

function startFrontend() {
  const root = path.join(__dirname, '..', 'dist');
  const mime = { '.html':'text/html', '.js':'text/javascript', '.css':'text/css', '.svg':'image/svg+xml', '.png':'image/png', '.ico':'image/x-icon', '.woff2':'font/woff2' };
  frontendServer = http.createServer((req, res) => {
    let pathname = decodeURIComponent(new URL(req.url, 'http://127.0.0.1').pathname);
    let target = path.resolve(root, '.' + pathname);
    if (!target.startsWith(root)) { res.writeHead(403); return res.end(); }
    if (!fs.existsSync(target) || fs.statSync(target).isDirectory()) target = path.join(root, 'index.html');
    fs.readFile(target, (err, data) => {
      if (err) { res.writeHead(404); return res.end('Not found'); }
      res.writeHead(200, { 'Content-Type': mime[path.extname(target)] || 'application/octet-stream' });
      res.end(data);
    });
  });
  return new Promise((resolve, reject) => {
    frontendServer.once('error', reject);
    frontendServer.listen(FRONTEND_PORT, '127.0.0.1', resolve);
  });
}

function startBackend() {
  const resourceRoot = process.resourcesPath;
  const executable = process.platform === 'win32' ? 'void-backend.exe' : 'void-backend';
  const backendPath = app.isPackaged
    ? path.join(resourceRoot, 'backend', executable)
    : path.join(__dirname, '..', '..', 'backend', 'dist', executable);
  const runtimeName = process.platform === 'win32' ? 'llama-server.exe' : 'llama-server';
  const runtimePath = app.isPackaged
    ? path.join(resourceRoot, 'runtime', runtimeName)
    : path.join(__dirname, '..', '..', 'runtime', 'llama.cpp', 'build', 'bin', runtimeName);
  const dataRoot = app.getPath('userData');
  const env = {
    ...process.env,
    VOID_API_HOST: '127.0.0.1',
    VOID_API_PORT: String(BACKEND_PORT),
    VOID_CORS_ORIGINS: 'http://127.0.0.1:4173',
    VOID_DATABASE_PATH: path.join(dataRoot, 'chat_history.db'),
    VOID_MODEL_DIR: path.join(dataRoot, 'models'),
    VOID_RUNTIME_LOG: path.join(dataRoot, 'logs', 'llama-server.log'),
    VOID_LLAMA_SERVER: runtimePath,
  };
  fs.mkdirSync(path.join(dataRoot, 'models'), { recursive: true });
  fs.mkdirSync(path.join(dataRoot, 'logs'), { recursive: true });
  backend = spawn(backendPath, [], { env, stdio: 'ignore', windowsHide: true });
  backend.on('error', (err) => console.error('Could not launch Void backend:', err));
}

async function createWindow() {
  await startFrontend();
  startBackend();
  await waitForBackend('http://127.0.0.1:' + BACKEND_PORT + '/health');
  mainWindow = new BrowserWindow({
    width: 1440, height: 920, minWidth: 1000, minHeight: 680,
    backgroundColor: '#09090b',
    title: 'Void Engine',
    webPreferences: { contextIsolation: true, nodeIntegration: false, sandbox: true }
  });
  await mainWindow.loadURL('http://127.0.0.1:' + FRONTEND_PORT);
  mainWindow.on('closed', () => { mainWindow = null; });
}

app.whenReady().then(createWindow).catch((err) => {
  console.error(err);
  app.quit();
});
app.on('before-quit', () => {
  if (backend && !backend.killed) {
    backend.kill();
  }
  if (frontendServer) frontendServer.close();
});
app.on('window-all-closed', () => app.quit());
