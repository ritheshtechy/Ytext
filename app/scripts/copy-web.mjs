// Copies the YText page (ytext/static) into www/, the folder Capacitor packs into the app.
// Optional: YTEXT_SERVER=https://your-ytext.onrender.com npm run apk  -> the app starts with that AI server.
import { cpSync, rmSync, mkdirSync, readFileSync, writeFileSync } from "node:fs";
const src = new URL("../../ytext/static/", import.meta.url);
const dst = new URL("../www/", import.meta.url);
rmSync(dst, { recursive: true, force: true });
mkdirSync(dst, { recursive: true });
cpSync(src, dst, { recursive: true });
const server = (process.env.YTEXT_SERVER || "").trim().replace(/\/+$/, "");
if (server && !/^https:\/\/[\w.-]+(:\d+)?$/.test(server)) throw new Error("YTEXT_SERVER must look like https://name.example.com");
const page = new URL("index.html", dst);
writeFileSync(page, readFileSync(page, "utf8").replace("<!--YTEXT_CONFIG-->",
  server ? `<script>window.YTEXT_SERVER=${JSON.stringify(server)}</script>` : ""));
console.log("Copied ytext/static -> app/www" + (server ? ` (AI server: ${server})` : ""));
