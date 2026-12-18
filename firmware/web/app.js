// Copyright (c) 2026 Cooper81 - MIT License
"use strict";
const $ = (id) => document.getElementById(id);
const grid = $("grid");
const state = {
  tiles: {}, pages: [], pageId: null, open: null, edit: false,
  companionOnline: true, offlineSince: null, auto: false, returnPage: null,
};
const STATUS = { ok: "OK", warn: "Warnung", crit: "Kritisch", offline: "Offline" };
const AUTO_SWITCH_MS = 20000; // PC page -> next page after the companion was away this long
if (new URLSearchParams(location.search).has("kiosk")) document.body.classList.add("kiosk");
// Editor preview (Windows companion): tap = select the tile in the editor, drag = reorder, no apps/detail view.
const EDITOR = new URLSearchParams(location.search).has("editor");
if (EDITOR) document.body.classList.add("editor");
const host = (msg) => { try { window.chrome?.webview?.postMessage(JSON.stringify(msg)); } catch {} };
let selectedId = null;
window.dennsSelect = (id) => {  // called by the editor when a tile is chosen in its list
  selectedId = state.tiles[id] ? id : null;
  const page = state.pages.find((p) => p.tiles.includes(id));
  if (page) gotoPage(page.id, true);
  for (const [tid, el] of els) el.classList.toggle("sel", tid === selectedId);
};

// ---------- icons (stroke, gradient-filled like the IPTV app) ----------
const ICONS = {
  sparkle: "M12 3l1.8 5.2L19 10l-5.2 1.8L12 17l-1.8-5.2L5 10l5.2-1.8z M19 16l.7 2 2 .7-2 .7-.7 2-.7-2-2-.7 2-.7z",
  cpu: "M7 7h10v10H7z M10 10h4v4h-4z M9 3v4 M15 3v4 M9 17v4 M15 17v4 M3 9h4 M3 15h4 M17 9h4 M17 15h4",
  ram: "M3 7h18v9H3z M7 7v9 M11 7v9 M15 7v9 M19 7v9 M6 16v3 M10 16v3 M14 16v3 M18 16v3",
  disk: "M4 14h16v5H4z M4 14l2.5-8h11L20 14 M16.5 16.5h.01 M13 16.5h.01",
  thermo: "M10 14.5V5a2 2 0 014 0v9.5a4 4 0 11-4 0z M12 9v7",
  gpu: "M2 7h18v10H2z M20 9h2v6h-2 M5 12a3 3 0 106 0a3 3 0 10-6 0 M15 10v4",
  net: "M7 4v14 M7 4L3.5 7.5 M7 4l3.5 3.5 M17 20V6 M17 20l-3.5-3.5 M17 20l3.5-3.5",
  board: "M4 5h16v14H4z M8 9h4v4H8z M15 9h2 M15 13h2 M8 16h.01",
  guests: "M4 5h16v6H4z M4 13h16v6H4z M7 8h.01 M7 16h.01",
  storage: "M4 6c0-1.7 3.6-3 8-3s8 1.3 8 3-3.6 3-8 3-8-1.3-8-3z M4 6v6c0 1.7 3.6 3 8 3s8-1.3 8-3V6 M4 12v6c0 1.7 3.6 3 8 3s8-1.3 8-3v-6",
  load: "M4 18a8 8 0 1116 0 M12 18l4-6 M6 18h.01 M18 18h.01",
  backup: "M12 3l8 3v6c0 4.5-3.2 8-8 9-4.8-1-8-4.5-8-9V6z M9 12l2 2 4-4",
  uptime: "M12 4a8 8 0 100 16 8 8 0 000-16z M12 8v4l3 2",
  tv: "M3 8h18v12H3z M8 4l4 4 4-4 M9 12.5v3l3.5-1.5z",
  apps: "M4 4h6v6H4z M14 4h6v6h-6z M4 14h6v6H4z M14 14h6v6h-6z",
};
function iconSvg(name, id) {
  return `<svg class="ico" viewBox="0 0 24 24" fill="none" stroke="url(#g-${id})" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round">
    <defs><linearGradient id="g-${id}" gradientUnits="userSpaceOnUse" x1="2" y1="2" x2="22" y2="22">
    <stop offset="0" stop-color="var(--c1)"/><stop offset="1" stop-color="var(--c2)"/></linearGradient></defs>
    <path d="${ICONS[name] || ICONS.sparkle}"/></svg>`;
}

