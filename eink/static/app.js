const $ = (selector) => document.querySelector(selector);

export function el(tag, props = {}, ...children) {
  const node = Object.assign(document.createElement(tag), props);
  node.append(...children.filter((c) => c != null));
  return node;
}

export async function api(method, path, data) {
  const form = data instanceof FormData;
  let response;
  try {
    response = await fetch(path, {
      method,
      headers: { "X-Frame-App": "1", ...(data && !form ? { "Content-Type": "application/json" } : {}) },
      body: form ? data : data && JSON.stringify(data),
    });
  } catch {
    throw new Error("The frame is not answering. Is it on, and on the same network?");
  }
  const result = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(result.error || `Something went wrong (${response.status}).`);
  return result;
}

let toastTimer;
export function toast(message) {
  $("#toast").textContent = message;
  $("#toast").classList.add("on");
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => $("#toast").classList.remove("on"), 4000);
}

// Runs an action and shows what went wrong, if anything.
export async function attempt(action) {
  try { return await action(); } catch (error) { toast(error.message); }
}

// --- forms built from the field descriptions in eink/fields.py ---------------

let fieldCount = 0;
function buildForm(form, fields, values, onChange, onInput = () => {}) {
  form.onsubmit = (event) => event.preventDefault();
  form.replaceChildren(...fields.map((field) => {
    const id = `field-${++fieldCount}`;
    const value = values[field.key];
    let input, output, read;
    if (field.type === "select") {
      input = el("select", { id }, ...field.options.map((o, i) =>
        el("option", { value: i, textContent: o.label, selected: o.value === value })));
      read = () => field.options[input.value].value;
    } else if (field.type === "toggle") {
      input = el("input", { id, type: "checkbox", className: "switch", checked: value });
      read = () => input.checked;
    } else if (field.type === "slider") {
      input = el("input", { id, type: "range", min: field.min, max: field.max, step: field.step });
      input.value = value;
      output = el("output", { textContent: value });
      read = () => Number(input.value);
    } else if (field.type === "hours") {
      return hoursField(id, field, value, onChange);
    } else {
      input = el("input", { id, type: "text", value, maxLength: field.max_length });
      read = () => input.value;
    }
    input.addEventListener("input", () => {
      if (output) output.textContent = input.value;
      onInput(field.key, read());
    });
    input.addEventListener("change", () => onChange(field.key, read()));
    const label = el("label", { htmlFor: id }, field.label, output);
    const help = field.help ? el("small", { textContent: field.help }) : null;
    if (field.type !== "toggle") return el("div", { className: "field" }, label, input, help);
    label.append(input);
    return el("div", { className: "field" }, label, help);
  }));
}

