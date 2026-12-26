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
  const dependent = [];       // [node, key of the switch that shows it]
  const showDependent = (key, on) => dependent.forEach(([node, other]) => { if (other === key) node.hidden = !on; });
  form.replaceChildren(...fields.filter((field) => field.type !== "days").map((field) => {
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
      const node = hoursField(field, values, onChange);
      if (field.only_if) {
        dependent.push([node, field.only_if]);
        node.hidden = !values[field.only_if];
      }
      return node;
    } else {
      input = el("input", { id, type: "text", value, maxLength: field.max_length });
      read = () => input.value;
    }
    input.addEventListener("input", () => {
      if (output) output.textContent = input.value;
      onInput(field.key, read());
    });
    input.addEventListener("change", () => {
      if (field.type === "toggle") showDependent(field.key, read());
      onChange(field.key, read());
    });
    const label = el("label", { htmlFor: id }, field.label, output);
    const help = field.help ? el("small", { textContent: field.help }) : null;
    if (field.type !== "toggle") return el("div", { className: field.type === "slider" ? "field" : "field row" }, label, input, help);
    label.append(input);
    return el("div", { className: "field" }, label, help);
  }));
}

// Any number of time spans, to type or to drag. Saved in hours, handled in minutes.
// With field.days, single days of the week can have their own.
const DAY = 24 * 60;
const WEEK = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"];
function hoursField(field, values, onChange) {
  const time = (m) => [Math.floor(m / 60), m % 60].map((n) => String(n).padStart(2, "0")).join(":");
  const list = el("div", { className: "ranges" });
  const add = el("button", { type: "button", textContent: "Add more hours" });
  let day = null;             // the chosen day, 0 is Monday; null is every day
  const single = () => values[field.days] || {};
  const follows = (d) => typeof single()[d] === "number" ? single()[d] : null;     // "same as Monday"
  const source = (d) => follows(d) === null ? d : source(follows(d));
  const leadsHere = (d) => d === day || (follows(d) !== null && leadsHere(follows(d)));     // would go in circles
  const hoursOf = (d) => single()[source(d)] ?? values[field.key];
  let ranges = hoursOf(day);

  const store = async (key, value) => {
    const saved = await onChange(key, value);
    if (saved) values = saved;      // overlapping ones come back joined
    ranges = hoursOf(day);
    draw();
    return saved;
  };
  const save = () => day === null ? store(field.key, ranges) : store(field.days, { ...single(), [day]: ranges });

  const choose = (d) => { day = d; ranges = hoursOf(day); draw(); };
  const dayButton = (d, name, short) => el("button", { type: "button", textContent: short, ariaLabel: name, onclick: () => choose(d) });
  const buttons = field.days ? [dayButton(null, "Every day", "Every day"), ...WEEK.map((name, d) => dayButton(d, name, name.slice(0, 3)))] : [];
  const kind = el("select", { ariaLabel: "Hours of this day" });
  const kinds = () => [["same", "Same as every day"],
    ...WEEK.map((name, d) => [String(d), `Same as ${name}`]).filter(([d]) => !leadsHere(+d)),
    ["own", "Its own hours"], ["off", "Asleep all day"]];
  kind.onchange = () => {
    if (kind.value === "same") {
      const { [day]: _, ...others } = single();
      store(field.days, others);
    } else if (WEEK[kind.value]) {
      store(field.days, { ...single(), [day]: +kind.value });
    } else {
      ranges = kind.value === "off" ? [] : ranges.length ? ranges : values[field.key];
      save();
    }
  };
  const summary = el("p", { className: "muted" });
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
    const minutes = range.map((hour) => Math.round(hour * 60));
    const slider = (name, value) => {
      const input = el("input", { type: "range", min: 0, max: DAY, step: 1, ariaLabel: name });
      input.value = value;
      // Dragging goes in steps of 5 minutes, the arrow keys in single ones.
      input.onpointerdown = () => { input.dragged = true; };
      input.onkeydown = () => { input.dragged = false; };
      return input;
    };
    // Not the browser's own time box: that one shows AM and PM on some computers.
    const clock = (name) => el("input", { type: "text", inputMode: "numeric", maxLength: 5, ariaLabel: `${name}, such as 5:30`,
      onfocus: (event) => event.target.select() });
    const from = slider("From", minutes[0]), to = slider("To", minutes[1]);
    const typedFrom = clock("From"), typedTo = clock("To");
    const track = el("div", { className: "two-handles" }, from, to);
    const show = () => {
      typedFrom.value = time(+from.value);
      typedTo.value = time(+to.value);
      from.ariaValueText = time(+from.value);
      to.ariaValueText = time(+to.value);
      track.style.setProperty("--from", from.value / DAY);
      track.style.setProperty("--to", to.value / DAY);
      from.style.zIndex = from.value > DAY / 2 ? 2 : 1;     // keeps both reachable when they meet
    };
    const value = (input) => input.dragged ? Math.round(input.value / 5) * 5 : +input.value;
    from.oninput = () => { from.value = Math.min(value(from), to.value - 5); show(); };
    to.oninput = () => { to.value = Math.max(value(to), +from.value + 5); show(); };
    from.onchange = to.onchange = () => { ranges = ranges.with(index, [from.value / 60, to.value / 60]); save(); };

    // Typed times are saved when you leave both boxes, not at every digit.
    const typed = el("div", { className: "typed" }, typedFrom, "to", typedTo);
    typed.onkeydown = (event) => { if (event.key === "Enter") { event.preventDefault(); event.target.blur(); } };
    typed.addEventListener("focusout", (event) => {
      if (typed.contains(event.relatedTarget)) return;
      const [start, end] = [typedFrom, typedTo].map((input) => {
        const [, h, m = 0] = input.value.trim().match(/^(\d{1,2})(?:[:., ]?(\d{2}))?$/) || [];      // 5:07, 507 or 5
        return m < 60 && h * 60 + +m <= DAY ? h * 60 + +m : NaN;
      });
      const until = end || DAY;       // 00:00 as the end is midnight
      if (Number.isNaN(start + end) || start === until) toast("Type times such as 5:30 and 22:00.");
      if (Number.isNaN(start + end) || start === until || (start === +from.value && until === +to.value)) { show(); return; }
      const evening = [start / 60, (start < until ? until : DAY) / 60], morning = start < until ? [] : [[0, until / 60]];
      if (day === null || !morning.length) {
        ranges = ranges.toSpliced(index, 1, evening, ...morning);
        save();
      } else {                        // through the night: the rest belongs to the next day
        const next = (day + 1) % 7;
        store(field.days, { ...single(), [day]: ranges.with(index, evening), [next]: [...hoursOf(next), ...morning] })
          .then((saved) => saved && toast(`Saved. The part after midnight is now in ${WEEK[next]}.`));
      }
    });
    show();
    const remove = el("button", { type: "button", textContent: "Remove", hidden: ranges.length < 2,
      ariaLabel: `Remove ${typedFrom.value} to ${typedTo.value}` });
    remove.onclick = () => { ranges = ranges.toSpliced(index, 1); save(); };
    return el("div", { className: "range" }, typed, track, remove);
  }
  function draw() {
    const own = day === null || (day in single() && follows(day) === null);
    list.replaceChildren(...(own ? ranges.map(row) : []));
    add.hidden = !own || !ranges.length || !free();
    kind.hidden = day === null;
    if (day !== null) {
      kind.replaceChildren(...kinds().map(([value, textContent]) => el("option", { value, textContent })));
      kind.value = follows(day) ?? (!own ? "same" : ranges.length ? "own" : "off");
    }
    summary.hidden = own;
    summary.textContent = ranges.map((range) => range.map((hour) => time(Math.round(hour * 60))).join(" to ")).join(", ") || "Asleep all day";
    buttons.forEach((button, i) => {
      button.ariaPressed = String(day === (i ? i - 1 : null));
      button.classList.toggle("own", i > 0 && i - 1 in single());
    });
  }
  draw();
  return el("div", { className: "field", role: "group", ariaLabel: field.label },
    el("label", { textContent: field.label }), buttons.length ? el("div", { className: "days" }, ...buttons) : null,
    kind, summary, list, add, field.help ? el("small", { textContent: field.help }) : null);
}