// ---------- tiles: built once, updated in place so taps are never lost ----------
const els = new Map();
let suppressClickUntil = 0;

function makeTile(t) {
  const el = document.createElement("button");
  el.className = "tile";
  el.dataset.id = t.id;
  el.style.setProperty("--c1", t.colors[0]);
  el.style.setProperty("--c2", t.colors[1]);
  el.innerHTML = `${iconSvg(t.icon, t.id)}<div class="t-title"></div><div class="t-val"></div><div class="t-sub"></div><div class="line"></div>`;
  el.querySelector(".t-title").textContent = t.title;
  el.addEventListener("click", () => {
    if (EDITOR) return;
    if (state.edit || Date.now() < suppressClickUntil) return;
    const cur = state.tiles[t.id];
    if (cur && cur.installable) return askInstall(cur);
    if (cur && cur.action === "launch") return launchApp(cur);
    openDetail(t.id);
  });
  return el;
}

// An app that is not installed yet (Denn's IPTV): ask, install from its release, follow the progress.
function askInstall(t) {
  $("askTitle").textContent = `${t.title} installieren?`;
  $("askText").textContent = "Die neueste Version wird von GitHub geladen (etwa 13 MB), geprüft und installiert.";
  $("ask").classList.remove("hidden");
  $("askNo").onclick = () => $("ask").classList.add("hidden");
  $("askYes").onclick = () => { $("ask").classList.add("hidden"); installApp(t); };
}

async function installApp(t) {
  const id = t.id.replace(/^app_/, "");
  toast(`${t.title} wird installiert …`);
  try {
    const r = await fetch(`/api/apps/${id}/update`, { method: "POST" });
    if (!r.ok) {
      const j = await r.json().catch(() => ({}));
      return toast(r.status === 403 ? "Installieren geht nur direkt am Display." : j.detail || "Das hat nicht geklappt.");
    }
    for (let i = 0; i < 600; i++) {
      await new Promise((done) => setTimeout(done, 1000));
      const st = await fetch("/api/apps/install/status").then((x) => x.json());
      if (st.app !== id && st.state === "running") continue;
      if (st.state === "done") return toast(`${t.title} ist installiert. Antippen zum Starten.`);
      if (st.state === "error") return toast(`Installation fehlgeschlagen: ${st.message}`);
    }
  } catch { toast("Keine Verbindung zum Hub."); }
}

// Apps page: a tap starts the app fullscreen above the dashboard; on a running app it stops it again.
async function launchApp(t) {
  const running = t.text === "Läuft";
  const url = running ? "/api/apps/stop" : `/api/apps/${t.id.replace(/^app_/, "")}/launch`;
  toast(running ? "App wird beendet …" : `${t.title} wird gestartet …`);
  try {
    const r = await fetch(url, { method: "POST" });
    if (!r.ok) {
      const j = await r.json().catch(() => ({}));
      toast(r.status === 403 ? "Apps starten geht nur direkt am Display." : j.detail || "Das hat nicht geklappt.");
    }
  } catch { toast("Keine Verbindung zum Hub."); }
}

// app tiles can show a picture instead of the line symbol
function showImage(el, t) {
  const src = t.image || "";
  if ((el.dataset.img || "") === src) return;
  el.dataset.img = src;
  el.querySelector(".t-img")?.remove();
  el.classList.toggle("has-img", !!src);
  if (!src) return;
  const img = document.createElement("img");
  img.className = "t-img";
  img.alt = "";
  img.draggable = false;
  img.onerror = () => { img.remove(); el.classList.remove("has-img"); };
  img.src = src;
  el.prepend(img);
}

