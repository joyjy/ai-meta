import assert from "node:assert/strict";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { spawnSync } from "node:child_process";
import test from "node:test";
import { fileURLToPath } from "node:url";
import vm from "node:vm";
import { createReviewServer } from "../lib/server.mjs";
import { encodePathForUrl } from "../lib/render.mjs";
import { gcNotes, getFileNotes, setFileNotes } from "../lib/store.mjs";

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const CLI = path.join(ROOT, "doc-review");
const LEGACY_CLI = path.resolve(ROOT, "..", "scripts", "html-annotate");

test("server renders html/md/dir without mutating source and persists/clears notes", async (t) => {
  const tmpDir = fs.mkdtempSync(path.join(os.tmpdir(), "doc-review-test-"));
  const storeFile = path.join(tmpDir, "notes.json");
  const docsDir = path.join(tmpDir, "docs");
  fs.mkdirSync(docsDir, { recursive: true });

  const htmlFile = path.join(docsDir, "demo.html");
  const origHtml = "<!doctype html><html><head><title>Demo</title></head><body><h1>Hello</h1></body></html>";
  fs.writeFileSync(htmlFile, origHtml, "utf8");

  const mdFile = path.join(docsDir, "arch.md");
  fs.writeFileSync(
    mdFile,
    "# 架构说明\n\n第一段说明。\n\n![示意图](./demo.png)\n\n```mermaid\nflowchart LR\n  A --> B\n```\n\n- 要点一\n",
    "utf8"
  );

  const server = createReviewServer({ storeFile, port: 0 });
  await new Promise((resolve) => server.listen(0, "127.0.0.1", resolve));
  const { port } = server.address();
  const base = `http://127.0.0.1:${port}`;
  t.after(() => {
    server.close();
    fs.rmSync(tmpDir, { recursive: true, force: true });
  });

  // 1. HTML live injection does not modify original file, and strips any stale static annotator block in memory
  const htmlRes = await fetch(`${base}/doc/${encodePathForUrl(htmlFile)}`);
  assert.equal(htmlRes.status, 200);
  const htmlBody = await htmlRes.text();
  assert.match(htmlBody, /\/assets\/annotator\.js/);
  assert.equal(fs.readFileSync(htmlFile, "utf8"), origHtml);

  const staleHtmlFile = path.join(docsDir, "stale.html");
  const staleHtml =
    "<!doctype html><html><head><title>Stale</title></head><body><h1>Stale</h1>\n<!-- doc-review:annotator:begin -->\n<script>window.__docReviewAnnotatorLoaded=true;</script>\n<!-- doc-review:annotator:end -->\n</body></html>";
  fs.writeFileSync(staleHtmlFile, staleHtml, "utf8");
  const staleRes = await fetch(`${base}/doc/${encodePathForUrl(staleHtmlFile)}`);
  assert.equal(staleRes.status, 200);
  const staleBody = await staleRes.text();
  assert.doesNotMatch(staleBody, /doc-review:annotator:begin/);
  assert.doesNotMatch(staleBody, /__docReviewAnnotatorLoaded/);
  assert.match(staleBody, /\/assets\/annotator\.js/);
  assert.equal(fs.readFileSync(staleHtmlFile, "utf8"), staleHtml);

  // 1c. /assets/annotator.js is served fresh (no-store), parses cleanly, and supports interactive/form controls in pickMode
  const assetRes = await fetch(`${base}/assets/annotator.js`);
  assert.equal(assetRes.status, 200);
  assert.equal(assetRes.headers.get("cache-control"), "no-store");
  const assetJs = await assetRes.text();
  assert.doesNotThrow(() => new vm.Script(assetJs, { filename: "annotator.js" }));
  assert.match(assetJs, /button,a,input,select,textarea,label,\[role="button"\]/);
  assert.match(assetJs, /addEventListener\('pointerdown'/);
  assert.match(assetJs, /addEventListener\('mousedown'/);
  assert.match(assetJs, /addEventListener\('submit'/);
  assert.match(assetJs, /getAttribute\?\.\('placeholder'\)/);
  assert.match(assetJs, /\[data-doc-review-annotator\], \[data-doc-review-ui\]/);
  assert.match(assetJs, /data-dr-pick-mode/);
  assert.match(assetJs, /data-dr-lightbox-open/);

  // 1d. /assets/lightbox.js is served fresh (no-store), parses cleanly, and isolates UI from annotator
  const lbRes = await fetch(`${base}/assets/lightbox.js`);
  assert.equal(lbRes.status, 200);
  assert.equal(lbRes.headers.get("cache-control"), "no-store");
  const lbJs = await lbRes.text();
  assert.doesNotThrow(() => new vm.Script(lbJs, { filename: "lightbox.js" }));
  assert.match(lbJs, /data-doc-review-ui/);
  assert.match(lbJs, /MutationObserver/);
  assert.match(lbJs, /doc-review:mermaid-rendered/);
  assert.match(lbJs, /data-dr-pick-mode/);

  // 2. Markdown rendering includes source line anchors, Mermaid/image lightbox assets, and annotator
  const mdRes = await fetch(`${base}/doc/${encodePathForUrl(mdFile)}`);
  assert.equal(mdRes.status, 200);
  const mdBody = await mdRes.text();
  assert.match(mdBody, /data-line="1"/);
  assert.match(mdBody, /架构说明/);
  assert.match(mdBody, /class="dr-mermaid-wrap"/);
  assert.match(mdBody, /mermaid\.run\(/);
  assert.match(mdBody, /doc-review:mermaid-rendered/);
  assert.match(mdBody, /\.dr-lb-overlay/);
  assert.match(mdBody, /\/assets\/lightbox\.js/);
  assert.match(mdBody, /\/assets\/annotator\.js/);

  // 3. Directory workbench lists both files and guards copy-and-clear on clipboard failure
  const treeRes = await fetch(`${base}/tree/${encodePathForUrl(docsDir)}`);
  assert.equal(treeRes.status, 200);
  const treeBody = await treeRes.text();
  assert.match(treeBody, /arch\.md/);
  assert.match(treeBody, /demo\.html/);

  // 3b. Behavioral regression test: clipboard failure must NOT clear annotations in directory view or annotator
  const extractBlock = (src, startMarker, endMarker) => {
    const start = src.indexOf(startMarker);
    const end = src.indexOf(endMarker, start);
    assert.ok(start !== -1 && end !== -1, `missing block ${startMarker} .. ${endMarker}`);
    return src.slice(start, end);
  };

  const dirClipboardCode = extractBlock(
    treeBody,
    "const writeClipboard = async (text) => {",
    "document.getElementById('btnCopyShareLink')"
  );
  const runDirCopy = async (execCopyResult) => {
    const fetchCalls = [];
    const toasts = [];
    let refreshed = 0;
    const fakeTextarea = {
      value: "",
      style: {},
      setAttribute() {},
      focus() {},
      select() {},
      setSelectionRange() {},
      remove() {},
    };
    const ctx = {
      DATA: { rootDir: docsDir },
      navigator: { clipboard: { writeText: async () => { throw new Error("denied"); } } },
      document: {
        createElement: () => fakeTextarea,
        body: { appendChild() {} },
        execCommand: () => execCopyResult,
      },
      viewer: { contentWindow: { postMessage() {} } },
      toast: (msg) => toasts.push(msg),
      refreshCounts: async () => { refreshed += 1; },
      fetch: async (url, init) => {
        fetchCalls.push({ url, init });
        if (String(url).startsWith("/api/dir-notes")) {
          return { json: async () => ({ markdown: "# notes" }) };
        }
        return { json: async () => ({ removedFiles: 1 }) };
      },
    };
    vm.runInNewContext(`${dirClipboardCode}\nthis.copyDirMarkdown = copyDirMarkdown;`, ctx);
    await ctx.copyDirMarkdown({ clearAfter: true });
    return { fetchCalls, toasts, refreshed };
  };
  const dirFail = await runDirCopy(false);
  assert.equal(dirFail.fetchCalls.some((c) => c.url === "/api/clear"), false);
  assert.equal(dirFail.refreshed, 0);
  assert.deepEqual(dirFail.toasts, ["复制失败，未清空批注"]);
  const dirOk = await runDirCopy(true);
  assert.equal(dirOk.fetchCalls.some((c) => c.url === "/api/clear"), true);
  assert.equal(dirOk.refreshed, 1);

  const annotatorClipboardCode = extractBlock(
    assetJs,
    "const writeClipboard = async (text) => {",
    "const render = () => {"
  );
  const runAnnotatorCopy = async (execCopyResult) => {
    let saveCalls = 0;
    let renderCalls = 0;
    const toasts = [];
    const fakeTextarea = {
      value: "",
      style: {},
      setAttribute() {},
      focus() {},
      select() {},
      setSelectionRange() {},
      remove() {},
    };
    const ctx = {
      notes: [{ id: 1, comment: "keep me" }],
      buildMarkdown: () => "# note 1",
      saveNotes: async () => { saveCalls += 1; },
      render: () => { renderCalls += 1; },
      toast: (msg) => toasts.push(msg),
      navigator: { clipboard: { writeText: async () => { throw new Error("denied"); } } },
      document: {
        createElement: () => fakeTextarea,
        body: { appendChild() {} },
        execCommand: () => execCopyResult,
      },
    };
    vm.runInNewContext(`${annotatorClipboardCode}\nthis.copyMarkdown = copyMarkdown;`, ctx);
    await ctx.copyMarkdown({ clearAfter: true });
    return { notes: ctx.notes, saveCalls, renderCalls, toasts };
  };
  const annFail = await runAnnotatorCopy(false);
  assert.equal(annFail.notes.length, 1);
  assert.equal(annFail.saveCalls, 0);
  assert.equal(annFail.renderCalls, 0);
  assert.deepEqual(annFail.toasts, ["复制失败，未清空批注"]);
  const annOk = await runAnnotatorCopy(true);
  assert.equal(annOk.notes.length, 0);
  assert.equal(annOk.saveCalls, 1);
  assert.equal(annOk.renderCalls, 1);

  // 4. Notes API roundtrip, directory aggregation, and clear
  const putRes = await fetch(`${base}/api/notes`, {
    method: "PUT",
    headers: { "content-type": "application/json" },
    body: JSON.stringify({
      path: mdFile,
      title: "架构说明",
      notes: [{ id: 1, section: "架构说明", line: "3", quote: "第一段说明。", comment: "这里补一个边界说明" }],
    }),
  });
  assert.equal(putRes.status, 200);

  const dirRes = await fetch(`${base}/api/dir-notes?root=${encodeURIComponent(docsDir)}`);
  const dirData = await dirRes.json();
  assert.equal(dirData.entries.length, 1);
  assert.match(dirData.markdown, /L3/);
  assert.match(dirData.markdown, /这里补一个边界说明/);

  const clearRes = await fetch(`${base}/api/clear`, {
    method: "POST",
    headers: { "content-type": "application/json" },
    body: JSON.stringify({ path: docsDir }),
  });
  const clearData = await clearRes.json();
  assert.equal(clearData.removedFiles, 1);
  assert.equal(getFileNotes(mdFile, storeFile).length, 0);

  // 5. GC removes notes whose source file was deleted, and --missing-only preserves existing files
  const alive = path.join(docsDir, "alive.html");
  const ghost = path.join(docsDir, "temp.html");
  fs.writeFileSync(alive, "<h1>alive</h1>", "utf8");
  fs.writeFileSync(ghost, "<h1>temp</h1>", "utf8");
  setFileNotes(alive, [{ id: 1, section: "alive", quote: "alive", comment: "保留" }], { storeFile });
  setFileNotes(ghost, [{ id: 2, section: "temp", quote: "temp", comment: "临时" }], { storeFile });
  fs.unlinkSync(ghost);
  const gcMissing = gcNotes({ ttlDays: 0, missingOnly: true, storeFile });
  assert.equal(gcMissing.removedFiles, 1);
  assert.equal(getFileNotes(alive, storeFile).length, 1);
  assert.equal(getFileNotes(ghost, storeFile).length, 0);
  const gcAll = gcNotes({ ttlDays: 0, storeFile });
  assert.equal(gcAll.removedFiles, 1);
  assert.equal(getFileNotes(alive, storeFile).length, 0);
});

test("static inject and legacy html-annotate wrapper work end-to-end", (t) => {
  const tmpDir = fs.mkdtempSync(path.join(os.tmpdir(), "doc-review-inject-"));
  t.after(() => fs.rmSync(tmpDir, { recursive: true, force: true }));

  const htmlFile = path.join(tmpDir, "standalone.html");
  fs.writeFileSync(htmlFile, "<html><body><p>hi</p></body></html>\n", "utf8");

  const r1 = spawnSync(process.execPath, [LEGACY_CLI, htmlFile], { encoding: "utf8" });
  assert.equal(r1.status, 0, r1.stderr);
  assert.match(fs.readFileSync(htmlFile, "utf8"), /doc-review:annotator:begin/);
  assert.doesNotMatch(fs.readFileSync(htmlFile, "utf8"), /#00a86b/);

  const r2 = spawnSync(process.execPath, [CLI, "inject", "--check", htmlFile], { encoding: "utf8" });
  assert.equal(r2.status, 0);

  const r3 = spawnSync(process.execPath, [CLI, "inject", "--remove", htmlFile], { encoding: "utf8" });
  assert.equal(r3.status, 0);
  assert.doesNotMatch(fs.readFileSync(htmlFile, "utf8"), /doc-review:annotator:begin/);
});

test("share mode enforces token auth, path jail, and safe multi-reviewer comments", async (t) => {
  const tmpDir = fs.mkdtempSync(path.join(os.tmpdir(), "doc-review-share-"));
  const storeFile = path.join(tmpDir, "notes.json");
  const sharedDir = path.join(tmpDir, "shared");
  const secretFile = path.join(tmpDir, "secret.txt");
  fs.mkdirSync(sharedDir, { recursive: true });
  fs.writeFileSync(secretFile, "TOP_SECRET", "utf8");

  const sharedMd = path.join(sharedDir, "spec.md");
  fs.writeFileSync(sharedMd, "# 方案评审\n\n请同事看这里。\n", "utf8");
  const hiddenFile = path.join(sharedDir, ".env");
  fs.writeFileSync(hiddenFile, "API_KEY=123", "utf8");

  const token = "test-share-token-xyz";
  const server = createReviewServer({
    storeFile,
    host: "127.0.0.1",
    port: 0,
    share: { target: sharedDir, token, expiresAt: Date.now() + 60_000 },
  });
  await new Promise((resolve) => server.listen(0, "127.0.0.1", resolve));
  const { port } = server.address();
  const base = `http://127.0.0.1:${port}`;
  t.after(() => {
    server.close();
    fs.rmSync(tmpDir, { recursive: true, force: true });
  });

  // 1. Unauthenticated request is rejected
  const unauth = await fetch(`${base}/doc/${encodePathForUrl(sharedMd)}`);
  assert.equal(unauth.status, 401);

  // 2. Entry /s/<token> sets HttpOnly cookie and redirects
  const entry = await fetch(`${base}/s/${token}`, { redirect: "manual" });
  assert.equal(entry.status, 302);
  const cookie = entry.headers.get("set-cookie");
  assert.ok(cookie && cookie.includes("dr_share_token=") && cookie.includes("HttpOnly"));
  const cookieHeader = cookie.split(";")[0];

  // 3. Allowed file succeeds, exposes shareUrl for one-click copy, out-of-jail & hidden files are blocked
  const okDoc = await fetch(`${base}/doc/${encodePathForUrl(sharedMd)}`, { headers: { cookie: cookieHeader } });
  assert.equal(okDoc.status, 200);
  const okBody = await okDoc.text();
  assert.match(okBody, /"shareMode":true/);
  assert.match(okBody, new RegExp(`"shareUrl":"/s/${token}"`));

  const okTree = await fetch(`${base}/tree/${encodePathForUrl(sharedDir)}`, { headers: { cookie: cookieHeader } });
  assert.equal(okTree.status, 200);
  const okTreeBody = await okTree.text();
  assert.match(okTreeBody, new RegExp(`"shareUrl":"/s/${token}"`));
  assert.match(okTreeBody, /id="btnCopyShareLink"/);

  const outOfJail = await fetch(`${base}/doc/${encodePathForUrl(secretFile)}`, { headers: { cookie: cookieHeader } });
  assert.equal(outOfJail.status, 403);

  const hiddenRes = await fetch(`${base}/doc/${encodePathForUrl(hiddenFile)}`, { headers: { cookie: cookieHeader } });
  assert.equal(hiddenRes.status, 403);

  // 4. Dangerous local endpoints are disabled in share mode
  const clearRes = await fetch(`${base}/api/clear`, {
    method: "POST",
    headers: { cookie: cookieHeader, "content-type": "application/json" },
    body: JSON.stringify({ path: sharedDir }),
  });
  assert.equal(clearRes.status, 403);

  const shutRes = await fetch(`${base}/api/shutdown`, {
    method: "POST",
    headers: { cookie: cookieHeader },
  });
  assert.equal(shutRes.status, 403);

  // 5. Two colleagues comment concurrently without overwriting each other, and cannot delete peer comments
  const c1 = await fetch(`${base}/api/comments`, {
    method: "POST",
    headers: { cookie: cookieHeader, "content-type": "application/json" },
    body: JSON.stringify({
      path: sharedMd,
      clientId: "alice-browser",
      note: { id: "n1", section: "方案评审", line: "3", quote: "请同事看这里。", comment: "Alice 同意", author: "Alice", clientId: "alice-browser" },
    }),
  });
  assert.equal(c1.status, 200);

  const c2 = await fetch(`${base}/api/comments`, {
    method: "POST",
    headers: { cookie: cookieHeader, "content-type": "application/json" },
    body: JSON.stringify({
      path: sharedMd,
      clientId: "bob-browser",
      note: { id: "n2", section: "方案评审", line: "3", quote: "请同事看这里。", comment: "Bob 建议加超时", author: "Bob", clientId: "bob-browser" },
    }),
  });
  assert.equal(c2.status, 200);
  const c2Data = await c2.json();
  assert.equal(c2Data.count, 2);

  // Bob cannot delete Alice's comment
  const badDel = await fetch(`${base}/api/comments`, {
    method: "DELETE",
    headers: { cookie: cookieHeader, "content-type": "application/json" },
    body: JSON.stringify({ path: sharedMd, id: "n1", clientId: "bob-browser" }),
  });
  assert.equal(badDel.status, 403);

  // Alice can delete her own comment
  const okDel = await fetch(`${base}/api/comments`, {
    method: "DELETE",
    headers: { cookie: cookieHeader, "content-type": "application/json" },
    body: JSON.stringify({ path: sharedMd, id: "n1", clientId: "alice-browser" }),
  });
  assert.equal(okDel.status, 200);
  assert.equal(getFileNotes(sharedMd, storeFile).length, 1);
});
