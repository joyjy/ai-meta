(() => {
  if (window.__docReviewAnnotatorLoaded) return;
  window.__docReviewAnnotatorLoaded = true;

  const CTX = window.__DOC_REVIEW_CTX || null;
  const FILE_PATH = CTX?.path || decodeURIComponent(location.pathname || '');
  const FILE_NAME = CTX?.fileName || decodeURIComponent((location.pathname.split('/').pop() || 'page.html'));
  const PAGE_TITLE = (CTX?.title || document.title || FILE_NAME).trim();
  const API_BASE = CTX?.apiBase || '';
  const SHARE_MODE = Boolean(CTX?.shareMode);
  const SHARE_URL = SHARE_MODE && CTX?.shareUrl ? new URL(CTX.shareUrl, location.origin).href : '';
  const STORAGE_KEY = 'doc_review_notes_v1:' + FILE_PATH;
  const LEGACY_KEY = 'amt_html_notes_v1:' + location.pathname;
  const CLIENT_ID_KEY = 'doc_review_client_id_v1';
  const AUTHOR_KEY = 'doc_review_author_v1';
  const TARGET_SEL = 'h1,h2,h3,h4,p,li,tr,blockquote,pre,figure,figcaption,.dr-code-line,.card,.pcard,.slot,.phase,.prim,svg g[class],svg g[id],button,a,input,select,textarea,label,[role="button"],[role="tab"],[role="checkbox"],[role="switch"],[role="radio"]';

  const getClientId = () => {
    try {
      let id = localStorage.getItem(CLIENT_ID_KEY);
      if (!id) {
        id = 'c_' + Math.random().toString(36).slice(2, 10) + Date.now().toString(36);
        localStorage.setItem(CLIENT_ID_KEY, id);
      }
      return id;
    } catch {
      return 'c_' + Math.random().toString(36).slice(2, 10);
    }
  };
  const CLIENT_ID = getClientId();
  const getSavedAuthor = () => {
    try { return localStorage.getItem(AUTHOR_KEY) || ''; } catch { return ''; }
  };
  const saveAuthor = (v) => {
    try { localStorage.setItem(AUTHOR_KEY, String(v || '').trim()); } catch {}
  };

  let notes = [];
  let storageOk = true;

  const notifyParent = () => {
    try {
      if (window.parent && window.parent !== window) {
        window.parent.postMessage({ type: 'doc-review:notes-changed', path: FILE_PATH, count: notes.length }, '*');
      }
    } catch {}
  };

  const loadNotes = async () => {
    if (CTX && FILE_PATH) {
      try {
        const res = await fetch(`${API_BASE}/api/notes?path=${encodeURIComponent(FILE_PATH)}`, { cache: 'no-store' });
        if (res.ok) {
          const data = await res.json();
          notes = Array.isArray(data.notes) ? data.notes : [];
          render();
          notifyParent();
          return;
        }
      } catch {}
    }
    try {
      const raw = localStorage.getItem(STORAGE_KEY) || localStorage.getItem(LEGACY_KEY);
      if (raw) notes = JSON.parse(raw);
    } catch {
      storageOk = false;
    }
    render();
  };

  const saveNotes = async () => {
    notifyParent();
    if (CTX && FILE_PATH && !SHARE_MODE) {
      try {
        await fetch(`${API_BASE}/api/notes`, {
          method: 'PUT',
          headers: { 'content-type': 'application/json' },
          body: JSON.stringify({ path: FILE_PATH, title: PAGE_TITLE, notes }),
        });
        return;
      } catch {}
    }
    if (!storageOk) return;
    try { localStorage.setItem(STORAGE_KEY, JSON.stringify(notes)); } catch { storageOk = false; }
  };

  const upsertRemoteComment = async (note) => {
    const res = await fetch(`${API_BASE}/api/comments`, {
      method: 'POST',
      headers: { 'content-type': 'application/json' },
      body: JSON.stringify({ path: FILE_PATH, title: PAGE_TITLE, clientId: CLIENT_ID, note }),
    });
    const data = await res.json();
    if (!res.ok) throw new Error(data.error || '保存失败');
    notes = Array.isArray(data.notes) ? data.notes : notes;
    notifyParent();
  };

  const deleteRemoteComment = async (id) => {
    const res = await fetch(`${API_BASE}/api/comments`, {
      method: 'DELETE',
      headers: { 'content-type': 'application/json' },
      body: JSON.stringify({ path: FILE_PATH, id, clientId: CLIENT_ID }),
    });
    const data = await res.json();
    if (!res.ok) throw new Error(data.error || '删除失败');
    notes = Array.isArray(data.notes) ? data.notes : notes;
    notifyParent();
  };

  const style = document.createElement('style');
  style.setAttribute('data-doc-review-annotator', '1');
  style.textContent = `
    .dr-ui,.dr-ui *{box-sizing:border-box;font-family:-apple-system,BlinkMacSystemFont,"PingFang SC","Hiragino Sans GB","Microsoft YaHei",sans-serif}
    .dr-bar{position:fixed;right:18px;bottom:18px;z-index:2147483000;display:flex;gap:5px;align-items:center;
      background:#18181b;color:#fafafa;padding:6px 9px;border-radius:999px;border:1px solid rgba(255,255,255,.12);
      box-shadow:0 8px 24px rgba(0,0,0,.24);font-size:13px}
    .dr-bar button{border:0;background:transparent;color:#fafafa;cursor:pointer;padding:4px 10px;border-radius:999px;font-size:13px;font-weight:600;transition:background .12s}
    .dr-bar button:hover{background:rgba(255,255,255,.14)}
    .dr-bar button.on{background:#d97706;color:#fff}
    .dr-bar .dr-copy{background:#3f3f46;color:#fff}
    .dr-bar .dr-copy:hover{background:#52525b}
    .dr-bar .dr-share-link{background:#2563eb;color:#fff}
    .dr-bar .dr-share-link:hover{background:#1d4ed8}
    .dr-sel-btn{position:fixed;z-index:2147483001;background:#18181b;color:#fafafa;border:1px solid rgba(255,255,255,.14);border-radius:999px;
      padding:5px 12px;font-size:12px;font-weight:700;cursor:pointer;box-shadow:0 4px 14px rgba(0,0,0,.24);display:none}
    .dr-hover{outline:2px dashed #d97706 !important;outline-offset:3px;background-color:rgba(245,158,11,.10) !important;cursor:crosshair !important}
    .dr-pop{position:fixed;z-index:2147483002;width:min(390px,92vw);background:#ffffff;color:#18181b;
      border:1px solid #d4d4d8;border-radius:12px;padding:14px;box-shadow:0 16px 40px rgba(0,0,0,.18);display:none}
    .dr-pop .dr-quote{font-size:12px;color:#52525b;background:#fef3c7;border-left:3px solid #d97706;padding:6px 9px;border-radius:6px;margin-bottom:9px;max-height:60px;overflow:hidden}
    .dr-pop .dr-author{width:100%;padding:6px 10px;border:1px solid #d4d4d8;border-radius:8px;font-size:13px;color:#18181b;background:#fff;margin-bottom:8px;outline:none;display:none}
    .dr-pop .dr-author:focus{border-color:#18181b}
    .dr-pop textarea{width:100%;min-height:86px;padding:8px 10px;border:1px solid #d4d4d8;border-radius:8px;font-size:14px;line-height:1.5;resize:vertical;color:#18181b;background:#fff;outline:none}
    .dr-pop textarea:focus{border-color:#18181b}
    .dr-pop .dr-act{display:flex;justify-content:flex-end;gap:8px;margin-top:9px}
    .dr-pop button{padding:5px 13px;border-radius:8px;border:1px solid #d4d4d8;background:#fff;color:#18181b;cursor:pointer;font-size:13px;font-weight:600}
    .dr-pop button:hover{background:#f4f4f5}
    .dr-pop button.pri{background:#18181b;border-color:#18181b;color:#fff}
    .dr-pop button.pri:hover{background:#27272a}
    .dr-drawer{position:fixed;top:0;right:0;bottom:0;width:min(390px,94vw);z-index:2147483001;background:#ffffff;color:#18181b;
      border-left:1px solid #e4e4e7;box-shadow:-12px 0 32px rgba(0,0,0,.14);display:none;flex-direction:column}
    .dr-drawer.open{display:flex}
    .dr-dh{display:flex;align-items:center;justify-content:space-between;padding:14px 16px;border-bottom:1px solid #e4e4e7;font-weight:700;font-size:15px}
    .dr-dh button{border:0;background:transparent;font-size:20px;cursor:pointer;color:#71717a;line-height:1}
    .dr-list{flex:1;overflow-y:auto;padding:12px 14px;display:flex;flex-direction:column;gap:10px}
    .dr-item{border:1px solid #e4e4e7;border-radius:10px;padding:10px 12px;background:#fafafa}
    .dr-item .dr-meta{font-size:12px;color:#b45309;font-weight:700;margin-bottom:4px}
    .dr-item .dr-q{font-size:12px;color:#52525b;margin-bottom:6px;border-left:2px solid #f59e0b;padding-left:7px}
    .dr-item .dr-txt{font-size:14px;white-space:pre-wrap;margin-bottom:8px;line-height:1.5}
    .dr-item .dr-ops{display:flex;gap:10px;font-size:12px}
    .dr-item .dr-ops button{border:0;background:transparent;color:#71717a;cursor:pointer;padding:0;text-decoration:underline}
    .dr-item .dr-ops button:hover{color:#18181b}
    .dr-df{padding:12px 14px;border-top:1px solid #e4e4e7;display:flex;flex-wrap:wrap;gap:7px}
    .dr-df button{padding:7px 11px;border-radius:8px;border:1px solid #d4d4d8;background:#fff;color:#18181b;cursor:pointer;font-size:12.5px;font-weight:600}
    .dr-df button:hover{background:#f4f4f5}
    .dr-df button.pri{background:#18181b;border-color:#18181b;color:#fff;flex:1}
    .dr-df button.pri:hover{background:#27272a}
    .dr-toast{position:fixed;right:20px;bottom:68px;z-index:2147483003;background:#18181b;color:#fafafa;
      border:1px solid rgba(255,255,255,.14);padding:7px 14px;border-radius:8px;font-size:13px;font-weight:600;display:none}
    @media(prefers-color-scheme:dark){
      .dr-pop,.dr-drawer{background:#18181b;color:#f4f4f5;border-color:#3f3f46}
      .dr-pop .dr-quote{background:rgba(245,158,11,.16);color:#fde68a;border-left-color:#f59e0b}
      .dr-item{background:#27272a;border-color:#3f3f46;color:#f4f4f5}
      .dr-item .dr-meta{color:#fbbf24}
      .dr-item .dr-q{color:#d4d4d8;border-left-color:#f59e0b}
      .dr-item .dr-ops button{color:#a1a1aa}
      .dr-item .dr-ops button:hover{color:#fafafa}
      .dr-pop textarea,.dr-pop .dr-author{background:#09090b;color:#f4f4f5;border-color:#3f3f46}
      .dr-pop textarea:focus,.dr-pop .dr-author:focus{border-color:#a1a1aa}
      .dr-pop button,.dr-df button{background:#27272a;color:#f4f4f5;border-color:#3f3f46}
      .dr-pop button:hover,.dr-df button:hover{background:#3f3f46}
      .dr-pop button.pri,.dr-df button.pri{background:#f4f4f5;border-color:#f4f4f5;color:#18181b}
      .dr-pop button.pri:hover,.dr-df button.pri:hover{background:#e4e4e7}
      .dr-dh,.dr-df{border-color:#3f3f46}
    }
  `;
  document.head.appendChild(style);

  const root = document.createElement('div');
  root.className = 'dr-ui';
  root.setAttribute('data-doc-review-annotator', '1');
  root.innerHTML = `
    <div class="dr-bar">
      <button type="button" class="dr-share-link" style="display:none" title="一键复制带凭证的分享链接">复制链接</button>
      <button type="button" class="dr-mode" title="快捷键 A">点选批注</button>
      <button type="button" class="dr-count">批注 (0)</button>
      <button type="button" class="dr-copy">复制 MD</button>
    </div>
    <button type="button" class="dr-sel-btn">+ 批注选中</button>
    <div class="dr-pop">
      <div class="dr-quote"></div>
      <input type="text" class="dr-author" placeholder="你的名字（可选，自动记住）" maxlength="40">
      <textarea placeholder="写下你的批注（Cmd+Enter 保存）"></textarea>
      <div class="dr-act">
        <button type="button" class="dr-cancel">取消</button>
        <button type="button" class="dr-save pri">保存</button>
      </div>
    </div>
    <div class="dr-drawer">
      <div class="dr-dh"><span>本页批注</span><button type="button" class="dr-close">&times;</button></div>
      <div class="dr-list"></div>
      <div class="dr-df">
        <button type="button" class="dr-clear">清空</button>
        <button type="button" class="dr-copy-clear" title="复制 Markdown 后立刻清空本页批注">复制并清空</button>
        <button type="button" class="dr-copy2 pri">复制 MD</button>
      </div>
    </div>
    <div class="dr-toast"></div>
  `;
  document.body.appendChild(root);

  const shareLinkBtn = root.querySelector('.dr-share-link');
  const modeBtn = root.querySelector('.dr-mode');
  const countBtn = root.querySelector('.dr-count');
  const copyBtn = root.querySelector('.dr-copy');
  const copyBtn2 = root.querySelector('.dr-copy2');
  const copyClearBtn = root.querySelector('.dr-copy-clear');
  const selBtn = root.querySelector('.dr-sel-btn');
  const pop = root.querySelector('.dr-pop');
  const quoteEl = root.querySelector('.dr-quote');
  const authorInput = root.querySelector('.dr-author');
  const ta = root.querySelector('textarea');
  const clearBtn = root.querySelector('.dr-clear');
  if (SHARE_MODE) {
    authorInput.style.display = 'block';
    clearBtn.style.display = 'none';
    copyClearBtn.style.display = 'none';
    if (SHARE_URL && window.parent === window) {
      shareLinkBtn.style.display = '';
    }
  }
  const drawer = root.querySelector('.dr-drawer');
  const listEl = root.querySelector('.dr-list');
  const toastEl = root.querySelector('.dr-toast');

  let pickMode = false;
  let hovered = null;
  let draft = null;

  const toast = (msg) => {
    toastEl.textContent = msg;
    toastEl.style.display = 'block';
    clearTimeout(toastEl._t);
    toastEl._t = setTimeout(() => { toastEl.style.display = 'none'; }, 1800);
  };

  const clip = (s, n = 76) => {
    const t = String(s || '').replace(/\s+/g, ' ').trim();
    return t.length > n ? t.slice(0, n) + '…' : t;
  };

  const findLine = (el) => {
    const node = el && el.nodeType === 1 ? el : el?.parentElement;
    const holder = node && node.closest ? node.closest('[data-line]') : null;
    return holder ? holder.getAttribute('data-line') || '' : '';
  };

  const findSection = (el) => {
    const node = el && el.nodeType === 1 ? el : el?.parentElement;
    const sec = node && node.closest ? node.closest('section') : null;
    if (sec) {
      const h = sec.querySelector('h1,h2,h3');
      if (h) return clip(h.textContent, 42);
    }
    const headings = Array.from(document.querySelectorAll('h1,h2,h3')).filter((h) => !h.closest('[data-doc-review-annotator], [data-doc-review-ui]'));
    let nearest = null;
    for (const h of headings) {
      if (!node || (h.compareDocumentPosition(node) & Node.DOCUMENT_POSITION_FOLLOWING) || h === node || h.contains(node)) {
        nearest = h;
      } else {
        break;
      }
    }
    return clip(nearest ? nearest.textContent : PAGE_TITLE, 42);
  };

  const buildMarkdown = () => {
    if (!notes.length) return '';
    const heading = PAGE_TITLE && PAGE_TITLE !== FILE_NAME ? `${FILE_NAME}（${PAGE_TITLE}）` : FILE_NAME;
    const lines = [`## 批注：${heading}`];
    if (FILE_PATH) lines.push(`> 文件：\`${FILE_PATH}\``);
    lines.push('');
    notes.forEach((n, i) => {
      const parts = [n.section || '正文'];
      if (n.line) parts.push('L' + n.line);
      if (n.author) parts.push(n.author);
      lines.push(`${i + 1}. **[${parts.join(' · ')}]** 「${n.quote}」`);
      String(n.comment || '').split('\n').forEach((l) => lines.push(`   > ${l}`));
      lines.push('');
    });
    return lines.join('\n').trim() + '\n';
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

  const copyMarkdown = async ({ clearAfter = false } = {}) => {
    const md = buildMarkdown();
    if (!md) { toast('还没有批注'); return; }
    const ok = await writeClipboard(md);
    if (!ok) {
      toast(clearAfter ? '复制失败，未清空批注' : '复制失败，请检查剪贴板权限');
      return;
    }
    const count = notes.length;
    if (clearAfter) {
      notes = [];
      await saveNotes();
      render();
      toast(`已复制 ${count} 条批注并清空`);
    } else {
      toast(`已复制 ${count} 条批注（Markdown）`);
    }
  };

  const render = () => {
    countBtn.textContent = `批注 (${notes.length})`;
    listEl.innerHTML = '';
    if (!notes.length) {
      listEl.innerHTML = '<div style="color:#71717a;font-size:13px;padding:12px 4px;line-height:1.6">划词选中文字，或点「点选批注」(快捷键 A) 后点击任意段落/块即可写批注。</div>';
      return;
    }
    notes.forEach((n, idx) => {
      const parts = [n.section || '正文'];
      if (n.line) parts.push('L' + n.line);
      if (n.author) parts.push(n.author);
      const canModify = !SHARE_MODE || (n.clientId && n.clientId === CLIENT_ID);
      const div = document.createElement('div');
      div.className = 'dr-item';
      div.innerHTML = `
        <div class="dr-meta"></div>
        <div class="dr-q"></div>
        <div class="dr-txt"></div>
        <div class="dr-ops"></div>
      `;
      div.querySelector('.dr-meta').textContent = `#${idx + 1} · ${parts.join(' · ')}`;
      div.querySelector('.dr-q').textContent = `「${n.quote}」`;
      div.querySelector('.dr-txt').textContent = n.comment;
      const ops = div.querySelector('.dr-ops');
      if (canModify) {
        const editBtn = document.createElement('button');
        editBtn.type = 'button';
        editBtn.textContent = '编辑';
        editBtn.onclick = () => openPop({ ...n, idx }, window.innerWidth / 2 - 195, 120);
        const delBtn = document.createElement('button');
        delBtn.type = 'button';
        delBtn.textContent = '删除';
        delBtn.onclick = async () => {
          if (SHARE_MODE && CTX) {
            try { await deleteRemoteComment(n.id); render(); toast('已删除'); } catch (e) { toast(e.message || '删除失败'); }
          } else {
            notes.splice(idx, 1); saveNotes(); render();
          }
        };
        ops.appendChild(editBtn);
        ops.appendChild(delBtn);
      }
      listEl.appendChild(div);
    });
  };

  const openPop = (info, x, y) => {
    draft = info;
    const loc = info.line ? `${info.section || '正文'} · L${info.line}` : (info.section || '正文');
    quoteEl.textContent = `[${loc}] 「${info.quote}」`;
    if (SHARE_MODE) authorInput.value = info.author || getSavedAuthor();
    ta.value = info.comment || '';
    pop.style.left = Math.max(12, Math.min(x, window.innerWidth - 402)) + 'px';
    pop.style.top = Math.max(12, Math.min(y, window.innerHeight - 255)) + 'px';
    pop.style.display = 'block';
    ta.focus();
  };

  const closePop = () => { pop.style.display = 'none'; draft = null; };

  const commitPop = async () => {
    const comment = ta.value.trim();
    if (!comment || !draft) { closePop(); return; }
    const author = SHARE_MODE ? authorInput.value.trim() : (draft.author || '');
    if (SHARE_MODE && author) saveAuthor(author);

    if (SHARE_MODE && CTX) {
      const payload = typeof draft.idx === 'number'
        ? { ...notes[draft.idx], comment, author, clientId: CLIENT_ID }
        : {
            id: `${Date.now()}-${Math.random().toString(36).slice(2, 7)}`,
            section: draft.section,
            line: draft.line || '',
            quote: draft.quote,
            comment,
            author,
            clientId: CLIENT_ID,
            updatedAt: new Date().toISOString(),
          };
      try {
        await upsertRemoteComment(payload);
        render();
        closePop();
        toast('批注已保存');
      } catch (e) {
        toast(e.message || '保存失败');
      }
      return;
    }

    if (typeof draft.idx === 'number') {
      notes[draft.idx].comment = comment;
      notes[draft.idx].updatedAt = new Date().toISOString();
    } else {
      notes.push({
        id: `${Date.now()}-${Math.random().toString(36).slice(2, 7)}`,
        section: draft.section,
        line: draft.line || '',
        quote: draft.quote,
        comment,
        author,
        clientId: CLIENT_ID,
        updatedAt: new Date().toISOString(),
      });
    }
    saveNotes();
    render();
    closePop();
    toast('批注已保存');
  };

  const setPickMode = (v) => {
    pickMode = v;
    window.__docReviewPickMode = pickMode;
    document.documentElement.toggleAttribute('data-dr-pick-mode', pickMode);
    modeBtn.classList.toggle('on', pickMode);
    if (!pickMode && hovered) { hovered.classList.remove('dr-hover'); hovered = null; }
  };

  shareLinkBtn.onclick = async () => {
    if (!SHARE_URL) return;
    const ok = await writeClipboard(SHARE_URL);
    if (ok) toast('已复制分享链接');
    else window.prompt('复制分享链接：', SHARE_URL);
  };
  modeBtn.onclick = () => setPickMode(!pickMode);
  countBtn.onclick = () => drawer.classList.toggle('open');
  root.querySelector('.dr-close').onclick = () => drawer.classList.remove('open');
  root.querySelector('.dr-cancel').onclick = closePop;
  root.querySelector('.dr-save').onclick = commitPop;
  root.querySelector('.dr-clear').onclick = () => {
    if (!notes.length) return;
    notes = [];
    saveNotes();
    render();
    toast('已清空本页批注');
  };
  copyBtn.onclick = () => copyMarkdown();
  copyBtn2.onclick = () => copyMarkdown();
  copyClearBtn.onclick = () => copyMarkdown({ clearAfter: true });

  ta.addEventListener('keydown', (e) => {
    if ((e.metaKey || e.ctrlKey) && e.key === 'Enter') { e.preventDefault(); commitPop(); }
    if (e.key === 'Escape') closePop();
  });

  document.addEventListener('keydown', (e) => {
    if (e.target && /^(INPUT|TEXTAREA)$/.test(e.target.tagName)) return;
    if (document.documentElement.hasAttribute('data-dr-lightbox-open')) return;
    if (e.key === 'a' || e.key === 'A') setPickMode(!pickMode);
    if (e.key === 'Escape') {
      setPickMode(false);
      closePop();
      drawer.classList.remove('open');
      selBtn.style.display = 'none';
    }
  });

  const asEl = (n) => (n && n.nodeType === 1 ? n : n?.parentElement || null);
  const isAnnotatorUi = (target) => {
    const el = asEl(target);
    return Boolean(el && el.closest && el.closest('[data-doc-review-annotator], [data-doc-review-ui]'));
  };
  const pickTarget = (target) => {
    const el = asEl(target);
    if (!el || isAnnotatorUi(el) || !el.closest) return null;
    const t = el.closest(TARGET_SEL);
    if (t && t.tagName && t.tagName.toLowerCase() === 'g') {
      const btn = t.closest('button,a,[role="button"],[role="tab"]');
      if (btn && !isAnnotatorUi(btn)) return btn;
    }
    return t;
  };
  const extractQuote = (el) => {
    if (!el) return '';
    const tag = String(el.tagName || '').toUpperCase();
    const text = tag === 'INPUT' || tag === 'SELECT' || tag === 'TEXTAREA'
      ? ''
      : String(el.textContent || '').trim();
    const labelText = (() => {
      const labels = el.labels && el.labels.length ? Array.from(el.labels) : [];
      if (!labels.length && el.id && document.querySelector) {
        const esc = typeof CSS !== 'undefined' && CSS.escape ? CSS.escape(el.id) : String(el.id).replace(/"/g, '\\"');
        const found = document.querySelector(`label[for="${esc}"]`);
        if (found) labels.push(found);
      }
      if (!labels.length && el.closest) {
        const wrap = el.closest('label');
        if (wrap && wrap !== el) labels.push(wrap);
      }
      return labels.map((lb) => {
        const clone = lb.cloneNode ? lb.cloneNode(true) : lb;
        if (clone.querySelectorAll) {
          clone.querySelectorAll('select,textarea,input,button').forEach((n) => n.remove());
        }
        return String(clone.textContent || '').trim();
      }).filter(Boolean).join(' ');
    })();
    const selectedText = tag === 'SELECT' && el.options && el.selectedIndex >= 0
      ? String(el.options[el.selectedIndex]?.textContent || '').trim()
      : '';
    const val = tag === 'INPUT' && String(el.type || '').toLowerCase() === 'password'
      ? ''
      : String(selectedText || el.value || '').trim();
    return clip(
      text ||
      labelText ||
      el.getAttribute?.('aria-label') ||
      el.getAttribute?.('title') ||
      el.getAttribute?.('placeholder') ||
      val ||
      el.getAttribute?.('name') ||
      el.tagName ||
      ''
    );
  };

  document.addEventListener('mousemove', (e) => {
    if (!pickMode) return;
    if (isAnnotatorUi(e.target)) {
      if (hovered) { hovered.classList.remove('dr-hover'); hovered = null; }
      return;
    }
    const t = pickTarget(e.target);
    if (hovered && hovered !== t) hovered.classList.remove('dr-hover');
    hovered = t;
    if (hovered) hovered.classList.add('dr-hover');
  }, true);

  const blockPickInteraction = (e) => {
    if (!pickMode) return;
    if (isAnnotatorUi(e.target)) return;
    e.preventDefault();
    e.stopPropagation();
    if (e.stopImmediatePropagation) e.stopImmediatePropagation();
  };
  document.addEventListener('pointerdown', blockPickInteraction, true);
  document.addEventListener('mousedown', blockPickInteraction, true);
  document.addEventListener('submit', blockPickInteraction, true);

  document.addEventListener('click', (e) => {
    if (!pickMode) return;
    if (isAnnotatorUi(e.target)) return;
    const t = pickTarget(e.target);
    if (!t) return;
    e.preventDefault();
    e.stopPropagation();
    if (e.stopImmediatePropagation) e.stopImmediatePropagation();
    const quote = extractQuote(t);
    setPickMode(false);
    openPop({ section: findSection(t), line: findLine(t), quote }, e.clientX + 10, e.clientY + 10);
  }, true);

  document.addEventListener('mouseup', (e) => {
    if (pickMode) return;
    if (isAnnotatorUi(e.target)) return;
    setTimeout(() => {
      const sel = window.getSelection();
      const txt = sel ? sel.toString().trim() : '';
      if (!txt || txt.length < 2) { selBtn.style.display = 'none'; return; }
      const rect = sel.getRangeAt(0).getBoundingClientRect();
      selBtn.style.left = Math.max(12, Math.min(rect.right - 20, window.innerWidth - 120)) + 'px';
      selBtn.style.top = Math.max(12, rect.top - 36) + 'px';
      selBtn.style.display = 'block';
      selBtn._pending = {
        section: findSection(sel.anchorNode),
        line: findLine(sel.anchorNode),
        quote: clip(txt, 100),
        x: rect.left,
        y: rect.bottom + 8,
      };
    }, 10);
  });

  selBtn.onclick = () => {
    const p = selBtn._pending;
    selBtn.style.display = 'none';
    if (!p) return;
    openPop({ section: p.section, line: p.line, quote: p.quote }, p.x, p.y);
  };

  window.addEventListener('message', (e) => {
    if (e.data && e.data.type === 'doc-review:reload-notes') {
      loadNotes();
    }
  });

  loadNotes();
})();
