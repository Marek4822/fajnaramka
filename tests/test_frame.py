"""python3 -m unittest discover tests"""
import datetime
import io
import sys
import tempfile
import time
import types
import unittest
from pathlib import Path
from threading import Event
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from PIL import Image

from eink import imaging, keys, net, panel
from eink.engine import Engine
from eink.plugin import PluginError, load_plugins
from eink.web import create_app

HEADERS = {"X-Frame-App": "1"}


class FakeDriver:
    name = "fake"

    def __init__(self):
        self.shown, self.fail = [], False

    def show(self, packed):
        if self.fail:
            raise panel.PanelError("unplugged")
        self.shown.append(packed)

    def clear(self):
        self.shown.append("clear")


def wait_for(check, timeout=8):
    end = time.time() + timeout
    while time.time() < end:
        if check():
            return
        time.sleep(0.02)
    raise AssertionError("timed out")


class ImagingTest(unittest.TestCase):
    def test_pack_uses_panel_codes(self):
        bars = imaging.convert(imaging.colour_bars((6, 1)), "graphic")
        self.assertEqual(imaging.pack(bars).hex(), "012356")

    def test_white_and_black_stay_clean_in_photos(self):
        for colour, byte in (("white", 0x11), ("black", 0x00)):
            near = Image.new("RGB", (800, 480), colour)
            near.putpixel((799, 479), (90, 90, 90))     # so it does not count as ready-made
            for look in imaging.LOOKS:
                packed = imaging.pack(imaging.convert(near, tuning={"look": look}))
                self.assertEqual(packed[:190000], bytes([byte]) * 190000)

    def test_ready_made_picture_is_left_alone(self):
        dots = imaging.convert(Image.effect_noise((800, 480), 90).convert("RGB"))
        ready = imaging._indexed(dots.size, dots.tobytes())
        ready.putpalette([v for c in imaging.IDEAL for v in c])
        for look in imaging.LOOKS:
            again = imaging.convert(ready.convert("RGB"), tuning={"look": look, "contrast": 1.3})
            self.assertEqual(again.tobytes(), dots.tobytes())

    def test_nearly_white_and_black_get_no_dots(self):
        for colour, ink in (((244, 240, 232), 1), ((14, 18, 26), 0)):
            image = Image.new("RGB", (200, 120), colour)
            dotted = imaging._quantize(image, imaging.IDEAL, Image.Dither.FLOYDSTEINBERG)
            dotted.putpalette([v for c in imaging.IDEAL for v in c])
            for source in (image, dotted.convert("RGB")):       # a photo, and a ready-made one
                self.assertLess(imaging.convert(source).tobytes().count(ink), 24000)
                self.assertEqual(imaging.convert(source, tuning={"clean": 1}).tobytes(), bytes([ink]) * 24000)

    def test_made_for_eink_gives_more_solid_ink(self):
        image = Image.effect_noise((200, 120), 25).convert("RGB")
        image = Image.blend(image, Image.new("RGB", image.size, (190, 25, 30)), 0.8)    # a noisy red
        red = lambda look: imaging.convert(image, tuning={"look": look}).tobytes().count(3)
        self.assertGreater(red("inks"), 1.1 * red("clear"))

    def test_refining_makes_dots_less_visible(self):
        ramp = Image.linear_gradient("L").resize((400, 240))
        photo = Image.merge("RGB", (ramp, ramp.transpose(Image.Transpose.ROTATE_180), ramp))
        def grain(refined):
            with mock.patch.object(imaging, "refine", imaging.refine if refined else lambda rgb, start, *_: start):
                dots = imaging.convert(photo)
            seen, smooth = (imaging.seen_from_afar(dots, blur).convert("L") for blur in (1.5, 4))
            return sum(abs(a - b) for a, b in zip(seen.tobytes(), smooth.tobytes()))
        self.assertTrue(imaging.available())
        self.assertLess(grain(True), 0.85 * grain(False))

    def test_works_without_a_compiler(self):
        from eink import refine
        with mock.patch.object(refine, "_library", False):
            self.assertEqual(imaging.convert(Image.new("RGB", (80, 48), "orange")).size, (80, 48))

    def test_every_ink_survives_the_gamut_mapping(self):
        for i, real in enumerate(imaging.REAL):
            black, white = imaging.REAL[0], imaging.REAL[1]
            source = tuple(min(max(round(255 * (v - b) / (w - b)), 0), 255) for v, b, w in zip(real, black, white))
            data = imaging.convert(Image.new("RGB", (100, 100), source), tuning={"look": "exact"}).tobytes()
            self.assertGreater(data.count(i) / len(data), 0.85, imaging.INKS[i][0])


