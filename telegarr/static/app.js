// Text from file names, Telegram, Radarr and Sonarr is only ever added as text, never as HTML.

const root = document.getElementById("app");
const PAGES = [["activity", "Activity"], ["attention", "Attention"], ["history", "History"],
               ["settings", "Settings"], ["system", "System"]];
let page = "activity", tab = "apps", state = null, shown = "", note = null, filter = "All", timer = null;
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

const size = (n) => n >= 1e9 ? (n / 2 ** 30).toFixed(2) + " GB" : Math.max(1, Math.round(n / 2 ** 20)) + " MB";
function when(at) {
  const d = new Date(at * 1000), now = new Date(), time = d.toLocaleTimeString([], {hour: "2-digit", minute: "2-digit"});
  if (d.toDateString() === now.toDateString()) return "Today, " + time;
  now.setDate(now.getDate() - 1);
  if (d.toDateString() === now.toDateString()) return "Yesterday, " + time;
  return d.toLocaleDateString([], {day: "numeric", month: "short", year: "numeric"}) + ", " + time;
}

// ---------------------------------------------------------------- frame

function brand() {
  return h("div", {class: "brand"}, h("img", {src: "/static/logo.svg", alt: "", width: 32, height: 32}), "Telegarr");
}

function login(message) {
  clearInterval(timer); timer = null; state = null; shown = ""; picker = null; note = null;
  if (document.querySelector(".login") && !message) return;
  const box = h("input", {type: "password", name: "password", autocomplete: "current-password", required: true});
  const go = h("button", {class: "main", type: "submit"}, "Sign in");
  root.replaceChildren(h("div", {class: "login"}, h("form", {class: "panel", onsubmit: async (e) => {
    e.preventDefault(); go.disabled = true;
    try { await api("login", {password: box.value}); start(); } catch (err) { login(err.message); }
  }}, h("h1", {class: "brand"}, brand().childNodes[0], "Telegarr"), h("label", {}, "Password", box),
     message && h("p", {class: "bad", role: "alert"}, message), go)));
  box.focus();
}

function frame() {
  root.replaceChildren(h("div", {class: "shell"},
    h("div", {class: "side"}, brand(), h("nav", {"aria-label": "Main"})),
    h("main", {}, h("div", {class: "top"}, h("h1", {}), h("div", {class: "soft", id: "watch"})),
      h("div", {id: "note", role: "status"}), h("div", {id: "body", class: "stack"}))));
}

function drawNav() {
  const count = state ? state.attention.length : 0;
  document.querySelector("nav").replaceChildren(...PAGES.map(([id, label]) =>
    h("button", {type: "button", "aria-current": page === id && "page", onclick: () => open(id)}, label,
      id === "attention" && count > 0 && h("span", {class: "badge", "aria-label": count + " waiting"}, count))));
}

function drawNote() {
  const el = document.getElementById("note");
  if (el) el.replaceChildren(note ? h("div", {class: note.error ? "note error" : "note"}, h("span", {}, note.text),
    h("button", {class: "plain", type: "button", onclick: () => { note = null; drawNote(); }}, "Close")) : "");
}

function open(id) {
  if (!PAGES.some((p) => p[0] === id)) id = "activity";
  page = id; note = null; picker = null; shown = "";
  if (location.hash.slice(1) !== id) location.hash = id;
  drawNote(); draw(); window.scrollTo(0, 0);
  if (id === "settings") ({apps: settings, telegram, connect})[tab]();
  if (id === "system") system();
}

const body = (...x) => document.getElementById("body").replaceChildren(...x.flat(Infinity).filter(Boolean));

// Redraws only when something on the open page changed, so typing and focus aren't lost
function draw() {
  if (!state || !document.querySelector(".shell")) return;
  drawNav();
  document.querySelector("h1").textContent = {attention: "Needs attention"}[page] || PAGES.find((p) => p[0] === page)[1];
  document.title = (state.attention.length ? `(${state.attention.length}) ` : "") + "Telegarr";
  document.getElementById("watch").replaceChildren(h("span", {class: state.connected ? "dot" : "dot off"}),
    state.connected ? `Watching “${state.channel}”` : state.problem ? "Not signed in" : "Not connected to Telegram");
  if (!(page in views)) return;
  const a = state.active;
  const now = JSON.stringify([page, filter, page === "history" ? state.history : [state.attention, state.apps],
                              page === "activity" && [a && [a.id, a.stage], state.queue, state.problem]]);
  if (now !== shown) { shown = now; views[page](); }
  if (page === "activity" && a) moving(a);
}

