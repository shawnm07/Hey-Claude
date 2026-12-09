// Small, dependency-free Markdown renderer for Hey Claude's chat (works offline, no CDN).
// Blocks: fenced code, headings, quotes, lists (nested by indent), tables, rules, paragraphs.
// Inline: code, bold, italic, strike, links, bare URLs, and Windows file paths (clickable).
(function () {
  "use strict";
  const esc = (s) => s.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;");
  // C:\Users\x\file.txt  or  \\server\share\x   (stops at spaces unless the path is in backticks)
  const PATH_RE = /(?:[A-Za-z]:\\|\\\\[\w.$-]+\\)[^\s<>"'|?*`]*[^\s<>"'|?*`.,;:!)\]]/g;
  const URL_RE = /\bhttps?:\/\/[^\s<>"'`]+[^\s<>"'`.,;:!?)\]]/g;

  function pathLink(p) {
    return `<a class="path" data-path="${esc(p)}" title="Open · right-click to show in folder">${esc(p)}</a>`;
  }

  function linkifyText(s) {
    // s is raw text (not escaped). Returns HTML with paths and URLs linked.
    let out = "", last = 0;
    const hits = [];
    s.replace(URL_RE, (m, i) => { hits.push([i, m.length, `<a href="${esc(m)}" class="url">${esc(m)}</a>`]); });
    s.replace(PATH_RE, (m, i) => {
      if (!hits.some(([a, n]) => i < a + n && a < i + m.length)) hits.push([i, m.length, pathLink(m)]);
    });
    hits.sort((a, b) => a[0] - b[0]);
    for (const [i, n, html] of hits) {
      if (i < last) continue;
      out += fmt(s.slice(last, i)) + html;
      last = i + n;
    }
    return out + fmt(s.slice(last));
  }

  function fmt(s) {
    // emphasis on escaped text
    s = esc(s);
    s = s.replace(/\*\*([^*\n]+?)\*\*/g, "<strong>$1</strong>");
    s = s.replace(/__([^_\n]+?)__/g, "<strong>$1</strong>");
    s = s.replace(/(^|[^*\w])\*([^*\n]+?)\*(?!\w)/g, "$1<em>$2</em>");
    s = s.replace(/(^|[^_\w])_([^_\n]+?)_(?!\w)/g, "$1<em>$2</em>");
    s = s.replace(/~~([^~\n]+?)~~/g, "<del>$1</del>");
    s = s.replace(/==([^=\n]+?)==/g, "<mark>$1</mark>");
    // diff stats in green / red, like the Claude app: "+91 −3", "+12 / -4", "+30 lines", "-8 lines"
    const B = "(^|[\\s(\\[>])", E = "(?=$|[\\s,.;:)\\]<])";
    s = s.replace(new RegExp(B + "\\+(\\d[\\d,]*)(\\s*[/,]?\\s*)[−-](\\d[\\d,]*)" + E, "g"),
      '$1<span class="plus">+$2</span>$3<span class="minus">−$4</span>');
    s = s.replace(new RegExp(B + "\\+(\\d[\\d,]*)(?=\\s+(?:new\\s+)?(?:lines?|additions?|insertions?)\\b)", "g"),
      '$1<span class="plus">+$2</span>');
    s = s.replace(new RegExp(B + "[−-](\\d[\\d,]*)(?=\\s+(?:lines?|deletions?|removals?)\\b)", "g"),
      '$1<span class="minus">−$2</span>');
    return s;
  }

  function inline(src) {
    // split out code spans and [text](url) links first so their contents aren't formatted
    let out = "", i = 0;
    const re = /`([^`\n]+)`|\[([^\]\n]+)\]\(([^)\s]+)\)/g;
    let m;
    while ((m = re.exec(src))) {
      out += linkifyText(src.slice(i, m.index));
      if (m[1] !== undefined) {
        const code = m[1];
        out += /^(?:[A-Za-z]:\\|\\\\)/.test(code) ? `<code>${pathLink(code)}</code>` : `<code>${esc(code)}</code>`;
      } else {
        const href = m[3];
        const isPath = /^(?:[A-Za-z]:\\|\\\\|file:)/.test(href);
        out += isPath ? `<a class="path" data-path="${esc(href.replace(/^file:\/*/, ""))}">${fmt(m[2])}</a>`
                      : `<a href="${esc(href)}" class="url">${fmt(m[2])}</a>`;
      }
      i = re.lastIndex;
    }
    return out + linkifyText(src.slice(i));
  }

  function table(lines) {
    const cells = (l) => l.trim().replace(/^\||\|$/g, "").split("|").map((c) => c.trim());
    const head = cells(lines[0]);
    const aligns = cells(lines[1]).map((c) => (/^:-+:$/.test(c) ? "center" : /-+:$/.test(c) ? "right" : ""));
    let h = '<div class="tablewrap"><table><thead><tr>';
    head.forEach((c, k) => (h += `<th${aligns[k] ? ` style="text-align:${aligns[k]}"` : ""}>${inline(c)}</th>`));
    h += "</tr></thead><tbody>";
    for (const l of lines.slice(2)) {
      h += "<tr>";
      cells(l).forEach((c, k) => (h += `<td${aligns[k] ? ` style="text-align:${aligns[k]}"` : ""}>${inline(c)}</td>`));
      h += "</tr>";
    }
    return h + "</tbody></table></div>";
  }

  function list(lines) {
    // lines: [{indent, ordered, text}] -> nested lists
    let html = "", stack = [];
    for (const it of lines) {
      while (stack.length && it.indent < stack[stack.length - 1].indent) html += `</li></${stack.pop().tag}>`;
      const top = stack[stack.length - 1];
      if (!top || it.indent > top.indent) {
        const tag = it.ordered ? "ol" : "ul";
        html += it.ordered && it.start !== 1 ? `<ol start="${it.start}">` : `<${tag}>`;
        stack.push({ indent: it.indent, tag });
      } else {
        html += "</li>";
      }
      let t = it.text, box = "";
      const cb = /^\[( |x|X)\]\s+/.exec(t);
      if (cb) { box = `<span class="cbox${cb[1] !== " " ? " on" : ""}"></span>`; t = t.slice(cb[0].length); }
      html += `<li>${box}${inline(t)}`;
    }
    while (stack.length) html += `</li></${stack.pop().tag}>`;
    return html;
  }

  function render(src) {
    const lines = (src || "").replace(/\r\n?/g, "\n").split("\n");
    let html = "", i = 0, para = [];
    const flush = () => {
      if (para.length) html += `<p>${para.map(inline).join("<br>")}</p>`;
      para = [];
    };
    while (i < lines.length) {
      const l = lines[i];
      let m;
      if ((m = /^\s*(```+|~~~+)\s*([\w+#.-]*)\s*$/.exec(l))) {
        flush();
        const fence = m[1], lang = m[2];
        const body = [];
        i++;
        while (i < lines.length && !lines[i].trim().startsWith(fence)) body.push(lines[i++]);
        i++;
        html += `<div class="code"><div class="codebar"><span>${esc(lang || "code")}</span>` +
                `<button class="copycode" title="Copy">Copy</button></div><pre><code>${esc(body.join("\n"))}</code></pre></div>`;
        continue;
      }
      if (!l.trim()) { flush(); i++; continue; }
      if ((m = /^(#{1,6})\s+(.*)$/.exec(l))) {
        flush();
        const n = Math.min(6, m[1].length + 1);
        html += `<h${n}>${inline(m[2].replace(/\s+#+\s*$/, ""))}</h${n}>`;
        i++;
        continue;
      }
      if (/^\s*([-*_])(\s*\1){2,}\s*$/.test(l)) { flush(); html += "<hr>"; i++; continue; }
      if (/^\s*>/.test(l)) {
        flush();
        const q = [];
        while (i < lines.length && /^\s*>/.test(lines[i])) q.push(lines[i++].replace(/^\s*>\s?/, ""));
        html += `<blockquote>${render(q.join("\n"))}</blockquote>`;
        continue;
      }
      if (/^\s*\|.*\|\s*$/.test(l) && i + 1 < lines.length && /^\s*\|?\s*:?-{2,}/.test(lines[i + 1])) {
        flush();
        const t = [];
        while (i < lines.length && /^\s*\|.*\|?\s*$/.test(lines[i]) && lines[i].includes("|")) t.push(lines[i++]);
        html += table(t);
        continue;
      }
      if (/^\s*(?:[-*+]|\d+[.)])\s+/.test(l)) {
        flush();
        const items = [];
        while (i < lines.length) {
          const x = lines[i];
          const lm = /^(\s*)([-*+]|(\d+)[.)])\s+(.*)$/.exec(x);
          if (lm) {
            items.push({ indent: lm[1].replace(/\t/g, "    ").length, ordered: !!lm[3], start: +(lm[3] || 1), text: lm[4] });
            i++;
          } else if (x.trim() && /^\s{2,}/.test(x) && items.length) {
            items[items.length - 1].text += " " + x.trim();      // wrapped continuation line
            i++;
          } else break;
        }
        html += list(items);
        continue;
      }
      para.push(l);
      i++;
    }
    flush();
    return html;
  }

  window.MD = { render, inline, esc };
})();