class HolidaysTest(unittest.TestCase):
    def test_known_dates(self):
        from plugins.today.holidays import easter, holidays
        for known in ("2024-03-31", "2025-04-20", "2026-04-05", "2027-03-28", "2038-04-25"):
            self.assertEqual(str(easter(int(known[:4]))), known)
        names = {str(date): name[1] for date, name in holidays(2026).items()}
        self.assertEqual(names["2026-06-04"], "Boże Ciało")
        self.assertEqual(names["2026-12-24"], "Wigilia")
        self.assertEqual(len(names), 14)
        self.assertEqual(len(holidays(2024)), 13)


def weather_answer(code=1003, is_day=1):
    condition = {"text": "Partly cloudy", "code": code}
    now = dict(temp_c=-0.4, temp_f=31.3, feelslike_c=-5.2, feelslike_f=22.6, wind_kph=18.4, wind_mph=11.4,
               humidity=86, is_day=is_day, condition=condition)
    day = dict(maxtemp_c=2.1, maxtemp_f=35.8, mintemp_c=-4.6, mintemp_f=23.7, daily_chance_of_rain=20,
               daily_chance_of_snow=70, condition=condition)
    return {"location": {"name": "Warsaw", "localtime": "2026-12-26 11:40"}, "current": now, "forecast": {"forecastday": [
        {"date": f"2026-12-{d}", "day": day, "hour": [
            {"time": f"2026-12-{d} {h:02}:00", "temp_c": h / 4 - 4, "temp_f": h / 2 + 25, "chance_of_rain": h * 3} for h in range(24)], "astro": {"sunrise": "07:44 AM", "sunset": "03:28 PM"}} for d in (26, 27, 28)]}}


class OnlinePluginsTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        patch = mock.patch.object(keys, "FILE", Path(temp.name) / "keys.txt")
        patch.start()
        self.addCleanup(patch.stop)
        self.plugins, errors = load_plugins(mock.Mock(), temp.name)
        self.assertEqual(errors, {})
        keys.prepare(self.plugins.values())

    def fill_in(self, name, value):
        text = keys.FILE.read_text().replace(f"{name} =", f"{name} = {value}")
        keys.FILE.write_text(text)

    def test_keys_file(self):
        self.assertEqual(keys.get("weatherapi"), "")
        self.fill_in("weatherapi", '"abc=1"')
        self.assertEqual(keys.get("weatherapi"), "abc=1")
        before = keys.FILE.read_text()
        keys.prepare(self.plugins.values())
        self.assertEqual(keys.FILE.read_text(), before)
        self.assertEqual(keys.FILE.stat().st_mode & 0o77, 0)

    def test_weather(self):
        weather = self.plugins["weather"]
        with self.assertRaisesRegex(PluginError, "keys.txt"):
            weather.render((800, 480))
        self.fill_in("weatherapi", "abc")
        with mock.patch.object(net, "get_json", return_value=weather_answer()) as asked:
            self.assertEqual(weather.render((800, 480)).size, (800, 480))
            self.assertEqual(weather.render((480, 800)).size, (480, 800))
        self.assertEqual(asked.call_count, 1)
        self.assertEqual(weather.caption, "Warsaw, 0°, Partly cloudy")
        weather.cache = weather.cache[0], time.time() - 3600, weather.cache[2]
        with mock.patch.object(net, "get_json", side_effect=net.NetError("offline")):
            weather.render((800, 480))      # an hour old is still fine
        bad = net.NetError("x", 401, {"error": {"code": 2006, "message": "API key is invalid."}})
        with mock.patch.object(net, "get_json", side_effect=bad), self.assertRaisesRegex(PluginError, "not valid"):
            weather.render((800, 480))

    def test_weather_draws_every_condition_in_both_styles(self):
        from plugins.weather import daylight
        from plugins.weather.icons import KINDS
        weather = self.plugins["weather"]
        self.fill_in("weatherapi", "abc")
        bare = weather_answer()     # only the fields that are really needed
        del bare["location"]["localtime"]
        for day in bare["forecast"]["forecastday"]:
            del day["hour"], day["astro"]
        for style in ("scene", "simple"):
            weather.save_options({"style": style})
            for answer in [weather_answer(code, code % 2) for code in list(KINDS)[::4] + [9999]] + [bare]:
                weather.cache = None
                with mock.patch.object(net, "get_json", return_value=answer):
                    image = weather.render((800, 480))
                self.assertEqual(image.size, (800, 480))
            self.assertEqual(weather.mode, "graphic")       # pure inks, so no dots
        sun = {"sunrise": "07:44 AM", "sunset": "03:28 PM"}
        light = lambda hour: daylight(datetime.datetime(2026, 12, 26, hour), sun, 1)[0]
        self.assertEqual([light(h) for h in (3, 8, 12, 14, 20)], ["night", "dusk", "day", "dusk", "night"])

    def test_apod_skips_videos_and_survives_an_outage(self):
        apod = self.plugins["apod"]
        with mock.patch.object(net, "get_json", side_effect=net.NetError("down")) as asked:
            for _ in range(2):
                with self.assertRaisesRegex(PluginError, "down"):
                    apod.render((800, 480))
            self.assertEqual(asked.call_count, 2)       # API and website once, then a break
        file = io.BytesIO()
        Image.new("RGB", (1000, 900), "navy").save(file, "JPEG")
        hd = "https://assets.science.nasa.gov/content/dam/science/x/a.jpg?w=8000&h=6000&fit=clip"
        def api(url, params):
            if "date" not in params:
                return {"date": "2026-12-26", "media_type": "video", "url": "https://science.nasa.gov/x/"}
            self.assertEqual(params["date"], "2026-12-25")
            return {"date": "2026-12-25", "media_type": "image", "title": "Stars &amp; <b>dust</b>",
                    "url": "https://science.nasa.gov/x/", "hdurl": hd}
        apod.next_check = 0
        with mock.patch.object(net, "get_json", side_effect=api), \
                mock.patch.object(net, "download", return_value=file.getvalue()) as download:
            apod.render((800, 480))
            apod.next_check = 0
            apod.render((480, 800))
        download.assert_called_once_with("https://assets.science.nasa.gov/dynamicimage/assets/science/x/a.jpg?w=1600&h=1600&fit=clip")
        # Without a small version it takes the original; if that is unusable, no crash.
        with mock.patch.object(net, "download", side_effect=[net.NetError("x", 404), file.getvalue()]):
            self.assertEqual(apod._download(hd).size, (1000, 900))
        with mock.patch.object(net, "download", side_effect=[b"junk", net.NetError("big", 413)]):
            self.assertIsNone(apod._download(hd))
        self.assertEqual(apod.caption, "Stars & dust (2026-12-25)")
        apod.next_check = 0
        with mock.patch.object(net, "get_json", side_effect=net.NetError("down")):
            apod.render((800, 480))

    def test_apod_uses_the_website_when_the_api_is_down(self):
        apod = self.plugins["apod"]
        file = io.BytesIO()
        Image.new("RGB", (900, 700), "navy").save(file, "PNG")
        page = "https://science.nasa.gov/x/"
        def answer(url, params=None):
            if "api.nasa.gov" in url:
                raise net.NetError("api.nasa.gov answered with error 503.", 503)
            return [{"date": "2026-12-26", "media_type": "video", "title": "Only a video", "url": page, "hdurl": "https://x.org/a.mp4"},
                    {"date": "2026-12-25", "media_type": "video", "title": "With a still", "url": page, "hdurl": "https://x.org/a.png"}]
        with mock.patch.object(net, "get_json", side_effect=answer), \
                mock.patch.object(net, "download", return_value=file.getvalue()):
            apod.render((800, 480))
        self.assertEqual(apod.caption, "With a still (2026-12-25)")
        self.assertIsNone(apod.problem)

    def test_errors_do_not_leak_the_key(self):
        with self.assertRaises(net.NetError) as caught:
            net.download("http://127.0.0.1:9/x", {"key": "SECRET"})
        self.assertNotIn("SECRET", str(caught.exception))


