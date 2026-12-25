const { app, BrowserWindow, dialog, ipcMain, nativeTheme, shell } = require("electron");
const { spawn, execFile } = require("node:child_process");
const fs = require("node:fs");
const net = require("node:net");
const path = require("node:path");
const { sidecarEnvironment } = require("./sidecar-runtime.cjs");

const HOST = "127.0.0.1";
const SIDECAR_NAME = "resolve-mv-sidecar.exe";
const SIDECAR_BUILD_ID = "dreamx-toolbox-2.1.0";
const STARTUP_TIMEOUT_MS = 30_000;
const HEALTH_PATH = "/api/maintenance/status";
const NODE_SERVICE_PORT = Number(process.env.WORKBENCH_RUNTIME_PORT || 4317);

let mainWindow = null;
let sidecar = null;
let sidecarLog = [];
let nodeService = null;
let currentBackendUrl = null;
let restartingBackend = false;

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

function readToolboxSettings() {
  try {
    const appData = process.env.APPDATA || app.getPath("appData");
    const settingsPath = path.join(appData, "DreamX-Toolbox", "settings.json");
    if (!fs.existsSync(settingsPath)) return {};
    const parsed = JSON.parse(fs.readFileSync(settingsPath, "utf8"));
    return parsed && typeof parsed === "object" ? parsed : {};
  } catch {
    return {};
  }
}

function savedResolveInstallDir() {
  const parsed = readToolboxSettings();
  const dir = typeof parsed?.resolve_install_dir === "string" ? parsed.resolve_install_dir.trim() : "";
  return dir || null;
}

function savedPythonExecutable() {
  const parsed = readToolboxSettings();
  const exe = typeof parsed?.python_executable === "string" ? parsed.python_executable.trim() : "";
  return exe || null;
}

function execFileAsync(file, args, options = {}) {
  return new Promise((resolve) => {
    execFile(
      file,
      args,
      { windowsHide: true, timeout: 4_000, ...options },
      (error, stdout, stderr) => {
        resolve({
          ok: !error,
          stdout: String(stdout || "").trim(),
          stderr: String(stderr || "").trim(),
        });
      },
    );
  });
}

async function detectResolveLoadedPython() {
  if (process.platform !== "win32") return null;
  const cmd =
    "Get-Process -Name 'Resolve' -ErrorAction SilentlyContinue " +
    "| ForEach-Object { $_.Modules } " +
    "| Where-Object { $_.ModuleName -match '^python3\\d+\\.dll$' } " +
    "| Select-Object -First 1 -ExpandProperty FileName";
  const res = await execFileAsync("powershell.exe", ["-NoProfile", "-NonInteractive", "-Command", cmd]);
  if (!res.ok || !res.stdout) return null;
  const exePath = path.join(path.dirname(res.stdout), "python.exe");
  return fs.existsSync(exePath) ? exePath : null;
}

function externalPythonLaunchSpec(executable, devBackendSrc, portableSitePackages) {
  if (devBackendSrc && fs.existsSync(path.join(devBackendSrc, "resolve_multiversion", "sidecar.py"))) {
    return {
      executable,
      args: ["-m", "resolve_multiversion.sidecar"],
      pythonPath: devBackendSrc,
    };
  }
  if (portableSitePackages && fs.existsSync(path.join(portableSitePackages, "resolve_multiversion", "sidecar.py"))) {
    const bootstrap =
      `import sys; sys.path.append(${JSON.stringify(portableSitePackages)}); ` +
      "from resolve_multiversion.sidecar import main; main()";
    return {
      executable,
      args: ["-c", bootstrap],
      pythonPath: undefined,
    };
  }
  return null;
}

async function probeExternalPython(executable) {
  if (!executable || !fs.existsSync(executable)) return false;
  const checkScript =
    "import sys; assert sys.version_info.major >= 3; " +
    "import fastapi, uvicorn, pydantic; print(sys.version.split()[0])";
  const res = await execFileAsync(executable, ["-c", checkScript]);
  return res.ok;
}

