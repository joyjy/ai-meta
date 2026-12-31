(() => {
  if (window.__docReviewLightboxLoaded) return;
  window.__docReviewLightboxLoaded = true;

  const MIN_SCALE = 0.25;
  const MAX_SCALE = 6.0;
  const ZOOM_STEP = 1.25;
  const EXPAND_ICON_SVG =
    '<svg class="dr-zoom-icon" viewBox="0 0 16 16" width="13" height="13" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">' +
    '<path d="M10 2h4v4M6 14H2v-4M14 2l-4.5 4.5M2 14l4.5-4.5"/>' +
    '</svg>';

  let svgUid = 0;

  const clamp = (v, min, max) => Math.max(min, Math.min(max, v));
  const isPickMode = () =>
    document.documentElement.hasAttribute('data-dr-pick-mode') || Boolean(window.__docReviewPickMode);
  const hasTextSelection = () => {
    try {
      const sel = window.getSelection ? window.getSelection() : null;
      return Boolean(sel && sel.toString().trim().length > 0);
    } catch {
      return false;
    }
  };
  const escapeRegExp = (s) => String(s).replace(/[.*+?^${}()|[\]\\]/g, '\\$&');

  const parseViewBox = (svg) => {
    const raw = svg.getAttribute('viewBox');
    if (!raw) return null;
    const nums = raw.trim().split(/[\s,]+/).map(Number);
    if (nums.length === 4 && nums.every(Number.isFinite) && nums[2] > 0 && nums[3] > 0) {
      return { x: nums[0], y: nums[1], width: nums[2], height: nums[3] };
    }
    return null;
  };

  const measureSvg = (svg) => {
    const vb = parseViewBox(svg);
    if (vb) return { width: vb.width, height: vb.height, hasViewBox: true };
    const rect = svg.getBoundingClientRect ? svg.getBoundingClientRect() : null;
    if (rect && rect.width > 0 && rect.height > 0) {
      return { width: rect.width, height: rect.height, hasViewBox: false };
    }
    try {
      const box = svg.getBBox();
      if (box && box.width > 0 && box.height > 0) {
        return { width: box.width, height: box.height, hasViewBox: false, x: box.x, y: box.y };
      }
    } catch {}
    const attrW = parseFloat(svg.getAttribute('width') || '');
    const attrH = parseFloat(svg.getAttribute('height') || '');
    return {
      width: Number.isFinite(attrW) && attrW > 0 ? attrW : 800,
      height: Number.isFinite(attrH) && attrH > 0 ? attrH : 500,
      hasViewBox: false,
    };
  };

  const remapCloneIds = (svgClone, prefix) => {
    const idMap = new Map();
    const withIds = [];
    if (svgClone.hasAttribute('id')) withIds.push(svgClone);
    svgClone.querySelectorAll('[id]').forEach((el) => withIds.push(el));

    for (const el of withIds) {
      const oldId = el.getAttribute('id');
      if (!oldId || idMap.has(oldId)) continue;
      const newId = prefix + oldId;
      idMap.set(oldId, newId);
      el.setAttribute('id', newId);
    }
    if (!idMap.size) return;

    const entries = Array.from(idMap.entries()).sort((a, b) => b[0].length - a[0].length);
    const replaceUrlRefs = (val) => {
      let out = val;
      for (const [oldId, newId] of entries) {
        if (out.includes(oldId)) {
          const re = new RegExp(`url\\((['"]?)#${escapeRegExp(oldId)}\\1\\)`, 'g');
          out = out.replace(re, `url(#${newId})`);
        }
      }
      return out;
    };

    svgClone.querySelectorAll('style').forEach((styleEl) => {
      let css = styleEl.textContent || '';
      for (const [oldId, newId] of entries) {
        if (!css.includes(oldId)) continue;
        const hashRe = new RegExp(`#${escapeRegExp(oldId)}(?![A-Za-z0-9_-])`, 'g');
        css = css.replace(hashRe, `#${newId}`);
      }
      css = replaceUrlRefs(css);
      styleEl.textContent = css;
    });

    const refAttrs = ['marker-start', 'marker-mid', 'marker-end', 'fill', 'stroke', 'clip-path', 'filter', 'mask', 'style'];
    const allNodes = [svgClone, ...svgClone.querySelectorAll('*')];
    for (const node of allNodes) {
      for (const attr of refAttrs) {
        const val = node.getAttribute(attr);
        if (val && val.includes('#')) {
          const next = replaceUrlRefs(val);
          if (next !== val) node.setAttribute(attr, next);
        }
      }
      for (const hrefAttr of ['href', 'xlink:href']) {
        const val = node.getAttribute(hrefAttr);
        if (val && val.startsWith('#')) {
          const oldId = val.slice(1);
          if (idMap.has(oldId)) node.setAttribute(hrefAttr, `#${idMap.get(oldId)}`);
        }
      }
    }
  };

  const cloneMermaidSvg = (origSvg) => {
    const dim = measureSvg(origSvg);
    const clone = origSvg.cloneNode(true);
    svgUid += 1;
    remapCloneIds(clone, `dr-lb-${svgUid}-`);
    if (!dim.hasViewBox) {
      const vx = Number.isFinite(dim.x) ? dim.x : 0;
      const vy = Number.isFinite(dim.y) ? dim.y : 0;
      clone.setAttribute('viewBox', `${vx} ${vy} ${dim.width} ${dim.height}`);
    }
    clone.setAttribute('width', '100%');
    clone.setAttribute('height', '100%');
    clone.style.width = '100%';
    clone.style.height = '100%';
    clone.style.maxWidth = 'none';
    clone.style.maxHeight = 'none';
    clone.style.display = 'block';
    return { node: clone, naturalW: dim.width, naturalH: dim.height };
  };

  // Build singleton Lightbox DOM
  const overlay = document.createElement('div');
  overlay.className = 'dr-lb-overlay';
  overlay.setAttribute('data-doc-review-ui', '1');
  overlay.setAttribute('role', 'dialog');
  overlay.setAttribute('aria-modal', 'true');
  overlay.setAttribute('aria-label', '图表放大预览');
  overlay.hidden = true;
  overlay.innerHTML = `
    <div class="dr-lb-stage">
      <div class="dr-lb-item"></div>
    </div>
    <div class="dr-lb-bar" data-doc-review-ui="1">
      <button type="button" class="dr-lb-btn" data-act="out" title="缩小 (-)" aria-label="缩小">&minus;</button>
      <span class="dr-lb-pct" title="当前缩放比例">100%</span>
      <button type="button" class="dr-lb-btn" data-act="in" title="放大 (+)" aria-label="放大">+</button>
      <span class="dr-lb-sep" aria-hidden="true"></span>
      <button type="button" class="dr-lb-btn dr-lb-text" data-act="fit" title="适应屏幕 (0)">适应屏幕</button>
      <button type="button" class="dr-lb-btn dr-lb-text" data-act="actual" title="原始尺寸 (1)">1:1</button>
      <span class="dr-lb-sep" aria-hidden="true"></span>
      <button type="button" class="dr-lb-btn dr-lb-close" data-act="close" title="关闭 (Esc)" aria-label="关闭">&times;</button>
    </div>
    <div class="dr-lb-hint" aria-hidden="true">滚轮缩放 · 拖拽平移 · 双击切换 · Esc 关闭</div>
  `;
  document.body.appendChild(overlay);

  const stage = overlay.querySelector('.dr-lb-stage');
  const itemEl = overlay.querySelector('.dr-lb-item');
  const pctEl = overlay.querySelector('.dr-lb-pct');
  const barEl = overlay.querySelector('.dr-lb-bar');

  let isOpen = false;
  let naturalW = 800;
  let naturalH = 600;
  let scale = 1;
  let fitScale = 1;
  let tx = 0;
  let ty = 0;
  let prevBodyOverflow = '';

  const computeFitScale = () => {
    const vw = window.innerWidth || 1200;
    const vh = window.innerHeight || 800;
    const padX = Math.min(56, vw * 0.06);
    const padY = 92;
    const availW = Math.max(120, vw - padX * 2);
    const availH = Math.max(120, vh - padY * 2);
    const raw = Math.min(availW / naturalW, availH / naturalH);
    return clamp(raw, MIN_SCALE, Math.min(MAX_SCALE, 3.0));
  };

  const applyTransform = () => {
    const w = naturalW * scale;
    const h = naturalH * scale;
    itemEl.style.width = `${w}px`;
    itemEl.style.height = `${h}px`;
    itemEl.style.transform = `translate3d(${tx}px, ${ty}px, 0)`;
    pctEl.textContent = `${Math.round(scale * 100)}%`;
  };

  const centerAtScale = (targetScale) => {
    const vw = window.innerWidth || 1200;
    const vh = window.innerHeight || 800;
    scale = clamp(targetScale, MIN_SCALE, MAX_SCALE);
    tx = (vw - naturalW * scale) / 2;
    ty = (vh - naturalH * scale) / 2;
    applyTransform();
  };

  const fitToScreen = () => {
    fitScale = computeFitScale();
    centerAtScale(fitScale);
  };

  const zoomAt = (nextScale, cx, cy) => {
    const clamped = clamp(nextScale, MIN_SCALE, MAX_SCALE);
    if (Math.abs(clamped - scale) < 1e-4) return;
    const ratio = clamped / scale;
    tx = cx - (cx - tx) * ratio;
    ty = cy - (cy - ty) * ratio;
    scale = clamped;
    applyTransform();
  };

  const openLightbox = ({ node, width, height, kind }) => {
    naturalW = Math.max(1, Number(width) || 800);
    naturalH = Math.max(1, Number(height) || 600);
    itemEl.innerHTML = '';
    itemEl.className = `dr-lb-item dr-lb-${kind}`;
    itemEl.appendChild(node);

    if (!isOpen) {
      prevBodyOverflow = document.body.style.overflow;
      document.body.style.overflow = 'hidden';
      document.documentElement.setAttribute('data-dr-lightbox-open', '1');
      overlay.hidden = false;
      isOpen = true;
    }
    fitToScreen();
  };

  const closeLightbox = () => {
    if (!isOpen) return;
    isOpen = false;
    overlay.hidden = true;
    itemEl.innerHTML = '';
    document.body.style.overflow = prevBodyOverflow;
    document.documentElement.removeAttribute('data-dr-lightbox-open');
  };

  const openMermaid = (svg) => {
    if (!svg) return;
    const { node, naturalW: w, naturalH: h } = cloneMermaidSvg(svg);
    openLightbox({ node, width: w, height: h, kind: 'svg' });
  };

  const openImage = (origImg) => {
    if (!origImg) return;
    const img = document.createElement('img');
    img.src = origImg.currentSrc || origImg.src;
    img.alt = origImg.alt || '';
    img.draggable = false;
    img.className = 'dr-lb-img';
    const rect = origImg.getBoundingClientRect ? origImg.getBoundingClientRect() : null;
    const w = origImg.naturalWidth || (rect && rect.width) || 800;
    const h = origImg.naturalHeight || (rect && rect.height) || 600;
    img.addEventListener('load', () => {
      if (!isOpen || !itemEl.contains(img)) return;
      if (img.naturalWidth > 0 && img.naturalHeight > 0 && (img.naturalWidth !== naturalW || img.naturalHeight !== naturalH)) {
        naturalW = img.naturalWidth;
        naturalH = img.naturalHeight;
        fitToScreen();
      }
    });
    openLightbox({ node: img, width: w, height: h, kind: 'img' });
  };

  // Toolbar controls
  barEl.addEventListener('click', (e) => {
    const btn = e.target.closest ? e.target.closest('button[data-act]') : null;
    if (!btn) return;
    e.stopPropagation();
    const act = btn.getAttribute('data-act');
    const cx = (window.innerWidth || 1200) / 2;
    const cy = (window.innerHeight || 800) / 2;
    if (act === 'in') zoomAt(scale * ZOOM_STEP, cx, cy);
    else if (act === 'out') zoomAt(scale / ZOOM_STEP, cx, cy);
    else if (act === 'fit') fitToScreen();
    else if (act === 'actual') centerAtScale(1);
    else if (act === 'close') closeLightbox();
  });

  // Wheel / trackpad pinch zoom
  overlay.addEventListener('wheel', (e) => {
    if (!isOpen) return;
    e.preventDefault();
    const intensity = e.ctrlKey ? 0.01 : 0.0022;
    const clampedDelta = clamp(e.deltaY, -120, 120);
    const factor = Math.exp(-clampedDelta * intensity);
    zoomAt(scale * factor, e.clientX, e.clientY);
  }, { passive: false });

  // Drag to pan + click blank backdrop to close
  let dragging = false;
  let moved = false;
  let startX = 0;
  let startY = 0;
  let startTx = 0;
  let startTy = 0;
  let downTarget = null;
  let activePointerId = null;

  stage.addEventListener('pointerdown', (e) => {
    if (!isOpen || e.button !== 0) return;
    dragging = true;
    moved = false;
    startX = e.clientX;
    startY = e.clientY;
    startTx = tx;
    startTy = ty;
    downTarget = e.target;
    activePointerId = e.pointerId;
    stage.classList.add('is-grabbing');
    try { stage.setPointerCapture(e.pointerId); } catch {}
    e.preventDefault();
  });

  stage.addEventListener('pointermove', (e) => {
    if (!dragging || e.pointerId !== activePointerId) return;
    const dx = e.clientX - startX;
    const dy = e.clientY - startY;
    if (!moved && Math.hypot(dx, dy) > 4) moved = true;
    if (moved) {
      tx = startTx + dx;
      ty = startTy + dy;
      applyTransform();
    }
  });

  const endDrag = (e) => {
    if (!dragging || e.pointerId !== activePointerId) return;
    dragging = false;
    stage.classList.remove('is-grabbing');
    try { stage.releasePointerCapture(e.pointerId); } catch {}
    activePointerId = null;
    if (e.type === 'pointerup' && !moved && downTarget === stage) {
      closeLightbox();
    }
    downTarget = null;
  };
  stage.addEventListener('pointerup', endDrag);
  stage.addEventListener('pointercancel', endDrag);

  // Double-click toggles between fit-to-screen and zoomed view (~180%)
  stage.addEventListener('dblclick', (e) => {
    if (!isOpen) return;
    e.preventDefault();
    fitScale = computeFitScale();
    if (scale < fitScale * 1.15) {
      const target = clamp(Math.max(fitScale * 1.8, 1.8), MIN_SCALE, MAX_SCALE);
      zoomAt(target, e.clientX, e.clientY);
    } else {
      fitToScreen();
    }
  });

  // Keyboard navigation while lightbox is open
  document.addEventListener('keydown', (e) => {
    if (!isOpen) return;
    const cx = (window.innerWidth || 1200) / 2;
    const cy = (window.innerHeight || 800) / 2;
    if (e.key === 'Escape') {
      e.preventDefault();
      e.stopPropagation();
      closeLightbox();
    } else if (e.key === '+' || e.key === '=') {
      e.preventDefault();
      zoomAt(scale * ZOOM_STEP, cx, cy);
    } else if (e.key === '-' || e.key === '_') {
      e.preventDefault();
      zoomAt(scale / ZOOM_STEP, cx, cy);
    } else if (e.key === '0') {
      e.preventDefault();
      fitToScreen();
    } else if (e.key === '1') {
      e.preventDefault();
      centerAtScale(1);
    }
  }, true);

  window.addEventListener('resize', () => {
    if (!isOpen) return;
    fitScale = computeFitScale();
  });

  // Create floating zoom button (empty textContent via CSS ::after so annotator quotes stay clean)
  const createZoomButton = (onClick) => {
    const btn = document.createElement('button');
    btn.type = 'button';
    btn.className = 'dr-zoom-btn';
    btn.setAttribute('data-doc-review-ui', '1');
    btn.setAttribute('aria-label', '放大查看');
    btn.setAttribute('title', '放大查看');
    btn.innerHTML = EXPAND_ICON_SVG;
    btn.addEventListener('click', (e) => {
      e.preventDefault();
      e.stopPropagation();
      onClick();
    });
    return btn;
  };

  const findMermaidSvg = (wrap) =>
    wrap ? (wrap.querySelector('.mermaid > svg') || wrap.querySelector('svg:not(.dr-zoom-icon)')) : null;

  const bindMermaidWrap = (wrap) => {
    if (!wrap || wrap.dataset.drZoomBound === '1') return;
    const svg = findMermaidSvg(wrap);
    if (!svg) return;
    wrap.dataset.drZoomBound = '1';
    wrap.classList.add('dr-zoomable');

    const btn = createZoomButton(() => openMermaid(findMermaidSvg(wrap)));
    wrap.appendChild(btn);

    wrap.addEventListener('click', (e) => {
      if (e.target.closest && e.target.closest('[data-doc-review-ui], [data-doc-review-annotator], a[href]')) return;
      if (isPickMode() || hasTextSelection()) return;
      const curSvg = findMermaidSvg(wrap);
      if (!curSvg) return;
      e.preventDefault();
      openMermaid(curSvg);
    });
  };

  const bindImage = (img) => {
    if (!img || img.dataset.drZoomBound === '1') return;
    if (img.closest && img.closest('[data-doc-review-ui], [data-doc-review-annotator], .dr-img-wrap')) return;
    img.dataset.drZoomBound = '1';

    const wrap = document.createElement('span');
    wrap.className = 'dr-img-wrap dr-zoomable';
    if (img.parentNode) {
      img.parentNode.insertBefore(wrap, img);
      wrap.appendChild(img);
    }
    const btn = createZoomButton(() => openImage(img));
    wrap.appendChild(btn);

    wrap.addEventListener('click', (e) => {
      if (e.target.closest && e.target.closest('[data-doc-review-ui], [data-doc-review-annotator]')) return;
      if (isPickMode() || hasTextSelection()) return;
      e.preventDefault();
      openImage(img);
    });
  };

  const scanAndBind = () => {
    const scope = document.querySelector('.dr-md') || document.body;
    if (!scope) return;
    scope.querySelectorAll('.dr-mermaid-wrap').forEach(bindMermaidWrap);
    scope.querySelectorAll('img').forEach(bindImage);
  };

  const startObserver = () => {
    const scope = document.querySelector('.dr-md');
    if (!scope || typeof MutationObserver === 'undefined') return;
    const observer = new MutationObserver(() => scanAndBind());
    observer.observe(scope, { childList: true, subtree: true });
  };

  window.addEventListener('doc-review:mermaid-rendered', scanAndBind);

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', () => {
      scanAndBind();
      startObserver();
    });
  } else {
    scanAndBind();
    startObserver();
  }
})();
