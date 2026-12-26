"""python3 -m unittest discover tests"""
import datetime
import io
import json
import sys
import tempfile
import time
import types
import unittest
from pathlib import Path
from threading import Event
from unittest import mock
from urllib.parse import quote

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from PIL import Image, ImageChops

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
        self.plugins, errors = load_plugins(mock.Mock(tuning=dict, refresh_seconds=25.0), temp.name)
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

    def test_weather_draws_every_condition(self):
        from plugins.weather.icons import KINDS
        weather = self.plugins["weather"]
        self.fill_in("weatherapi", "abc")
        weather._saved.update(style="scene")    # left over from an older version
        bare = weather_answer()     # only the fields that are really needed
        del bare["location"]["localtime"]
        for day in bare["forecast"]["forecastday"]:
            del day["hour"], day["astro"]
        for i, answer in enumerate([weather_answer(code, code % 2) for code in list(KINDS)[::3] + [9999]] + [bare]):
            weather.cache = None
            size = (800, 480) if i % 2 else (480, 800)
            with mock.patch.object(net, "get_json", return_value=answer):
                image = weather.render(size)
            self.assertEqual(image.size, size)
            self.assertTrue(imaging.is_ready_made(image))       # nothing but the six inks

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

    def test_on_this_day(self):
        plugin = self.plugins["onthisday"]
        file = io.BytesIO()
        Image.new("RGB", (900, 700), "navy").save(file, "JPEG")
        page = ("== Wydarzenia w Polsce ==\n* [[1820]] – [[Adam Mickiewicz]] napisał ''[[Oda do młodości|Odę do młodości]]''."
                "<ref>x</ref>\n* [[1939]]:\n** Niemcy zamordowali w [[Wawer|Wawrze]] pod Warszawą 107 osób.\n== Urodzili się ==\n"
                "* [[1900]] – [[Ktoś Inny]], ktoś bardzo znany i lubiany")
        def answer(url, params=None):
            if params is None:
                return {"selected": [{"year": 1898, "text": "The Curies (Marie Curie pictured) announced radium.",
                                      "pages": [{"titles": {"normalized": "Marie Curie"}}]}]}
            if params["action"] == "parse":
                return {"parse": {"wikitext": page}}
            title = params["titles"].split("|")[0]
            return {"query": {"pages": [{"title": title, "pageimage": "a.jpg", "thumbnail": {"source": "https://x.org/a.jpg"}}]}}
        for language, expected in (("en", "1898: The Curies announced radium."),
                                   ("pl", "1820: Adam Mickiewicz napisał Odę do młodości.")):
            plugin.save_options({"language": language})
            with mock.patch.object(net, "get_json", side_effect=answer) as asked, \
                    mock.patch.object(net, "download", return_value=file.getvalue()):
                for size in ((800, 480), (480, 800)):
                    self.assertTrue(imaging.is_ready_made(plugin.render(size)))
            self.assertEqual(asked.call_count, 2)       # the second time from disk
            self.assertEqual(plugin.caption, expected)
        plugin.save_options({"language": "en"})
        with mock.patch.object(net, "get_json", side_effect=net.NetError("down")) as asked:
            for _ in range(2):
                with self.assertRaisesRegex(PluginError, "down"):
                    plugin.render((800, 480))
        self.assertEqual(asked.call_count, 1)

    def test_art_of_the_day(self):
        from plugins.art import collection, todays_works
        works, start = collection(), datetime.date.fromordinal(len(collection()) * 5000)
        self.assertGreater(len(works), 100)
        self.assertEqual(len({w["article"] for w in works}), len(works))
        shown = [todays_works(start + datetime.timedelta(days=i))[0]["article"] for i in range(len(works))]
        self.assertEqual(sorted(shown), sorted(w["article"] for w in works))        # each one once
        plugin = self.plugins["art"]
        for shape in ((1200, 700), (700, 1200), (900, 850), (1280, 400)):
            file = io.BytesIO()
            Image.new("RGB", shape, "navy").save(file, "JPEG")
            page = {"thumbnail": {"source": "https://x.org/a.jpg"}, "langlinks": [{"title": "Krzyk (obraz)"}]}
            answers = [{"query": {"pages": [{"missing": True}]}}, {"query": {"pages": [page]}}]     # first one is gone
            plugin.state.update({"for": None})
            plugin.save_options({"language": "pl"})
            with mock.patch.object(net, "get_json", side_effect=answers) as asked, \
                    mock.patch.object(net, "download", return_value=file.getvalue()):
                for look in ("large", "label", "fill", "whole"):
                    plugin.save_options({"look": look})
                    for size in ((800, 480), (480, 800)):
                        image = plugin.render(size)
                        self.assertEqual(image.size, size)
                        self.assertTrue(imaging.is_ready_made(image))
                        if look == "whole":         # nothing cut off, and as large as possible
                            box = ImageChops.difference(image.convert("RGB"), Image.new("RGB", size, "white")).getbbox()
                            scale = min(size[0] / shape[0], size[1] / shape[1])
                            self.assertAlmostEqual(box[2] - box[0], shape[0] * scale, delta=2)
                            self.assertAlmostEqual(box[3] - box[1], shape[1] * scale, delta=2)
            self.assertEqual(asked.call_count, 2)
            self.assertTrue(plugin.caption.startswith("Krzyk, "))
        from plugins.art import largest
        self.assertEqual(largest(1.5, 800, 412, 0.7), (800, 412))       # cut a little, so no white is left
        self.assertEqual(largest(0.5, 546, 480, 0.7), (343, 480))       # a very tall one is not cut to pieces
        self.assertEqual(largest(0.5, 546, 480, 1), (240, 480))
        plugin.state.update({"for": "yesterday"})
        with mock.patch.object(net, "get_json", side_effect=net.NetError("down")) as asked:
            self.assertIsNotNone(plugin.render((800, 480)))     # keeps the last one
            plugin.render((800, 480))
            self.assertEqual(asked.call_count, 1)
            plugin.file.unlink()
            with self.assertRaisesRegex(PluginError, "down"):
                plugin.render((800, 480))

    def test_moon_phases(self):
        from plugins.moon import phase_number
        from plugins.moon.phase import UTC, next_time
        # Published times; 2024-04-08 was a total solar eclipse.
        for target, known in ((0, "2024-04-08 18:21"), (180, "2024-01-25 17:54"), (0, "2026-08-12 17:37"), (180, "2026-12-24 01:28")):
            known = datetime.datetime.strptime(known, "%Y-%m-%d %H:%M").replace(tzinfo=UTC)
            found = next_time(target, known - datetime.timedelta(days=9))
            self.assertLess(abs((found - known).total_seconds()), 30 * 60, known)
        self.assertEqual([phase_number(a) for a in (359, 3, 45, 90, 120, 180, 200, 268, 300)], [0, 0, 1, 2, 3, 4, 5, 6, 7])

    def test_guest_wifi(self):
        import hashlib
        from plugins.wifi import address, qr
        # Both were read by a real QR reader (zxing), as were 30 others.
        for words, known in (("WIFI:T:WPA;S:Home;P:long-password;;", "283e084922ee"), ("x" * 200, "02554d32e7b4")):
            self.assertEqual(hashlib.sha1(repr(qr.make(words.encode())).encode()).hexdigest()[:12], known)
        with self.assertRaises(ValueError):
            qr.make(b"x" * 332)
        self.assertEqual(address('a;b', 'c:"\\', True), 'WIFI:T:WPA;S:a\\;b;P:c\\:\\"\\\\;H:true;;')
        self.assertEqual(address("Home", None, False), "WIFI:T:nopass;S:Home;;")
        wifi = self.plugins["wifi"]
        for options, problem in (({}, "name"), ({"network": "Home", "password": "short"}, "password")):
            wifi.save_options(options)
            with self.assertRaisesRegex(PluginError, problem):
                wifi.render((800, 480))
        for options in ({"security": "nopass"}, {"security": "WPA", "password": "ż" * 63, "network": "ó" * 32}, {"written": False}):
            wifi.save_options(options)
            for size in ((800, 480), (480, 800)):
                self.assertTrue(imaging.is_ready_made(wifi.render(size)))

    def test_moonrise_and_place(self):
        from plugins.moon.phase import UTC, next_crossing, position
        # Published by the US Naval Observatory
        for start, at, rise, down in (((2026, 12, 26), (52.23, 21.01), (17, 40), (8, 45)),
                                      ((2027, 1, 8), (52.23, 21.01), (7, 26), (15, 7)),
                                      ((2026, 6, 15), (-33.87, 151.2), (22, 9), (6, 40))):
            start = datetime.datetime(*start, tzinfo=UTC)
            for known, rising in ((rise, True), (down, False)):
                known = start.replace(hour=known[0], minute=known[1])
                self.assertLess(abs((next_crossing(start, *at, rising) - known).total_seconds()), 180)
        self.assertLess(abs(position(datetime.datetime(1992, 4, 12, tzinfo=UTC))[2] - 368410), 100)      # km, from Meeus
        moon = self.plugins["moon"]
        for latitude in ("90", "-90", "68"):        # up or down for days
            moon.save_options({"place": f"{latitude}, 20"})
            moon.render((800, 480))
        found = {"results": [{"name": "Kraków", "latitude": 50.06, "longitude": 19.94}]}
        with mock.patch.object(net, "get_json", side_effect=[net.NetError("down"), found, {}]) as asked:
            self.assertIsNone(moon._place("krakow", "pl"))
            self.assertIsNone(moon._place("krakow", "pl"))      # not again at once
            moon.retry_at = 0
            for _ in range(2):
                self.assertEqual(moon._place("krakow", "pl"), {"name": "Kraków", "at": [50.06, 19.94]})
            self.assertIsNone(moon._place("nowhere", "pl"))
            self.assertIsNone(moon._place("nowhere", "pl"))
            self.assertIsNone(moon._place("99, 200", "pl"))
            self.assertEqual(asked.call_count, 3)
            moon.save_options({"place": "nowhere", "language": "pl"})
            moon.render((800, 480))                             # just without rise and set

    def test_drawn_plugins_in_every_style(self):
        cases = [("moon", {}), ("moon", {"moon": "photo", "place": "-33.9, 151.2"}), ("year", {})] + [("clock", {"style": s, "date": d}) for d in (True, False)
                 for s in ("classic", "station", "digital", "flip", "big", "words")]
        for id, options in cases:
            for language in ("en", "pl"):
                self.plugins[id].save_options({**options, "language": language})
                for size in ((800, 480), (480, 800)):
                    image = self.plugins[id].render(size)
                    self.assertEqual(image.size, size)
                    self.assertTrue(imaging.is_ready_made(image), (id, options))

    def test_words_for_the_time(self):
        from plugins.clock.words import in_words
        say = lambda h, m, language: " ".join(line for line, _ in in_words(h, m, language))
        self.assertEqual(say(14, 30, "pl"), "wpół do trzeciej")
        self.assertEqual(say(14, 10, "pl"), "dziesięć po drugiej")
        self.assertEqual(say(23, 58, "pl"), "jest dwunasta")
        self.assertEqual(say(12, 45, "pl"), "za kwadrans pierwsza")
        self.assertEqual(say(12, 40, "en"), "twenty to one")
        self.assertEqual(say(0, 0, "en"), "it's twelve o'clock")

    def test_days_left(self):
        from plugins.year import days_left
        self.assertEqual([days_left(n, "pl") for n in (0, 1, 2, 5, 12, 22)], ["Ostatni dzień roku", "Został 1 dzień",
                         "Zostały 2 dni", "Zostało 5 dni", "Zostało 12 dni", "Zostały 22 dni"])
        self.assertEqual(days_left(1, "en"), "1 day left")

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
        self.engine.state.update(cleaned_at=time.time())       # not in the middle of a test at night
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

    def arrange(self, *items):
        """Set the carousel; "a" stands for the photo with that name."""
        photos = {i["name"]: i["id"] for part in self.engine.carousel() for i in part if i["image"]}
        self.call("PUT", "/api/carousel", json={"items": [{"id": photos.get(i, i)} for i in items]})

    def command(self, name, **data):
        return self.call("POST", f"/api/command/{name}", json=data)

    def test_first_upload_appears_by_itself_then_moves_on(self):
        self.upload("white")
        self.idle(1)
        self.assertEqual(self.driver.shown[0], b"\x11" * 192000)
        self.upload("black", "b.jpg")
        self.command("next")
        self.idle(2)
        self.assertEqual(self.driver.shown[1], b"\x00" * 192000)
        self.assertEqual(self.engine.status()["caption"], "b")

    def test_next_switches_plugin_and_show_picks_a_picture(self):
        images = self.upload("white")["images"]
        self.idle(1)
        self.upload("black", "b.jpg")
        self.arrange("a", "today", "b")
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
        self.arrange("a", "today")
        self.engine.state.update(rendered_at=time.time() - 901)     # a photo is not refreshed
        self.assertEqual(self.engine._due()[0], "next")
        self.engine.state.update(plugin_since=time.time() - 3601)   # default: 1 hour each
        self.engine.wake()
        self.idle(2)
        self.assertEqual(self.engine.status()["plugin"], "today")
        change = self.engine.status()["next_change"]                # default refresh: 15 minutes
        self.assertEqual(change["action"], "refresh")
        self.assertAlmostEqual(change["at"], time.time() + 900, delta=3)
        on, _ = self.engine.carousel()
        self.engine.set_carousel([{"id": i["id"], "time": 300} for i in on])     # its own time
        self.assertAlmostEqual(self.engine.status()["next_change"]["at"], time.time() + 300, delta=3)

    def test_every_photo_has_its_own_place(self):
        for name in "abc":
            self.upload({"a": "white", "b": "black", "c": "red"}[name], name)
        self.idle(1)
        self.arrange("b", "clock", "a", "c")
        for shown, expected in ((2, "c"), (3, "b"), (4, "clock"), (5, "a")):
            self.command("next")
            self.idle(shown)
            status = self.engine.status()
            self.assertEqual("clock" if status["plugin"] == "clock" else status["caption"], expected)
        self.upload("blue", "d")
        names = lambda part: [i["name"] for i in self.engine.carousel()[part]]
        self.assertEqual(names(0), ["b", "Clock", "a", "c", "d"])
        # Off and on again keeps the order.
        self.engine.set_carousel([{"id": i["id"], "time": 300} for i in self.engine.carousel()[0]])
        self.call("PUT", "/api/plugins/carousel/enabled", json={"enabled": False})
        self.idle(6)
        self.assertEqual(names(0), ["Clock"])
        self.call("PUT", "/api/plugins/carousel/enabled", json={"enabled": True})
        self.assertEqual(names(0), ["Clock", "b", "a", "c", "d"])
        self.assertEqual({i["time"] for i in self.engine.carousel()[0]}, {300})

    def test_same_item_more_than_once(self):
        self.upload("white", "a")
        self.idle(1)
        self.upload("black", "b")
        self.arrange("a", "clock", "b", "clock", "clock")
        ids = lambda: [i["id"].partition("/")[0] for i in self.engine.carousel()[0]]
        self.assertEqual(ids(), ["carousel", "clock", "carousel", "clock#2", "clock#3"])
        seen = []
        for shown in range(2, 6):
            self.command("next")
            wait_for(lambda: not self.engine.busy and not self.engine._queue)
            time.sleep(0.1)
            seen.append(self.engine.status()["item"].partition("/")[0])
        self.assertEqual(seen, ["clock", "carousel", "clock#2", "clock#3"])
        plugins = self.call("GET", "/api/plugins")["plugins"]
        self.assertEqual([p["id"] for p in plugins if p["enabled"]], ["carousel", "clock"])
        # A copy that is taken out while another one stays is gone, not "left out".
        on = self.engine.carousel()[0]
        self.engine.set_carousel([{"id": i["id"], "time": 300 if i["id"] == "clock#3" else 0} for i in on if i["id"] != "clock"])
        self.assertNotIn("clock", [i["item"] for i in self.engine.carousel()[1]])
        self.assertEqual(self.engine._turn("clock#3", self.engine.settings), 300)
        self.command("show", item="clock")
        wait_for(lambda: self.engine.status()["item"] == "clock#2")
        for enabled in (False, True):
            self.call("PUT", "/api/plugins/clock/enabled", json={"enabled": enabled})
            left_out = [i["item"] for i in self.call("GET", "/api/carousel")["off"]]
            self.assertEqual(left_out.count("clock"), 0 if enabled else 1)
        self.assertEqual(ids(), ["carousel", "carousel", "clock#2", "clock#3"])
        self.call("PUT", "/api/carousel", 400, json={"items": [{"id": "clock#x"}]})

    def test_crop(self):
        halves = Image.new("RGB", (1000, 600), "white")
        halves.paste("black", (500, 0, 1000, 600))
        file = io.BytesIO()
        halves.save(file, "PNG")
        file.seek(0)
        id = self.call("POST", "/api/plugins/carousel/images", data={"file": (file, "a.png")})["images"][0]["id"]
        self.idle(1)
        path = f"/api/plugins/carousel/images/{id}"
        self.call("PUT", f"{path}/crop", json={"crop": {"x": 0.2, "y": 0.5, "zoom": 3}})     # redraws by itself
        self.idle(2)
        self.assertEqual(self.driver.shown[1], b"\x11" * 192000)
        self.call("PUT", f"{path}/crop", json={"crop": {"x": 1, "y": 1, "zoom": 3}})       # stops at the edge
        self.idle(3)
        self.assertEqual(self.driver.shown[2], b"\x00" * 192000)
        self.call("PUT", f"{path}/crop", json={"crop": None})
        self.idle(4)
        self.assertEqual(self.driver.shown[3], self.driver.shown[0])
        for bad in ({"x": 2, "y": 0, "zoom": 1}, {"x": 0, "y": 0}, {"x": 0, "y": 0, "zoom": 0}, "a", {"x": True, "y": 0, "zoom": 1}):
            self.call("PUT", f"{path}/crop", 400, json={"crop": bad})
        self.assertEqual(self.http.get(f"{path}/file").status_code, 200)

    def test_note(self):
        path = "/api/plugins/note/text"
        line = lambda words, **format: [{"t": words, **format}]
        for bad in (None, "a", [[{}]], [["a"]], [line("  ")], [line("x" * 401)]):
            self.call("PUT", path, 400, json={"lines": bad})
        saved = self.call("PUT", path, json={"lines": [[], line("Obiad", b=True, c="red", z="large", x=1),
                                                       line("w lodówce ❤️", c="pink", b="yes"), []]})
        self.assertEqual(saved["lines"], [line("Obiad", b=True, c="red", z="large"), line("w lodówce ❤️")])
        self.call("PUT", "/api/plugins/note/enabled", json={"enabled": True})
        self.idle(1)
        self.assertEqual(self.engine.status()["caption"], "Obiad w lodówce \u2665")
        note = self.engine.plugins["note"]
        everything = {"b": True, "i": True, "u": True, "s": True, "h": True, "z": "large"}
        for words in ("Hi", "🎉", "x" * 400, "word " * 80, "a\n" * 199, "https://example.com/" + "long" * 30):
            for format in ({}, everything):
                note.state.update(lines=[line(part, **format) if part else [] for part in words.split("\n")])
                for size in ((800, 480), (480, 800)):
                    image = note.render(size)
                    self.assertTrue(imaging.is_ready_made(image))
                    box = ImageChops.difference(image, Image.new("RGB", size, "white")).getbbox()
                    self.assertEqual(box, (14, 14, size[0] - 14, size[1] - 14), words[:9])      # nothing outside the frame
                    inside = image.crop((17, 32, 30, size[1] - 32))
                    self.assertEqual(inside.getcolors(), [(13 * (size[1] - 64), (255, 255, 255))], words[:9])

    def test_note_formats(self):
        note = self.engine.plugins["note"]
        def colours(*pieces):
            note.state.update(lines=[list(pieces)])
            image = note.render((800, 480))
            return image, {colour for _, colour in image.getcolors()}
        normal, inks = colours({"t": "one two"})
        self.assertEqual(inks, {(0, 0, 0), (255, 255, 255), (0, 0, 255)})       # blue is the frame
        for format in "bius":
            self.assertNotEqual(colours({"t": "one two", format: True})[0].tobytes(), normal.tobytes(), format)
        self.assertEqual(colours({"t": "one ", "c": "red"}, {"t": "two", "h": True})[1],
                         {(0, 0, 0), (255, 255, 255), (0, 0, 255), (255, 0, 0), (255, 255, 0)})
        # A format that changes inside a word must not break the word.
        from plugins.note import words_of
        self.assertEqual([len(word) for _, word in words_of([{"t": "a wo"}, {"t": "rd b", "b": True}])], [1, 2, 1])

    def test_note_from_before_formatting(self):
        note = self.engine.plugins["note"]
        note.state.update(words="Hello\n\nyou")
        self.assertEqual(self.call("GET", "/api/plugins/note/text")["lines"], [[{"t": "Hello", "b": True}], [], [{"t": "you", "b": True}]])
        self.assertIsNotNone(note.render((800, 480)))

    def test_preview_leaves_the_display_alone(self):
        id = self.upload("red", "a")["images"][0]["id"]
        self.idle(1)
        before = dict(self.engine.state)
        look = lambda query, expect=200: self.http.get(f"/api/preview/item.png?{query}")
        note = self.engine.plugins["note"]
        note.state.update(words="saved")
        draft = "id=note&lines=" + quote(json.dumps([[{"t": "draft", "c": "red"}]]))
        for query in ("id=clock", "id=moon", "id=clock%232", f"id=carousel/{id}", "id=note", draft):
            response = look(query)
            self.assertEqual((response.status_code, response.mimetype), (200, "image/png"), query)
            with Image.open(io.BytesIO(response.data)) as image:
                self.assertEqual(image.size, (800, 480))
        self.assertNotEqual(look("id=note").data, look(draft).data)
        self.assertEqual((note.state["words"], note.caption), ("saved", ""))
        for query in ("", "id=nope", "id=carousel", "id=carousel/x", "id=note&lines=[]", "id=note&lines=x", "id=note&lines=[1]"):
            self.assertEqual(look(query).status_code, 400, query)
        self.engine.plugins["today"].render = lambda size: 1 / 0
        self.assertIn("ZeroDivisionError", look("id=today").get_json()["error"])
        self.assertEqual(self.engine.plugin_errors, {})
        self.assertEqual(dict(self.engine.state), before)
        self.idle(1)

    def test_todo_list(self):
        path = "/api/plugins/todo"
        for bad in (None, "", "  ", 5, "x" * 121):
            self.call("POST", f"{path}/things", 400, json={"text": bad})
        for words in ("Milk 🥛", "Call  mum", "Bike"):
            things = self.call("POST", f"{path}/things", json={"text": words})["things"]
        self.assertEqual([t["text"] for t in things], ["Milk 🥛", "Call mum", "Bike"])
        self.arrange("todo")
        self.idle(1)
        todo, engine = self.engine.plugins["todo"], self.engine
        self.assertIsNone(todo.next_refresh(time.time()))
        things = self.call("PUT", f"{path}/things/{things[0]['id']}", json={"done": True})["things"]
        self.call("PUT", f"{path}/things/{things[1]['id']}", json={"text": "Call dad"})
        # Waits until nobody changes anything for a moment, and at least a minute after the last refresh.
        self.assertAlmostEqual(todo.next_refresh(0), time.time() + 20, delta=2)
        self.assertAlmostEqual(engine._due()[1], engine.state["rendered_at"] + 60, delta=1)
        self.assertEqual(self.http.get("/api/preview/item.png?id=todo").status_code, 200)
        self.assertIsNotNone(todo.next_refresh(0))      # a preview does not count as shown
        engine.state.update(rendered_at=time.time() - 90)
        todo.state.update(changed=time.time() - 30)
        engine.wake()
        self.idle(2)
        self.assertIsNone(todo.next_refresh(time.time()))
        self.assertEqual(engine.status()["caption"], "To do: 2")
        self.assertEqual([t["text"] for t in self.call("POST", f"{path}/clear", json={})["things"]], ["Call dad", "Bike"])
        self.assertEqual(len(self.call("DELETE", f"{path}/things/{things[2]['id']}")["things"]), 1)
        for count, words in ((60, "word " * 20), (60, "a"), (1, "x" * 120), (12, "Buy something nice 🎁")):
            for done in (True, False):
                todo.state.update(things=[{"id": str(i), "text": words, "done": done} for i in range(count)])
                for size in ((800, 480), (480, 800)):
                    self.assertTrue(imaging.is_ready_made(todo.render(size)))
        todo.state.update(things=[{"id": "1", "text": "a", "done": True}])
        todo.save_options({"done": "hide"})
        self.assertIsNone(todo.render((800, 480)))

    def test_taking_out_the_one_on_display_goes_on_from_there(self):
        for name in "abc":
            self.upload({"a": "white", "b": "black", "c": "red"}[name], name)
        self.idle(1)
        self.command("next")
        self.idle(2)
        self.arrange("a", "c")
        self.idle(3)
        self.assertEqual(self.engine.status()["caption"], "c")

    def test_upgrade_from_a_list_of_plugins(self):
        for name in "abc":
            self.upload({"a": "white", "b": "black", "c": "red"}[name], name)
        self.idle(1)
        self.engine.stop()
        engine = self.engine
        photo = engine.state["item"].partition("/")[2]
        old = {"playlist": ["today", "gone", "carousel"], "settings": {"rotate": 7200}}
        (Path(self.temp.name) / "config.json").write_text(json.dumps(old))
        state = {k: v for k, v in engine.state.items() if k not in ("item", "last_item")}
        (Path(self.temp.name) / "display" / "state.json").write_text(json.dumps({**state, "plugin": "carousel", "last_plugin": "carousel"}))
        engine.plugins["carousel"]._saved.update(order="newest")
        engine.plugins["carousel"].state.update(last=photo)     # as older versions did
        self.boot()
        time.sleep(0.4)
        self.assertEqual(self.driver.shown, [])
        self.assertEqual([i["name"] for i in self.engine.carousel()[0]], ["Today", "c", "b", "a"])
        self.assertEqual(self.engine.status()["item"], f"carousel/{photo}")
        self.assertIn("gone", [e["id"] for e in self.engine.config["carousel"]["on"]])
        self.assertEqual(self.engine.settings["rotate"], 7200)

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
        self.command("next")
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
        self.arrange("today")
        wait_for(lambda: self.driver.shown)
        self.idle(1)
        self.assertEqual(len(self.driver.shown[0]), 192000)
        self.assertEqual(self.engine.current_picture().size, (480, 800))

    def test_crashing_plugin_is_skipped(self):
        self.engine.plugins["today"].render = lambda size: 1 / 0
        self.arrange("today")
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
        self.engine.save_settings({"hours_on": True, "hours": [5, 10.5]})      # the older way to write it
        at = lambda day, hour, minute=0: time.mktime((2026, 6, day, hour, minute, 0, 0, 0, -1))
        for now, expected in ((at(1, 4, 59), (False, at(1, 5))), (at(1, 5), (True, at(1, 10, 30))),
                              (at(1, 10, 30), (False, at(2, 5)))):
            self.assertEqual(self.engine._working_hours(now), expected)
        self.engine.save_settings({"hours": [[14, 22], [5, 7], [6, 7.5]]})
        self.assertEqual(self.engine.settings["hours"], [[5, 7.5], [14, 22]])
        for now, expected in ((at(1, 6), (True, at(1, 7, 30))), (at(1, 8), (False, at(1, 14))),
                              (at(1, 15), (True, at(1, 22))), (at(1, 23), (False, at(2, 5)))):
            self.assertEqual(self.engine._working_hours(now), expected)
        self.engine.save_settings({"hours": [[307 / 60, 7]]})         # 5:07, to the minute
        self.assertEqual(self.engine._working_hours(at(1, 5, 6)), (False, at(1, 5, 7)))
        self.assertEqual(self.engine._working_hours(at(1, 5, 7)), (True, at(1, 7)))
        self.engine.save_settings({"hours": [[22, 24], [0, 6]]})      # through the night
        for now, expected in ((at(1, 23), (True, at(2, 6))), (at(2, 0), (True, at(2, 6))), (at(2, 7), (False, at(2, 22)))):
            self.assertEqual(self.engine._working_hours(now), expected)
        self.engine.save_settings({"hours": [[0, 12], [12, 24]]})
        self.assertEqual(self.engine._working_hours(at(1, 0)), (True, None))
        for bad in ([10, 5], [], [[1, 2], [5]], [[0, 25]]):
            self.call("PUT", "/api/settings", 400, json={"hours": bad})

    def test_working_hours_of_single_days(self):
        at = lambda day, hour: time.mktime((2026, 6, day, hour, 0, 0, 0, 0, -1))      # 1 June 2026 is a Monday
        self.engine.save_settings({"hours_on": True, "hours": [[6, 22]],
                                   "hours_by_day": {"5": [[20, 24], [9, 12]], "6": [[0, 2]], "2": []}})
        self.assertEqual(self.engine.settings["hours_by_day"], {"2": [], "5": [[9, 12], [20, 24]], "6": [[0, 2]]})
        for now, expected in ((at(1, 7), (True, at(1, 22))), (at(2, 23), (False, at(4, 6))),      # Wednesday is off
                              (at(3, 12), (False, at(4, 6))), (at(6, 7), (False, at(6, 9))),
                              (at(6, 21), (True, at(7, 2))), (at(7, 1), (True, at(7, 2))),        # Saturday night
                              (at(7, 3), (False, at(8, 6)))):
            self.assertEqual(self.engine._working_hours(now), expected)
        self.engine.save_settings({"hours_by_day": {**{str(day): [] for day in range(6)}, "6": [[9, 10]]}})
        self.assertEqual(self.engine._working_hours(at(7, 10)), (False, at(14, 9)))       # a week away
        self.engine.save_settings({"hours": [[0, 24]], "hours_by_day": {"0": []}})
        self.assertEqual(self.engine._working_hours(at(2, 0)), (True, at(8, 0)))
        self.engine.save_settings({"hours_by_day": {}})
        self.assertEqual(self.engine._working_hours(at(2, 0)), (True, None))
        self.engine.save_settings({"hours": [[6, 22]], "hours_by_day": {"0": [[9, 10]], "1": 0, "3": 1, "4": 2}})
        for day, start in ((1, 9), (2, 9), (3, 6), (4, 9), (5, 6)):          # same as another day, also in a chain
            self.assertEqual(self.engine._working_hours(at(day, 0)), (False, at(day, start)))
        for bad in ({"0": 0}, {"0": 1, "1": 0}, {"0": 7}, {"0": True}, {"0": [], **{str(day): 0 for day in range(1, 7)}},
                    {"7": []}, {"0": [[5, 3]]}, {"0": [5, 7]}, {"0": None}, [], {str(day): [] for day in range(7)}):
            self.call("PUT", "/api/settings", 400, json={"hours_by_day": bad})

    def test_clock_refreshes_just_before_the_full_minutes(self):
        self.arrange("clock")
        self.idle(1)
        clock, engine = self.engine.plugins["clock"], self.engine
        engine.refresh_seconds = 30
        at = lambda minute, second: time.mktime((2026, 6, 1, 14, minute, second, 0, 0, -1))
        self.assertEqual(clock.next_refresh(at(2, 0)), at(4, 30))
        self.assertEqual(clock.next_refresh(at(5, 2)), at(9, 30))      # just drawn, not again at once
        self.assertEqual(clock.next_refresh(at(4, 58)), at(9, 30))
        self.assertEqual(engine._due()[0], "refresh")
        clock.next_refresh = lambda rendered: 1 / 0                    # must not stop the frame
        self.assertEqual(engine._due()[1], engine.state["rendered_at"] + 900)

    def day(self, date, words="Hi", expect=200, id="", **more):
        return self.call("POST", f"/api/plugins/special/days{id and '/' + id}", expect,
                         data={"date": str(date), "words": words, "yearly": "no", **more})

    def test_special_day_comes_and_goes_by_itself(self):
        today, day = datetime.date.today(), datetime.timedelta(days=1)
        special = self.engine.plugins["special"]
        self.upload("black")
        self.idle(1)
        self.day(today + day, "Tomorrow")
        self.assertIn("special", self.engine.active_plugins)          # turned on by itself
        self.command("next")
        self.idle(1)                                                  # not today, so still the same photo
        self.assertEqual(self.engine._candidates(), [self.engine.playlist[0]])
        self.call("POST", "/api/command/show", 400, json={"item": "special"})
        with mock.patch.object(special, "today", return_value=special.days):       # midnight
            self.engine.wake()
            self.idle(2)
            status = self.engine.status()
            self.assertEqual((status["caption"], status["next_item"], status["today_only"]), ("Tomorrow", "special", True))
            self.command("next")
            self.idle(2)                                              # nothing else today
            self.call("POST", "/api/command/show", json={"item": self.engine.playlist[0]})
            self.idle(3)                                              # but by hand it is possible, for its normal time
            self.assertGreater(self.engine._due()[1], time.time() + 3000)
            self.command("next")
            self.idle(4)
            self.assertEqual(self.engine.status()["caption"], "Tomorrow")
        self.engine.wake()                                            # midnight again
        self.idle(5)
        self.assertEqual(self.engine.status()["caption"], "a")
        self.call("PUT", "/api/plugins/special/settings", json={"when": "turns"})
        with mock.patch.object(special, "today", return_value=special.days):
            self.assertEqual(self.engine.today_only, [])
            self.assertEqual(self.engine._candidates()[0], "special")
        self.day(today, "Today")
        self.call("PUT", "/api/plugins/special/settings", json={"when": "only"})
        with mock.patch.object(special, "_page", side_effect=OSError("damaged")):   # then rather something else
            self.engine._show_first(self.engine._candidates())
            self.assertEqual(self.engine.state["caption"], "a")

    def test_special_days_list(self):
        from plugins.special import next_date
        today = datetime.date.today()
        for date, words in (("", "x"), ("2026-02-30", "x"), (today, " "), (today, "x" * 201), ("2020-01-01", "x")):
            self.day(date, words, 400)
        photo = io.BytesIO()
        Image.new("RGB", (900, 700), "navy").save(photo, "PNG")
        days = self.day("1990-02-28", "", yearly="yes", file=(io.BytesIO(photo.getvalue()), "a.png"))["days"]
        folder = self.engine.plugins["special"].folder
        self.assertEqual([p.name for p in folder.iterdir()], [days[0]["photo"]])
        self.assertEqual(self.http.get(f"/api/plugins/special/photos/{days[0]['photo']}").status_code, 200)
        changed = self.day("1990-02-28", "Happy birthday! \U0001F382", id=days[0]["id"], yearly="yes", photo="keep")["days"][0]
        self.assertEqual((changed["photo"], changed["words"][:5]), (days[0]["photo"], "Happy"))
        for query in ("", f"&date=2027-03-01&words=draft&day={changed['id']}&photo=keep", "&date=2027-03-01&words=" + "long+" * 40):
            self.assertEqual(self.http.get(f"/api/preview/item.png?id=special{query}").status_code, 200, query)
        picture = lambda query: self.http.get(f"/api/preview/item.png?id=special&date=2027-03-01&words=a&day={changed['id']}{query}").data
        self.assertNotEqual(picture("&photo=keep"), picture(""))
        self.assertEqual(self.http.get("/api/preview/item.png?id=special&date=&words=x").status_code, 400)
        self.day("1990-02-28", "Words", id=changed["id"], yearly="yes")
        self.assertEqual(list(folder.iterdir()), [])
        self.day("1990-02-28", id="gone", yearly="yes", expect=400)
        self.assertEqual(self.call("DELETE", f"/api/plugins/special/days/{changed['id']}")["days"], [])
        leap, date = {"date": "2024-02-29", "yearly": True}, datetime.date
        self.assertEqual(next_date(leap, date(2027, 1, 1)), date(2027, 2, 28))
        self.assertEqual(next_date(leap, date(2027, 3, 1)), date(2028, 2, 29))
        self.assertEqual(next_date({"date": "2026-12-26", "yearly": False}, date(2026, 12, 27)), None)

    def test_cleans_the_screen(self):
        self.upload("white")
        self.idle(1)
        engine, black = self.engine, b"\x00" * 192000
        before = engine.state["cleaned_at"]
        self.command("clean")
        self.idle(4)
        self.assertEqual(self.driver.shown[1:], [black, "clear", b"\x11" * 192000])
        self.assertGreater(engine.state["cleaned_at"], before)
        self.assertEqual(engine.status()["caption"], "a")
        at = lambda day, hour, minute=0: time.mktime((2026, 6, day, hour, minute, 0, 0, 0, -1))
        for now, cleaned, expected in ((at(2, 1), at(1, 3), at(2, 3)), (at(2, 3, 1), at(1, 3), at(2, 3)),
                                       (at(2, 3, 5), at(2, 3, 1), at(3, 3)), (at(2, 12), at(1, 3), at(3, 3))):
            engine.state.update(cleaned_at=cleaned)
            with mock.patch("eink.engine.time.time", return_value=now):
                self.assertEqual(engine._due_cleaning(), ("clean", expected))
        engine.state.update(cleaned_at=time.time() - 23 * 3600)
        hour = time.localtime().tm_hour
        self.call("PUT", "/api/settings", json={"hours_on": True, "hours": [hour + 2, 24] if hour < 12 else [0, hour - 2]})
        self.idle(6)            # black and white before going to sleep
        self.assertEqual(self.driver.shown[4:], [black, "clear"])
        self.assertTrue(engine.status()["asleep"])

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
        for bad in (None, ["clock"], [{"id": "nope"}], [{"id": "clock", "time": 7}]):
            self.call("PUT", "/api/carousel", 400, json={"items": bad})
        self.call("PUT", "/api/plugins/carousel/enabled", 400, json={"enabled": True})      # no photos yet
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
