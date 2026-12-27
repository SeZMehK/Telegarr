// Text from file names, Telegram, Radarr and Sonarr is only ever added as text, never as HTML.

const root = document.getElementById("app");
const PAGES = [["activity", "Activity"], ["attention", "Attention"], ["history", "History"],
               ["settings", "Settings"], ["system", "System"]];
const PARTS = {
  settings: [["apps", "Apps"], ["downloads", "Downloads"], ["titles", "Titles"], ["telegram", "Telegram"], ["connect", "Connect"], ["general", "General"]],
  system: [["status", "Status"], ["events", "Events"], ["files", "Log files"]]};
let page = "activity", part = "", state = null, shown = "", note = null, filter = "All", timer = null;
let unfolded = "";      // the menu item whose list is open
let picker = null;      // the open panel on Attention: {id, app, mode: pick/add/replace, q, results, ...}

function h(tag, props, ...children) {
  const el = document.createElement(tag);
  for (const [k, v] of Object.entries(props || {})) {
    if (v === false || v === null || v === undefined) continue;
    if (k.startsWith("on")) el.addEventListener(k.slice(2), v);
    else if (k === "class") el.className = v;
    else if (k in el && typeof v !== "string") el[k] = v;
    else el.setAttribute(k, v === true ? "" : v);
  }
  for (const c of children.flat(Infinity)) if (c || c === 0) el.append(c.nodeType ? c : String(c));
  return el;
}

// ---------------------------------------------------------------- icons and hints

// One meaning, one icon
const ICONS = {
  activity: "M2.5 12h4.5l2.5-7 5 14 2.5-7h4.5", attention: "M12 3.5L2.5 20h19zM12 10v4.5M12 17.2v.1",
  history: "M12 20.5a8.5 8.5 0 1 0 0-17 8.5 8.5 0 0 0 0 17zM12 7v5l3.5 2",
  settings: "M13.5 11.8L15.4 12.3L14.9 14.6L13 14.4L12.1 15.7L13 17.5L11.1 18.7L9.8 17.2L8.2 17.5L7.7 19.4L5.4 18.9L5.6 17L4.3 16.1L2.5 17L1.3 15.1L2.8 13.8L2.5 12.2L0.6 11.7L1.1 9.4L3 9.6L3.9 8.3L3 6.5L4.9 5.3L6.2 6.8L7.8 6.5L8.3 4.6L10.6 5.1L10.4 7L11.7 7.9L13.5 7L14.7 8.9L13.2 10.2zM10.4 12a2.4 2.4 0 1 0 -4.8 0 2.4 2.4 0 1 0 4.8 0zM21.9 5.7L23.3 6.2L22.7 8.1L21.3 7.7L20.3 8.6L20.6 10.1L18.7 10.5L18.3 9.1L17 8.7L15.9 9.6L14.6 8.2L15.6 7.2L15.3 5.9L13.9 5.4L14.5 3.5L15.9 3.9L16.9 3L16.6 1.5L18.5 1.1L18.9 2.5L20.2 2.9L21.3 2L22.6 3.4L21.6 4.4zM20 5.8a1.4 1.4 0 1 0 -2.8 0 1.4 1.4 0 1 0 2.8 0zM21.7 17.1L23.2 17.2L23.2 19.2L21.7 19.3L21.1 20.4L21.7 21.7L20.1 22.7L19.3 21.4L17.9 21.4L17.1 22.7L15.5 21.7L16.1 20.4L15.5 19.3L14 19.2L14 17.2L15.5 17.1L16.1 16L15.5 14.7L17.1 13.7L17.9 15L19.3 15L20.1 13.7L21.7 14.7L21.1 16zM20 18.2a1.4 1.4 0 1 0 -2.8 0 1.4 1.4 0 1 0 2.8 0z",
  system: "M4 5h16v6H4zM4 13h16v6H4zM8 8v.1M8 16v.1",
  apps: "M4 4h7v7H4zM13 4h7v7h-7zM4 13h7v7H4zM13 13h7v7h-7z", titles: "M4 5h16v14H4zM8 5v14M16 5v14",
  telegram: "M3 11.5L21 4l-3.5 16-6-5zM11.5 15L21 4", connect: "M6 16.5V11a6 6 0 0 1 12 0v5.5l1.5 1.5h-15zM10 21h4",
  general: "M4 7h9M19 7h1M4 17h1M11 17h9M16 9.6a2.6 2.6 0 1 0 0-5.2 2.6 2.6 0 0 0 0 5.2zM8 19.6a2.6 2.6 0 1 0 0-5.2 2.6 2.6 0 0 0 0 5.2z",
  status: "M12 20.5a8.5 8.5 0 1 0 0-17 8.5 8.5 0 0 0 0 17zM8 12.3l2.8 2.8 5.2-5.7", events: "M8 6h12M8 12h12M8 18h12M4 6v.1M4 12v.1M4 18v.1", files: "M6 3h8l4 4v14H6zM14 3v4h4M9 13h6M9 17h6",
  pause: "M8 5v14M16 5v14", play: "M8 5v14l11-7z", close: "M6 6l12 12M18 6L6 18", check: "M4.5 12.5l5 5 10-11",
  top: "M5 4h14M12 20V9M7 13.5L12 8.5l5 5", swap: "M4 8h14M14 4l4 4-4 4M20 16H6M10 12l-4 4 4 4",
  search: "M10.5 17a6.5 6.5 0 1 0 0-13 6.5 6.5 0 0 0 0 13zM15.5 15.5L21 21", plus: "M12 5v14M5 12h14", library: "M5 4v16M9.5 4v16M14 4.6l4.6 15.2",
  clock: "M12 20.5a8.5 8.5 0 1 0 0-17 8.5 8.5 0 0 0 0 17zM12 7v5l3.5 2", unclock: "M12 20.5a8.5 8.5 0 1 0 0-17 8.5 8.5 0 0 0 0 17zM6 18L18 6",
  again: "M20 5v5h-5M19.5 10a8 8 0 1 0 .3 4.5", pencil: "M4 20l1-4.5L16 4.5l3.5 3.5L8.5 19zM13.5 7l3.5 3.5", split: "M4 6h7M4 12h7M4 18h7M15 6h5M15 12h5M15 18h5",
  save: "M5 4h11l3 3v13H5zM8.5 4v5h6V4M8.5 20v-6h7v6", test: "M9.5 3h5M10.5 3v6L5 19a1.3 1.3 0 0 0 1.2 2h11.6a1.3 1.3 0 0 0 1.2-2L13.5 9V3M8 15h8",
  trash: "M4 7h16M9 7V4h6v3M6.5 7l1 13h9l1-13M10 11v5M14 11v5", download: "M12 4v11M7 10.5l5 5 5-5M4 20h16", upload: "M12 16V5M7 9.5l5-5 5 5M4 20h16",
  out: "M14 4H5v16h9M10 12h11M17 8l4 4-4 4", go: "M4 12h15M13 6l6 6-6 6", up: "M6 15l6-6 6 6", down: "M6 9l6 6 6-6", right: "M9 6l6 6-6 6", back: "M15 6l-6 6 6 6",
  qr: "M4 4h6v6H4zM14 4h6v6h-6zM4 14h6v6H4zM14 14h2v2h-2zM18 18h2v2h-2zM18 14h2M14 18v2", reactor: "M20.3 14.2A8.6 8.6 0 1 1 9.8 3.7a6.8 6.8 0 0 0 10.5 10.5z", wellspring: "M12 16.3a4.3 4.3 0 1 0 0-8.6 4.3 4.3 0 0 0 0 8.6zM12 2.5v2M12 19.5v2M2.5 12h2M19.5 12h2M5.3 5.3l1.4 1.4M17.3 17.3l1.4 1.4M5.3 18.7l1.4-1.4M17.3 6.7l1.4-1.4",
  auto: "M12 20.5a8.5 8.5 0 1 0 0-17 8.5 8.5 0 0 0 0 17zM12 3.5v17M15 6v12M18 8.5v7", film: "M4 4h16v16H4zM8 4v16M16 4v16M4 9h4M4 15h4M16 9h4M16 15h4"};
ICONS.downloads = ICONS.download;
const LOGO = "M14 8h36a8 8 0 0 1 8 8v24a8 8 0 0 1-8 8H30L17 58V48h-3a8 8 0 0 1-8-8V16a8 8 0 0 1 8-8zM13 15v6h6v-6zM13 25v6h6v-6zM13 35v6h6v-6zM45 15v6h6v-6zM45 25v6h6v-6zM45 35v6h6v-6zM25 15v26h14V15z";

function icon(name, size = 20) {
  const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg"), path = document.createElementNS(svg.namespaceURI, "path");
  for (const [k, v] of Object.entries({viewBox: "0 0 24 24", width: size, height: size, "aria-hidden": "true", class: "icon i-" + name})) svg.setAttribute(k, v);
  path.setAttribute("d", ICONS[name]);
  svg.append(path);
  return svg;
}

function logo() {
  const svg = icon("film", 32);
  svg.setAttribute("viewBox", "0 0 64 64");
  svg.setAttribute("class", "logo");
  svg.firstChild.setAttribute("d", LOGO);
  return svg;
}

// A button without words. What it does shows when you point at it, or hold it with a finger. tip can be [short, full]:
// a screen reader gets the full one, as it can't see what the button belongs to
const says = (b, name, tip) => { const [short, full = short] = [tip].flat(); b.dataset.tip = short; b.setAttribute("aria-label", full); b.replaceChildren(icon(name)); return b; };
const ib = (name, tip, props, kind = "") => says(h("button", {type: "button", ...props, class: "ib " + kind}), name, tip);

const remembered = (key) => { try { return localStorage.getItem("telegarr-" + key); } catch { return null; } };
const remember = (key, value) => { try { localStorage.setItem("telegarr-" + key, value); } catch { /* fine without */ } };

const tip = {box: h("div", {class: "tip", role: "tooltip", hidden: true}), of: null, over: null, wait: 0, held: false};
document.body.append(tip.box);
tip.hide = () => { clearTimeout(tip.wait); tip.box.hidden = true; tip.of = null; };
tip.show = (b) => {
  tip.of = b; tip.box.textContent = b.dataset.tip; tip.box.hidden = false;
  const at = b.getBoundingClientRect(), box = tip.box.getBoundingClientRect(), left = at.left + at.width / 2 - box.width / 2;
  tip.box.style.left = Math.max(8, Math.min(innerWidth - box.width - 8, left)) + "px";
  tip.box.style.top = (at.top - box.height - 8 < 8 ? at.bottom + 8 : at.top - box.height - 8) + "px";
};
{
  const find = (e) => e.target.closest?.("[data-tip]");
  // The mouse has to rest on a button for a moment, so hints don't pop up while it's only passing by
  document.addEventListener("pointerover", (e) => {
    if (e.pointerType !== "mouse") return;
    const b = find(e);
    if (b === tip.over) return;
    tip.hide(); tip.over = b;
    if (b) tip.wait = setTimeout(() => { if (b.isConnected) tip.show(b); }, 700);
  });
  document.addEventListener("focusin", (e) => { const b = find(e); if (b?.matches(":focus-visible") && !tip.held) tip.show(b); });
  document.addEventListener("focusout", tip.hide);
  document.addEventListener("pointerdown", (e) => {
    tip.hide(); tip.held = false;
    const b = e.pointerType !== "mouse" && find(e);
    if (b) tip.wait = setTimeout(() => { tip.held = true; if (b.isConnected) tip.show(b); }, 450);
  });
  document.addEventListener("pointerup", () => { clearTimeout(tip.wait); if (tip.held) tip.wait = setTimeout(tip.hide, 1500); });
  document.addEventListener("pointercancel", tip.hide);
  document.addEventListener("scroll", tip.hide, true);
  // Holding a button only asks what it does, so letting go doesn't press it
  document.addEventListener("click", (e) => { if (tip.held && find(e)) { e.preventDefault(); e.stopPropagation(); } tip.held = false; }, true);
  document.addEventListener("contextmenu", (e) => { if (find(e) && e.pointerType !== "mouse" && (tip.held || tip.of)) e.preventDefault(); });
}

