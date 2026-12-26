// The carousel's own part of the Plugins page: upload, look, show, delete.
const MAX_SIDE = 1600;

const css = `
.drop { display: grid; justify-items: center; gap: .6rem; padding: 1.5rem; border: 2px dashed var(--line); border-radius: 10px; text-align: center; }
.drop.over { border-color: var(--accent); }
.photos { display: grid; grid-template-columns: repeat(auto-fill, minmax(150px, 1fr)); gap: 1rem; margin-top: 1rem; }
.photo img { width: 100%; aspect-ratio: 5 / 3; object-fit: cover; border-radius: 6px; display: block; background: var(--line); }
.photo.current img { outline: 3px solid var(--accent); outline-offset: 2px; }
.photo p { font-size: .875rem; margin: .4rem 0; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.photo div { display: flex; gap: .35rem; }
.photo button { flex: 1; font-size: .875rem; padding: .3rem; }`;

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

export default async function mount(root, { base, api, el, toast, attempt, poll }) {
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
      return el("div", { className: `photo${image.id === last ? " current" : ""}` },
        el("img", { src: `${base}/images/${image.id}/thumb`, alt: "", loading: "lazy" }),
        el("p", { textContent: image.name, title: image.name }), el("div", {}, show, remove));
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
