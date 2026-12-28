// The Notifications panel: everything the pill showed, newest first, grouped by day. Data: notices.py, through
// chat_window.py (notices_get / notices_op). The bell in the header gets a dot when something new came in.
(function () {
  "use strict";
  const $ = (s) => document.querySelector(s);
  const esc = (s) => String(s == null ? "" : s).replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
  const icon = (id) => `<svg><use href="#i-${id}"/></svg>`;
  const call = (name, ...a) => { const api = window.pywebview && window.pywebview.api; return api ? api[name](...a) : Promise.resolve(null); };
  const N = { open: false, items: [], seen: 0, days: 30, q: "", armed: 0 };
  const main = $("#main");
  const ICON = { "heads-up": "clock", muted: "voice", notice: "bell" };

  function day(t) {
    const d = new Date(t * 1000), a = new Date(), b = new Date(); b.setDate(b.getDate() - 1);
    if (d.toDateString() === a.toDateString()) return "Today";
    if (d.toDateString() === b.toDateString()) return "Yesterday";
    return d.toLocaleDateString([], { weekday: "long", month: "long", day: "numeric" });
  }
  const at = (t) => new Date(t * 1000).toLocaleTimeString([], { hour: "numeric", minute: "2-digit" });

  function render() {
    $("#btn-notices").classList.toggle("unread", !N.open && N.items.some((i) => i.t > N.seen));
    if (!N.open) return;
    const q = N.q.toLowerCase(), list = N.items.filter((i) => !q || (i.title + " " + i.detail).toLowerCase().includes(q));
    $("#n-clear").style.display = N.items.length ? "" : "none";
    if (!list.length) {
      $("#n-list").innerHTML = q ? `<div class="cempty"><b>Nothing found</b>Try another word.</div>`
        : `<div class="cempty"><b>No notifications</b>What the pill shows is kept here for ${Math.round(N.days)} days.</div>`;
      return;
    }
    let last = "", html = "";
    list.forEach((i) => {
      const d = day(i.t);
      if (d !== last) { html += `<div class="nday">${esc(d)}</div>`; last = d; }
      html += `<div class="ncard${i.t > N.seen ? " new" : ""}">${icon(ICON[i.kind] || "bell")}<div class="t"><b>${esc(i.title)}</b>` +
        (i.detail ? `<span>${esc(i.detail)}</span>` : "") + `</div><time>${esc(at(i.t))}</time>` +
        `<button class="ib" data-cp="${esc(i.id)}" title="Copy">${icon("copy")}</button>` +
        `<button class="ib" data-rm="${esc(i.id)}" title="Remove">${icon("x")}</button></div>`;
    });
    $("#n-list").innerHTML = html;
  }
  async function load() {
    const s = await call("notices_get");
    if (!s || s.error) return;
    N.items = s.items || []; N.days = s.days || 30;
    if (!N.open) N.seen = s.seen || 0;             // while open, what was new when you opened it stays marked
    render();
  }
  async function open() {
    if (window.CLOCK && CLOCK.isOpen()) CLOCK.close();
    N.open = true; N.q = $("#n-search").value = "";
    main.classList.add("notices-open"); $("#btn-notices").classList.add("on");
    call("action", ["notices_view", "1"]);
    await load();
    call("notices_op", "seen");
  }
  async function close() {
    if (!N.open) return;
    N.open = false; main.classList.remove("notices-open"); $("#btn-notices").classList.remove("on");
    call("action", ["notices_view", ""]);
    await call("notices_op", "seen");
    load();
    const i = $("#inp"); if (i) i.focus();
  }
  function disarm() { N.armed = 0; $("#n-clear").textContent = "Clear all"; }

  $("#btn-notices").onclick = () => (N.open ? close() : open());
  $("#n-close").onclick = close;
  $("#n-search").oninput = (e) => { N.q = e.target.value.trim(); render(); };
  $("#n-clear").onclick = async () => {                       // two clicks: the history can't be brought back
    if (Date.now() - N.armed > 4000) { N.armed = Date.now(); $("#n-clear").textContent = "Click again to clear"; setTimeout(disarm, 4000); return; }
    disarm(); await call("notices_op", "clear"); load();
  };
  $("#n-list").addEventListener("click", async (e) => {
    const c = e.target.closest("[data-cp]");
    if (c) {
      const i = N.items.find((x) => x.id === c.dataset.cp);
      const ok = i && await call("copy", i.title + (i.detail ? "\n" + i.detail : ""));
      c.innerHTML = icon(ok ? "check" : "x"); c.classList.toggle("ok", !!ok);
      setTimeout(() => { c.innerHTML = icon("copy"); c.classList.remove("ok"); }, 1200);
      return;
    }
    const b = e.target.closest("[data-rm]");
    if (b) { await call("notices_op", "remove", b.dataset.rm); load(); }
  });
  document.addEventListener("visibilitychange", () => { if (!document.hidden) load(); });
  window.NOTICES = { open, close, load, isOpen: () => N.open };
})();