// ---------------------------------------------------------------- helpers

async function api(path, data) {
  const options = data === undefined ? {} :
    {method: "POST", headers: {"Content-Type": "application/json", "X-Telegarr": "1"}, body: JSON.stringify(data)};
  let r;
  try { r = await fetch("/api/" + path, options); }
  catch { throw new Error("Can't reach Telegarr. Is it running?"); }
  const out = await r.json().catch(() => ({error: "Telegarr sent an answer that couldn't be read."}));
  if (r.status === 401) { login(); throw new Error("signed out"); }
  if (!r.ok) throw Object.assign(new Error(out.error), {have: out.match});
  return out;
}

const tell = (text, error) => { note = {text, error}; drawNote(); };
async function act(work, done) {
  try { await work(); if (done) tell(done); } catch (e) { if (e.message !== "signed out") tell(e.message, true); }
  await refresh(true);
}

const size = (n) => n >= 1e12 ? (n / 2 ** 40).toFixed(2) + " TB" : n >= 1e9 ? (n / 2 ** 30).toFixed(n >= 1e11 ? 0 : 2) + " GB" : Math.max(1, Math.round(n / 2 ** 20)) + " MB";
const clock = (d) => d.toLocaleTimeString([], {hour: "numeric", minute: "2-digit"});
function day(d) {
  const now = new Date();
  if (d.toDateString() === now.toDateString()) return "Today";
  const year = d.getFullYear() !== now.getFullYear() && "numeric";
  now.setDate(now.getDate() - 1);
  if (d.toDateString() === now.toDateString()) return "Yesterday";
  return d.toLocaleDateString([], {weekday: "short", day: "numeric", month: "short", ...(year && {year})});
}
const when = (at) => { const d = new Date(at * 1000); return `${day(d)}, ${clock(d)}`; };
const listed = (names) => names.length < 2 ? names.join("") : names.slice(0, -1).join(", ") + " and " + names.at(-1);

// An app's name with its color. The name always says which one it is
const kindOf = (name, id) => (state?.apps.find((a) => a.id === id) || state?.apps.find((a) => a.name === name))?.kind || (/radarr/i.test(name || "") ? "radarr" : "sonarr");
const pill = (name, kind) => h("span", {class: "pill " + kind}, h("span", {class: "dot"}), h("span", {}, name));

// Asks in words before something can't be undone. The buttons under it have no words either
function sure(text, name, yes, run, no = "Cancel", away) {
  const box = h("div", {class: "panel alert", role: "alert"}, h("strong", {}, text), h("div", {class: "acts"},
    ib(name, yes, {onclick: (e) => { e.currentTarget.disabled = true; run(); }}, "red"), ib("close", no, {onclick: () => { box.remove(); away?.(); }})));
  return box;
}

// ---------------------------------------------------------------- frame

function brand() {
  return h("div", {class: "brand"}, logo(), "Telegarr");
}

function login(message, name = "") {
  clearInterval(timer); timer = null; state = null; shown = ""; menuShown = ""; picker = null; note = null;
  if (document.querySelector(".login") && !message) return;
  const box = h("input", {type: "password", name: "password", autocomplete: "current-password", required: true});
  const who = h("input", {name: "username", autocomplete: "username", autocapitalize: "none", spellcheck: "false", required: true, value: name});
  const go = says(h("button", {class: "ib main wide", type: "submit"}), "go", "Sign in");
  root.replaceChildren(h("div", {class: "login"}, h("form", {class: "panel", onsubmit: async (e) => {
    e.preventDefault(); go.disabled = true;
    try { await api("login", {username: who.value, password: box.value}); start(); } catch (err) { login(err.message, who.value); }
  }}, h("h1", {class: "brand"}, brand().childNodes[0], "Telegarr"), h("label", {}, "Username", who), h("label", {}, "Password", box),
     message && h("p", {class: "bad", role: "alert"}, message), go)));
  (name ? box : who).focus();
}

function frame() {
  root.replaceChildren(h("div", {class: "shell"},
    h("div", {class: "side"}, brand(), h("nav", {"aria-label": "Main", id: "menu"}), h("div", {id: "links"})),
    h("header", {class: "bar-top"}, brand(), h("div", {id: "online"})),
    h("main", {}, h("div", {id: "glow", "aria-hidden": "true"}),
      h("div", {class: "top"}, h("div", {}, h("div", {id: "crumb"}), h("h1", {})), h("div", {class: "soft", id: "watch"})),
      h("div", {id: "note", role: "status"}), h("div", {id: "body", class: "stack"})),
    h("nav", {"aria-label": "Main", id: "tabbar"})));
}

let menuShown = "";
function drawNav() {
  const count = state ? state.attention.length : 0;
  const links = [{name: "Telegram", kind: "telegram", ok: state.connected}, ...state.apps];
  const down = links.filter((x) => x.ok === false);
  const now = JSON.stringify([page, part, unfolded, count, links]);
  if (now === menuShown) return;
  menuShown = now;
  const focus = document.activeElement?.dataset?.menu;
  const badge = () => count > 0 && h("span", {class: "badge", "aria-label": count + " waiting"}, count);
  const link = (path, label, on, ...more) => h("a", {href: "#" + path, "data-menu": path, "aria-current": on && "page"}, ...more, h("span", {}, label));
  document.getElementById("menu").replaceChildren(...PAGES.flatMap(([id, label]) => {
    if (!PARTS[id]) return [h("a", {href: "#" + id, "data-menu": id, "aria-current": page === id && "page"}, icon(id), h("span", {}, label), id === "attention" && badge())];
    const open_ = unfolded === id;
    return [h("button", {type: "button", "data-menu": id, "aria-expanded": String(open_), class: page === id && "here", onclick: () => { unfolded = open_ ? "" : id; drawNav(); }},
      icon(id), h("span", {}, label), icon(open_ ? "up" : "down", 18)),
      open_ && h("div", {class: "under"}, PARTS[id].map(([p, name]) => link(`${id}/${p}`, name, page === id && part === p, icon(p, 18))))].filter(Boolean);
  }));
  document.getElementById("tabbar").replaceChildren(...PAGES.map(([id, label]) =>
    h("a", {href: "#" + id, "aria-current": page === id && "page"}, icon(id, 22), h("span", {}, label), id === "attention" && badge())));
  document.getElementById("links").replaceChildren(...links.map((x) => h("div", {class: "link " + x.kind}, h("span", {class: "dot"}), h("span", {class: "who"}, x.name),
    x.ok === false ? h("span", {class: "bad"}, "Offline") : x.ok ? h("span", {class: "good", role: "img", "aria-label": "Connected", "data-tip": "Connected"}, icon("check", 16)) : null)));
  document.getElementById("online").replaceChildren(h("a", {class: down.length ? "online off" : "online", href: "#system/status"}, icon(down.length ? "attention" : "check", 14),
    h("span", {}, !down.length ? "Online" : down.length > 1 ? down.length + " offline" : down[0].name + " offline")));
  if (focus) document.querySelector(`[data-menu="${CSS.escape(focus)}"]`)?.focus();
}

function drawNote() {
  const el = document.getElementById("note");
  if (el) el.replaceChildren(note ? h("div", {class: note.error ? "note error" : "note"}, h("span", {}, note.text),
    ib("close", ["Close", "Close this message"], {onclick: () => { note = null; drawNote(); }}, "plain")) : "");
}

const up = () => document.querySelector("main")?.scrollTo(0, 0);
const at = (path) => state && path === (part ? `${page}/${part}` : page);     // still on the page that asked?

function open(path) {
  let [p, sub = ""] = path.split("/");
  if (!PAGES.some((x) => x[0] === p)) p = "activity";
  if (!PARTS[p]?.some((x) => x[0] === sub)) sub = "";
  if (p !== page || PARTS[p]) unfolded = PARTS[p] ? p : "";
  page = p; part = sub; note = null; picker = null; shown = "";
  const hash = sub ? `${p}/${sub}` : p;
  if (location.hash.slice(1) !== hash) location.hash = hash;
  tip.hide(); drawNote(); draw(); up();
  const loads = {settings: {"": land, apps: settings, downloads, titles, telegram, connect, general}, system: {"": land, status, events, files}}[p];
  if (loads) loads[sub]();
}

const body = (...x) => document.getElementById("body").replaceChildren(...x.flat(Infinity).filter(Boolean));

// Redraws only when something on the open page changed, so typing and focus aren't lost
function draw() {
  if (!state || !document.querySelector(".shell")) return;
  drawNav();
  const parent = PAGES.find((p) => p[0] === page)[1], child = PARTS[page]?.find((x) => x[0] === part)?.[1];
  document.querySelector("h1").textContent = child || (page === "attention" ? "Needs attention" : parent);
  document.getElementById("crumb").replaceChildren(child ? h("a", {href: "#" + page}, icon("back", 18), parent) : "");
  document.title = (state.attention.length ? `(${state.attention.length}) ` : "") + "Telegarr";
  document.getElementById("watch").textContent = PARTS[page] ? "" : state.connected ? `Watching “${state.channel}”` : state.problem ? "Not signed in" : "Not connected to Telegram";
  if (page !== "activity" || !state.active?.poster) document.getElementById("glow").replaceChildren();
  if (tip.of && !tip.of.isConnected) tip.hide();
  if (page !== "history") { sizing = fewer = null; rows = ROWS; }
  if (!(page in views)) return;
  const a = state.active;
  const now = JSON.stringify([page, filter, page === "history" ? [state.history_id, state.keep] : [state.attention, state.apps.map((x) => [x.id, x.name, x.kind])],
                              page === "activity" && [a && [a.id, a.stage, a.label, a.poster], state.queue, state.problem, state.held, state.hours]]);
  if (now !== shown) { shown = now; views[page](); }
  if (page === "activity" && a) moving(a);
}

let restarting = 0;     // until when not reaching Telegarr is expected
// The history can be long, so Telegarr only sends it when it has changed
async function look() {
  const old = state, now = await api("state" + (old ? "?have=" + encodeURIComponent(old.history_id) : ""));
  return {...now, history: now.history || old.history};
}

async function refresh() {
  try { state = await look(); }
  catch (e) { if (e.message !== "signed out" && Date.now() > restarting) tell(e.message, true); return; }
  if (note && note.text.startsWith("Can't reach")) { note = null; drawNote(); }
  draw();
}

// ---------------------------------------------------------------- activity

const views = {activity, attention, history};

