"use strict";

const $ = (id) => document.getElementById(id);
const token = new URLSearchParams(location.search).get("token");
const labels = {
  worktrees: "Git-Worktrees",
  branches: "Git-Branches",
  deps: "Projektabhängigkeiten",
  builds: "Build-Ordner",
  browser_profiles: "Browserprofile",
  crx: "Chromium-Installationsreste",
  docker_images: "Docker-Images",
  docker_build_cache: "Docker-Build-Cache",
  caches: "Paket-Caches",
};
const pageSize = 100;
const groups = new Map();
const pages = new Map();
const expanded = new Set();
const chosen = new Set();
const svgNS = "http://www.w3.org/2000/svg";
let phase = "scanning";
let activeScan;
let info = {};
let preferences = null;

function tag(name, className = "", text = "") {
  const node = document.createElement(name);
  if (className) node.className = className;
  if (text) node.textContent = text;
  return node;
}

function icon(name, className = "") {
  const svg = document.createElementNS(svgNS, "svg");
  const use = document.createElementNS(svgNS, "use");
  use.setAttribute("href", "#i-" + name);
  svg.setAttribute("aria-hidden", "true");
  if (className) svg.setAttribute("class", className);
  svg.append(use);
  return svg;
}

function tile(key) {
  const el = tag("span", "tile " + key);
  el.append(icon(key));
  return el;
}

function bytes(n) {
  let index = 0;
  while (Math.abs(n) >= 1000 && index < 5) {
    n /= 1000;
    index++;
  }
  return n.toLocaleString("de-DE", {maximumFractionDigits: 1}) + " " +
    ["B", "KB", "MB", "GB", "TB", "PB"][index];
}

const count = (n) => n.toLocaleString("de-DE") + (n === 1 ? " Eintrag" : " Einträge");
const all = () => [...groups.values()].flat().filter(Boolean);
const selected = () => all().filter((item) => chosen.has(item.id));
const estimate = (items) => items.reduce((sum, item) => sum + item.estimated_c, 0);
const unknown = (items) => items.some((item) => item.size > 0 && !item.estimated_c);
const gain = (items) => unknown(items) && !estimate(items) ? "Offen" : bytes(estimate(items));
const date = (timestamp) => new Date(timestamp).toLocaleString("de-DE", {
  dateStyle: "short", timeStyle: "short",
});

async function request(path, data, signal) {
  let response;
  try {
    response = await fetch("/" + path, {
      method: data ? "POST" : "GET",
      headers: { "X-Agentsweep-Token": token, "Content-Type": "application/json" },
      body: JSON.stringify(data),
      signal,
    });
  } catch {
    throw Error("Keine Verbindung zu AgentSweep. Bitte die App erneut öffnen.");
  }
  if (!response.ok) {
    if (response.status === 403) throw Error("Zugriff verweigert. Bitte AgentSweep erneut öffnen.");
    const {detail} = await response.json().catch(() => ({}));
    throw Error(typeof detail === "string" ? detail : "Anfrage fehlgeschlagen. Bitte erneut versuchen.");
  }
  return response;
}
const json = async (path, data) => (await request(path, data)).json();

function disk(free) {
  const used = Math.max(0, info.total - free);
  const percent = info.total ? Math.round((100 * used) / info.total) : 0;
  $("volume").textContent = info.volume + " · " + bytes(info.total);
  $("used").textContent = bytes(used);
  $("free").textContent = bytes(free);
  $("percent").textContent = percent + " %";
  $("gauge").replaceChildren();
  for (let i = 0; i < 100; i++) {
    const tick = document.createElementNS(svgNS, "line");
    tick.setAttribute("x1", "120");
    tick.setAttribute("x2", "120");
    tick.setAttribute("y1", "9");
    tick.setAttribute("y2", "31");
    tick.setAttribute("stroke-width", "4.1");
    tick.setAttribute("transform", "rotate(" + (i * 3.6 + 1.8) + " 120 120)");
    tick.setAttribute("stroke", i < percent
      ? "hsl(" + (251 - 48 * i / percent) + " 89% 63%)" : "var(--track)");
    $("gauge").append(tick);
  }
}