async function resolveSidecarCommand() {
  const legacyExecutable = sidecarExecutable();
  const sidecarRoot = path.dirname(legacyExecutable);
  const portablePython = path.join(sidecarRoot, "python", "python.exe");
  const portableSitePackages = path.join(sidecarRoot, "python", "Lib", "site-packages");
  const portableModule = path.join(portableSitePackages, "resolve_multiversion", "sidecar.py");
  const hasPortable = fs.existsSync(portablePython) && fs.existsSync(portableModule);
  const devBackendSrc = app.isPackaged ? null : path.join(__dirname, "..", "..", "backend", "src");

  const customPython = savedPythonExecutable();
  if (customPython) {
    if (await probeExternalPython(customPython)) {
      const spec = externalPythonLaunchSpec(customPython, devBackendSrc, portableSitePackages);
      if (spec) return spec;
    }
    appendSidecarLog(`[DreamX] Custom Python "${customPython}" unavailable or missing dependencies; falling back.\n`);
  } else {
    const resolveMatchedPython = await detectResolveLoadedPython();
    if (resolveMatchedPython && (await probeExternalPython(resolveMatchedPython))) {
      const spec = externalPythonLaunchSpec(resolveMatchedPython, devBackendSrc, portableSitePackages);
      if (spec) return spec;
    }
  }

  if (hasPortable) {
    return {
      executable: portablePython,
      args: ["-E", "-s", "-B", "-m", "resolve_multiversion.sidecar"],
      portablePythonHome: path.dirname(portablePython),
    };
  }

  if (devBackendSrc) {
    for (const candidate of ["python", "python3"]) {
      const res = await execFileAsync(candidate, ["-c", "import sys; print(sys.executable)"]);
      if (res.ok && res.stdout && (await probeExternalPython(res.stdout))) {
        const spec = externalPythonLaunchSpec(res.stdout, devBackendSrc, portableSitePackages);
        if (spec) return spec;
      }
    }
  }

  return { executable: legacyExecutable, args: [] };
}

