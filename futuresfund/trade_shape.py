"""The shape of a run's trades: entries a trading day and a window, and the retries after a win.

The owner's one-shot rule (18 December 2026, widened on 23 December to fit the owner's NQV5 script): a
strategy trades in at most two windows a trading day, with a limit on the entries in a window and in a day
(objective.WINDOWS_MAX, PER_WINDOW_MAX, PER_DAY_MAX), and never takes the same kind of trade again in a
window where it already won. A different kind of trade after a win, such as a trend ride after the opening
trade, is a trade of its own and is allowed. The kind is read from the entry's name (setup_of). The engine measures the shape while it still holds the trade list (backtrader_engine.execute_script) and
stores it on the row as "shape"; objective.acceptance_misses judges the row from that, so no reader
needs the trades again.

The windows are the script's own when it declares them (the template's w1_start, w1_minutes, w2_start
and w2_minutes inputs: HHMM clocks and lengths in minutes). A script without them is judged on the two
halves of the trading day: the day session from 09:30 to 17:00 and the night from 18:00 to 09:30 the
next morning. A trading day is the New York calendar date for an entry from 09:30 to midnight; an
entry between midnight and 09:30 belongs to the previous date, because it is that day's evening
session running on. The entries a day are counted on the trading day. The entries in a window, and the
retries, are counted on the window instance: a declared window belongs to the calendar date that holds
its start minute, so a window that straddles 09:30 (08:00 for two hours) is one window, not two; the
inferred halves start at 09:30 and 18:00, so for them the window's date is the trading day.

A market order signalled on a window's last bar fills on the next bar, and the engine stamps the entry
with that bar, so a fill at the window's end minute is inside the window: the fill range of a window is
[start, end + one bar width). The engine passes the chart's bar width (backtrader_engine.execute_script).
"""

from __future__ import annotations

import re
from collections import Counter
from datetime import date, timedelta

# The window inputs of a template script (docs/one_shot_2to1_implementation_spec.md, 1.1).
WINDOW_NAMES = ("w1_start", "w1_minutes", "w2_start", "w2_minutes")
DAY_SPLIT = 9 * 60 + 30          # 09:30 New York: a trading day starts here
MINUTES_A_DAY = 24 * 60
# The two halves of the trading day for a script without window inputs, as [start, end) minutes of the New York
# day. The night window runs past midnight, so its end is past 1440.
INFERRED_WINDOWS = ((DAY_SPLIT, 17 * 60), (18 * 60, MINUTES_A_DAY + DAY_SPLIT))

_INPUT_DEFAULT = r"(?m)^\s*{name}\s*=\s*input(?:\.\w+)?\(\s*(?:defval\s*=\s*)?(-?\d+(?:\.\d+)?)"