let restarting = 0;     // until when not reaching Telegarr is expected
async function refresh() {
  try { state = await api("state"); }
  catch (e) { if (e.message !== "signed out" && Date.now() > restarting) tell(e.message, true); return; }
  if (note && note.text.startsWith("Can't reach")) { note = null; drawNote(); }
  draw();
}

// ---------------------------------------------------------------- pages

const views = {activity, attention, history};

function activity() {
  const a = state.active, n = state.attention.length;
  const cancel = (j) => () => act(() => api("cancel", {id: j.id}), "Cancelled. The message stays in your channel.");
  body(
    state.problem && h("div", {class: "panel alert"}, h("div", {class: "row"}, h("span", {class: "warn"}, state.problem),
      h("button", {class: "amber", type: "button", onclick: () => { tab = "telegram"; open("settings"); }}, "Set up Telegram"))),
    a && active(a, cancel(a)),
    h("h2", {}, a ? "Up next" : "Queue"),
    state.queue.length ? h("div", {class: "box"}, h("table", {},
      h("thead", {}, h("tr", {}, ["Video", "Goes to", "Size", ""].map((t) => h("th", {scope: "col"}, t)))),
      h("tbody", {}, state.queue.map((q) => h("tr", {}, h("th", {scope: "row"}, q.name, q.label && h("div", {class: "soft"}, q.label)),
        h("td", {}, q.stage === "checking" ? h("span", {class: "soft"}, "Checking your library…") : q.app),
        h("td", {}, size(q.size)), h("td", {class: "end"},
          h("button", {class: "plain", type: "button", "aria-label": "Remove " + q.name, onclick: cancel(q)}, "Remove")))))))
      : h("p", {class: "empty"}, "Nothing waiting. Forward a video to your channel and it shows up here."),
    n > 0 && h("div", {class: "panel alert"}, h("div", {class: "row"},
      h("span", {class: "warn"}, n === 1 ? "1 video needs your help" : n + " videos need your help"),
      h("button", {class: "amber", type: "button", onclick: () => open("attention")}, "Review"))));
}

function lasts(s) {
  if (s < 60) return "under a minute left";
  const m = Math.round(s / 60);
  return m < 60 ? `${m} min left` : `${Math.floor(m / 60)} h ${m % 60} min left`;
}

// The parts of the panel that change every moment. Updated in place, so the Cancel button stays put
function moving(a) {
  const pct = a.size ? Math.min(100, Math.floor(a.got * 100 / a.size)) : 0;
  const text = document.getElementById("rate"), label = document.getElementById("pct");
  if (a.stage !== "downloading" || !text || !label) return;
  label.textContent = `Downloading ${pct}%`;
  label.previousSibling.firstChild.style.width = pct + "%";
  const speed = a.speed === null ? "Measuring the speed…" : a.speed < 1024 ? "No data coming in right now"
    : a.speed >= 2 ** 20 ? (a.speed / 2 ** 20).toFixed(1) + " MB/s" : Math.round(a.speed / 1024) + " KB/s";
  text.textContent = [`${size(a.got)} of ${size(a.size)}`, speed, a.eta !== null && lasts(a.eta)].filter(Boolean).join("  ·  ");
}

function active(a, cancel) {
  const pct = a.size ? Math.min(100, Math.floor(a.got * 100 / a.size)) : 0;
  const importing = a.stage === "importing";
  const step = (label, full, now) => {
    const fill = h("i", {}); fill.style.width = full + "%";
    return h("div", {class: now && "now"}, h("div", {class: "bar"}, fill), h("span", {id: now && "pct"}, label));
  };
  const doing = {waiting: "Waiting for the storage", downloading: `Downloading ${pct}%`, importing: "Downloaded"}[a.stage] || "Starting";
  return h("section", {class: "panel", "aria-label": "Now"},
    h("div", {class: "row"}, h("div", {}, h("div", {class: "name"}, a.name),
      h("div", {class: "soft"}, [size(a.size), a.label ? `${a.label}, going to ${a.app}` : `going to ${a.app}`].join("  ·  "))),
      h("button", {type: "button", disabled: importing, onclick: cancel}, "Cancel")),
    h("div", {class: "flow"}, step("Received", 100), step(doing, importing ? 100 : pct, !importing),
      step("Match", importing ? 100 : 0), step("Import", 0, importing)),
    a.stage === "downloading" && h("div", {id: "rate", class: "soft"}));
}