// Match the path semantics and parent de-duplication in CleanService.unique.
function pathKey(path) {
  return info.windows ? path.toLowerCase() : path;
}
function parentSelected(item, paths) {
  if (!paths.size) return false;
  const path = pathKey(item.path);
  const sep = info.windows ? "\\" : "/";
  for (let n = path.lastIndexOf(sep); n > 0; n = path.lastIndexOf(sep, n - 1)) {
    if (paths.has(path.slice(0, n))) return true;
  }
  return false;
}
function parentPaths(items) {
  return new Set(items
    .filter((i) => !i.category.startsWith("docker_") && i.category !== "caches")
    .map((i) => pathKey(i.path)));
}
function select(items, value) {
  for (const item of items) {
    if (value && item.verdict.allowed) chosen.add(item.id);
    else chosen.delete(item.id);
  }
  if (value) {
    const pick = selected(), paths = parentPaths(pick);
    for (const item of pick) if (parentSelected(item, paths)) chosen.delete(item.id);
  }
  sync();
}

function sync() {
  const selectable = phase === "ready" || phase === "scanning";
  const pick = selected(), paths = parentPaths(pick);
  $("selection").textContent = count(pick.length);
  $("gain").textContent = gain(pick);
  $("uncertain").hidden = !unknown(pick);
  $("uncertain").textContent = "Docker, uv, pnpm und andere Laufwerke sind in der Schätzung nicht enthalten.";
  $("clean").disabled = phase !== "ready" || !pick.length;
  $("clean").querySelector("span").textContent = phase === "cleaning" ? "Räume auf …" : "Aufräumen";
  $("rescan").disabled = phase === "cleaning";
  $("settingsLink").disabled = phase === "cleaning";
  $("chooseRoot").disabled = phase === "cleaning";
  $("rescan").querySelector("use").setAttribute("href", phase === "scanning" ? "#i-stop" : "#i-refresh");
  $("rescan").querySelector("span").textContent = phase === "scanning" ? "Scan stoppen" : "Neu scannen";
  $("selectAll").disabled = phase !== "ready" || !all().some((i) => i.verdict.allowed);
  let allSelected = true;
  for (const [key, items] of groups) {
    const enabled = (items || []).filter((i) => i.verdict.allowed && !parentSelected(i, paths));
    const box = $(key).querySelector(".row input");
    const n = enabled.filter((i) => chosen.has(i.id)).length;
    box.disabled = !selectable || !enabled.length;
    box.checked = n > 0 && n === enabled.length;
    box.indeterminate = n > 0 && n < enabled.length;
    if (n < enabled.length) allSelected = false;
    const start = (pages.get(key) || 0) * pageSize;
    for (const i of (items || []).slice(start, start + pageSize)) {
      const field = $(i.id);
      if (!field) continue;
      const covered = parentSelected(i, paths);
      field.disabled = !selectable || !i.verdict.allowed || covered;
      field.checked = chosen.has(i.id);
      field.closest("label").querySelector(".covered").hidden = !covered;
    }
  }
  $("selectAll").textContent = allSelected && pick.length ? "Auswahl aufheben" : "Alle auswählen";
  $("selectAll").onclick = () => select(all(), !allSelected);
}

function entry(item) {
  const label = tag("label", "entry");
  const check = tag("input");
  check.type = "checkbox";
  check.id = item.id;
  check.onchange = () => select([item], check.checked);
  const details = tag("div", "details");
  const reason = tag("small", "", (item.verdict.allowed ? "" : "Geschützt · ") + item.verdict.reason +
    (item.shared ? " · " + bytes(item.shared) + " mehrfach verlinkt" : ""));
  if (!item.verdict.allowed) reason.prepend(icon("lock"));
  details.append(tag("span", "", item.path), reason, tag("small", "covered", "In der übergeordneten Auswahl enthalten"));
  label.append(check, details, tag("time", "", item.activity ? date(item.activity) : "–"), tag("span", "bytes", bytes(item.size)));
  return label;
}

function pagination(key, start, length) {
  const bar = tag("div", "pagebar");
  const step = (title, offset, disabled) => {
    const btn = tag("button", "link", title);
    btn.disabled = disabled;
    btn.onclick = () => {
      pages.set(key, (pages.get(key) || 0) + offset);
      draw(key);
      sync();
      $(key).querySelector(".row button").focus({preventScroll: true});
    };
    return btn;
  };
  bar.append(step("Zurück", -1, start === 0),
    (start + 1) + "–" + Math.min(start + pageSize, length) + " von " + length,
    step("Weiter", 1, start + pageSize >= length));
  return bar;
}

