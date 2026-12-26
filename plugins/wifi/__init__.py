"""A QR code that connects a guest's phone to the Wi-Fi."""
import re

from eink.draw import BLACK, BLUE, BOLD, canvas, card, font, pill, text, wrap_runs
from eink.fields import select, toggle
from eink.fields import text as text_field
from eink.plugin import Plugin, PluginError

from . import qr

WORDS = {"en": ("GUEST WI-FI", "Scan to connect", "NETWORK", "PASSWORD", "No password needed"),
         "pl": ("WI-FI DLA GOŚCI", "Zeskanuj i połącz", "SIEĆ", "HASŁO", "Bez hasła")}


class Wifi(Plugin):
    name = "Guest Wi-Fi"
    description = "Visitors scan a code and are online."
    mode = "graphic"
    settings = [
        text_field("network", "Network name", max_length=32, help="Exactly as your phone shows it, also capital letters."),
        text_field("password", "Password", max_length=63,
                   help="Everyone who sees the frame can use it, so a guest network is best."),
        select("security", "Security", [("WPA", "Password (WPA, WPA2, WPA3)"), ("nopass", "Open, no password")]),
        toggle("written", "Also write the password on the screen", default=True),
        toggle("hidden", "The network is hidden"),
        select("language", "Language", [("en", "English"), ("pl", "Polski")]),
    ]

    def render(self, size):
        options = self.options
        network, password, is_open = options["network"], options["password"], options["security"] == "nopass"
        if not network.strip():
            raise PluginError("Fill in the name of your Wi-Fi first.")
        if not is_open and len(password) < 8:
            raise PluginError("Fill in the password. It has at least 8 characters.")
        heading, scan, network_label, password_label, no_password = WORDS[options["language"]]
        self.caption = network
        code = qr.make(address(network, None if is_open else password, options["hidden"]).encode())

        image, draw = canvas(size)
        if size[0] > size[1]:
            box, (x0, y0, x1, y1) = (14, 14, 466, 466), (484, 14, 786, 466)
        else:
            box, (x0, y0, x1, y1) = (14, 14, 466, 466), (14, 482, 466, 786)
        card(draw, box)
        step = (box[2] - box[0] - 8) // (len(code) + 8)         # with 4 modules of white on each side
        left, top = ((a + b - step * len(code)) // 2 for a, b in ((box[0], box[2]), (box[1], box[3])))
        for r, line in enumerate(code):
            for c, black in enumerate(line):
                if black:
                    x, y = left + c * step, top + r * step
                    draw.rectangle((x, y, x + step - 1, y + step - 1), fill=BLACK)

        middle, wide = (x0 + x1) / 2, size[0] > size[1]
        pill(draw, (middle, y0 + 18), heading, 16, x1 - x0)
        if wide:
            waves(draw, middle, y0 + 146, 80)
        text(draw, (middle, y0 + (194 if wide else 72)), scan, 34, x1 - x0, "mm", BOLD)
        start = y0 + (232 if wide else 108)
        facts = [(network_label, network)]
        if is_open:
            facts.append((password_label, no_password))
        elif options["written"]:
            facts.append((password_label, password))
        card(draw, (x0, start, x1, y1))
        height = (y1 - start - 8) / len(facts)
        for i, (label, value) in enumerate(facts):
            self._fact(draw, middle, start + 4 + height * i, height, label, value, x1 - x0 - 32)
        return image

    @staticmethod
    def _fact(draw, middle, top, height, label, value, width):
        text(draw, (middle, top + 18), label, 13, width, "mm", BOLD, BLUE)
        for size in range(28, 11, -1):          # a long password goes over several lines
            lines = wrap_runs(value, size, width, BOLD)
            if len(lines) * size * 1.25 <= height - 34:
                break
        y = top + 28 + (height - 34) / 2 - (len(lines) - 1) * size * 0.625
        for i, line in enumerate(lines):
            draw.text((middle, y + i * size * 1.25), line, BLACK, font(size, BOLD), anchor="mm")


def address(network, password, hidden):
    """What the code says. https://github.com/zxing/zxing/wiki/Barcode-Contents#wi-fi-network-config-android-ios-11"""
    escaped = lambda words: re.sub(r'([\\;,:"])', r"\\\1", words)
    return (f"WIFI:T:{'nopass' if password is None else 'WPA'};S:{escaped(network)};"
            + (f"P:{escaped(password)};" if password is not None else "") + ("H:true;" if hidden else "") + ";")


def waves(draw, x, y, r):
    """The Wi-Fi sign; y is the dot at the bottom."""
    for part in (1, 0.68, 0.36):
        d = r * part
        draw.arc((x - d, y - d, x + d, y + d), 225, 315, fill=BLUE, width=10)
    draw.ellipse((x - 7, y - 9, x + 7, y + 5), fill=BLUE)
