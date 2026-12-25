"""The days CME's index futures stop early or stay shut, worked out from the date, so nobody has to keep a list.

Checked against five years of one-minute candles of NQ, ES and YM (October 2021 to December 2026): every early stop and every
closed day is in here. The exceptions were a day of mourning, 2025-01-09, and two Good Fridays with a jobs report, 2023 and
2026, when the index futures traded until 9:15. Metals and energy go on for an hour or two on the short days.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta
from functools import lru_cache
from zoneinfo import ZoneInfo

ET = ZoneInfo("America/New_York")


@lru_cache(maxsize=4000)
def early_stop(day: date) -> int | None:
    """The minute of the day at which index futures stop early, New York time: 13:00 on US holidays, 13:15 on the days beside
    two of them. None on every other day."""

    def monday(month: int, nth: int) -> date:
        first = date(day.year, month, 1)
        return first + timedelta(days=(0 - first.weekday()) % 7 + 7 * (nth - 1))

    last_may, november = date(day.year, 5, 31), date(day.year, 11, 1)
    memorial = last_may - timedelta(days=last_may.weekday())
    thanksgiving = november + timedelta(days=(3 - november.weekday()) % 7 + 21)
    july4 = _observed(day.year, 7, 4)
    if day in (monday(1, 3), monday(2, 3), memorial, _observed(day.year, 6, 19), july4, monday(9, 1), thanksgiving):
        return 13 * 60
    beside = {thanksgiving + timedelta(days=1)}
    if july4 == date(day.year, 7, 4) and july4.weekday() != 0:
        beside.add(date(day.year, 7, 3))
    if date(day.year, 12, 24).weekday() < 4:   # on a Friday it is the day the exchange takes for Christmas
        beside.add(date(day.year, 12, 24))
    return 13 * 60 + 15 if day in beside else None


def short_day(day: date) -> bool:
    return early_stop(day) is not None


@lru_cache(maxsize=4000)
def closed_day(day: date) -> bool:
    """A weekday without a session: New Year's Day, Good Friday or Christmas."""
    new_year = date(day.year, 1, 1)
    if new_year.weekday() == 6:   # one on a Saturday is not made up for
        new_year += timedelta(days=1)
    return day in (new_year, _easter(day.year) - timedelta(days=2), _observed(day.year, 12, 25))


def holiday(epoch: float) -> bool:
    """Are the index futures shut at this moment although they trade at this hour on other days?

    A day's session begins at 18:00 the evening before."""
    when = datetime.fromtimestamp(epoch, ET)
    if closed_day(when.date() + timedelta(days=int(when.hour >= 18))):
        return True
    stop = early_stop(when.date())
    return stop is not None and stop <= when.hour * 60 + when.minute < 18 * 60


def _observed(year: int, month: int, number: int) -> date:
    """A holiday on a Saturday is taken on the Friday before, one on a Sunday on the Monday after."""
    when = date(year, month, number)
    return when + timedelta(days={5: -1, 6: 1}.get(when.weekday(), 0))


def _easter(year: int) -> date:
    a, b, c = year % 19, year // 100, year % 100
    h = (19 * a + b - b // 4 - (8 * b + 13) // 25 + 15) % 30
    l = (32 + 2 * (b % 4) + 2 * (c // 4) - h - c % 4) % 7
    m = (a + 11 * h + 22 * l) // 451
    month, day = divmod(h + l - 7 * m + 114, 31)
    return date(year, month, day + 1)
