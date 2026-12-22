const { app, BrowserWindow, dialog, nativeTheme } = require("electron");
const { spawn, execFile } = require("node:child_process");
const fs = require("node:fs");
const net = require("node:net");
const path = require("node:path");
const { sidecarEnvironment } = require("./sidecar-runtime.cjs");

const HOST = "127.0.0.1";
const SIDECAR_NAME = "resolve-mv-sidecar.exe";
const SIDECAR_BUILD_ID = "dreamx-toolbox-3.0.0";
const STARTUP_TIMEOUT_MS = 30_000;
const HEALTH_PATH = "/api/maintenance/status";
const NODE_SERVICE_PORT = Number(process.env.WORKBENCH_RUNTIME_PORT || 4317);

let mainWindow = null;
let sidecar = null;
let sidecarLog = [];
let nodeService = null;

function appendSidecarLog(chunk) {
  sidecarLog = `${sidecarLog}${chunk.toString("utf8")}`.slice(-8_000);
}

function allocatePort() {
  return new Promise((resolve, reject) => {
    const probe = net.createServer();
    probe.unref();
    probe.once("error", reject);
    probe.listen(0, HOST, () => {
      const address = probe.address();
      if (!address || typeof address === "string") {
        probe.close(() => reject(new Error("Unable to allocate a local loopback port.")));
        return;
      }
      probe.close((error) => (error ? reject(error) : resolve(address.port)));
    });
  });
}

function sidecarExecutable() {
  const root = app.isPackaged ? process.resourcesPath : path.join(__dirname, "..", "release");
  return path.join(root, "backend", "resolve-mv-sidecar", SIDECAR_NAME);
}

function sidecarCommand() {
  const legacyExecutable = sidecarExecutable();
  const sidecarRoot = path.dirname(legacyExecutable);
  const portablePython = path.join(sidecarRoot, "python", "python.exe");
  const portableModule = path.join(sidecarRoot, "python", "Lib", "site-packages", "resolve_multiversion", "sidecar.py");
  if (fs.existsSync(portablePython) && fs.existsSync(portableModule)) {
    return {
      executable: portablePython,
      args: ["-E", "-s", "-B", "-m", "resolve_multiversion.sidecar"],
      portablePythonHome: path.dirname(portablePython),
    };
  }
  return { executable: legacyExecutable, args: [] };
}

function savedResolveInstallDir() {
  try {
    const appData = process.env.APPDATA || app.getPath("appData");
    const settingsPath = path.join(appData, "DreamX-Toolbox", "settings.json");
    if (!fs.existsSync(settingsPath)) return null;
    const parsed = JSON.parse(fs.readFileSync(settingsPath, "utf8"));
    const dir = typeof parsed?.resolve_install_dir === "string" ? parsed.resolve_install_dir.trim() : "";
    return dir || null;
  } catch {
    return null;
  }
}

function resolveInstallDirectory(environment = process.env) {
  const configuredLibrary = environment.RESOLVE_SCRIPT_LIB;
  const candidates = [
    savedResolveInstallDir(),
    configuredLibrary ? path.dirname(configuredLibrary) : null,
    environment.RESOLVE_INSTALL_DIR,
    "C:\\Program Files\\Blackmagic Design\\DaVinci Resolve",
    "D:\\Davinci",
  ];
  for (const candidate of candidates) {
    if (candidate && fs.existsSync(path.join(candidate, "fusionscript.dll"))) {
      return candidate;
    }
  }
  return null;
}

function nodeServiceEntry() {
  const packagedPath = path.join(process.resourcesPath, "audio-engine", "server.mjs");
  if (app.isPackaged && fs.existsSync(packagedPath)) return packagedPath;
  const devPath = path.join(__dirname, "..", "..", "audio-engine", "server.mjs");
  return fs.existsSync(devPath) ? devPath : null;
}

async function isNodeServiceListening() {
  try {
    const res = await fetch(`http://${HOST}:${NODE_SERVICE_PORT}/api/runtime/client-config`);
    return res.ok;
  } catch {
    return false;
  }
}

async function ensureNodeService() {
  if (await isNodeServiceListening()) return;
  const entry = nodeServiceEntry();
  if (!entry) return;
  nodeService = spawn(process.execPath, [entry], {
    windowsHide: true,
    stdio: ["ignore", "pipe", "pipe"],
    env: {
      ...process.env,
      ELECTRON_RUN_AS_NODE: "1",
      WORKBENCH_RUNTIME_PORT: String(NODE_SERVICE_PORT),
      WORKBENCH_EXPOSE_CLIENT_TOKEN: "1",
    },
  });
  nodeService.once("error", (error) => {
    appendSidecarLog(`Unable to launch embedded Node service: ${error.message}`);
  });
}