function resolveInstallDirectory(environment = process.env) {
  const configuredLibrary = environment.RESOLVE_SCRIPT_LIB;
  const candidates = [
    savedResolveInstallDir(),
    configuredLibrary ? path.dirname(configuredLibrary) : null,
    environment.RESOLVE_INSTALL_DIR,
    "C:\\Tools\\DaVinci Resolve",
    "C:\\Program Files\\Blackmagic Design\\DaVinci Resolve",
    "D:\\Davinci",
    "D:\\Program Files\\Blackmagic Design\\DaVinci Resolve",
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

async function waitForNodeService(timeoutMs = 6_000) {
  const deadline = Date.now() + timeoutMs;
  while (Date.now() < deadline) {
    if (await isNodeServiceListening()) return true;
    if (nodeService && nodeService.exitCode !== null) return false;
    await new Promise((resolve) => setTimeout(resolve, 150));
  }
  return isNodeServiceListening();
}

async function ensureNodeService() {
  if (await isNodeServiceListening()) return true;
  if (nodeService && nodeService.exitCode === null) {
    return waitForNodeService();
  }
  const entry = nodeServiceEntry();
  if (!entry) {
    appendSidecarLog("Embedded Node audio-engine/server.mjs not found.\n");
    return false;
  }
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
  nodeService.stdout?.on("data", () => {});
  nodeService.stderr?.on("data", appendSidecarLog);
  nodeService.once("error", (error) => {
    appendSidecarLog(`Unable to launch embedded Node service: ${error.message}\n`);
  });
  nodeService.once("exit", () => {
    nodeService = null;
  });
  return waitForNodeService();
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
  sidecarLog = [];
  const command = await resolveSidecarCommand();
  const port = await allocatePort();
  const runtimeRoot = path.join(app.getPath("userData"), "runtime");
  const resolveDirectory = resolveInstallDirectory();
  sidecar = spawn(command.executable, [...command.args, "--port", String(port)], {
    windowsHide: true,
    stdio: ["ignore", "pipe", "pipe"],
    env: sidecarEnvironment({
      baseEnvironment: process.env,
      runtimeRoot,
      resolveDirectory,
      portablePythonHome: command.portablePythonHome,
      pythonPath: command.pythonPath,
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
  currentBackendUrl = url;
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
      preload: path.join(__dirname, "preload.cjs"),
      contextIsolation: true,
      nodeIntegration: false,
      sandbox: true,
    },
  });
  mainWindow.removeMenu();
  mainWindow.webContents.setWindowOpenHandler(() => ({ action: "deny" }));
  mainWindow.webContents.on("will-navigate", (event, target) => {
    const activeUrl = currentBackendUrl || url;
    if (target !== activeUrl && !target.startsWith(`${activeUrl}/`)) {
      event.preventDefault();
    }
  });
  mainWindow.once("ready-to-show", () => mainWindow.show());
  void mainWindow.loadURL(`${url}/`);
}

ipcMain.handle("dreamx:pick-directory", async (_event, initialDir) => {
  const defaultPath =
    typeof initialDir === "string" && initialDir.trim() && fs.existsSync(initialDir.trim())
      ? initialDir.trim()
      : undefined;
  const options = {
    properties: ["openDirectory", "createDirectory"],
    ...(defaultPath ? { defaultPath } : {}),
  };
  const result = mainWindow && !mainWindow.isDestroyed()
    ? await dialog.showOpenDialog(mainWindow, options)
    : await dialog.showOpenDialog(options);
  if (result.canceled || !result.filePaths || result.filePaths.length === 0) {
    return { cancelled: true, path: null };
  }
  return { cancelled: false, path: result.filePaths[0] };
});

ipcMain.handle("dreamx:pick-video-files", async () => {
  const options = {
    title: "选择要压制的视频文件",
    properties: ["openFile", "multiSelections"],
    filters: [
      { name: "视频文件", extensions: ["mp4", "mov", "mkv", "mxf", "avi", "webm", "m4v", "ts"] },
      { name: "所有文件", extensions: ["*"] },
    ],
  };
  const result = mainWindow && !mainWindow.isDestroyed()
    ? await dialog.showOpenDialog(mainWindow, options)
    : await dialog.showOpenDialog(options);
  if (result.canceled || !result.filePaths || result.filePaths.length === 0) {
    return { cancelled: true, paths: [] };
  }
  return { cancelled: false, paths: result.filePaths };
});

ipcMain.handle("dreamx:save-files-to-directory", async (_event, payload) => {
  const targetDir = typeof payload?.directory === "string" ? payload.directory.trim() : "";
  const files = Array.isArray(payload?.files) ? payload.files : [];
  if (!targetDir) {
    return { cancelled: true, directory: "", savedCount: 0, savedPaths: [], errors: [] };
  }

  fs.mkdirSync(targetDir, { recursive: true });
  const savedPaths = [];
  const errors = [];

  for (const item of files) {
    const rawName = typeof item?.name === "string" ? item.name : "";
    const safeName = path.basename(rawName).replace(/[<>:"/\\|?*\u0000-\u001f]/g, "_").trim();
    if (!safeName || !item?.bytes) {
      errors.push({ name: rawName || "(unknown)", error: "Invalid file payload" });
      savedPaths.push("");
      continue;
    }

    try {
      const ext = path.extname(safeName);
      const stem = ext ? safeName.slice(0, -ext.length) : safeName;
      let candidate = path.join(targetDir, safeName);
      let suffix = 1;
      while (fs.existsSync(candidate)) {
        candidate = path.join(targetDir, `${stem} (${suffix})${ext}`);
        suffix += 1;
      }
      const buffer = Buffer.from(item.bytes);
      fs.writeFileSync(candidate, buffer);
      savedPaths.push(candidate);
    } catch (error) {
      errors.push({ name: safeName, error: error instanceof Error ? error.message : String(error) });
      savedPaths.push("");
    }
  }

  return {
    cancelled: false,
    directory: targetDir,
    savedCount: savedPaths.filter(Boolean).length,
    savedPaths,
    errors,
  };
});

ipcMain.handle("dreamx:open-path", async (_event, targetPath) => {
  if (typeof targetPath !== "string" || !targetPath.trim()) {
    return { ok: false, error: "路径为空" };
  }
  const errMsg = await shell.openPath(targetPath.trim());
  return errMsg ? { ok: false, error: errMsg } : { ok: true };
});

ipcMain.handle("dreamx:ensure-node-service", async () => {
  const ok = await ensureNodeService();
  return { ok, port: NODE_SERVICE_PORT };
});

ipcMain.handle("dreamx:restart-backend", async () => {
  if (restartingBackend) {
    return { ok: false, error: "Python 服务正在重启中，请稍候" };
  }
  if (devPreviewUrl()) {
    return { ok: false, error: "当前连接外部开发服务，请手动重启本地 Python 进程" };
  }
  restartingBackend = true;
  try {
    stopChildProcess(sidecar);
    sidecar = null;
    await new Promise((resolve) => setTimeout(resolve, 300));
    const nextUrl = await startBackend();
    currentBackendUrl = nextUrl;
    if (mainWindow && !mainWindow.isDestroyed()) {
      await mainWindow.loadURL(`${nextUrl}/`);
    }
    return { ok: true, url: nextUrl };
  } catch (error) {
    return { ok: false, error: error instanceof Error ? error.message : String(error) };
  } finally {
    restartingBackend = false;
  }
});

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
    const [, url] = await Promise.all([
      ensureNodeService().catch(() => false),
      devPreviewUrl() ? Promise.resolve(devPreviewUrl()) : startBackend(),
    ]);
    createWindow(url);
  } catch (error) {
    dialog.showErrorBox("DreamX Toolbox 无法启动", error instanceof Error ? error.message : String(error));
    app.quit();
  }
});

app.on("before-quit", stopBackend);
app.on("window-all-closed", () => app.quit());