function draw(key) {
  let article = $(key);
  if (!article) {
    article = tag("article");
    article.id = key;
    $("list").append(article);
  }
  const items = groups.get(key);
  const title = labels[key] ?? key;
  const row = tag("div", "row");
  const box = tag("input");
  box.type = "checkbox";
  box.setAttribute("aria-label", title + " auswählen");
  box.onchange = () => select(items, box.checked);
  const button = tag("button");
  button.setAttribute("aria-expanded", expanded.has(key));
  button.onclick = () => {
    if (expanded.has(key)) expanded.delete(key);
    else expanded.add(key);
    draw(key);
    sync();
    article.querySelector(".row button").focus({preventScroll: true});
  };
  const pending = phase === "scanning" ? "Wird geprüft …" : "Nicht geprüft";
  const quantity = tag("span", "count", pending);
  let size = "–";
  if (items) {
    const allowed = items.filter((i) => i.verdict.allowed);
    const unavailable = items.length && !allowed.length &&
      items.every((i) => i.path === key || (key === "caches" && ["uv","npm","pnpm"].includes(i.path)));
    if (unavailable) {
      quantity.textContent = "Nicht verfügbar";
    } else if (!items.length) {
      quantity.textContent = "Keine Einträge";
    } else if (!allowed.length) {
      quantity.textContent = items.length + " geschützt";
      quantity.prepend(icon("lock"));
    } else {
      quantity.textContent = count(allowed.length);
      size = bytes(allowed.reduce((total, item) => total + item.size, 0));
      if (items.length > allowed.length) {
        quantity.textContent = allowed.length + " von " + items.length + " wählbar";
        quantity.title = count(allowed.length) + " auswählbar · " + (items.length - allowed.length) + " geschützt";
      }
    }
  }
  button.append(tile(key), tag("span", "name", title), quantity, tag("span", "bytes", size), icon("chevron", "arrow"));
  row.append(box, button);
  article.replaceChildren(row);
  if (!expanded.has(key)) return;
  if (!items || !items.length) {
    article.append(tag("p", "empty-group", items ? "Keine passenden Dateien oder Ordner gefunden." : pending));
    return;
  }
  const start = (pages.get(key) || 0) * pageSize;
  if (items.length > pageSize) article.append(pagination(key, start, items.length));
  article.append(...items.slice(start, start + pageSize).map(entry));
}

function notice(message = "", error = false) {
  $("notice").textContent = message;
  $("notice").classList.toggle("error", error);
}
function status(next, message) {
  phase = next;
  $("status").dataset.phase = next;
  $("status").textContent = message;
  sync();
}

async function scan(keepNotice = false) {
  const controller = new AbortController();
  activeScan = controller;
  chosen.clear();
  groups.clear();
  pages.clear();
  expanded.clear();
  $("list").replaceChildren();
  if (!keepNotice) notice();
  status("scanning", "Scan wird vorbereitet …");
  try {
    info = await (await request("disk", undefined, controller.signal)).json();
    disk(info.free);
    $("settingsLink").hidden = !info.settings;
    $("missing").hidden = !info.missing_roots;
    for (const key of info.categories) {
      groups.set(key, null);
      draw(key);
    }
    status("scanning", "0 von " + groups.size + " Kategorien geprüft");
    const response = await request("scan", {}, controller.signal);
    let completed = 0;
    function consume(line) {
      const {category, items} = JSON.parse(line);
      if (groups.get(category) !== null || !Array.isArray(items)) throw Error("Ungültiges Scan-Ergebnis.");
      groups.set(category, items);
      draw(category);
      status("scanning", ++completed + " von " + groups.size + " Kategorien geprüft");
    }
    if (response.body && window.TextDecoderStream) {
      const reader = response.body.pipeThrough(new TextDecoderStream()).getReader();
      let buffer = "";
      while (true) {
        const {done, value} = await reader.read();
        if (done) break;
        const lines = (buffer + value).split("\n");
        buffer = lines.pop();
        for (const line of lines) consume(line);
      }
      if (buffer) consume(buffer);
    } else {
      (await response.text()).trim().split("\n").forEach(consume);
    }
    if (completed !== groups.size) throw Error("Scan unvollständig. Bitte neu scannen.");
    const now = new Date().toLocaleTimeString("de-DE", {hour: "2-digit", minute: "2-digit"});
    const available = all().filter((i) => i.verdict.allowed).length;
    status("ready", "Letzter Scan um " + now + " Uhr · " +
      (available ? count(available) + " auswählbar" : "Keine auswählbaren Einträge"));
  } catch (error) {
    if (activeScan !== controller) return;
    chosen.clear();
    if (controller.signal.aborted) {
      status("stopped", "Scan gestoppt. Zum Aufräumen bitte neu scannen.");
    } else {
      notice(error.message, true);
      status("error", "Scan abgebrochen");
    }
    for (const [key, items] of groups) if (!items) draw(key);
    sync();
  } finally {
    if (activeScan === controller) activeScan = null;
  }
}

