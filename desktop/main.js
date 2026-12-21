// YText for Windows (Electron). Shows the same page as the phone app (desktop/www, copied from ytext/static).
// Like the Android app, transcripts are taken on this computer: the page sends its YouTube and server requests
// here (preload.js -> "http"), and they go out over the user's own connection, not limited like a web page.
const { app, BrowserWindow, ipcMain, net, protocol, shell, Menu } = require("electron");
const path = require("node:path");
const fs = require("node:fs");
const { pathToFileURL } = require("node:url");

const WWW = path.join(__dirname, "www");

// The page may only reach YouTube and the YText AI server it was built with (window.YTEXT_SERVER in www/index.html).
const builtServer = (() => {
  try {
    const m = fs.readFileSync(path.join(WWW, "index.html"), "utf8").match(/window\.YTEXT_SERVER="(https:\/\/[^"]+)"/);
    return m ? new URL(m[1]).hostname : null;
  } catch { return null; }
})();
function allowedHost(host) {
  return host === "youtube.com" || host.endsWith(".youtube.com") || host === builtServer || host.endsWith(".onrender.com");
}
const saved = new Set(); // only PDFs this app saved can be opened or shown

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
    if (/^https:\/\//.test(url)) shell.openExternal(url);
    return { action: "deny" };
  });
  win.webContents.on("will-navigate", (e, url) => {
    if (!url.startsWith("app://")) {
      e.preventDefault();
      if (/^https:\/\//.test(url)) shell.openExternal(url);
    }
  });
  win.webContents.on("will-attach-webview", (e) => e.preventDefault());
  win.webContents.session.setPermissionRequestHandler((_wc, _perm, cb) => cb(false)); // no camera, mic, location...
  win.loadURL("app://ytext/index.html");
  return win;
}

// Network requests for the page. Only web addresses; the answer comes back as text.
ipcMain.handle("http", async (_e, o) => {
  const url = String(o && o.url || "");
  let u;
  try { u = new URL(url); } catch { throw new Error("Not a web address."); }
  if (u.protocol !== "https:" || !allowedHost(u.hostname)) throw new Error("YText only connects to YouTube and its own server.");
  const ctl = new AbortController();
  const timer = setTimeout(() => ctl.abort(), Math.min(Number(o.timeout) || 240000, 300000));
  try {
    const r = await net.fetch(url, {
      method: o.method === "POST" ? "POST" : "GET",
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
  let name = String(o.filename || "YText notes.pdf").replace(/[\\/:*?"<>|\x00-\x1f]+/g, "_").slice(0, 150);
  if (!/\.pdf$/i.test(name)) name += ".pdf"; // only PDFs: never a file Windows would run
  const dir = path.join(app.getPath("downloads"), "YText");
  fs.mkdirSync(dir, { recursive: true });
  const dot = name.lastIndexOf(".");
  const stem = dot > 0 ? name.slice(0, dot) : name, ext = dot > 0 ? name.slice(dot) : "";
  let file = path.join(dir, name);
  for (let i = 1; fs.existsSync(file); i++) file = path.join(dir, `${stem} (${i})${ext}`);
  const buf = o && o.bytes != null ? Buffer.from(o.bytes) : Buffer.from(String((o && o.base64) || ""), "base64");
  fs.writeFileSync(file, buf);
  saved.add(file);
  return { path: file, name: path.basename(file), folder: dir };
});
ipcMain.handle("open-file", (_e, p) => (saved.has(String(p)) ? shell.openPath(String(p)) : "Not a YText file."));
ipcMain.handle("show-file", (_e, p) => { if (saved.has(String(p))) shell.showItemInFolder(String(p)); });

app.whenReady().then(() => {
  protocol.handle("app", (req) => {
    const rel = decodeURIComponent(new URL(req.url).pathname).replace(/^\/+/, "") || "index.html";
    const file = path.normalize(path.join(WWW, rel));
    if (!file.startsWith(WWW + path.sep)) return new Response("Not found", { status: 404 });
    return net.fetch(pathToFileURL(file).toString());
  });
  Menu.setApplicationMenu(null);
  createWindow();
  app.on("activate", () => BrowserWindow.getAllWindows().length || createWindow());
});
app.on("window-all-closed", () => app.quit());