function activity() {
  const a = state.active, n = state.attention.length, paused = state.held === "paused";
  const cancel = (j) => () => act(() => api("cancel", {id: j.id}), "Cancelled. The message stays in your channel.");
  const hold = () => ib(paused ? "play" : "pause", paused ? ["Resume", "Resume downloads"] : ["Pause", "Pause downloads"], {onclick: () => act(() => api("pause", {on: !paused}))});
  document.getElementById("glow").replaceChildren(a?.poster ? h("img", {alt: "", src: "/api/poster?" + new URLSearchParams(a.poster), onerror: (e) => e.currentTarget.remove()}) : "");
  body(
    state.problem && h("div", {class: "panel alert"}, h("div", {class: "row"}, h("span", {class: "warn"}, state.problem),
      ib("go", "Set up Telegram", {onclick: () => open("settings/telegram")}, "amber"))),
    a && active(a, cancel(a), hold()),
    n > 0 && h("a", {class: "help", href: "#attention", "data-tip": "Review"}, icon("attention"),
      h("span", {}, n === 1 ? "1 video needs your help" : n + " videos need your help"), icon("go")),
    h("section", {}, h("div", {class: "row"}, h("h2", {}, a ? "Up next" : "Queue"), !a && (state.queue.length > 0 || paused) && hold()),
      paused && h("p", {class: "warn"}, "Paused. Videos you forward still line up here."),
      state.held === "hours" && state.queue.length > 0 && h("p", {class: "warn"}, `New downloads start at ${state.hours.from}. Press play on one that can't wait.`),
      state.queue.length ? h("div", {class: "lines"}, state.queue.map((q, i) => h("div", {class: "line queued"}, poster(q.poster),
        h("div", {class: "words"}, h("strong", {}, q.label || q.name), q.label && h("div", {class: "file"}, q.name)), h("div", {class: "size soft"}, size(q.size)),
        h("div", {class: "acts"},
          state.held === "hours" && !q.now && ib("play", ["Download now", "Download this one now"], {onclick: () => act(() => api("top", {id: q.id, now: true}))}, "plain"),
          i > 0 && ib("top", "Move to top", {onclick: () => act(() => api("top", {id: q.id}))}, "plain"),
          ib("close", ["Remove", "Remove from the queue"], {onclick: cancel(q)}, "plain")),
        h("div", {class: "to"}, q.stage === "checking" ? h("span", {class: "soft"}, "Checking…") : pill(q.app, kindOf(q.app, q.poster?.app))))))
        : h("p", {class: "empty"}, "Nothing waiting. Forward a video to your channel and it shows up here.")));
}

// A poster, or an empty frame of the same size when there is none
const missing = new Set();
function poster(of, style = "") {
  const frame = () => h("span", {class: "poster none " + style}, icon("film", style ? 30 : 20));
  if (!of) return frame();
  const src = "/api/poster?" + new URLSearchParams(of);
  if (missing.has(src)) return frame();
  return h("img", {class: "poster " + style, alt: "", loading: "lazy", decoding: "async", src, onerror: (e) => {
    missing.add(src); setTimeout(() => missing.delete(src), 60000);
    e.currentTarget.replaceWith(frame());
  }});
}

function lasts(s) {
  if (s < 60) return "under a minute left";
  const m = Math.round(s / 60);
  return m < 60 ? `${m} min left` : `${Math.floor(m / 60)} h ${m % 60} min left`;
}

// The parts of the panel that change every moment. Updated in place, so the buttons stay put
function moving(a) {
  const pct = a.size ? Math.min(100, Math.floor(a.got * 100 / a.size)) : 0;
  const text = document.getElementById("rate"), label = document.getElementById("pct");
  if (a.stage !== "downloading" || !text || !label) return;
  const paused = state.held === "paused", left = paused ? "Paused" : a.eta !== null ? lasts(a.eta) : "";
  label.textContent = paused ? `Paused at ${pct}%` : `Downloading ${pct}%`;
  label.parentElement.classList.toggle("still", paused);
  label.previousSibling.firstChild.style.width = pct + "%";
  const speed = a.speed === null ? "Measuring the speed…" : a.speed < 1024 ? "No data coming in right now"
    : a.speed >= 2 ** 20 ? (a.speed / 2 ** 20).toFixed(1) + " MB/s" : Math.round(a.speed / 1024) + " KB/s";
  text.replaceChildren([`${size(a.got)} of ${size(a.size)}`, !paused && speed].filter(Boolean).join("  ·  "),
    !paused && left ? h("span", {class: "wide-only"}, "  ·  " + left) : "");
  document.getElementById("left").textContent = left;
}

function active(a, cancel, hold) {
  const pct = a.size ? Math.min(100, Math.floor(a.got * 100 / a.size)) : 0;
  const importing = a.stage === "importing";
  const step = (label, full, now) => {
    const fill = h("i", {}); fill.style.width = full + "%";
    return h("div", {class: now && "now"}, h("div", {class: "bar"}, fill), h("span", {id: now && "pct"}, label));
  };
  const doing = {waiting: "Waiting for the storage", downloading: `Downloading ${pct}%`, importing: "Downloaded"}[a.stage] || "Starting";
  return h("section", {class: "hero", "aria-label": "Now"}, poster(a.poster, "big"),
    h("div", {class: "title"}, h("h2", {}, a.label || a.name), a.label && h("div", {class: "file"}, a.name)),
    h("div", {class: "left", id: "left"}), h("div", {class: "to"}, pill(a.app, kindOf(a.app, a.poster?.app))),
    h("div", {class: "flow"}, step("Received", 100), step(doing, importing ? 100 : pct, !importing),
      step("Match", importing ? 100 : 0), step("Import", 0, importing)),
    h("div", {id: "rate"}, size(a.size)),
    h("div", {class: "acts"}, hold, ib("close", ["Cancel", "Cancel this download"], {disabled: importing, onclick: cancel})));
}

// ---------------------------------------------------------------- history

let wanted = "", unrolled = null;          // what is typed in the search box, and the row that shows its file name
const ROWS = 100;                          // drawn at first, as thousands at once are slow on a phone. Scrolling adds more
let rows = ROWS;
const further = new IntersectionObserver((seen) => { if (seen.some((x) => x.isIntersecting)) { rows *= 2; shown = ""; draw(); } });

let sizing = null, fewer = null;           // the number typed for how many to keep, while that is open, and a smaller one to confirm

function howMany() {
  const have = state.history.length, n = (x) => x.toLocaleString();
  const save = (count) => act(async () => { await api("keep", {count}); sizing = fewer = null; shown = ""; }, count === 1 ? "History keeps only the last video now." : `History keeps the last ${n(count)} videos now.`);
  const box = h("input", {id: "keep", type: "number", inputmode: "numeric", min: "1", max: String(state.most), step: "1", required: true, value: sizing,
    oninput: (e) => { sizing = e.target.value; if (fewer) { fewer = null; shown = ""; draw(); } }});
  return h("form", {class: "panel", onsubmit: (e) => {
    e.preventDefault();
    const count = Number(sizing);
    if (count < have) { fewer = count; shown = ""; draw(); } else save(count);
  }}, h("label", {for: "keep"}, `How many videos to keep, up to ${n(state.most)}`),
    h("div", {class: "count"}, box, says(h("button", {type: "submit", class: "ib main"}), "save", "Save")),
    fewer && sure(`Remove the oldest ${n(have - fewer)} from History? Your movies and episodes stay where they are.`, "trash", ["Remove oldest", `Yes, keep only the last ${n(fewer)}`],
      () => save(fewer), "Cancel", () => { fewer = null; }),
    h("p", {class: "soft"}, `${n(have)} listed now. When the list is full, the oldest drops off. The totals still count every import.`));
}

function history() {
  const words = wanted.toLowerCase().split(/\s+/).filter(Boolean), typing = document.activeElement?.id === "find", counting = document.activeElement?.id === "keep";
  const list = state.history.filter((x) => (filter === "All" || x.kind === (filter === "Movies" ? "radarr" : "sonarr")) &&
    words.every((w) => `${x.title} ${x.file} ${x.app}`.toLowerCase().includes(w)));
  const t = state.totals, all = t.radarr + t.sonarr, many = (n, one) => `${n.toLocaleString()} ${one}${n === 1 ? "" : "s"}`;
  const search = h("input", {id: "find", type: "search", value: wanted, "aria-label": "Search in History", placeholder: "Search titles and file names",
    oninput: (e) => { wanted = e.target.value; rows = ROWS; shown = ""; draw(); }});
  const days = new Map();
  for (const x of list.slice(0, rows)) { const d = day(new Date(x.at * 1000)); days.set(d, [...(days.get(d) || []), x]); }
  const row = (x) => {
    const id = x.at + x.title, open_ = unrolled === id;
    const again = (style) => ib("again", ["Download again", `Download ${x.title} again`], {onclick: (e) => { e.currentTarget.disabled = true; act(() => api("again", {at: x.at, title: x.title}),
      `Getting ${x.title} again. If you have a file for it by then, it waits under Attention.`).then(() => { shown = ""; draw(); up(); }); }}, "plain " + style);
    return h("div", {class: x.result ? "past off" : "past"}, h("div", {class: "entry"},
      h("button", {type: "button", "aria-expanded": String(open_), "data-tip": x.file || null, onclick: () => { unrolled = open_ ? null : id; shown = ""; draw(); }},
        h("strong", {}, x.title), h("span", {class: "how soft"}, x.how), h("span", {class: "at soft"}, clock(new Date(x.at * 1000))), h("span", {class: "fold soft"}, icon(open_ ? "up" : "down", 15)),
        h("span", {class: "to"}, pill(x.app, x.kind))), again("beside")),
      open_ && h("div", {class: "original"}, h("div", {class: "words"}, h("div", {class: "soft"}, "Original file"), h("div", {class: "file"}, x.file || "Not known")), again("within")));
  };
  const more = list.length > rows && h("p", {class: "soft"}, `${rows.toLocaleString()} of ${list.length.toLocaleString()} shown. Scroll down for more.`);
  body(all > 0 && h("p", {class: "soft totals"}, [many(t.radarr, "movie"), many(t.sonarr, "episode"),
      t.bytes > 0 && size(t.bytes) + (t.since ? " since " + new Date(t.since * 1000).toLocaleDateString([], {month: "short", day: "numeric", ...(new Date(t.since * 1000).getFullYear() !== new Date().getFullYear() && {year: "numeric"})}) : "")]
      .filter(Boolean).join("  ·  ")),
    h("div", {class: "find"}, state.history.length > 0 && h("div", {class: "search"}, icon("search", 18), search),
      h("div", {class: "sorts"}, h("div", {class: "tabs", role: "group", "aria-label": "Show"}, ["All", "Movies", "Episodes"].map((f) =>
        h("button", {type: "button", "aria-pressed": String(filter === f), onclick: () => { filter = f; rows = ROWS; shown = ""; draw(); }}, f))),
        ib("pencil", ["History size", "Choose how many videos to keep"], {"aria-expanded": String(sizing !== null), onclick: () => { sizing = sizing === null ? String(state.keep) : null; fewer = null; shown = ""; draw(); document.getElementById("keep")?.select(); }}))),
    sizing !== null && howMany(),
    list.length ? [...days].map(([d, xs]) => h("section", {class: "day"}, h("h2", {}, d), xs.map(row)))
      : h("p", {class: "empty"}, state.history.length ? "Nothing matches." : "Nothing here yet. Videos you import, cancel or dismiss are listed here."),
    more, !more && state.history.length >= state.keep && h("p", {class: "soft"}, `The last ${state.keep.toLocaleString()} videos are listed. The totals count every import.`));
  further.disconnect();
  if (more) further.observe(more);
  if (typing) { search.focus(); search.setSelectionRange(wanted.length, wanted.length); }
  if (counting) document.getElementById("keep")?.focus();
}

// ---------------------------------------------------------------- needs attention

const appOf = (id) => state.apps.find((a) => a.id === id);
const thing = (app) => app && app.kind === "sonarr" ? "episode" : "movie";
const has = (x) => x.has_file ? "Already has a file" : "No file yet";

function attention() {
  if (picker && !state.attention.some((a) => a.id === picker.id && !a.busy)) picker = null;
  if (!state.attention.length) return body(h("p", {class: "empty"}, "All clear. Videos that need a decision from you wait here."));
  const cards = new Map();          // episodes of one show that need the same answer share a card
  for (const a of state.attention) {
    const key = a.group && !a.busy && !apart.has(a.group) ? a.group : a.id;
    cards.set(key, [...(cards.get(key) || []), a]);
  }
  body([...cards.values()].map(card));
  if (picker) drawPicker();
}

const apart = new Set();            // groups a person chose to handle one by one