class WaveshareDriverTest(unittest.TestCase):
    """The real driver code against fake pins."""

    def run_driver(self, busy_value):
        log = []
        config = types.ModuleType("eink.vendor.waveshare_epd.epdconfig")
        config.RST_PIN, config.DC_PIN, config.CS_PIN, config.BUSY_PIN = 17, 25, 8, 24
        pins = {}
        config.digital_write = lambda pin, value: pins.__setitem__(pin, value)
        config.digital_read = lambda pin: busy_value
        config.delay_ms = lambda ms: None
        config.spi_writebyte = lambda data: log.append(("data" if pins[25] else "cmd", bytes(data)))
        config.spi_writebyte2 = lambda data: log.append(("data", bytes(data)))
        config.module_init = lambda: log.append(("init", b"")) or 0
        config.module_exit = lambda: log.append(("exit", b""))
        import eink.vendor.waveshare_epd as package
        sys.modules.pop("eink.vendor.waveshare_epd.epd7in3e", None)
        vars(package).pop("epd7in3e", None)
        with mock.patch.dict(sys.modules, {config.__name__: config}), \
                mock.patch.object(package, "epdconfig", config, create=True), \
                mock.patch.object(panel, "BUSY_TIMEOUT", 0.05):
            try:
                panel.WaveshareDriver().show(b"\x23" * 192000)
            finally:
                self.log = log
        return log

    def test_frame_then_sleep_then_power_off(self):
        log = self.run_driver(1)
        i = log.index(("cmd", b"\x10"))
        self.assertEqual(log[i + 1], ("data", b"\x23" * 192000))
        self.assertIn(("cmd", b"\x12"), log[i:])
        self.assertEqual(log[-3:], [("cmd", b"\x07"), ("data", b"\xa5"), ("exit", b"")])

    def test_dead_panel_gives_an_error_and_is_powered_off(self):
        with self.assertRaises(panel.PanelError):
            self.run_driver(0)
        self.assertEqual(self.log[-1][0], "exit")


class FrameTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.boot()

    def boot(self):
        self.driver = FakeDriver()
        self.engine = Engine(self.driver, self.temp.name)
        self.engine.plugins, errors = load_plugins(self.engine, self.temp.name)
        self.assertEqual(errors, {})
        self.http = create_app(self.engine, errors, Event()).test_client()
        self.engine.start()
        self.addCleanup(self.engine.stop)

    def call(self, method, path, expect=200, **kwargs):
        response = self.http.open(path, method=method, headers=HEADERS, **kwargs)
        self.assertEqual(response.status_code, expect, response.get_data()[:300])
        return response.get_json()

    def upload(self, colour, name="a.jpg", size=(900, 700), expect=200):
        data = io.BytesIO()
        Image.new("RGB", size, colour).save(data, "PNG")
        data.seek(0)
        return self.call("POST", "/api/plugins/carousel/images", expect, data={"file": (data, name)})

    def idle(self, shown):
        wait_for(lambda: len(self.driver.shown) >= shown and not self.engine.busy and not self.engine._queue)
        time.sleep(0.1)
        self.assertEqual(len(self.driver.shown), shown)

    def command(self, name, **data):
        return self.call("POST", f"/api/command/{name}", json=data)

    def test_first_upload_appears_by_itself_then_moves_on(self):
        self.upload("white")
        self.idle(1)
        self.assertEqual(self.driver.shown[0], b"\x11" * 192000)
        self.upload("black", "b.jpg")
        self.command("refresh")
        self.idle(2)
        self.assertEqual(self.driver.shown[1], b"\x00" * 192000)
        self.assertEqual(self.engine.status()["caption"], "b")

    def test_next_switches_plugin_and_show_picks_a_picture(self):
        images = self.upload("white")["images"]
        self.idle(1)
        images = self.upload("black")["images"]
        self.call("PUT", "/api/playlist", json={"ids": ["carousel", "today"]})
        self.command("next")
        self.idle(2)
        self.assertEqual(self.engine.status()["plugin"], "today")
        self.call("POST", f"/api/plugins/carousel/images/{images[0]['id']}/show")
        self.idle(3)
        self.assertEqual(self.driver.shown[2], b"\x11" * 192000)

    def test_same_picture_does_not_refresh_the_panel_unless_forced(self):
        self.upload("white")
        self.idle(1)
        self.command("refresh")
        self.idle(1)
        self.command("redraw")
        self.idle(2)

    def test_timers(self):
        self.upload("white")
        self.idle(1)
        self.upload("black")
        now = time.time()
        self.engine.state.update(rendered_at=now - 901)     # default refresh: 15 minutes
        self.engine.wake()
        self.idle(2)
        self.assertAlmostEqual(self.engine.status()["next_change"]["at"], time.time() + 900, delta=3)
        self.call("PUT", "/api/playlist", json={"ids": ["carousel", "today"]})
        self.engine.state.update(plugin_since=now - 3601)   # default rotation: 1 hour
        self.engine.wake()
        self.idle(3)
        self.assertEqual(self.engine.status()["plugin"], "today")

    def test_off_blanks_and_blocks_until_on(self):
        self.upload("black")
        self.idle(1)
        self.command("off")
        self.idle(2)
        self.assertEqual(self.driver.shown[1], "clear")
        self.call("POST", "/api/command/next", 400, json={})
        self.command("on")
        self.idle(3)
        self.assertEqual(self.engine.status()["plugin"], "carousel")

    def test_failed_refresh_is_reported_and_keeps_the_true_picture(self):
        self.upload("white")
        self.idle(1)
        frame = self.engine.status()["frame"]
        self.upload("black")
        self.driver.fail = True
        self.command("refresh")
        wait_for(lambda: self.engine.error)
        self.assertEqual(self.engine.status()["frame"], frame)
        self.driver.fail = False
        self.command("redraw")
        self.idle(2)
        self.assertIsNone(self.engine.status()["error"])

    def test_restart_keeps_the_picture_without_a_refresh(self):
        self.upload("white")
        self.idle(1)
        self.engine.stop()
        self.boot()
        time.sleep(0.4)
        self.assertEqual(self.driver.shown, [])
        self.assertEqual(self.engine.status()["plugin"], "carousel")

    def test_portrait_is_turned_for_the_panel(self):
        self.call("PUT", "/api/settings", json={"rotation": 90})
        self.call("PUT", "/api/playlist", json={"ids": ["today"]})
        wait_for(lambda: self.driver.shown)
        self.idle(1)
        self.assertEqual(len(self.driver.shown[0]), 192000)
        self.assertEqual(self.engine.current_picture().size, (480, 800))

    def test_crashing_plugin_is_skipped(self):
        self.engine.plugins["today"].render = lambda size: 1 / 0
        self.call("PUT", "/api/playlist", json={"ids": ["today", "carousel"]})
        self.upload("white")
        self.idle(1)
        self.assertEqual(self.engine.status()["plugin"], "carousel")
        today = next(p for p in self.call("GET", "/api/plugins")["plugins"] if p["id"] == "today")
        self.assertIn("ZeroDivisionError", today["error"])

    def test_ready_made_upload_reaches_the_panel_dot_for_dot(self):
        dots = imaging.convert(Image.effect_noise((800, 480), 90).convert("RGB"))
        ready = dots.copy()
        ready.putpalette([v for c in imaging.IDEAL for v in c])
        file = io.BytesIO()
        ready.convert("RGB").save(file, "BMP")
        file.seek(0)
        self.call("POST", "/api/plugins/carousel/images", data={"file": (file, "7in3e.bmp")})
        self.idle(1)
        self.assertEqual(self.driver.shown[0], imaging.pack(dots))

    def test_compare_then_choose_brings_the_photo_back(self):
        self.upload((120, 90, 60))
        self.idle(1)
        self.command("compare")
        self.idle(2)
        self.assertIn("Four looks", self.engine.status()["caption"])
        self.call("PUT", "/api/settings", json={"look": "clear"})
        self.idle(3)
        self.assertEqual(self.driver.shown[2], self.driver.shown[0])
        self.assertEqual(self.engine.status()["caption"], "a")

    def test_working_hours(self):
        self.engine.save_settings({"hours_on": True, "hours": [5, 10.5]})
        at = lambda day, hour, minute=0: time.mktime((2026, 6, day, hour, minute, 0, 0, 0, -1))
        for now, expected in ((at(1, 4, 59), (False, at(1, 5))), (at(1, 5), (True, at(1, 10, 30))),
                              (at(1, 10, 30), (False, at(2, 5)))):
            self.assertEqual(self.engine._working_hours(now), expected)
        self.engine.save_settings({"hours": [0, 24]})
        self.assertEqual(self.engine._working_hours(at(1, 0)), (True, None))
        self.call("PUT", "/api/settings", 400, json={"hours": [10, 5]})

    def test_sleeps_and_wakes(self):
        self.upload("black")
        self.idle(1)
        hour = time.localtime().tm_hour
        closed = [hour + 2, 24] if hour < 12 else [0, hour - 2]
        self.call("PUT", "/api/settings", json={"hours_on": True, "hours": closed})
        self.idle(2)
        self.assertEqual(self.driver.shown[1], "clear")
        status = self.engine.status()
        self.assertTrue(status["asleep"])
        self.assertEqual(status["next_change"]["action"], "wake")
        self.call("POST", "/api/command/next", 400, json={})
        self.call("PUT", "/api/settings", json={"look": "exact", "rotation": 180})
        self.command("off")
        self.command("on")
        self.idle(2)        # still asleep, nothing drawn
        self.call("PUT", "/api/settings", json={"hours_on": False})
        self.idle(3)
        self.assertFalse(self.engine.status()["asleep"])
        self.assertEqual(self.driver.shown[2], b"\x00" * 192000)

    def test_bad_input(self):
        self.assertEqual(self.http.post("/api/command/next", json={}).status_code, 403)
        self.call("PUT", "/api/settings", 400, json={"rotate": 1})
        self.call("PUT", "/api/settings", 400, json={"nope": 1})
        self.call("PUT", "/api/playlist", 400, json={"ids": ["nope"]})
        self.call("GET", "/api/preview.png?contrast=nan", 400)
        self.call("DELETE", "/api/plugins/carousel/images/..%2Fstate", 404)
        self.call("POST", "/api/plugins/carousel/images", 400, data={"file": (io.BytesIO(b"junk"), "x.jpg")})

    def test_preview_and_delete(self):
        id = self.upload("red")["images"][0]["id"]
        self.idle(1)
        response = self.http.get("/api/preview.png?saturation=0.5&look=exact")
        self.assertEqual(response.mimetype, "image/png")
        self.assertEqual(self.http.get(f"/api/plugins/carousel/images/{id}/thumb").status_code, 200)
        self.assertEqual(self.call("DELETE", f"/api/plugins/carousel/images/{id}")["images"], [])


if __name__ == "__main__":
    unittest.main()
