"""Holiday carousel slot.

Each run picks one scene at random from the holiday in progress, or from the
next one coming up when none is, so the slot always has something seasonal.
The same scene never plays twice in a row while the group has others.

Set ``"holiday_override": "<name>"`` in config/config.json to preview a
holiday out of season.
"""

import importlib
import json
import logging
import os
import random
from datetime import date, timedelta

logger = logging.getLogger(__name__)

_CONFIG_PATH = os.path.join(os.path.dirname(__file__), "..", "..", "..", "config", "config.json")


def easter(year):
    """Western Easter Sunday (anonymous Gregorian algorithm)."""
    a, b, c = year % 19, year // 100, year % 100
    d, e = divmod(b, 4)
    g = (8 * b + 13) // 25
    h = (19 * a + b - d - g + 15) % 30
    i, k = divmod(c, 4)
    m = (32 + 2 * e + 2 * i - h - k) % 7
    n = (a + 11 * h + 22 * m) // 451
    month, day = divmod(h + m - 7 * n + 114, 31)
    return date(year, month, day + 1)


def thanksgiving(year):
    """US Thanksgiving: the fourth Thursday of November."""
    first = date(year, 11, 1)
    return first + timedelta(days=(3 - first.weekday()) % 7 + 21)


def _valentines_window(year):
    return date(year, 2, 1), date(year, 2, 14)


def _st_patricks_window(year):
    return date(year, 3, 1), date(year, 3, 17)


def _easter_window(year):
    # Two weeks of eggs, starting no earlier than the day after St. Patrick's.
    sunday = easter(year)
    return max(sunday - timedelta(days=13), date(year, 3, 18)), sunday


def _july_4th_window(year):
    return date(year, 6, 28), date(year, 7, 5)


def _thanksgiving_window(year):
    return date(year, 11, 1), thanksgiving(year)


def _new_year_window(year):
    return date(year, 12, 27), date(year + 1, 1, 2)


def _christmas_window(year):
    return date(year, 12, 1), date(year, 12, 26)


def _halloween_window(year):
    return date(year, 10, 1), date(year, 10, 31)


# name -> (window(year) -> (first day, last day), scene module paths)
HOLIDAYS = {
    "valentines": (_valentines_window, ["src.display.holidays.cupid"]),
    "st_patricks": (_st_patricks_window, ["src.display.holidays.pot_of_gold"]),
    "easter": (_easter_window, ["src.display.holidays.egg_hunt"]),
    "july_4th": (_july_4th_window, ["src.display.holidays.flag_wave"]),
    "halloween": (_halloween_window, [
        "src.display.pumpkin",
        "src.display.skeleton",
        "src.display.big_eye",
    ]),
    "thanksgiving": (_thanksgiving_window, ["src.display.holidays.turkey"]),
    "christmas": (_christmas_window, [
        "src.display.holidays.santa_sleigh",
        "src.display.holidays.snowman",
    ]),
    "new_year": (_new_year_window, [
        "src.display.holidays.fireworks",
        "src.display.holidays.ball_drop",
    ]),
}


def current_holiday(today=None):
    """The holiday whose window contains today, else the next one to start."""
    today = today or date.today()
    upcoming = None
    for name, (window, _) in HOLIDAYS.items():
        for year in (today.year - 1, today.year, today.year + 1):
            first, last = window(year)
            if first <= today <= last:
                return name
            if first > today and (upcoming is None or first < upcoming[0]):
                upcoming = (first, name)
    return upcoming[1]


def _override():
    try:
        with open(_CONFIG_PATH) as f:
            name = json.load(f).get("holiday_override")
    except (OSError, ValueError, AttributeError):
        return None
    if name in HOLIDAYS:
        return name
    if name:
        logger.warning("Ignoring unknown holiday_override %r", name)
    return None


_session = {"last": None, "rng": random.Random()}


def pick_scene(holiday, session=None):
    s = session or _session
    choices = HOLIDAYS[holiday][1]
    fresh = [m for m in choices if m != s["last"]] or choices
    s["last"] = s["rng"].choice(fresh)
    return s["last"]


def run(matrix, duration=60):
    holiday = _override() or current_holiday()
    path = pick_scene(holiday)
    logger.info("Holiday slot: %s -> %s", holiday, path)
    try:
        importlib.import_module(path).run(matrix, duration=duration)
    except Exception as e:
        logger.error("Holiday scene %s failed: %s", path, e, exc_info=True)
        try:
            matrix.Clear()
        except Exception:
            pass
