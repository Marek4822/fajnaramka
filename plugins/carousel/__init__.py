"""Photos uploaded through the website, one after another."""
import random
import re
import threading
import time
import uuid

from flask import jsonify, request, send_from_directory
from PIL import Image, ImageOps

from eink import imaging
from eink.fields import select
from eink.plugin import Plugin

MAX_SIDE = 1600             # plenty for an 800x480 panel, even after cropping
MAX_PIXELS = 50_000_000     # a Pi Zero has 512 MB of memory
THUMB = (360, 360)
ID = re.compile(r"[0-9a-f]{32}")


class Carousel(Plugin):
    name = "Photo carousel"
    description = "Your own pictures, one after another."
    enabled_by_default = True
    settings = [
        select("order", "Order", [("added", "As added"), ("newest", "Newest first"), ("shuffle", "Shuffle")]),
        select("fit", "Pictures with another shape", [
            ("fill", "Crop to fill the screen"), ("blur", "Show whole, blurred edges"),
            ("white", "Show whole, white edges")]),
    ]

    def setup(self):
        self.lock = threading.Lock()
        self.folder = self.data_dir / "images"
        self.folder.mkdir(exist_ok=True)

    @property
    def images(self):
        return self.state.get("images", [])     # [{"id", "name"}], oldest first

    # --- choosing the picture ---

    def _pick(self):
        ids = [image["id"] for image in self.images]
        requested, last = self.state.get("requested"), self.state.get("last")
        if requested in ids:
            return requested
        order = self.options["order"]
        if order == "shuffle":
            # Work through a shuffled pile, so nothing repeats before all were shown.
            pile = [id for id in self.state.get("pile", []) if id in ids]
            if not pile:
                pile = random.sample(ids, len(ids))
                if len(pile) > 1 and pile[0] == last:
                    pile.append(pile.pop(0))
            self.state.update(pile=pile[1:])
            return pile[0]
        if order == "newest":
            ids.reverse()
        return ids[(ids.index(last) + 1) % len(ids)] if last in ids else ids[0]

    def render(self, size):
        with self.lock:
            if not self.images:
                return None
            id = self._pick()
            self.state.update(last=id, requested=None)
            self.caption = next(image["name"] for image in self.images if image["id"] == id)
        with Image.open(self._file(id)) as image:
            return imaging.fit(image, size, self.options["fit"])

    def _file(self, id):
        exact = self.folder / f"{id}.png"
        return exact if exact.exists() else self.folder / f"{id}.jpg"

    # --- website ---

    def _add(self, upload):
        id = uuid.uuid4().hex
        try:
            with Image.open(upload.stream) as image:
                if image.width * image.height > MAX_PIXELS:
                    raise ValueError("That picture has too many pixels (50 megapixels at most).")
                # Already prepared for e-ink? Then keep every single dot.
                exact = max(image.size) <= MAX_SIDE and image.format != "JPEG" and imaging.is_ready_made(image)
                image.draft("RGB", (MAX_SIDE, MAX_SIDE))    # decodes big JPEGs at reduced size
                image.thumbnail((MAX_SIDE * 2, MAX_SIDE * 2), Image.Resampling.BOX)
                picture = ImageOps.exif_transpose(image)
                if picture.mode != "RGB":                   # transparent parts become white
                    picture = picture.convert("RGBA")
                    white = Image.new("RGBA", picture.size, "white")
                    picture = Image.alpha_composite(white, picture).convert("RGB")
        except ValueError:
            raise
        except Exception:
            raise ValueError("This file is not a picture I can read. Try JPG or PNG.")
        picture.thumbnail((MAX_SIDE, MAX_SIDE), Image.Resampling.LANCZOS)
        if exact:
            picture.save(self.folder / f"{id}.png")
        else:
            picture.save(self.folder / f"{id}.jpg", quality=95, subsampling=0)
        picture.thumbnail(THUMB, Image.Resampling.LANCZOS)
        picture.save(self.folder / f"{id}.thumb.jpg", quality=82)

        name = re.sub(r"\.\w{1,5}$", "", upload.filename or "")[:80] or time.strftime("%Y-%m-%d")
        with self.lock:
            self.state.update(images=self.images + [{"id": id, "name": name}])

    def routes(self, blueprint):
        def listing():
            return jsonify(images=self.images, last=self.state.get("last"))

        @blueprint.get("/images")
        def index():
            return listing()

        @blueprint.post("/images")
        def upload():
            if "file" not in request.files:
                raise ValueError("No file was sent")
            self._add(request.files["file"])
            self.changed()
            return listing()

        @blueprint.get("/images/<id>/thumb")
        def thumb(id):
            return send_from_directory(self.folder, f"{id}.thumb.jpg", max_age=31536000)

        @blueprint.delete("/images/<id>")
        def delete(id):
            if not ID.fullmatch(id):
                raise ValueError("No such picture")
            with self.lock:
                self.state.update(images=[image for image in self.images if image["id"] != id])
            for suffix in (".jpg", ".png", ".thumb.jpg"):
                (self.folder / (id + suffix)).unlink(missing_ok=True)
            return listing()

        @blueprint.post("/images/<id>/show")
        def show(id):
            if id not in [image["id"] for image in self.images]:
                raise ValueError("No such picture")
            self.state.update(requested=id)     # first, the display thread reads it
            try:
                self.show_now()
            except ValueError:
                self.state.update(requested=None)
                raise
            return listing()
