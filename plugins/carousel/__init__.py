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
        return self.state.get("images", [])     # [{"id", "name"}]

    # --- in the frame's carousel, every photo is an item of its own ---

    def items(self):
        return [{**image, "image": f"/api/plugins/{self.id}/images/{image['id']}/thumb"} for image in self.images]

    def next_refresh(self, rendered):
        return math.inf         # a photo does not change

    def render_item(self, item, size):
        name = next((image["name"] for image in self.images if image["id"] == item), None)
        if name is None:
            return None         # just deleted
        self.caption = name
        self.state.update(last=item)
        with Image.open(self._file(item)) as image:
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
            return jsonify(images=self.images, last=self.state.get("last"))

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
