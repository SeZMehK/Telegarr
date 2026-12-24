// Text from file names, Telegram, Radarr and Sonarr is only ever added as text, never as HTML.

const root = document.getElementById("app");
const PAGES = [["activity", "Activity"], ["attention", "Attention"], ["history", "History"],
               ["settings", "Settings"], ["system", "System"]];
let page = "activity", tab = "apps", state = null, shown = "", note = null, filter = "All", timer = null;
let picker = null;      // the open "choose" panel: {id, app, q, results, show, episodes, pick, confirm}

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
  if (!r.ok) throw Object.assign(new Error(out.error), {replace: out.replace});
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
  const now = JSON.stringify([page, filter, page === "history" ? state.history : state.attention,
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
      h("tbody", {}, state.queue.map((q) => h("tr", {}, h("th", {scope: "row"}, q.name), h("td", {}, q.app),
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
      h("div", {class: "soft"}, `${size(a.size)}, going to ${a.app}`)),
      h("button", {type: "button", disabled: importing, onclick: cancel}, "Cancel")),
    h("div", {class: "flow"}, step("Received", 100), step(doing, importing ? 100 : pct, !importing),
      step("Match", importing ? 100 : 0), step("Import", 0, importing)),
    a.stage === "downloading" && h("div", {id: "rate", class: "soft"}));
}

function history() {
  const list = state.history.filter((x) => filter === "All" || x.app === (filter === "Movies" ? "Radarr" : "Sonarr"));
  body(h("div", {class: "tabs", role: "group", "aria-label": "Show"}, ["All", "Movies", "Episodes"].map((f) =>
      h("button", {type: "button", "aria-pressed": String(filter === f), onclick: () => { filter = f; draw(); }}, f))),
    list.length ? h("div", {class: "box"}, h("table", {},
      h("thead", {}, h("tr", {}, ["Imported as", "App", "Matched by", "When"].map((t) => h("th", {scope: "col"}, t)))),
      h("tbody", {}, list.map((x) => h("tr", {}, h("th", {scope: "row", title: x.file}, x.title), h("td", {}, x.app),
        h("td", {}, x.how), h("td", {class: "soft"}, when(x.at)))))))
      : h("p", {class: "empty"}, "Nothing here yet. Imports from this version on are listed here."));
}

// ---------------------------------------------------------------- needs attention

function attention() {
  if (picker && !state.attention.some((a) => a.id === picker.id && !a.busy)) picker = null;
  if (!state.attention.length) return body(h("p", {class: "empty"}, "All clear. Videos Telegarr can’t match on its own wait here."));
  body(state.attention.map((a) => {
    const isOpen = picker && picker.id === a.id;
    const what = a.app === "Radarr" ? "movie" : "episode";
    return h("section", {class: "panel"},
      h("div", {}, h("div", {class: "name"}, a.name), h("div", {class: "warn"}, a.why)),
      a.busy ? h("p", {class: "good"}, "Importing…") : h("div", {class: "acts"},
        a.downloaded && h("button", {class: "main", type: "button", "aria-expanded": String(!!isOpen), onclick: () => {
          picker = isOpen ? null : {id: a.id, app: a.app, q: a.guess, results: null};
          attention(); if (picker) find();
        }}, isOpen ? "Close" : "Choose " + what),
        h("button", {type: "button", onclick: () => act(() => api("retry", {id: a.id}), "Trying again.")}, "Try again"),
        h("button", {class: "plain", type: "button", onclick: () => act(() => api("dismiss", {id: a.id}),
          a.downloaded ? "Removed from this list. The file is still in the download folder." : "Removed from this list.")}, "Dismiss")),
      isOpen && h("div", {class: "picker", id: "picker"}));
  }));
  if (picker) drawPicker();
}

let searching = 0, typing = null;
async function find() {
  const mine = ++searching, p = picker;
  try {
    const found = await api((p.app === "Radarr" ? "movies" : "shows") + "?q=" + encodeURIComponent(p.q));
    if (mine === searching && picker === p) { p.results = found; p.error = null; drawChoices(); }
  } catch (e) { if (picker === p) { p.results = []; p.error = e.message; drawChoices(); } }
}

function drawPicker() {
  const p = picker;
  document.getElementById("picker").replaceChildren(
    h("label", {}, `Search your ${p.app} library`, h("input", {type: "search", value: p.q, oninput: (e) => {
      Object.assign(p, {q: e.target.value, pick: null, show: null, episodes: null, confirm: false});
      clearTimeout(typing); typing = setTimeout(find, 250);
    }})), h("div", {id: "choices", class: "picker"}));
  document.getElementById("choices").className = "";
  drawChoices();
}

function choice(label, extra, on, pick) {
  return h("button", {class: "choice", type: "button", "aria-pressed": String(on), onclick: pick},
    h("span", {}, label), h("span", {class: "soft"}, extra));
}

function drawChoices() {
  const el = document.getElementById("choices"), p = picker;
  if (!el || !p) return;
  const scroll = el.querySelector(".list")?.scrollTop || 0;
  const choose = (pick) => () => { p.pick = pick; p.confirm = false; drawChoices(); };
  const has = (x) => x.has_file ? "Already has a file" : "No file yet";
  let list;
  if (p.error) list = h("p", {class: "bad"}, p.error);
  else if (!p.results || (p.show && !p.episodes)) list = h("p", {class: "soft"}, "Looking…");
  else if (p.show) list = p.episodes.map((e) => {
    const label = `${p.show.title} ${e.label}`;
    return choice(`${e.label} ${e.title}`, [e.aired, has(e)].filter(Boolean).join(", "), p.pick?.episode === e.id,
      choose({show: p.show.id, episode: e.id, label, has_file: e.has_file}));
  });
  else if (!p.results.length) list = h("p", {class: "soft"}, `Not in your library. Add it in ${p.app} first, then try again.`);
  else list = p.results.map((m) => {
    const label = m.title + (m.year ? ` (${m.year})` : "");
    return p.app === "Radarr"
      ? choice(label, has(m), p.pick?.movie === m.id, choose({movie: m.id, label, has_file: m.has_file}))
      : choice(label, "Show episodes", false, async () => {
          p.show = m; drawChoices();
          try { p.episodes = await api("episodes?show=" + m.id); } catch (e) { p.error = e.message; }
          if (picker === p) drawChoices();
        });
  });
  el.replaceChildren(
    p.show ? h("div", {class: "row"}, h("strong", {}, p.show.title), h("button", {class: "plain", type: "button", onclick: () => {
      Object.assign(p, {show: null, episodes: null, pick: null, confirm: false, error: null}); drawChoices();
    }}, "All shows")) : "",
    Array.isArray(list) ? h("div", {class: "list"}, list) : list,
    p.pick ? confirmBox(p) : "");
  const again = el.querySelector(".list"); if (again) again.scrollTop = scroll;
}

function confirmBox(p) {
  const go = (replace) => async () => {
    const {label, has_file, ...ids} = p.pick;
    try {
      await api("pick", {id: p.id, ...ids, replace});
      picker = null; shown = ""; tell(`Importing as ${label}.`);
    } catch (e) {
      if (e.replace) { p.confirm = true; return drawChoices(); }
      if (e.message !== "signed out") tell(e.message, true);
    }
    refresh();
  };
  if (!p.confirm) return h("div", {class: "acts"}, h("button", {class: "main", type: "button",
    onclick: p.pick.has_file ? () => { p.confirm = true; drawChoices(); } : go(false)}, "Import as " + p.pick.label));
  return h("div", {class: "panel alert", role: "alert"},
    h("strong", {class: "warn"}, `Replace the existing file for ${p.pick.label}?`),
    h("p", {}, `${p.app} will delete the file you have now and use this one. You can only get it back if ${p.app} has a Recycling Bin set.`),
    h("div", {class: "acts"}, h("button", {class: "amber", type: "button", onclick: go(true)}, "Replace the file"),
      h("button", {type: "button", onclick: () => { p.confirm = false; drawChoices(); }}, "Keep the old file")));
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
  const forms = {};
  const section = (name, port) => {
    const a = s[name.toLowerCase()];
    const [on, onL] = tick(`Use ${name}`, a.on);
    const [url, urlL] = field("Address", a.url, {placeholder: `http://192.0.2.10:${port}`, inputmode: "url"});
    const [key, keyL] = field("API key", "", {type: "password", autocomplete: "new-password", placeholder: a.has_key ? "Saved. Type a new one to change it" : "From Settings > General"});
    const [local, localL] = field("Download folder", a.local_dir);
    const [seen, seenL] = field(`Same folder, as ${name} sees it`, a.app_dir, {placeholder: "Leave empty if it's the same"});
    const values = forms[name.toLowerCase()] = () => ({on: on.checked, url: url.value, key: key.value, local_dir: local.value, app_dir: seen.value});
    const fields = h("div", {class: "grid"}, urlL, keyL, localL, seenL);
    const test = tester(() => api("settings/test", {app: name, ...values()}));
    follows(on, fields, test);
    return h("section", {class: "panel"}, h("h2", {}, name), onL, fields, test);
  };
  const [free, freeL] = field("Free space to keep, in GB", s.min_free_gb, {type: "number", min: "0"});
  body(tabs(), section("Radarr", 7878), section("Sonarr", 8989),
    h("section", {class: "panel"}, h("h2", {}, "Downloads"), h("div", {class: "grid"}, freeL)),
    h("p", {class: "soft"}, "To change the password for these pages, run ", h("code", {}, "telegarr password"), " in the terminal."),
    h("div", {class: "acts"}, h("button", {class: "main", type: "button", onclick: async (e) => {
      const b = e.currentTarget; b.disabled = true;
      try {
        await api("settings", {radarr: forms.radarr(), sonarr: forms.sonarr(), min_free_gb: Number(free.value || 0)});
        await settings(); tell("Settings saved.");
      } catch (err) { tell(err.message, true); b.disabled = false; }
      window.scrollTo(0, 0);
    }}, "Save settings"), h("button", {type: "button", onclick: async () => { try { await api("logout", {}); } catch {} login(); }}, "Sign out")));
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
          const {latest} = await api("latest");
          update.replaceChildren(...(latest === s.version ? ["You have the latest version."]
            : latest ? [`Version ${latest} is on GitHub. Run `, h("code", {}, "update"), " in the terminal to install it."]
            : ["Couldn't read the latest version. Run ", h("code", {}, "update --check"), " in the terminal."]));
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