function card(list) {
  const a = list[0], ids = list.map((x) => x.id), n = ids.length, files = list.filter((x) => x.downloaded).length;
  const open_ = picker && ids.includes(picker.id) ? picker : null;
  if (open_) open_.ids = ids;
  const home = appOf(a.app) || state.apps.find((x) => x.kind === a.kind) || state.apps[0];
  const same = (mode) => open_ && open_.mode === mode;
  const button = (name, text, mode, style) => home && ib(same(mode) ? "up" : name, same(mode) ? "Close" : text, {"aria-expanded": String(!!same(mode)),
    onclick: () => { picker = same(mode) ? null : panel(a, home.id, mode, ids); attention(); }}, style);
  const have = a.reason === "have" && a.match, first = a.reason === "missing" ? "add" : "pick";
  // The title is right below, so the reason doesn't have to say it again
  const absent = a.reason === "missing" && a.why.startsWith(a.guess + " isn't in ") && a.why.slice(a.guess.length + 6);
  const why = have && a.why === `You already have ${a.match.label}. Telegarr never replaces a file by itself.` ? "You already have it" : absent ? "Not" + absent.replace(/\.$/, "") : a.why;
  const year = a.kind === "radarr" && [...a.name.matchAll(/[ ._([]((?:19|20)\d\d)(?=[ ._)\]])/g)].at(-1)?.[1];
  const title = n > 1 ? `${a.guess}: ${n} episodes` : have ? a.match.label : a.guess ? a.guess + (year ? ` (${year})` : "") : a.name;
  const replacing = open_ && open_.mode === "replace";
  return h("section", {class: "ask"}, a.poster && h("div", {class: "glow", "aria-hidden": "true"}, h("img", {alt: "", src: "/api/poster?" + new URLSearchParams(a.poster), onerror: (e) => e.currentTarget.remove()})),
    poster(a.poster, "big"),
    h("div", {class: "words"}, h("div", {class: "why"}, icon("attention", 16), h("span", {}, why)), h("h2", {}, title), n === 1 && h("div", {class: "file"}, a.name)),
    h("div", {class: "rest"},
      n > 1 && h("details", {open: opened.has(a.group), ontoggle: (e) => { opened[e.currentTarget.open ? "add" : "delete"](a.group); }},
        h("summary", {}, "Show the files"), h("ul", {}, [...list].reverse().map((x) => h("li", {}, x.name)))),
      a.found && h("div", {class: "good"}, a.found.title + (a.found.year ? ` (${a.found.year})` : "") +
        (a.found.in_library ? " is in your library now. Try again to import it." : " can be added now.")),
      a.unlisted && h("div", {class: "soft"}, "Telegarr looks again every 6 hours, and imports it once it's listed." + (a.looked ? ` Last looked: ${when(a.looked)}.` : "")),
      a.watch && h("div", {class: "soft"}, `Looking for “${a.watch.q}” once a day. Last looked: ${a.watch.last ? when(a.watch.last) : "not yet"}.`),
      have && h("div", {class: "versus"},
        h("div", {}, h("div", {class: "soft"}, "You have"), h("strong", {}, a.match.current || "A file Telegarr can't read the details of")),
        h("div", {}, h("div", {class: "soft"}, "This one"), h("strong", {}, a.new))),
      a.reason === "where" && !a.busy && h("div", {class: "acts"}, a.options.filter((o) => appOf(o.app)).map((o) =>
        h("button", {class: "send", type: "button", "data-tip": `Send to ${appOf(o.app).name}`,
          onclick: () => { picker = {...panel(a, o.app, "send", ids), pick: n > 1 ? {show: o.ids.show, all: true} : {...o.ids, label: o.label, has_file: o.has_file, current: o.current}}; send(picker, false); }},
        pill(appOf(o.app).name, appOf(o.app).kind), n === 1 && o.has_file ? h("span", {class: "soft"}, "has a file") : ""))),
      a.busy ? h("p", {class: "good"}, "Importing…") : !replacing && h("div", {class: "acts"},
        have && ib("check", ["Keep mine", n > 1 ? "Keep the files you have" : "Keep the file you have"], {onclick: () => leave(a, home, ids, files)}, "main"),
        have && appOf(a.match.app) ? [ib("swap", ["Replace", "Replace your file with this one"], {onclick: () => {
          picker = {...panel(a, a.match.app, "replace", ids), pick: {...a.match.ids, label: a.match.label, current: a.match.current}, confirm: true}; attention();
        }}, "red"), button("search", ["Pick another", "Choose another title"], "pick")]
          : first === "add" ? [button("plus", home && `Add to ${home.name}`, "add", "main"), button("library", ["Pick from library", "Choose from your library"], "pick")]
            : [button(a.reason === "where" ? "library" : "search", "Pick " + (n > 1 ? "show" : thing(home)), "pick", a.reason !== "where" && !have ? "main" : ""), button("plus", ["Add new", "Add a new title"], "add")],
        a.reason === "missing" && home && (a.watch
          ? ib("unclock", ["Stop checking", "Stop checking every day"], {onclick: () => act(() => api("watch", {ids, on: false}), "Stopped looking.")})
          : !a.found && ib("clock", ["Check daily", "Keep checking once a day"], {onclick: () => keepChecking(ids, home, a.guess)})),
        ib("again", "Try again", {onclick: () => act(() => api("retry", {ids}), "Trying again.")}),
        n > 1 && ib("split", ["Split up", "Handle them one by one"], {onclick: () => { apart.add(a.group); picker = null; attention(); }}),
        !have && ib("close", n > 1 ? "Dismiss all" : "Dismiss", {onclick: () => leave(a, home, ids, files)})),
      open_ && open_.mode === "dismiss" && dismissBox(ids, files),
      open_ && !["send", "dismiss"].includes(open_.mode) && h("div", {class: replacing ? "" : "picker", id: "picker"}),
      open_ && open_.mode === "send" && open_.confirm && h("div", {id: "picker"})));
}

const opened = new Set();

// Off the list. A file that was already downloaded gets its own question
function leave(a, home, ids, files) {
  if (!files) return act(() => api("dismiss", {ids}), "Removed from this list.");
  picker = picker?.mode === "dismiss" && picker.id === a.id ? null : {...panel(a, home?.id, "dismiss", ids), files};
  attention();
}

function dismissBox(ids, files) {
  const go = (name, label, style, remove, done) => ib(name, label, {onclick: () => { picker = null; act(() => api("dismiss", {ids, delete: remove}), done); }}, style);
  return h("div", {class: "panel alert", role: "alert"},
    h("strong", {class: "warn"}, files === 1 ? "The video is already downloaded. Delete the file too?" : `${files} videos are already downloaded. Delete the files too?`),
    h("p", {}, "The bin deletes it from Telegarr's download folder, never from your library. The check leaves it there."),
    h("div", {class: "acts"}, go("trash", ["Delete download", files === 1 ? "Delete the downloaded file" : "Delete the downloaded files"], "red", true, "Removed from this list, and the download is deleted."),
      go("check", ["Keep download", files === 1 ? "Leave the file in the folder" : "Leave the files in the folder"], "", false, "Removed from this list. The download is still in the folder.")));
}

function keepChecking(ids, app, q) {
  return act(async () => {
    const out = await api("watch", {ids, app: app.id, q, on: true});
    tell(out.found ? `${app.name} can find it already.` : `OK. Telegarr looks for “${q}” in ${app.name} once a day and alerts you when it's there.`);
  });
}

const panel = (a, app, mode, ids) => ({id: a.id, ids, app, mode, q: a.found?.title || a.watch?.q || a.guess, new: a.new, downloaded: a.downloaded, results: null});

// Take the video as what was picked. The server says no when that would replace a file, unless replace is true
async function send(p, replace) {
  const {label, has_file, current, ...ids} = p.pick;
  try {
    const out = p.pick.all ? await api("show", {ids: p.ids, app: p.app, show: p.pick.show})
      : await api("pick", {id: p.id, app: p.app, ...ids, replace});
    done(out);
  } catch (e) {
    if (e.have) {
      p.confirm = true; p.pick.current = e.have.current;
      if (picker === p) attention();
      return;
    }
    if (picker === p && p.mode === "send") picker = null;
    if (e.message !== "signed out") tell(e.message, true);
  }
  refresh();
}

function done(out) {
  picker = null; shown = "";
  tell(out.count ? `Got it: ${out.count} episodes of ${out.label}. Each one finds its own place.` : out.queued ? `Got it: ${out.label}. It's in the queue.` : `Importing as ${out.label}.`);
  up();
}

let searching = 0, typing = null;
async function find() {
  const mine = ++searching, p = picker;
  if (p.mode === "add" && !p.setup) api("choices?app=" + encodeURIComponent(p.app)).then((x) => { p.setup = x; if (picker === p) drawChoices(); },
    (e) => { p.error = e.message; if (picker === p) drawChoices(); });
  try {
    const found = await api(`${p.mode === "add" ? "lookup" : "library"}?app=${encodeURIComponent(p.app)}&q=${encodeURIComponent(p.q)}`);
    if (mine === searching && picker === p) { p.results = found; p.error = null; drawChoices(); }
  } catch (e) { if (mine === searching && picker === p) { p.results = []; p.error = e.message; drawChoices(); } }
}

function drawPicker() {
  const p = picker, el = document.getElementById("picker"), app = appOf(p.app);
  if (!el || !app) return;
  const homes = p.ids.length > 1 ? state.apps.filter((x) => x.kind === "sonarr") : state.apps;
  if (p.confirm) return el.replaceChildren(replaceBox(p, app));
  const clear = {pick: null, show: null, episodes: null, key: null, folder: null, error: null};
  el.replaceChildren(
    homes.length > 1 ? h("div", {class: "tabs", role: "group", "aria-label": "Where"}, homes.map((x) =>
      h("button", {type: "button", "aria-pressed": String(x.id === p.app), onclick: () => {
        Object.assign(p, clear, {app: x.id, setup: null, form: null, results: null}); drawPicker(); }}, x.name))) : "",
    h("label", {}, p.mode === "add" ? `Find a new ${app.kind === "sonarr" ? "show" : "movie"} for ${app.name}` : `Search what's in ${app.name}`,
      h("input", {type: "search", value: p.q, oninput: (e) => {
        Object.assign(p, clear, {q: e.target.value});
        clearTimeout(typing); typing = setTimeout(find, p.mode === "add" ? 600 : 250);
      }})), h("div", {id: "choices"}));
  drawChoices();
  if (!p.results && !p.show) find();
}

function choice(label, extra, on, pick, style = "soft", of) {
  if (of !== undefined) return h("button", {class: "choice pic", type: "button", "aria-pressed": String(on), onclick: pick},
    poster(of), h("span", {class: "words"}, h("span", {}, label), extra && h("span", {class: style}, extra)), on && h("span", {class: "good"}, icon("check")));
  return h("button", {class: "choice", type: "button", "aria-pressed": String(on), onclick: pick},
    h("span", {}, label), extra && h("span", {class: style}, extra));
}

async function openShow(p, show) {
  Object.assign(p, {show, episodes: null, pick: null}); drawChoices();
  try { p.episodes = await api(`episodes?app=${encodeURIComponent(p.app)}&show=${show.id}`); } catch (e) { p.error = e.message; }
  if (picker === p) drawChoices();
}

