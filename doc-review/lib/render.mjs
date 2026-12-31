import fs from "node:fs";
import path from "node:path";
import { escapeHtml, renderMarkdown } from "./markdown.mjs";

const IGNORE_DIRS = new Set([
  ".git",
  "node_modules",
  ".next",
  ".nuxt",
  "dist",
  "build",
  "target",
  "__pycache__",
  ".venv",
  "venv",
  ".idea",
  ".vscode",
  ".pytest_cache",
]);

const REVIEWABLE_EXTS = new Set([
  ".md", ".markdown", ".mdx",
  ".html", ".htm",
  ".txt", ".log", ".diff", ".patch",
  ".json", ".yaml", ".yml", ".toml", ".ini", ".conf", ".env",
  ".js", ".mjs", ".cjs", ".ts", ".tsx", ".jsx", ".css", ".scss",
  ".py", ".go", ".rs", ".java", ".kt", ".rb", ".sh", ".zsh", ".sql", ".xml", ".svg",
]);

export function encodePathForUrl(absPath) {
  return absPath
    .split(path.sep)
    .filter(Boolean)
    .map((seg) => encodeURIComponent(seg))
    .join("/");
}

export function buildAnnotatorBootstrap(filePath, title, { shareMode = false, shareUrl = "" } = {}) {
  const ctx = {
    path: filePath,
    fileName: path.basename(filePath),
    title: title || path.basename(filePath),
    apiBase: "",
    shareMode: Boolean(shareMode),
    ...(shareMode && shareUrl ? { shareUrl } : {}),
  };
  const safeJson = JSON.stringify(ctx).replace(/</g, "\\u003c");
  return `\n<script data-doc-review-ctx="1">window.__DOC_REVIEW_CTX=${safeJson};</script>\n<script data-doc-review-annotator="1" src="/assets/annotator.js"></script>\n`;
}

const STATIC_ANNOTATOR_RE =
  /(?:<!-- doc-review:annotator:begin -->[\s\S]*?<!-- doc-review:annotator:end -->|<!-- amt:html-annotator:begin -->[\s\S]*?<!-- amt:html-annotator:end -->)\r?\n?/g;

export function injectLiveHtml(rawHtml, filePath, opts = {}) {
  const cleanedHtml = rawHtml.replace(STATIC_ANNOTATOR_RE, "");
  const titleMatch = cleanedHtml.match(/<title[^>]*>([\s\S]*?)<\/title>/i);
  const title = titleMatch ? titleMatch[1].trim() : path.basename(filePath);
  const snippet = buildAnnotatorBootstrap(filePath, title, opts);
  if (/<\/body>/i.test(cleanedHtml)) {
    return cleanedHtml.replace(/<\/body>/i, (m) => snippet + m);
  }
  return cleanedHtml + snippet;
}

