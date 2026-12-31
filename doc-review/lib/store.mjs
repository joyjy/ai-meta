import fs from "node:fs";
import os from "node:os";
import path from "node:path";

export const DEFAULT_STORE_DIR = path.join(os.homedir(), ".ai", "reviews");
export const DEFAULT_STORE_FILE = path.join(DEFAULT_STORE_DIR, "notes.json");
const SCHEMA_VERSION = 1;
const DEFAULT_TTL_DAYS = 14;

export function resolveStoreFile(overridePath) {
  if (overridePath) return path.resolve(overridePath);
  if (process.env.DOC_REVIEW_STORE) return path.resolve(process.env.DOC_REVIEW_STORE);
  return DEFAULT_STORE_FILE;
}

export function normalizeDocPath(filePath) {
  return path.resolve(String(filePath || ""));
}

function emptyDb() {
  return { version: SCHEMA_VERSION, files: {} };
}

export function loadDb(storeFile = resolveStoreFile()) {
  try {
    const raw = fs.readFileSync(storeFile, "utf8");
    const parsed = JSON.parse(raw);
    if (!parsed || typeof parsed !== "object" || typeof parsed.files !== "object") {
      return emptyDb();
    }
    return { version: SCHEMA_VERSION, files: parsed.files };
  } catch {
    return emptyDb();
  }
}

export function saveDb(db, storeFile = resolveStoreFile()) {
  fs.mkdirSync(path.dirname(storeFile), { recursive: true });
  const tmp = `${storeFile}.tmp.${process.pid}.${Date.now()}`;
  fs.writeFileSync(tmp, JSON.stringify(db, null, 2) + "\n", "utf8");
  fs.renameSync(tmp, storeFile);
}

export function getFileNotes(filePath, storeFile = resolveStoreFile()) {
  const key = normalizeDocPath(filePath);
  const db = loadDb(storeFile);
  const entry = db.files[key];
  return Array.isArray(entry?.notes) ? entry.notes : [];
}

const MAX_NOTES_PER_FILE = 200;
const MAX_COMMENT_LEN = 4000;
const MAX_QUOTE_LEN = 400;
const MAX_AUTHOR_LEN = 40;

function sanitizeNote(n) {
  return {
    id: String(n.id || `${Date.now()}-${Math.random().toString(36).slice(2, 8)}`),
    section: String(n.section || "").trim().slice(0, 120),
    line: n.line ? String(n.line).trim().slice(0, 32) : "",
    quote: String(n.quote || "").trim().slice(0, MAX_QUOTE_LEN),
    comment: String(n.comment || "").trim().slice(0, MAX_COMMENT_LEN),
    author: String(n.author || "").trim().slice(0, MAX_AUTHOR_LEN),
    clientId: String(n.clientId || "").trim().slice(0, 64),
    updatedAt: n.updatedAt || new Date().toISOString(),
  };
}

export function setFileNotes(filePath, notes, { title = "", storeFile = resolveStoreFile() } = {}) {
  const key = normalizeDocPath(filePath);
  const db = loadDb(storeFile);
  const clean = Array.isArray(notes)
    ? notes
        .filter((n) => n && typeof n.comment === "string" && n.comment.trim())
        .slice(0, MAX_NOTES_PER_FILE)
        .map(sanitizeNote)
    : [];

  if (clean.length === 0) {
    delete db.files[key];
  } else {
    db.files[key] = {
      path: key,
      title: String(title || path.basename(key)),
      updatedAt: new Date().toISOString(),
      notes: clean,
    };
  }
  saveDb(db, storeFile);
  return clean;
}

export function upsertComment(filePath, note, { title = "", storeFile = resolveStoreFile(), enforceClientId = "" } = {}) {
  const key = normalizeDocPath(filePath);
  const clean = sanitizeNote(note || {});
  if (!clean.comment) {
    throw new Error("comment is required");
  }
  const db = loadDb(storeFile);
  const entry = db.files[key] || { path: key, title: String(title || path.basename(key)), updatedAt: "", notes: [] };
  const existingIdx = entry.notes.findIndex((item) => String(item.id) === clean.id);
  if (existingIdx >= 0) {
    const existing = entry.notes[existingIdx];
    if (enforceClientId && existing.clientId && existing.clientId !== enforceClientId) {
      const err = new Error("cannot edit another reviewer's comment");
      err.statusCode = 403;
      throw err;
    }
    entry.notes[existingIdx] = {
      ...existing,
      comment: clean.comment,
      author: clean.author || existing.author || "",
      updatedAt: new Date().toISOString(),
    };
  } else {
    if (entry.notes.length >= MAX_NOTES_PER_FILE) {
      const err = new Error(`too many comments on this file (max ${MAX_NOTES_PER_FILE})`);
      err.statusCode = 429;
      throw err;
    }
    entry.notes.push(clean);
  }
  entry.title = String(title || entry.title || path.basename(key));
  entry.updatedAt = new Date().toISOString();
  db.files[key] = entry;
  saveDb(db, storeFile);
  return entry.notes;
}

export function deleteComment(filePath, commentId, { storeFile = resolveStoreFile(), enforceClientId = "" } = {}) {
  const key = normalizeDocPath(filePath);
  const db = loadDb(storeFile);
  const entry = db.files[key];
  if (!entry || !Array.isArray(entry.notes)) return [];
  const idx = entry.notes.findIndex((item) => String(item.id) === String(commentId));
  if (idx < 0) return entry.notes;
  if (enforceClientId && entry.notes[idx].clientId !== enforceClientId) {
    const err = new Error("cannot delete another reviewer's comment");
    err.statusCode = 403;
    throw err;
  }
  entry.notes.splice(idx, 1);
  if (entry.notes.length === 0) {
    delete db.files[key];
  } else {
    entry.updatedAt = new Date().toISOString();
    db.files[key] = entry;
  }
  saveDb(db, storeFile);
  return entry.notes;
}

