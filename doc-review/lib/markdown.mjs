// Zero-dependency GFM-flavored Markdown renderer with source line anchors (data-line="start-end").

export function escapeHtml(str) {
  return String(str || "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

function slugify(text) {
  return String(text || "")
    .toLowerCase()
    .replace(/<[^>]+>/g, "")
    .replace(/[^\p{L}\p{N}\s-]/gu, "")
    .trim()
    .replace(/\s+/g, "-") || "section";
}

function renderInline(raw) {
  const codeSlots = [];
  let text = String(raw || "").replace(/`([^`]+)`/g, (_, code) => {
    const idx = codeSlots.length;
    codeSlots.push(`<code>${escapeHtml(code)}</code>`);
    return `\u0000CODE${idx}\u0000`;
  });

  text = escapeHtml(text);

  // Images
  text = text.replace(/!\[([^\]]*)\]\(([^)\s]+)(?:\s+&quot;([^&]*)&quot;)?\)/g, (_, alt, src, title) => {
    const tAttr = title ? ` title="${title}"` : "";
    return `<img src="${src}" alt="${alt}"${tAttr}>`;
  });

  // Links
  text = text.replace(/\[([^\]]+)\]\(([^)\s]+)(?:\s+&quot;([^&]*)&quot;)?\)/g, (_, label, href, title) => {
    const safeHref = /^\s*javascript:/i.test(href) ? "#" : href;
    const tAttr = title ? ` title="${title}"` : "";
    return `<a href="${safeHref}"${tAttr}>${label}</a>`;
  });

  // Bold, italic, strikethrough
  text = text.replace(/\*\*([^*]+)\*\*/g, "<strong>$1</strong>");
  text = text.replace(/__([^_]+)__/g, "<strong>$1</strong>");
  text = text.replace(/~~([^~]+)~~/g, "<del>$1</del>");
  text = text.replace(/(^|[^\w*])\*([^*\n]+)\*(?!\*)/g, "$1<em>$2</em>");

  // Restore inline code
  text = text.replace(/\u0000CODE(\d+)\u0000/g, (_, i) => codeSlots[Number(i)] || "");
  return text;
}

function lineAttr(start, end) {
  return start === end ? `data-line="${start}"` : `data-line="${start}-${end}"`;
}

function isTableSeparator(line) {
  return /^\s*\|?\s*:?-{3,}:?\s*(\|\s*:?-{3,}:?\s*)+\|?\s*$/.test(line);
}

function splitTableRow(line) {
  const trimmed = line.trim().replace(/^\|/, "").replace(/\|$/, "");
  return trimmed.split("|").map((c) => c.trim());
}

export function renderMarkdown(source) {
  const rawLines = String(source || "").replace(/\r\n/g, "\n").split("\n");
  const out = [];
  const headings = [];
  let title = "";
  let i = 0;

  // Optional YAML frontmatter
  if (rawLines[0] === "---") {
    let endIdx = -1;
    for (let j = 1; j < rawLines.length; j++) {
      if (rawLines[j] === "---" || rawLines[j] === "...") {
        endIdx = j;
        break;
      }
    }
    if (endIdx > 0) {
      const fmLines = rawLines.slice(1, endIdx);
      const titleLine = fmLines.find((l) => /^title\s*:/i.test(l));
      if (titleLine) {
        title = titleLine.replace(/^title\s*:\s*/i, "").replace(/^['"]|['"]$/g, "").trim();
      }
      out.push(
        `<details class="dr-frontmatter" ${lineAttr(1, endIdx + 1)}><summary>Frontmatter（L1–L${endIdx + 1}）</summary><pre><code>${escapeHtml(fmLines.join("\n"))}</code></pre></details>`
      );
      i = endIdx + 1;
    }
  }

  while (i < rawLines.length) {
    const line = rawLines[i];
    const lineNo = i + 1;

    if (!line.trim()) {
      i += 1;
      continue;
    }

    // Fenced code block
    const fenceMatch = line.match(/^(\s*)(`{3,}|~{3,})\s*([^\s]*)/);
    if (fenceMatch) {
      const fence = fenceMatch[2];
      const lang = (fenceMatch[3] || "").toLowerCase();
      const start = lineNo;
      const codeLines = [];
      i += 1;
      while (i < rawLines.length && !new RegExp(`^\\s*${fence[0]}{${fence.length},}\\s*$`).test(rawLines[i])) {
        codeLines.push(rawLines[i]);
        i += 1;
      }
      const end = Math.min(i + 1, rawLines.length);
      if (i < rawLines.length) i += 1;

      if (lang === "mermaid") {
        out.push(`<div class="dr-mermaid-wrap" ${lineAttr(start, end)}><pre class="mermaid">${escapeHtml(codeLines.join("\n"))}</pre></div>`);
      } else {
        const langAttr = lang ? ` class="language-${escapeHtml(lang)}"` : "";
        out.push(`<pre ${lineAttr(start, end)}><code${langAttr}>${escapeHtml(codeLines.join("\n"))}</code></pre>`);
      }
      continue;
    }

    // Heading
    const headingMatch = line.match(/^(#{1,6})\s+(.+?)(?:\s+#+\s*)?$/);
    if (headingMatch) {
      const level = headingMatch[1].length;
      const rawText = headingMatch[2].trim();
      const id = slugify(rawText);
      if (!title && level === 1) title = rawText.replace(/[`*_~]/g, "");
      headings.push({ level, text: rawText.replace(/[`*_~]/g, ""), id, line: lineNo });
      out.push(`<h${level} id="${escapeHtml(id)}" ${lineAttr(lineNo, lineNo)}>${renderInline(rawText)}</h${level}>`);
      i += 1;
      continue;
    }

    // Horizontal rule
    if (/^\s*(?:---+|\*\*\*+|___+)\s*$/.test(line)) {
      out.push(`<hr ${lineAttr(lineNo, lineNo)}>`);
      i += 1;
      continue;
    }

    // Blockquote
    if (/^\s*>\s?/.test(line)) {
      const start = lineNo;
      const qLines = [];
      while (i < rawLines.length && /^\s*>\s?/.test(rawLines[i])) {
        qLines.push(rawLines[i].replace(/^\s*>\s?/, ""));
        i += 1;
      }
      const end = i;
      const body = qLines.map((l) => renderInline(l)).join("<br>");
      out.push(`<blockquote ${lineAttr(start, end)}><p>${body}</p></blockquote>`);
      continue;
    }

    // GFM Table
    if (line.includes("|") && i + 1 < rawLines.length && isTableSeparator(rawLines[i + 1])) {
      const start = lineNo;
      const headers = splitTableRow(line);
      i += 2;
      const rows = [];
      while (i < rawLines.length && rawLines[i].trim() && rawLines[i].includes("|")) {
        rows.push({ line: i + 1, cells: splitTableRow(rawLines[i]) });
        i += 1;
      }
      const end = i;
      const thead = `<thead><tr ${lineAttr(start, start)}>${headers.map((h) => `<th>${renderInline(h)}</th>`).join("")}</tr></thead>`;
      const tbody = rows.length
        ? `<tbody>${rows
            .map((r) => `<tr ${lineAttr(r.line, r.line)}>${headers.map((_, ci) => `<td>${renderInline(r.cells[ci] || "")}</td>`).join("")}</tr>`)
            .join("")}</tbody>`
        : "";
      out.push(`<div class="dr-table-wrap" ${lineAttr(start, end)}><table>${thead}${tbody}</table></div>`);
      continue;
    }

    // Unordered or ordered list
    const ulMatch = line.match(/^(\s*)[-*+]\s+(.*)$/);
    const olMatch = line.match(/^(\s*)\d+[.)]\s+(.*)$/);
    if (ulMatch || olMatch) {
      const isOl = Boolean(olMatch);
      const tag = isOl ? "ol" : "ul";
      const items = [];
      while (i < rawLines.length) {
        const cur = rawLines[i];
        const m = isOl ? cur.match(/^(\s*)\d+[.)]\s+(.*)$/) : cur.match(/^(\s*)[-*+]\s+(.*)$/);
        if (!m) break;
        const itemStart = i + 1;
        let text = m[2];
        i += 1;
        while (
          i < rawLines.length &&
          rawLines[i].trim() &&
          !/^\s*(?:[-*+]|\d+[.)])\s+/.test(rawLines[i]) &&
          !/^(?:#{1,6}\s|```|~~~|>)/.test(rawLines[i])
        ) {
          text += " " + rawLines[i].trim();
          i += 1;
        }
        const itemEnd = i;
        const taskMatch = !isOl ? text.match(/^\[( |x|X)\]\s+(.*)$/) : null;
        if (taskMatch) {
          const checked = taskMatch[1].toLowerCase() === "x" ? " checked" : "";
          items.push(
            `<li class="dr-task" ${lineAttr(itemStart, itemEnd)}><input type="checkbox" disabled${checked}> <span>${renderInline(taskMatch[2])}</span></li>`
          );
        } else {
          items.push(`<li ${lineAttr(itemStart, itemEnd)}>${renderInline(text)}</li>`);
        }
      }
      out.push(`<${tag}>${items.join("")}</${tag}>`);
      continue;
    }

    // Paragraph
    const start = lineNo;
    const pLines = [line];
    i += 1;
    while (
      i < rawLines.length &&
      rawLines[i].trim() &&
      !/^(?:#{1,6}\s|```|~~~|>|\s*(?:---+|\*\*\*+|___+)\s*$|\s*(?:[-*+]|\d+[.)])\s+)/.test(rawLines[i]) &&
      !(rawLines[i].includes("|") && i + 1 < rawLines.length && isTableSeparator(rawLines[i + 1]))
    ) {
      pLines.push(rawLines[i]);
      i += 1;
    }
    const end = i;
    out.push(`<p ${lineAttr(start, end)}>${renderInline(pLines.join(" "))}</p>`);
  }

  return {
    html: out.join("\n"),
    headings,
    title,
  };
}