const COMMON_SHELL_CSS = `
  :root {
    --bg: #fafafa;
    --surface: #ffffff;
    --border: #e4e4e7;
    --text: #18181b;
    --muted: #71717a;
    --code-bg: #f4f4f5;
    --accent: #d97706;
    --accent-soft: #fef3c7;
  }
  @media (prefers-color-scheme: dark) {
    :root {
      --bg: #09090b;
      --surface: #18181b;
      --border: #27272a;
      --text: #f4f4f5;
      --muted: #a1a1aa;
      --code-bg: #27272a;
      --accent: #f59e0b;
      --accent-soft: rgba(245, 158, 11, 0.16);
    }
  }
  * { box-sizing: border-box; }
  body {
    margin: 0;
    background: var(--bg);
    color: var(--text);
    font: 15px/1.72 -apple-system, BlinkMacSystemFont, "PingFang SC", "Hiragino Sans GB", "Segoe UI", sans-serif;
  }
  .dr-doc-head {
    position: sticky; top: 0; z-index: 20;
    background: var(--surface);
    border-bottom: 1px solid var(--border);
    padding: 10px 24px;
    display: flex; align-items: center; justify-content: space-between; gap: 16px;
    font-size: 13px; color: var(--muted);
  }
  .dr-doc-path {
    font-family: ui-monospace, SFMono-Regular, Menlo, monospace;
    font-size: 12.5px; color: var(--text);
    overflow: hidden; text-overflow: ellipsis; white-space: nowrap;
  }
  .dr-doc-wrap { max-width: 880px; margin: 0 auto; padding: 28px 28px 96px; }
  .dr-md h1, .dr-md h2, .dr-md h3, .dr-md h4 { line-height: 1.35; margin: 1.5em 0 0.6em; font-weight: 700; }
  .dr-md h1 { font-size: 26px; margin-top: 0; padding-bottom: 10px; border-bottom: 1px solid var(--border); }
  .dr-md h2 { font-size: 20px; padding-bottom: 6px; border-bottom: 1px solid var(--border); }
  .dr-md h3 { font-size: 16.5px; }
  .dr-md p { margin: 0.75em 0; }
  .dr-md a { color: inherit; text-decoration: underline; text-decoration-color: var(--accent); text-underline-offset: 3px; }
  .dr-md ul, .dr-md ol { padding-left: 22px; margin: 0.7em 0; }
  .dr-md li { margin: 0.3em 0; }
  .dr-md li.dr-task { list-style: none; margin-left: -18px; }
  .dr-md code {
    font-family: ui-monospace, SFMono-Regular, Menlo, monospace;
    font-size: 0.88em; background: var(--code-bg); padding: 1px 5px; border-radius: 4px;
  }
  .dr-md pre {
    background: var(--code-bg); border: 1px solid var(--border); border-radius: 8px;
    padding: 12px 14px; overflow-x: auto; line-height: 1.55; margin: 1em 0;
  }
  .dr-md pre code { background: transparent; padding: 0; font-size: 13px; }
  .dr-md blockquote {
    margin: 1em 0; padding: 4px 14px; border-left: 3px solid var(--border);
    color: var(--muted); background: var(--surface); border-radius: 0 6px 6px 0;
  }
  .dr-md hr { border: 0; border-top: 1px solid var(--border); margin: 1.8em 0; }
  .dr-md img { max-width: 100%; border-radius: 8px; border: 1px solid var(--border); }
  .dr-table-wrap { overflow-x: auto; margin: 1em 0; }
  .dr-md table { border-collapse: collapse; width: 100%; font-size: 14px; }
  .dr-md th, .dr-md td { border: 1px solid var(--border); padding: 7px 10px; text-align: left; }
  .dr-md th { background: var(--code-bg); font-weight: 600; }
  .dr-frontmatter {
    margin-bottom: 18px; border: 1px solid var(--border); border-radius: 8px;
    background: var(--surface); padding: 8px 12px; font-size: 13px;
  }
  .dr-frontmatter summary { cursor: pointer; color: var(--muted); font-weight: 600; }
  .dr-frontmatter pre { margin: 8px 0 2px; }
  .dr-code-table { width: 100%; border-collapse: collapse; font-family: ui-monospace, SFMono-Regular, Menlo, monospace; font-size: 13px; line-height: 1.55; }
  .dr-code-line td { padding: 1px 10px; vertical-align: top; }
  .dr-code-ln { width: 52px; text-align: right; color: var(--muted); user-select: none; border-right: 1px solid var(--border); }
  .dr-code-src { white-space: pre-wrap; word-break: break-word; }
  .dr-mermaid-wrap {
    position: relative;
    margin: 1.15em 0;
    padding: 16px;
    background: var(--surface);
    border: 1px solid var(--border);
    border-radius: 10px;
  }
  .dr-mermaid-wrap pre.mermaid {
    background: transparent;
    border: 0;
    padding: 0;
    margin: 0;
    overflow-x: auto;
    display: flex;
    justify-content: center;
  }
  .dr-mermaid-wrap svg { max-width: 100%; height: auto; display: block; }
  .dr-img-wrap {
    position: relative;
    display: inline-block;
    max-width: 100%;
    vertical-align: middle;
  }
  .dr-img-wrap img { display: block; }
  .dr-zoomable, .dr-zoomable svg, .dr-zoomable img { cursor: zoom-in; }
  html[data-dr-pick-mode] .dr-zoomable,
  html[data-dr-pick-mode] .dr-zoomable svg,
  html[data-dr-pick-mode] .dr-zoomable img { cursor: crosshair; }
  .dr-zoom-btn {
    position: absolute;
    top: 8px;
    right: 8px;
    z-index: 5;
    display: inline-flex;
    align-items: center;
    gap: 4px;
    padding: 4px 9px;
    border-radius: 7px;
    border: 1px solid var(--border);
    background: rgba(255, 255, 255, 0.9);
    color: var(--text);
    font-size: 12px;
    font-weight: 600;
    line-height: 1.2;
    cursor: pointer;
    user-select: none;
    opacity: 0.84;
    backdrop-filter: blur(6px);
    box-shadow: 0 2px 8px rgba(0, 0, 0, 0.08);
    transition: opacity 0.14s ease, background 0.14s ease, border-color 0.14s ease;
  }
  .dr-zoom-btn::after { content: "放大"; }
  .dr-zoomable:hover .dr-zoom-btn,
  .dr-zoom-btn:hover,
  .dr-zoom-btn:focus-visible {
    opacity: 1;
    border-color: var(--accent);
    outline: none;
  }
  .dr-lb-overlay[hidden] { display: none; }
  .dr-lb-overlay {
    position: fixed;
    inset: 0;
    z-index: 2147483100;
    background: rgba(24, 24, 27, 0.78);
    backdrop-filter: blur(4px);
    user-select: none;
    -webkit-user-select: none;
    touch-action: none;
  }
  .dr-lb-stage {
    position: absolute;
    inset: 0;
    overflow: hidden;
    cursor: grab;
  }
  .dr-lb-stage.is-grabbing { cursor: grabbing; }
  .dr-lb-item {
    position: absolute;
    left: 0;
    top: 0;
    transform-origin: 0 0;
  }
  .dr-lb-item.dr-lb-svg {
    background: var(--surface);
    border-radius: 8px;
    box-shadow: 0 0 0 18px var(--surface), 0 24px 64px rgba(0, 0, 0, 0.45);
  }
  .dr-lb-item.dr-lb-img {
    border-radius: 8px;
    box-shadow: 0 24px 64px rgba(0, 0, 0, 0.48);
  }
  .dr-lb-img {
    width: 100%;
    height: 100%;
    display: block;
    border-radius: 8px;
    pointer-events: none;
  }
  .dr-lb-bar {
    position: fixed;
    top: 16px;
    left: 50%;
    transform: translateX(-50%);
    z-index: 2;
    display: inline-flex;
    align-items: center;
    gap: 4px;
    padding: 5px 8px;
    border-radius: 999px;
    background: rgba(255, 255, 255, 0.94);
    color: #18181b;
    border: 1px solid rgba(24, 24, 27, 0.12);
    box-shadow: 0 10px 30px rgba(0, 0, 0, 0.24);
    backdrop-filter: blur(10px);
    font-size: 12.5px;
  }
  .dr-lb-btn {
    border: 0;
    background: transparent;
    color: inherit;
    min-width: 28px;
    height: 28px;
    padding: 0 8px;
    border-radius: 999px;
    font-size: 14px;
    font-weight: 600;
    cursor: pointer;
    display: inline-flex;
    align-items: center;
    justify-content: center;
    transition: background 0.12s ease;
  }
  .dr-lb-btn.dr-lb-text { font-size: 12.5px; padding: 0 10px; }
  .dr-lb-btn.dr-lb-close { font-size: 18px; }
  .dr-lb-btn:hover { background: rgba(24, 24, 27, 0.08); }
  .dr-lb-pct {
    min-width: 48px;
    text-align: center;
    font-variant-numeric: tabular-nums;
    font-weight: 600;
    font-size: 12.5px;
    color: var(--muted);
  }
  .dr-lb-sep {
    width: 1px;
    height: 16px;
    background: rgba(24, 24, 27, 0.14);
    margin: 0 2px;
  }
  .dr-lb-hint {
    position: fixed;
    bottom: 16px;
    left: 50%;
    transform: translateX(-50%);
    z-index: 2;
    padding: 4px 12px;
    border-radius: 999px;
    background: rgba(24, 24, 27, 0.72);
    color: #e4e4e7;
    font-size: 11.5px;
    letter-spacing: 0.01em;
    pointer-events: none;
  }
  @media (prefers-color-scheme: dark) {
    .dr-zoom-btn {
      background: rgba(24, 24, 27, 0.88);
      box-shadow: 0 2px 10px rgba(0, 0, 0, 0.35);
    }
    .dr-lb-overlay { background: rgba(9, 9, 11, 0.86); }
    .dr-lb-bar {
      background: rgba(24, 24, 27, 0.94);
      color: #f4f4f5;
      border-color: rgba(255, 255, 255, 0.14);
    }
    .dr-lb-btn:hover { background: rgba(255, 255, 255, 0.12); }
    .dr-lb-sep { background: rgba(255, 255, 255, 0.16); }
    .dr-lb-hint { background: rgba(24, 24, 27, 0.88); color: #a1a1aa; border: 1px solid rgba(255, 255, 255, 0.08); }
  }
`;