function history() {
  const list = state.history.filter((x) => filter === "All" || x.kind === (filter === "Movies" ? "radarr" : "sonarr"));
  body(h("div", {class: "tabs", role: "group", "aria-label": "Show"}, ["All", "Movies", "Episodes"].map((f) =>
      h("button", {type: "button", "aria-pressed": String(filter === f), onclick: () => { filter = f; draw(); }}, f))),
    list.length ? h("div", {class: "box"}, h("table", {},
      h("thead", {}, h("tr", {}, ["Imported as", "App", "Matched by", "When"].map((t) => h("th", {scope: "col"}, t)))),
      h("tbody", {}, list.map((x) => h("tr", {}, h("th", {scope: "row", title: x.file}, x.title), h("td", {}, x.app),
        h("td", {}, x.how), h("td", {class: "soft"}, when(x.at)))))))
      : h("p", {class: "empty"}, "Nothing here yet. Imports from this version on are listed here."));
}

// ---------------------------------------------------------------- needs attention

const appOf = (id) => state.apps.find((a) => a.id === id);
const thing = (app) => app && app.kind === "sonarr" ? "episode" : "movie";
const has = (x) => x.has_file ? "Already has a file" : "No file yet";

function attention() {
  if (picker && !state.attention.some((a) => a.id === picker.id && !a.busy)) picker = null;
  if (!state.attention.length) return body(h("p", {class: "empty"}, "All clear. Videos that need a decision from you wait here."));
  body(state.attention.map(card));
  if (picker) drawPicker();
}

function card(a) {
  const open_ = picker && picker.id === a.id ? picker : null;
  const home = appOf(a.app) || state.apps.find((x) => x.kind === a.kind) || state.apps[0];
  const same = (mode) => open_ && open_.mode === mode;
  const button = (label, mode, style) => home && h("button", {class: style, type: "button", "aria-expanded": String(!!same(mode)),
    onclick: () => { picker = same(mode) ? null : panel(a, home.id, mode); attention(); }}, same(mode) ? "Close" : label);
  const have = a.reason === "have" && a.match, first = a.reason === "missing" ? "add" : "pick";
  return h("section", {class: "panel"},
    h("div", {}, h("div", {class: "name"}, a.name), h("div", {class: "warn"}, a.why)),
    have && h("div", {class: "versus"},
      h("div", {}, h("div", {class: "soft"}, "You have"), h("strong", {}, a.match.current || "A file Telegarr can't read the details of")),
      h("div", {}, h("div", {class: "soft"}, "This one"), h("strong", {}, a.new))),
    a.reason === "where" && !a.busy && h("div", {class: "acts"}, a.options.filter((o) => appOf(o.app)).map((o) =>
      h("button", {class: "main", type: "button", onclick: () => { picker = {...panel(a, o.app, "send"), pick: {...o.ids, label: o.label, has_file: o.has_file, current: o.current}}; send(picker, false); }},
        `Send to ${appOf(o.app).name}`, o.has_file ? " (has a file)" : ""))),
    a.busy ? h("p", {class: "good"}, "Importing…") : h("div", {class: "acts"},
      have && appOf(a.match.app) ? [h("button", {class: "amber", type: "button", onclick: () => {
        picker = {...panel(a, a.match.app, "replace"), pick: {...a.match.ids, label: a.match.label, current: a.match.current}, confirm: true}; attention();
      }}, "Replace mine…"), button("Choose another", "pick")]
        : first === "add" ? [button("Add it", "add", "main"), button("Choose from my library", "pick")]
          : [button("Choose " + thing(home), "pick", a.reason !== "where" && "main"), button("Add a new one", "add")],
      h("button", {type: "button", onclick: () => act(() => api("retry", {id: a.id}), "Trying again.")}, "Try again"),
      h("button", {class: "plain", type: "button", onclick: () => act(() => api("dismiss", {id: a.id}),
        a.downloaded ? "Removed from this list. The file is still in the download folder." : "Removed from this list.")}, have ? "Keep mine" : "Dismiss")),
    open_ && open_.mode !== "send" && h("div", {class: "picker", id: "picker"}),
    open_ && open_.mode === "send" && open_.confirm && h("div", {class: "picker", id: "picker"}));
}

const panel = (a, app, mode) => ({id: a.id, app, mode, q: a.guess, new: a.new, downloaded: a.downloaded, results: null});