function drawChoices() {
  const el = document.getElementById("choices"), p = picker, app = p && appOf(p.app);
  if (!el || !app) return;
  const scroll = el.querySelector(".list")?.scrollTop || 0;
  const titled = (m) => m.title + (m.year ? ` (${m.year})` : "");
  const choose = (pick) => () => { p.pick = pick; drawChoices(); };
  const many = p.ids.length > 1;
  let list, below = "";
  if (p.error) list = h("p", {class: "bad"}, p.error);
  else if (!p.results && !p.show || p.show && !p.episodes) list = h("p", {class: "soft"}, "Looking…");
  else if (p.show) list = p.episodes.length ? p.episodes.map((e) =>
    choice(`${e.label} ${e.title}`, [e.aired, has(e)].filter(Boolean).join(", "), p.pick?.episodes[0] === e.id,
      choose({show: p.show.id, episodes: [e.id], label: `${p.show.title} ${e.label}`, has_file: e.has_file})))
    : [h("p", {class: "soft"}, `${app.name} has no episodes for it yet. That can take a minute for a new show.`),
      h("div", {class: "acts"}, ib("again", "Refresh", {onclick: () => openShow(p, p.show)}))];
  else if (p.mode === "add") {
    list = p.results.length ? p.results.map((m) => choice(titled(m), m.in_library ? "Already in your library" : m.overview, p.key?.key === m.key, () => {
      if (!m.in_library) p.key = m;
      else if (many) { p.key = null; p.pick = {show: m.in_library, label: titled(m), all: true}; }
      else if (app.kind === "sonarr") { p.key = null; return openShow(p, {id: m.in_library, title: m.title}); }
      else { p.key = null; p.pick = {movie: m.in_library, label: titled(m)}; }
      if (!m.in_library) p.pick = null;
      drawChoices();
      if (p.key || p.pick) document.getElementById("choices").lastElementChild.scrollIntoView({block: "nearest", behavior: "smooth"});
    }, m.in_library ? "soft" : "soft about", m.in_library ? {app: p.app, id: m.in_library} : m.poster ? {app: p.app, new: m.key} : null)) : h("p", {class: "soft"}, p.q.trim() ? "Nothing found. Try another spelling." : "Type a title.");
    const it = state.attention.find((x) => x.id === p.id), q = p.q.trim();
    if (it && it.reason === "missing" && !p.key && !p.pick && q && it.watch?.q !== q) below = h("div", {class: "row"},
      h("span", {class: "soft"}, `Not there yet? Telegarr can look for “${q}” once a day.`), ib("clock", ["Check daily", `Keep checking for “${q}”`], {onclick: () => { picker = null; keepChecking(p.ids, app, q); }}));
    if (p.key) below = addForm(p, app, titled(p.key));
  }
  else if (!p.results.length) list = h("div", {class: "row"}, h("p", {class: "soft"}, "Not in your library. You can add it as a new title."),
    ib("plus", ["Search new", "Look for new titles"], {onclick: () => { p.mode = "add"; p.results = null; attention(); }}, "main"));
  else list = p.results.map((m) => app.kind === "radarr"
    ? choice(titled(m), has(m), p.pick?.movie === m.id, choose({movie: m.id, label: titled(m), has_file: m.has_file}), "soft", {app: p.app, id: m.id})
    : many ? choice(titled(m), "", p.pick?.show === m.id, choose({show: m.id, label: titled(m), all: true}), "soft", {app: p.app, id: m.id})
      : choice(titled(m), "Show episodes", false, () => openShow(p, m), "soft", {app: p.app, id: m.id}));
  if (p.pick) {
    const text = p.pick.all ? `Use ${p.pick.label} for all ${p.ids.length}` : (p.downloaded ? "Import as " : "Download as ") + p.pick.label;
    below = h("div", {class: "row"}, h("strong", {}, text), ib(p.downloaded ? "check" : "download", [p.pick.all ? "Use for all" : p.downloaded ? "Import" : "Download", text], {onclick: async (e) => {
      e.currentTarget.disabled = true; await send(p, false);
    }}, "main"));
  }
  el.replaceChildren(
    p.show ? h("div", {class: "row"}, h("strong", {}, p.show.title), ib("back", ["Back", "Back to all shows"], {onclick: () => {
      Object.assign(p, {show: null, episodes: null, pick: null, error: null}); drawChoices(); if (!p.results) find();
    }}, "plain")) : "",
    Array.isArray(list) ? h("div", {class: "list"}, list) : list, below);
  const again = el.querySelector(".list"); if (again) again.scrollTop = scroll;
}

function select(label, options, value) {
  const s = h("select", {}, options.map(([v, text]) => h("option", {value: String(v)}, text)));
  if (options.some(([v]) => String(v) === String(value))) s.value = String(value);
  return [s, h("label", {}, label, s)];
}

// The end of a path is what tells folders apart: "Movies", or "Kids/Movies" when there are two of those
function folderName(path, folders) {
  const parts = (x) => x.split(/[\\/]/).filter(Boolean), mine = parts(path);
  for (let n = 1; n < mine.length; n++) {
    const end = mine.slice(-n).join("/");
    if (folders.filter((f) => parts(f.path).slice(-n).join("/") === end).length === 1) return end;
  }
  return path;
}

function addForm(p, app, label) {
  if (!p.setup) return h("p", {class: "soft"}, "Looking up your folders…");
  const {folders, profiles, presets} = p.setup, show = app.kind === "sonarr";
  if (!folders.length) return h("p", {class: "bad"}, `${app.name} has no root folder yet. Add one there first.`);
  if (folders.length === 1) p.folder = folders[0].path;
  const f = p.form ||= {profile: remembered("profile-" + app.id), monitor: "none", type: "standard", tags: [], made: [], typed: "",
    preset: (presets.find((x) => x.id === remembered("preset-" + app.id)) || presets[0])?.id};
  const add = async (how, b) => {
    b.disabled = true; tell(`Adding ${label}…`);
    try {
      const out = await api("add", {ids: p.ids, app: p.app, key: p.key.key, title: p.key.title, ...how});
      if (!out.show) { done(out); return refresh(); }
      tell(`Added ${label}. Which episode is this?`);
      if (picker === p) { Object.assign(p, {mode: "pick", key: null, results: null}); const show = {id: out.show, title: label}; attention(); openShow(p, show); }
    } catch (e) {
      if (e.have) { picker = null; await refresh(); return tell(`You already have ${e.have.label}.`, true); }
      if (e.message !== "signed out") tell(e.message, true);
      if (picker === p) drawChoices();
    }
  };
  // Presets: one press adds the title. Every detail is shown before that
  const preset = presets.find((x) => x.id === f.preset);
  const chips = presets.length > 0 && h("div", {class: "stackish"}, h("strong", {}, "Preset"), h("div", {class: "tagged", role: "group", "aria-label": "Preset"}, presets.map((x) =>
    h("button", {type: "button", class: "tag", "aria-pressed": String(x === preset), onclick: () => { f.preset = x.id; drawChoices(); }}, x === preset && icon("check", 16), x.name))));
  const fact = (name, value, more) => h("div", {}, h("div", {class: "soft"}, name), h("strong", {}, value), more && h("div", {class: "file"}, more));
  const note_ = h("p", {class: "soft"}, `Telegarr only adds it. It never asks ${app.name} to search.`);
  const watch = show ? [["none", "Don't look for more episodes"], ["future", "Get new episodes"], ["all", "Get every episode"]]
    : [["none", "Don't look for other copies"], ["movie", "Look for better copies"]];
  if (preset) return h("div", {class: "panel"}, chips,
    h("div", {class: "facts"}, fact("Folder", folders.some((x) => x.path === preset.folder) ? folderName(preset.folder, folders) : preset.folder, preset.folder),
      fact("Quality", profiles.find((y) => y.id === preset.profile)?.name || "Not there any more"), fact("Tags", preset.tags.join(", ") || "None"),
      fact("Afterwards", watch.find((x) => x[0] === preset.monitor)?.[1] || preset.monitor)),
    note_, h("div", {class: "acts"}, ib("download", ["Add", "Add " + label], {onclick: (e) => {
      remember("preset-" + app.id, preset.id); add({folder: preset.folder, profile: preset.profile, monitor: preset.monitor, series_type: preset.type, tags: preset.tags}, e.currentTarget);
    }}, "main"), ib("pencil", ["Edit", "Change the details"], {onclick: () => {
      p.folder = folders.some((x) => x.path === preset.folder) ? preset.folder : p.folder;
      Object.assign(f, {preset: null, profile: String(preset.profile), monitor: preset.monitor, type: preset.type, tags: [...preset.tags], made: preset.tags.filter((t) => !p.setup.tags.includes(t))}); drawChoices();
    }})));

  const [profile, profileL] = select("Quality profile", profiles.map((x) => [x.id, x.name]), f.profile);
  const [monitor, monitorL] = select("Afterwards", watch, f.monitor);
  const [type, typeL] = select("Kind of show", [["standard", "Standard"], ["daily", "Daily, named by date"], ["anime", "Anime"]], f.type);
  const keep = () => Object.assign(f, {profile: profile.value, monitor: monitor.value, type: type.value});
  for (const x of [profile, monitor, type]) x.addEventListener("change", keep);
  // Tags: the app's own ones to tap, and new ones to type. Both apps only take a-z, 0-9 and dashes in new tags
  const tags = h("div", {class: "tagged", role: "group", "aria-label": "Tags"});
  const chosen = h("span", {class: "soft"});
  const drawTags = () => (chosen.textContent = f.tags.length ? "Chosen: " + f.tags.join(", ") : "Optional", tags).replaceChildren(...[...p.setup.tags, ...f.made].map((t) =>
    h("button", {type: "button", class: "tag", "aria-pressed": String(f.tags.includes(t)), onclick: () => {
      f.tags = f.tags.includes(t) ? f.tags.filter((x) => x !== t) : [...f.tags, t]; drawTags();
    }}, t)));
  const make = () => {
    const text = f.typed.trim().toLowerCase(), known = [...p.setup.tags, ...f.made].find((t) => t.toLowerCase() === text);
    const t = known || text.replace(/[\s_]+/g, "-");
    if (!known && !/^[a-z0-9-]{1,50}$/.test(t)) { tell("A new tag can only have the letters a to z, numbers and dashes.", true); return false; }
    if (!known && !f.made.includes(t)) f.made.push(t);
    if (!f.tags.includes(t)) f.tags.push(t);
    f.typed = fresh.value = ""; drawTags();
    return true;
  };
  const [fresh, freshL] = field("New tag", f.typed, {maxlength: "50", autocapitalize: "none", enterkeyhint: "done",
    oninput: (e) => { f.typed = e.target.value; }, onkeydown: (e) => { if (e.key === "Enter" && f.typed.trim()) { e.preventDefault(); make(); } }});
  drawTags();
  const mine = () => ({folder: p.folder, profile: Number(f.profile), monitor: f.monitor, series_type: f.type, tags: f.tags});
  const go = ib("download", p.folder ? ["Add", "Add " + label] : ["Pick a folder", "Pick a folder first"], {disabled: !p.folder, onclick: () => {
    if (f.typed.trim() && !make()) return;
    keep(); remember("profile-" + app.id, f.profile); add(mine(), go);
  }}, "main");
  // What's chosen here can be kept as a new preset
  const [called, calledL] = field("Name for a preset", f.called || "", {maxlength: "40", placeholder: "Such as: Family movie", oninput: (e) => { f.called = e.target.value; }});
  const saver = ib("save", "Save preset", {onclick: async () => {
    if (!p.folder) return tell("Choose a folder first.", true);
    if (f.typed.trim() && !make()) return;
    keep(); saver.disabled = true;
    try {
      const made = await api("presets", {app: p.app, name: called.value, ...mine()});
      p.setup.presets = [...p.setup.presets.filter((x) => x.name.toLowerCase() !== made.name.toLowerCase()), made]; f.called = ""; f.preset = made.id;
      tell(`Saved as “${made.name}”. Next time, one press adds a title this way.`);
      if (picker === p) drawChoices();
    } catch (e) { if (e.message !== "signed out") tell(e.message, true); }
    saver.disabled = false;
  }});
  return h("div", {class: "panel"}, chips,
    folders.length > 1 && h("div", {class: "stackish"}, h("strong", {}, "Folder"), h("div", {class: "list"}, folders.map((x) =>
      choice(folderName(x.path, folders), [x.path, x.free && `${Math.round(x.free / 2 ** 30).toLocaleString()} GB free`].filter(Boolean).join("  ·  "), p.folder === x.path, () => { keep(); p.folder = x.path; drawChoices(); })))),
    h("div", {class: "grid"}, profileL, monitorL, show && typeL),
    h("div", {class: "stackish"}, h("strong", {}, "Tags"), chosen, tags, h("div", {class: "newtag"}, freshL,
      ib("plus", "Add tag", {onclick: () => { if (f.typed.trim()) make(); fresh.focus(); }}))),
    note_, h("div", {class: "acts"}, go, !p.folder && h("span", {class: "soft"}, "Choose a folder first.")),
    h("details", {open: !!f.called}, h("summary", {}, "Keep these choices as a preset"), h("div", {class: "newtag"}, calledL, saver)));
}