export function renderMarkdownPage(source, filePath, opts = {}) {
  const { html, title } = renderMarkdown(source);
  const docTitle = title || path.basename(filePath);
  const displayPath = opts.shareMode ? path.basename(filePath) : filePath;
  const hasMermaid = html.includes('class="mermaid"');
  const mermaidScript = hasMermaid
    ? `<script type="module">
import mermaid from 'https://cdn.jsdelivr.net/npm/mermaid@11/dist/mermaid.esm.min.mjs';
const dark = window.matchMedia && window.matchMedia('(prefers-color-scheme: dark)').matches;
mermaid.initialize({ startOnLoad: false, theme: dark ? 'dark' : 'neutral' });
try {
  await mermaid.run({ querySelector: '.mermaid' });
} finally {
  window.dispatchEvent(new CustomEvent('doc-review:mermaid-rendered'));
}
</script>`
    : "";

  return `<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>${escapeHtml(docTitle)}</title>
<style>${COMMON_SHELL_CSS}</style>
</head>
<body>
<div class="dr-doc-head">
  <span class="dr-doc-path" title="${escapeHtml(displayPath)}">${escapeHtml(displayPath)}</span>
  <span>Markdown · 点击图表放大 · 按 A 点选或划词批注</span>
</div>
<main class="dr-doc-wrap">
  <article class="dr-md">${html}</article>
</main>
${mermaidScript}
<script data-doc-review-lightbox="1" src="/assets/lightbox.js"></script>
${buildAnnotatorBootstrap(filePath, docTitle, opts)}
</body>
</html>`;
}

