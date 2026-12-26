// The photos' own part of the Plugins page: upload, look, crop, show, delete.
const MAX_SIDE = 1600;

const css = `
.drop { display: grid; justify-items: center; gap: .6rem; padding: 1.5rem; border: 2px dashed var(--line); border-radius: 10px; text-align: center; }
.drop.over { border-color: var(--accent); }
.photos { display: grid; grid-template-columns: repeat(auto-fill, minmax(165px, 1fr)); gap: 1rem; margin-top: 1rem; }
.photo img { width: 100%; aspect-ratio: 5 / 3; object-fit: cover; border-radius: 6px; display: block; background: var(--line); }
.photo.current img { outline: 3px solid var(--accent); outline-offset: 2px; }
.photo .look { display: block; width: 100%; padding: 0; border: 0; border-radius: 6px; background: none; }
.photo p { font-size: .875rem; margin: .4rem 0; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.photo div { display: flex; gap: .35rem; }
.photo button { flex: 1 1 auto; font-size: .8125rem; padding: .3rem .2rem; }`;

// Phones take 12+ megapixel photos. Shrinking them here makes uploads quick and
// saves the Pi the work. If the browser cannot read the file, the Pi gets the original.
async function shrink(file) {
  try {
    const image = await createImageBitmap(file, { imageOrientation: "from-image" });
    const scale = Math.min(1, MAX_SIDE / Math.max(image.width, image.height));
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

export default async function mount(root, tools) {
  const { base, api, el, toast, attempt, poll } = tools;
  const picker = el("input", { type: "file", accept: "image/*", multiple: true, hidden: true });
  const button = el("button", { textContent: "Add pictures", className: "primary", onclick: () => picker.click() });
  const hint = el("span", { className: "muted small", textContent: "or drop them here" });
  const drop = el("div", { className: "drop" }, button, hint, picker);
  const photos = el("div", { className: "photos" });
  root.append(el("style", { textContent: css }), drop, photos);

  function draw({ images, last }) {
    photos.replaceChildren(...images.map((image) => {
      const show = el("button", { textContent: "Show", ariaLabel: `Show ${image.name}` });
      show.onclick = () => attempt(async () => {
        draw(await api("POST", `${base}/images/${image.id}/show`));
        toast(`${image.name} is on its way`);
        poll();
      });
      const remove = el("button", { textContent: "Delete", className: "danger", ariaLabel: `Delete ${image.name}` });
      remove.onclick = () => confirm(`Delete ${image.name}?`) &&
        attempt(async () => draw(await api("DELETE", `${base}/images/${image.id}`)));
      const crop = el("button", { textContent: "Crop", ariaLabel: `Crop ${image.name}` });
      crop.onclick = () => attempt(() => edit(image.id, tools));
      return el("div", { className: `photo${image.id === last ? " current" : ""}` },
        el("button", { className: "look", title: "Preview", ariaLabel: `Preview ${image.name}`,
          onclick: () => tools.previewItem(`${tools.plugin.id}/${image.id}`, image.name) },
          el("img", { src: `${base}/images/${image.id}/thumb`, alt: "", loading: "lazy" })),
        el("p", { textContent: image.name, title: image.name }), el("div", {}, show, crop, remove));
    }));
  }

  async function upload(files) {
    if (!files.length || button.disabled) return;
    button.disabled = true;
    const failed = [];
    for (const [i, file] of files.entries()) {
      hint.textContent = `Adding ${i + 1} of ${files.length}…`;
      try {
        const form = new FormData();
        form.append("file", await shrink(file), file.name);
        draw(await api("POST", `${base}/images`, form));
      } catch (error) {
        failed.push(`${file.name}: ${error.message}`);
      }
    }
    button.disabled = false;
    hint.textContent = failed.length ? failed.join(" ") : "or drop them here";
    if (files.length > failed.length) toast(`Added ${files.length - failed.length}`);
    poll();
  }

  picker.onchange = () => { upload([...picker.files]); picker.value = ""; };
  drop.ondragover = (event) => { event.preventDefault(); drop.classList.add("over"); };
  drop.ondragleave = () => drop.classList.remove("over");
  drop.ondrop = (event) => { event.preventDefault(); drop.classList.remove("over"); upload([...event.dataTransfer.files]); };
  const reload = async () => draw(await api("GET", `${base}/images`));
  await reload();
  return reload;      // called when the page is opened again
}

// --- choosing the part of a photo that is shown ---

const cropCss = `
.crop { width: min(760px, calc(100vw - 1.5rem)); max-width: none; border: 0; border-radius: 14px; padding: 1.25rem; background: var(--card); color: var(--ink); }
.crop::backdrop { background: #000a; }
.crop form { display: grid; gap: 1rem; }
.crop-view { position: relative; overflow: hidden; margin: auto; border-radius: 4px; background: var(--line); cursor: grab; touch-action: none; user-select: none; -webkit-user-select: none; }
.crop-view:active { cursor: grabbing; }
.crop-view img { position: absolute; max-width: none; pointer-events: none; }
.crop label { display: grid; gap: .3rem; font-weight: 550; }`;
const MAX_ZOOM = 5;

export async function edit(id, { base, api, el, toast, attempt, poll }) {
  const { images, size } = await api("GET", `${base}/images`);
  const photo = images.find((image) => image.id === id);
  if (!photo) throw new Error("This photo is gone.");
  const picture = el("img", { src: `${base}/images/${id}/file`, alt: "", draggable: false });
  await picture.decode().catch(() => { throw new Error("The photo did not load."); });

  const wide = picture.naturalWidth, high = picture.naturalHeight;
  const cover = Math.max(size[0] / wide, size[1] / high);       // screen dots per photo dot at zoom 1
  // How much of the photo is visible, as a part of its width and height.
  const seen = (zoom) => [size[0] / (wide * cover * zoom), size[1] / (high * cover * zoom)];
  // Without a crop of its own, a photo is cut a bit above the middle, where faces are.
  let { x, y, zoom } = photo.crop || { x: 0.5, y: 0.45 + 0.05 * seen(1)[1], zoom: 1 };

  const view = el("div", { className: "crop-view", tabIndex: 0, role: "img",
    ariaLabel: "The part that is shown. Move it with the arrow keys, zoom with plus and minus." }, picture);
  view.style.cssText = `aspect-ratio: ${size[0]} / ${size[1]}; width: min(100%, ${(55 * size[0] / size[1]).toFixed(1)}vh)`;
  const slider = el("input", { type: "range", min: 1, max: MAX_ZOOM, step: 0.01, ariaLabel: "Zoom" });

  const draw = () => {
    zoom = Math.min(Math.max(zoom, 1), MAX_ZOOM);
    const [w, h] = seen(zoom);
    x = Math.min(Math.max(x, w / 2), 1 - w / 2);
    y = Math.min(Math.max(y, h / 2), 1 - h / 2);
    Object.assign(picture.style, { width: `${100 / w}%`, height: `${100 / h}%`,
      left: `${50 - 100 * x / w}%`, top: `${50 - 100 * y / h}%` });
    slider.value = zoom;
  };
  slider.oninput = () => { zoom = +slider.value; draw(); };

  // One finger moves, two fingers zoom.
  const fingers = new Map();
  const spread = () => { const [a, b] = [...fingers.values()]; return Math.hypot(a.x - b.x, a.y - b.y); };
  view.onpointerdown = (event) => {
    if (event.button) return;
    view.setPointerCapture(event.pointerId);
    fingers.set(event.pointerId, { x: event.clientX, y: event.clientY });
  };
  view.onpointermove = (event) => {
    const before = fingers.get(event.pointerId);
    if (!before) return;
    const apart = fingers.size === 2 && spread();
    fingers.set(event.pointerId, { x: event.clientX, y: event.clientY });
    const [w, h] = seen(zoom);
    x -= (event.clientX - before.x) / view.clientWidth * w / fingers.size;
    y -= (event.clientY - before.y) / view.clientHeight * h / fingers.size;
    if (apart) zoom *= spread() / apart;
    draw();
  };
  view.onpointerup = view.onpointercancel = (event) => fingers.delete(event.pointerId);
  view.addEventListener("wheel", (event) => { event.preventDefault(); zoom *= Math.exp(-event.deltaY / 600); draw(); }, { passive: false });
  view.onkeydown = (event) => {
    const [w, h] = seen(zoom);
    const step = { ArrowLeft: [-w, 0, 1], ArrowRight: [w, 0, 1], ArrowUp: [0, -h, 1], ArrowDown: [0, h, 1],
      "+": [0, 0, 1.1], "=": [0, 0, 1.1], "-": [0, 0, 1 / 1.1] }[event.key];
    if (!step) return;
    event.preventDefault();
    x += step[0] / 20; y += step[1] / 20; zoom *= step[2];
    draw();
  };

  const save = (crop) => attempt(async () => {
    await api("PUT", `${base}/images/${id}/crop`, { crop });
    toast(crop ? "Crop saved" : "Back to automatic");
    dialog.close();
    poll();
  });
  const button = (textContent, onclick, className = "") => el("button", { type: "button", textContent, onclick, className });
  const dialog = el("dialog", { className: "crop", ariaLabel: `Crop ${photo.name}` }, el("style", { textContent: cropCss }),
    el("form", { method: "dialog" }, el("h2", { textContent: photo.name }), view, el("label", {}, "Zoom", slider),
      el("p", { className: "muted small", textContent: "Drag the photo to move it. This is the shape of your display." }),
      el("div", { className: "buttons" }, button("Save", () => save({ x, y, zoom }), "primary"),
        photo.crop ? button("Back to automatic", () => save(null)) : null, button("Cancel", () => dialog.close()))));
  document.body.append(dialog);
  dialog.onclose = () => dialog.remove();
  draw();
  dialog.showModal();
  view.focus({ preventScroll: true });
}
