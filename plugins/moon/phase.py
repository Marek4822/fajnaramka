"""Where the moon is on its monthly round. After Meeus, Astronomical Algorithms;
the main terms only, which gives phases to within a few minutes."""
import datetime
import math

UTC = datetime.timezone.utc
EPOCH = datetime.datetime(2000, 1, 1, 12, tzinfo=UTC)
MONTH = 29.530588


def elongation(moment):
    """Angle between sun and moon: 0 new, 90 first quarter, 180 full, 270 last quarter."""
    d = (moment - EPOCH).total_seconds() / 86400 + 0.0008     # + 69 s: clock time to orbit time
    sin = lambda degrees: math.sin(math.radians(degrees))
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
    return (moon_longitude - sun_longitude) % 360


def illumination(angle):
    return (1 - math.cos(math.radians(angle))) / 2


def next_time(angle, after):
    """When the moon next reaches this angle."""
    moment = after + datetime.timedelta(days=(angle - elongation(after)) % 360 / 360 * MONTH)
    for _ in range(6):
        off = (angle - elongation(moment) + 180) % 360 - 180
        moment += datetime.timedelta(days=off / 360 * MONTH)
    return moment if moment > after else next_time(angle, after + datetime.timedelta(days=2))