def _number(value) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def hhmm_minutes(value) -> int | None:
    """An HHMM clock (930, 1800) as minutes of the day. None for a value that is not a clock."""
    number = _number(value)
    if number is None:
        return None
    clock = int(number)
    if clock < 0 or clock > 2359 or clock % 100 > 59:
        return None
    return (clock // 100) * 60 + clock % 100


def window_inputs(text: str | None) -> dict:
    """The defaults of the window inputs in a script as it ran, by name, for the names it declares.

    The run copy carries the attempt's values as its defaults (strategy._apply_inputs writes them), so
    reading them here is reading the settings the trades were taken with.
    """
    found = {}
    for name in WINDOW_NAMES:
        match = re.search(_INPUT_DEFAULT.format(name=name), text or "")
        if match:
            found[name] = float(match.group(1))
    return found


def declared_windows(params: dict | None) -> list[list[int]] | None:
    """The windows a script declares, as [start, end) minutes of the New York day; end is past 1440 for a window
    that crosses midnight. Window 2 is off at w2_minutes 0. None when the settings have no window inputs."""
    params = params if isinstance(params, dict) else {}
    windows = []
    declared = False
    for start_name, length_name in (("w1_start", "w1_minutes"), ("w2_start", "w2_minutes")):
        if start_name not in params and length_name not in params:
            continue
        declared = True
        start = hhmm_minutes(params.get(start_name))
        length = _number(params.get(length_name))
        if start is None or length is None or length <= 0:
            continue
        windows.append([start, start + int(round(length))])
    return windows if declared else None


def minute_of_day(stamp) -> int | None:
    """Minutes since midnight of a 'YYYY-MM-DD HH:MM' New York time, or None."""
    text = str(stamp or "")
    try:
        return int(text[11:13]) * 60 + int(text[14:16])
    except ValueError:
        return None


def trading_day(stamp) -> str | None:
    """The trading day of an entry at 'YYYY-MM-DD HH:MM' New York: its date, or the day before until 09:30."""
    minute = minute_of_day(stamp)
    if minute is None:
        return None
    try:
        day = date.fromisoformat(str(stamp)[:10])
    except ValueError:
        return None
    if minute < DAY_SPLIT:
        day -= timedelta(days=1)
    return day.isoformat()


def window_slot(minute: int, windows, width: int = 0) -> tuple[int, int] | None:
    """Which window holds this minute of the day, and whether that window opened on the entry's own date (0) or
    the day before (1, a window past midnight holding the early minutes). None when no window holds it.

    width is one bar of the chart in minutes: a fill stamped at the window's end minute, or inside the bar after
    it, was signalled on the window's last bar, so the fill range is [start, end + width).
    """
    width = max(int(width or 0), 0)
    for index, window in enumerate(windows or []):
        start, end = int(window[0]), int(window[1]) + width
        if start <= minute < end:
            return index, 0
        if start <= minute + MINUTES_A_DAY < end:
            return index, 1
    return None


def window_index(minute: int, windows, width: int = 0) -> int | None:
    """Which window holds this minute of the day, or None (window_slot without the date)."""
    slot = window_slot(minute, windows, width)
    return slot[0] if slot else None


def window_opened(stamp, days_back: int) -> str | None:
    """The calendar date a window that holds the entry at 'YYYY-MM-DD HH:MM' opened on: the entry's date, or the
    day before for a window that crossed midnight. The key the per-window and retry rules count on."""
    try:
        day = date.fromisoformat(str(stamp)[:10])
    except ValueError:
        return None
    return (day - timedelta(days=int(days_back))).isoformat()


# Words of an entry's name that say its side, not its kind, and words that say it is another go at the last trade.
_SIDE_WORDS = frozenset({"long", "short", "buy", "sell", "bull", "bear", "bullish", "bearish", "up", "down", "entry", "enter", "trade", "le", "se", "l", "s"})
_AGAIN_WORDS = frozenset({"re", "reentry", "reenter", "retry", "again", "second", "third"})
AGAIN = "again"
# The several-setups template (setup_template) starts every entry's name with its setup: "Setup B: Band edge long".
_SETUP = re.compile(r"\s*setup ([a-d])\b")


def setup_of(signal) -> str:
    """The kind of trade an entry's name says it is, without its side or number: "Open long" and "Open short" are
    "open", the template's "W1" and "W1R" are "w". "" for a name that says only the side ("Long 2"), and AGAIN for a
    re-entry ("Re-entry short"), which is another go at whatever came before it."""
    text = str(signal or "").lower()
    if re.fullmatch(r"\s*w\d+r?\s*", text):
        return "w"
    template = _SETUP.match(text)
    if template:
        return f"setup {template.group(1)}"
    words = [word for word in re.findall(r"[a-z]+", text) if word not in _SIDE_WORDS]
    if any(word in _AGAIN_WORDS for word in words):
        return AGAIN
    return " ".join(words)


def setup_results(trades) -> dict:
    """{"Setup A: Opening candle": [profit, trades, won]} for a script on the several-setups template, long and short
    together. Empty for any other script."""
    out: dict = {}
    for trade in trades or []:
        pnl = _number(trade.get("pnl")) if isinstance(trade, dict) else None
        name = str(trade.get("entry_signal") or "") if pnl is not None else ""
        if not _SETUP.match(name.lower()):
            continue
        cell = out.setdefault(re.sub(r"\s+(?:long|short)$", "", name), [0.0, 0, 0])
        cell[0] = round(cell[0] + pnl, 2)
        cell[1] += 1
        cell[2] += 1 if pnl > 0 else 0
    return dict(sorted(out.items()))


def _repeats_a_win(setup: str, when: str, before: list) -> bool:
    """Whether an entry is the same kind of trade again after a win. before holds the window's earlier entries in order
    as (setup, pnl, exit time); one still open at this entry is no win yet. A re-entry repeats the last closed trade.
    A name that does not say its kind matches every other, so a script cannot pass by leaving its entries unnamed."""
    closed = [(kind, pnl) for kind, pnl, left in before if not left or when >= left]
    if not closed:
        return False
    if setup == AGAIN:
        return (closed[-1][1] or 0) > 0
    return any((pnl or 0) > 0 and (kind == setup or not kind or not setup) for kind, pnl in closed)


def shape_of(trades, params: dict | None = None, root: str | None = None, bar_seconds: float | None = None) -> dict:
    """The shape of a trade list, as the row stores it:

    windows            the windows judged, [start, end) minutes of the New York day
    declared           True when they came from the script's window inputs
    max_per_day        the most entries on one trading day
    max_per_window     the most entries in one window instance (the window on the date it opened)
    retries_after_win  entries that repeat a kind of trade that already closed with a profit in the window instance
    outside_window     entries inside no window
    days               trading days with at least one entry

    params are the run's settings (the window inputs, when the script has them). root is accepted for a
    day-session market and does not change the halves: its night half simply holds no entries. bar_seconds
    is one bar of the chart: a fill stamped inside the bar after a window's end was signalled on its last bar
    and counts as inside (window_slot); without it a window ends where it says.
    """
    windows = declared_windows(params)
    declared = windows is not None
    if not declared:
        windows = [list(window) for window in INFERRED_WINDOWS]
    width = int(round((_number(bar_seconds) or 0.0) / 60.0))
    entries = []
    for trade in trades or []:
        if not isinstance(trade, dict):
            continue
        when = str(trade.get("entry_time") or "")
        minute, day = minute_of_day(when), trading_day(when)
        if minute is None or day is None:
            continue
        entries.append((when, day, window_slot(minute, windows, width), _number(trade.get("pnl")), str(trade.get("exit_time") or ""),
                        setup_of(trade.get("entry_signal"))))
    entries.sort(key=lambda entry: entry[0])
    per_day: Counter = Counter()
    per_window: Counter = Counter()
    earlier: dict = {}
    retries = outside = 0
    for when, day, slot, pnl, left, setup in entries:
        per_day[day] += 1
        if slot is None:
            outside += 1
            continue
        index, days_back = slot
        # One window instance is one key: the window on the date it opened, whatever side of 09:30 the entry is.
        key = (window_opened(when, days_back), index)
        per_window[key] += 1
        if _repeats_a_win(setup, when, earlier.setdefault(key, [])):
            retries += 1
        earlier[key].append((setup, pnl, left))
    return {
        "windows": windows,
        "declared": declared,
        "max_per_day": max(per_day.values(), default=0),
        "max_per_window": max(per_window.values(), default=0),
        "retries_after_win": retries,
        "outside_window": outside,
        "days": len(per_day),
    }


def window_text(windows) -> str:
    """The windows as 'HH:MM-HH:MM, HH:MM-HH:MM' New York, for sentences and tables."""
    parts = []
    for window in windows or []:
        try:
            start, end = int(window[0]) % MINUTES_A_DAY, int(window[1]) % MINUTES_A_DAY
        except (TypeError, ValueError, IndexError):
            continue
        parts.append(f"{start // 60:02d}:{start % 60:02d}-{end // 60:02d}:{end % 60:02d}")
    return ", ".join(parts)
