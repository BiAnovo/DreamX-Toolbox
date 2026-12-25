const { contextBridge, ipcRenderer } = require("electron");

contextBridge.exposeInMainWorld("dreamxDesktop", {
  isDesktop: true,
  version: "2.1.0",
  restartBackend: () => ipcRenderer.invoke("dreamx:restart-backend"),
  ensureNodeService: () => ipcRenderer.invoke("dreamx:ensure-node-service"),
  pickDirectory: (initialDir) => ipcRenderer.invoke("dreamx:pick-directory", initialDir || ""),
  pickVideoFiles: () => ipcRenderer.invoke("dreamx:pick-video-files"),
  saveFilesToDirectory: (payload) => ipcRenderer.invoke("dreamx:save-files-to-directory", payload),
  openPath: (targetPath) => ipcRenderer.invoke("dreamx:open-path", targetPath || ""),
});
