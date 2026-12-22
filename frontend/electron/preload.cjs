const { contextBridge, ipcRenderer } = require("electron");

contextBridge.exposeInMainWorld("dreamxDesktop", {
  isDesktop: true,
  restartBackend: () => ipcRenderer.invoke("dreamx:restart-backend"),
});