export function renderTextPage(source, filePath, opts = {}) {
  const lines = String(source || "").replace(/\r\n/g, "\n").split("\n");
  const rows = lines
    .map((line, idx) => {
      const no = idx + 1;
      return `<tr class="dr-code-line" data-line="${no}"><td class="dr-code-ln">${no}</td><td class="dr-code-src">${escapeHtml(line) || " "}</td></tr>`;
    })
    .join("\n");
  const docTitle = path.basename(filePath);
  const displayPath = opts.shareMode ? docTitle : filePath;

  return `<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>${escapeHtml(docTitle)}</title>
<style>${COMMON_SHELL_CSS}</style>
</head>
<body>
<div class="dr-doc-head">
  <span class="dr-doc-path" title="${escapeHtml(displayPath)}">${escapeHtml(displayPath)}</span>
  <span>${lines.length} 行 · 按 A 点选或划词批注</span>
</div>
<main class="dr-doc-wrap" style="max-width:1100px">
  <table class="dr-code-table"><tbody>${rows}</tbody></table>
</main>
${buildAnnotatorBootstrap(filePath, docTitle, opts)}
</body>
</html>`;
}

export function scanReviewableFiles(rootDir, { maxFiles = 500 } = {}) {
  const results = [];
  function walk(dir) {
    if (results.length >= maxFiles) return;
    let entries;
    try {
      entries = fs.readdirSync(dir, { withFileTypes: true });
    } catch {
      return;
    }
    entries.sort((a, b) => {
      if (a.isDirectory() !== b.isDirectory()) return a.isDirectory() ? -1 : 1;
      return a.name.localeCompare(b.name);
    });
    for (const ent of entries) {
      if (results.length >= maxFiles) break;
      if (ent.name.startsWith(".") && ent.name !== ".env.example") continue;
      const full = path.join(dir, ent.name);
      if (ent.isDirectory()) {
        if (IGNORE_DIRS.has(ent.name)) continue;
        walk(full);
      } else if (ent.isFile()) {
        const ext = path.extname(ent.name).toLowerCase();
        if (REVIEWABLE_EXTS.has(ext) || ent.name === "README" || ent.name === "Makefile" || ent.name === "Dockerfile") {
          results.push({
            path: full,
            relPath: path.relative(rootDir, full),
            name: ent.name,
            ext,
          });
        }
      }
    }
  }
  walk(rootDir);
  return results;
}

