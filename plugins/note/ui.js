// Write the message here, with formatting. One button saves it and puts it on the display.
const css = `
.note { display: grid; gap: .75rem; justify-items: start; }
.note-tools { display: flex; flex-wrap: wrap; gap: .3rem 1rem; }
.note-tools div { display: flex; gap: .3rem; }
.note-tools button { min-width: 44px; color: var(--ink); background: var(--field); padding: .3rem; display: grid; place-items: center; line-height: 1; }
.note-tools button[aria-pressed=true] { box-shadow: inset 0 0 0 2px var(--accent); }
.note-tools i.ink { width: 22px; height: 22px; border-radius: 50%; border: 1px solid #0003; }
.note-tools mark { background: #efde44; color: #191e21; padding: .2rem .4rem; border-radius: 3px; }
.note-tools .wide { padding: .3rem .8rem; }
.note-paper { width: 100%; min-height: 8.5rem; max-height: 50vh; overflow: auto; padding: .8rem .9rem; border: 1px solid var(--line); border-radius: var(--radius);
  background: #fff; color: #191e21; font-size: 18px; line-height: 1.4; white-space: pre-wrap; overflow-wrap: anywhere; cursor: text; }
.note-paper.blank::before { content: attr(data-hint); color: #6b767c; float: left; height: 0; pointer-events: none; }
/* The browser writes sizes in both ways. */
.note-paper font[size="2"], .note-paper [style*="font-size: small"] { font-size: 13px !important; }
.note-paper font[size="3"], .note-paper [style*="font-size: medium"] { font-size: 18px !important; }
.note-paper font[size="5"], .note-paper [style*="font-size: x-large"] { font-size: 28px !important; }
@media (max-width: 560px) { .note-tools { gap: .3rem; } .note-tools div { display: contents; } }
.note-count { font-variant-numeric: tabular-nums; }`;

// Black has to differ from the paper's own text colour, which means "as chosen under Letters".
const INKS = { black: "#000000", blue: "#2157ba", red: "#b21318", green: "#125f20" };
const PLAIN = "#191e21";
const SIZES = { small: 2, large: 5 };
const MARKER = "#efde44";
const rgb = (hex) => `rgb(${[1, 3, 5].map((i) => parseInt(hex.slice(i, i + 2), 16)).join(", ")})`;

// The format of the text in this element, from how the browser shows it. That way it
// does not matter with which tags the browser made it.
function formatOf(node, paper) {
  const style = getComputedStyle(node), format = {};
  if (+style.fontWeight >= 600) format.b = true;
  if (style.fontStyle === "italic") format.i = true;
  const size = parseFloat(style.fontSize);
  if (size < 16) format.z = "small";
  if (size > 23) format.z = "large";
  const ink = Object.keys(INKS).find((name) => rgb(INKS[name]) === style.color);
  if (ink) format.c = ink;
  let marked = null;
  for (let at = node; at && at !== paper; at = at.parentElement) {
    const { textDecorationLine: line, backgroundColor: back } = getComputedStyle(at);
    if (line.includes("underline")) format.u = true;
    if (line.includes("line-through")) format.s = true;
    if (marked === null && (at.style.backgroundColor || back !== "rgba(0, 0, 0, 0)")) marked = back === rgb(MARKER);
  }
  if (marked) format.h = true;
  return format;
}

function read(paper) {
  const lines = [];
  let line = null;
  const open = () => line || (lines.push(line = []), line);
  const walk = (node) => {
    if (node.nodeType === Node.TEXT_NODE) {
      const format = node.data && formatOf(node.parentElement, paper);
      node.data.split("\n").forEach((part, i) => {
        if (i) { open(); line = null; }
        if (part) open().push({ t: part.replaceAll("\u00a0", " "), ...format });
      });
    } else if (node.nodeName === "BR") {
      open();
      line = null;
    } else if (node.nodeType === Node.ELEMENT_NODE) {
      const block = getComputedStyle(node).display === "block";
      if (block) line = null;
      node.childNodes.forEach(walk);
      if (block) line = null;
    }
  };
  paper.childNodes.forEach(walk);
  return lines;
}

function write(paper, lines, el) {
  paper.replaceChildren(...lines.map((line) => el("div", {}, ...(line.length ? line.map((piece) => {
    let node = document.createTextNode(piece.t);
    const wrap = (tag, props = {}) => { node = el(tag, props, node); };
    if (piece.h) { wrap("span"); node.style.backgroundColor = MARKER; }
    if (piece.c || piece.z) wrap("font", { ...(piece.c && { color: INKS[piece.c] }), ...(piece.z && { size: SIZES[piece.z] }) });
    for (const tag of ["b", "i", "u", "s"]) if (piece[tag]) wrap(tag);
    return node;
  }) : [el("br")]))));
}