function updateTiles() {
  for (const t of Object.values(state.tiles)) {
    let el = els.get(t.id);
    if (!el) els.set(t.id, (el = makeTile(t)));
    el.dataset.st = t.status;
    el.classList.toggle("sel", EDITOR && t.id === selectedId);
    showImage(el, t);
    el.style.setProperty("--p", Math.max(0, Math.min(100, t.online ? t.percent ?? 0 : 0)));
    el.querySelector(".t-val").textContent = t.online ? t.text : "Offline";
    const d = t.details[0];
    el.querySelector(".t-sub").textContent = !t.online ? "Keine Verbindung" : t.sub || (d ? `${d.label} · ${d.value}` : "");
  }
}

let shownPage = null;
function layoutGrid(direction) {
  if (drag) return;
  const page = state.pages.find((p) => p.id === state.pageId);
  if (!page) return;
  const wanted = page.tiles.map((id) => els.get(id)).filter(Boolean);
  const same = wanted.length === grid.children.length && wanted.every((el, i) => grid.children[i] === el);
  if (!same) grid.replaceChildren(...wanted);
  if (direction && shownPage !== state.pageId) {
    grid.classList.remove("slide-next", "slide-prev");
    void grid.offsetWidth; // restart animation
    grid.classList.add(direction === 1 ? "slide-next" : "slide-prev");
  }
  shownPage = state.pageId;
}

// ---------- pages ----------
let tabsSig = "";
function renderTabs() {
  const sig = state.pages.map((p) => p.id + p.title).join("|") + "@" + state.pageId;
  if (sig === tabsSig) return;
  tabsSig = sig;
  const nav = $("tabs");
  nav.classList.toggle("hidden", state.pages.length < 2);
  nav.replaceChildren(...state.pages.map((p) => {
    const b = document.createElement("button");
    b.textContent = p.title;
    b.className = p.id === state.pageId ? "active" : "";
    b.addEventListener("click", () => gotoPage(p.id, true));
    return b;
  }));
}

function gotoPage(id, manual) {
  if (id === state.pageId || !state.pages.some((p) => p.id === id)) return;
  const ids = state.pages.map((p) => p.id);
  const dir = ids.indexOf(id) > ids.indexOf(state.pageId) ? 1 : -1;
  if (manual) state.auto = false; // the user decided: stop auto-switching back
  state.pageId = id;
  closeDetail();
  renderTabs();
  layoutGrid(dir);
}
function stepPage(delta) {
  const ids = state.pages.map((p) => p.id);
  const next = ids[ids.indexOf(state.pageId) + delta];
  if (next) gotoPage(next, true);
}

// PC off -> show the first page that does not need the PC (Proxmox); PC back -> return.
function autoPage() {
  if (EDITOR) return;  // the preview must not jump to another page by itself
  const cur = state.pages.find((p) => p.id === state.pageId);
  const now = Date.now();
  if (cur && cur.requires === "pc" && !state.companionOnline) {
    state.offlineSince ??= now;
    const fallback = state.pages.find((p) => !p.requires);
    if (fallback && !state.edit && now - state.offlineSince > AUTO_SWITCH_MS) {
      state.returnPage = cur.id; state.auto = true;
      gotoPage(fallback.id, false);
    }
  } else if (state.companionOnline) {
    state.offlineSince = null;
    if (state.auto && state.returnPage) {
      const back = state.returnPage;
      state.auto = false; state.returnPage = null;
      gotoPage(back, false);
    }
  }
}

// ---------- swipe, long-press, drag & drop ----------
let swipe = null, press = null, drag = null, editTimer = null, pending = null;

