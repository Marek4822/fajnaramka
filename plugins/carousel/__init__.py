"""Photos uploaded through the website."""
import math
import random
import re
import threading
import time
import uuid

from flask import jsonify, request, send_from_directory
from PIL import Image

from eink import imaging
from eink.fields import select
from eink.plugin import Plugin

MAX_SIDE = 1600             # plenty for an 800x480 panel, even after cropping
THUMB = (360, 360)
ID = re.compile(r"[0-9a-f]{32}")


class Carousel(Plugin):
    name = "Photos"
    description = "Your own pictures. Each one has its own place in the carousel."
    enabled_by_default = True
    settings = [
        select("fit", "Pictures with another shape", [
            ("fill", "Crop to fill the screen"), ("blur", "Show whole, blurred edges"),
            ("white", "Show whole, white edges")]),
    ]

    def setup(self):
        self.lock = threading.Lock()
        self.folder = self.data_dir / "images"
        self.folder.mkdir(exist_ok=True)
        # The order used to be a setting. Now it is made by hand, so start from what it was.
        order, images = self._saved.get("order"), self.images
        if order:
            self.state.update(images=images[::-1] if order == "newest" else
                              random.sample(images, len(images)) if order == "shuffle" else images)
            self._saved.update(order=None)

    @property
    def images(self):
        return self.state.get("images", [])     # [{"id", "name", maybe "crop"}]

    # --- in the frame's carousel, every photo is an item of its own ---

    def items(self):
        return [{**image, "image": f"/api/plugins/{self.id}/images/{image['id']}/thumb", "edit": "Crop"} for image in self.images]

    def next_refresh(self, rendered):
        return math.inf         # a photo does not change

    def render_item(self, item, size):
        photo = next((image for image in self.images if image["id"] == item), None)
        if photo is None:
            return None         # just deleted
        self.caption = photo["name"]
        with Image.open(self._file(item)) as image:
            if photo.get("crop"):
                return imaging.crop(image, size, **photo["crop"])
            return imaging.fit(image, size, self.options["fit"])

    def _file(self, id):
        exact = self.folder / f"{id}.png"
        return exact if exact.exists() else self.folder / f"{id}.jpg"

    # --- website ---

    def _add(self, upload):
        id = uuid.uuid4().hex
        picture, exact = imaging.open_upload(upload.stream, MAX_SIDE)
        if exact:
            picture.save(self.folder / f"{id}.png")
        else:
            picture.save(self.folder / f"{id}.jpg", quality=95, subsampling=0)
        picture.thumbnail(THUMB, Image.Resampling.LANCZOS)
        picture.save(self.folder / f"{id}.thumb.jpg", quality=82)

        name = re.sub(r"\.\w{1,5}$", "", upload.filename or "")[:80] or time.strftime("%Y-%m-%d")
        with self.lock:
            self.state.update(images=self.images + [{"id": id, "name": name}])
        self.added(id)

    def routes(self, blueprint):
        def listing():
            showing = (self.engine.state.get("item") or "").partition("#")[0]
            return jsonify(images=self.images, last=showing.partition(f"{self.id}/")[2], size=self.engine.canvas_size)

        @blueprint.get("/images")
        def index():
            return listing()

        @blueprint.post("/images")
        def upload():
            if "file" not in request.files:
                raise ValueError("No file was sent")
            self._add(request.files["file"])
            return listing()

        @blueprint.get("/images/<id>/thumb")
        def thumb(id):
            return send_from_directory(self.folder, f"{id}.thumb.jpg", max_age=31536000)

        @blueprint.get("/images/<id>/file")
        def file(id):
            if not ID.fullmatch(id):
                raise ValueError("No such picture")
            return send_from_directory(self.folder, self._file(id).name, max_age=31536000)

        @blueprint.put("/images/<id>/crop")
        def crop(id):
            crop = (request.get_json(silent=True) or {}).get("crop")
            limits = {"x": (0, 1), "y": (0, 1), "zoom": (1, 5)}
            if crop is not None and not (isinstance(crop, dict) and crop.keys() == limits.keys() and all(
                    type(crop[key]) in (int, float) and low <= crop[key] <= high for key, (low, high) in limits.items())):
                raise ValueError("That crop is not possible")
            with self.lock:
                if id not in [image["id"] for image in self.images]:
                    raise ValueError("No such picture")
                self.state.update(images=[{**{k: v for k, v in image.items() if k != "crop"}, **({"crop": crop} if crop else {})}
                                          if image["id"] == id else image for image in self.images])
            self.redraw(id)
            return listing()

        @blueprint.delete("/images/<id>")
        def delete(id):
            if not ID.fullmatch(id):
                raise ValueError("No such picture")
            with self.lock:
                self.state.update(images=[image for image in self.images if image["id"] != id])
            for suffix in (".jpg", ".png", ".thumb.jpg"):
                (self.folder / (id + suffix)).unlink(missing_ok=True)
            self.changed()
            return listing()

        @blueprint.post("/images/<id>/show")
        def show(id):
            if id not in [image["id"] for image in self.images]:
                raise ValueError("No such picture")
            self.show_now(id)
            return listing()