// Take the video as what was picked. The server says no when that would replace a file, unless replace is true
async function send(p, replace) {
  const {label, has_file, current, ...ids} = p.pick;
  try {
    const out = await api("pick", {id: p.id, app: p.app, ...ids, replace});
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
  tell(out.queued ? `Got it: ${out.label}. It's in the queue.` : `Importing as ${out.label}.`);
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
  if (p.confirm) return el.replaceChildren(replaceBox(p, app));
  const clear = {pick: null, show: null, episodes: null, key: null, folder: null, error: null};
  el.replaceChildren(
    state.apps.length > 1 ? h("div", {class: "tabs", role: "group", "aria-label": "Where"}, state.apps.map((x) =>
      h("button", {type: "button", "aria-pressed": String(x.id === p.app), onclick: () => {
        Object.assign(p, clear, {app: x.id, setup: null, results: null}); drawPicker(); }}, x.name))) : "",
    h("label", {}, p.mode === "add" ? `Find a new ${app.kind === "sonarr" ? "show" : "movie"} for ${app.name}` : `Search what's in ${app.name}`,
      h("input", {type: "search", value: p.q, oninput: (e) => {
        Object.assign(p, clear, {q: e.target.value});
        clearTimeout(typing); typing = setTimeout(find, p.mode === "add" ? 600 : 250);
      }})), h("div", {id: "choices"}));
  drawChoices();
  if (!p.results && !p.show) find();
}

function choice(label, extra, on, pick, style = "soft") {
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
  let list, below = "";
  if (p.error) list = h("p", {class: "bad"}, p.error);
  else if (!p.results && !p.show || p.show && !p.episodes) list = h("p", {class: "soft"}, "Looking…");
  else if (p.show) list = p.episodes.length ? p.episodes.map((e) =>
    choice(`${e.label} ${e.title}`, [e.aired, has(e)].filter(Boolean).join(", "), p.pick?.episodes[0] === e.id,
      choose({show: p.show.id, episodes: [e.id], label: `${p.show.title} ${e.label}`, has_file: e.has_file})))
    : [h("p", {class: "soft"}, `${app.name} has no episodes for it yet. That can take a minute for a new show.`),
      h("div", {class: "acts"}, h("button", {type: "button", onclick: () => openShow(p, p.show)}, "Look again"))];
  else if (p.mode === "add") {
    list = p.results.length ? p.results.map((m) => choice(titled(m), m.in_library ? "Already in your library" : m.overview, p.key?.key === m.key, () => {
      if (!m.in_library) p.key = m;
      else if (app.kind === "sonarr") { p.key = null; return openShow(p, {id: m.in_library, title: m.title}); }
      else { p.key = null; p.pick = {movie: m.in_library, label: titled(m)}; }
      if (!m.in_library) p.pick = null;
      drawChoices();
      if (p.key || p.pick) document.getElementById("choices").lastElementChild.scrollIntoView({block: "nearest", behavior: "smooth"});
    }, m.in_library ? "soft" : "soft about")) : h("p", {class: "soft"}, p.q.trim() ? "Nothing found. Try another spelling." : "Type a title.");
    if (p.key) below = addForm(p, app, titled(p.key));
  }
  else if (!p.results.length) list = h("div", {class: "row"}, h("p", {class: "soft"}, "Not in your library."),
    h("button", {type: "button", onclick: () => { p.mode = "add"; p.results = null; attention(); }}, "Look for new titles"));
  else list = p.results.map((m) => app.kind === "radarr"
    ? choice(titled(m), has(m), p.pick?.movie === m.id, choose({movie: m.id, label: titled(m), has_file: m.has_file}))
    : choice(titled(m), "Show episodes", false, () => openShow(p, m)));
  if (p.pick) below = h("div", {class: "acts"}, h("button", {class: "main", type: "button", onclick: async (e) => {
    e.currentTarget.disabled = true; await send(p, false);
  }}, (p.downloaded ? "Import as " : "Download as ") + p.pick.label));
  el.replaceChildren(
    p.show ? h("div", {class: "row"}, h("strong", {}, p.show.title), h("button", {class: "plain", type: "button", onclick: () => {
      Object.assign(p, {show: null, episodes: null, pick: null, error: null}); drawChoices(); if (!p.results) find();
    }}, "All shows")) : "",
    Array.isArray(list) ? h("div", {class: "list"}, list) : list, below);
  const again = el.querySelector(".list"); if (again) again.scrollTop = scroll;
}

const remembered = (key) => { try { return localStorage.getItem("telegarr-" + key); } catch { return null; } };
const remember = (key, value) => { try { localStorage.setItem("telegarr-" + key, value); } catch { /* fine without */ } };

function select(label, options, value) {
  const s = h("select", {}, options.map(([v, text]) => h("option", {value: String(v)}, text)));
  if (options.some(([v]) => String(v) === String(value))) s.value = String(value);
  return [s, h("label", {}, label, s)];
}

function addForm(p, app, label) {
  if (!p.setup) return h("p", {class: "soft"}, "Looking up your folders…");
  const {folders, profiles} = p.setup, show = app.kind === "sonarr";
  if (!folders.length) return h("p", {class: "bad"}, `${app.name} has no root folder yet. Add one there first.`);
  if (folders.length === 1) p.folder = folders[0].path;
  const f = p.form ||= {profile: remembered("profile-" + app.id), monitor: "none", type: "standard"};
  const [profile, profileL] = select("Quality profile", profiles.map((x) => [x.id, x.name]), f.profile);
  const [monitor, monitorL] = select("Afterwards", show
    ? [["none", "Don't look for more episodes"], ["future", "Get new episodes"], ["all", "Get every episode"]]
    : [["none", "Don't look for other copies"], ["movie", "Look for better copies"]], f.monitor);
  const [type, typeL] = select("Kind of show", [["standard", "Standard"], ["daily", "Daily, named by date"], ["anime", "Anime"]], f.type);
  const keep = () => Object.assign(f, {profile: profile.value, monitor: monitor.value, type: type.value});
  for (const x of [profile, monitor, type]) x.addEventListener("change", keep);
  const go = h("button", {class: "main", type: "button", disabled: !p.folder, onclick: async () => {
    keep(); remember("profile-" + app.id, f.profile); go.disabled = true; go.textContent = "Adding…";
    try {
      const out = await api("add", {id: p.id, app: p.app, key: p.key.key, title: p.key.title, folder: p.folder,
        profile: Number(f.profile), monitor: f.monitor, series_type: f.type});
      if (!out.show) { done(out); return refresh(); }
      tell(`Added ${label}. Which episode is this?`);
      if (picker === p) { Object.assign(p, {mode: "pick", key: null, results: null}); const show = {id: out.show, title: label}; attention(); openShow(p, show); }
    } catch (e) {
      if (e.have) { picker = null; await refresh(); return tell(`You already have ${e.have.label}.`, true); }
      if (e.message !== "signed out") tell(e.message, true);
      if (picker === p) drawChoices();
    }
  }}, p.folder ? "Add " + label : "Choose a folder first");
  return h("div", {class: "panel"},
    folders.length > 1 && h("div", {class: "stackish"}, h("strong", {}, "Folder"), h("div", {class: "list"}, folders.map((x) =>
      choice(x.path, x.free ? `${Math.round(x.free / 2 ** 30).toLocaleString()} GB free` : "", p.folder === x.path, () => { keep(); p.folder = x.path; drawChoices(); })))),
    h("div", {class: "grid"}, profileL, monitorL, show && typeL),
    h("p", {class: "soft"}, `Telegarr only adds it. It never asks ${app.name} to search.`),
    h("div", {class: "acts"}, go));
}

function replaceBox(p, app) {
  return h("div", {class: "panel alert", role: "alert"},
    h("strong", {class: "warn"}, `Replace your file for ${p.pick.label}?`),
    h("p", {}, [p.pick.current && `You have: ${p.pick.current}.`, `This one: ${p.new}.`].filter(Boolean).join(" ")),
    h("p", {}, `${app.name} will delete the file you have now and use this one. You can only get it back if ${app.name} has a Recycling Bin set.`),
    h("div", {class: "acts"}, h("button", {class: "amber", type: "button", onclick: async (e) => { e.currentTarget.disabled = true; await send(p, true); }},
      p.downloaded ? "Replace the file" : "Download and replace"),
      h("button", {type: "button", onclick: () => { picker = null; attention(); }}, "Keep the old file")));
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

function tester(run) {
  const result = h("span", {role: "status"});
  const row = h("div", {class: "acts middle"}, h("button", {type: "button", onclick: async (e) => {
    const b = e.currentTarget; b.disabled = true; result.className = "soft"; result.textContent = "Testing…";
    try { result.textContent = (await run()).message; result.className = "good"; }
    catch (err) { result.textContent = err.message; result.className = "bad"; }
    b.disabled = false;
  }}, "Test"), result);
  return row;
}

// Hides an app's fields while it is switched off
function follows(box, ...parts) {
  const set = () => parts.forEach((p) => { p.style.display = box.checked ? "" : "none"; });
  box.addEventListener("change", set); set();
}

const tabs = () => h("div", {class: "tabs", role: "group", "aria-label": "Settings"}, [["apps", "Apps"], ["telegram", "Telegram"], ["connect", "Connect"]].map(([id, label]) =>
  h("button", {type: "button", "aria-pressed": String(tab === id), onclick: () => { tab = id; open("settings"); }}, label)));

// ---------------- Telegram

const post = async (work) => { try { await work(); } catch (e) { if (e.message !== "signed out") tell(e.message, true); return false; } return true; };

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
  const choices = h("div", {class: "list"}), go = h("button", {class: "main", type: "button"}, "Watch this channel");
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
    body(tabs(), h("section", {class: "panel"}, h("h2", {}, "Telegram"), h("p", {role: "status"}, "Saved. Telegarr is starting again…")));
    setTimeout(async function back() {
      await refresh();
      if (state && state.connected && page === "settings" && tab === "telegram") { await telegram(); tell(`Watching “${state.channel}”.`); }
      else if (Date.now() < restarting) setTimeout(back, 1500);
      else if (page === "settings" && tab === "telegram") telegram();
    }, 3000);
  };
  go.addEventListener("click", send(() => ({id: pick})));
  return [list.length ? choices : h("p", {class: "soft"}, "This account has no private channel that you created yet."),
    list.length > 0 && h("div", {class: "acts"}, go), nameL,
    h("div", {class: "acts"}, h("button", {type: "button", onclick: send(() => ({create: name.value}))}, "Make it and watch it")),
    h("p", {class: "soft"}, "A new channel starts fresh: older posts in it are ignored. Anything still queued or needing attention from another channel is cleared.")];
}

