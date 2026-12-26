// The list of days, and a form to add or change one.
const css = `
.days-list { list-style: none; margin: 0; padding: 0; }
.days-list li { display: flex; align-items: center; gap: .8rem; padding: .6rem 0; border-top: 1px solid var(--line); }
.days-list li:first-child { border-top: 0; }
.days-list img, .days-list i { flex: none; width: 60px; height: 40px; object-fit: cover; border-radius: 8px; background: var(--field); }
.days-list i { display: grid; place-items: center; font-style: normal; font-weight: 650; }
.days-list div { flex: 1; min-width: 0; }
.days-list b, .days-list small { display: block; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.days-list small { color: var(--muted); }
.days-list button { padding: .4rem .7rem; }
@media (max-width: 560px) { .days-list li { flex-wrap: wrap; } .days-list div { flex-basis: calc(100% - 80px); } .days-list button { flex: 1; } }
.day-form { display: grid; grid-template-columns: minmax(0, 1fr); gap: .9rem; margin-bottom: 1.2rem; }
.day-form > label { display: grid; gap: .35rem; font-weight: 550; }
.day-form .yearly { display: flex; align-items: center; justify-content: space-between; }
.day-form input[type=date] { font: inherit; color: inherit; background: var(--field); border: 1px solid transparent; border-radius: 10px; padding: .5rem .8rem; min-height: 44px; width: 100%; }
.day-form .photo-row { display: flex; flex-wrap: wrap; align-items: center; gap: .6rem; }
.day-form .photo-row img { width: 100px; height: 60px; object-fit: cover; border-radius: 8px; }`;

export default async function mount(root, { base, api, el, toast, attempt, poll, preview, refresh, shrink }) {
  const words = el("input", { type: "text", placeholder: "Happy birthday, Mum!" });
  const date = el("input", { type: "date", required: true });
  const yearly = el("input", { type: "checkbox", className: "switch", checked: true });
  const picker = el("input", { type: "file", accept: "image/*", hidden: true });
  const choose = el("button", { type: "button", onclick: () => picker.click() });
  const without = el("button", { type: "button", textContent: "Remove photo" });
  const thumb = el("img", { alt: "The chosen photo" });
  const title = el("h2");
  const save = el("button", { className: "primary" });
  const cancel = el("button", { type: "button", textContent: "Cancel" });
  const form = el("form", { className: "day-form" }, title, el("label", {}, "Date", date),
    el("label", { className: "yearly" }, "Every year", yearly), el("label", {}, "Words", words),
    el("div", { className: "photo-row" }, thumb, choose, without, picker),
    el("p", { className: "muted small", textContent: "Words, a photo, or both. The words are written on the photo." }),
    el("div", { className: "buttons" }, save, cancel));
  const list = el("ul", { className: "days-list" });
  root.append(el("style", { textContent: css }), form, list);

  let editing = null, file = null, keep = null;       // keep: name of the photo it already has
  let local;                                          // address of a photo that is not sent yet
  const draw = () => {
    URL.revokeObjectURL(local);
    local = file && URL.createObjectURL(file);
    thumb.hidden = without.hidden = !file && !keep;
    if (!thumb.hidden) thumb.src = local || `${base}/photos/${keep}`;
    choose.textContent = thumb.hidden ? "Add a photo" : "Other photo";
    title.textContent = editing ? "Change this day" : "Add a day";
    save.textContent = editing ? "Save" : "Add";
    cancel.hidden = !editing;
  };
  let timer;
  const show = () => {
    clearTimeout(timer);
    // The photo itself is only sent when saving.
    if (!date.value || (!words.value.trim() && !keep)) return;
    timer = setTimeout(() => preview({ date: date.value, yearly: yearly.checked ? "yes" : "no", words: words.value,
      day: editing?.id ?? "", photo: keep && !file ? "keep" : "" }), 500);
  };
  const open = (day) => {
    clearTimeout(timer);
    editing = day;
    file = null;
    keep = day?.photo ?? null;
    words.value = day?.words ?? "";
    date.value = day?.date ?? "";
    yearly.checked = day?.yearly ?? true;
    draw();
  };
  form.oninput = show;
  picker.onchange = () => { file = picker.files[0] ?? file; picker.value = ""; draw(); };
  without.onclick = () => { file = keep = null; draw(); show(); };
  cancel.onclick = () => { open(null); preview({}); };

  form.onsubmit = (event) => {
    event.preventDefault();
    if (save.disabled) return;
    save.disabled = true;
    attempt(async () => {
      const data = new FormData();
      data.append("words", words.value);
      data.append("date", date.value);
      data.append("yearly", yearly.checked ? "yes" : "no");
      data.append("photo", keep && !file ? "keep" : "");
      if (file) data.append("file", await shrink(file), file.name);
      const first = !list.querySelector("button");
      const answer = await api("POST", `${base}/days${editing ? `/${editing.id}` : ""}`, data);
      toast(editing ? "Changed" : "Added");
      open(null);
      fill(answer);
      if (first) refresh();       // the first one turns the plugin on
      else preview({});
      poll();
    }).finally(() => { save.disabled = false; });
  };

  const when = ({ next, left, yearly }) => {
    if (!next) return "Over";
    const name = new Date(`${next}T12:00`).toLocaleDateString("en-GB", { day: "numeric", month: "long", year: "numeric" });
    return `${name}, ${left === 0 ? "today" : left === 1 ? "tomorrow" : `in ${left} days`}${yearly ? ", every year" : ""}`;
  };
  function fill({ days, longest }) {
    words.maxLength = longest;
    list.replaceChildren(...days.map((day) => {
      const name = day.words || "Photo";
      return el("li", {},
        day.photo ? el("img", { src: `${base}/photos/${day.photo}`, alt: "", loading: "lazy" }) : el("i", { textContent: +day.date.slice(8) }),
        el("div", {}, el("b", { textContent: name, title: name }), el("small", { textContent: when(day) })),
        el("button", { type: "button", textContent: "Change", ariaLabel: `Change ${name}`,
          onclick: () => { open(day); show(); form.scrollIntoView({ block: "center", behavior: "smooth" }); } }),
        el("button", { type: "button", className: "danger", textContent: "Delete", ariaLabel: `Delete ${name}`,
          onclick: () => confirm(`Delete ${name}?`) && attempt(async () => {
            fill(await api("DELETE", `${base}/days/${day.id}`));
            if (editing?.id === day.id) open(null);
            preview({});
            poll();
          }) }));
    }));
    if (!days.length) list.append(el("li", { className: "muted", textContent: "No days yet." }));
  }
  open(null);
  const reload = async () => fill(await api("GET", `${base}/days`));
  await reload();
  return reload;
}
