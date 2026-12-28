// Timers, alarms and stopwatch, inside the chat window. State lives in workspace/clock.json; this panel reads it
// through chat_window.py (clock_get, polled while open) and changes it through clock_op (clock.ui_op). The
// listener's clock engine (clock_engine.py) does the ringing: chime, volume, and the ring card in the pill.
(function () {
  "use strict";
  const $ = (s) => document.querySelector(s);
  const esc = (s) => String(s == null ? "" : s).replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
  const icon = (id) => `<svg><use href="#i-${id}"/></svg>`;
  const call = (name, ...a) => { const api = window.pywebview && window.pywebview.api; return api ? api[name](...a) : Promise.resolve(null); };
  const PRESETS = [[60, "1 min"], [180, "3 min"], [300, "5 min"], [600, "10 min"], [900, "15 min"], [1500, "25 min"], [1800, "30 min"], [3600, "1 hour"]];
  const REPEAT = { once: "Once", daily: "Daily", weekdays: "Weekdays" };
  const C = { open: false, tab: "timers", st: null, mtime: null, off: 0, sig: "", rep: "once", pollT: 0, raf: 0 };
  const main = $("#main");

  const now = () => Date.now() / 1000 + C.off;
  function fmtLeft(sec) {
    sec = Math.max(0, Math.ceil(sec));
    const h = Math.floor(sec / 3600), m = Math.floor(sec / 60) % 60, s = sec % 60;
    return h ? `${h}:${String(m).padStart(2, "0")}:${String(s).padStart(2, "0")}` : `${m}:${String(s).padStart(2, "0")}`;
  }
  function fmtDur(sec) {
    sec = Math.round(sec);
    const h = Math.floor(sec / 3600), m = Math.floor(sec / 60) % 60, s = sec % 60, out = [];
    if (h) out.push(h + (h === 1 ? " hour" : " hours"));
    if (m) out.push(m + " min");
    if (s && !h) out.push(s + " s");
    return out.join(" ") || "0 s";
  }
  function fmtSw(sec) {
    const h = Math.floor(sec / 3600), m = Math.floor(sec / 60) % 60, s = sec % 60;
    return (h ? `${h}:${String(m).padStart(2, "0")}:` : `${m}:`) + s.toFixed(2).padStart(5, "0");
  }
  const timerLeft = (t, n) => (t.ends != null ? Math.max(0, t.ends - n) : (t.left || 0));
  const swElapsed = (sw, n) => (sw.acc || 0) + (sw.start ? n - sw.start : 0);
  const clockTime = (t) => new Date(t * 1000).toLocaleTimeString([], { hour: "numeric", minute: "2-digit" });

  // ---------------------------------------------------------------- open / close
  function open(tab) {
    if (window.NOTICES && NOTICES.isOpen()) NOTICES.close();
    if (tab) setTab(tab);
    if (!C.open) {
      C.open = true; main.classList.add("clock-open"); $("#btn-clock").classList.add("on");
      C.sig = ""; fetchState(true); poll(); paint();
    }
    call("action", ["clock_view", C.tab]);
    if (C.tab === "timers") setTimeout(() => $("#t-dur").focus(), 30);
  }
  function close() {
    if (!C.open) return;
    C.open = false; main.classList.remove("clock-open"); $("#btn-clock").classList.remove("on");
    clearTimeout(C.pollT); cancelAnimationFrame(C.raf);
    call("action", ["clock_view", ""]);
    const i = $("#inp"); if (i) i.focus();
  }
  function setTab(tab) {
    C.tab = ["timers", "alarms", "stopwatch"].includes(tab) ? tab : "timers";
    document.querySelectorAll(".ctabs button").forEach((b) => b.classList.toggle("sel", b.dataset.tab === C.tab));
    document.querySelectorAll(".cpage").forEach((p) => p.classList.toggle("sel", p.dataset.page === C.tab));
    C.sig = ""; render();
    if (C.open) call("action", ["clock_view", C.tab]);
  }

  // ---------------------------------------------------------------- state
  async function fetchState(force) {
    const s = await call("clock_get", force ? null : C.mtime);
    if (s && !s.error) {
      C.st = s; C.mtime = s.mtime; C.off = s.now - Date.now() / 1000;
      render();
    }
  }
  function poll() {
    clearTimeout(C.pollT);
    if (!C.open) return;
    if (!document.hidden) fetchState(false);
    C.pollT = setTimeout(poll, 400);
  }
  async function op(name, args) {
    const r = await call("clock_op", name, args || {});
    await fetchState(true);
    return r || { ok: false };
  }

  // ---------------------------------------------------------------- rendering (structure) ...
  function render() {
    const s = C.st;
    if (!s) return;
    const sig = JSON.stringify([C.tab, s.timers.map((t) => [t.id, t.ends == null, !!t.ringing, t.label, t.duration]),
      s.alarms.map((a) => [a.id, a.enabled, a.snoozed, a.next, a.repeat, !!a.ringing, a.label]),
      [!!s.stopwatch.start, (s.stopwatch.laps || []).length, s.stopwatch.acc], s.cfg]);
    if (sig === C.sig) return;
    C.sig = sig;
    renderRing(s);
    if (C.tab === "timers") renderTimers(s);
    else if (C.tab === "alarms") renderAlarms(s);
    else renderStopwatch(s);
    paint(true);
  }
  function renderRing(s) {
    const ring = s.timers.filter((t) => t.ringing).map((t) => ["timer", t]).concat(s.alarms.filter((a) => a.ringing).map((a) => ["alarm", a]));
    const box = $("#c-ring");
    if (!ring.length) { box.classList.remove("show"); box.innerHTML = ""; return; }
    const [kind, it] = ring[0];
    const title = kind === "alarm" ? it.time : "Time's up";
    let sub = it.label || (kind === "alarm" ? "Alarm" : fmtDur(it.duration) + " timer");
    if (ring.length > 1) sub += ` · and ${ring.length - 1} more`;
    const more = kind === "alarm" ? (s.cfg.snooze_on ? `Snooze ${s.cfg.snooze_min} min` : "") : "+1 min";
    box.innerHTML = `${icon("bell")}<div class="t"><b>${esc(title)}</b><span>${esc(sub)}</span></div>` +
      (more ? `<button class="cbtn" data-op="more">${esc(more)}</button>` : "") + `<button class="cbtn accent" data-op="dismiss">Dismiss</button>`;
    box.classList.add("show");
  }
  function empty(title, hint) { return `<div class="cempty"><b>${esc(title)}</b>${hint}</div>`; }
  function renderTimers(s) {
    const list = $("#c-timers");
    const ts = s.timers.slice().sort((a, b) => (a.created || 0) - (b.created || 0));
    if (!ts.length) { list.innerHTML = empty("No timers", "Pick one below, or say<br>“Hey Claude, set a timer for 10 minutes”."); return; }
    list.innerHTML = ts.map((t) => {
      const name = t.label || "Timer · " + fmtDur(t.duration);
      const paused = t.ends == null;
      const btns = t.ringing
        ? `<button class="cbtn small" data-op="more" data-id="${t.id}">+1 min</button><button class="cbtn small accent" data-op="dismiss" data-id="${t.id}">Dismiss</button>`
        : `<button class="ib" data-op="timer_toggle" data-id="${t.id}" title="${paused ? "Resume" : "Pause"}">${icon(paused ? "play" : "pause")}</button>` +
          `<button class="cbtn small" data-op="timer_plus" data-id="${t.id}">+1 min</button>` +
          `<button class="ib" data-op="timer_remove" data-id="${t.id}" title="Remove">${icon("x")}</button>`;
      return `<div class="ccard${t.ringing ? " ringing" : ""}" data-timer="${t.id}"><div class="top"><span class="name">${esc(name)}</span>${btns}</div>` +
        `<div class="big${paused && !t.ringing ? " paused" : ""}${t.ringing ? " up" : ""}"></div><div class="bar${paused ? " paused" : ""}"><i></i></div></div>`;
    }).join("");
  }
  function renderAlarms(s) {
    const list = $("#c-alarms");
    const as = s.alarms.slice().sort((a, b) => a.hour * 60 + a.minute - (b.hour * 60 + b.minute));
    if (!as.length) { list.innerHTML = empty("No alarms", "Add one below, or say<br>“Hey Claude, wake me up at 7”."); return; }
    list.innerHTML = as.map((a) => {
      let when = a.when;
      if (a.snoozed && a.enabled) when = "Snoozed until " + clockTime(a.snoozed);
      const meta = esc(when) + (a.label ? ` · ${esc(a.label)}` : "");
      const right = a.ringing
        ? (s.cfg.snooze_on ? `<button class="cbtn small" data-op="more" data-id="${a.id}">Snooze</button>` : "") +
          `<button class="cbtn small accent" data-op="dismiss" data-id="${a.id}">Dismiss</button>`
        : `<button class="cbtn small dim" data-op="alarm_repeat" data-id="${a.id}" title="Repeat: click to change">${REPEAT[a.repeat] || "Once"}</button>` +
          `<button class="sw-tog${a.enabled ? " on" : ""}" data-op="alarm_toggle" data-id="${a.id}" title="${a.enabled ? "Turn off" : "Turn on"}"></button>` +
          `<button class="ib" data-op="alarm_remove" data-id="${a.id}" title="Delete">${icon("trash")}</button>`;
      return `<div class="ccard alarm${a.enabled ? "" : " off"}${a.ringing ? " ringing" : ""}"><div class="info"><div class="big">${esc(a.time)}</div>` +
        `<div class="meta">${meta}</div></div>${right}</div>`;
    }).join("");
  }
  function renderStopwatch(s) {
    const sw = s.stopwatch, running = !!sw.start, mainB = $("#sw-main");
    mainB.textContent = running ? "Stop" : (sw.acc ? "Resume" : "Start");
    mainB.className = "cbtn big " + (running ? "stop" : "accent");
    $("#sw-lap").classList.toggle("dim", !running);
    const laps = sw.laps || [];
    let html = "";
    for (let i = laps.length - 1; i >= 0; i--) {
      html += `<div class="lap"><span class="n">Lap ${i + 1}</span><span class="d">+${fmtSw(laps[i] - (i ? laps[i - 1] : 0))}</span><span>${fmtSw(laps[i])}</span></div>`;
    }
    $("#sw-laps").innerHTML = html;
  }

  // ---------------------------------------------------------------- ... and the moving parts (every frame)
  function paint(once) {
    if (!C.open) return;
    const s = C.st, n = now();
    if (s) {
      if (C.tab === "timers") {
        s.timers.forEach((t) => {
          const card = document.querySelector(`.ccard[data-timer="${t.id}"]`);
          if (!card) return;
          const left = timerLeft(t, n);
          card.querySelector(".big").textContent = t.ringing ? "Time's up" : fmtLeft(left);
          card.querySelector(".bar i").style.width = (t.ringing ? 0 : Math.min(100, 100 * left / Math.max(1, t.duration))) + "%";
        });
      } else if (C.tab === "stopwatch") {
        $("#sw-big").textContent = fmtSw(swElapsed(s.stopwatch, n));
      }
    }
    if (!once) C.raf = requestAnimationFrame(() => paint(false));
  }

  // ---------------------------------------------------------------- input
  function bad(inp) { inp.classList.add("bad"); setTimeout(() => inp.classList.remove("bad"), 900); inp.focus(); }
  async function addTimer() {
    const d = $("#t-dur"), l = $("#t-label");
    if (!d.value.trim()) { bad(d); return; }
    const r = await op("timer_add", { text: d.value, label: l.value });
    if (!r.ok) { bad(d); return; }
    d.value = l.value = "";
  }
  async function addAlarm() {
    const t = $("#a-time"), l = $("#a-label");
    if (!t.value.trim()) { bad(t); return; }
    const r = await op("alarm_add", { text: t.value, label: l.value, repeat: C.rep });
    if (!r.ok) { bad(t); return; }
    t.value = l.value = "";
  }

  $("#t-presets").innerHTML = PRESETS.map(([s, n]) => `<button class="cbtn" data-preset="${s}">${n}</button>`).join("");
  $("#t-presets").addEventListener("click", (e) => { const b = e.target.closest("[data-preset]"); if (b) op("timer_add", { seconds: +b.dataset.preset }); });
  $("#t-start").onclick = addTimer;
  ["#t-dur", "#t-label"].forEach((s) => $(s).addEventListener("keydown", (e) => { if (e.key === "Enter") { e.preventDefault(); addTimer(); } }));
  $("#a-add").onclick = addAlarm;
  ["#a-time", "#a-label"].forEach((s) => $(s).addEventListener("keydown", (e) => { if (e.key === "Enter") { e.preventDefault(); addAlarm(); } }));
  $("#a-rep").onclick = () => {
    const order = ["once", "daily", "weekdays"];
    C.rep = order[(order.indexOf(C.rep) + 1) % 3]; $("#a-rep").textContent = REPEAT[C.rep];
  };
  $("#sw-main").onclick = () => op("sw_toggle");
  $("#sw-lap").onclick = () => op("sw_lap");
  $("#sw-reset").onclick = () => op("sw_reset");
  document.querySelector(".ctabs").addEventListener("click", (e) => { const b = e.target.closest("button[data-tab]"); if (b) setTab(b.dataset.tab); });
  $("#clockp").addEventListener("click", (e) => {
    const b = e.target.closest("[data-op]");
    if (b) op(b.dataset.op, b.dataset.id ? { id: b.dataset.id } : {});
  });
  $("#clock-close").onclick = close;
  $("#btn-clock").onclick = () => (C.open ? close() : open());
  document.addEventListener("visibilitychange", () => { if (C.open && !document.hidden) fetchState(true); });

  window.CLOCK = { open, close, isOpen: () => C.open };
})();
