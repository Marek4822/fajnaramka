"""Where the moon is on its monthly round, and when it rises and sets. After Meeus, Astronomical Algorithms;
the main terms only, which gives phases to within a few minutes."""
import datetime
import math

UTC = datetime.timezone.utc
EPOCH = datetime.datetime(2000, 1, 1, 12, tzinfo=UTC)
MONTH = 29.530588


def position(moment):
    """(longitude, latitude, distance in km, angle to the sun), seen from the middle of the earth"""
    d = (moment - EPOCH).total_seconds() / 86400 + 0.0008     # + 69 s: clock time to orbit time
    sin = lambda degrees: math.sin(math.radians(degrees))
    cos = lambda degrees: math.cos(math.radians(degrees))
    sun = 357.52911 + 0.98560028 * d            # mean anomalies and arguments
    moon = 134.96340 + 13.06499295 * d
    far = 297.85019 + 12.19074912 * d
    node = 93.27210 + 13.22935024 * d
    sun_longitude = 280.46646 + 0.98564736 * d + 1.914602 * sin(sun) + 0.019993 * sin(2 * sun)
    moon_longitude = (218.31645 + 13.17639648 * d + 6.288774 * sin(moon) + 1.274027 * sin(2 * far - moon)
                      + 0.658314 * sin(2 * far) + 0.213618 * sin(2 * moon) - 0.185116 * sin(sun)
                      - 0.114332 * sin(2 * node) + 0.058793 * sin(2 * far - 2 * moon)
                      + 0.057066 * sin(2 * far - sun - moon) + 0.053322 * sin(2 * far + moon)
                      + 0.045758 * sin(2 * far - sun) - 0.040923 * sin(sun - moon) - 0.034720 * sin(far)
                      - 0.030383 * sin(sun + moon))
    latitude = (5.128122 * sin(node) + 0.280602 * sin(moon + node) + 0.277693 * sin(moon - node)
                + 0.173237 * sin(2 * far - node) + 0.055413 * sin(2 * far - moon + node)
                + 0.046271 * sin(2 * far - moon - node) + 0.032573 * sin(2 * far + node)
                + 0.017198 * sin(2 * moon + node) + 0.009266 * sin(2 * far + moon - node))
    distance = (385000.56 - 20905.355 * cos(moon) - 3699.111 * cos(2 * far - moon) - 2955.968 * cos(2 * far)
                - 569.925 * cos(2 * moon) + 246.158 * cos(2 * far - 2 * moon) - 204.586 * cos(2 * far - sun)
                - 170.733 * cos(2 * far + moon) - 152.138 * cos(2 * far - sun - moon) - 129.620 * cos(sun - moon)
                + 108.743 * cos(far) + 104.755 * cos(sun + moon) + 79.661 * cos(moon - 2 * node)
                + 48.888 * cos(sun) - 34.782 * cos(4 * far - moon) + 30.824 * cos(2 * far + sun))
    return moon_longitude % 360, latitude, distance, (moon_longitude - sun_longitude) % 360


def elongation(moment):
    """Angle between sun and moon: 0 new, 90 first quarter, 180 full, 270 last quarter."""
    return position(moment)[3]


def illumination(angle):
    return (1 - math.cos(math.radians(angle))) / 2


def next_time(angle, after):
    """When the moon next reaches this angle."""
    moment = after + datetime.timedelta(days=(angle - elongation(after)) % 360 / 360 * MONTH)
    for _ in range(6):
        off = (angle - elongation(moment) + 180) % 360 - 180
        moment += datetime.timedelta(days=off / 360 * MONTH)
    return moment if moment > after else next_time(angle, after + datetime.timedelta(days=2))


def age(moment):
    """Days since the last new moon."""
    new = next_time(0, moment - datetime.timedelta(days=31))
    following = next_time(0, new + datetime.timedelta(days=2))
    return (moment - (following if following <= moment else new)).total_seconds() / 86400


def height(moment, latitude, longitude):
    """Degrees between the upper edge of the moon and the horizon; below it when negative."""
    along, across, distance, _ = position(moment)
    d = (moment - EPOCH).total_seconds() / 86400
    along, across, tilt, here = (math.radians(v) for v in (along, across, 23.4393 - 3.563e-7 * d, latitude))
    ascension = math.atan2(math.sin(along) * math.cos(tilt) - math.tan(across) * math.sin(tilt), math.cos(along))
    declination = math.asin(math.sin(across) * math.cos(tilt) + math.cos(across) * math.sin(tilt) * math.sin(along))
    turn = math.radians(280.46062 + 360.98564737 * d + longitude) - ascension
    up = math.asin(math.sin(here) * math.sin(declination) + math.cos(here) * math.cos(declination) * math.cos(turn))
    # The moon is near, so it stands lower for us than for the middle of the earth; air lifts it a little.
    return math.degrees(up) - 0.7275 * math.degrees(math.asin(6378.14 / distance)) + 0.5667


def next_crossing(after, latitude, longitude, rising):
    """The next moonrise or moonset, or None if there is none within two days (far north or south)."""
    step = datetime.timedelta(minutes=15)
    before = height(after, latitude, longitude)
    for i in range(1, 2 * 24 * 4 + 1):
        now = height(after + i * step, latitude, longitude)
        if (before < 0 <= now) if rising else (before >= 0 > now):
            return after + (i - 1 + before / (before - now)) * step
        before = now
    return None
