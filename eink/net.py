"""Small helpers for plugins that download things.

Errors never contain the address, because addresses often contain an API key.
"""
import json
import urllib.error
import urllib.parse
import urllib.request

from .plugin import PluginError

TIMEOUT = 20


class NetError(PluginError):
    """status: HTTP status or None. body: the parsed JSON answer, if there was one."""

    def __init__(self, message, status=None, body=None):
        super().__init__(message)
        self.status, self.body = status, body


def download(url, params=None, limit=25_000_000):
    """The bytes at `url`."""
    if params:
        url += ("&" if "?" in url else "?") + urllib.parse.urlencode(params)
    host = urllib.parse.urlsplit(url).hostname
    if not url.startswith(("https://", "http://")) or not host:
        raise NetError("Got an address that is not a web address.")
    request = urllib.request.Request(url, headers={"User-Agent": "eink-frame/1.0"})
    try:
        with urllib.request.urlopen(request, timeout=TIMEOUT) as response:
            data = response.read(limit + 1)
    except urllib.error.HTTPError as error:
        try:
            body = json.loads(error.read(100_000))
        except (ValueError, OSError):
            body = None
        raise NetError(f"{host} answered with error {error.code}.", error.code, body) from None
    except (OSError, ValueError) as error:      # no internet, timeout, broken answer
        raise NetError(f"{host} cannot be reached ({getattr(error, 'reason', None) or type(error).__name__}).") from None
    if len(data) > limit:
        raise NetError(f"The file from {host} is too big.", 413)
    return data


def get_json(url, params=None):
    try:
        return json.loads(download(url, params))
    except ValueError:
        raise NetError("The answer could not be understood.") from None