// Any number of tracks with two handles each, in half hours.
function hoursField(id, field, value, onChange) {
  const time = (h) => `${String(Math.floor(h)).padStart(2, "0")}:${h % 1 ? "30" : "00"}`;
  const list = el("div", { className: "ranges" });
  const add = el("button", { type: "button", textContent: "Add more hours" });
  let ranges = value;

  const save = async () => {
    const saved = await onChange(field.key, ranges);
    if (saved) { ranges = saved[field.key]; draw(); }      // overlapping ones come back joined
  };
  // The middle of the longest free stretch.
  const free = () => {
    const edges = [0, ...ranges.flat(), 24];
    let best = [0, 0];
    for (let i = 0; i < edges.length; i += 2) if (edges[i + 1] - edges[i] > best[1] - best[0]) best = [edges[i], edges[i + 1]];
    const length = Math.min(2, (best[1] - best[0]) / 2);
    const start = Math.floor(best[0] + best[1] - length) / 2;
    return length >= 0.5 && ranges.length < 8 ? [start, start + Math.ceil(length * 2) / 2] : null;
  };
  add.onclick = () => { ranges = [...ranges, free()].sort((a, b) => a[0] - b[0]); save(); };

  function row(range, index) {
    const handle = (name, start) => {
      const input = el("input", { type: "range", min: 0, max: 24, step: 0.5, ariaLabel: name });
      input.value = start;
      return input;
    };
    const from = handle("From", range[0]), to = handle("To", range[1]);
    const output = el("output");
    const track = el("div", { className: "two-handles" }, from, to);
    const show = () => {
      output.textContent = `${time(+from.value)} - ${time(+to.value)}`;
      from.ariaValueText = time(+from.value);
      to.ariaValueText = time(+to.value);
      track.style.setProperty("--from", from.value / 24);
      track.style.setProperty("--to", to.value / 24);
      from.style.zIndex = from.value > 12 ? 2 : 1;     // keeps both reachable when they meet
    };
    from.oninput = () => { if (+from.value >= +to.value) from.value = to.value - 0.5; show(); };
    to.oninput = () => { if (+to.value <= +from.value) to.value = +from.value + 0.5; show(); };
    from.onchange = to.onchange = () => { ranges = ranges.with(index, [+from.value, +to.value]); save(); };
    show();
    const remove = el("button", { type: "button", textContent: "Remove", ariaLabel: `Remove ${output.textContent}`, hidden: ranges.length < 2 });
    remove.onclick = () => { ranges = ranges.toSpliced(index, 1); save(); };
    return el("div", { className: "range" }, output, track, remove);
  }
  function draw() {
    list.replaceChildren(...ranges.map(row));
    add.hidden = !free();
  }
  draw();
  return el("div", { className: "field", role: "group", ariaLabel: field.label },
    el("label", { textContent: field.label }), list, add, field.help ? el("small", { textContent: field.help }) : null);
}

// --- now showing --------------------------------------------------------------

let status = null;
let clockOffset = 0;      // the Pi's clock minus ours

function duration(seconds) {
  seconds = Math.max(0, Math.round(seconds));
  const h = Math.floor(seconds / 3600), m = Math.floor((seconds % 3600) / 60);
  if (h) return `${h} h ${m} min`;
  if (m) return `${m} min ${String(seconds % 60).padStart(2, "0")} s`;
  return `${seconds} s`;
}

function applyStatus(next) {
  status = next;
  clockOffset = next.now - Date.now() / 1000;
  const off = next.power === "off", still = off || next.asleep, updating = Boolean(next.busy || next.queued.length);

  const picture = $("#picture");
  const src = next.frame ? `/api/current.png?v=${next.frame}` : "";
  if (src && picture.getAttribute("src") !== src) picture.src = src;
  picture.hidden = !src;
  $("#empty").hidden = Boolean(src);
  $("#empty").textContent = updating ? "Drawing the first picture…"
    : next.nothing_to_show ? "No pictures yet. Add some to the carousel on the Plugins page."
    : "Nothing on the display yet. Turn on a plugin to begin.";
  $("#frame").classList.toggle("updating", updating);
  $("#frame").classList.toggle("portrait", next.size[1] > next.size[0]);
  $("#frame").style.setProperty("--shape", `${next.size[0]} / ${next.size[1]}`);

  $("#title").textContent = off ? "Display is off" : next.asleep ? "Display is asleep" : next.plugin_name || "Nothing to show";
  $("#caption").textContent = off ? "Turn it on in Settings." : next.asleep ? "Outside its working hours." : next.caption;
  const problem = next.error || (next.nothing_to_show && next.frame ? "No plugin has anything new to show." : "");
  $("#problem").textContent = problem;
  $("#problem").hidden = !problem;

  $("#pause").textContent = next.paused ? "Resume" : "Pause";
  $("#pause").disabled = still;
  $("#clock").textContent = `The clock of the Pi says ${next.clock}.`;
  document.querySelectorAll("[data-command]").forEach((button) => { button.disabled = still; });
  $("#power").textContent = off ? "Turn on" : "Turn off";
  $("#power-text").textContent = off
    ? "The display is off: blank, asleep, and not changing."
    : "Turning it off clears the picture and stops all changes until you turn it on again.";
  tick();
}

