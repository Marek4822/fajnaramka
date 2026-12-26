"""The website: a small JSON API plus static files."""
import io
import logging
from pathlib import Path

from flask import Blueprint, Flask, jsonify, request, send_file, send_from_directory

from . import fields, refine, system
from .draw import INTER
from .engine import HOURS, MOUNTING, PICTURE, TIMING
from .plugin import PLUGIN_DIR

log = logging.getLogger(__name__)


def create_app(engine, load_errors, stop_event):
    app = Flask(__name__, static_folder="static", static_url_path="/static")
    app.config["MAX_CONTENT_LENGTH"] = 40 * 1024 * 1024
    app.config["SEND_FILE_MAX_AGE_DEFAULT"] = 0     # revalidate, so updates show at once

    @app.before_request
    def same_site_only():
        # Browsers do not let other websites send this header, so a random page
        # cannot reboot the Pi behind your back.
        if request.method not in ("GET", "HEAD") and "X-Frame-App" not in request.headers:
            return jsonify(error="Missing X-Frame-App header"), 403

    @app.errorhandler(ValueError)
    def bad_value(error):
        return jsonify(error=str(error)), 400

    @app.errorhandler(413)
    def too_big(_):
        return jsonify(error="That file is too big (40 MB at most)."), 413

    def body():
        data = request.get_json(silent=True)
        if not isinstance(data, dict):
            raise ValueError("Expected a JSON object")
        return data

    def png(image, max_age=0):
        if image is None:
            return jsonify(error="Nothing has been shown yet"), 404
        buffer = io.BytesIO()
        image.save(buffer, "PNG", compress_level=1)
        buffer.seek(0)
        return send_file(buffer, mimetype="image/png", max_age=max_age)

    @app.get("/")
    def index():
        return app.send_static_file("index.html")

    @app.get("/fonts/Inter.ttf")
    def font():
        return send_from_directory(Path(INTER).parent, "Inter.ttf", max_age=31536000)

    # --- display ---

    @app.get("/api/status")
    def status():
        return jsonify(engine.status())

    @app.get("/api/current.png")
    def current():
        # The page asks for ?v=<frame>, which changes with every new picture.
        return png(engine.current_picture(), max_age=86400 if "v" in request.args else 0)

    @app.post("/api/command/<name>")
    def command(name):
        engine.command(name, body().get("item"))
        return jsonify(engine.status())

    @app.post("/api/pause")
    def pause():
        engine.set_paused(bool(body().get("paused")))
        return jsonify(engine.status())

    # --- settings ---

    @app.get("/api/settings")
    def get_settings():
        return jsonify(values=engine.settings, timing=TIMING, picture=PICTURE, mounting=MOUNTING, hours=HOURS)

    @app.put("/api/settings")
    def put_settings():
        engine.save_settings(body())
        return jsonify(engine.settings)

    @app.get("/api/preview.png")
    def preview():
        try:
            tuning = {f["key"]: float(request.args[f["key"]]) if f["type"] == "slider" else request.args[f["key"]]
                      for f in PICTURE if f["key"] in request.args}
        except ValueError:
            raise ValueError("Slider values must be numbers")
        return png(engine.preview(fields.clean(PICTURE, tuning)))

    @app.get("/api/preview/item.png")
    def preview_item():
        values = request.args.to_dict()
        return png(engine.preview_item(values.pop("id", ""), values))

    # --- plugins ---

    def describe(plugin):
        return {"id": plugin.id, "name": plugin.name, "description": plugin.description,
                "settings": plugin.settings, "values": plugin.options,
                "enabled": plugin.id in engine.active_plugins, "error": engine.plugin_errors.get(plugin.id),
                "has_items": plugin.items() is not None, "key_note": plugin.key_note, "key_required": plugin.key_required,
                "ui": (PLUGIN_DIR / plugin.id / "ui.js").exists()}

    @app.get("/api/plugins")
    def plugins():
        playlist = engine.active_plugins
        order = playlist + [id for id in engine.plugins if id not in playlist]
        return jsonify(plugins=[describe(engine.plugins[id]) for id in order],
                       broken=[{"id": id, "error": e} for id, e in load_errors.items()])

    @app.put("/api/plugins/<id>/enabled")
    def plugin_enabled(id):
        if id not in engine.plugins:
            return jsonify(error="No such plugin"), 404
        engine.set_enabled(id, bool(body().get("enabled")))
        return jsonify(ok=True)

    # --- carousel ---

    @app.get("/api/carousel")
    def get_carousel():
        on, off = engine.carousel()
        off = list({item["item"]: item for item in reversed(off)}.values())[::-1]      # copies only once
        for item in on + off:
            item["plugin_name"] = engine.plugins[item["plugin"]].name
        return jsonify(on=on, off=off, times=TIMING[0]["options"], rotate=engine.settings["rotate"])

    @app.put("/api/carousel")
    def put_carousel():
        engine.set_carousel(body().get("items"))
        return get_carousel()

    @app.put("/api/plugins/<id>/settings")
    def plugin_settings(id):
        if id not in engine.plugins:
            return jsonify(error="No such plugin"), 404
        engine.plugins[id].save_options(body())
        return jsonify(engine.plugins[id].options)

    @app.get("/plugins/<id>/ui.js")
    def plugin_ui(id):
        if id not in engine.plugins:
            return jsonify(error="No such plugin"), 404
        return send_from_directory(PLUGIN_DIR / id, "ui.js", max_age=0)

    @app.get("/plugins/<id>/icon.svg")
    def plugin_icon(id):
        if id in engine.plugins and (PLUGIN_DIR / id / "icon.svg").exists():
            return send_from_directory(PLUGIN_DIR / id, "icon.svg", max_age=0)
        return app.send_static_file("plugin.svg")

    for id, plugin in list(engine.plugins.items()):
        try:
            blueprint = Blueprint(f"plugin_{id}", __name__, url_prefix=f"/api/plugins/{id}")
            plugin.routes(blueprint)
            app.register_blueprint(blueprint)
        except Exception as error:
            log.exception("routes of plugin %s could not be added", id)
            load_errors[id] = f"{type(error).__name__}: {error}"
            del engine.plugins[id]

    # --- machine ---

    @app.get("/api/system")
    def get_system():
        return jsonify({**system.info(), "driver": engine.driver.name, "fine_dots": refine.available()})

    @app.post("/api/system/<action>")
    def do_system(action):
        if action == "restart":
            if not system.UNDER_SYSTEMD:
                raise ValueError("Restart only works when running as a service.")
            stop_event.set()
        elif action in ("reboot", "poweroff"):
            system.power(action)
        else:
            return jsonify(error="Unknown action"), 404
        return jsonify(ok=True)

    return app
