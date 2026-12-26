"""Public holidays (days off) in Poland, worked out for any year."""
import datetime

FIXED = {
    (1, 1): ("New Year's Day", "Nowy Rok"),
    (1, 6): ("Epiphany", "Trzech Króli"),
    (5, 1): ("Labour Day", "Święto Pracy"),
    (5, 3): ("Constitution Day", "Święto Konstytucji 3 Maja"),
    (8, 15): ("Assumption Day", "Wniebowzięcie NMP"),
    (11, 1): ("All Saints' Day", "Wszystkich Świętych"),
    (11, 11): ("Independence Day", "Święto Niepodległości"),
    (12, 25): ("Christmas Day", "Boże Narodzenie"),
    (12, 26): ("Second Day of Christmas", "Drugi dzień Świąt"),
}
# Days after Easter Sunday.
MOVING = {
    0: ("Easter Sunday", "Wielkanoc"),
    1: ("Easter Monday", "Poniedziałek Wielkanocny"),
    49: ("Pentecost", "Zielone Świątki"),
    60: ("Corpus Christi", "Boże Ciało"),
}


def easter(year):
    """Gregorian Easter Sunday (the "anonymous" algorithm)."""
    a, b, c = year % 19, year // 100, year % 100
    h = (19 * a + b - b // 4 - (b - (b + 8) // 25 + 1) // 3 + 15) % 30
    k = (32 + 2 * (b % 4) + 2 * (c // 4) - h - c % 4) % 7
    m = (a + 11 * h + 22 * k) // 451
    month, day = divmod(h + k - 7 * m + 114, 31)
    return datetime.date(year, month, day + 1)


def holidays(year):
    """{date: (English name, Polish name)}"""
    days = {datetime.date(year, *when): names for when, names in FIXED.items()}
    if year >= 2025:    # a day off since 2025
        days[datetime.date(year, 12, 24)] = ("Christmas Eve", "Wigilia")
    for offset, names in MOVING.items():
        date = easter(year) + datetime.timedelta(days=offset)
        # Both can fall on 1 or 3 May; keep both names then.
        days[date] = tuple(" / ".join(pair) for pair in zip(days[date], names)) if date in days else names
    return days