function tick() {
  if (!status) return;
  const now = Date.now() / 1000 + clockOffset;
  const change = status.next_change;
  let line = "", progress = 0;
  if (status.busy === "refreshing") line = "Updating the display. This takes about half a minute.";
  else if (status.busy || status.queued.length) line = "Preparing the next picture…";
  else if (status.power === "off") line = "";
  else if (status.paused && !status.asleep) line = "Paused. This picture stays until you resume.";
  else if (change) {
    const left = change.at - now;
    const what = change.action === "wake" ? "Wakes up in" : change.action === "sleep" ? "Goes to sleep in"
      : change.action === "refresh" ? "Refreshes in" : status.next_plugin === status.plugin_name
      ? "Next picture in" : `${status.next_plugin} in`;
    line = left > 0 ? `${what} ${duration(left)}` : "Any moment now…";
    progress = 1 - left / Math.max(change.at - (status.started || status.shown_at || now), 1);
  }
  if ($("#state").textContent !== line) $("#state").textContent = line;
  document.querySelectorAll("#inks i").forEach((bar, i) => {
    bar.style.setProperty("--n", i);
    bar.style.setProperty("--fill", Math.min(Math.max(progress * 6 - i, 0), 1));
  });
}

let pollTimer, wasLost = false;
async function poll() {
  clearTimeout(pollTimer);
  if (document.hidden) return;
  try {
    applyStatus(await api("GET", "/api/status"));
    if (wasLost) { wasLost = false; route(); }      // reload the page's data after a restart
  } catch (error) {
    wasLost = true;
    $("#problem").textContent = error.message;
    $("#problem").hidden = false;
  }
  clearTimeout(pollTimer);
  pollTimer = setTimeout(poll, status?.busy || status?.queued.length ? 1500 : 5000);
}

async function command(name, plugin) {
  await attempt(async () => applyStatus(await api("POST", `/api/command/${name}`, { plugin })));
  poll();
}

async function saveSettings(values) {
  const saved = await attempt(async () => {
    const result = await api("PUT", "/api/settings", values);
    toast("Saved");
    return result;
  });
  poll();
  return saved;
}

async function showNow() {
  const { values, timing } = await api("GET", "/api/settings");
  buildForm($("#timing"), timing, values, (key, value) => saveSettings({ [key]: value }));
}

// --- plugins --------------------------------------------------------------------

const pluginUis = new Map();      // kept, so an upload goes on while you look around

function pluginUi(plugin) {
  const known = pluginUis.get(plugin.id);
  if (known) {
    known.reload?.();
    return known.node;
  }
  const entry = { node: el("div", { className: "plugin-ui" }) };
  pluginUis.set(plugin.id, entry);
  import(`/plugins/${plugin.id}/ui.js`)
    .then((module) => module.default(entry.node, { base: `/api/plugins/${plugin.id}`, plugin, api, el, toast, attempt, poll }))
    .then((reload) => { entry.reload = reload && (() => attempt(reload)); })
    .catch((error) => {
      pluginUis.delete(plugin.id);
      entry.node.textContent = `This plugin's page did not load: ${error.message}`;
    });
  return entry.node;
}

async function showPlugins(id) {
  const { plugins, broken } = await api("GET", "/api/plugins");
  if (location.hash !== (id ? `#plugins/${id}` : "#plugins")) return;     // moved on meanwhile
  const plugin = plugins.find((p) => p.id === id);
  const failed = broken.find((b) => b.id === id);
  $("#plugin-overview").hidden = Boolean(plugin || failed);
  $("#plugin-detail").hidden = !(plugin || failed);

  if (plugin || failed) {
    const enabled = plugins.filter((p) => p.enabled).map((p) => p.id);
    $("#plugin-detail").replaceChildren(
      el("a", { className: "back", href: "#plugins", textContent: "← All plugins" }),
      plugin ? pluginCard(plugin, enabled) : el("section", { className: "card" }, el("h1", { textContent: id }),
        el("p", { className: "problem", textContent: `Could not be loaded. ${failed.error}` })));
    return;
  }
  const tile = (id, name, kind, note) =>
    el("a", { className: `tile ${kind}`, href: `#plugins/${id}`, ariaLabel: `${name}, ${note}` },
      el("img", { src: `/plugins/${id}/icon.svg`, alt: "", width: 68, height: 68 }), el("span", { textContent: name }));
  $("#plugin-grid").replaceChildren(
    ...plugins.map((p) => tile(p.id, p.name, `${p.enabled ? "on" : ""} ${p.error || (p.enabled && p.key_note && p.key_required) ? "failed" : ""}`, p.enabled ? "on" : "off")),
    ...broken.map((b) => tile(b.id, b.id, "failed", "could not be loaded")));
}

