// EIDOL — a chat-first interface with its own memory. The presence runs behind it.
const $ = (id) => document.getElementById(id);
const api = (path, body) => fetch(path, body === undefined ? {} : {
  method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
let NAME = "EIDOL", WAKE = "eidol", USER = "", WAKE_RE = /\beidol\b/;
let mode = "idle";                    // idle | listening | thinking | working | speaking | attention | muted | error
let active = false, awaitingCommand = false, pushToTalk = false, speaking = false, busy = false;
let muted = false, paused = false, pendingApproval = null;
let LOCAL = ["localhost", "127.0.0.1", "[::1]"].includes(location.hostname);   // on the home computer itself?
const ORB = (window.EIDOL_STATE = window.EIDOL_STATE || { mode: "idle", level: 0 });   // read by orb.js (the chrome presence)

function toast(msg, ms = 5000) {
  const t = $("toast"); t.textContent = msg; t.classList.remove("hidden");
  clearTimeout(t._h); t._h = setTimeout(() => t.classList.add("hidden"), ms);
}
const md = (t) => (window.marked && window.DOMPurify) ? DOMPurify.sanitize(marked.parse(t || "")) : null;
const esc = (s) => String(s ?? "").replace(/[&<>"]/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
const fmtMin = (secs) => { const m = Math.round(secs / 60); return m >= 60 ? `${Math.floor(m / 60)}h ${m % 60}m` : `${m}m`; };

const STATE_WORDS = { idle: "resting", listening: "listening", thinking: "thinking", working: "working",
  speaking: "speaking", attention: "has something for you", waiting: "waiting for you", muted: "muted", error: "something's wrong" };
function setMode(m, label) {
  mode = m; ORB.mode = m; document.body.dataset.mode = m;
  $("state").className = "state mono " + m;
  $("state").textContent = label || (m === "idle" && active ? `say “${WAKE}”` : STATE_WORDS[m] || m);
  const bodyMode = m === "listening" ? "listening" : "idle";
  if (setMode._last !== bodyMode) { setMode._last = bodyMode; api("/api/ui_state", { mode: bodyMode }).catch(() => {}); }
}

// ======================= status chips =======================
async function refreshStatus() {
  try {
    const res = await fetch("/api/status");
    if (res.status === 401) { location.href = "/pair"; return; }
    const s = await res.json();
    LOCAL = s.local; $("homeOs").textContent = s.home_os || "—";
    NAME = s.name; WAKE = (s.wake_word || "eidol").toLowerCase(); USER = s.user || "";
    const words = [WAKE].concat(s.wake_aliases || []).map(w => w.replace(/[.*+?^${}()|[\]\\]/g, "\\$&").replace(/\s+/g, "\\s+"));
    WAKE_RE = new RegExp("\\b(" + words.join("|") + ")\\b");
    $("name").textContent = NAME.toUpperCase(); document.title = NAME; $("wakeWord").textContent = WAKE;
    $("input").placeholder = `Talk to ${NAME}…`;
    const since = s.present_since ? fmtMin(Date.now() / 1000 - s.present_since) : "";
    $("chipPresence").textContent = s.present ? `you're here · ${since}` : "you're away";
    $("chipPresence").className = "chip" + (s.present ? " here" : "");
    $("chipBrain").textContent = s.ok ? (s.mirror_active ? `you · ${s.brain}` : s.brain) : "brain offline";
    $("chipBrain").className = "chip" + (s.ok ? (s.mirror_active ? " warn" : "") : " off");
    $("chipBody").textContent = s.body ? "body linked" : "no body";
    $("chipBody").className = "chip" + (s.body ? " here" : " off");
    setMuted(s.muted, false);
    if (!s.ok && !refreshStatus._warned) { refreshStatus._warned = true; toast(s.error, 12000); setMode("error", "brain offline"); }
    if (s.ok && mode === "error") setMode("idle");
  } catch { $("chipBrain").textContent = "server offline"; }
}
refreshStatus(); setInterval(refreshStatus, 10000);

// ======================= model menu (pick the brain that fits the moment) =======================
let pendingModel = null, pullWatching = false;
async function loadModels() {
  let m;
  try { m = await (await fetch("/api/models")).json(); } catch { return; }
  const sel = $("modelSelect"), opts = m.options || [];
  sel.innerHTML = "";
  opts.forEach(o => {
    const op = document.createElement("option");
    op.value = o.model; op.dataset.installed = o.installed ? "1" : "0";
    op.textContent = `${o.label} · ${o.model}${o.installed ? "" : `  (download ${o.size})`}`;
    sel.appendChild(op);
  });
  (m.installed || []).filter(x => !opts.some(o => o.model === x)).forEach(x => {
    const op = document.createElement("option"); op.value = x; op.dataset.installed = "1"; op.textContent = `Other · ${x}`; sel.appendChild(op);
  });
  if (m.mirror_active) { const op = document.createElement("option"); op.value = m.current; op.textContent = `You · ${m.current}`; op.dataset.installed = "1"; sel.appendChild(op); }
  sel.value = m.mirror_active ? m.current : (m.current || "");
  fetch("/api/hardware").then(r => r.json()).then(h => { const el = $("hwHint"); if (el) el.textContent = h.hint || ""; }).catch(() => {});
  sel.title = (opts.find(o => o.model === m.current) || {}).note || "";
  if (m.pull && m.pull.running && !pullWatching) watchPull();
}
$("modelSelect").onchange = async (e) => {
  const want = e.target.value, op = e.target.selectedOptions[0];
  if (op && op.dataset.installed === "1") {
    const j = await (await api("/api/model", { model: want })).json();
    if (j.error) toast(j.error, 7000);
    else toast(`Now using ${want}. Replies come from this brain from the next message.`, 3500);
    refreshStatus(); loadModels(); return;
  }
  if (!LOCAL) { toast("Download models from the home computer.", 5000); return loadModels(); }
  pendingModel = want;
  const j = await (await api("/api/models/pull", { model: want })).json();
  if (j.error) { pendingModel = null; toast(j.error, 8000); return loadModels(); }
  watchPull();
};
async function watchPull() {
  pullWatching = true;
  let m;
  try { m = await (await fetch("/api/models")).json(); } catch { return setTimeout(watchPull, 3000); }
  const p = m.pull || {}, bar = $("pullBar");
  if (p.running) {
    bar.classList.remove("hidden");
    $("pullText").textContent = `Downloading ${p.model}… ${p.pct ? p.pct + "%" : (p.status || "")}`;
    $("pullFill").style.width = (p.pct || 0) + "%";
    return setTimeout(watchPull, 1500);
  }
  pullWatching = false; bar.classList.add("hidden");
  if (p.error) { pendingModel = null; toast("Download failed: " + p.error, 9000); return loadModels(); }
  if (pendingModel) {
    const want = pendingModel; pendingModel = null;
    const j = await (await api("/api/model", { model: want })).json();
    if (!j.error) toast(`${want} is ready and now in use.`, 4000);
  }
  refreshStatus(); loadModels();
}
loadModels(); setInterval(loadModels, 30000);

// ======================= new chat & suggestions =======================

function setMuted(on, send = true) {
  muted = on; $("muteBtn").textContent = on ? "muted" : "mute"; $("muteBtn").classList.toggle("warn", on);
  if (send) api("/api/mute", { on });
  if (on && !busy) setMode("muted"); else if (!on && mode === "muted") setMode("idle");
}
$("muteBtn").onclick = () => setMuted(!muted);

// ======================= live events from EIDOL =======================
function connectEvents() {
  const es = new EventSource("/api/events");
  es.onmessage = (e) => {
    const ev = JSON.parse(e.data);
    if (ev.type === "proactive" || ev.type === "reminder") { addUnprompted(ev); if (!LOCAL && ev.speak_remote) speakHere(ev.text); }
    else if (ev.type === "devices") { if ($("tab-memory").classList.contains("on")) loadDevices(); }
    else if (ev.type === "speaking") { speaking = ev.on; if (ev.on) setMode("speaking"); else if (mode === "speaking") setMode(busy ? "thinking" : "idle"); }
    else if (ev.type === "muted") setMuted(ev.on, false);
    else if (ev.type === "presence") refreshStatus();
  };
  es.onerror = () => { es.close(); setTimeout(connectEvents, 4000); };
}
connectEvents();

// ======================= tabs =======================
document.querySelectorAll(".tabs button").forEach(b => b.onclick = () => showTab(b.dataset.tab));

// ======================= talk log =======================
// ======================= chats: each one has its own thread, memory and running state =======================
const convs = new Map();          // id -> { id, title, box }
const running = new Set();        // chat ids that are still answering
let curConv = "main", log = null;
const emptyHTML = () => `<div class="empty"><h1>What's on your mind?</h1>
  <p>It thinks on this computer. A cloud brain is used only if you pick one in the Model menu.</p>
  <div class="suggest">
    <button type="button" data-say="What do you remember about me?">What do you remember about me?</button>
    <button type="button" data-say="Help me plan the next two hours. Ask me what matters first.">Plan my next two hours</button>
    <button type="button" data-say="Explain this simply, like I'm just starting out: ">Explain something simply</button>
    <button type="button" data-say="Summarise this into three short points: ">Summarise into 3 points</button>
  </div></div>`;
function bindSuggest(box) {
  box.querySelectorAll(".suggest button").forEach(b => b.onclick = () => {
    const t = b.dataset.say || "";
    if (t.endsWith(": ")) { input.value = t; autosize(input); input.focus(); } else ask(t);
  });
}
function createThread(id, title) {
  const box = document.createElement("div"); box.className = "thread log"; box.dataset.conv = id;
  box.innerHTML = emptyHTML();
  bindSuggest(box);
  $("log").appendChild(box);
  const c = { id, title, box }; convs.set(id, c); return c;
}
function renderChatList() {
  const list = $("chatList"); list.innerHTML = "";
  for (const c of convs.values()) {
    if (c.id !== curConv && !c.box.querySelector(".msg")) continue;      // empty chats stay hidden until used
    const b = document.createElement("button"); b.className = "chatitem" + (c.id === curConv ? " on" : "");
    b.innerHTML = `<span class="ct"></span><span class="cdot${running.has(c.id) ? " go" : ""}"></span><span class="cdel" title="Delete this chat">✕</span>`;
    b.querySelector(".ct").textContent = c.title; b.onclick = () => switchConv(c.id);
    b.querySelector(".cdel").onclick = (e) => { e.stopPropagation(); deleteChat(c.id); };
    list.appendChild(b);
  }
  const on = list.querySelector(".chatitem.on");   // keep the open chat visible in the chats strip
  if (on) {
    const x = on.offsetLeft - list.offsetLeft;
    if (x < list.scrollLeft || x + on.offsetWidth > list.scrollLeft + list.clientWidth - 32) list.scrollLeft = Math.max(0, x - 12);
  }
}
async function deleteChat(id) {
  if (running.has(id)) return toast("Stop that chat first.", 2500);
  if (!confirm("Delete this chat? EIDOL forgets it. Facts saved in Memory stay.")) return;
  await api(`/api/chats/${encodeURIComponent(id)}/delete`, {});
  const c = convs.get(id); if (!c) return;
  if (id === "main") { c.box.innerHTML = emptyHTML(); bindSuggest(c.box); c.title = "Chat"; }
  else { c.box.remove(); convs.delete(id); }
  if (curConv === id) switchConv("main");
  renderChatList();
}
// On start: bring back every saved chat, with its messages, and open the most recent one.
async function restoreChats() {
  createThread("main", "Chat");
  let j = { chats: [] };
  try { j = await (await fetch("/api/chats")).json(); } catch {}
  for (const ch of j.chats) {
    const c = ch.id === "main" ? convs.get("main") : createThread(ch.id, ch.title);
    c.title = ch.title || c.title;
    let full = { messages: [] };
    try { full = await (await fetch(`/api/chats/${encodeURIComponent(ch.id)}`)).json(); } catch {}
    const empty = c.box.querySelector(".empty"); if (empty) empty.remove();
    for (const m of full.messages) {
      if (m.role === "user") { addUser(m.text, c.box); continue; }
      if (m.build) {                                     // a build turn: its plan card, then the short reply
        const card = placeBuildSlot(m.build, c);
        fetch(`/api/builds/${encodeURIComponent(m.build)}`).then(r => r.ok ? r.json() : null)
          .then(j => { if (j && j.build) renderBuild(j.build, c, card); else card.remove(); }).catch(() => card.remove());
        addReply(m.text.split(/\n\s*\n/)[0], m.turn || null, c.box, NAME, false, m.t || Date.now());
      } else addReply(m.text, m.turn || null, c.box, NAME, false, m.t || Date.now());
    }
  }
  const last = j.chats.length ? j.chats[j.chats.length - 1].id : "main";
  switchConv(last);
}
function showTab(name) {
  document.querySelectorAll(".tabs button").forEach(x => x.classList.toggle("on", x.dataset.tab === name));
  document.querySelectorAll(".tab").forEach(t => t.classList.toggle("on", t.id === "tab-" + name));
  if (name === "memory") { loadMemory(); loadDevices(); }
}
function switchConv(id) {
  if (!convs.has(id)) return;
  showTab("talk");
  curConv = id;
  for (const c of convs.values()) c.box.classList.toggle("on", c.id === id);
  log = convs.get(id).box;
  syncRunning(); log.scrollTop = log.scrollHeight;
}
function syncRunning() {
  $("stopBtn").classList.toggle("hidden", !running.has(curConv));
  busy = running.size > 0;
  renderChatList();
}
function newChat() {
  const id = "c" + Date.now().toString(36) + Math.random().toString(36).slice(2, 6);
  createThread(id, "New chat"); switchConv(id);
  showTab("talk"); $("input").focus();
}
$("newChat").onclick = newChat;
restoreChats();
const scroll = (el = log) => { el.scrollTop = el.scrollHeight; };

function renderBody(el, text) {
  const html = md(text);
  if (html) { el.innerHTML = html; el.querySelectorAll("a").forEach(a => { a.target = "_blank"; a.rel = "noopener"; }); }
  else { el.textContent = text; el.classList.add("plain"); }
}

function addUser(text, target = log) {
  const empty = target.querySelector(".empty"); if (empty) empty.remove();
  const m = document.createElement("div"); m.className = "msg user"; m.textContent = text; target.appendChild(m); scroll(target);
}

const ICONS = {
  copy: '<rect x="9" y="9" width="11" height="11" rx="2"/><path d="M5 15V5a2 2 0 0 1 2-2h10"/>',
  speak: '<path d="M11 5 6 9H3v6h3l5 4z"/><path d="M15.5 8.5a5 5 0 0 1 0 7M18.5 5.5a9 9 0 0 1 0 13"/>',
  up: '<path d="M7 10v11H4V10z"/><path d="M7 10l4-7a2 2 0 0 1 2 2v4h6a2 2 0 0 1 2 2l-1.5 7a2 2 0 0 1-2 1.5H7"/>',
  down: '<path d="M7 10v11H4V10z"/><path d="M7 10l4-7a2 2 0 0 1 2 2v4h6a2 2 0 0 1 2 2l-1.5 7a2 2 0 0 1-2 1.5H7"/>',
  again: '<path d="M20 12a8 8 0 1 1-2.3-5.7"/><path d="M20 4v5h-5"/>',
};
const svg = (k, extra = "") => `<svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"${extra}>${ICONS[k]}</svg>`;
function ago(ms) {
  if (!ms) return "";
  const s = Math.max(0, (Date.now() - ms) / 1000);
  if (s < 60) return "just now";
  const m = Math.round(s / 60); if (m < 60) return `${m} minute${m > 1 ? "s" : ""} ago`;
  const h = Math.round(m / 60); if (h < 24) return `${h} hour${h > 1 ? "s" : ""} ago`;
  const d = Math.round(h / 24); return `${d} day${d > 1 ? "s" : ""} ago`;
}
setInterval(() => document.querySelectorAll(".when[data-t]").forEach(el => el.textContent = ago(+el.dataset.t)), 30000);

// v16.1: the reply is written into a live bubble word by word while it streams in.
function liveBubble(c) {
  if (c.liveEl && c.liveEl.isConnected) return c.liveEl;
  const m = document.createElement("div"); m.className = "msg ai streaming";
  m.innerHTML = `<div class="who"></div><div class="body plain"></div>`;
  m.querySelector(".who").textContent = NAME;
  c.box.appendChild(m); c.liveEl = m; c.liveText = ""; return m;
}
function dropLive(c) { if (c.liveEl) c.liveEl.remove(); c.liveEl = null; c.liveText = ""; clearTimeout(c.liveTimer); c.liveTimer = null; }
function paintLive(c) {
  c.liveTimer = null;
  if (!c.liveEl) return;
  const body = c.liveEl.querySelector(".body"), html = md(c.liveText);
  if (html) { body.innerHTML = html; body.classList.remove("plain"); } else body.textContent = c.liveText;
  scroll(c.box);
}
function timingText(t) {
  if (!t || t.total_s == null) return "";
  const first = t.first_word_s != null ? `first word ${t.first_word_s}s · ` : "";
  return `${first}done in ${t.total_s}s${t.via ? " · " + t.via : ""}`;
}

function addReply(text, turnId, target = log, who = NAME, twin = false, when = Date.now(), timing = null) {
  const m = document.createElement("div"); m.className = "msg ai";
  m.innerHTML = `<div class="who"></div><div class="body"></div>
    <div class="acts">
      <button type="button" data-a="copy" title="Copy">${svg("copy")}</button>
      <button type="button" data-a="speak" title="Read aloud">${svg("speak")}</button>
      <button type="button" data-a="up" title="Good reply">${svg("up")}</button>
      <button type="button" data-a="down" title="Bad reply" class="flip">${svg("down", ' style="transform:rotate(180deg)"')}</button>
      <button type="button" data-a="again" title="Try again">${svg("again")}</button>
      <span class="when" data-t="${when}">${ago(when)}</span>
    </div>`;
  m.querySelector(".who").textContent = who;
  renderBody(m.querySelector(".body"), text);
  const acts = m.querySelector(".acts");
  acts.querySelector('[data-a="copy"]').onclick = async () => {
    try { await navigator.clipboard.writeText(text); toast("Copied", 1500); } catch { toast("Couldn't copy here", 2500); }
  };
  acts.querySelector('[data-a="speak"]').onclick = () => speak(text);
  const rate = (r, btn) => {
    acts.querySelectorAll('[data-a="up"], [data-a="down"]').forEach(x => x.classList.toggle("sel", x === btn && r !== 0));
    if (turnId) api("/api/feedback", { turn_id: turnId, rating: r });
  };
  acts.querySelector('[data-a="up"]').onclick = (e) => rate(1, e.currentTarget);
  acts.querySelector('[data-a="down"]').onclick = (e) => rate(-1, e.currentTarget);
  acts.querySelector('[data-a="again"]').onclick = () => {
    let p = m.previousElementSibling; while (p && !p.classList.contains("msg user")) p = p.previousElementSibling;
    if (p) ask(p.textContent.trim());
  };
  if (!turnId) acts.querySelectorAll('[data-a="up"], [data-a="down"]').forEach(b => b.style.opacity = ".35");
  const tt = timingText(timing); if (tt) acts.querySelector(".when").title = tt;
  target.appendChild(m); scroll(target);
}

function feedbackBar(turnId, text, twin) {
  const bar = document.createElement("div"); bar.className = "fb";
  bar.innerHTML = `<button data-r="1" title="Good — learn from this">👍</button>
    <button data-r="-1" title="Bad — don't learn this">👎</button>
    <button data-fix title="${twin ? "Rewrite it the way you'd actually say it" : "Show EIDOL how it should have answered"}">✏️ ${twin ? "how I'd say it" : "teach"}</button><small></small>`;
  const note = bar.querySelector("small");
  bar.querySelectorAll("[data-r]").forEach(b => b.onclick = () => {
    bar.querySelectorAll("[data-r]").forEach(x => x.classList.remove("sel")); b.classList.add("sel"); bar.classList.add("done");
    const rating = +b.dataset.r;
    api("/api/feedback", { turn_id: turnId, rating });
    note.textContent = rating > 0 ? "noted — it'll learn from this" : "noted — it won't learn this. ✏️ to show it how";
  });
  bar.querySelector("[data-fix]").onclick = () => {
    if (bar.nextSibling && bar.nextSibling.classList?.contains("fix")) return;
    const fix = document.createElement("div"); fix.className = "fix";
    fix.innerHTML = `<textarea></textarea><div class="row"><button class="pill">cancel</button><button class="pill accent">save lesson</button></div>`;
    const ta = fix.querySelector("textarea"); ta.value = text;
    fix.querySelector(".pill").onclick = () => fix.remove();
    fix.querySelector(".accent").onclick = () => {
      api("/api/feedback", { turn_id: turnId, rating: 1, correction: ta.value });
      fix.remove(); bar.classList.add("done"); note.textContent = "lesson saved — this is what it'll learn";
    };
    bar.after(fix); ta.focus();
  };
  return bar;
}

function addThought(text) { const d = document.createElement("div"); d.className = "thought"; d.textContent = text; log.appendChild(d); scroll(); }

const steps = {};
const ICON = { run_command: "⌘", read_file: "▤", write_file: "✎", edit_file: "✎", list_dir: "▦", find_files: "⌕", web_search: "◍",
  fetch_url: "◍", look_at_screen: "◉", view_image: "◉", remember: "✦", forget: "✧", recall_past: "↺", my_day: "◷", draft_as_me: "✍" };
function addStep(ev) {
  const a = ev.args || {};
  const d = document.createElement("details"); d.className = "step run";
  d.innerHTML = `<summary><span class="ico">●</span><span class="tname"></span><span class="targ"></span></summary><pre></pre>`;
  d.querySelector(".tname").textContent = `${ICON[ev.name] || "·"} ${ev.name}`;
  d.querySelector(".targ").textContent = a.command || a.query || a.url || a.path || a.name || a.fact || a.title || a.situation || Object.values(a).join(" ");
  d.querySelector("pre").textContent = JSON.stringify(a, null, 2);
  steps[ev.id] = d; log.appendChild(d); scroll();
}
function finishStep(ev) {
  const d = steps[ev.id]; if (!d) return;
  d.className = "step " + (ev.ok ? "done" : "denied");
  d.querySelector(".ico").textContent = ev.ok ? "✓" : "✕";
  d.querySelector("pre").textContent += "\n\n── result ──\n" + (ev.preview || "");
}

function addApproval(ev) {
  const c = document.createElement("div"); c.className = "approval";
  const a = ev.args || {};
  const what = ev.name === "run_command" ? a.command : ev.name === "write_file" ? `${a.path}\n\n${a.content || ""}`
    : ev.name === "edit_file" ? `${a.path}\n\n- ${a.old_text}\n+ ${a.new_text}` : JSON.stringify(a, null, 2);
  c.innerHTML = `<div class="q">${esc(NAME)} wants to ${esc(ev.name.replace("_", " "))}</div><pre></pre>
    <div class="row"><button class="pill accent">allow</button><button class="pill danger">deny</button><span class="fine">or say “yes” / “no”</span></div>`;
  c.querySelector("pre").textContent = what;
  c.querySelector(".accent").onclick = () => decide(true);
  c.querySelector(".danger").onclick = () => decide(false);
  log.appendChild(c); scroll();
  pendingApproval = { id: ev.id, el: c };
  setMode("waiting"); chime(520);
}
function decide(ok) {
  if (!pendingApproval) return;
  const { id, el } = pendingApproval; pendingApproval = null;
  el.classList.add("resolved"); el.querySelector(".row").innerHTML = `<span class="fine">${ok ? "✓ allowed" : "✕ denied"}</span>`;
  api("/api/approve", { id, ok }); setMode(ok ? "working" : "thinking");
}

function addUnprompted(ev) {
  const c = document.createElement("div"); c.className = "unprompted";
  const isReminder = ev.type === "reminder";
  c.innerHTML = `<div class="who">${esc(NAME)}, ${isReminder ? "reminder" : "unprompted"}</div><div class="body"></div>
    <div class="row"><button class="pill">${isReminder ? "got it" : "thanks"}</button>${isReminder ? "" : '<button class="pill">not now</button>'}</div>`;
  renderBody(c.querySelector(".body"), ev.text);
  if (isReminder) {
    c.querySelector(".pill").onclick = () => { c.querySelector(".row").innerHTML = `<span class="fine">✓</span>`; stopSpeaking(); };
    log.appendChild(c); scroll(); showTab("talk");
    return;
  }
  const [yes, no] = c.querySelectorAll(".pill");
  const done = (w) => { api("/api/proactive/feedback", { id: ev.id, welcome: w }); c.querySelector(".row").innerHTML = `<span class="fine">${w ? "glad it helped" : "noted — it'll interrupt less like this"}</span>`; if (!w) stopSpeaking(); };
  yes.onclick = () => done(true); no.onclick = () => done(false);
  log.appendChild(c); scroll();
  showTab("talk");
 
}

// ======================= speaking (Mac's own voice, offline) =======================
function spokenPart(text) {
  let first = (text || "").trim().split(/\n\s*\n/)[0];
  first = first.replace(/```[\s\S]*?```/g, "").replace(/`([^`]*)`/g, "$1").replace(/\[([^\]]+)\]\([^)]+\)/g, "$1")
    .replace(/https?:\/\/\S+/g, "").replace(/[*_#>|~]/g, "").trim();
  if (first.length > 420) first = first.slice(0, 420).replace(/[^.!?]*$/, "") || first.slice(0, 420);
  return first;
}
let hereVoice = null;
function pickVoice() {
  const vs = speechSynthesis.getVoices().filter(v => v.lang.startsWith("en"));
  const local = vs.filter(v => v.localService);
  for (const n of ["Rishi", "Daniel", "Samantha", "Karen", "Google UK English Male"]) {
    const v = local.find(v => v.name.includes(n)) || vs.find(v => v.name.includes(n)); if (v) return (hereVoice = v);
  }
  hereVoice = local[0] || vs[0] || null;
}
if ("speechSynthesis" in window) { speechSynthesis.onvoiceschanged = pickVoice; pickVoice(); }
function speakHere(text) {   // speak on THIS device (iPad / phone)
  if (muted || !text || !("speechSynthesis" in window)) return Promise.resolve();
  return new Promise(res => {
    speechSynthesis.cancel();
    const u = new SpeechSynthesisUtterance(spokenPart(text));
    if (hereVoice) u.voice = hereVoice; u.rate = 1.03;
    speaking = true; setMode("speaking"); api("/api/ui_state", { mode: "speaking" }).catch(() => {});
    u.onend = u.onerror = () => { speaking = false; if (mode === "speaking") setMode("idle"); api("/api/ui_state", { mode: "idle" }).catch(() => {}); res(); };
    speechSynthesis.speak(u);
  });
}
async function speak(text) {
  if (muted || !text) return;
  if (!LOCAL) return speakHere(text);
  speaking = true; setMode("speaking");
  try { await api("/api/speak", { text }); } catch {}
  speaking = false; if (mode === "speaking") setMode("idle");
}
function stopSpeaking() { api("/api/speak/stop", {}).catch(() => {}); if ("speechSynthesis" in window) speechSynthesis.cancel(); }

// ======================= the agent =======================
let buildMode = false;            // v16.3: the Build switch beside wake. "/build …" and "let's build …" also work.
async function ask(text, shown) {
  text = (text || "").trim();
  if (!text) return;
  const id = curConv, c = convs.get(id);
  if (running.has(id)) return toast(`${NAME} is still answering this chat. Press stop, or start another chat.`, 3500);
  if (c.title === "New chat" || c.title === "Chat") c.title = (shown || text).split("\n")[0].slice(0, 32);
  const body = { text, conv: id };
  if (buildMode) { body.mode = "build"; setBuildMode(false); }
  log = c.box; addUser(shown || text);
  await streamTurn("/api/chat", body, c);
}

// Start (or continue) a planned build: EIDOL does the steps and the plan card shows each one live.
async function runBuild(buildId, convId) {
  const c = convs.get(convId) || convs.get(curConv);
  if (running.has(c.id)) return toast(`${NAME} is busy in this chat. Press stop first.`, 3500);
  const rec = buildCards.get(buildId), b = rec && rec.b;
  if (b) { log = c.box; addUser((b.steps.some(s => s.status === "done") ? "Continue building " : "Start building ") + b.title); }
  await streamTurn("/api/build/run", { id: buildId, conv: c.id }, c);
}

// Send one request and follow its event stream until the reply is final.
async function streamTurn(path, body, c) {
  const id = c.id;
  running.add(id); syncRunning();
  if (id === curConv) { $("live").textContent = ""; setMode("thinking"); }
  const out = { finalText: null, turnId: null, errText: null, timing: null, spoken: null, speaking: null, buildId: null, seq: ++turnSeq };
  dropLive(c);
  try {
    const r = await fetch(path, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
    if (!r.ok || !r.body) { const j = await r.json().catch(() => ({})); throw new Error(j.error || "server error"); }
    const reader = r.body.getReader(), dec = new TextDecoder();
    let buf = "";
    for (;;) {
      const { value, done } = await reader.read();
      if (done) break;
      buf += dec.decode(value, { stream: true });
      let i;
      while ((i = buf.indexOf("\n\n")) >= 0) {
        const chunk = buf.slice(0, i); buf = buf.slice(i + 2);
        if (!chunk.startsWith("data: ")) continue;
        handleEvent(JSON.parse(chunk.slice(6)), c, out);
      }
    }
  } catch (e) { out.errText = `Can't reach ${NAME}'s server. Is its Terminal window still open? (${e.message})`; }
  running.delete(id);
  dropLive(c);
  if (pendingApproval && pendingApproval.conv === id) { pendingApproval.el.classList.add("resolved"); pendingApproval = null; }
  log = c.box;
  if (out.errText) {
    const m = document.createElement("div"); m.className = "msg err"; m.textContent = out.errText; c.box.appendChild(m); scroll(c.box);
    if (id === curConv) { setMode("error"); speak(out.errText.split(". ")[0]); }
  } else if (out.finalText) {
    // a build turn: the plan card already shows the checklist, so the bubble keeps only the short spoken part
    const shownText = out.buildId ? out.finalText.split(/\n\s*\n/)[0] : out.finalText;
    addReply(shownText, out.turnId, log, NAME, false, Date.now(), out.timing);
    if (out.speaking) await out.speaking;                       // already started speaking while it streamed
    if (id === curConv && spokenPart(out.finalText) !== out.spoken) await speak(out.finalText);
  }
  if (id === curConv && mode !== "error") setMode(muted ? "muted" : "idle");
  syncRunning();
  refreshBuildCards();
}

// One event from a chat's stream. Only the visible chat shows its live state; every chat keeps its own thread.
function handleEvent(ev, c, out) {
  const visible = c.id === curConv;
  log = c.box;
  if (ev.type === "status") { if (visible) setMode(ev.state, ev.label || (ev.state === "working" ? `using ${String(ev.tool || "").replace("_", " ")}` : null)); }
  else if (ev.type === "build_plan") { renderBuild(ev.build, c, null, out.seq); }
  else if (ev.type === "build_step") { buildStep(ev); }
  else if (ev.type === "build_say") { buildSay(ev); }
  else if (ev.type === "tool" && ev.build) { buildToolStart(ev); }
  else if (ev.type === "tool_done" && ev.step) { buildToolDone(ev); }
  else if (ev.type === "step") dropLive(c);
  else if (ev.type === "delta") {
    liveBubble(c); c.liveText += ev.text;
    if (!c.liveTimer) c.liveTimer = setTimeout(() => paintLive(c), 60);
    // The first paragraph is the spoken part: start saying it as soon as it's complete, while the rest streams.
    if (visible && !out.spoken && /\n\s*\n/.test(c.liveText.trim())) {
      out.spoken = spokenPart(c.liveText); out.speaking = speak(out.spoken);
    }
  }
  else if (ev.type === "delta_reset") { dropLive(c); }
  else if (ev.type === "thought") { dropLive(c); addThought(ev.text); }
  else if (ev.type === "tool") { dropLive(c); addStep(ev); }
  else if (ev.type === "tool_done") finishStep(ev);
  else if (ev.type === "approval") {
    if (!visible) { switchConv(c.id); toast("A chat needs your permission.", 4000); }
    addApproval(ev); if (pendingApproval) pendingApproval.conv = c.id;
  }
  else if (ev.type === "approval_done" && pendingApproval && pendingApproval.id === ev.id) decide(ev.ok);
  else if (ev.type === "final") { out.finalText = ev.text; out.turnId = ev.turn_id; out.timing = ev.timing || null; out.buildId = ev.build_id || null; }
  else if (ev.type === "error") out.errText = ev.text;
  log = convs.get(curConv).box;
}
$("stopBtn").onclick = () => { api("/api/stop", { conv: curConv }); stopSpeaking(); };

// ======================= build mode: the live plan card =======================
// One card per build. A build can show up more than once in a chat (planned, then built); the newest card is live.
const buildCards = new Map();      // build id -> { el, b, conv }
const BSTATE = { planned: "planned", building: "building", done: "built", stopped: "stopped", stuck: "needs you" };
const SDOT = { todo: "", doing: "", done: "✓", failed: "!" };
const AICON = { file: "✎", edit: "✎", command: "⌘", read: "▤", web: "◍", denied: "✕", other: "·" };
function placeBuildSlot(id, c, seq = 0) {
  const el = document.createElement("div"); el.className = "build"; el.dataset.id = id;
  const empty = c.box.querySelector(".empty"); if (empty) empty.remove();
  c.box.appendChild(el);
  const prev = buildCards.get(id);
  if (prev && prev.el !== el) { prev.el.classList.add("past"); if (prev.b) renderBuild(prev.b, c, prev.el); }
  buildCards.set(id, { el, b: null, conv: c.id, seq });
  return el;
}
let turnSeq = 0;
// slot: an existing card element to fill (restoring a chat). seq: which turn the event came from, so a build that
// starts in a later turn gets a fresh live card at the bottom and the earlier one folds into a one-line record.
function renderBuild(b, c, slot, seq) {
  let rec = buildCards.get(b.id);
  if (slot) { if (!rec || rec.el !== slot) rec = { el: slot, b: null, conv: c.id, seq: 0 }; }
  else if (!rec || rec.seq !== seq) { placeBuildSlot(b.id, c, seq); rec = buildCards.get(b.id); }
  rec.b = b; rec.conv = c.id;
  const el = rec.el, total = b.steps.length, done = b.steps.filter(s => s.status === "done").length;
  el.className = "build st-" + b.status + (el.classList.contains("past") ? " past" : "");
  el.innerHTML = `
    <div class="b-head"><span class="b-eye mono">Build mode</span><span class="b-state chip"></span></div>
    <h3 class="b-title"></h3>
    <p class="b-goal fine"></p>
    <div class="b-meta"><button type="button" class="b-folder mono" title="Open the project folder"></button><span class="b-stack mono muted"></span></div>
    <div class="b-prog" role="progressbar" aria-valuemin="0" aria-valuemax="${total}" aria-valuenow="${done}"><i style="width:${total ? 100 * done / total : 0}%"></i></div>
    <ol class="b-steps"></ol>
    <div class="row b-actions"></div>`;
  el.querySelector(".b-state").textContent = BSTATE[b.status] || b.status;
  el.querySelector(".b-title").textContent = b.title;
  el.querySelector(".b-goal").textContent = b.goal;
  el.querySelector(".b-folder").textContent = b.folder;
  el.querySelector(".b-folder").onclick = () => openBuildFolder(b.id);
  el.querySelector(".b-stack").textContent = b.stack || "";
  const ol = el.querySelector(".b-steps");
  b.steps.forEach(s => {
    const li = document.createElement("li"); li.className = "b-step " + s.status; li.dataset.n = s.n;
    li.innerHTML = `<span class="s-dot" aria-hidden="true"></span><div class="s-main"><div class="s-title"><span class="s-n mono"></span><span class="s-t"></span></div>
      <div class="s-detail"></div><div class="s-note"></div><div class="s-say mono"></div><ul class="s-acts"></ul></div>`;
    li.querySelector(".s-dot").textContent = SDOT[s.status] || "";
    li.querySelector(".s-n").textContent = String(s.n).padStart(2, "0");
    li.querySelector(".s-t").textContent = s.title;
    li.querySelector(".s-detail").textContent = s.detail || "";
    li.querySelector(".s-note").textContent = s.note ? (s.status === "done" ? s.note : "⚠ " + s.note) : "";
    (s.activity || []).forEach(a => addActivity(li, a));
    ol.appendChild(li);
  });
  const acts = el.querySelector(".b-actions"), busyHere = running.has(rec.conv);
  if (!el.classList.contains("past")) {
    if (b.status === "planned") acts.innerHTML = `<button type="button" class="pill accent b-go">Start building</button><span class="fine">${total} steps · files go only in this folder · commands still ask you first</span>`;
    else if (b.status === "stopped" || b.status === "stuck") acts.innerHTML = `<button type="button" class="pill accent b-go">Continue</button><span class="fine">${done} of ${total} done</span>`;
    else if (b.status === "building") acts.innerHTML = `<span class="fine b-live">${done} of ${total} done · watch each step below · stop is beside the mic</span>`;
    else if (b.status === "done") acts.innerHTML = `<button type="button" class="pill b-open">Open folder</button><span class="fine">${total} of ${total} done</span>`;
  }
  const go = acts.querySelector(".b-go");
  if (go) { go.disabled = busyHere; go.onclick = () => { go.disabled = true; runBuild(b.id, rec.conv); }; }
  const op = acts.querySelector(".b-open"); if (op) op.onclick = () => openBuildFolder(b.id);
  if (c.id === curConv) scroll(c.box);
}
function refreshBuildCards() {
  for (const rec of buildCards.values()) {
    const go = rec.el.querySelector(".b-go"); if (go) go.disabled = running.has(rec.conv);
  }
}
async function openBuildFolder(id) {
  if (!LOCAL) return toast("Open the folder on the home computer.", 3500);
  const j = await (await api("/api/build/open", { id })).json().catch(() => ({}));
  if (j.error) toast(j.error, 5000);
}
function stepEl(id, n) { const rec = buildCards.get(id); return rec ? rec.el.querySelector(`.b-step[data-n="${n}"]`) : null; }
function addActivity(li, a) {
  const ul = li.querySelector(".s-acts"), row = document.createElement("li");
  row.className = "act " + (a.ok === false ? "bad" : a.ok === null ? "run" : "ok");
  row.innerHTML = `<span class="a-ico"></span><span class="a-label"></span><span class="a-detail"></span>`;
  row.querySelector(".a-ico").textContent = AICON[a.kind] || "·";
  row.querySelector(".a-label").textContent = a.label || "";
  row.querySelector(".a-detail").textContent = a.detail || "";
  ul.appendChild(row); return row;
}
function buildStep(ev) {
  const rec = buildCards.get(ev.id); if (!rec || !rec.b) return;
  const s = rec.b.steps.find(x => x.n === ev.n); if (!s) return;
  s.status = ev.status; s.note = ev.note || "";
  if (ev.status === "doing") s.activity = [];
  if (ev.status === "doing" && rec.b.status !== "building") rec.b.status = "building";
  const li = stepEl(ev.id, ev.n); if (!li) return;
  li.className = "b-step " + ev.status;
  li.querySelector(".s-dot").textContent = SDOT[ev.status] || "";
  li.querySelector(".s-note").textContent = s.note ? (ev.status === "done" ? s.note : "⚠ " + s.note) : "";
  if (ev.status === "doing") { li.querySelector(".s-acts").innerHTML = ""; li.querySelector(".s-say").textContent = ""; }
  else li.querySelector(".s-say").textContent = "";
  const total = rec.b.steps.length, done = rec.b.steps.filter(x => x.status === "done").length;
  rec.el.querySelector(".b-prog i").style.width = `${100 * done / total}%`;
  rec.el.querySelector(".b-prog").setAttribute("aria-valuenow", done);
  const live = rec.el.querySelector(".b-live"); if (live) live.textContent = `${done} of ${total} done · now on step ${ev.n}`;
  if (ev.status === "doing") li.scrollIntoView({ block: "nearest", behavior: "smooth" });
}
function buildSay(ev) {   // what the brain writes while it works on a step, shown as one quiet live line
  const li = stepEl(ev.id, ev.n); if (!li) return;
  const el = li.querySelector(".s-say");
  el._t = ev.reset ? "" : ((el._t || "") + (ev.text || "")).slice(-400);
  el.textContent = el._t.replace(/\s+/g, " ").trim().slice(-160);
}
const pendingActs = {};
function buildToolStart(ev) {
  const li = stepEl(ev.build, ev.step); if (!li) return;
  const a = ev.args || {};
  const kind = { write_project_file: "file", edit_project_file: "edit", run_command: "command", read_file: "read",
    list_dir: "read", web_search: "web", fetch_url: "web" }[ev.name] || "other";
  const label = a.path || a.command || a.query || a.url || ev.name;
  const verb = { file: "writing", edit: "editing", command: "running", read: "reading", web: "looking up", other: "using" }[kind];
  pendingActs[ev.id] = addActivity(li, { kind, label, detail: verb + "…", ok: null });
  li.querySelector(".s-say").textContent = ""; li.querySelector(".s-say")._t = "";
  const box = li.closest(".thread"); if (box && box === log) scroll(box);
}
function buildToolDone(ev) {
  const row = pendingActs[ev.id]; delete pendingActs[ev.id];
  const a = ev.activity || { ok: ev.ok, detail: ev.ok ? "done" : "failed" };
  if (!row) return;
  row.className = "act " + (a.ok === false ? "bad" : "ok");
  if (a.label) row.querySelector(".a-label").textContent = a.label;
  row.querySelector(".a-detail").textContent = a.detail || "";
  if (ev.preview && a.kind === "command") row.title = ev.preview.slice(0, 800);
}
function setBuildMode(on) {
  buildMode = on; const b = $("buildBtn");
  b.classList.toggle("on", on); b.setAttribute("aria-pressed", on ? "true" : "false");
  $("input").placeholder = on ? "What should I build? e.g. a to-do app with add, tick and delete" : `Talk to ${NAME}…`;
}
$("buildBtn").onclick = () => { setBuildMode(!buildMode); $("input").focus(); };

const input = $("input");
function autosize(t) { t.style.height = "auto"; t.style.height = t.scrollHeight + "px"; }
[input].forEach(t => {
  t.addEventListener("input", () => autosize(t));
  t.addEventListener("keydown", e => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); t.form.requestSubmit(); } });
});
// ======================= attachments (files EIDOL reads from disk) =======================
let pendingFiles = [];
function renderAttached() {
  const box = $("attached"); box.innerHTML = "";
  pendingFiles.forEach((f, i) => {
    const c = document.createElement("span"); c.className = "chip attach-chip"; c.textContent = f.name + " ";
    const x = document.createElement("button"); x.className = "chipx"; x.textContent = "✕"; x.title = "Remove";
    x.onclick = () => { pendingFiles.splice(i, 1); renderAttached(); };
    c.appendChild(x); box.appendChild(c);
  });
  box.classList.toggle("hidden", !pendingFiles.length);
}
$("attachBtn").onclick = () => $("fileIn").click();
$("fileIn").onchange = (e) => {
  for (const f of e.target.files) {
    if (f.size > 20 * 1024 * 1024) { toast(`${f.name} is over 20 MB.`, 5000); continue; }
    pendingFiles.push(f);
  }
  e.target.value = ""; renderAttached();
};
async function sendWithFiles(v) {
  const files = pendingFiles; pendingFiles = []; renderAttached();
  const shown = (v ? v + "\n" : "") + files.map(f => "📎 " + f.name).join("\n");
  let note = "";
  for (const f of files) {
    const fd = new FormData(); fd.append("file", f);
    let j = {};
    try { const r = await fetch("/api/upload", { method: "POST", body: fd }); j = await r.json(); if (!r.ok) throw new Error(j.error || "upload failed"); }
    catch (err) { toast(`Couldn't attach ${f.name}: ${err.message}`, 7000); return; }
    note += `\n\n[Attached file: ${j.name}, saved at ${j.path}. Use read_file for documents and view_image for pictures.]`;
  }
  ask((v || (files.length ? "Look at the attached file and tell me what matters in it." : "")) + note, shown);
}
$("form").onsubmit = (e) => {
  e.preventDefault(); const v = input.value.trim(); input.value = ""; autosize(input);
  if (pendingFiles.length) return sendWithFiles(v);
  ask(v);
};

// ======================= memory (EIDOL's own notes; you can edit them) =======================
async function loadInstructions() {
  try { const j = await (await fetch("/api/instructions")).json(); $("instrText").value = j.text || ""; } catch {}
}
$("instrSave").onclick = async () => {
  const j = await (await api("/api/instructions", { text: $("instrText").value })).json();
  $("instrMsg").textContent = j.ok ? "Saved. Applies from your next message." : "Couldn't save.";
  setTimeout(() => $("instrMsg").textContent = "", 4000);
};
async function loadMemory() {
  loadInstructions();
  let j;
  try { j = await (await fetch("/api/memory")).json(); } catch { return; }
  const ul = $("memList"); ul.innerHTML = "";
  if (!j.items.length) ul.innerHTML = `<li><span class="fine">Nothing yet. Tell it something in a chat, or add it above.</span></li>`;
  j.items.forEach((t, i) => {
    const li = document.createElement("li"); li.innerHTML = `<span></span><button title="Forget this">✕</button>`;
    li.querySelector("span").textContent = t;
    li.querySelector("button").onclick = async () => { await api("/api/memory/delete", { index: i }); loadMemory(); };
    ul.appendChild(li);
  });
}
$("memForm").onsubmit = async (e) => {
  e.preventDefault();
  const i = $("memInput"), v = i.value.trim(); if (!v) return;
  const j = await (await api("/api/memory/add", { text: v })).json();
  if (j.error) return toast(j.error, 5000);
  i.value = ""; loadMemory(); toast("Remembered.", 2000);
};

async function loadDevices() {
  let d;
  try { d = await (await fetch("/api/devices")).json(); } catch { return; }
  $("devPair").innerHTML = d.local
    ? `Use EIDOL on your iPad or phone (same Wi-Fi): open<br><span class="url">${esc(d.url)}</span><br>
       Your browser will warn that the certificate isn't trusted. That's EIDOL's own certificate, so tap
       <em>Show details → visit this website</em> (iPad) or <em>Advanced → Proceed</em>. Then enter:
       <div class="paircode">${esc(d.code)}</div><button class="link" id="newCode">new code</button>`
    : "You're on a paired device. Pair or remove devices from the home computer.";
  const nc = $("newCode"); if (nc) nc.onclick = async () => { await api("/api/devices/new_code", {}); loadDevices(); };
  const list = $("devList"); list.innerHTML = "";
  if (!d.devices.length) list.innerHTML = `<div class="fine">No other devices yet.</div>`;
  d.devices.forEach(dev => {
    const row = document.createElement("div"); row.className = "brain";
    row.innerHTML = `<div>${esc(dev.name)}<br><small>paired ${esc(dev.created.replace("T", " "))}${dev.last_seen ? " · last seen " + esc(dev.last_seen.replace("T", " ")) : ""}</small></div>`;
    if (d.local) {
      const b = document.createElement("button"); b.className = "pill danger"; b.textContent = "remove";
      b.onclick = async () => { await api("/api/devices/revoke", { id: dev.id }); loadDevices(); };
      row.appendChild(b);
    }
    list.appendChild(row);
  });
}

// ======================= ears (local Whisper; audio never leaves this Mac) =======================
let ac = null, micStream = null, micLevel = 0;
let inSpeech = false, utter = [], preroll = [], loudFrames = 0, silentSec = 0, utterSec = 0, noiseFloor = 0.01;
let pttChunks = [], awaitingTimer = null;
const YES = /\b(yes|yeah|yep|allow|approve|go ahead|do it|haan|han|ok|okay|sure)\b/i;
const NO = /\b(no|nope|deny|don't|dont|stop|cancel|nahi|mat)\b/i;

async function micInit() {
  if (ac) { if (ac.state === "suspended") await ac.resume(); return true; }
  if (!navigator.mediaDevices) { toast("The microphone needs the secure (https) address shown on your computer. You can still type.", 9000); return false; }
  try { micStream = await navigator.mediaDevices.getUserMedia({ audio: { echoCancellation: true, noiseSuppression: true, autoGainControl: true } }); }
  catch {
    toast(window.isSecureContext ? "Microphone blocked. Allow microphone access for this page in your browser settings."
      : "The microphone needs the secure (https) address. Open EIDOL via the https link shown on your computer.", 9000);
    return false;
  }
  ac = new (window.AudioContext || window.webkitAudioContext)();
  const src = ac.createMediaStreamSource(micStream), proc = ac.createScriptProcessor(4096, 1, 1), sink = ac.createGain();
  sink.gain.value = 0; src.connect(proc); proc.connect(sink); sink.connect(ac.destination);
  proc.onaudioprocess = onAudio;
  return true;
}
const vadOn = () => active && !muted && !speaking && !pushToTalk && (!busy || pendingApproval);

function onAudio(e) {
  const data = new Float32Array(e.inputBuffer.getChannelData(0)), dur = data.length / ac.sampleRate;
  let sum = 0; for (let i = 0; i < data.length; i++) sum += data[i] * data[i];
  const rms = Math.sqrt(sum / data.length); micLevel = Math.min(1, rms * 12); ORB.level = micLevel;
  if (pushToTalk) { pttChunks.push(data); return; }
  if (!vadOn()) { inSpeech = false; utter = []; preroll = []; loudFrames = 0; return; }
  const thr = Math.max(0.012, noiseFloor * 3);
  if (!inSpeech) {
    preroll.push(data); if (preroll.length > 5) preroll.shift();
    if (rms > thr) { if (++loudFrames >= 2) { inSpeech = true; utter = preroll.slice(); preroll = []; silentSec = 0; utterSec = 0; } }
    else { loudFrames = 0; noiseFloor = noiseFloor * 0.95 + rms * 0.05; }
  } else {
    utter.push(data); utterSec += dur; silentSec = rms < thr * 0.7 ? silentSec + dur : 0;
    if (silentSec > 0.9 || utterSec > 15) { const c = utter; inSpeech = false; utter = []; loudFrames = 0; if (utterSec > 0.45) sendAudio(c, "wake"); }
  }
}

function encodeWav(chunks, inRate) {
  let len = 0; for (const c of chunks) len += c.length;
  const all = new Float32Array(len); let o = 0; for (const c of chunks) { all.set(c, o); o += c.length; }
  const ratio = inRate / 16000, outLen = Math.floor(len / ratio), pcm = new Int16Array(outLen);
  for (let i = 0; i < outLen; i++) {
    const s0 = Math.floor(i * ratio), s1 = Math.min(len, Math.floor((i + 1) * ratio));
    let s = 0; for (let j = s0; j < s1; j++) s += all[j];
    const v = Math.max(-1, Math.min(1, s / Math.max(1, s1 - s0))); pcm[i] = v < 0 ? v * 0x8000 : v * 0x7fff;
  }
  const buf = new ArrayBuffer(44 + pcm.length * 2), dv = new DataView(buf);
  const w = (p, str) => { for (let i = 0; i < str.length; i++) dv.setUint8(p + i, str.charCodeAt(i)); };
  w(0, "RIFF"); dv.setUint32(4, 36 + pcm.length * 2, true); w(8, "WAVE"); w(12, "fmt ");
  dv.setUint32(16, 16, true); dv.setUint16(20, 1, true); dv.setUint16(22, 1, true); dv.setUint32(24, 16000, true);
  dv.setUint32(28, 32000, true); dv.setUint16(32, 2, true); dv.setUint16(34, 16, true); w(36, "data"); dv.setUint32(40, pcm.length * 2, true);
  new Int16Array(buf, 44).set(pcm);
  return new Blob([buf], { type: "audio/wav" });
}

async function sendAudio(chunks, how) {
  if (how === "ptt" || awaitingCommand) setMode("thinking", "hearing you");
  try {
    const j = await (await fetch("/api/transcribe", { method: "POST", headers: { "Content-Type": "audio/wav" }, body: encodeWav(chunks, ac.sampleRate) })).json();
    if (j.error) { toast(j.error, 6000); if (!busy) setMode("idle"); return; }
    heard((j.text || "").trim(), how);
  } catch { toast("Can't reach EIDOL's ears.", 4000); }
}

function heard(text, how) {
  if (!text) { if (!busy && !awaitingCommand) setMode("idle"); return; }
  if (pendingApproval) { if (NO.test(text)) decide(false); else if (YES.test(text)) decide(true); return; }
  if (running.has(curConv)) return;   // this chat is still answering; other chats don't block voice
  if (how === "ptt") { ask(text); return; }
  if (awaitingCommand) { clearTimeout(awaitingTimer); awaitingCommand = false; ask(text); return; }
  const clean = text.toLowerCase().replace(/[^\p{L}\p{N}\s]/gu, " ");
  const hit = clean.match(WAKE_RE);
  if (!hit) { if (!busy) setMode("idle"); return; }
  const after = text.slice(hit.index + hit[0].length).replace(/^[\s,.!?:;-]+/, "").trim();
  chime();
  if (after.split(/\s+/).length >= 2) ask(after);
  else {
    awaitingCommand = true; setMode("listening"); $("live").textContent = "…";
    awaitingTimer = setTimeout(() => { awaitingCommand = false; $("live").textContent = ""; if (!busy) setMode("idle"); }, 9000);
  }
}

$("wakeBtn").onclick = async () => {
  if (active) { active = false; $("wakeBtn").textContent = "wake"; $("wakeBtn").classList.remove("on"); if (!busy) setMode("idle"); return; }
  if (!(await micInit())) return;
  active = true; $("wakeBtn").textContent = "listening for its name"; $("wakeBtn").classList.add("on"); if (!busy) setMode("idle"); chime(660);
};

async function pttStart() {
  if (pushToTalk || muted || (busy && !pendingApproval)) return;
  if (!(await micInit())) return;
  stopSpeaking();
  pttChunks = []; pushToTalk = true; setMode("listening"); $("live").textContent = "listening…"; chime();
}
function pttEnd() {
  if (!pushToTalk) return;
  setTimeout(() => {
    pushToTalk = false; $("live").textContent = "";
    const chunks = pttChunks; pttChunks = [];
    let len = 0; for (const c of chunks) len += c.length;
    if (!ac || len / ac.sampleRate < 0.4) { setMode(pendingApproval ? "waiting" : "idle"); return; }
    sendAudio(chunks, "ptt");
  }, 250);
}
// v16.2: any text field counts as typing, so Space types a space there (it used to start push-to-talk in Memory's input)
const typing = () => { const a = document.activeElement; return !!a && (["INPUT", "TEXTAREA", "SELECT"].includes(a.tagName) || a.isContentEditable); };
document.addEventListener("keydown", e => { if (e.code === "Space" && !typing() && !e.repeat) { e.preventDefault(); pttStart(); } });
document.addEventListener("keyup", e => { if (e.code === "Space" && !typing()) { e.preventDefault(); pttEnd(); } });
const pttBtn = $("pttBtn");
pttBtn.addEventListener("pointerdown", e => { e.preventDefault(); pttBtn.classList.add("live-on"); pttStart(); });
["pointerup", "pointerleave", "pointercancel"].forEach(ev => pttBtn.addEventListener(ev, () => { pttBtn.classList.remove("live-on"); pttEnd(); }));
// v16.2: hold the chrome orb to talk, the same as the mic button
const orbBtn = $("orbBtn");
if (orbBtn) {
  orbBtn.addEventListener("pointerdown", e => { e.preventDefault(); orbBtn.setPointerCapture?.(e.pointerId); pttBtn.classList.add("live-on"); pttStart(); });
  ["pointerup", "pointercancel", "lostpointercapture"].forEach(ev => orbBtn.addEventListener(ev, () => { pttBtn.classList.remove("live-on"); pttEnd(); }));
  orbBtn.addEventListener("contextmenu", e => e.preventDefault());
  orbBtn.addEventListener("keydown", e => { if ((e.key === "Enter" || e.key === " ") && !e.repeat) { e.preventDefault(); e.stopPropagation(); pttStart(); } });
  orbBtn.addEventListener("keyup", e => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); e.stopPropagation(); pttEnd(); } });
}

function chime(freq = 880) {
  try {
    const a = new (window.AudioContext || window.webkitAudioContext)(), o = a.createOscillator(), g = a.createGain();
    o.type = "sine"; o.frequency.value = freq; o.connect(g); g.connect(a.destination);
    g.gain.setValueAtTime(0.08, a.currentTime); g.gain.exponentialRampToValueAtTime(0.001, a.currentTime + 0.25);
    o.start(); o.stop(a.currentTime + 0.26);
  } catch {}
}

setMode("idle");