async function telegram() {
  body(tabs(), h("p", {class: "soft"}, "Loading…"));
  let s, drawn = "";
  const mine = telegram.run = {};
  const here = () => telegram.run === mine && page === "settings" && tab === "telegram" && state;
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

function drawTelegram(s) {
  const cancel = h("button", {type: "button", onclick: async () => { await post(() => api("telegram/cancel", {})); telegram(); }}, "Cancel");
  const title = h("h2", {}, "Telegram");
  if (s.stage === "scan") return body(tabs(), h("section", {class: "panel"}, title,
    h("ol", {}, h("li", {}, "Open Telegram on your phone."), h("li", {}, "Go to Settings > Devices > Link Desktop Device."),
      h("li", {}, "Scan this code.")), qr(s.qr),
    h("p", {class: "soft"}, "The code changes every 25 seconds. Reading this on that phone? Open this page on another screen."),
    h("div", {class: "acts"}, cancel)));
  if (s.stage === "password") return body(tabs(), h("section", {class: "panel"}, title,
    h("p", {}, "Scanned. Your account has a Two-Step Verification password. Enter it in the terminal, not here:"),
    h("p", {}, h("code", {class: "command"}, "telegarr signin")),
    h("p", {class: "soft"}, "This page goes on by itself when that's done."), h("div", {class: "acts"}, cancel)));
  if (s.stage === "channel") return body(tabs(), h("section", {class: "panel"}, title,
    h("p", {class: "good"}, `Signed in as ${s.name}.`), h("p", {}, "Which channel will you forward videos to?"),
    channels(s.channels, (data) => api("telegram/finish", data)), h("div", {class: "acts"}, cancel)));

  const [id, idL] = field("api_id", s.api_id, {inputmode: "numeric"});
  const [hash, hashL] = field("api_hash", "", {type: "password", autocomplete: "new-password",
    placeholder: s.has_hash ? "Saved. Type a new one to change it" : "32 letters and digits"});
  const signIn = (label, main) => h("button", {class: main && "main", type: "button", onclick: async (e) => {
    const b = e.currentTarget; b.disabled = true;
    note = null; drawNote();
    if (await post(() => api("telegram/start", {api_id: id.value, api_hash: hash.value}))) telegram(); else b.disabled = false;
  }}, label);
  const switcher = h("div", {class: "picker"}); switcher.hidden = true;
  body(tabs(), s.error && h("p", {class: "note error"}, s.error),
    s.signed_in && h("section", {class: "panel"}, title,
      h("div", {class: "row"}, h("p", {}, `Signed in as ${s.account}, watching “${s.channel}”.`),
        h("button", {type: "button", onclick: async (e) => {
          const b = e.currentTarget; b.disabled = true;
          await post(async () => {
            const list = (await api("telegram/channels")).filter((c) => c.title !== s.channel);
            switcher.replaceChildren(...channels(list, (data) => api("telegram/channel", data)).flat().filter(Boolean));
            switcher.hidden = false;
          });
          b.disabled = switcher.hidden === false;
        }}, "Change channel")), switcher),
    h("section", {class: "panel"}, h("h2", {}, s.signed_in ? "Use another account" : "Sign in to Telegram"),
      s.signed_in ? h("p", {class: "soft"}, "Your current sign-in keeps working until the new one is finished. Your saved API info works for any account.")
        : h("p", {class: "soft"}, "Get your own api_id and api_hash at my.telegram.org, under API development tools. You only need to do this once."),
      h("div", {class: "grid"}, idL, hashL), h("div", {class: "acts"}, signIn(s.signed_in ? "Sign in with a QR code" : "Show the QR code", !s.signed_in))));
}

async function connect() {
  body(tabs(), h("p", {class: "soft"}, "Loading…"));
  let s;
  try { s = await api("connect"); } catch (e) { return tell(e.message, true); }
  if (page !== "settings" || tab !== "connect") return;
  const forms = {};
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
    const test = tester(() => api("connect/test", {service: id, ...values(), link: link.value}));
    follows(on, urlL, ...(look ? [look] : []), when, test);
    return h("section", {class: "panel"}, h("h2", {}, name), onL, urlL, look, when, test);
  };
  body(tabs(),
    section("discord", "Discord", "Server Settings > Integrations > Webhooks"),
    section("homeassistant", "Home Assistant", "http://192.0.2.10:8123/api/webhook/your-id"),
    h("section", {class: "panel"}, h("h2", {}, "Link"), linkL,
      h("p", {class: "soft"}, "Tapping an alert opens this address. It only works where you can reach Telegarr.")),
    h("div", {class: "acts"}, h("button", {class: "main", type: "button", onclick: async (e) => {
      const b = e.currentTarget; b.disabled = true;
      try {
        await api("connect", {discord: forms.discord(), homeassistant: forms.homeassistant(), link: link.value});
        await connect(); tell("Alerts saved.");
      } catch (err) { tell(err.message, true); b.disabled = false; }
      window.scrollTo(0, 0);
    }}, "Save alerts")));
}