function pluginCard(plugin, enabled) {
  const place = enabled.indexOf(plugin.id);
  const savePlaylist = (ids) => attempt(() => api("PUT", "/api/playlist", { ids })).then(() => showPlugins(plugin.id)).then(poll);
  const move = (step) => {
    const ids = enabled.filter((id) => id !== plugin.id);
    ids.splice(place + step, 0, plugin.id);
    savePlaylist(ids);
    toast(step < 0 ? "Moved earlier" : "Moved later");
  };
  const toggle = el("input", { type: "checkbox", className: "switch", checked: plugin.enabled, ariaLabel: `Use ${plugin.name}` });
  toggle.onchange = () => savePlaylist(toggle.checked ? [...enabled, plugin.id] : enabled.filter((id) => id !== plugin.id));
  const form = el("form", { className: "fields" });
  buildForm(form, plugin.settings, plugin.values, (key, value) => attempt(async () => {
    await api("PUT", `/api/plugins/${plugin.id}/settings`, { [key]: value });
    toast("Saved. Used from the next refresh.");
  }));
  const showNow = () => { command("show", plugin.id); toast(`${plugin.name} is on its way`); };
  return el("section", { className: "card plugin" },
    el("div", { className: "plugin-head" },
      el("img", { src: `/plugins/${plugin.id}/icon.svg`, alt: "", width: 56, height: 56 }),
      el("div", {}, el("h1", { textContent: plugin.name }), el("p", { className: "muted", textContent: plugin.description })), toggle),
    plugin.key_note ? el("p", { className: plugin.key_required ? "problem" : "muted small", textContent: plugin.key_note }) : null,
    plugin.error && plugin.error !== plugin.key_note ? el("p", { className: "problem", textContent: plugin.error }) : null,
    plugin.enabled ? el("div", { className: "buttons" },
      el("button", { textContent: "Show now", onclick: showNow }),
      enabled.length > 1 ? el("button", { textContent: "Move earlier", disabled: place === 0, onclick: () => move(-1) }) : null,
      enabled.length > 1 ? el("button", { textContent: "Move later", disabled: place === enabled.length - 1, onclick: () => move(1) }) : null) : null,
    plugin.settings.length ? form : null,
    plugin.ui ? pluginUi(plugin) : null);
}

// --- settings ---------------------------------------------------------------------

async function showActive() {
  const active = (await api("GET", "/api/plugins")).plugins.filter((p) => p.enabled);
  const turnOff = (plugin) => attempt(async () => {
    await api("PUT", "/api/playlist", { ids: active.filter((p) => p !== plugin).map((p) => p.id) });
    toast(`${plugin.name} is off`);
    await showActive();
    poll();
  });
  $("#active").replaceChildren(...active.map((plugin) => el("li", {},
    el("img", { src: `/plugins/${plugin.id}/icon.svg`, alt: "", width: 40, height: 40 }),
    el("a", { href: `#plugins/${plugin.id}`, textContent: plugin.name }),
    el("button", { textContent: "Turn off", ariaLabel: `Turn off ${plugin.name}`, onclick: () => turnOff(plugin) }))));
  if (!active.length) $("#active").append(el("li", { className: "muted", textContent: "None. The display keeps its last picture." }));
}

let tuning = {}, previewTimer, previewUrl;