function review() {
  const items = selected();
  if (phase !== "ready" || !items.length) return;
  $("proposal").textContent = count(items.length) + " ausgewählt. " +
    (unknown(items) ? "Der tatsächliche Gewinn steht erst danach fest."
    : "Du gewinnst voraussichtlich " + gain(items).replace(" ", "\u00a0") + " Speicherplatz.");
  $("review").replaceChildren();
  for (const [key, entries] of groups) {
    const n = entries.filter((item) => chosen.has(item.id)).length;
    if (!n) continue;
    const row = tag("div", "review-line");
    row.append(labels[key], tag("strong","",String(n)));
    $("review").append(row);
  }
  $("warning").textContent = "Gelöschte Dateien landen nicht im Papierkorb." +
    (items.some((i) => i.category === "worktrees") ? " Worktrees werden mit allen Unterordnern entfernt." : "") +
    (items.some((i) => i.category === "branches") ? " Branches werden nur lokal gelöscht." : "") +
    (items.some((i) => i.category === "docker_images") ? " Lokale Docker-Images können unwiederbringlich verloren gehen." : "");
  $("dialog").showModal();
}

async function clean() {
  $("dialog").close();
  const items = selected();
  if (!items.length || phase !== "ready") return;
  status("cleaning", "Auswahl wird geprüft und bereinigt …");
  try {
    const report = await json("clean", {ids: items.map((i) => i.id)});
    const failures = report.results.filter((r) => !r.success);
    const names = new Map(items.map((i) => [i.id, i.path]));
    const difference = bytes(Math.abs(report.gained)) + (report.gained < 0 ? " weniger frei" : " mehr frei");
    notice((report.results.length - failures.length) + " bereinigt · " + difference, failures.length === report.results.length);
    if (failures.length) {
      const details = tag("details"), list = tag("ul");
      for (const r of failures) list.append(tag("li", "", names.get(r.id) + " – " + r.reason));
      details.append(tag("summary", "", count(failures.length) + " übersprungen"), list);
      $("notice").append(details);
    }
    disk(report.free);
    window.scrollTo(0, 0);
    await scan(true);
  } catch (error) {
    chosen.clear();
    notice(error.message, true);
    status("error", "Bereinigung unterbrochen. Bitte neu scannen.");
  }
}

async function historyView() {
  const panel = $("historyList");
  panel.replaceChildren();
  $("refreshHistory").disabled = true;
  try {
    const rows = await json("history");
    if (!rows.length) {
      const empty = tag("div", "placeholder");
      empty.append(icon("history"), tag("h2", "", "Noch keine Bereinigungen"),
        tag("p", "", "Nach dem ersten Aufräumen siehst du hier, was entfernt oder übersprungen wurde."));
      panel.append(empty);
    }
    for (const row of rows) {
      const item = tag("div", "history-entry");
      const details = tag("div", "details");
      details.append(tag("span", "", row.path), tag("small", "", (labels[row.category] ?? row.category) + " · " + bytes(row.size) + " · " + row.reason));
      const outcome = tag("span", row.success ? "state" : "state skipped",
        row.success ? "Bereinigt" : "Übersprungen");
      outcome.prepend(icon(row.success ? "check" : "lock"));
      item.append(tile(row.category), details, outcome, tag("time", "", date(row.time)));
      panel.append(item);
    }
  } catch (error) {
    panel.append(tag("p", "placeholder", error.message));
  } finally {
    $("refreshHistory").disabled = false;
  }
}

