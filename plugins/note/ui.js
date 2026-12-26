// Write the message here. One button saves it and puts it on the display.
export default async function mount(root, { base, api, el, toast, attempt, poll, plugin, refresh, preview }) {
  const words = el("textarea", { rows: 4, placeholder: "Dinner is in the fridge ❤️", ariaLabel: "Message" });
  const button = el("button", { className: "primary", textContent: "Put it on the display" });
  root.append(el("style", { textContent: `
.note { display: grid; gap: .75rem; justify-items: start; }
.note textarea { font: inherit; font-size: 1.125rem; color: inherit; background: var(--field); border: 1px solid var(--line);
  border-radius: var(--radius); padding: .7rem .8rem; width: 100%; resize: vertical; }` }),
    el("div", { className: "note" }, words, button));

  let saved = "";
  const reload = async () => {
    const answer = await api("GET", `${base}/words`);
    words.maxLength = answer.longest;
    if (words.value === saved) words.value = answer.words;      // keeps what you are writing
    saved = answer.words;
    preview({ words: words.value });
  };
  let timer;
  words.oninput = () => {
    clearTimeout(timer);
    timer = setTimeout(() => preview({ words: words.value }), 400);
  };
  button.onclick = () => attempt(async () => {
    button.disabled = true;
    try {
      saved = words.value = (await api("PUT", `${base}/words`, { words: words.value })).words;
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
      button.disabled = false;
    }
  });
  await reload();
  return reload;
}
