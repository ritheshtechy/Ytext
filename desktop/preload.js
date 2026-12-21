// The page's safe door to the desktop: network requests and saving PDFs (see main.js).
const { contextBridge, ipcRenderer } = require("electron");

contextBridge.exposeInMainWorld("ytextDesktop", {
  request: (o) => ipcRenderer.invoke("http", o),
  saveFile: (filename, data) => ipcRenderer.invoke("save-file", typeof data === "string" ? { filename, base64: data } : { filename, bytes: data }),
  openFile: (p) => ipcRenderer.invoke("open-file", p),
  showFile: (p) => ipcRenderer.invoke("show-file", p),
  platform: process.platform,
});