function replaceBox(p, app) {
  if (p.asked !== p.app) {
    p.asked = p.app; p.bin = null;
    api("recycles?app=" + encodeURIComponent(p.app)).then((x) => { p.bin = x; if (picker === p) drawPicker(); }, () => {});
  }
  return h("div", {class: "panel alert risk", role: "alert"},
    h("strong", {class: "bad"}, `Replace your file for ${p.pick.label}?`),
    h("p", {}, [p.pick.current && `You have: ${p.pick.current}.`, `This one: ${p.new}.`].filter(Boolean).join(" ")),
    h("p", {class: p.bin && !p.bin.bin && "bad"}, !p.bin ? `${app.name} will remove the file you have now and use this one. You can only get it back if ${app.name} has a Recycling Bin set.`
      : p.bin.bin ? `${app.name} moves the file you have now to its Recycling Bin${p.bin.days ? ` and keeps it for ${p.bin.days} days` : ""}, and uses this one.`
        : `${app.name} has no Recycling Bin, so the file you have now is deleted for good. You can set one in ${app.name} first, under Settings > Media Management.`),
    h("p", {class: "soft"}, "The check keeps your file. The red arrows replace it."),
    h("div", {class: "acts"}, ib("check", ["Keep mine", "Keep the file you have"], {onclick: () => { picker = null; attention(); }}, "main"),
      ib("swap", p.downloaded ? ["Replace", "Yes, replace your file"] : ["Download and replace", "Yes, download this one and replace your file"], {onclick: async (e) => { e.currentTarget.disabled = true; await send(p, true); }}, "red")));
}

// ---------------------------------------------------------------- settings

function field(label, value, props) {
  const i = h("input", {type: "text", autocomplete: "off", spellcheck: "false", ...props});
  i.value = value;
  return [i, h("label", {}, label, i)];
}

function tick(label, on) {
  const i = h("input", {type: "checkbox"}); i.checked = on;
  return [i, h("label", {class: "check"}, i, label)];
}

function tester(run, label = "Test", busy = "Testing…") {
  const result = h("span", {role: "status"});
  return h("div", {class: "acts middle"}, ib("test", label, {onclick: async (e) => {
    const b = e.currentTarget; b.disabled = true; result.className = "soft"; result.textContent = busy;
    try { result.textContent = (await run()).message; result.className = "good"; }
    catch (err) { result.textContent = err.message; result.className = "bad"; }
    b.disabled = false;
  }}), result);
}

// Hides an app's fields while it is switched off
function follows(box, ...parts) {
  const set = () => parts.forEach((p) => { p.style.display = box.checked ? "" : "none"; });
  box.addEventListener("change", set); set();
}

const post = async (work) => { try { await work(); } catch (e) { if (e.message !== "signed out") tell(e.message, true); return false; } return true; };

// Gets what a page needs, and says so while that takes a moment. Nothing comes back once another page is open
async function load(path, ...from) {
  body(h("p", {class: "soft"}, "Loading…"));
  try { const got = await Promise.all(from.map((x) => api(x))); return at(path) ? got : null; }
  catch (e) { if (at(path)) tell(e.message, true); return null; }
}

// Settings and System on a phone: a button for each part, with what matters most about it
async function land() {
  const here = page, notes = {
    apps: listed(state.apps.map((a) => a.name)) || "Add your Radarr or Sonarr", downloads: "Free space and download hours", titles: "Presets and remembered names",
    telegram: state.connected ? `Watching “${state.channel}”` : "Not connected", connect: "Discord and Home Assistant alerts", general: "Theme, log level, backup, sign out",
    status: "Everything is connected", events: "What happened lately", files: "For when something goes wrong"};
  const down = [!state.connected && "Telegram", ...state.apps.filter((a) => a.ok === false).map((a) => a.name)].filter(Boolean);
  if (down.length) notes.status = `${listed(down)} ${down.length > 1 ? "are" : "is"} offline`;
  const show = () => at(here) && body(h("div", {class: "cards"}, PARTS[here].map(([id, label]) => h("a", {class: "card", href: `#${here}/${id}`}, h("span", {class: "sign"}, icon(id, 21)),
    h("span", {class: "words"}, h("strong", {}, label), h("span", {class: (id === "status" && down.length) || (id === "telegram" && !state.connected) ? "bad" : "soft"}, notes[id])), icon("right")))));
  show();
  const many = (n, one) => `${n} ${one}${n === 1 ? "" : "s"}`;
  try {
    if (here === "settings") {
      const [s, c, names] = await Promise.all([api("settings"), api("connect"), api("names")]);
      notes.downloads = (s.hours.on ? `${s.hours.from} to ${s.hours.to}` : "At any time") + `, keeps ${s.min_free_gb} GB free`;
      notes.titles = `${many(s.presets.length, "preset")}, ${many(names.length, "remembered name")}`;
      const on = [c.discord.on && "Discord", c.homeassistant.on && "Home Assistant"].filter(Boolean);
      notes.connect = on.length ? `${listed(on)} alerts are on` : "Alerts are off";
    } else notes.files = many((await api("logs")).length, "file") + " to download";
    show();
  } catch { /* the short notes will do */ }
}

// ---------------- Telegram

function qr(rows) {
  const n = rows.length, svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  svg.setAttribute("viewBox", `-4 -4 ${n + 8} ${n + 8}`); svg.setAttribute("role", "img");
  svg.setAttribute("aria-label", "QR code to scan with Telegram"); svg.setAttribute("class", "qr");
  const path = document.createElementNS(svg.namespaceURI, "path");
  path.setAttribute("d", rows.map((r, y) => [...r].map((c, x) => c === "1" ? `M${x} ${y}h1v1h-1z` : "").join("")).join(""));
  svg.append(path);
  return svg;
}

function channels(list, save) {
  let pick = list.length === 1 ? list[0].id : null;
  const choices = h("div", {class: "list"}), go = ib("check", ["Use channel", "Watch this channel"], {}, "main");
  const [name, nameL] = field("Or make a new private channel", "Telegarr", {maxlength: "100"});
  const drawIt = () => {
    choices.replaceChildren(...list.map((c) => h("button", {class: "choice", type: "button", "aria-pressed": String(pick === c.id),
      onclick: () => { pick = c.id; drawIt(); }}, c.title)));
    go.disabled = pick === null;
  };
  drawIt();
  const send = (data) => async (e) => {
    const b = e.currentTarget; b.disabled = true;
    if (!await post(() => save(data()))) { b.disabled = false; return; }
    restarting = Date.now() + 20000;
    body(h("section", {class: "panel"}, h("h2", {}, "Your channel"), h("p", {role: "status"}, "Saved. Telegarr is starting again…")));
    setTimeout(async function back() {
      await refresh();
      if (state && state.connected && at("settings/telegram")) { await telegram(); tell(`Watching “${state.channel}”.`); }
      else if (Date.now() < restarting) setTimeout(back, 1500);
      else if (at("settings/telegram")) telegram();
    }, 3000);
  };
  go.addEventListener("click", send(() => ({id: pick})));
  return [list.length ? choices : h("p", {class: "soft"}, "This account has no private channel that you created yet."),
    list.length > 0 && h("div", {class: "acts"}, go), h("div", {class: "newtag"}, nameL,
      ib("plus", ["Create channel", "Make this channel and watch it"], {onclick: send(() => ({create: name.value}))})),
    h("p", {class: "soft"}, "A new channel starts fresh: older posts in it are ignored. Anything still queued or needing attention from another channel is cleared.")];
}

async function telegram() {
  body(h("p", {class: "soft"}, "Loading…"));
  let s, drawn = "";
  const mine = telegram.run = {};
  const here = () => telegram.run === mine && at("settings/telegram");
  while (true) {
    try { s = await api("telegram"); } catch (e) { if (here()) tell(e.message, true); return; }
    if (!here()) return;
    const now = JSON.stringify(s);
    if (now !== drawn) { drawn = now; drawTelegram(s); }
    if (s.stage !== "scan" && s.stage !== "password") return;
    await new Promise((done) => setTimeout(done, 1500));
    if (!here()) return;
  }
}

// For people who do this for the first time. docs/INSTALL.md has the same steps
function apiSteps() {
  return [h("h3", {}, "1. Get your api_id and api_hash"),
    h("p", {class: "soft"}, "They let your own copy of Telegarr connect to Telegram. They're free, and you only do this once."),
    h("ol", {class: "steps"},
      h("li", {}, "Open ", h("a", {href: "https://my.telegram.org/apps", target: "_blank", rel: "noopener noreferrer"}, "my.telegram.org/apps"),
        " and enter your phone number with the country code."),
      h("li", {}, "Type in the code you get. It comes as a message in your Telegram app, not as a text message."),
      h("li", {}, "If you see a menu, choose ", h("strong", {}, "API development tools"), "."),
      h("li", {}, "For ", h("strong", {}, "App title"), " and ", h("strong", {}, "Short name"),
        ", enter the same simple word: 5 to 32 letters, without spaces. Leave the URL empty, and pick any platform."),
      h("li", {}, "Press ", h("strong", {}, "Create application"), ", and copy ", h("strong", {}, "App api_id"), " and ", h("strong", {}, "App api_hash"), " into the boxes below.")),
    h("p", {class: "soft"}, "Does it only say ERROR? Try another word, turn off your VPN, or use a private window or another device. Keep the code and the api_hash to yourself."),
    h("h3", {}, "2. Sign in"),
    h("p", {class: "soft"}, "Enter both, then press the button for a QR code to scan with your phone.")];
}

