// The list itself: add, tick off, change and remove.
const css = `
.todo { display: grid; gap: 1rem; }
.todo form { display: flex; gap: .5rem; }
.todo form input { flex: 1; min-width: 0; }
.todo ul { list-style: none; margin: 0; padding: 0; }
.todo li { display: flex; align-items: center; gap: .6rem; border-top: 1px solid var(--line); }
.todo li:first-child { border-top: 0; }
.todo li input[type=checkbox] { appearance: none; flex: none; width: 26px; height: 26px; margin: 9px 0; border: 2px solid var(--muted); border-radius: 50%; cursor: pointer; }
.todo li input[type=checkbox]:checked { border-color: #17803a; background: #17803a url('data:image/svg+xml,<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 20 20"><path d="M5 10.5l3.5 3.5L15 6.5" fill="none" stroke="white" stroke-width="2.5" stroke-linecap="round" stroke-linejoin="round"/></svg>') center / 100%; }
.todo li input[type=text] { flex: 1; min-width: 0; border-color: transparent; background: none; padding-inline: .4rem; }
.todo li input[type=text]:focus { background: var(--field); border-color: var(--line); }
.todo li.done input[type=text] { color: var(--muted); text-decoration: line-through; }
.todo li button { border: 0; background: none; color: var(--muted); width: 44px; padding: 0; font-size: 1.4rem; line-height: 1; }
.todo li button:hover { color: var(--danger); }`;

export default async function mount(root, { base, api, el, toast, attempt, poll, preview }) {
  const words = el("input", { type: "text", placeholder: "Add something", ariaLabel: "Add something", enterKeyHint: "done" });
  const form = el("form", {}, words, el("button", { className: "primary", textContent: "Add" }));
  const list = el("ul");
  const clear = el("button", { type: "button", textContent: "Clear finished" });
  root.append(el("style", { textContent: css }), el("div", { className: "todo" }, form, list, el("div", { className: "buttons" }, clear)));

  const send = (method, path, data) => attempt(async () => {
    draw(await api(method, base + path, data));
    preview();
    poll();
    return true;
  });
  function draw({ things, longest }) {
    words.maxLength = longest;
    clear.hidden = !things.some((thing) => thing.done);
    const sorted = [...things.filter((thing) => !thing.done), ...things.filter((thing) => thing.done)];
    list.replaceChildren(...sorted.map((thing) => {
      const tick = el("input", { type: "checkbox", checked: thing.done, ariaLabel: `Done: ${thing.text}` });
      tick.onchange = () => send("PUT", `/things/${thing.id}`, { done: tick.checked });
      const text = el("input", { type: "text", value: thing.text, maxLength: longest, ariaLabel: "Change the text" });
      text.onkeydown = (event) => { if (event.key === "Enter") text.blur(); };
      text.onchange = async () => {
        if (!text.value.trim()) text.value = thing.text;
        else if (await send("PUT", `/things/${thing.id}`, { text: text.value })) toast("Changed");
      };
      const remove = el("button", { type: "button", textContent: "×", title: "Remove", ariaLabel: `Remove ${thing.text}` });
      remove.onclick = () => send("DELETE", `/things/${thing.id}`);
      return el("li", { className: thing.done ? "done" : "" }, tick, text, remove);
    }));
    if (!things.length) list.append(el("li", { className: "muted", textContent: "Nothing to do. Enjoy!" }));
  }
  form.onsubmit = async (event) => {
    event.preventDefault();
    if (!words.value.trim()) return;
    if (await send("POST", "/things", { text: words.value })) words.value = "";
    words.focus();
  };
  clear.onclick = () => send("POST", "/clear", {});
  const reload = async () => draw(await api("GET", `${base}/things`));
  // Someone else may have changed it while this phone was asleep.
  document.addEventListener("visibilitychange", () => { if (!document.hidden && root.isConnected) attempt(reload); });
  await reload();
  return reload;
}
