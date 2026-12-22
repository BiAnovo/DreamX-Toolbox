const { contextBridge, ipcRenderer } = require("electron");

contextBridge.exposeInMainWorld("dreamxDesktop", {
  isDesktop: true,
  version: "2.0.0",
  restartBackend: () => ipcRenderer.invoke("dreamx:restart-backend"),
  ensureNodeService: () => ipcRenderer.invoke("dreamx:ensure-node-service"),
  pickDirectory: (initialDir) => ipcRenderer.invoke("dreamx:pick-directory", initialDir || ""),
});