grid.addEventListener("pointerdown", (e) => {
  const el = e.target.closest(".tile");
  if (!el) return;
  if (EDITOR) { pending = { el, x: e.clientX, y: e.clientY }; return; }
  resetEditTimer();
  if (state.edit) { startDrag(el, e); return; }
  swipe = { x: e.clientX, y: e.clientY };
  press = { el, x: e.clientX, y: e.clientY, timer: setTimeout(() => {
    press = null; swipe = null; suppressClickUntil = Date.now() + 700; enterEdit();
  }, 650) };
});
grid.addEventListener("pointermove", (e) => {
  if (drag) { moveDrag(e); return; }
  if (pending && Math.hypot(e.clientX - pending.x, e.clientY - pending.y) > 6) { const p = pending; pending = null; startDrag(p.el, e); return; }
  if (press && Math.hypot(e.clientX - press.x, e.clientY - press.y) > 12) { clearTimeout(press.timer); press = null; }
});
function endPointer(e) {
  if (drag) { endDrag(e); return; }
  if (pending) {  // a tap without moving: choose this tile in the editor
    const id = pending.el.dataset.id;
    pending = null;
    window.dennsSelect(id);
    host({ type: "select", id });
    return;
  }
  if (press) { clearTimeout(press.timer); press = null; }
  if (swipe) {
    const dx = e.clientX - swipe.x, dy = e.clientY - swipe.y;
    if (Math.abs(dx) > 90 && Math.abs(dx) > 2 * Math.abs(dy)) {
      suppressClickUntil = Date.now() + 400;
      stepPage(dx < 0 ? 1 : -1);
    }
    swipe = null;
  }
}
grid.addEventListener("pointerup", endPointer);
grid.addEventListener("pointercancel", endPointer);
grid.addEventListener("contextmenu", (e) => e.preventDefault());

function enterEdit() {
  state.edit = true;
  document.body.classList.add("edit");
  $("done").classList.remove("hidden");
  resetEditTimer();
}
function leaveEdit() {
  state.edit = false;
  document.body.classList.remove("edit");
  $("done").classList.add("hidden");
  clearTimeout(editTimer);
}
function resetEditTimer() {
  if (!state.edit) return;
  clearTimeout(editTimer);
  editTimer = setTimeout(leaveEdit, 60000); // forget edit mode after a minute of no touch
}
$("done").addEventListener("click", leaveEdit);

function startDrag(el, e) {
  const r = el.getBoundingClientRect();
  const ph = document.createElement("div");
  ph.className = "tile ph";
  el.before(ph);
  Object.assign(el.style, { left: r.left + "px", top: r.top + "px", width: r.width + "px", height: r.height + "px" });
  el.classList.add("dragging");
  document.body.appendChild(el);
  grid.setPointerCapture?.(e.pointerId);
  drag = { el, ph, ox: e.clientX - r.left, oy: e.clientY - r.top };
}
function moveDrag(e) {
  const { el, ph, ox, oy } = drag;
  el.style.left = e.clientX - ox + "px";
  el.style.top = e.clientY - oy + "px";
  const under = document.elementsFromPoint(e.clientX, e.clientY).find((n) => n.classList?.contains("tile") && n !== el && n !== ph && n.parentElement === grid);
  if (under) {
    const kids = [...grid.children];
    if (kids.indexOf(ph) < kids.indexOf(under)) under.after(ph); else under.before(ph);
  }
}
async function endDrag(e) {
  const { el, ph } = drag;
  grid.releasePointerCapture?.(e.pointerId);
  el.classList.remove("dragging");
  for (const k of ["left", "top", "width", "height"]) el.style[k] = "";
  ph.replaceWith(el);
  drag = null;
  suppressClickUntil = Date.now() + 400;
  resetEditTimer();
  await saveOrder();
}
async function saveOrder() {
  const order = [...grid.children].map((n) => n.dataset.id);
  const page = state.pages.find((p) => p.id === state.pageId);
  if (page) page.tiles = order; // show it immediately, the hub confirms with the next update
  try {
    const r = await fetch("/api/layout", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ page: state.pageId, order }) });
    if (!r.ok) toast(r.status === 403 ? "Verschieben geht nur direkt am Display." : "Anordnung konnte nicht gespeichert werden.");
    else host({ type: "layout" });
  } catch { toast("Anordnung konnte nicht gespeichert werden."); }
}
let toastTimer;
function toast(msg) {
  const t = $("toast");
  t.textContent = msg; t.classList.remove("hidden");
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => t.classList.add("hidden"), 3500);
}

// ---------- detail ----------
function openDetail(id) { state.open = id; $("detail").classList.remove("hidden"); renderDetail(); }
function closeDetail() { state.open = null; $("detail").classList.add("hidden"); }

