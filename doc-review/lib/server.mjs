import crypto from "node:crypto";
import fs from "node:fs";
import http from "node:http";
import path from "node:path";
import { loadAnnotatorScript, loadLightboxScript } from "./inject.mjs";
import {
  encodePathForUrl,
  injectLiveHtml,
  renderDirWorkbench,
  renderMarkdownPage,
  renderTextPage,
  scanReviewableFiles,
} from "./render.mjs";
import {
  clearNotes,
  deleteComment,
  exportSidemarkYaml,
  formatDirMarkdown,
  formatSingleFileMarkdown,
  gcNotes,
  getDirNotes,
  getFileNotes,
  normalizeDocPath,
  resolveStoreFile,
  setFileNotes,
  upsertComment,
} from "./store.mjs";

const MIME_TYPES = {
  ".html": "text/html; charset=utf-8",
  ".htm": "text/html; charset=utf-8",
  ".css": "text/css; charset=utf-8",
  ".js": "text/javascript; charset=utf-8",
  ".mjs": "text/javascript; charset=utf-8",
  ".json": "application/json; charset=utf-8",
  ".svg": "image/svg+xml",
  ".png": "image/png",
  ".jpg": "image/jpeg",
  ".jpeg": "image/jpeg",
  ".gif": "image/gif",
  ".webp": "image/webp",
  ".ico": "image/x-icon",
  ".pdf": "application/pdf",
  ".woff2": "font/woff2",
  ".txt": "text/plain; charset=utf-8",
};

const TEXT_VIEW_EXTS = new Set([
  ".txt", ".log", ".diff", ".patch",
  ".json", ".yaml", ".yml", ".toml", ".ini", ".conf", ".env",
  ".js", ".mjs", ".cjs", ".ts", ".tsx", ".jsx", ".css", ".scss",
  ".py", ".go", ".rs", ".java", ".kt", ".rb", ".sh", ".zsh", ".sql", ".xml",
]);

const SAFE_ASSET_EXTS = new Set([
  ".css", ".js", ".mjs", ".svg", ".png", ".jpg", ".jpeg", ".gif", ".webp", ".ico", ".woff", ".woff2", ".ttf",
]);

const SHARE_COOKIE = "dr_share_token";

function isLoopback(req) {
  const remote = req.socket?.remoteAddress || "";
  return remote === "127.0.0.1" || remote === "::1" || remote === "::ffff:127.0.0.1";
}

function send(res, status, body, headers = {}) {
  res.writeHead(status, { "x-content-type-options": "nosniff", ...headers });
  res.end(body);
}

function sendJson(res, status, data) {
  send(res, status, JSON.stringify(data), {
    "content-type": "application/json; charset=utf-8",
    "cache-control": "no-store",
  });
}

function readJsonBody(req, maxBytes = 64 * 1024) {
  return new Promise((resolve, reject) => {
    let raw = "";
    req.on("data", (chunk) => {
      raw += chunk;
      if (raw.length > maxBytes) {
        const err = new Error("body too large");
        err.statusCode = 413;
        reject(err);
        req.destroy();
      }
    });
    req.on("end", () => {
      if (!raw.trim()) return resolve({});
      try {
        resolve(JSON.parse(raw));
      } catch {
        const err = new Error("invalid json");
        err.statusCode = 400;
        reject(err);
      }
    });
    req.on("error", reject);
  });
}

function decodeFsPath(urlPathname, prefix) {
  const tail = urlPathname.slice(prefix.length);
  const decoded = tail
    .split("/")
    .map((seg) => decodeURIComponent(seg))
    .join("/");
  return normalizeDocPath("/" + decoded.replace(/^\/+/, ""));
}

function isDocumentNavigation(req) {
  const dest = String(req.headers["sec-fetch-dest"] || "").toLowerCase();
  if (dest) return dest === "document" || dest === "iframe";
  const accept = String(req.headers.accept || "").toLowerCase();
  return accept.includes("text/html");
}

function parseCookies(req) {
  const out = {};
  const header = String(req.headers.cookie || "");
  for (const part of header.split(";")) {
    const idx = part.indexOf("=");
    if (idx > 0) {
      out[part.slice(0, idx).trim()] = decodeURIComponent(part.slice(idx + 1).trim());
    }
  }
  return out;
}

function safeEqual(a, b) {
  const ba = Buffer.from(String(a || ""));
  const bb = Buffer.from(String(b || ""));
  if (ba.length !== bb.length || ba.length === 0) return false;
  return crypto.timingSafeEqual(ba, bb);
}

