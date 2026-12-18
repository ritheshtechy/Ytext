// The page's safe door to the desktop: network requests and saving PDFs (see main.js).
const { contextBridge, ipcRenderer } = require("electron");

contextBridge.exposeInMainWorld("ytextDesktop", {
  request: (o) => ipcRenderer.invoke("http", o),
  saveFile: (filename, base64) => ipcRenderer.invoke("save-file", { filename, base64 }),
  openFile: (p) => ipcRenderer.invoke("open-file", p),
  showFile: (p) => ipcRenderer.invoke("show-file", p),
  platform: process.platform,
});