function points(hist, w, h, pad) {
  if (!hist.length) return "";
  const step = hist.length > 1 ? w / (hist.length - 1) : w;
  return hist.map((v, i) => `${(i * step).toFixed(1)},${(h - pad - (Math.min(100, v) / 100) * (h - 2 * pad)).toFixed(1)}`).join(" ");
}
function renderDetail() {
  const t = state.tiles[state.open];
  if (!t) return closeDetail();
  const sheet = document.querySelector(".sheet");
  sheet.style.setProperty("--c1", t.colors[0]);
  sheet.style.setProperty("--c2", t.colors[1]);
  $("dTitle").textContent = t.title;
  const pill = $("dStatus");
  pill.textContent = STATUS[t.status] || t.status;
  pill.className = "pill " + t.status;
  $("dValue").textContent = t.online ? t.text : "Offline";
  const h = t.history, line = points(h, 600, 200, 8);
  $("dChart").innerHTML = `<defs>
      <linearGradient id="cg" x1="0" x2="1"><stop offset="0" stop-color="${t.colors[0]}"/><stop offset="1" stop-color="${t.colors[1]}"/></linearGradient>
      <linearGradient id="ca" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="${t.colors[0]}" stop-opacity=".30"/><stop offset="1" stop-color="${t.colors[0]}" stop-opacity="0"/></linearGradient></defs>`
    + (h.length ? `<path d="M0,200 L${line.replace(/ /g, " L")} L600,200 Z" fill="url(#ca)"/><polyline points="${line}" stroke="url(#cg)"/>` : "");
  $("dChartNote").textContent = `Verlauf (${h.length} Messpunkte)`;
  const scroll = $("dList").scrollTop; // keep the scroll position while values refresh
  $("dList").innerHTML = t.details.map((d) => `<li><span>${d.label}</span><b>${d.value}</b></li>`).join("")
    || `<li><span>Keine Details verfügbar</span></li>`;
  $("dList").scrollTop = scroll;
}
$("back").addEventListener("click", closeDetail);
let sx = null;
$("detail").addEventListener("touchstart", (e) => (sx = e.touches[0].clientX), { passive: true });
$("detail").addEventListener("touchend", (e) => { if (sx !== null && e.changedTouches[0].clientX - sx > 120) closeDetail(); sx = null; });

// ---------- clock ----------
function tick() {
  const d = new Date();
  $("time").textContent = d.toLocaleTimeString("de-DE", { hour: "2-digit", minute: "2-digit" });
  $("date").textContent = d.toLocaleDateString("de-DE", { weekday: "long", day: "numeric", month: "long", year: "numeric" });
  autoPage(); // also re-check every second: the "away for 20 s" rule needs a clock, not only new data
}
setInterval(tick, 1000); tick();

