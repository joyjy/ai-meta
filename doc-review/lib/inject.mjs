import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const BEGIN = "<!-- doc-review:annotator:begin -->";
const END = "<!-- doc-review:annotator:end -->";
const LEGACY_BEGIN = "<!-- amt:html-annotator:begin -->";
const LEGACY_END = "<!-- amt:html-annotator:end -->";

function escapeRegExp(s) {
  return s.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
}

const BLOCK_RE = new RegExp(
  `(?:${escapeRegExp(BEGIN)}[\\s\\S]*?${escapeRegExp(END)}|${escapeRegExp(LEGACY_BEGIN)}[\\s\\S]*?${escapeRegExp(LEGACY_END)})\\n?`,
  "g"
);

export function loadAnnotatorScript() {
  const asset = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..", "assets", "annotator.js");
  return fs.readFileSync(asset, "utf8").trim();
}

export function loadLightboxScript() {
  const asset = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..", "assets", "lightbox.js");
  return fs.readFileSync(asset, "utf8").trim();
}

export function buildInjectBlock(js = loadAnnotatorScript()) {
  return `${BEGIN}\n<script data-doc-review-annotator="1">\n${js}\n</script>\n${END}\n`;
}

export function processHtmlFile(targetPath, mode = "inject", block = "") {
  const abs = path.resolve(targetPath);
  if (!fs.existsSync(abs) || !fs.statSync(abs).isFile()) {
    return { ok: false, code: 1, status: "missing_file", path: abs, message: `error: file not found: ${abs}` };
  }
  const text = fs.readFileSync(abs, "utf8");
  BLOCK_RE.lastIndex = 0;
  const hasBlock = BLOCK_RE.test(text);

  if (mode === "check") {
    return {
      ok: hasBlock,
      code: hasBlock ? 0 : 2,
      status: hasBlock ? "present" : "missing",
      path: abs,
      message: `${hasBlock ? "present" : "missing"}: ${abs}`,
    };
  }

  if (mode === "remove") {
    if (!hasBlock) {
      return { ok: true, code: 0, status: "unchanged", path: abs, message: `unchanged: ${abs}` };
    }
    const updated = text.replace(BLOCK_RE, "");
    fs.writeFileSync(abs, updated, "utf8");
    return { ok: true, code: 0, status: "removed", path: abs, message: `removed: ${abs}` };
  }

  const snippet = block || buildInjectBlock();
  let updated;
  let action;
  if (hasBlock) {
    let replaced = false;
    updated = text.replace(BLOCK_RE, () => {
      if (replaced) return "";
      replaced = true;
      return snippet;
    });
    action = "updated";
  } else if (/<\/body>/i.test(text)) {
    updated = text.replace(/<\/body>/i, (m) => snippet + m);
    action = "injected";
  } else {
    const sep = text.endsWith("\n") ? "" : "\n";
    updated = text + sep + snippet;
    action = "appended";
  }
  fs.writeFileSync(abs, updated, "utf8");
  return { ok: true, code: 0, status: action, path: abs, message: `${action}: ${abs}` };
}