function hasHiddenSegment(relPath) {
  return relPath.split(path.sep).some((seg) => seg.startsWith(".") && seg !== "." && seg !== "..");
}

function resolveReal(p) {
  try {
    return fs.realpathSync(p);
  } catch {
    return null;
  }
}

function createShareGuard(share) {
  const realTarget = fs.realpathSync(share.target);
  const isFile = fs.statSync(realTarget).isFile();
  const realBaseDir = isFile ? path.dirname(realTarget) : realTarget;

  return {
    token: share.token,
    publicUrl: share.publicUrl || "",
    sharePath: `/s/${encodeURIComponent(share.token)}`,
    isFile,
    target: realTarget,
    baseDir: realBaseDir,
    expiresAt: share.expiresAt || 0,
    isExpired() {
      return Boolean(this.expiresAt && Date.now() > this.expiresAt);
    },
    isAuthorized(req, reqUrl) {
      const cookies = parseCookies(req);
      const provided =
        cookies[SHARE_COOKIE] ||
        req.headers["x-doc-review-token"] ||
        reqUrl.searchParams.get("token") ||
        "";
      return safeEqual(provided, this.token);
    },
    isAllowedDoc(candidatePath, { allowSameDirAsset = false } = {}) {
      const real = resolveReal(candidatePath);
      if (!real) return false;
      if (this.isFile) {
        if (real === this.target) return true;
        if (!allowSameDirAsset) return false;
        const rel = path.relative(this.baseDir, real);
        if (!rel || rel.startsWith("..") || path.isAbsolute(rel) || hasHiddenSegment(rel)) return false;
        return SAFE_ASSET_EXTS.has(path.extname(real).toLowerCase());
      }
      if (real === this.baseDir) return true;
      const rel = path.relative(this.baseDir, real);
      if (!rel || rel.startsWith("..") || path.isAbsolute(rel) || hasHiddenSegment(rel)) return false;
      return true;
    },
    isAllowedDir(candidateDir) {
      if (this.isFile) return false;
      const real = resolveReal(candidateDir);
      return Boolean(real && real === this.baseDir);
    },
  };
}