function waitForBackend(url) {
  return new Promise((resolve, reject) => {
    const deadline = Date.now() + STARTUP_TIMEOUT_MS;
    const probe = async () => {
      if (!sidecar || sidecar.exitCode !== null) {
        reject(new Error(`Embedded backend exited during startup.\n${sidecarLog || "No diagnostic output."}`));
        return;
      }
      try {
        const response = await fetch(`${url}${HEALTH_PATH}`);
        if (response.ok) {
          resolve();
          return;
        }
      } catch {
        // Still starting.
      }
      if (Date.now() >= deadline) {
        reject(new Error(`Embedded backend did not become ready within 30 seconds.\n${sidecarLog || "No diagnostic output."}`));
        return;
      }
      setTimeout(probe, 150);
    };
    void probe();
  });
}

async function startBackend() {
  const command = sidecarCommand();
  const port = await allocatePort();
  const runtimeRoot = path.join(app.getPath("userData"), "runtime");
  const resolveDirectory = resolveInstallDirectory();
  sidecarLog = [];
  sidecar = spawn(command.executable, [...command.args, "--port", String(port)], {
    windowsHide: true,
    stdio: ["ignore", "pipe", "pipe"],
    env: sidecarEnvironment({
      baseEnvironment: process.env,
      runtimeRoot,
      resolveDirectory,
      portablePythonHome: command.portablePythonHome,
      buildId: SIDECAR_BUILD_ID,
    }),
    ...(resolveDirectory ? { cwd: resolveDirectory } : {}),
  });
  sidecar.stdout.on("data", appendSidecarLog);
  sidecar.stderr.on("data", appendSidecarLog);
  sidecar.once("error", (error) => appendSidecarLog(`Unable to launch sidecar: ${error.message}`));
  const url = `http://${HOST}:${port}`;
  await waitForBackend(url);
  return url;
}

function stopChildProcess(child) {
  if (!child || child.exitCode !== null) return;
  const processId = child.pid;
  child.kill();
  if (process.platform === "win32" && processId) {
    execFile("taskkill", ["/pid", String(processId), "/T", "/F"], { windowsHide: true }, () => {});
  }
}

function stopBackend() {
  stopChildProcess(sidecar);
  stopChildProcess(nodeService);
}

function createWindow(url) {
  nativeTheme.themeSource = "dark";
  mainWindow = new BrowserWindow({
    width: 1440,
    height: 900,
    minWidth: 1120,
    minHeight: 700,
    backgroundColor: "#0c0d10",
    titleBarStyle: "hidden",
    titleBarOverlay: {
      color: "#00000000",
      symbolColor: "#7b8498",
      height: 41,
    },
    show: false,
    title: "DreamX Toolbox",
    icon: path.join(__dirname, "icon.png"),
    webPreferences: {
      contextIsolation: true,
      nodeIntegration: false,
      sandbox: true,
    },
  });
  mainWindow.removeMenu();
  mainWindow.webContents.setWindowOpenHandler(() => ({ action: "deny" }));
  mainWindow.webContents.on("will-navigate", (event, target) => {
    if (target !== url && !target.startsWith(`${url}/`)) {
      event.preventDefault();
    }
  });
  mainWindow.once("ready-to-show", () => mainWindow.show());
  void mainWindow.loadURL(`${url}/`);
}

function devPreviewUrl() {
  if (app.isPackaged) return null;
  const candidate = (process.env.RESOLVE_MV_DEV_URL || "").trim().replace(/\/+$/, "");
  if (!candidate) return null;
  try {
    const parsed = new URL(candidate);
    if (parsed.protocol === "http:" && (parsed.hostname === "127.0.0.1" || parsed.hostname === "localhost")) {
      return parsed.origin;
    }
  } catch {
    return null;
  }
  return null;
}

app.whenReady().then(async () => {
  try {
    void ensureNodeService();
    const url = devPreviewUrl() || (await startBackend());
    createWindow(url);
  } catch (error) {
    dialog.showErrorBox("DreamX Toolbox 无法启动", error instanceof Error ? error.message : String(error));
    app.quit();
  }
});

app.on("before-quit", stopBackend);
app.on("window-all-closed", () => app.quit());
