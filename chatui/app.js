// Hey Claude chat window (WebView2). Talks to chat_window.py through window.pywebview.api, and receives
// messages from Hey Claude through HC.recv(msg). See chat_window.py for the protocol.
(function () {
  "use strict";
  const $ = (s) => document.querySelector(s);
  const el = (tag, cls, html) => { const e = document.createElement(tag); if (cls) e.className = cls; if (html != null) e.innerHTML = html; return e; };
  const icon = (id, cls) => `<svg${cls ? ` class="${cls}"` : ""}><use href="#i-${id}"/></svg>`;
  const esc = (s) => MD.esc(String(s == null ? "" : s));
  const api = () => (window.pywebview && window.pywebview.api) || null;
  const call = (name, ...args) => { const a = api(); return a ? a[name](...args) : Promise.resolve(null); };

  // exact model names ("Opus 5.5") arrive from Hey Claude in init / labels; these are only placeholders
  const LABELS = { quick: "Fast", haiku: "Haiku", sonnet: "Sonnet", opus: "Opus", skill: "Skill", local: "Instant", check: "Check" };
  const CHOICES_RE = /\s*\[choices:\s*([^\]]+)\]\s*/i;
  const S = {
    msgs: [], viewing: null, status: { state: "done" }, speaking: false, mic: null, usage: null, net: true, queued: 0,
    pick: { model: "auto", effort: "auto" }, atts: [], sent: [], sentI: null, live: null, paths: {}, busy: false,
  };
  const thread = $("#thread"), scroller = $("#scroll"), inp = $("#inp"), sendBtn = $("#send");

  // ================================================================== rendering
  function atBottom() { return scroller.scrollHeight - scroller.scrollTop - scroller.clientHeight < 40; }
  function toBottom(smooth) { scroller.scrollTo({ top: scroller.scrollHeight, behavior: smooth ? "smooth" : "auto" }); }
  function fmtTime(t) { return t ? new Date(t * 1000).toLocaleTimeString([], { hour: "numeric", minute: "2-digit" }) : ""; }

  function toolIcon(name) {
    if (/^(PowerShell|Bash)$/.test(name)) return "term";
    if (/^(Edit|Write|MultiEdit|NotebookEdit)$/.test(name)) return "edit";
    if (/^(Read)$/.test(name)) return "file";
    if (/^(Glob|Grep)$/.test(name)) return "search";
    if (/^(WebSearch|WebFetch)$/.test(name)) return "globe";
    if (/^(Task|Agent)$/.test(name)) return "agent";
    return "tool";
  }

  // Line diff (LCS) of an edit: unchanged lines plain, removed red, added green, long unchanged runs folded.
  function lineDiff(a, b) {
    const n = a.length, m = b.length;
    if (n * m > 400000) return a.map((l) => ["-", l]).concat(b.map((l) => ["+", l]));   // too big: plain swap
    const L = Array.from({ length: n + 1 }, () => new Uint32Array(m + 1));
    for (let i = n - 1; i >= 0; i--) for (let j = m - 1; j >= 0; j--)
      L[i][j] = a[i] === b[j] ? L[i + 1][j + 1] + 1 : Math.max(L[i + 1][j], L[i][j + 1]);
    const out = []; let i = 0, j = 0;
    while (i < n && j < m) {
      if (a[i] === b[j]) { out.push([" ", a[i]]); i++; j++; }
      else if (L[i + 1][j] >= L[i][j + 1]) out.push(["-", a[i++]]);
      else out.push(["+", b[j++]]);
    }
    while (i < n) out.push(["-", a[i++]]);
    while (j < m) out.push(["+", b[j++]]);
    return out;
  }
  function diffOps(inp) {
    if (Array.isArray(inp.edits)) return inp.edits.map((e) => lineDiff((e.old_string || "").split("\n"), (e.new_string || "").split("\n")));
    return [lineDiff((inp.old_string || "").split("\n"), (inp.new_string || "").split("\n"))];
  }
  function diffCounts(groups) {
    let a = 0, d = 0;
    groups.forEach((g) => g.forEach(([k]) => { if (k === "+") a++; else if (k === "-") d++; }));
    return { a, d };
  }
  function diffHtml(groups, replaceAll) {
    const CTX = 3;
    const parts = groups.map((ops) => {
      let html = "";
      for (let x = 0; x < ops.length; ) {
        if (ops[x][0] !== " ") { const [k, l] = ops[x++]; html += `<span class="${k === "+" ? "add" : "del"}">${k} ${esc(l)}</span>`; continue; }
        let y = x; while (y < ops.length && ops[y][0] === " ") y++;
        const run = ops.slice(x, y), first = x === 0, last = y === ops.length;
        const keepHead = first ? 0 : CTX, keepTail = last ? 0 : CTX;
        if (run.length > keepHead + keepTail + 1) {
          run.slice(0, keepHead).forEach(([, l]) => (html += `<span class="ctx">  ${esc(l)}</span>`));
          html += `<span class="fold">⋯ ${run.length - keepHead - keepTail} unchanged line${run.length - keepHead - keepTail > 1 ? "s" : ""}</span>`;
          run.slice(run.length - keepTail).forEach(([, l]) => (html += `<span class="ctx">  ${esc(l)}</span>`));
        } else run.forEach(([, l]) => (html += `<span class="ctx">  ${esc(l)}</span>`));
        x = y;
      }
      return html;
    });
    return (replaceAll ? `<span class="note">Every occurrence in the file was replaced.</span>` : "") +
      parts.join(`<span class="fold">· · ·</span>`);
  }
  function pathLabel(p, fallback) {
    if (!p) return esc(fallback);
    return `<a class="path" data-path="${esc(p)}" title="${esc(p)}\nOpen · right-click to show in folder">${esc(p.split(/[\\/]/).pop())}</a>` +
      ` <span style="opacity:.7">${esc(p.replace(/[\\/][^\\/]*$/, ""))}</span>`;
  }

  function stepEl(st) {
    // st: {k: "tool", id, name, summary, input, result?, error?} | {k: "think", text} | {k: "text", text}
    if (st.k === "think") {
      const d = el("details", "step");
      d.innerHTML = `<summary>${icon("chev", "chev")}${icon("bulb", "k")}<span class="s">Thinking</span></summary><div class="think">${esc(st.text)}</div>`;
      return d;
    }
    if (st.k === "text") {
      const d = el("div", "think"); d.textContent = st.text; return d;
    }
    const d = el("details", "step" + (st.error ? " err" : ""));
    let detail = "", cnt = "";
    const inpObj = st.input || {};
    if ((st.name === "Edit" || st.name === "MultiEdit") && (inpObj.old_string != null || Array.isArray(inpObj.edits))) {
      const groups = diffOps(inpObj), c = diffCounts(groups);
      cnt = `<span class="cnt"><span class="a">+${c.a}</span><span class="d">−${c.d}</span></span>`;
      detail += `<div class="detail"><div class="lbl">${pathLabel(inpObj.file_path, st.name)}</div><pre class="diff">${diffHtml(groups, inpObj.replace_all)}</pre></div>`;
    } else if (st.name === "Write" && inpObj.content != null) {
      const lines = (inpObj.content || "").split("\n");
      cnt = `<span class="cnt"><span class="a">+${lines.length}</span></span>`;
      detail += `<div class="detail"><div class="lbl">${pathLabel(inpObj.file_path, "Write")} · whole file</div><pre class="diff">${lines.map((l) => `<span class="add">+ ${esc(l)}</span>`).join("")}</pre></div>`;
    } else if (inpObj.command) {
      detail += `<div class="detail"><div class="lbl">${esc(st.name)}</div><pre>${esc(inpObj.command)}</pre></div>`;
    } else if (Object.keys(inpObj).length) {
      detail += `<div class="detail"><div class="lbl">Input</div><pre>${esc(JSON.stringify(inpObj, null, 2))}</pre></div>`;
    }
    if (st.result != null && st.result !== "") {
      detail += `<div class="detail"><div class="lbl">${st.error ? "Error" : "Result"}</div><pre>${esc(st.result)}</pre></div>`;
    }
    d.innerHTML = `<summary>${icon("chev", "chev")}${icon(toolIcon(st.name), "k")}<span class="s">${esc(st.summary || st.name)}</span>${cnt}</summary>${detail}`;
    return d;
  }

  function stepsEl(steps, open) {
    const tools = steps.filter((s) => s.k === "tool").length;
    const thinks = steps.filter((s) => s.k === "think").length;
    const label = tools ? `Used ${tools} tool${tools > 1 ? "s" : ""}` : thinks ? "Thought it through" : "Worked on it";
    const d = el("details", "steps");
    if (open) d.open = true;
    d.innerHTML = `<summary>${icon("chev", "chev")}<span>${label}</span></summary>`;
    const list = el("div", "list");
    steps.forEach((s) => list.appendChild(stepEl(s)));
    d.appendChild(list);
    return d;
  }

  function lastUserAfter(i) { return S.msgs.slice(i + 1).some((m) => m.role === "user"); }

  function msgEl(m, idx, list) {
    const role = m.role;
    if (role === "divider") return el("div", "msg divider", esc(m.text));
    if (role === "note") return el("div", "msg note", MD.inline(m.text || ""));
    if (role === "user") {
      const d = el("div", "msg user");
      const b = el("div", "bubble");
      b.innerHTML = (m.text || "").split("\n").map((l) => MD.inline(l)).join("<br>");
      d.appendChild(b);
      const bits = [];
      if (m.source === "voice") bits.push(icon("voice") + "Said");
      if (m.t) bits.push(fmtTime(m.t));
      if (bits.length) d.appendChild(el("div", "via", bits.join(" · ")));
      return d;
    }
    // assistant
    const d = el("div", "msg asst" + (m.handler === "check" ? " check" : ""));
    if (m.handler === "check") d.appendChild(el("div", "checkhead", `${icon("check")}<span>Checked after the task</span>`));
    let text = m.text || "";
    let choices = null;
    const cm = CHOICES_RE.exec(text);
    if (cm) { choices = cm[1].split("|").map((s) => s.trim()).filter(Boolean); text = text.replace(CHOICES_RE, "\n").trim(); }
    if (m.steps && m.steps.length) d.appendChild(stepsEl(m.steps, false));
    const body = el("div", "body", MD.render(text));
    d.appendChild(body);
    if (choices && choices.length) {
      const live = list === S.msgs && !S.viewing;
      const answered = !live || lastUserAfter(idx);
      const c = el("div", "choices" + (answered ? " done" : ""));
      choices.forEach((ch, k) => {
        const b = el("button", "choice", `<span class="n">${k + 1}</span><span>${esc(ch)}</span>`);
        b.onclick = () => { if (c.classList.contains("done")) return; c.classList.add("done"); b.classList.add("picked"); send(ch); };
        c.appendChild(b);
      });
      d.appendChild(c);
    }
    const who = m.skill ? `Skill · ${m.skill}` : (m.label || LABELS[m.handler] || "");
    const tools = el("div", "tools", `<button class="ib" title="Copy">${icon("copy")}</button><span class="who">${esc(who)}${m.t ? " · " + fmtTime(m.t) : ""}</span>`);
    tools.querySelector("button").onclick = (e) => copy(text, e.currentTarget);
    d.appendChild(tools);
    return d;
  }

  function renderAll() {
    const list = S.viewing ? S.viewing.msgs : S.msgs;
    thread.innerHTML = "";
    if (!list.length) {
      thread.appendChild(el("div", "", `<div id="empty"><div class="big"><span class="spark">${icon("spark")}</span> How can I help?</div>` +
        `<div>Say “Hey Claude”, or type below. Drop files here to share them.</div></div>`));
    }
    list.forEach((m, i) => thread.appendChild(msgEl(m, i, list)));
    if (S.live && !S.viewing) thread.appendChild(S.live.el);
    toBottom(false);
    updateJump();
  }

  function addMsg(m) {
    if (m.role === "assistant" || m.role === "note") dropLive(m);
    const stick = atBottom() || m.role === "user";
    S.msgs.push(m);
    if (S.viewing) return;
    const empty = $("#empty"); if (empty) empty.parentElement.remove();
    // a newer message answers older question cards
    if (m.role === "user") thread.querySelectorAll(".choices:not(.done)").forEach((c) => c.classList.add("done"));
    const node = msgEl(m, S.msgs.length - 1, S.msgs);
    if (S.live && S.live.el.parentNode === thread) thread.insertBefore(node, S.live.el); else thread.appendChild(node);
    if (stick) toBottom(true);
    updateJump();
  }

  // ---------------------------------------------------------------- the live "working" block
  function ensureLive(title) {
    if (!S.live) {
      const e = el("div", "msg asst");
      e.innerHTML = `<div class="live"><svg class="spark-spin"><use href="#i-spark"/></svg><span class="shimmer"></span></div><div class="steps-live"></div>`;
      S.live = { el: e, steps: [], byId: {} };
      if (!S.viewing) { thread.appendChild(e); if (atBottom()) toBottom(true); }
    }
    if (title) S.live.el.querySelector(".shimmer").textContent = title;
  }
  function dropLive(m) {
    if (!S.live) return;
    if (m && m.role === "assistant" && !m.steps && S.live.steps.length) m.steps = S.live.steps;   // keep what it did
    S.live.el.remove();
    S.live = null;
  }
  // The reply as it's being written (markers like [keep] / [choices: ...] hidden, half-typed ones too).
  function cleanDraft(t) {
    return (t || "").replace(/\[(keep|silent|speak|ignore|escalate)\]/gi, "")
      .replace(/\s*\[choices:[^\]]*\]\s*/gi, "\n").replace(/\[[^\]\n]{0,40}$/, "").trim();
  }
  function setDraft(text) {
    const L = S.live; if (!L) return;
    let box = L.el.querySelector(".draft");
    const t = cleanDraft(text);
    if (!t) { if (box) box.remove(); return; }
    const stick = atBottom();
    if (!box) { box = el("div", "body draft"); L.el.appendChild(box); }
    box.innerHTML = MD.render(t);
    const last = box.lastElementChild || box;
    last.insertAdjacentHTML("beforeend", '<span class="caret"></span>');
    if (stick) toBottom(false);
  }
  function liveEvent(ev) {
    ensureLive();
    const L = S.live;
    if (ev.k === "draft") { setDraft(ev.text); return; }
    if (ev.k === "result") {
      const st = L.byId[ev.id];
      if (st) { st.result = ev.text; st.error = !!ev.error; rerenderLiveSteps(); }
      return;
    }
    L.steps.push(ev);
    if (ev.id) L.byId[ev.id] = ev;
    rerenderLiveSteps();
  }
  function rerenderLiveSteps() {
    const box = S.live.el.querySelector(".steps-live");
    const stick = atBottom();
    box.innerHTML = "";
    if (S.live.steps.length) {
      const list = el("div", "steps"); const inner = el("div", "list");
      S.live.steps.forEach((s) => inner.appendChild(stepEl(s)));
      list.appendChild(inner); box.appendChild(list);
    }
    if (stick) toBottom(false);
  }

  // ================================================================== status / header
  function setStatus(st) {
    S.status = st || { state: "done" };
    const s = S.status.state;
    const box = $("#status"), txt = box.querySelector("span");
    box.className = "";
    let label = "Ready";
    if (S.mic && S.mic !== "on battery") label = `Mic off · ${S.mic}`;
    if (S.mic === "on battery") label = "Wake word off on battery · press the mic to talk";
    // listening bar / chips
    const listen = $("#listen"), chip = $("#chip");
    listen.classList.remove("show"); chip.classList.remove("show");
    if (s === "listen") {
      box.className = "listen";
      if (S.status.kind === "open" || S.status.kind === "answer") {
        label = S.status.kind === "answer" ? "Listening for your answer" : "Listening · just keep talking";
        chip.textContent = S.status.kind === "answer" ? "Listening for your answer… (or type it)" : "Still listening — just talk";
        chip.classList.add("show");
      } else {
        label = "Listening";
        listen.querySelector(".t").textContent = S.status.detail || "Listening…";
        listen.classList.add("show");
      }
      $("#mic").classList.add("live");
    } else { $("#mic").classList.remove("live"); }
    if (s === "think" || s === "act") {
      box.className = "work";
      label = S.status.title || "Working";
      ensureLive(S.status.title + (S.status.detail && s === "act" ? " — " + S.status.detail : ""));
      S.busy = true;
    } else {
      S.busy = false;
      if (S.live && !S.live.steps.length && s !== "listen") dropLive(null);
    }
    if (s === "error") { label = S.status.title || "Something went wrong"; }
    if (S.speaking && s !== "listen") { box.className = "speak"; label = "Speaking"; }   // early listening shows as listening
    if (!S.net) { box.className = "off"; label = "Offline"; }
    txt.textContent = label;
    updateSend();
  }

  function setUsage(u) {
    S.usage = u;
    const box = $("#usage");
    if (!u || u.five_hour == null) { box.classList.add("hidden"); return; }
    const p5 = Math.round(u.five_hour * 100), pw = u.seven_day != null ? Math.round(u.seven_day * 100) : null;
    box.classList.remove("hidden", "warn", "full");
    if (p5 >= 95) box.classList.add("full"); else if (p5 >= 80) box.classList.add("warn");
    box.querySelector("i").style.width = Math.min(100, p5) + "%";
    box.querySelector("span").textContent = `${p5}%`;
    box.title = `Plan usage: 5-hour limit ${p5}%` + (pw != null ? ` · weekly ${pw}%` : "");
  }

  function setNet(ok, queued) {
    S.net = ok; S.queued = queued || 0;
    const b = $("#banner");
    if (!ok) {
      b.className = "show off";
      b.querySelector("span").textContent = "You're offline. " + (S.queued ? `${S.queued} request${S.queued > 1 ? "s" : ""} will run` : "Requests run") + " as soon as the internet is back.";
      b.querySelector("button").textContent = "";
    } else if (b.classList.contains("off")) {
      b.className = "";
    }
    setStatus(S.status);
  }

  function applyTheme(t) {
    if (!t) return;
    const r = document.documentElement;
    r.dataset.theme = t.dark ? "dark" : "light";
    r.dataset.font = t.font === "sans" ? "sans" : "serif";
    if (t.accent) r.style.setProperty("--accent", t.accent);
    if (t.font_size) r.style.setProperty("--fs", t.font_size + "px");
    S.theme = t;
  }

  const effortName = (e) => e === "auto" ? "Auto" : e === "xhigh" ? "Extra high" : e[0].toUpperCase() + e.slice(1);
  function setPick(p) {
    S.pick = p || { model: "auto", effort: "auto" };
    const m = S.pick.model, e = S.pick.effort;
    let label = "Auto";
    if (m !== "auto" || e !== "auto") label = (m === "auto" ? "Auto" : LABELS[m] || m) + (e !== "auto" ? ` · ${effortName(e)}` : "");
    $("#pick span").textContent = label;
  }

  // ================================================================== composer
  function updateSend() {
    const has = inp.value.trim() || S.atts.length;
    const stop = !has && (S.busy || S.speaking);
    sendBtn.classList.toggle("stop", stop);
    sendBtn.innerHTML = icon(stop ? "stop" : "up");
    sendBtn.title = stop ? (S.speaking && !S.busy ? "Stop speaking" : "Stop") : "Send (Enter)";
    sendBtn.disabled = !has && !stop;
  }
  function autosize() { inp.style.height = "auto"; inp.style.height = Math.min(inp.scrollHeight, window.innerHeight * 0.4) + "px"; }

  function send(textArg) {
    const text = (textArg != null ? textArg : inp.value).trim();
    if (!text && !S.atts.length) return;
    if (S.viewing) exitView();
    const atts = S.atts.map((a) => a.path);
    let shown = text;
    if (atts.length) shown += (shown ? "\n\n" : "") + "(Attached files: " + atts.join("; ") + ")";
    addMsg({ role: "user", text: shown, source: "typed", t: Date.now() / 1000 });
    call("action", ["send", shown, { attachments: atts, model: S.pick.model, effort: S.pick.effort }]);
    if (text) { S.sent.push(text); S.sentI = null; }
    if (textArg == null) { inp.value = ""; autosize(); }
    S.atts = []; renderAtts(); updateSend();
  }

  function stopOrSend() {
    if (sendBtn.classList.contains("stop")) { call("action", [S.busy ? "stop" : "hush"]); return; }
    send();
  }

  // ---------------------------------------------------------------- attachments
  function renderAtts() {
    const box = $("#atts"); box.innerHTML = "";
    S.atts.forEach((a, i) => {
      const d = el("div", "att", (a.thumb ? `<img src="${a.thumb}">` : icon("file")) + `<span title="${esc(a.path)}">${esc(a.name)}</span><button title="Remove">${icon("x")}</button>`);
      d.querySelector("button").onclick = () => { S.atts.splice(i, 1); renderAtts(); updateSend(); };
      box.appendChild(d);
    });
  }
  async function addFileObj(f) {
    if (f.size > 25 * 1024 * 1024) { toast(`${f.name} is over 25 MB.`); return; }
    const b64 = await new Promise((res, rej) => {
      const r = new FileReader();
      r.onload = () => res(String(r.result).split(",")[1] || "");
      r.onerror = rej; r.readAsDataURL(f);
    });
    const out = await call("save_upload", f.name || "pasted.png", b64);
    if (!out || out.error) { toast(out ? out.error : "Couldn't add the file."); return; }
    const thumb = /^image\//.test(f.type) ? `data:${f.type};base64,${b64}` : null;
    S.atts.push({ path: out.path, name: f.name || "pasted image", thumb });
    renderAtts(); updateSend();
  }
  async function pickFiles() {
    const paths = await call("pick_files");
    (paths || []).forEach((p) => S.atts.push({ path: p, name: p.split("\\").pop() }));
    renderAtts(); updateSend(); inp.focus();
  }

  // ================================================================== menus
  function openMenu(menu, anchor, build) {
    closeMenus();
    menu.innerHTML = ""; build(menu);
    const r = anchor.getBoundingClientRect();
    menu.classList.add("show");
    const mw = menu.offsetWidth, mh = menu.offsetHeight;
    let x = Math.min(r.right - mw, window.innerWidth - mw - 8); x = Math.max(8, x);
    let y = r.bottom + 6; if (y + mh > window.innerHeight - 8) y = r.top - mh - 6;
    menu.style.left = x + "px"; menu.style.top = y + "px";
  }
  function closeMenus() { document.querySelectorAll(".menu.show").forEach((m) => m.classList.remove("show")); }
  function mi(menu, label, fn, sel, sub) {
    const b = el("button", "mi" + (sel ? " sel" : ""), `<span>${esc(label)}${sub ? `<div class="sub">${esc(sub)}</div>` : ""}</span><span class="chk">${icon("check")}</span>`);
    b.onclick = () => { closeMenus(); fn(); };
    menu.appendChild(b);
  }
  const mh = (menu, t) => menu.appendChild(el("div", "mh", esc(t)));
  const sep = (menu) => menu.appendChild(el("div", "sep"));

  function pickMenu() {
    openMenu($("#menu-pick"), $("#pick"), (m) => {
      const setP = (k, v) => { const p = Object.assign({}, S.pick, { [k]: v }); setPick(p); call("action", ["pick", p]); };
      mh(m, "Model (this chat)");
      mi(m, "Auto", () => setP("model", "auto"), S.pick.model === "auto", "Picks the model for each request");
      mi(m, LABELS.haiku, () => setP("model", "haiku"), S.pick.model === "haiku", "Fastest");
      mi(m, LABELS.sonnet, () => setP("model", "sonnet"), S.pick.model === "sonnet", "Smart and quick");
      mi(m, LABELS.opus, () => setP("model", "opus"), S.pick.model === "opus", "Most capable");
      sep(m); mh(m, "Effort");
      ["auto", "low", "medium", "high", "xhigh", "max"].forEach((e) =>
        mi(m, effortName(e), () => setP("effort", e), S.pick.effort === e));
    });
  }
  function moreMenu() {
    openMenu($("#menu-more"), $("#btn-menu"), (m) => {
      const t = S.theme || {};
      mh(m, "Appearance");
      mi(m, "Dark", () => call("action", ["set", "chat_theme", "dark"]), t.mode === "dark");
      mi(m, "Light", () => call("action", ["set", "chat_theme", "light"]), t.mode === "light");
      mi(m, "Match Windows", () => call("action", ["set", "chat_theme", "system"]), t.mode === "system");
      mi(m, "Serif replies (like the Claude app)", () => call("action", ["set", "chat_font", t.font === "sans" ? "serif" : "sans"]), t.font !== "sans");
      mi(m, "Larger text", () => call("action", ["set", "chat_font_size", Math.min(22, (t.font_size || 15) + 1)]));
      mi(m, "Smaller text", () => call("action", ["set", "chat_font_size", Math.max(11, (t.font_size || 15) - 1)]));
      sep(m);
      mi(m, "Learn my voice", () => call("action", ["enroll"]));
      if (S.paths.conv) mi(m, "Open conversation logs", () => call("open_path", S.paths.conv));
      if (S.paths.settings) mi(m, "Open settings file", () => call("open_path", S.paths.settings));
      sep(m);
      danger(m, "Restart Hey Claude", "restart");
      danger(m, "Shut down Hey Claude", "shutdown");
    });
  }
  // Restarts / quits the program (never the computer): the first click arms it, a second within 4 s confirms.
  function danger(menu, label, action) {
    const b = el("button", "mi", `<span>${esc(label)}</span><span class="chk"></span>`);
    let armed = 0;
    b.onclick = (e) => {
      e.stopPropagation();
      if (Date.now() - armed < 4000) { closeMenus(); call("action", [action]); return; }
      armed = Date.now();
      b.firstChild.textContent = "Click again to " + (action === "restart" ? "restart" : "shut down");
      setTimeout(() => { b.firstChild.textContent = label; armed = 0; }, 4000);
    };
    menu.appendChild(b);
  }

  // ================================================================== previous chats
  async function toggleSide(force) {
    const app = $("#app");
    const open = force != null ? force : !app.classList.contains("side-open");
    app.classList.toggle("side-open", open);
    if (!open) return;
    const rows = (await call("list_chats")) || [];
    const box = $("#chats"); box.innerHTML = "";
    const now = new Date(); const today = new Date(now.getFullYear(), now.getMonth(), now.getDate()).getTime() / 1000;
    let grp = null;
    rows.forEach((r) => {
      const g = r.t >= today ? "Today" : r.t >= today - 86400 ? "Yesterday" : r.t >= today - 6 * 86400 ? "Previous 7 days"
        : new Date(r.t * 1000).toLocaleDateString([], { month: "long", year: "numeric" });
      if (g !== grp) { box.appendChild(el("div", "daygrp", esc(g))); grp = g; }
      const b = el("button", "chatrow" + (S.current && r.name === S.current ? " cur" : ""), esc(r.title));
      b.title = `${r.title}\n${new Date(r.t * 1000).toLocaleString()} · ${r.n} messages`;
      b.onclick = () => (S.current && r.name === S.current ? exitView() : viewChat(r));
      box.appendChild(b);
    });
    if (!rows.length) box.appendChild(el("div", "daygrp", "No conversations yet"));
  }
  async function viewChat(r) {
    const msgs = await call("load_chat", r.name);
    if (!Array.isArray(msgs)) { toast("Couldn't open that chat."); return; }
    S.viewing = { name: r.name, msgs };
    const v = $("#viewing");
    v.querySelector("span").textContent = `Viewing “${r.title}” · ${new Date(r.t * 1000).toLocaleString([], { dateStyle: "medium", timeStyle: "short" })}`;
    v.classList.add("show");
    if (window.innerWidth < 700) toggleSide(false);
    renderAll();
    scroller.scrollTop = 0;
  }
  function exitView() {
    S.viewing = null; $("#viewing").classList.remove("show"); renderAll();
  }

  // ================================================================== misc
  let toastT = 0;
  function toast(text, secs) {
    const t = $("#toast"); t.textContent = text; t.classList.add("show");
    clearTimeout(toastT); toastT = setTimeout(() => t.classList.remove("show"), (secs || 2.4) * 1000);
  }
  async function copy(text, btn) {
    const ok = await call("copy", text);
    if (btn) { const old = btn.innerHTML; btn.innerHTML = icon("check"); setTimeout(() => (btn.innerHTML = old), 1200); }
    if (!ok) toast("Couldn't copy.");
  }
  function updateJump() { $("#jump").classList.toggle("show", !atBottom()); }

  // file path previews (hover)
  const infoCache = {};
  let prevT = 0;
  async function showPreview(a, x, y) {
    const p = a.dataset.path;
    const info = infoCache[p] || (infoCache[p] = await call("file_info", p));
    const pv = $("#preview");
    if (!info || (!info.image && !info.text)) { pv.classList.remove("show"); return; }
    pv.innerHTML = info.image ? `<img src="${info.image}">` : `<pre>${esc(info.text.slice(0, 1500))}</pre>`;
    pv.classList.add("show");
    const w = pv.offsetWidth, h = pv.offsetHeight;
    pv.style.left = Math.min(x + 12, window.innerWidth - w - 8) + "px";
    pv.style.top = (y + h + 20 > window.innerHeight ? y - h - 12 : y + 18) + "px";
  }

  // ================================================================== messages from Hey Claude
  const HC = (window.HC = {
    recv(msg) {
      switch (msg.t) {
        case "init":
          S.msgs = msg.msgs || []; S.paths = msg.paths || {}; S.current = msg.current || null;
          Object.assign(LABELS, msg.labels || {});
          applyTheme(msg.theme); setUsage(msg.usage); setPick(msg.pick); S.mic = msg.mic || null;
          S.speaking = !!msg.speaking; setNet(msg.net !== false, msg.queued);
          renderAll(); setStatus(msg.status);
          if (window.NOTICES) NOTICES.load();
          break;
        case "add": addMsg(msg.msg); break;
        case "load":                                   // an older chat was picked back up
          S.msgs = msg.msgs || []; S.current = msg.current || null; dropLive(null);
          setPick({ model: "auto", effort: "auto" });
          S.viewing = null; $("#viewing").classList.remove("show");
          renderAll(); toBottom(false);
          if ($("#app").classList.contains("side-open")) toggleSide(true);
          toast("Continuing this chat. Hey Claude has it as context.");
          inp.focus();
          break;
        case "status": setStatus(msg); break;
        case "event": if (!S.viewing || true) liveEvent(msg.ev); break;
        case "reset":
          S.current = msg.current || null; setPick({ model: "auto", effort: "auto" }); dropLive(null);
          if (msg.manual) { S.msgs = []; renderAll(); toast("New conversation started. The old one is saved."); }
          else addMsg({ role: "divider", text: "New conversation · " + fmtTime(Date.now() / 1000) });
          break;
        case "speaking": S.speaking = !!msg.on; setStatus(S.status); break;
        case "mic": S.mic = msg.reason || null; setStatus(S.status); break;
        case "toast": toast(msg.text, msg.seconds); break;
        case "usage": setUsage(msg.usage); break;
        case "net": setNet(msg.ok, msg.queued); break;
        case "theme": applyTheme(msg.theme); break;
        case "pick": setPick(msg.pick); break;
        case "labels": Object.assign(LABELS, msg.labels || {}); setPick(S.pick); break;
        case "focus": if ((!S.status || S.status.state !== "listen") && !(window.CLOCK && CLOCK.isOpen()) && !(window.NOTICES && NOTICES.isOpen())) inp.focus(); break;
        case "clock": if (window.CLOCK) CLOCK.open(msg.tab); break;
        case "notices": if (window.NOTICES) (msg.open ? NOTICES.open() : NOTICES.load()); break;
      }
    },
  });

  // ================================================================== wiring
  inp.addEventListener("input", () => { autosize(); updateSend(); });
  inp.addEventListener("keydown", (e) => {
    if (e.key === "Enter" && !e.shiftKey && !e.isComposing) { e.preventDefault(); send(); return; }
    if (e.key === "ArrowUp" && (!inp.value || S.sentI != null) && S.sent.length) {
      e.preventDefault(); S.sentI = S.sentI == null ? S.sent.length - 1 : Math.max(0, S.sentI - 1);
      inp.value = S.sent[S.sentI]; autosize(); updateSend();
    } else if (e.key === "ArrowDown" && S.sentI != null) {
      e.preventDefault(); S.sentI++;
      if (S.sentI >= S.sent.length) { S.sentI = null; inp.value = ""; } else inp.value = S.sent[S.sentI];
      autosize(); updateSend();
    }
  });
  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape") {
      if (document.querySelector(".menu.show")) closeMenus();
      else if (window.CLOCK && CLOCK.isOpen()) CLOCK.close();
      else if (window.NOTICES && NOTICES.isOpen()) NOTICES.close();
      else if ($("#listen").classList.contains("show")) call("action", ["cancel"]);
      else call("hide");
    } else if (e.ctrlKey && (e.key === "n" || e.key === "N")) { e.preventDefault(); call("action", ["new"]); }
  });
  sendBtn.onclick = stopOrSend;
  $("#btn-att").onclick = pickFiles;
  $("#mic").onclick = () => call("action", ["mic"]);
  $("#pick").onclick = pickMenu;
  $("#btn-menu").onclick = moreMenu;
  $("#btn-new").onclick = () => call("action", ["new"]);
  $("#btn-side").onclick = () => toggleSide();
  $("#side-close").onclick = () => toggleSide(false);
  $("#view-back").onclick = exitView;
  $("#view-continue").onclick = () => { if (S.viewing) call("action", ["continue", S.viewing.name]); };
  $("#listen-ok").onclick = () => call("action", ["finish"]);
  $("#listen-x").onclick = () => call("action", ["cancel"]);
  $("#jump").onclick = () => toBottom(true);
  scroller.addEventListener("scroll", updateJump);
  document.addEventListener("mousedown", (e) => { if (!e.target.closest(".menu") && !e.target.closest("#pick") && !e.target.closest("#btn-menu")) closeMenus(); });

  thread.addEventListener("click", (e) => {
    const a = e.target.closest("a");
    if (a && a.classList.contains("path")) {
      e.preventDefault();
      call("open_path", a.dataset.path).then((err) => err && toast(err));
    } else if (a && a.classList.contains("url")) {
      e.preventDefault(); call("open_path", a.getAttribute("href"));
    }
    const cc = e.target.closest(".copycode");
    if (cc) { const code = cc.closest(".code").querySelector("code").textContent; copy(code, null); cc.textContent = "Copied"; setTimeout(() => (cc.textContent = "Copy"), 1200); }
  });
  thread.addEventListener("contextmenu", (e) => {
    const a = e.target.closest("a.path");
    if (a) { e.preventDefault(); call("reveal", a.dataset.path).then((err) => err && toast(err)); }
  });
  thread.addEventListener("mouseover", (e) => {
    const a = e.target.closest("a.path");
    clearTimeout(prevT);
    if (a) prevT = setTimeout(() => showPreview(a, e.clientX, e.clientY), 350);
    else $("#preview").classList.remove("show");
  });

  // drag & drop / paste files (WebView2 would otherwise navigate to a dropped file)
  ["dragenter", "dragover"].forEach((t) => document.addEventListener(t, (e) => { e.preventDefault(); $("#composer").classList.add("drag"); }));
  document.addEventListener("dragleave", (e) => { if (!e.relatedTarget) $("#composer").classList.remove("drag"); });
  document.addEventListener("drop", (e) => {
    e.preventDefault(); $("#composer").classList.remove("drag");
    [...(e.dataTransfer.files || [])].forEach(addFileObj);
  });
  inp.addEventListener("paste", (e) => {
    const files = [...((e.clipboardData && e.clipboardData.files) || [])];
    if (files.length) { e.preventDefault(); files.forEach(addFileObj); }
  });

  function boot() { renderAll(); setStatus(S.status); updateSend(); call("ready"); inp.focus(); }
  if (window.pywebview && window.pywebview.api) boot(); else window.addEventListener("pywebviewready", boot);
})();