// ---------- static background (same idea as the IPTV AppBackground: drawn once, no animation) ----------
// The exact 38 points (x, y, size) of the app's Random(11), generated with the Dart SDK.
const BG_POINTS = [[0.53822,0.38414,0.58710],[0.21224,0.14250,0.17826],[0.85670,0.55447,0.77176],[0.47657,0.13124,0.95161],[0.10034,0.64192,0.50816],[0.62432,0.08125,0.61002],[0.89297,0.61340,0.13656],[0.54791,0.97882,0.91522],[0.40333,0.00495,0.15108],[0.12609,0.96214,0.78607],[0.46195,0.22717,0.97184],[0.34505,0.68291,0.66344],[0.23313,0.75006,0.10969],[0.74151,0.61455,0.95776],[0.11437,0.15992,0.41754],[0.84442,0.73471,0.53297],[0.00383,0.04213,0.29466],[0.10597,0.76702,0.44921],[0.23288,0.14816,0.86061],[0.84246,0.10380,0.11767],[0.68758,0.44724,0.20837],[0.29552,0.77974,0.60707],[0.74845,0.92862,0.68161],[0.84047,0.66304,0.23487],[0.90270,0.03106,0.56110],[0.39414,0.78066,0.29621],[0.46455,0.49609,0.17969],[0.25052,0.42007,0.94796],[0.02638,0.40091,0.17405],[0.38690,0.08652,0.51535],[0.78668,0.64408,0.50671],[0.31968,0.19060,0.51392],[0.12108,0.32471,0.91031],[0.16619,0.59342,0.15321],[0.66402,0.15317,0.80617],[0.76453,0.28999,0.45024],[0.28523,0.59244,0.45336],[0.85048,0.07463,0.21753]];
function drawBg() {
  const c = $("bg"), w = (c.width = innerWidth), h = (c.height = innerHeight), g = c.getContext("2d");
  const long = Math.max(w, h), short = Math.min(w, h);
  g.fillStyle = "#05060d"; g.fillRect(0, 0, w, h);
  const glow = (x, y, r, rgb, a) => {
    const gr = g.createRadialGradient(x, y, 0, x, y, r);
    gr.addColorStop(0, `rgba(${rgb},${a})`); gr.addColorStop(1, `rgba(${rgb},0)`);
    g.fillStyle = gr; g.fillRect(0, 0, w, h);
  };
  // Flutter's RadialGradient radius is a fraction of the shortest side.
  glow(0, h, short * 1.1, "11,46,54", 1);
  glow(w, 0, short * 1.1, "38,27,75", 1);
  glow(w * 0.7, h * 1.05, short * 0.6, "31,10,34", 0.6);
  const pts = BG_POINTS.map(([x, y, s]) => [x * w, y * h, s]);
  const reach = Math.min(long * 0.16, 260);
  for (let i = 0; i < pts.length; i++) for (let j = i + 1; j < pts.length; j++) {
    const d = Math.hypot(pts[i][0] - pts[j][0], pts[i][1] - pts[j][1]);
    if (d > reach) continue;
    g.strokeStyle = `rgba(34,211,238,${0.16 * (1 - d / reach)})`;
    g.beginPath(); g.moveTo(pts[i][0], pts[i][1]); g.lineTo(pts[j][0], pts[j][1]); g.stroke();
  }
  for (const [x, y, s] of pts) {
    const r = 1.2 + s * 2.2;
    g.fillStyle = "rgba(34,211,238,.12)"; g.beginPath(); g.arc(x, y, r * 3, 0, 7); g.fill();
    g.fillStyle = "rgba(165,232,242,.45)"; g.beginPath(); g.arc(x, y, r, 0, 7); g.fill();
  }
}
addEventListener("resize", drawBg); drawBg();

// ---------- websocket ----------
function setConn(on, text) { $("conn").className = "conn " + (on ? "on" : "off"); $("connText").textContent = text; }
$("blank").addEventListener("pointerdown", () => {
  fetch("/api/display", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ on: true }) }).catch(() => {});
});
let pageVersion = null;  // hub version this page was loaded with
function applySnapshot(m) {
  if (pageVersion && m.version !== pageVersion) return location.reload();  // the hub was updated: load the new UI
  pageVersion = m.version;
  $("blank").classList.toggle("hidden", EDITOR || !m.display || m.display.on);
  state.tiles = Object.fromEntries(m.tiles.map((t) => [t.id, t]));
  state.pages = drag ? state.pages : m.pages; // do not reshuffle tiles under a finger
  state.companionOnline = m.companion_online;
  if (!state.pageId || !state.pages.some((p) => p.id === state.pageId)) state.pageId = state.pages[0]?.id ?? null;
  $("ver").textContent = `v${m.version}${m.mode === "mock" ? " · Demo-Daten" : ""}${m.update?.available ? ` · Update ${m.update.version} verfügbar` : ""}`;
  updateTiles();
  renderTabs();
  layoutGrid();
  autoPage();
  if (state.open) renderDetail();
}
function connect() {
  const ws = new WebSocket(`${location.protocol === "https:" ? "wss" : "ws"}://${location.host}/ws`);
  ws.onopen = () => setConn(true, "Hub verbunden");
  ws.onmessage = (e) => applySnapshot(JSON.parse(e.data));
  ws.onclose = () => { setConn(false, "getrennt – verbinde neu…"); setTimeout(connect, 2000); };
  ws.onerror = () => ws.close();
}
connect();
