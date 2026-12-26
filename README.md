# fajnaramka

A picture frame for the Waveshare 7.3" E6 (Spectra 6) e-paper display and a
Raspberry Pi Zero 2 W, controlled from a website on your home network.

## Set up the Pi (once)

```bash
git clone <your repo url> ~/fajnaramka
cd ~/fajnaramka
./deploy/install.sh
```

Then open `http://<name of your pi>.local:8080`. The app starts with the Pi.

## Update the Pi

```bash
cd ~/fajnaramka && git pull
```

The running app notices the new commit within a few seconds and restarts itself.
If `requirements.txt` changed, the new libraries are installed first. Photos and
settings are in `data/`, which git ignores. Run `install.sh` again only if
`deploy/install.sh` itself changed.

## API keys

Open `keys.txt` in the project folder and put your key after the `=` sign:

```
weatherapi = your-key-here
nasa = your-key-here
```

Save it, that is all. The file appears when the app starts for the first time. Git
ignores it, so it stays on that machine and your keys never end up online.

## Run on a PC

```bash
pip install -r requirements.txt
python3 run.py                          # http://localhost:8080, with a pretend display
python3 -m unittest discover tests
```

## Add a plugin

Make a folder in `plugins/` (the name may use a-z, 0-9 and _) with an `__init__.py`:

```python
from PIL import Image, ImageDraw
from eink.fields import text
from eink.plugin import Plugin

class Note(Plugin):
    name = "Note"
    description = "A few words in big letters."
    mode = "graphic"
    settings = [text("words", "What to write", default="Hello")]

    def render(self, size):
        image = Image.new("RGB", size, "white")
        ImageDraw.Draw(image).text((size[0] / 2, size[1] / 2), self.options["words"],
                                   "red", self.font(80, bold=True), anchor="mm")
        return image
```

Restart the app, then turn the plugin on under Plugins. The settings form is made for you.

| | |
|---|---|
| `mode` | `"photo"` dithers. `"graphic"` uses only the six flat inks, for sharp text. |
| `render(size)` | Return an image of that size, or `None` if there is nothing to show. |
| `key`, `key_url` | Adds a line to `keys.txt`. Read it with `self.api_key()`. |
| `eink/net.py` | `get_json()` and `download()` with timeouts and safe error messages. |
| `PluginError` | Raise it to show a message to the user as it is. |
| `settings` | `select`, `toggle`, `slider`, `hours`, `days`, `text` from `eink/fields.py`. Read them with `self.options`. |
| `items()`, `render_item(item, size)` | For several things in one plugin, each with its own place in the carousel. See `plugins/carousel`. |
| `preview(size, values)` | The preview on the plugin's page. Only needed to show unsaved input, see `plugins/note`. |
| `self.redraw(item)` | Renders again if it is on the display, for example after a change on the website. |
| `wish()` | `"skip"` when there is nothing to show today, `"only"` to have the day for itself. See `plugins/special`. |
| `next_refresh(rendered)` | When to render again, if the plugin knows better than the user's setting. See `plugins/clock`. |
| `self.dither(photo)` | Puts a photo inside a `"graphic"` plugin. |
| `eink/draw.py` | Fonts, text that fits, and cards for the light style. |
| `self.caption` | Text under the picture on the website. |
| `self.state` | Saved values: `self.state.get("x")`, `self.state.update(x=1)`. |
| `self.data_dir` | A folder for the plugin's files. |
| `routes(blueprint)` | Extra web addresses under `/api/plugins/<name>/`. |
| `icon.svg` | The icon on the Plugins page, 64x64. Without it you get a puzzle piece. |
| `ui.js` | Your own controls on the Plugins page. See `plugins/carousel/ui.js`. |

If a plugin crashes, its error is shown on the Plugins page and the frame moves on.

## Good to know

- A full refresh takes about half a minute and flashes. That is how these panels work.
- The website has no password. Keep it on your home network.
- Settings > Picture has four looks. "Compare looks on display" shows them side by side on the panel.
- An 800x480 PNG or BMP made of only the six pure colours is shown dot for dot,
  except that "Clean white and black" removes stray dots from it. Set that to 0 to turn it off.
- The dots are optimised by `eink/refine.c`, which compiles itself on first use. That needs `gcc`;
  Settings shows "Dots: Fine" when it works. If not: `sudo apt install gcc libc6-dev`, then restart the app.
- If colours in the preview differ from the panel, adjust `INKS` in `eink/imaging.py`.
- Logs on the Pi: `journalctl -u fajnaramka -f`
- `EINK_PORT`, `EINK_DATA` and `EINK_DRIVER=mock` change the port, data folder and driver.