function updatePreview() {
  clearTimeout(previewTimer);
  previewTimer = setTimeout(async () => {
    const response = await fetch(`/api/preview.png?${new URLSearchParams(tuning)}`).catch(() => null);
    $("#preview").hidden = !response?.ok;
    if (!response?.ok) return;
    URL.revokeObjectURL(previewUrl);
    $("#preview").src = previewUrl = URL.createObjectURL(await response.blob());
  }, 200);
}

async function showSettings() {
  const [settings, system] = await Promise.all([api("GET", "/api/settings"), api("GET", "/api/system"), showActive()]);
  buildForm($("#hours"), settings.hours, settings.values, (key, value) => saveSettings({ [key]: value }));
  buildForm($("#mounting"), settings.mounting, settings.values, (key, value) => saveSettings({ [key]: value }));

  const start = (values) => {
    tuning = Object.fromEntries(settings.picture.map((f) => [f.key, values[f.key]]));
    const changed = (key, value) => { tuning[key] = value; $("#tuning-save").disabled = false; updatePreview(); };
    buildForm($("#tuning"), settings.picture, tuning, () => {}, changed);
    updatePreview();
  };
  start(settings.values);
  $("#tuning-save").disabled = true;
  $("#tuning-save").onclick = async () => { $("#tuning-save").disabled = true; await saveSettings(tuning); };
  $("#tuning-reset").onclick = () => {
    start(Object.fromEntries(settings.picture.map((f) => [f.key, f.default])));
    $("#tuning-save").disabled = false;
  };

  const rows = {
    "Version": system.version || "not from git",
    "Display driver": system.driver === "mock" ? "Pretend display (no real panel)" : "Waveshare 7.3″ E6",
    "Dots": system.fine_dots ? "Fine" : "Coarse, because gcc is missing",
    "Machine": system.machine,
    "Temperature": system.temperature && `${system.temperature.toFixed(0)} °C`,
    "Memory used": system.memory_used && `${system.memory_used}%`,
    "Free space": `${(system.disk_free / 1e9).toFixed(1)} GB`,
    "Running for": duration(system.uptime),
  };
  $("#system").replaceChildren(...Object.entries(rows).filter(([, v]) => v).flatMap(([k, v]) =>
    [el("dt", { textContent: k }), el("dd", { textContent: v })]));
  document.querySelectorAll("[data-system]").forEach((b) => { b.disabled = !system.can_restart; });
}

// --- wiring -------------------------------------------------------------------------

const pages = { now: showNow, plugins: showPlugins, settings: showSettings };

function route() {
  const [name, detail] = location.hash.slice(1).split("/");
  const page = Object.hasOwn(pages, name) ? name : "now";
  document.querySelectorAll("main").forEach((main) => { main.hidden = main.id !== page; });
  document.querySelectorAll("nav a").forEach((a) =>
    a.hash === `#${page}` ? a.setAttribute("aria-current", "page") : a.removeAttribute("aria-current"));
  attempt(() => pages[page](detail));
}

document.querySelectorAll("[data-command]").forEach((button) => {
  button.onclick = () => {
    command(button.dataset.command);
    // Afterwards, saving brings the photo back, also when the look stays the same.
    if (button.dataset.command === "compare") $("#tuning-save").disabled = false;
  };
});
$("#pause").onclick = () => attempt(async () => applyStatus(await api("POST", "/api/pause", { paused: !status?.paused })));
$("#power").onclick = () => command(status?.power === "off" ? "on" : "off");
document.querySelectorAll("[data-system]").forEach((button) => {
  button.onclick = () => {
    if (button.dataset.confirm && !confirm(button.dataset.confirm)) return;
    attempt(async () => {
      await api("POST", `/api/system/${button.dataset.system}`, {});
      toast({ restart: "Restarting. Back in a few seconds.", reboot: "Rebooting. Back in about a minute.", poweroff: "Shutting down." }[button.dataset.system]);
    });
  };
});
addEventListener("hashchange", () => { scrollTo(0, 0); route(); });
document.addEventListener("visibilitychange", poll);
setInterval(tick, 1000);
route();
poll();