export default async function mount(root, { base, api, el, toast, attempt, poll, plugin, refresh, preview }) {
  const paper = el("div", { className: "note-paper", contentEditable: "true", role: "textbox", ariaLabel: "Message", ariaMultiLine: "true" });
  paper.dataset.hint = "Dinner is in the fridge ❤️";
  const count = el("span", { className: "note-count muted small" });
  const send = el("button", { type: "button", className: "primary", textContent: "Put it on the display" });

  const run = (command, value = null, css = false) => {
    paper.focus();
    document.execCommand("styleWithCSS", false, css);
    document.execCommand(command, false, value);
    changed();
  };
  const clear = () => {
    if (!getSelection().isCollapsed) run("removeFormat");
    // Also for what is typed next, which removeFormat leaves alone.
    for (const command of ["bold", "italic", "underline", "strikeThrough"]) if (document.queryCommandState(command)) run(command);
    run("foreColor", PLAIN);
    run("fontSize", 3);
    run("hiliteColor", "transparent", true);
  };
  const tools = [];       // [button, does this format have it?]
  const tool = (label, face, action, has) => {
    const button = el("button", { type: "button", title: label, ariaLabel: label }, face);
    button.onpointerdown = button.onmousedown = (event) => event.preventDefault();      // keeps the text selected
    button.onclick = () => action(button.ariaPressed === "true");
    if (has) tools.push([button, has]);
    return button;
  };
  const bar = el("div", { className: "note-tools", role: "toolbar", ariaLabel: "Format" },
    el("div", {}, tool("Bold", el("b", { textContent: "B" }), () => run("bold"), (f) => f.b),
      tool("Italic", el("i", { textContent: "I" }), () => run("italic"), (f) => f.i),
      tool("Underline", el("u", { textContent: "U" }), () => run("underline"), (f) => f.u),
      tool("Cross out", el("s", { textContent: "S" }), () => run("strikeThrough"), (f) => f.s),
      tool("Marker", el("mark", { textContent: "A" }), (on) => run("hiliteColor", on ? "transparent" : MARKER, true), (f) => f.h)),
    el("div", {}, ...[["Small", 13, "small", 2], ["Normal size", 18, undefined, 3], ["Large", 26, "large", 5]].map(([label, px, z, size]) => {
      const face = el("span", { textContent: "A" });
      face.style.fontSize = `${px}px`;
      return tool(label, face, () => run("fontSize", size), (f) => f.z === z);
    })),
    el("div", {}, ...Object.entries(INKS).map(([name, hex]) => {
      const face = el("i", { className: "ink" });
      face.style.background = hex;
      return tool(`${name[0].toUpperCase()}${name.slice(1)} letters`, face, () => run("foreColor", hex), (f) => f.c === name);
    })),
    el("div", {}, tool("Remove the format of the selected text", "Clear format", clear)));
  bar.lastChild.firstChild.classList.add("wide");
  root.append(el("style", { textContent: css }), el("div", { className: "note" }, bar, paper, count, send));

  // Only for looking at where the cursor is; the buttons work without it.
  const showTools = () => {
    const at = getSelection().focusNode;
    if (!at || !paper.contains(at)) return;
    const format = formatOf(at.nodeType === Node.TEXT_NODE ? at.parentElement : at, paper);
    for (const command of [["bold", "b"], ["italic", "i"], ["underline", "u"], ["strikeThrough", "s"]])
      format[command[1]] = document.queryCommandState(command[0]);
    for (const [button, has] of tools) button.ariaPressed = String(Boolean(has(format)));
  };
  document.addEventListener("selectionchange", showTools);

  const same = (a, b) => JSON.stringify(a) === JSON.stringify(b);
  let saved = [], longest = 400, timer;
  const letters = (lines) => lines.map((line) => line.map((piece) => piece.t).join("")).join("\n").length;
  const show = () => {
    const lines = read(paper), length = letters(lines);
    paper.classList.toggle("blank", !length && lines.length < 2);
    count.textContent = `${length} of ${longest} letters`;
    return lines;
  };
  function changed() {
    showTools();
    const lines = show();
    clearTimeout(timer);
    timer = setTimeout(() => preview({ lines: JSON.stringify(lines) }), 400);
  }
  paper.oninput = changed;
  // Text from elsewhere comes without its fonts and pictures.
  paper.onpaste = (event) => { event.preventDefault(); document.execCommand("insertText", false, event.clipboardData.getData("text/plain")); };
  paper.ondrop = (event) => event.preventDefault();

  const reload = async () => {
    const answer = await api("GET", `${base}/text`);
    longest = answer.longest;
    if (same(read(paper), saved)) {       // keeps what you are writing
      write(paper, answer.lines, el);
      saved = read(paper);
    }
    preview({ lines: JSON.stringify(show()) });
  };
  send.onclick = () => attempt(async () => {
    send.disabled = true;
    try {
      write(paper, (await api("PUT", `${base}/text`, { lines: read(paper) })).lines, el);
      saved = read(paper);
      await api("PUT", `${base}/enabled`, { enabled: true });
      try {
        await api("POST", "/api/command/show", { item: plugin.id });
        toast("Your note is on its way");
      } catch (error) {
        toast(`Saved. ${error.message}`);      // the display is off or asleep
      }
      refresh();
      poll();
    } finally {
      send.disabled = false;
    }
  });
  document.execCommand("defaultParagraphSeparator", false, "div");
  await reload();
  return reload;
}