export function getDirNotes(dirPath, storeFile = resolveStoreFile()) {
  const root = normalizeDocPath(dirPath);
  const prefix = root.endsWith(path.sep) ? root : root + path.sep;
  const db = loadDb(storeFile);
  const matched = [];
  for (const [filePath, entry] of Object.entries(db.files)) {
    if (filePath === root || filePath.startsWith(prefix)) {
      if (Array.isArray(entry?.notes) && entry.notes.length > 0) {
        matched.push({
          path: filePath,
          relPath: path.relative(root, filePath) || path.basename(filePath),
          title: entry.title || path.basename(filePath),
          updatedAt: entry.updatedAt || "",
          notes: entry.notes,
        });
      }
    }
  }
  matched.sort((a, b) => a.relPath.localeCompare(b.relPath));
  return matched;
}

export function clearNotes(targetPath, storeFile = resolveStoreFile()) {
  const target = normalizeDocPath(targetPath);
  const prefix = target.endsWith(path.sep) ? target : target + path.sep;
  const db = loadDb(storeFile);
  let removedFiles = 0;
  let removedNotes = 0;
  for (const [filePath, entry] of Object.entries(db.files)) {
    if (filePath === target || filePath.startsWith(prefix)) {
      removedFiles += 1;
      removedNotes += Array.isArray(entry?.notes) ? entry.notes.length : 0;
      delete db.files[filePath];
    }
  }
  if (removedFiles > 0) {
    saveDb(db, storeFile);
  }
  return { removedFiles, removedNotes };
}

export function gcNotes({ ttlDays = DEFAULT_TTL_DAYS, missingOnly = false, storeFile = resolveStoreFile() } = {}) {
  const db = loadDb(storeFile);
  const cutoff = Date.now() - ttlDays * 24 * 60 * 60 * 1000;
  let removedFiles = 0;
  let removedNotes = 0;
  for (const [filePath, entry] of Object.entries(db.files)) {
    const missing = !fs.existsSync(filePath);
    const updatedMs = Date.parse(entry?.updatedAt || "");
    const expired = !missingOnly && Number.isFinite(updatedMs) && updatedMs < cutoff;
    const empty = !Array.isArray(entry?.notes) || entry.notes.length === 0;
    if (missing || expired || empty) {
      removedFiles += 1;
      removedNotes += Array.isArray(entry?.notes) ? entry.notes.length : 0;
      delete db.files[filePath];
    }
  }
  if (removedFiles > 0) {
    saveDb(db, storeFile);
  }
  return { removedFiles, removedNotes };
}

export function formatSingleFileMarkdown(filePath, notes, title = "") {
  if (!notes || notes.length === 0) return "";
  const fileName = path.basename(filePath);
  const heading = title && title !== fileName ? `${fileName}（${title}）` : fileName;
  const lines = [`## 批注：${heading}`, `> 文件：\`${filePath}\``, ""];
  notes.forEach((n, idx) => {
    const parts = [n.section || "正文"];
    if (n.line) parts.push(`L${n.line}`);
    if (n.author) parts.push(n.author);
    lines.push(`${idx + 1}. **[${parts.join(" · ")}]** 「${n.quote}」`);
    String(n.comment || "")
      .split("\n")
      .forEach((l) => lines.push(`   > ${l}`));
    lines.push("");
  });
  return lines.join("\n").trim() + "\n";
}

export function formatDirMarkdown(dirPath, entries) {
  if (!entries || entries.length === 0) return "";
  const total = entries.reduce((sum, e) => sum + e.notes.length, 0);
  const lines = [`## 目录批注：${path.basename(dirPath)}（${entries.length} 个文件，共 ${total} 条）`, `> 目录：\`${dirPath}\``, ""];
  for (const entry of entries) {
    lines.push(`### ${entry.relPath}`);
    lines.push("");
    entry.notes.forEach((n, idx) => {
      const parts = [n.section || "正文"];
      if (n.line) parts.push(`L${n.line}`);
      if (n.author) parts.push(n.author);
      lines.push(`${idx + 1}. **[${parts.join(" · ")}]** 「${n.quote}」`);
      String(n.comment || "")
        .split("\n")
        .forEach((l) => lines.push(`   > ${l}`));
      lines.push("");
    });
  }
  return lines.join("\n").trim() + "\n";
}

function yamlStr(s) {
  return JSON.stringify(String(s || ""));
}

export function exportSidemarkYaml(filePath, notes) {
  const docName = path.basename(filePath);
  const lines = [
    'mrsf_version: "1.0"',
    `document: ${yamlStr(docName)}`,
    "comments:",
  ];
  for (const n of notes) {
    const m = String(n.line || "").match(/^(\d+)(?:-(\d+))?$/);
    const startLine = m ? Number(m[1]) : 1;
    const endLine = m && m[2] ? Number(m[2]) : startLine;
    lines.push(`  - id: ${yamlStr(String(n.id || Date.now()))}`);
    lines.push(`    author: "user"`);
    lines.push(`    timestamp: ${yamlStr(n.updatedAt || new Date().toISOString())}`);
    lines.push(`    line: ${startLine}`);
    if (endLine > startLine) lines.push(`    end_line: ${endLine}`);
    if (n.quote) lines.push(`    selected_text: ${yamlStr(n.quote)}`);
    lines.push(`    text: ${yamlStr(n.comment)}`);
    lines.push(`    resolved: false`);
  }
  const sidecarPath = `${filePath}.review.yaml`;
  fs.writeFileSync(sidecarPath, lines.join("\n") + "\n", "utf8");
  return sidecarPath;
}