export function createReviewServer({
  storeFile = resolveStoreFile(),
  host = "127.0.0.1",
  port = 8788,
  share = null,
} = {}) {
  const startedAt = new Date().toISOString();
  const shareGuard = share ? createShareGuard(share) : null;
  const shareMode = Boolean(shareGuard);
  const shareUrl = shareGuard ? (shareGuard.publicUrl || shareGuard.sharePath) : "";

  try {
    gcNotes({ storeFile });
  } catch {}

  const server = http.createServer(async (req, res) => {
    if (!shareGuard && !isLoopback(req)) {
      return send(res, 403, "Forbidden");
    }

    const reqUrl = new URL(req.url || "/", `http://${host}:${port}`);
    const pathname = reqUrl.pathname;

    if (shareGuard && shareGuard.isExpired()) {
      return send(res, 410, "Share link expired");
    }

    try {
      // Share entry: /s/<token> sets HttpOnly cookie and redirects to shared doc/tree
      if (shareGuard && pathname.startsWith("/s/")) {
        const token = decodeURIComponent(pathname.slice("/s/".length).split("/")[0] || "");
        if (!safeEqual(token, shareGuard.token)) {
          return send(res, 401, "Unauthorized");
        }
        const dest = shareGuard.isFile
          ? `/doc/${encodePathForUrl(shareGuard.target)}`
          : `/tree/${encodePathForUrl(shareGuard.target)}`;
        return send(res, 302, "", {
          location: dest,
          "set-cookie": `${SHARE_COOKIE}=${encodeURIComponent(shareGuard.token)}; Path=/; HttpOnly; SameSite=Lax`,
          "cache-control": "no-store",
        });
      }

      if (pathname === "/health") {
        if (shareGuard && !isLoopback(req) && !shareGuard.isAuthorized(req, reqUrl)) {
          return send(res, 401, "Unauthorized");
        }
        return sendJson(res, 200, {
          ok: true,
          mode: shareMode ? "share" : "local",
          pid: process.pid,
          startedAt,
          ...(shareMode ? { expiresAt: shareGuard.expiresAt ? new Date(shareGuard.expiresAt).toISOString() : null } : { storeFile }),
        });
      }

      if (shareGuard && !shareGuard.isAuthorized(req, reqUrl)) {
        return send(res, 401, "Unauthorized: valid share link required");
      }

      if (pathname === "/assets/annotator.js") {
        return send(res, 200, loadAnnotatorScript(), {
          "content-type": "text/javascript; charset=utf-8",
          "cache-control": "no-store",
        });
      }

      if (pathname === "/assets/lightbox.js") {
        return send(res, 200, loadLightboxScript(), {
          "content-type": "text/javascript; charset=utf-8",
          "cache-control": "no-store",
        });
      }

      if (pathname === "/api/notes" && req.method === "GET") {
        const target = reqUrl.searchParams.get("path");
        if (!target) return sendJson(res, 400, { error: "missing path" });
        const abs = normalizeDocPath(target);
        if (shareGuard && !shareGuard.isAllowedDoc(abs)) return sendJson(res, 403, { error: "forbidden" });
        const notes = getFileNotes(abs, storeFile);
        return sendJson(res, 200, { path: abs, notes, markdown: formatSingleFileMarkdown(abs, notes) });
      }

      if (pathname === "/api/notes" && req.method === "PUT") {
        if (shareGuard) return sendJson(res, 403, { error: "use /api/comments in share mode" });
        const body = await readJsonBody(req, 2 * 1024 * 1024);
        if (!body.path) return sendJson(res, 400, { error: "missing path" });
        const saved = setFileNotes(body.path, body.notes || [], { title: body.title || "", storeFile });
        return sendJson(res, 200, { ok: true, count: saved.length });
      }

      if (pathname === "/api/comments" && req.method === "POST") {
        const body = await readJsonBody(req, 16 * 1024);
        if (!body.path || !body.note) return sendJson(res, 400, { error: "missing path or note" });
        const abs = normalizeDocPath(body.path);
        if (shareGuard && !shareGuard.isAllowedDoc(abs)) return sendJson(res, 403, { error: "forbidden" });
        const enforceClientId = shareGuard ? String(body.clientId || body.note.clientId || "") : "";
        if (shareGuard && !enforceClientId) return sendJson(res, 400, { error: "missing clientId" });
        const notes = upsertComment(abs, body.note, {
          title: body.title || "",
          storeFile,
          enforceClientId,
        });
        return sendJson(res, 200, { ok: true, count: notes.length, notes });
      }

      if (pathname === "/api/comments" && req.method === "DELETE") {
        const body = await readJsonBody(req, 8 * 1024);
        if (!body.path || !body.id) return sendJson(res, 400, { error: "missing path or id" });
        const abs = normalizeDocPath(body.path);
        if (shareGuard && !shareGuard.isAllowedDoc(abs)) return sendJson(res, 403, { error: "forbidden" });
        const enforceClientId = shareGuard ? String(body.clientId || "") : "";
        if (shareGuard && !enforceClientId) return sendJson(res, 400, { error: "missing clientId" });
        const notes = deleteComment(abs, body.id, { storeFile, enforceClientId });
        return sendJson(res, 200, { ok: true, count: notes.length, notes });
      }

      if (pathname === "/api/dir-notes" && req.method === "GET") {
        const root = reqUrl.searchParams.get("root");
        if (!root) return sendJson(res, 400, { error: "missing root" });
        const abs = normalizeDocPath(root);
        if (shareGuard && !shareGuard.isAllowedDir(abs)) return sendJson(res, 403, { error: "forbidden" });
        const entries = getDirNotes(abs, storeFile);
        return sendJson(res, 200, { root: abs, entries, markdown: formatDirMarkdown(abs, entries) });
      }

      if (pathname === "/api/clear" && req.method === "POST") {
        if (shareGuard) return sendJson(res, 403, { error: "clear is disabled in share mode" });
        const body = await readJsonBody(req);
        if (!body.path) return sendJson(res, 400, { error: "missing path" });
        const result = clearNotes(body.path, storeFile);
        return sendJson(res, 200, { ok: true, ...result });
      }

      if (pathname === "/api/export-sidemark" && req.method === "POST") {
        if (shareGuard) return sendJson(res, 403, { error: "export is disabled in share mode" });
        const body = await readJsonBody(req);
        if (!body.path) return sendJson(res, 400, { error: "missing path" });
        const abs = normalizeDocPath(body.path);
        const notes = getFileNotes(abs, storeFile);
        if (!notes.length) return sendJson(res, 400, { error: "当前文件没有批注可导出" });
        const sidecarPath = exportSidemarkYaml(abs, notes);
        return sendJson(res, 200, { ok: true, sidecarPath });
      }

      if (pathname === "/api/shutdown" && req.method === "POST") {
        if (shareGuard) return sendJson(res, 403, { error: "shutdown is disabled in share mode" });
        sendJson(res, 200, { ok: true });
        setImmediate(() => server.close(() => process.exit(0)));
        return;
      }

      if (pathname.startsWith("/tree/")) {
        const dirPath = decodeFsPath(pathname, "/tree/");
        if (shareGuard && !shareGuard.isAllowedDir(dirPath)) {
          return send(res, 403, "Forbidden");
        }
        if (!fs.existsSync(dirPath) || !fs.statSync(dirPath).isDirectory()) {
          return send(res, 404, `Directory not found: ${dirPath}`);
        }
        const files = scanReviewableFiles(dirPath);
        const initialRel = reqUrl.searchParams.get("file") || "";
        const html = renderDirWorkbench(dirPath, files, initialRel, { shareMode, shareUrl });
        return send(res, 200, html, { "content-type": "text/html; charset=utf-8", "cache-control": "no-store" });
      }

      if (pathname.startsWith("/doc/")) {
        const filePath = decodeFsPath(pathname, "/doc/");
        if (shareGuard && !shareGuard.isAllowedDoc(filePath, { allowSameDirAsset: true })) {
          return send(res, 403, "Forbidden");
        }
        if (!fs.existsSync(filePath)) {
          return send(res, 404, "File not found");
        }
        const stat = fs.statSync(filePath);
        if (stat.isDirectory()) {
          if (shareGuard && !shareGuard.isAllowedDir(filePath)) return send(res, 403, "Forbidden");
          const files = scanReviewableFiles(filePath);
          return send(res, 200, renderDirWorkbench(filePath, files, "", { shareMode, shareUrl }), {
            "content-type": "text/html; charset=utf-8",
            "cache-control": "no-store",
          });
        }

        const ext = path.extname(filePath).toLowerCase();
        const rawMode = reqUrl.searchParams.get("raw") === "1";

        if (!rawMode && (ext === ".html" || ext === ".htm")) {
          if (shareGuard && !shareGuard.isAllowedDoc(filePath)) return send(res, 403, "Forbidden");
          const raw = fs.readFileSync(filePath, "utf8");
          return send(res, 200, injectLiveHtml(raw, filePath, { shareMode, shareUrl }), {
            "content-type": "text/html; charset=utf-8",
            "cache-control": "no-store",
          });
        }

        if (!rawMode && (ext === ".md" || ext === ".markdown" || ext === ".mdx")) {
          if (shareGuard && !shareGuard.isAllowedDoc(filePath)) return send(res, 403, "Forbidden");
          const raw = fs.readFileSync(filePath, "utf8");
          return send(res, 200, renderMarkdownPage(raw, filePath, { shareMode, shareUrl }), {
            "content-type": "text/html; charset=utf-8",
            "cache-control": "no-store",
          });
        }

        if (!rawMode && isDocumentNavigation(req) && (TEXT_VIEW_EXTS.has(ext) || !ext)) {
          if (shareGuard && !shareGuard.isAllowedDoc(filePath)) return send(res, 403, "Forbidden");
          const raw = fs.readFileSync(filePath, "utf8");
          return send(res, 200, renderTextPage(raw, filePath, { shareMode, shareUrl }), {
            "content-type": "text/html; charset=utf-8",
            "cache-control": "no-store",
          });
        }

        const buf = fs.readFileSync(filePath);
        return send(res, 200, buf, {
          "content-type": MIME_TYPES[ext] || "application/octet-stream",
          "cache-control": "no-store",
        });
      }

      return send(res, 404, "Not Found");
    } catch (err) {
      const status = Number(err?.statusCode) || 500;
      return sendJson(res, status, { error: String(err?.message || err) });
    }
  });

  if (shareGuard && shareGuard.expiresAt) {
    const MAX_TIMEOUT_MS = 2_147_483_647;
    const scheduleClose = () => {
      const remaining = shareGuard.expiresAt - Date.now();
      if (remaining <= 0) {
        server.close();
        return;
      }
      const timer = setTimeout(scheduleClose, Math.max(1000, Math.min(remaining, MAX_TIMEOUT_MS)));
      timer.unref();
    };
    scheduleClose();
  }

  return server;
}
