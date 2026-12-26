"""Describes settings once; the website builds the form and we check the input.

    settings = [
        select("order", "Order", [("shuffle", "Shuffle"), ("name", "By name")]),
        toggle("caption", "Show caption", default=True),
        slider("zoom", "Zoom", 1, 3, 0.1, default=1),
        text("city", "City", default="Warsaw"),
    ]
"""


def select(key, label, options, default=None, help=""):
    options = [{"value": v, "label": l} for v, l in options]
    return {"type": "select", "key": key, "label": label, "options": options,
            "default": options[0]["value"] if default is None else default, "help": help}


def toggle(key, label, default=False, help=""):
    return {"type": "toggle", "key": key, "label": label, "default": default, "help": help}


def slider(key, label, min, max, step, default, help=""):
    return {"type": "slider", "key": key, "label": label, "min": min, "max": max, "step": step,
            "default": default, "help": help}


def hours(key, label, default, help="", only_if=None, days=None):
    """Parts of a 24 hour day, as [[5, 7], [14, 22.5]]. only_if: key of a toggle; hidden while that is off.
    days: key of a days() setting; adds buttons to give single days of the week their own hours."""
    return {"type": "hours", "key": key, "label": label, "default": default, "help": help, "only_if": only_if,
            "days": days}


def days(key, label):
    """Hours of single days, as {"5": [[9, 23]], "6": []}: 0 is Monday, [] is closed. {"1": 0} is Tuesday
    same as Monday. Shown by its hours() setting."""
    return {"type": "days", "key": key, "label": label, "default": {}}


def hours_of_day(day, by_day, every_day):
    """The hours of one day (0-6) from a days() setting and the hours() setting it belongs to."""
    for _ in range(7):
        ranges = by_day.get(str(day), every_day)
        if not isinstance(ranges, int):
            return ranges
        day = ranges
    raise ValueError("These days all wait for each other. Give one of them its own hours.")


def text(key, label, default="", help="", max_length=500):
    return {"type": "text", "key": key, "label": label, "default": default, "help": help,
            "max_length": max_length}


def _is_range(value):
    return isinstance(value, list) and len(value) == 2 \
        and all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in value) and 0 <= value[0] < value[1] <= 24


def _merge(ranges):
    """In order, with overlapping and touching ones joined."""
    merged = []
    for start, end in sorted(ranges):
        if merged and start <= merged[-1][1]:
            merged[-1][1] = max(merged[-1][1], end)
        else:
            merged.append([start, end])
    return merged


def _are_ranges(value):
    return isinstance(value, list) and len(value) <= 8 and all(_is_range(r) for r in value)


def _check(field, value):
    kind = field["type"]
    if kind == "select" and value in [o["value"] for o in field["options"]] and not isinstance(value, bool):
        return value
    if kind == "toggle" and isinstance(value, bool):
        return value
    if kind == "slider" and isinstance(value, (int, float)) and not isinstance(value, bool) \
            and field["min"] <= value <= field["max"]:
        return value
    if kind == "hours" and isinstance(value, list) and value:
        ranges = value if isinstance(value[0], list) else [value]       # older versions had just one
        if _are_ranges(ranges):
            return _merge(ranges)
    if kind == "days" and isinstance(value, dict) and set(value) <= set("0123456") \
            and all(_are_ranges(v) or (type(v) is int and 0 <= v <= 6) for v in value.values()):
        if not any(hours_of_day(day, value, [[0, 24]]) for day in range(7)):
            raise ValueError("At least one day needs working hours. To stop everything, turn the display off.")
        return {day: ranges if isinstance(ranges, int) else _merge(ranges) for day, ranges in sorted(value.items())}
    if kind == "text" and isinstance(value, str) and len(value) <= field["max_length"]:
        return value
    raise ValueError(f"{field['label']}: that value is not allowed")


def clean(fields, incoming):
    """Validated copy of `incoming`. Raises ValueError on anything unexpected."""
    known = {f["key"]: f for f in fields}
    if not isinstance(incoming, dict):
        raise ValueError("Settings must be an object")
    for key in incoming:
        if key not in known:
            raise ValueError(f"Unknown setting: {key}")
    return {key: _check(known[key], value) for key, value in incoming.items()}


def with_defaults(fields, saved):
    """Current values; anything missing or no longer valid falls back to default."""
    values = {}
    for field in fields:
        values[field["key"]] = field["default"]
        if field["key"] in saved:
            try:
                values[field["key"]] = _check(field, saved[field["key"]])
            except ValueError:
                pass
    return values