async function settings() {
  body(tabs(), h("p", {class: "soft"}, "Loading…"));
  let s;
  try { s = await api("settings"); } catch (e) { return tell(e.message, true); }
  if (page !== "settings" || tab !== "apps") return;
  const list = h("div", {class: "stack"}, s.apps.map(appCard));
  const add = (kind) => h("button", {type: "button", onclick: () => {
    const base = kind === "radarr" ? "Radarr" : "Sonarr", used = s.apps.map((x) => x.name.toLowerCase());
    let name = base, n = 2;
    while (used.includes(name.toLowerCase())) name = `${base} ${n++}`;
    const card = appCard({kind, name, url: "", local_dir: "", app_dir: ""});
    list.append(card); card.querySelector("input").focus(); card.scrollIntoView({block: "nearest"});
  }}, "Add " + (kind === "radarr" ? "Radarr" : "Sonarr"));
  const [free, freeL] = field("Free space to keep, in GB", s.min_free_gb, {type: "number", min: "0"});
  body(tabs(),
    !s.apps.length && h("p", {class: "empty"}, "Add your Radarr or Sonarr to begin."), list,
    h("div", {class: "acts"}, add("radarr"), add("sonarr")),
    h("p", {class: "soft"}, "You can have several of each, such as one Sonarr for TV and one for anime. Telegarr finds out which one has the title."),
    h("section", {class: "panel"}, h("h2", {}, "Downloads"), h("div", {class: "grid"}, freeL),
      h("div", {class: "acts"}, h("button", {type: "button", onclick: async (e) => {
        const b = e.currentTarget; b.disabled = true;
        if (await post(() => api("settings", {min_free_gb: Number(free.value || 0)}))) tell("Saved.");
        b.disabled = false;
      }}, "Save"))),
    h("p", {class: "soft"}, "To change the password for these pages, run ", h("code", {}, "telegarr password"), " in the terminal."),
    h("div", {class: "acts"}, h("button", {type: "button", onclick: async () => { try { await api("logout", {}); } catch {} login(); }}, "Sign out")));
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
  row.prepend(h("button", {class: "main", type: "button", onclick: async (e) => {
    const b = e.currentTarget; b.disabled = true;
    try {
      const out = await api("apps", values());
      // Only this card changes, so what's typed in the others isn't lost
      if (a.id) { a.name = name.value; a.has_key = true; key.value = ""; key.placeholder = "Saved. Type a new one to change it"; title.textContent = name.value || kind; }
      else await settings();
      tell(out.message); await refresh();
    } catch (err) { if (err.message !== "signed out") tell(err.message, true); }
    b.disabled = false; window.scrollTo(0, 0);
  }}, "Save"));
  const title = h("h2", {}, a.id ? a.name : "New " + kind);
  const remove = h("button", {class: "plain", type: "button"}, "Remove");
  remove.addEventListener("click", async () => {
    if (!a.id) return el.remove();
    if (remove.dataset.sure !== "1") { remove.dataset.sure = "1"; remove.textContent = `Remove ${a.name} from Telegarr?`; remove.className = "amber"; return; }
    if (await post(() => api("apps/delete", {id: a.id}))) { await settings(); tell(`${a.name} is removed from Telegarr. Nothing changed in ${kind} itself.`); refresh(); }
  });
  row.append(remove);
  const el = h("section", {class: "panel"}, h("div", {class: "row"}, title, h("span", {class: "soft"}, a.id && a.name !== kind ? kind : "")),
    h("div", {class: "grid"}, nameL, urlL, keyL, localL, seenL), row);
  return el;
}

