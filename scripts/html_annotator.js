(() => {
  if (window.__amtHtmlAnnotatorLoaded) return;
  window.__amtHtmlAnnotatorLoaded = true;

  const FILE_NAME = decodeURIComponent((location.pathname.split('/').pop() || 'page.html'));
  const PAGE_TITLE = (document.title || FILE_NAME).trim();
  const STORAGE_KEY = 'amt_html_notes_v1:' + location.pathname;
  const TARGET_SEL = 'h1,h2,h3,p,li,tr,figure,figcaption,.card,.pcard,.slot,.phase,.prim,svg g.new,svg g.own,svg g.perm,svg g.ext,svg g.mem,svg g.ttl,svg g.shared';

  let notes = [];
  let storageOk = true;
  try {
    const raw = localStorage.getItem(STORAGE_KEY);
    if (raw) notes = JSON.parse(raw);
  } catch {
    storageOk = false;
  }
  const saveNotes = () => {
    if (!storageOk) return;
    try { localStorage.setItem(STORAGE_KEY, JSON.stringify(notes)); } catch { storageOk = false; }
  };

  const style = document.createElement('style');
  style.setAttribute('data-amt-annotator', '1');
  style.textContent = `
    .amt-ui,.amt-ui *{box-sizing:border-box;font-family:-apple-system,BlinkMacSystemFont,"PingFang SC","Microsoft YaHei",sans-serif}
    .amt-bar{position:fixed;right:18px;bottom:18px;z-index:2147483000;display:flex;gap:6px;align-items:center;
      background:#111;color:#fff;padding:6px 10px;border-radius:999px;box-shadow:0 8px 24px rgba(0,0,0,.28);font-size:13px}
    .amt-bar button{border:0;background:transparent;color:#fff;cursor:pointer;padding:4px 9px;border-radius:999px;font-size:13px;font-weight:600}
    .amt-bar button:hover{background:rgba(255,255,255,.14)}
    .amt-bar button.on{background:#00a86b;color:#fff}
    .amt-bar .amt-copy{background:#00a86b;color:#fff}
    .amt-bar .amt-copy:hover{background:#00915c}
    .amt-sel-btn{position:fixed;z-index:2147483001;background:#111;color:#fff;border:0;border-radius:999px;
      padding:5px 12px;font-size:12px;font-weight:700;cursor:pointer;box-shadow:0 4px 14px rgba(0,0,0,.28);display:none}
    .amt-hover{outline:2px dashed #00a86b !important;outline-offset:3px;cursor:crosshair !important}
    .amt-marked{outline:2px solid #00a86b !important;outline-offset:2px}
    .amt-pop{position:fixed;z-index:2147483002;width:min(380px,92vw);background:#fff;color:#111;
      border:1.5px solid #111;border-radius:12px;padding:14px;box-shadow:0 16px 40px rgba(0,0,0,.25);display:none}
    .amt-pop .amt-quote{font-size:12px;color:#555;background:#f4f3f0;padding:6px 8px;border-radius:6px;margin-bottom:8px;max-height:56px;overflow:hidden}
    .amt-pop textarea{width:100%;min-height:84px;padding:8px;border:1px solid #ccc;border-radius:8px;font-size:14px;resize:vertical;color:#111;background:#fff}
    .amt-pop .amt-act{display:flex;justify-content:flex-end;gap:8px;margin-top:8px}
    .amt-pop button{padding:5px 12px;border-radius:8px;border:1px solid #ccc;background:#fff;color:#111;cursor:pointer;font-size:13px;font-weight:600}
    .amt-pop button.pri{background:#00a86b;border-color:#00a86b;color:#fff}
    .amt-drawer{position:fixed;top:0;right:0;bottom:0;width:min(380px,94vw);z-index:2147483001;background:#fff;color:#111;
      border-left:1.5px solid #ddd;box-shadow:-12px 0 32px rgba(0,0,0,.18);display:none;flex-direction:column}
    .amt-drawer.open{display:flex}
    .amt-dh{display:flex;align-items:center;justify-content:space-between;padding:14px 16px;border-bottom:1px solid #e5e5e5;font-weight:800;font-size:15px}
    .amt-dh button{border:0;background:transparent;font-size:18px;cursor:pointer;color:#555}
    .amt-list{flex:1;overflow-y:auto;padding:12px 14px;display:flex;flex-direction:column;gap:10px}
    .amt-item{border:1px solid #e2e2e2;border-radius:10px;padding:10px 12px;background:#fafafa}
    .amt-item .amt-meta{font-size:12px;color:#00a86b;font-weight:700;margin-bottom:4px}
    .amt-item .amt-q{font-size:12px;color:#555;margin-bottom:6px}
    .amt-item .amt-txt{font-size:14px;white-space:pre-wrap;margin-bottom:8px}
    .amt-item .amt-ops{display:flex;gap:8px;font-size:12px}
    .amt-item .amt-ops button{border:0;background:transparent;color:#555;cursor:pointer;padding:0;text-decoration:underline}
    .amt-df{padding:12px 14px;border-top:1px solid #e5e5e5;display:flex;gap:8px;justify-content:space-between}
    .amt-df button{padding:7px 12px;border-radius:8px;border:1px solid #ccc;background:#fff;color:#111;cursor:pointer;font-size:13px;font-weight:600}
    .amt-df button.pri{background:#00a86b;border-color:#00a86b;color:#fff;flex:1}
    .amt-toast{position:fixed;right:20px;bottom:68px;z-index:2147483003;background:#00a86b;color:#fff;
      padding:7px 14px;border-radius:8px;font-size:13px;font-weight:600;display:none}
    @media(prefers-color-scheme:dark){
      .amt-pop,.amt-drawer{background:#0b1f16;color:#e8efe9;border-color:#2a4034}
      .amt-pop .amt-quote,.amt-item{background:#122b20;color:#c9d8cf;border-color:#2a4034}
      .amt-pop textarea{background:#06150e;color:#e8efe9;border-color:#2a4034}
      .amt-pop button,.amt-df button{background:#122b20;color:#e8efe9;border-color:#2a4034}
      .amt-dh,.amt-df{border-color:#2a4034}
    }
  `;
  document.head.appendChild(style);

  const root = document.createElement('div');
  root.className = 'amt-ui';
  root.setAttribute('data-amt-annotator', '1');
  root.innerHTML = `
    <div class="amt-bar">
      <button type="button" class="amt-mode" title="快捷键 A">点选批注</button>
      <button type="button" class="amt-count">批注 (0)</button>
      <button type="button" class="amt-copy">复制 MD</button>
    </div>
    <button type="button" class="amt-sel-btn">+ 批注选中</button>
    <div class="amt-pop">
      <div class="amt-quote"></div>
      <textarea placeholder="写下你的批注（Cmd+Enter 保存）"></textarea>
      <div class="amt-act">
        <button type="button" class="amt-cancel">取消</button>
        <button type="button" class="amt-save pri">保存</button>
      </div>
    </div>
    <div class="amt-drawer">
      <div class="amt-dh"><span>本页批注</span><button type="button" class="amt-close">&times;</button></div>
      <div class="amt-list"></div>
      <div class="amt-df">
        <button type="button" class="amt-clear">清空</button>
        <button type="button" class="amt-copy2 pri">复制全部批注 Markdown</button>
      </div>
    </div>
    <div class="amt-toast"></div>
  `;
  document.body.appendChild(root);

  const modeBtn = root.querySelector('.amt-mode');
  const countBtn = root.querySelector('.amt-count');
  const copyBtn = root.querySelector('.amt-copy');
  const copyBtn2 = root.querySelector('.amt-copy2');
  const selBtn = root.querySelector('.amt-sel-btn');
  const pop = root.querySelector('.amt-pop');
  const quoteEl = root.querySelector('.amt-quote');
  const ta = root.querySelector('textarea');
  const drawer = root.querySelector('.amt-drawer');
  const listEl = root.querySelector('.amt-list');
  const toastEl = root.querySelector('.amt-toast');

  let pickMode = false;
  let hovered = null;
  let draft = null;

  const toast = (msg) => {
    toastEl.textContent = msg;
    toastEl.style.display = 'block';
    clearTimeout(toastEl._t);
    toastEl._t = setTimeout(() => { toastEl.style.display = 'none'; }, 1800);
  };

  const clip = (s, n = 72) => {
    const t = String(s || '').replace(/\s+/g, ' ').trim();
    return t.length > n ? t.slice(0, n) + '…' : t;
  };

  const findSection = (el) => {
    const sec = el && el.closest ? el.closest('section') : null;
    const h = sec ? sec.querySelector('h2,h1') : document.querySelector('h1');
    return clip(h ? h.textContent : PAGE_TITLE, 40);
  };

  const buildMarkdown = () => {
    if (!notes.length) return '';
    const lines = [`## 批注：${FILE_NAME}（${PAGE_TITLE}）`, ''];
    notes.forEach((n, i) => {
      lines.push(`${i + 1}. **[${n.section}]** 「${n.quote}」`);
      n.comment.split('\n').forEach(l => lines.push(`   > ${l}`));
      lines.push('');
    });
    return lines.join('\n').trim() + '\n';
  };

  const copyMarkdown = async () => {
    const md = buildMarkdown();
    if (!md) { toast('还没有批注'); return; }
    try {
      if (navigator.clipboard && navigator.clipboard.writeText) {
        await navigator.clipboard.writeText(md);
      } else {
        throw new Error('fallback');
      }
    } catch {
      const tmp = document.createElement('textarea');
      tmp.value = md;
      tmp.style.position = 'fixed';
      tmp.style.opacity = '0';
      document.body.appendChild(tmp);
      tmp.select();
      document.execCommand('copy');
      tmp.remove();
    }
    toast(`已复制 ${notes.length} 条批注（Markdown）`);
  };

  const render = () => {
    countBtn.textContent = `批注 (${notes.length})`;
    listEl.innerHTML = '';
    if (!notes.length) {
      listEl.innerHTML = '<div style="color:#888;font-size:13px;padding:12px 4px">划词选中文字，或点「点选批注」(快捷键 A) 后点击任意块即可写批注。</div>';
      return;
    }
    notes.forEach((n, idx) => {
      const div = document.createElement('div');
      div.className = 'amt-item';
      div.innerHTML = `
        <div class="amt-meta">#${idx + 1} · ${n.section.replace(/</g, '&lt;')}</div>
        <div class="amt-q">「${n.quote.replace(/</g, '&lt;')}」</div>
        <div class="amt-txt"></div>
        <div class="amt-ops"><button type="button" data-op="edit">编辑</button><button type="button" data-op="del">删除</button></div>
      `;
      div.querySelector('.amt-txt').textContent = n.comment;
      div.querySelector('[data-op=edit]').onclick = () => openPop({ ...n, idx }, window.innerWidth / 2 - 190, 120);
      div.querySelector('[data-op=del]').onclick = () => { notes.splice(idx, 1); saveNotes(); render(); };
      listEl.appendChild(div);
    });
  };

  const openPop = (info, x, y) => {
    draft = info;
    quoteEl.textContent = `[${info.section}] 「${info.quote}」`;
    ta.value = info.comment || '';
    pop.style.left = Math.max(12, Math.min(x, window.innerWidth - 392)) + 'px';
    pop.style.top = Math.max(12, Math.min(y, window.innerHeight - 230)) + 'px';
    pop.style.display = 'block';
    ta.focus();
  };

  const closePop = () => { pop.style.display = 'none'; draft = null; };

  const commitPop = () => {
    const comment = ta.value.trim();
    if (!comment || !draft) { closePop(); return; }
    if (typeof draft.idx === 'number') {
      notes[draft.idx].comment = comment;
    } else {
      notes.push({ id: Date.now(), section: draft.section, quote: draft.quote, comment });
    }
    saveNotes();
    render();
    closePop();
    toast('批注已保存');
  };

  const setPickMode = (v) => {
    pickMode = v;
    modeBtn.classList.toggle('on', pickMode);
    if (!pickMode && hovered) { hovered.classList.remove('amt-hover'); hovered = null; }
  };

  modeBtn.onclick = () => setPickMode(!pickMode);
  countBtn.onclick = () => drawer.classList.toggle('open');
  root.querySelector('.amt-close').onclick = () => drawer.classList.remove('open');
  root.querySelector('.amt-cancel').onclick = closePop;
  root.querySelector('.amt-save').onclick = commitPop;
  root.querySelector('.amt-clear').onclick = () => {
    if (!notes.length) return;
    notes = []; saveNotes(); render(); toast('已清空本页批注');
  };
  copyBtn.onclick = copyMarkdown;
  copyBtn2.onclick = copyMarkdown;

  ta.addEventListener('keydown', (e) => {
    if ((e.metaKey || e.ctrlKey) && e.key === 'Enter') { e.preventDefault(); commitPop(); }
    if (e.key === 'Escape') closePop();
  });

  document.addEventListener('keydown', (e) => {
    if (e.target && /^(INPUT|TEXTAREA)$/.test(e.target.tagName)) return;
    if (e.key === 'a' || e.key === 'A') setPickMode(!pickMode);
    if (e.key === 'Escape') { setPickMode(false); closePop(); drawer.classList.remove('open'); selBtn.style.display = 'none'; }
  });

  document.addEventListener('mousemove', (e) => {
    if (!pickMode) return;
    if (e.target.closest && e.target.closest('[data-amt-annotator]')) return;
    const t = e.target.closest ? e.target.closest(TARGET_SEL) : null;
    if (t !== hovered) {
      if (hovered) hovered.classList.remove('amt-hover');
      hovered = t;
      if (hovered) hovered.classList.add('amt-hover');
    }
  }, true);

  document.addEventListener('click', (e) => {
    if (!pickMode) return;
    if (e.target.closest && e.target.closest('[data-amt-annotator]')) return;
    const t = e.target.closest ? e.target.closest(TARGET_SEL) : null;
    if (!t) return;
    e.preventDefault();
    e.stopPropagation();
    openPop({ section: findSection(t), quote: clip(t.textContent) }, e.clientX + 10, e.clientY + 10);
    setPickMode(false);
  }, true);

  document.addEventListener('mouseup', (e) => {
    if (pickMode || (e.target.closest && e.target.closest('[data-amt-annotator]'))) return;
    const sel = window.getSelection();
    const text = sel ? sel.toString().trim() : '';
    if (text.length >= 2) {
      const anchor = sel.anchorNode && (sel.anchorNode.nodeType === 1 ? sel.anchorNode : sel.anchorNode.parentElement);
      selBtn._pending = { section: findSection(anchor), quote: clip(text, 90), x: e.clientX, y: e.clientY };
      selBtn.style.left = Math.max(10, Math.min(e.clientX + 8, window.innerWidth - 110)) + 'px';
      selBtn.style.top = Math.max(10, e.clientY - 34) + 'px';
      selBtn.style.display = 'block';
    } else {
      selBtn.style.display = 'none';
    }
  });

  selBtn.onclick = () => {
    const p = selBtn._pending;
    selBtn.style.display = 'none';
    if (p) openPop({ section: p.section, quote: p.quote }, p.x, p.y + 10);
  };

  render();
})();