// --- now showing --------------------------------------------------------------

let status = null;
let clockOffset = 0;      // the Pi's clock minus ours

function duration(seconds) {
  seconds = Math.max(0, Math.round(seconds));
  const h = Math.floor(seconds / 3600), m = Math.floor((seconds % 3600) / 60);
  if (h >= 48) return `${Math.floor(h / 24)} days ${h % 24} h`;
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
    : next.nothing_to_show ? "Nothing in the carousel has a picture right now."
    : "Nothing on the display yet. Add pictures or plugins on the Carousel page.";
  $("#frame").classList.toggle("updating", updating);
  $("#frame").classList.toggle("portrait", next.size[1] > next.size[0]);
  $("#frame").style.setProperty("--shape", `${next.size[0]} / ${next.size[1]}`);

  $("#title").textContent = off ? "Display is off" : next.asleep ? "Display is asleep" : next.plugin_name || "Nothing to show";
  $("#caption").textContent = off ? "Turn it on in Settings." : next.asleep ? "Outside its working hours." : next.caption;
  const problem = next.error || (next.nothing_to_show && next.frame ? "Nothing in the carousel has a picture right now." : "");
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
  markCurrent();
  showNext();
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
      : change.action === "refresh" ? "Refreshes in" : change.action === "clean" ? "Cleans the screen in" : status.next_item === status.item || !status.next_name
      ? "Checks again in" : `Next: ${status.next_name}, in`;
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

async function command(name, item) {
  await attempt(async () => applyStatus(await api("POST", `/api/command/${name}`, { item })));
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

// The next few items, on the first page.
let nextFor;
async function showNext(again = false) {
  if ($("#now").hidden || !status || (!again && nextFor === `${status.item} ${status.next_item} ${status.today_only}`)) return;
  nextFor = `${status.item} ${status.next_item} ${status.today_only}`;
  const { on } = await api("GET", "/api/carousel").catch(() => ({ on: [] }));
  const place = on.findIndex((item) => item.id === status.next_item);
  const next = [...on.slice(place), ...on.slice(0, place)].filter((item) => item.id !== status.item).slice(0, 4);
  $("#next-up").hidden = status.today_only || place < 0 || !next.length;
  $("#next-items").replaceChildren(...next.map((item) =>
    el("button", { type: "button", title: "Preview", onclick: () => previewItem(item.id, item.name) },
      el("span", { className: "shot" }, itemPicture(item)), el("b", { textContent: item.name }))));
}

async function showTiming(form) {
  const { values, timing } = await api("GET", "/api/settings");
  buildForm(form, timing, values, (key, value) => saveSettings({ [key]: value }));
}

// --- previews: how something would look, drawn by the frame but not on the display ---

let cardPreview = null;     // the one on the open plugin page

function previewBox(id) {
  const picture = el("img", { alt: "Preview", hidden: true });
  const note = el("p", { className: "muted", role: "status" });
  const node = el("div", { className: "preview-box" }, picture, note);
  let values = {}, busy = false, again = false, url;

  // One request at a time, and then the newest wish. The Pi is slow.
  const update = async (next = values) => {
    values = next;
    if (busy) { again = true; return; }
    busy = true;
    do {
      again = false;
      node.classList.add("drawing");
      note.textContent = picture.hidden ? "Drawing the preview…" : "";
      try {
        const response = await fetch(`/api/preview/item.png?${new URLSearchParams({ ...values, id })}`);
        if (!response.ok) throw new Error((await response.json().catch(() => ({}))).error || "The preview did not work.");
        const blob = await response.blob();
        URL.revokeObjectURL(url);
        picture.src = url = URL.createObjectURL(blob);
        await picture.decode().catch(() => {});
        picture.hidden = false;
        note.textContent = "";
      } catch (error) {
        picture.hidden = true;
        note.textContent = error instanceof TypeError ? "The frame is not answering." : error.message;
      }
    } while (again && node.isConnected);
    node.classList.remove("drawing");
    busy = false;
  };
  return { id, node, update, close: () => URL.revokeObjectURL(url) };
}

function previewItem(id, name) {
  const box = previewBox(id);
  const show = el("button", { type: "button", className: "primary", textContent: "Show on display",
    onclick: () => { command("show", id); dialog.close(); } });
  show.disabled = !status || status.power === "off" || status.asleep;
  const dialog = el("dialog", { className: "preview-dialog", ariaLabel: `Preview of ${name}` }, el("h2", { textContent: name }), box.node,
    el("div", { className: "buttons" }, show, el("button", { type: "button", textContent: "Close", onclick: () => dialog.close() })));
  dialog.onclose = () => { dialog.remove(); box.close(); };
  dialog.onclick = (event) => { if (event.target === dialog) dialog.close(); };
  document.body.append(dialog);
  dialog.showModal();
  box.update();
}

// --- carousel -------------------------------------------------------------------

let rows = [];      // the items in the carousel, as the server sent them
let openRow = null; // id of the row whose menu is open

function markCurrent() {
  document.querySelectorAll("#rows li").forEach((row) => row.classList.toggle("current", row.dataset.id === status?.item));
}

async function showCarousel() {
  await Promise.all([api("GET", "/api/carousel").then(drawCarousel), showTiming($("#speed"))]);
}

async function saveRows(next) {
  try {
    drawCarousel(await api("PUT", "/api/carousel", { items: next.map(({ id, time }) => ({ id, time })) }));
  } catch (error) {
    toast(error.message);
    await attempt(async () => drawCarousel(await api("GET", "/api/carousel")));
  }
  poll();
}

const itemPicture = (item) => el("img", { src: item.image || `/plugins/${item.plugin}/icon.svg`, alt: "",
  className: item.image ? "photo" : "", loading: "lazy", draggable: false });

function drawCarousel({ on, off, times, rotate }) {
  rows = on;
  const timeName = (seconds) => times.find((t) => t.value === seconds).label;
  $("#rows").replaceChildren(...on.map((item, place) => carouselRow(item, place, times, timeName, rotate)));
  if (!on.length) $("#rows").append(el("li", { className: "muted", textContent: "Nothing yet. Add pictures, or a plugin from below." }));
  $("#shuffle").disabled = on.length < 3;
  $("#left-out").hidden = !off.length;
  $("#off-items").replaceChildren(...off.map((item) => {
    const add = el("button", { type: "button", ariaLabel: `Add ${item.name} to the carousel` },
      itemPicture(item), el("span", { textContent: item.name }), el("b", { textContent: "Add" }));
    add.onclick = () => saveRows([...rows, item]);
    return add;
  }));
  markCurrent();
}

function carouselRow(item, place, times, timeName, rotate) {
  const moveTo = async (to, focus) => {
    if (to < 0 || to >= rows.length) return;
    await saveRows(rows.toSpliced(place, 1).toSpliced(to, 0, item));
    $("#rows").children[to]?.querySelector(focus)?.focus();
  };
  const grip = el("button", { type: "button", className: "grip", title: "Drag to move",
    ariaLabel: `Move ${item.name}, place ${place + 1} of ${rows.length}. Use the arrow keys.` });
  grip.onkeydown = (event) => {
    const step = { ArrowUp: -1, ArrowDown: 1 }[event.key];
    if (step) { event.preventDefault(); moveTo(place + step, ".grip"); }
  };

  const time = el("select", { ariaLabel: `Time on display for ${item.name}` },
    el("option", { value: 0, textContent: `Normal (${timeName(rotate)})` }),
    ...times.map((t) => el("option", { value: t.value, textContent: t.label })));
  time.value = item.time;
  time.onchange = () => saveRows(rows.with(place, { ...item, time: +time.value }));
  const button = (label, onclick, disabled = false) => el("button", { type: "button", textContent: label, onclick, disabled });
  const copies = rows.filter((other) => other.item === item.item), others = rows.filter((other) => other.item !== item.item);
  const repeat = el("select", { disabled: !others.length }, el("option", { value: 0, textContent: "Choose…" }),
    ...[1, 2, 3, 4, 5, 10].filter((n) => n === 1 || n <= others.length).map((n) => el("option", { value: n, textContent: n === 1 ? "every other item" : `every ${n} others` })));
  repeat.onchange = async () => {
    const every = +repeat.value;
    const next = others.flatMap((other, i) => (i + 1) % every ? [other]
      : [other, { id: copies[(i + 1) / every - 1]?.id ?? item.item, time: item.time }]);
    openRow = null;
    await saveRows(next);
    toast(`${item.name} now comes after ${repeat.selectedOptions[0].textContent}`);
  };
  const editItem = () => attempt(async () => (await import(`/plugins/${item.plugin}/ui.js`))
    .edit(item.item.split("/")[1], tools({ id: item.plugin })));
  const menu = el("div", { className: "row-menu", hidden: openRow !== item.id },
    el("div", { className: "row-choices" }, el("label", {}, "Time on display", time), el("label", {}, "Repeat after", repeat)),
    el("div", { className: "buttons" },
      button("Preview", () => previewItem(item.id, item.name)),
      button("Show now", () => { command("show", item.id); toast(`${item.name} is on its way`); }),
      item.edit ? button(item.edit, editItem) : null,
      button("Add again", () => saveRows(rows.toSpliced(place + 1, 0, { id: item.item, time: item.time }))),
      button("Move to top", () => moveTo(0, ".more"), place === 0),
      button("Move to bottom", () => moveTo(rows.length - 1, ".more"), place === rows.length - 1),
      el("a", { className: "button", href: `#plugins/${item.plugin}`, textContent: item.image ? "Photo settings" : "Settings" }),
      button("Take out", () => saveRows(rows.toSpliced(place, 1))),
      copies.length > 1 ? button(`Take out all ${copies.length}`, () => saveRows(others)) : null));
  const more = el("button", { type: "button", className: "more", ariaLabel: `Options for ${item.name}`, ariaExpanded: String(!menu.hidden) });
  more.onclick = () => {
    const open = menu.hidden;
    closeMenus();
    menu.hidden = !open;
    more.ariaExpanded = String(open);
    openRow = open ? item.id : null;
  };

  const row = el("li", {}, grip, itemPicture(item),
    el("div", { className: "row-name" }, el("b", { textContent: item.name, title: item.name }),
      el("small", {}, el("i", { textContent: "Showing now" }), item.time ? timeName(item.time) : item.image ? item.plugin_name : "Plugin")),
    more, menu);
  row.dataset.id = item.id;
  row.onpointerdown = (event) => {
    // A finger has to use the grip, because elsewhere it scrolls the page.
    const onGrip = event.target === grip;
    if (event.button || !event.isPrimary || (!onGrip && (event.pointerType !== "mouse" || event.target.closest("button, select, a, .row-menu")))) return;
    dragRow(row, event);
  };
  return row;
}

function closeMenus() {
  openRow = null;
  document.querySelectorAll(".row-menu").forEach((menu) => { menu.hidden = true; });
  document.querySelectorAll(".more").forEach((more) => { more.ariaExpanded = "false"; });
}

function dragRow(row, start) {
  const list = row.parentNode;
  let y = start.clientY, grab = 0, shift = 0, moving = false, frame;

  const place = () => {
    const wanted = y - grab;
    // The others move around the dragged row. It stays in the page, or a touch would be lost.
    for (;;) {
      const box = row.getBoundingClientRect(), top = box.top - shift;
      const above = row.previousElementSibling, below = row.nextElementSibling;
      if (below && wanted > top + below.offsetHeight / 2) list.insertBefore(below, row);
      else if (above && wanted < top - above.offsetHeight / 2) row.after(above);
      else { shift = wanted - top; row.style.translate = `0 ${shift}px`; return; }
    }
  };
  const scroll = () => {
    const edge = 90, low = innerHeight - edge;
    const speed = y < edge ? y - edge : y > low ? y - low : 0;
    if (speed) { scrollBy(0, speed / 6); place(); }
    frame = requestAnimationFrame(scroll);
  };
  const move = (event) => {
    if (event.pointerId !== start.pointerId) return;
    y = event.clientY;
    if (!moving) {
      if (Math.abs(y - start.clientY) < 5) return;
      moving = true;
      closeMenus();
      grab = Math.min(Math.max(start.clientY - row.getBoundingClientRect().top, 0), row.offsetHeight);
      row.classList.add("dragging");
      scroll();
    }
    place();
  };
  const end = (event) => {
    if (event.type === "keydown" ? event.key !== "Escape" : event.pointerId !== start.pointerId) return;
    events.abort();
    cancelAnimationFrame(frame);
    if (!moving) return;
    row.classList.remove("dragging");
    row.style.translate = "";
    const order = [...list.children].map((node) => node.dataset.id);
    const before = rows.map((item) => item.id);
    if (event.type !== "pointerup") list.append(...before.map((id) => [...list.children].find((node) => node.dataset.id === id)));
    else if (order.some((id, i) => id !== before[i])) saveRows(order.map((id) => rows.find((item) => item.id === id)));
  };
  const events = new AbortController(), options = { signal: events.signal };
  addEventListener("pointermove", move, options);
  for (const type of ["pointerup", "pointercancel", "keydown"]) addEventListener(type, end, options);
}

$("#shuffle").onclick = () => {
  const mixed = rows.map((item) => [Math.random(), item]).sort((a, b) => a[0] - b[0]).map(([, item]) => item);
  saveRows(mixed);
};

// --- plugins --------------------------------------------------------------------

// Phones take 12+ megapixel photos. Shrinking them here makes uploads quick and
// saves the Pi the work. If the browser cannot read the file, the Pi gets the original.
const PHOTO_SIDE = 1600;
async function shrink(file) {
  try {
    const image = await createImageBitmap(file, { imageOrientation: "from-image" });
    const scale = Math.min(1, PHOTO_SIDE / Math.max(image.width, image.height));
    if (scale === 1 && file.size < 2e6) return file;
    const canvas = document.createElement("canvas");
    canvas.width = Math.round(image.width * scale);
    canvas.height = Math.round(image.height * scale);
    const context = canvas.getContext("2d");
    context.fillStyle = "#fff";
    context.fillRect(0, 0, canvas.width, canvas.height);
    context.imageSmoothingQuality = "high";
    context.drawImage(image, 0, 0, canvas.width, canvas.height);
    image.close();
    return await new Promise((done) => canvas.toBlob((blob) => done(blob || file), "image/jpeg", 0.95));
  } catch {
    return file;
  }
}

const tools = (plugin) => ({ base: `/api/plugins/${plugin.id}`, plugin, api, el, toast, attempt, poll, shrink, refresh: () => showPlugins(plugin.id),
  preview: (values) => { if (cardPreview?.id === plugin.id) cardPreview.update(values); }, previewItem });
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
    .then((module) => module.default(entry.node, tools(plugin)))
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
    $("#plugin-detail").replaceChildren(
      el("a", { className: "back", href: "#plugins", textContent: "← All plugins" }),
      plugin ? pluginCard(plugin) : el("section", { className: "card" }, el("h1", { textContent: id }),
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

function pluginCard(plugin) {
  const toggle = el("input", { type: "checkbox", className: "switch", checked: plugin.enabled, ariaLabel: `Use ${plugin.name}` });
  toggle.onchange = async () => {
    await attempt(() => api("PUT", `/api/plugins/${plugin.id}/enabled`, { enabled: toggle.checked }));
    await showPlugins(plugin.id);
    poll();
  };
  cardPreview?.close();
  cardPreview = plugin.has_items ? null : previewBox(plugin.id);
  const preview = cardPreview;
  const form = el("form", { className: "fields" });
  buildForm(form, plugin.settings, plugin.values, (key, value) => attempt(async () => {
    await api("PUT", `/api/plugins/${plugin.id}/settings`, { [key]: value });
    toast("Saved. Used from the next refresh.");
    preview?.update();
  }));
  const showNow = () => { command("show", plugin.id); toast(`${plugin.name} is on its way`); };
  preview?.update();
  const card = (...children) => el("div", { className: "card" }, ...children);
  const buttons = plugin.enabled ? el("div", { className: "buttons" },
    el("button", { textContent: "Show now", onclick: showNow }),
    el("a", { className: "button", href: "#carousel", textContent: "Place in carousel" })) : null;
  const settings = plugin.settings.length ? card(form) : null;
  const own = plugin.ui ? card(pluginUi(plugin)) : null;       // such as the text of a note
  const parts = el("div", { className: "plugin-parts" }, ...(plugin.has_items ? [buttons && card(buttons), settings, own] : [own, settings]));
  return el("section", { className: "plugin" },
    el("div", { className: "plugin-head" },
      el("img", { src: `/plugins/${plugin.id}/icon.svg`, alt: "" }),
      el("div", {}, el("h1", { textContent: plugin.name }), el("p", { className: "muted", textContent: plugin.description })), toggle),
    plugin.key_note ? el("p", { className: plugin.key_required ? "problem" : "muted small", textContent: plugin.key_note }) : null,
    plugin.error && plugin.error !== plugin.key_note ? el("p", { className: "problem", textContent: plugin.error }) : null,
    el("div", { className: `plugin-body ${preview && parts.childNodes.length ? "split" : ""}` },
      preview ? el("div", { className: "card plugin-look" }, preview.node, buttons) : null, parts));
}

// --- settings ---------------------------------------------------------------------

async function showActive() {
  const active = (await api("GET", "/api/plugins")).plugins.filter((p) => p.enabled);
  const turnOff = (plugin) => attempt(async () => {
    await api("PUT", `/api/plugins/${plugin.id}/enabled`, { enabled: false });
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

const pages = { now: () => { showNext(true); return showTiming($("#timing")); }, carousel: showCarousel, plugins: showPlugins, settings: showSettings };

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
addEventListener("hashchange", () => { route(); scrollTo(0, 0); });
document.addEventListener("visibilitychange", poll);
setInterval(tick, 1000);
route();
poll();