// ---------------------------------------------------------------- system

async function system() {
  body(h("p", {class: "soft"}, "Checking…"));
  let s;
  try { s = await api("system"); } catch (e) { return tell(e.message, true); }
  if (page !== "system") return;
  const update = h("div", {class: "soft"}, "Not checked yet");
  body(h("div", {class: "box"}, h("table", {class: "checks"},
      h("thead", {}, h("tr", {}, ["Check", "State", "Detail"].map((t) => h("th", {scope: "col"}, t)))),
      h("tbody", {}, s.checks.map((c) => h("tr", {}, h("th", {scope: "row"}, c.name),
        h("td", {class: c.ok === null ? "soft" : c.ok ? "good" : "bad"}, c.ok === null ? "Off" : c.ok ? "OK" : "Problem"), h("td", {}, c.detail)))))),
    h("section", {class: "panel"}, h("div", {class: "row"}, h("div", {}, h("div", {class: "name"}, "Telegarr " + s.version), update),
      h("button", {type: "button", onclick: async (e) => {
        const b = e.currentTarget; b.disabled = true; update.textContent = "Checking…";
        try {
          const {latest, why} = await api("latest");
          update.replaceChildren(...(latest === s.version ? ["You have the latest version."]
            : latest ? [`Version ${latest} is on GitHub. Run `, h("code", {}, "update"), " in the terminal to install it."]
            : [why || "Couldn't read the latest version.", " Run ", h("code", {}, "update --check"), " in the terminal instead."]));
        } catch (err) { update.textContent = err.message; }
        b.disabled = false;
      }}, "Check for updates"))),
    h("div", {class: "row"}, h("h2", {}, "Log"), h("button", {class: "plain", type: "button", onclick: system}, "Refresh")),
    h("div", {class: "log", tabindex: "0"}, s.log.length ? s.log.map((l) => h("div", {class: /Needs attention|failed|error|wrong password/i.test(l.text) && "warn"},
      new Date(l.at * 1000).toLocaleTimeString([], {hour12: false}) + "  " + l.text)) : "Nothing yet."));
}

// ---------------------------------------------------------------- start

async function start() {
  try { state = await api("state"); }
  catch (e) { if (e.message !== "signed out") login(e.message); return; }
  frame(); open(location.hash.slice(1));
  clearInterval(timer);
  timer = setInterval(() => { if (!document.hidden) refresh(); }, 2000);
}
window.addEventListener("hashchange", () => { if (state && location.hash.slice(1) !== page) open(location.hash.slice(1)); });
document.addEventListener("visibilitychange", () => { if (!document.hidden && timer) refresh(); });
start();
