"""The physical display. Two drivers with the same three methods:

  WaveshareDriver  the real 7.3" panel
  MockDriver       a pretend one, so the project runs on a normal PC

Pick one with EINK_DRIVER=waveshare|mock; by default it depends on the machine.
"""
import logging
import os
import time

log = logging.getLogger(__name__)

WIDTH, HEIGHT = 800, 480
BUSY_TIMEOUT = 60   # seconds; a normal refresh takes about 20-30


class PanelError(Exception):
    pass


class WaveshareDriver:
    name = "waveshare"

    def __init__(self):
        self._epd = None

    def _open(self):
        if self._epd is None:
            # Imported late: this claims the GPIO pins.
            from .vendor.waveshare_epd import epd7in3e, epdconfig

            class EPD(epd7in3e.EPD):
                # The original waits forever if the panel is unplugged.
                def ReadBusyH(self):
                    deadline = time.monotonic() + BUSY_TIMEOUT
                    while epdconfig.digital_read(self.busy_pin) == 0:
                        if time.monotonic() > deadline:
                            raise PanelError("The display is not answering. Check the HAT and the ribbon cable.")
                        time.sleep(0.01)

            self._epd, self._config = EPD(), epdconfig
        return self._epd

    def _session(self, work):
        """Wake the panel, do the work, and always put it back to sleep.

        Leaving a Spectra panel powered between refreshes damages it.
        """
        try:
            epd = self._open()
            try:
                epd.init()
                work(epd)
            except BaseException:
                self._power_cut()
                raise
            epd.sleep()
        except PanelError:
            raise
        except Exception as error:
            raise PanelError(f"Display driver failed: {error}") from error

    def _power_cut(self):
        try:
            self._config.module_exit()
        except Exception:
            log.exception("could not power the panel down")

    def show(self, packed):
        self._session(lambda epd: epd.display(packed))

    def clear(self):
        self._session(lambda epd: epd.display(bytes([0x11]) * (WIDTH * HEIGHT // 2)))


class MockDriver:
    name = "mock"
    delay = float(os.environ.get("EINK_MOCK_DELAY", 3))

    def show(self, packed):
        if len(packed) != WIDTH * HEIGHT // 2:
            raise PanelError(f"wrong frame size: {len(packed)} bytes")
        time.sleep(self.delay)

    def clear(self):
        time.sleep(self.delay)


def _on_raspberry():
    try:
        with open("/proc/device-tree/model") as f:
            return "Raspberry" in f.read()
    except OSError:
        return False


def create_driver():
    choice = os.environ.get("EINK_DRIVER") or ("waveshare" if _on_raspberry() else "mock")
    if choice not in ("waveshare", "mock"):
        raise SystemExit(f"EINK_DRIVER must be waveshare or mock, not {choice!r}")
    log.info("display driver: %s", choice)
    return WaveshareDriver() if choice == "waveshare" else MockDriver()
