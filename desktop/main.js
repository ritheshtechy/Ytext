// YText for Windows (Electron). Shows the same page as the phone app (desktop/www, copied from ytext/static).
// Like the Android app, transcripts are taken on this computer: the page sends its YouTube and server requests
// here (preload.js -> "http"), and they go out over the user's own connection, not limited like a web page.
const { app, BrowserWindow, ipcMain, net, protocol, shell, Menu } = require("electron");
const path = require("node:path");
const fs = require("node:fs");
const { pathToFileURL } = require("node:url");

const WWW = path.join(__dirname, "www");

// The page is served from app://ytext/ so it can load its own files (fonts for the PDF) with fetch().
protocol.registerSchemesAsPrivileged([
  { scheme: "app", privileges: { standard: true, secure: true, supportFetchAPI: true } },
]);

function createWindow() {
  const win = new BrowserWindow({
    width: 1200,
    height: 860,
    minWidth: 380,
    minHeight: 500,
    title: "YText",
    backgroundColor: "#0b5d63",
    icon: path.join(__dirname, "www", "icon.png"),
    autoHideMenuBar: true,
    webPreferences: { preload: path.join(__dirname, "preload.js"), contextIsolation: true, sandbox: true },
  });
  // links (Watch on YouTube, timestamps) open in the user's browser
  win.webContents.setWindowOpenHandler(({ url }) => {
    if (/^https?:\/\//.test(url)) shell.openExternal(url);
    return { action: "deny" };
  });
  win.webContents.on("will-navigate", (e, url) => {
    if (!url.startsWith("app://")) {
      e.preventDefault();
      if (/^https?:\/\//.test(url)) shell.openExternal(url);
    }
  });
  win.loadURL("app://ytext/index.html");
  return win;
}

// Network requests for the page. Only web addresses; the answer comes back as text.
ipcMain.handle("http", async (_e, o) => {
  const url = String(o && o.url || "");
  if (!/^https:\/\//.test(url)) throw new Error("Only https addresses are allowed.");
  const ctl = new AbortController();
  const timer = setTimeout(() => ctl.abort(), Math.min(Number(o.timeout) || 240000, 300000));
  try {
    const r = await net.fetch(url, {
      method: o.method || "GET",
      headers: o.headers || {},
      body: o.body == null ? undefined : String(o.body),
      signal: ctl.signal,
      bypassCustomProtocolHandlers: true,
    });
    const headers = {};
    r.headers.forEach((v, k) => (headers[k] = v));
    return { status: r.status, headers, data: await r.text() };
  } catch (e) {
    throw new Error(ctl.signal.aborted ? "The request took too long." : (e && e.message) || String(e));
  } finally {
    clearTimeout(timer);
  }
});

// Save a PDF in Downloads\YText (Windows) and say where.
ipcMain.handle("save-file", async (_e, o) => {
  const name = String(o.filename || "YText notes.pdf").replace(/[\\/:*?"<>|]+/g, "_").slice(0, 150);
  const dir = path.join(app.getPath("downloads"), "YText");
  fs.mkdirSync(dir, { recursive: true });
  const dot = name.lastIndexOf(".");
  const stem = dot > 0 ? name.slice(0, dot) : name, ext = dot > 0 ? name.slice(dot) : "";
  let file = path.join(dir, name);
  for (let i = 1; fs.existsSync(file); i++) file = path.join(dir, `${stem} (${i})${ext}`);
  fs.writeFileSync(file, Buffer.from(String(o.base64 || ""), "base64"));
  return { path: file, name: path.basename(file), folder: dir };
});
ipcMain.handle("open-file", (_e, p) => shell.openPath(String(p)));
ipcMain.handle("show-file", (_e, p) => shell.showItemInFolder(String(p)));

app.whenReady().then(() => {
  protocol.handle("app", (req) => {
    const rel = decodeURIComponent(new URL(req.url).pathname).replace(/^\/+/, "") || "index.html";
    const file = path.normalize(path.join(WWW, rel));
    if (!file.startsWith(WWW)) return new Response("Not found", { status: 404 });
    return net.fetch(pathToFileURL(file).toString());
  });
  Menu.setApplicationMenu(null);
  createWindow();
  app.on("activate", () => BrowserWindow.getAllWindows().length || createWindow());
});
app.on("window-all-closed", () => app.quit());
