"""The time as you would say it."""
EN = "twelve one two three four five six seven eight nine ten eleven".split()
EN_MINUTES = {5: "five", 10: "ten", 15: "quarter", 20: "twenty", 25: "twenty-five"}
PL = "dwunasta pierwsza druga trzecia czwarta piąta szósta siódma ósma dziewiąta dziesiąta jedenasta".split()
PL_MINUTES = {5: "pięć", 10: "dziesięć", 15: "kwadrans", 20: "dwadzieścia"}


def in_words(hour, minute, language):
    """[(line, is it the hour?), ...], rounded to five minutes."""
    minute = (minute + 2) // 5 * 5
    hour, minute = hour + minute // 60, minute % 60
    now, following = hour % 12, (hour + 1) % 12
    if language == "pl":
        # "po drugiej", "wpół do drugiej", but "za pięć druga"
        after = lambda h: PL[h][:-1] + ("iej" if PL[h].endswith("ga") else "ej")
        if minute == 0:
            return [("jest", False), (PL[now], True)]
        if minute <= 20:
            return [(PL_MINUTES[minute], False), ("po", False), (after(now), True)]
        if minute == 25:
            return [("za pięć", False), ("wpół do", False), (after(following), True)]
        if minute == 30:
            return [("wpół do", False), (after(following), True)]
        if minute == 35:
            return [("pięć po", False), ("wpół do", False), (after(following), True)]
        return [("za", False), (PL_MINUTES[60 - minute], False), (PL[following], True)]
    if minute == 0:
        return [("it's", False), (EN[now], True), ("o'clock", False)]
    if minute == 30:
        return [("half", False), ("past", False), (EN[now], True)]
    if minute < 30:
        return [(EN_MINUTES[minute], False), ("past", False), (EN[now], True)]
    return [(EN_MINUTES[60 - minute], False), ("to", False), (EN[following], True)]