function drawTelegram(s) {
  const cancel = ib("close", "Cancel", {onclick: async () => { await post(() => api("telegram/cancel", {})); telegram(); }});
  if (s.stage === "scan") return body(h("section", {class: "panel"}, h("h2", {}, "Scan to sign in"),
    h("ol", {}, h("li", {}, "Open Telegram on your phone."), h("li", {}, "Go to Settings > Devices > Link Desktop Device."),
      h("li", {}, "Scan this code.")), qr(s.qr),
    h("p", {class: "soft"}, "The code changes every 25 seconds. Reading this on that phone? Open this page on another screen."),
    h("div", {class: "acts"}, cancel)));
  if (s.stage === "password") return body(h("section", {class: "panel"}, h("h2", {}, "One more step"),
    h("p", {}, "Scanned. Your account has a Two-Step Verification password. Enter it in the terminal, not here:"),
    h("p", {}, h("code", {class: "command"}, "telegarr signin")),
    h("p", {class: "soft"}, "This page goes on by itself when that's done."), h("div", {class: "acts"}, cancel)));
  if (s.stage === "channel") return body(h("section", {class: "panel"}, h("h2", {}, "Your channel"),
    h("p", {class: "good"}, `Signed in as ${s.name}.`), h("p", {}, "Which channel will you forward videos to?"),
    channels(s.channels, (data) => api("telegram/finish", data)), h("div", {class: "acts"}, cancel)));

  const [id, idL] = field("api_id", s.api_id, {inputmode: "numeric"});
  const [hash, hashL] = field("api_hash", "", {type: "password", autocomplete: "new-password",
    placeholder: s.has_hash ? "Saved. Type a new one to change it" : "32 letters and digits"});
  const signIn = ib("qr", ["Get QR code", "Sign in with a QR code"], {onclick: async (e) => {
    const b = e.currentTarget; b.disabled = true;
    note = null; drawNote();
    if (await post(() => api("telegram/start", {api_id: id.value, api_hash: hash.value}))) telegram(); else b.disabled = false;
  }}, s.signed_in ? "" : "main");
  const switcher = h("div", {class: "picker"}); switcher.hidden = true;
  body(s.error && h("p", {class: "note error"}, s.error),
    s.signed_in && h("section", {class: "panel"}, h("h2", {}, "Your channel"),
      h("div", {class: "row"}, h("p", {}, `Signed in as ${s.account}, watching “${s.channel}”.`),
        ib("pencil", "Change channel", {onclick: async (e) => {
          const b = e.currentTarget; b.disabled = true;
          await post(async () => {
            const list = (await api("telegram/channels")).filter((c) => c.title !== s.channel);
            switcher.replaceChildren(...channels(list, (data) => api("telegram/channel", data)).flat().filter(Boolean));
            switcher.hidden = false;
          });
          b.disabled = switcher.hidden === false;
        }})), switcher),
    h("section", {class: "panel"}, h("h2", {}, s.signed_in ? "Use another account" : "Sign in to Telegram"),
      s.signed_in ? h("p", {class: "soft"}, "Your current sign-in keeps working until the new one is finished. Your saved API info works for any account.")
        : s.has_hash ? h("p", {class: "soft"}, "Your API info is saved. Press the button for a QR code to scan with your phone.") : apiSteps(),
      h("div", {class: "grid"}, idL, hashL), h("div", {class: "acts"}, signIn)));
}

// ---------------- alerts

async function connect() {
  const got = await load("settings/connect", "connect");
  if (!got) return;
  const [s] = got, forms = {};
  const [link, linkL] = field("Address to link to in alerts", s.link || location.origin, {inputmode: "url"});
  const section = (id, name, where) => {
    const c = s[id];
    const [on, onL] = tick(`Send alerts to ${name}`, c.on);
    const [url, urlL] = field("Webhook address", "", {type: "password", autocomplete: "new-password",
      placeholder: c.has_url ? "Saved. Paste a new one to change it" : where});
    const picks = Object.entries(s.triggers).map(([t, label]) => [t, ...tick(label, c.triggers.includes(t))]);
    const when = h("fieldset", {}, h("legend", {}, "Tell me about"), picks.map((p) => p[2]));
    const [user, userL] = field("Name to post as", c.username || "", {maxlength: "80", placeholder: "Leave empty to use the webhook's own name"});
    const [avatar, avatarL] = field("Avatar", c.avatar || "", {inputmode: "url", placeholder: "Web address of a picture, or empty for the webhook's own"});
    const look = id === "discord" && h("div", {class: "grid"}, userL, avatarL);
    const values = forms[id] = () => ({on: on.checked, url: url.value, triggers: picks.filter((p) => p[1].checked).map((p) => p[0]),
      ...(look && {username: user.value, avatar: avatar.value})});
    const test = tester(() => api("connect/test", {service: id, ...values(), link: link.value}), ["Send test", "Send a test alert"]);
    follows(on, urlL, ...(look ? [look] : []), when, test);
    return h("section", {class: "panel"}, h("h2", {}, name), onL, urlL, look, when, test);
  };
  body(section("discord", "Discord", "Server Settings > Integrations > Webhooks"),
    section("homeassistant", "Home Assistant", "http://192.0.2.10:8123/api/webhook/your-id"),
    h("section", {class: "panel"}, h("h2", {}, "Link"), linkL,
      h("p", {class: "soft"}, "Tapping an alert opens this address. It only works where you can reach Telegarr.")),
    h("div", {class: "acts"}, ib("save", ["Save", "Save the alerts"], {onclick: async (e) => {
      const b = e.currentTarget; b.disabled = true;
      try {
        await api("connect", {discord: forms.discord(), homeassistant: forms.homeassistant(), link: link.value});
        await connect(); tell("Alerts saved.");
      } catch (err) { tell(err.message, true); b.disabled = false; }
      up();
    }}, "main")));
}

// ---------------- apps, downloads and titles

async function settings() {
  const got = await load("settings/apps", "settings");
  if (!got) return;
  const [s] = got, list = h("div", {class: "lines"}, s.apps.map(appCard));
  const add = (kind) => {
    const base = kind === "radarr" ? "Radarr" : "Sonarr", used = s.apps.map((x) => x.name.toLowerCase());
    let name = base, n = 2;
    while (used.includes(name.toLowerCase())) name = `${base} ${n++}`;
    const card = appCard({kind, name, url: "", local_dir: "", app_dir: ""});
    list.append(card); card.querySelector("input").focus(); card.scrollIntoView({block: "nearest"});
  };
  const kinds = h("div", {class: "acts"}, ["radarr", "sonarr"].map((k) => { const name = k === "radarr" ? "Radarr" : "Sonarr";
    return h("button", {class: "send", type: "button", "data-tip": "Add " + name, onclick: () => { toggle(false); add(k); }}, pill(name, k)); }));
  const plus = ib("plus", "Add app", {onclick: () => toggle(kinds.hidden)}, "main");
  const toggle = (on) => { kinds.hidden = !on; says(plus, on ? "up" : "plus", on ? "Close" : "Add app"); plus.setAttribute("aria-expanded", String(on)); };
  toggle(!s.apps.length);
  body(h("section", {class: "panel"}, h("h2", {}, "Your apps"), s.apps.length ? "" : h("p", {class: "soft"}, "Add your Radarr or Sonarr to begin."), list,
    h("div", {class: "acts middle"}, plus, kinds),
    h("p", {class: "soft"}, "You can have several of each, such as one Sonarr for TV and one for anime. Telegarr finds out which one has the title.")));
}

async function downloads() {
  const got = await load("settings/downloads", "settings");
  if (!got) return;
  const [s] = got;
  const [free, freeL] = field("Free space to keep, in GB", s.min_free_gb, {type: "number", min: "0"});
  const [timed, timedL] = tick("Only start downloads at certain hours", s.hours.on);
  const [from, fromL] = field("From", s.hours.from, {type: "time"}), [to, toL] = field("Until", s.hours.to, {type: "time"});
  const times = h("div", {class: "stackish"}, h("div", {class: "grid"}, fromL, toL),
    h("p", {class: "soft"}, `Telegarr's clock says ${s.clock}. A download that has already started is finished.`));
  follows(timed, times);
  body(h("section", {class: "panel"}, h("div", {class: "grid"}, freeL), h("p", {class: "soft"}, "Downloads stop when there's less than this left."), timedL, times,
    h("div", {class: "acts"}, ib("save", "Save", {onclick: async (e) => {
      const b = e.currentTarget; b.disabled = true;
      if (await post(() => api("settings", {min_free_gb: Number(free.value || 0), hours: {on: timed.checked, from: from.value, to: to.value}}))) tell("Saved.");
      b.disabled = false;
    }}, "main"))));
}

async function titles() {
  const got = await load("settings/titles", "settings", "names");
  if (!got) return;
  const [s, names] = got;
  const line = (name, more, tip, work) => h("div", {class: "line plainly"}, h("div", {class: "words"}, h("strong", {}, name), h("div", {class: "soft"}, more)),
    ib("trash", tip, {onclick: async (e) => { const it = e.currentTarget.closest(".line"); if (await post(work)) it.remove(); }}, "plain"));
  body(h("section", {class: "panel"}, h("h2", {}, "Presets"),
      h("p", {class: "soft"}, "A folder, quality profile and tags under one name, to add titles with one press. You make them where you add a title."),
      s.presets.length > 0 && h("div", {class: "lines"}, s.presets.map((x) =>
        line(x.name, [s.apps.find((a) => a.id === x.app)?.name, x.folder, ...x.tags].filter(Boolean).join("  ·  "), ["Remove", `Remove “${x.name}”`], () => api("presets/delete", {id: x.id}))))),
    h("section", {class: "panel"}, h("h2", {}, "Remembered names"),
      h("p", {class: "soft"}, "When you pick the show for a name Telegarr didn't recognise, later episodes with that name go there too. Forget one if it was wrong."),
      names.length > 0 && h("div", {class: "lines"}, names.map((n) => line(n.name, `${n.title}, in ${n.app}`, ["Forget", `Forget “${n.name}”`], () => api("names/forget", {key: n.key}))))));
}

function appCard(a) {
  const kind = a.kind === "radarr" ? "Radarr" : "Sonarr";
  const [name, nameL] = field("Name", a.name, {maxlength: "40"});
  const [url, urlL] = field("Address", a.url, {placeholder: `http://192.0.2.10:${a.kind === "radarr" ? 7878 : 8989}`, inputmode: "url"});
  const [key, keyL] = field("API key", "", {type: "password", autocomplete: "new-password", placeholder: a.has_key ? "Saved. Type a new one to change it" : "From Settings > General"});
  const [local, localL] = field("Download folder", a.local_dir);
  const [seen, seenL] = field(`Same folder, as ${kind} sees it`, a.app_dir, {placeholder: "Leave empty if it's the same"});
  const values = () => ({id: a.id, kind: a.kind, name: name.value, url: url.value, key: key.value, local_dir: local.value, app_dir: seen.value});
  const row = tester(() => api("apps/test", values()));
  row.prepend(ib("save", "Save", {onclick: async (e) => {
    const b = e.currentTarget; b.disabled = true;
    try {
      const out = await api("apps", values());
      // Only this card changes, so what's typed in the others isn't lost
      if (a.id) { a.name = name.value; a.url = url.value; a.has_key = true; key.value = ""; key.placeholder = "Saved. Type a new one to change it"; head(); fold(false); }
      else await settings();
      tell(out.message); await refresh();
    } catch (err) { if (err.message !== "signed out") tell(err.message, true); }
    b.disabled = false; up();
  }}, "main"));
  row.append(ib("trash", a.id ? ["Remove", `Remove ${a.name} from Telegarr`] : "Discard", {onclick: () => {
    if (!a.id) return el.remove();
    if (form.querySelector(".alert")) return;
    form.append(sure(`Remove ${a.name} from Telegarr? Nothing changes in ${kind} itself.`, "trash", ["Remove", `Yes, remove ${a.name}`], async () => {
      if (await post(() => api("apps/delete", {id: a.id}))) { await settings(); tell(`${a.name} is removed from Telegarr. Nothing changed in ${kind} itself.`); refresh(); }
    }));
  }}, "plain"));
  const top = h("div", {class: "who"}), edit = ib("pencil", "", {onclick: () => fold(form.hidden)}, "plain");
  const head = () => top.replaceChildren(pill(a.name, a.kind), h("span", {class: "soft"}, a.url || "New " + kind));
  const form = h("div", {class: "stackish form"}, h("div", {class: "grid"}, nameL, urlL, keyL, localL, seenL), row);
  const fold = (on) => { form.hidden = !on; says(edit, on ? "up" : "pencil", on ? "Close" : ["Edit", `Edit ${a.name}`]); edit.setAttribute("aria-expanded", String(on)); };
  head(); fold(!a.id);
  const el = h("div", {class: "app"}, h("div", {class: "row"}, top, a.id && edit), form);
  return el;
}

// ---------------- general