export function renderDirWorkbench(rootDir, files, initialRel = "", { shareMode = false, shareUrl = "" } = {}) {
  const defaultFile =
    files.find((f) => f.relPath === initialRel) ||
    files.find((f) => /^(index|readme)\.md$/i.test(f.name)) ||
    files[0] ||
    null;

  const bootstrap = JSON.stringify({
    rootDir,
    rootName: path.basename(rootDir),
    shareMode: Boolean(shareMode),
    shareUrl: shareMode && shareUrl ? shareUrl : "",
    files: files.map((f) => ({
      path: f.path,
      relPath: f.relPath,
      docUrl: `/doc/${encodePathForUrl(f.path)}`,
    })),
    initialPath: defaultFile ? defaultFile.path : "",
  }).replace(/</g, "\\u003c");

  return `<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Review · ${escapeHtml(path.basename(rootDir))}</title>
<style>
  :root {
    --bg: #fafafa; --surface: #ffffff; --border: #e4e4e7;
    --text: #18181b; --muted: #71717a; --hover: #f4f4f5;
    --active: #18181b; --active-text: #ffffff;
    --badge-bg: #fef3c7; --badge-text: #b45309;
  }
  @media (prefers-color-scheme: dark) {
    :root {
      --bg: #09090b; --surface: #18181b; --border: #27272a;
      --text: #f4f4f5; --muted: #a1a1aa; --hover: #27272a;
      --active: #f4f4f5; --active-text: #18181b;
      --badge-bg: rgba(245, 158, 11, 0.18); --badge-text: #fbbf24;
    }
  }
  * { box-sizing: border-box; }
  html, body { height: 100%; margin: 0; background: var(--bg); color: var(--text); font: 13.5px/1.5 -apple-system, BlinkMacSystemFont, "PingFang SC", sans-serif; }
  .shell { display: grid; grid-template-rows: 48px 1fr; height: 100%; }
  .topbar {
    background: var(--surface); border-bottom: 1px solid var(--border);
    padding: 0 16px; display: flex; align-items: center; justify-content: space-between; gap: 12px;
  }
  .top-left { display: flex; align-items: center; gap: 10px; min-width: 0; }
  .top-title { font-weight: 700; font-size: 14px; white-space: nowrap; }
  .top-path { font-family: ui-monospace, SFMono-Regular, Menlo, monospace; font-size: 12px; color: var(--muted); overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .top-actions { display: flex; align-items: center; gap: 7px; flex-shrink: 0; }
  .btn {
    border: 1px solid var(--border); background: var(--surface); color: var(--text);
    border-radius: 7px; padding: 5px 10px; font-size: 12.5px; font-weight: 600; cursor: pointer;
  }
  .btn:hover { background: var(--hover); }
  .btn.pri { background: var(--active); color: var(--active-text); border-color: var(--active); }
  .main { display: grid; grid-template-columns: 270px 1fr; min-height: 0; }
  .sidebar {
    background: var(--surface); border-right: 1px solid var(--border);
    display: flex; flex-direction: column; min-height: 0;
  }
  .filter-box { padding: 10px; border-bottom: 1px solid var(--border); }
  .filter-box input {
    width: 100%; padding: 6px 9px; border-radius: 7px; border: 1px solid var(--border);
    background: var(--bg); color: var(--text); font-size: 12.5px; outline: none;
  }
  .tree { flex: 1; overflow-y: auto; padding: 8px; display: flex; flex-direction: column; gap: 2px; }
  .file-item {
    display: flex; align-items: center; justify-content: space-between; gap: 8px;
    padding: 6px 9px; border-radius: 7px; cursor: pointer; text-decoration: none; color: var(--text);
    font-size: 12.5px; word-break: break-all;
  }
  .file-item:hover { background: var(--hover); }
  .file-item.active { background: var(--active); color: var(--active-text); font-weight: 600; }
  .badge {
    flex-shrink: 0; font-size: 11px; font-weight: 700; padding: 1px 6px; border-radius: 999px;
    background: var(--badge-bg); color: var(--badge-text);
  }
  .viewer { width: 100%; height: 100%; border: 0; background: var(--bg); }
  .empty { padding: 40px; color: var(--muted); }
  .toast {
    position: fixed; right: 18px; top: 58px; z-index: 99;
    background: var(--active); color: var(--active-text);
    padding: 7px 13px; border-radius: 8px; font-size: 12.5px; font-weight: 600; display: none;
  }
</style>
</head>
<body>
<div class="shell">
  <header class="topbar">
    <div class="top-left">
      <span class="top-title" id="rootName"></span>
      <span class="top-path" id="rootPath"></span>
    </div>
    <div class="top-actions">
      <span id="totalBadge" class="badge">目录批注 0</span>
      <button type="button" class="btn" id="btnCopyShareLink" style="display:none" title="一键复制可分享链接">复制链接</button>
      <button type="button" class="btn" id="btnSidemark" title="导出当前文件为 Sidemark .review.yaml">导出 .review.yaml</button>
      <button type="button" class="btn" id="btnClearDir">清空目录</button>
      <button type="button" class="btn" id="btnCopyClearDir">复制并清空</button>
      <button type="button" class="btn pri" id="btnCopyDir">复制目录 MD</button>
    </div>
  </header>
  <div class="main">
    <aside class="sidebar">
      <div class="filter-box"><input id="filterInput" type="search" placeholder="筛选文件名…"></div>
      <div class="tree" id="tree"></div>
    </aside>
    <iframe class="viewer" id="viewer" src="about:blank"></iframe>
  </div>
</div>
<div class="toast" id="toast"></div>
<script>
(() => {
  const DATA = ${bootstrap};
  document.getElementById('rootName').textContent = DATA.rootName;
  document.getElementById('rootPath').textContent = DATA.shareMode ? '内网只读分享 · 支持划词/点选评论' : DATA.rootDir;
  if (DATA.shareMode) {
    document.getElementById('btnSidemark').style.display = 'none';
    document.getElementById('btnClearDir').style.display = 'none';
    document.getElementById('btnCopyClearDir').style.display = 'none';
    if (DATA.shareUrl) {
      document.getElementById('btnCopyShareLink').style.display = '';
    }
  }

  const treeEl = document.getElementById('tree');
  const filterInput = document.getElementById('filterInput');
  const viewer = document.getElementById('viewer');
  const totalBadge = document.getElementById('totalBadge');
  const toastEl = document.getElementById('toast');

  let activePath = DATA.initialPath;
  let countMap = new Map();

  const toast = (msg) => {
    toastEl.textContent = msg;
    toastEl.style.display = 'block';
    clearTimeout(toastEl._t);
    toastEl._t = setTimeout(() => { toastEl.style.display = 'none'; }, 1800);
  };

  const renderTree = () => {
    const q = (filterInput.value || '').trim().toLowerCase();
    treeEl.innerHTML = '';
    const filtered = q ? DATA.files.filter((f) => f.relPath.toLowerCase().includes(q)) : DATA.files;
    if (!filtered.length) {
      treeEl.innerHTML = '<div style="padding:12px;color:var(--muted)">没有匹配文件</div>';
      return;
    }
    for (const f of filtered) {
      const a = document.createElement('a');
      a.className = 'file-item' + (f.path === activePath ? ' active' : '');
      a.href = f.docUrl;
      const nameSpan = document.createElement('span');
      nameSpan.textContent = f.relPath;
      a.appendChild(nameSpan);
      const cnt = countMap.get(f.path) || 0;
      if (cnt > 0) {
        const b = document.createElement('span');
        b.className = 'badge';
        b.textContent = String(cnt);
        a.appendChild(b);
      }
      a.onclick = (e) => {
        e.preventDefault();
        selectFile(f.path);
      };
      treeEl.appendChild(a);
    }
  };

  const selectFile = (filePath) => {
    const target = DATA.files.find((f) => f.path === filePath);
    if (!target) return;
    activePath = target.path;
    viewer.src = target.docUrl;
    renderTree();
  };

  const refreshCounts = async () => {
    try {
      const res = await fetch('/api/dir-notes?root=' + encodeURIComponent(DATA.rootDir), { cache: 'no-store' });
      if (!res.ok) return;
      const data = await res.json();
      countMap = new Map();
      let total = 0;
      for (const entry of data.entries || []) {
        const c = (entry.notes || []).length;
        countMap.set(entry.path, c);
        total += c;
      }
      totalBadge.textContent = '目录批注 ' + total;
      renderTree();
    } catch {}
  };

  const writeClipboard = async (text) => {
    try {
      if (navigator.clipboard && navigator.clipboard.writeText) {
        await navigator.clipboard.writeText(text);
        return true;
      }
      throw new Error('fallback');
    } catch {
      const tmp = document.createElement('textarea');
      tmp.value = text;
      tmp.setAttribute('readonly', '');
      tmp.style.position = 'fixed';
      tmp.style.left = '-9999px';
      tmp.style.opacity = '0';
      document.body.appendChild(tmp);
      try {
        tmp.focus();
        tmp.select();
        tmp.setSelectionRange(0, text.length);
        return Boolean(document.execCommand('copy'));
      } catch {
        return false;
      } finally {
        tmp.remove();
      }
    }
  };

  const copyDirMarkdown = async ({ clearAfter = false } = {}) => {
    const res = await fetch('/api/dir-notes?root=' + encodeURIComponent(DATA.rootDir), { cache: 'no-store' });
    const data = await res.json();
    if (!data.markdown) { toast('本目录还没有批注'); return; }
    const ok = await writeClipboard(data.markdown);
    if (!ok) {
      toast(clearAfter ? '复制失败，未清空批注' : '复制失败，请检查剪贴板权限');
      return;
    }
    if (clearAfter) {
      await fetch('/api/clear', {
        method: 'POST',
        headers: { 'content-type': 'application/json' },
        body: JSON.stringify({ path: DATA.rootDir }),
      });
      await refreshCounts();
      viewer.contentWindow?.postMessage({ type: 'doc-review:reload-notes' }, '*');
      toast('已复制目录批注并清空');
    } else {
      toast('已复制本目录全部批注（Markdown）');
    }
  };

  document.getElementById('btnCopyShareLink').onclick = async () => {
    if (!DATA.shareUrl) return;
    const resolved = new URL(DATA.shareUrl, location.origin).href;
    const ok = await writeClipboard(resolved);
    if (ok) toast('已复制分享链接');
    else window.prompt('复制分享链接：', resolved);
  };
  document.getElementById('btnCopyDir').onclick = () => copyDirMarkdown();
  document.getElementById('btnCopyClearDir').onclick = () => copyDirMarkdown({ clearAfter: true });
  document.getElementById('btnClearDir').onclick = async () => {
    await fetch('/api/clear', {
      method: 'POST',
      headers: { 'content-type': 'application/json' },
      body: JSON.stringify({ path: DATA.rootDir }),
    });
    await refreshCounts();
    viewer.contentWindow?.postMessage({ type: 'doc-review:reload-notes' }, '*');
    toast('已清空本目录全部批注');
  };
  document.getElementById('btnSidemark').onclick = async () => {
    if (!activePath) return;
    const res = await fetch('/api/export-sidemark', {
      method: 'POST',
      headers: { 'content-type': 'application/json' },
      body: JSON.stringify({ path: activePath }),
    });
    const data = await res.json();
    if (!res.ok) { toast(data.error || '导出失败'); return; }
    toast('已导出 ' + data.sidecarPath.split('/').pop());
  };

  filterInput.addEventListener('input', renderTree);
  window.addEventListener('message', (e) => {
    if (e.data && e.data.type === 'doc-review:notes-changed') {
      refreshCounts();
    }
  });

  if (activePath) selectFile(activePath);
  refreshCounts();
})();
</script>
</body>
</html>`;
}