function addPath(target, value = "") {
  const field = tag("div", "path-field");
  const input = tag("input");
  input.type = "text";
  input.value = value;
  input.placeholder = info.windows ? "C:\\Projekte" : "/home/user/dev";
  input.setAttribute("aria-label", target === "roots" ? "Projektordner" : "Geschützter Pfad");
  input.required = true;
  field.append(input);
  function action(name, title, handle) {
    const button = tag("button");
    button.type = "button";
    button.title = title;
    button.setAttribute("aria-label", title);
    button.append(icon(name));
    button.onclick = handle;
    field.append(button);
  }
  if (preferences.pick_folder) {
    action("folder", "Ordner wählen", async () => {
      try {
        const {path} = await json("folder", {});
        if (path) input.value = path;
      } catch (error) {
        $("settingsError").textContent = error.message;
      }
    });
  }
  action("close", "Pfad entfernen", () => field.remove());
  $(target).append(field);
  if (!value) input.focus();
}

async function settingsView() {
  if (preferences) return;
  $("settingsError").textContent = "";
  $("save").disabled = true;
  for (const button of document.querySelectorAll(".add")) button.disabled = true;
  try {
    preferences = await json("settings");
    $("configPath").textContent = preferences.config;
    for (const key of ["roots", "protected"]) {
      $(key).replaceChildren();
      for (const path of preferences[key]) addPath(key, path);
    }
    $("ages").replaceChildren();
    for (const [key, days] of Object.entries(preferences.max_age_days)) {
      const label = tag("label", "age-field", labels[key]);
      const input = tag("input");
      input.type = "number";
      input.min = 0;
      input.step = 1;
      input.required = true;
      input.name = key;
      input.value = days;
      const unit = tag("span");
      input.oninput = () => { unit.textContent = input.valueAsNumber === 1 ? "Tag" : "Tage"; };
      input.oninput();
      label.append(input, unit);
      $("ages").append(label);
    }
    $("save").disabled = false;
    for (const button of document.querySelectorAll(".add")) button.disabled = false;
  } catch (error) {
    $("settingsError").textContent = error.message;
  }
}

async function saveSettings(event) {
  event.preventDefault();
  if (!preferences || $("save").disabled) return;
  $("save").disabled = true;
  $("settingsError").textContent = "";
  try {
    if (activeScan) activeScan.abort();
    const paths = (id) => [...$(id).querySelectorAll("input")].map((el) => el.value);
    const ages = [...$("ages").querySelectorAll("input")].map((el) => [el.name, el.valueAsNumber]);
    const body = {roots: paths("roots"), protected: paths("protected"), max_age_days: Object.fromEntries(ages)};
    await json("settings", body);
    preferences = null;
    show("sweep");
    notice("Einstellungen gespeichert.");
    scan(true);
  } catch (error) {
    $("settingsError").textContent = error.message;
  } finally {
    $("save").disabled = false;
  }
}

function show(name) {
  for (const button of document.querySelectorAll("[data-view]")) {
    const id = button.dataset.view;
    $(id).hidden = id !== name;
    if (id === name) button.setAttribute("aria-current", "page");
    else button.removeAttribute("aria-current");
  }
  window.scrollTo(0, 0);
  if (name === "history") historyView();
  if (name === "settings") settingsView();
}

for (const button of document.querySelectorAll("[data-view]")) {
  button.onclick = () => show(button.dataset.view);
}
for (const button of document.querySelectorAll(".add")) {
  button.onclick = () => addPath(button.dataset.target);
}
$("discard").onclick = () => { preferences = null; show("sweep"); };
$("chooseRoot").onclick = () => show("settings");
$("preferences").onsubmit = saveSettings;
$("refreshHistory").onclick = historyView;
$("rescan").onclick = () => activeScan ? activeScan.abort() : scan();
$("clean").onclick = review;
$("cancel").onclick = () => $("dialog").close();
$("confirm").onclick = clean;
scan();