function backups() {
  const [password, passwordL] = field("Your Telegarr password", "", {type: "password", autocomplete: "current-password"});
  const save = ib("download", "Download backup", {onclick: async () => {
    save.disabled = true;
    try {
      const data = await api("backup", {password: password.value}); password.value = "";
      const day = new Date(data.made * 1000), two = (n) => String(n).padStart(2, "0");
      const url = URL.createObjectURL(new Blob([JSON.stringify(data, null, 1)], {type: "application/json"}));
      const a = h("a", {href: url, download: `telegarr-backup-${day.getFullYear()}-${two(day.getMonth() + 1)}-${two(day.getDate())}.json`});
      document.body.append(a); a.click(); a.remove(); setTimeout(() => URL.revokeObjectURL(url), 60000);
      tell("Backup downloaded. Keep it somewhere safe.");
    } catch (e) { if (e.message !== "signed out") tell(e.message, true); }
    save.disabled = false;
  }}, "main");
  const file = h("input", {type: "file", accept: ".json,application/json", hidden: true}), ready = h("div", {class: "stackish"});
  file.addEventListener("change", async () => {
    ready.replaceChildren();
    if (!file.files.length) return;
    let data;
    try { data = JSON.parse(await file.files[0].text()); if (!data.telegarr || !Array.isArray(data.settings.apps)) throw 0; }
    catch { return ready.replaceChildren(h("p", {class: "bad"}, "That isn't a Telegarr backup.")); }
    finally { file.value = ""; }
    ready.replaceChildren(h("p", {}, `Made: ${when(data.made)}, with Telegarr ${data.telegarr}. Apps: ${data.settings.apps.map((x) => x.name).join(", ") || "none"}. ` +
      `Remembered names: ${Object.keys(data.names || {}).length}. Presets: ${(data.settings.presets || []).length}. Imports: ${(data.history || []).length}.`),
      sure("Restore it? This replaces your settings for apps, downloads, presets, alerts and the log level. Names and history are added to what you have.", "check", ["Restore", "Yes, restore this backup"], async () => {
        try {
          const out = await api("restore", data);
          await general(); tell(out.problems.length ? "Restored, but look at this: " + out.problems.join(" ") : "Restored.", out.problems.length > 0); refresh();
        } catch (e) { if (e.message !== "signed out") tell(e.message, true); ready.replaceChildren(); }
        up();
      }));
  });
  return [h("section", {class: "panel"}, h("h2", {}, "Backup"),
    h("p", {class: "soft"}, "Your settings, presets, remembered names and history in one file. Your Telegram sign-in and password aren't in it."),
    h("p", {class: "warn"}, "The keys of your apps and your webhook addresses are in it, so keep it private."),
    h("div", {class: "grid"}, passwordL), h("div", {class: "acts"}, save)),
  h("section", {class: "panel"}, h("h2", {}, "Restore"), h("p", {class: "soft"}, "Choose a backup file. You see what's in it before anything changes."),
    h("div", {class: "acts"}, ib("upload", ["Choose file", "Choose a backup file"], {onclick: () => file.click()}), file), ready)];
}

const THEMES = [["auto", "Auto", "Follows this device"], ["reactor", "Reactor", "Dark"], ["wellspring", "Wellspring", "Light"]];
let theme = THEMES.some(([id]) => id === remembered("theme")) ? remembered("theme") : "auto";       // kept here too, for browsers that remember nothing

function themes() {
  const list = h("div", {class: "themes", role: "group", "aria-label": "Theme"}, THEMES.map(([id, name, about]) =>
    h("button", {type: "button", class: "choice pic", "aria-pressed": String(id === theme), onclick: (e) => {
      theme = id;
      remember("theme", id);
      window.applyTheme(id);
      for (const b of list.children) b.setAttribute("aria-pressed", String(b === e.currentTarget));
    }}, icon(id, 22), h("span", {class: "words"}, h("strong", {}, name), h("span", {class: "soft"}, about)))));
  return h("section", {class: "panel"}, h("h2", {}, "Theme"), list, h("p", {class: "soft"}, "Each phone or computer keeps its own choice."));
}

async function general() {
  const got = await load("settings/general", "general");
  if (!got) return;
  const [s] = got, [level, levelL] = select("Log level", [["info", "Info"], ["debug", "Debug"], ["trace", "Trace"]], s.log_level);
  const [size, sizeL] = field("Log size limit, in MB", s.log_size, {type: "number", inputmode: "numeric", min: "1", max: "10", step: "1"});
  body(themes(), h("section", {class: "panel"}, h("h2", {}, "Logging"), h("div", {class: "grid"}, levelL, sizeL),
    h("p", {class: "soft"}, "Debug adds every request to Radarr and Sonarr. Trace adds what they answer, and fills up quickly: only turn it on while you look for a problem. A file that reaches the size limit gets a number, and a new one begins. The last 50 of each kind are kept."),
    h("div", {class: "acts"}, ib("save", "Save", {onclick: async (e) => {
      const b = e.currentTarget; b.disabled = true;
      if (await post(() => api("general", {log_level: level.value, log_size: Number(size.value)}))) tell("Saved.");
      b.disabled = false;
    }}, "main"))),
    backups(),
    h("section", {class: "panel"}, h("h2", {}, "Sign out"), h("p", {class: "soft"}, "To change the username or password for these pages, run ", h("code", {}, "telegarr password"), " in the terminal."),
      h("div", {class: "acts"}, ib("out", "Sign out", {onclick: async () => { try { await api("logout", {}); } catch { /* signed out anyway */ } login(); }}))));
}

// ---------------------------------------------------------------- system

let level = "";      // the lowest level to show under Events
let updates = false; // which files to show under Log files

async function status() {
  const got = await load("system/status", "system");
  if (!got) return;
  const [s] = got, update = h("div", {class: "soft"}, "Not checked yet");
  const groups = new Map();                    // everything about one app belongs together
  for (const c of s.checks) { const k = c.app || c.name; groups.set(k, [...(groups.get(k) || []), c]); }
  body(h("div", {class: "lines"}, [...groups].map(([id, list]) => {
    const app = appOf(id), main = list[0], bad = list.some((c) => c.ok === false);
    return h("div", {class: "health " + (app ? app.kind : "telegram")}, h("div", {class: "row"}, h("div", {class: "who"}, h("span", {class: "dot"}), h("strong", {}, main.name)),
      h("span", {class: bad ? "bad state" : "good state"}, icon(bad ? "attention" : "check", 16), main.ok === false && app ? "Offline" : bad ? "Problem" : "OK")),
      h("div", {class: "facts-list"}, list.map((c, i) => h("div", {class: c.ok === false ? "bad" : c.ok === null ? "warn" : "soft"},
        i ? `${c.name.slice(main.name.length + 1).replace(/^folder/, "Folder")}: ${c.detail}` : c.detail))));
  })),
  h("section", {class: "panel"}, h("div", {class: "row"}, h("div", {}, h("strong", {}, "Telegarr " + s.version), update),
    ib("again", ["Check updates", "Check for updates"], {onclick: async (e) => {
      const b = e.currentTarget; b.disabled = true; update.textContent = "Checking…";
      try {
        const {latest, why} = await api("latest");
        update.replaceChildren(...(latest === s.version ? ["You have the latest version."]
          : latest ? [`Version ${latest} is on GitHub. Run `, h("code", {}, "update"), " in the terminal to install it."]
          : [why || "Couldn't read the latest version.", " Run ", h("code", {}, "update --check"), " in the terminal instead."]));
      } catch (err) { update.textContent = err.message; }
      b.disabled = false;
    }}))));
}

async function events() {
  const got = await load("system/events", "events?level=" + level);
  if (!got) return;
  const [first] = got, rows = h("div", {class: "lines"});
  const older = ib("down", ["Show older", "Show older events"], {});
  const add = ({events, more}) => {
    rows.append(...events.map((e) => h("div", {class: "event"}, h("div", {class: "soft"}, h("strong", {class: {Warn: "warn", Error: "bad", Fatal: "bad"}[e.level]}, e.level), `  ·  ${e.at.slice(0, 19)}  ·  ${e.where}`),
      h("div", {class: "message"}, e.text, e.more && h("details", {}, h("summary", {}, "Details"), h("pre", {}, e.more))))));
    older.hidden = !more; older.dataset.before = events.length ? events.at(-1).id : 0;
  };
  older.addEventListener("click", async () => {
    older.disabled = true;
    try { add(await api(`events?level=${level}&before=${older.dataset.before}`)); } catch (e) { tell(e.message, true); }
    older.disabled = false;
  });
  add(first);
  body(h("div", {class: "row"}, h("div", {class: "tabs", role: "group", "aria-label": "Level"}, [["", "All"], ["Warn", "Warnings"], ["Error", "Errors"]].map(([id, label]) =>
      h("button", {type: "button", "aria-pressed": String(level === id), onclick: () => { level = id; events(); }}, label))),
      h("div", {class: "acts"}, ib("again", "Refresh", {onclick: events}),
        ib("trash", ["Clear list", "Clear the list. The log files stay"], {onclick: () => act(async () => { await api("events/clear", {}); await events(); }, "Events cleared. The log files are still there.")}))),
    first.events.length ? rows : h("p", {class: "empty"}, level ? "Nothing at this level. That's good." : "Nothing yet."), older);
}

async function files() {
  const got = await load("system/files", updates ? "logs?updates" : "logs");
  if (!got) return;
  const [{files: list, folder}] = got, mine = updates, question = h("div", {});
  body(h("div", {class: "row"}, h("div", {class: "tabs", role: "group", "aria-label": "Files"}, [[false, "Telegarr"], [true, "Updates"]].map(([id, label]) =>
      h("button", {type: "button", "aria-pressed": String(mine === id), onclick: () => { updates = id; files(); }}, label))),
      h("div", {class: "acts"}, ib("again", "Refresh", {onclick: files}), list.length > 0 && ib("trash", ["Delete all", mine ? "Delete all update logs" : "Delete all log files"], {onclick: () =>
        question.replaceChildren(sure(mine ? "Delete every update log?" : "Delete every log file?", "trash", ["Delete all", "Yes, delete them all"], () => act(async () => { await api("logs/delete", {updates: mine}); await files(); }, "Log files deleted.")))}, "red"))), question,
    list.length ? h("div", {class: "lines"}, list.map((f) => h("div", {class: "line plainly"}, h("div", {class: "words"}, h("strong", {}, f.name),
      h("div", {class: "soft"}, `${when(f.at)}  ·  ${f.size < 2 ** 20 ? `${Math.ceil(f.size / 1024)} KB` : (f.size / 2 ** 20).toFixed(1) + " MB"}`)),
      h("a", {class: "ib plain", href: "/api/logs/" + f.name + (mine ? "?updates" : ""), download: f.name, "aria-label": "Download " + f.name, "data-tip": "Download"}, icon("download")))))
      : h("p", {class: "empty"}, mine ? "No updates yet." : "No log files yet."),
    h("p", {class: "soft"}, "They're in ", h("code", {}, folder), ". ", mine ? "Each install or update has its own file, and the last 20 are kept." : "The log level is Debug unless you change it under Settings > General."),
    h("p", {class: "soft"}, "Keys, passwords and webhook addresses are left out. File names, folders and addresses on your network are in there, so look before you share one."));
}

// ---------------------------------------------------------------- start

async function start() {
  try { state = await look(); }
  catch (e) { if (e.message !== "signed out") login(e.message); return; }
  menuShown = "";
  frame(); open(location.hash.slice(1));
  // Buttons have no words, and a phone can't point at one: say once how to find out
  if (matchMedia("(hover: none)").matches && !remembered("hint")) { remember("hint", "1"); tell("Hold any button to see what it does."); }
  clearInterval(timer);
  timer = setInterval(() => { if (!document.hidden) refresh(); }, 2000);
}
window.addEventListener("hashchange", () => { if (state && !at(location.hash.slice(1))) open(location.hash.slice(1)); });
document.addEventListener("visibilitychange", () => { if (!document.hidden && timer) refresh(); });
start();
