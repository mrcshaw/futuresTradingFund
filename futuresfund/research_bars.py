"""Research bars.

The Databento one-minute download is the chart when that root has one. It is
the front-month series for the whole file, 2021-10-04 through 2026-10-03.
A higher timeframe is folded from those minutes. A minute with no trade is
absent, and the bar is built from the minutes that did trade. A TradingView
export of that same timeframe replaces those bars, because that is the chart
the Strategy Tester ran on. After the download's last bar, the TradingView
alert candles carry the chart forward to the last closed bar.

Without that download, the TradingView export for the timeframe is used.
Outside it, bars are folded from 1-minute candles, and a bar is built only
when every minute of it is there. Yahoo is not used.

The quarantine (owner, 2026-12-17): research never sees a bar older than RESEARCH_DAYS before the newest
bar a chart holds. research_series is cut to that year; full_series is the one uncut read, for live trading,
the TradingView parity check, the chart page, the owner's full-data test (full_data_test) and the acceptance on the older years (older_years,
which judges a finished result and tells no researcher what it found), and nothing else.
"""

from __future__ import annotations

import threading
import time
from bisect import bisect_left, bisect_right
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from futuresfund.exchange_days import holiday

_WIDTH = {"1m": 60, "2m": 120, "3m": 180, "5m": 300, "15m": 900, "30m": 1800, "1h": 3600}
_NEW_YORK = ZoneInfo("America/New_York")
# A Databento series is folded once and kept until a download or an export changes.
# Every study used to fold five years of minutes again, several seconds of the desk's
# own thread each time, while six charts did the same.
_SERIES: dict[tuple, tuple] = {}
_BUILD = threading.Lock()
# The alert candles after the download are read again at most this often. A study loads its
# bars once at the start, so a refresh never changes the bars under a search that is running.
LIVE_REFRESH = 900
_LIVE_TAIL: dict[tuple, tuple] = {}
# A chart with no TradingView export of its own is built from a finer export where one covers it (owner,
# 2026-11-15: the 1-hour chart). The 15-minute exports carry ES, GC and NQ past the download's last day, so
# without them the 1-hour chart would end a month before the 15-minute one.
_FOLDED_FROM = {"1h": "15m"}
# This many minutes with the market open and no alert candle is a hole in the alert feed, not a quiet market.
# Research stops the alert candles at the first hole (research_series until_hole): a trade open across it
# would fill at the first price after it, past its stop and the session close. On 2026-11-04 a 23-hour hole
# gave YM trades about $8,600 and ES trades about $6,500 that could not have happened.
HOLE_MINUTES = 30
# Research never sees a bar older than this many days before the newest bar a chart holds (research_series).
# The older bars stay on disk and full_series is the one uncut read: live trading, the TradingView parity check,
# the chart page and the owner's full-data test. The cut is counted from the newest bar, not from today, so a
# stalled feed still gives a full year.
RESEARCH_DAYS = 365
# The day session the hole count looks at when a market has no DAY_SESSION of its own: 09:30 to 16:00 New York.
_DAY_SESSION_DEFAULT = (9 * 60 + 30, 16 * 60)


def _sources(root: str, timeframe: str) -> tuple:
    """The files a Databento series is built from, with their sizes and times."""
    from futuresfund.charts import chart_exports
    from futuresfund.historical_bars import cache_path, outright_files

    from futuresfund import yahoo_bars

    stamp = []
    exports = chart_exports(root)
    frames = (timeframe, _FOLDED_FROM.get(timeframe)) if timeframe in _FOLDED_FROM else (timeframe,)
    for path in (*outright_files(root), cache_path(root), yahoo_bars.path(root), *(item for frame in frames if frame for item in exports.get(frame, []))):
        try:
            info = path.stat()
        except OSError:
            continue
        stamp.append((str(path), info.st_mtime_ns, info.st_size))
    return tuple(stamp)


def research_series(root: str, timeframe: str, *, include_live: bool = True, until_hole: bool = False) -> list[dict]:
    """Bars for one chart as research sees them: full_series cut to the last RESEARCH_DAYS days.

    The cut is counted back from the newest bar the series holds, history and alert tail together, so a
    stalled feed still gives a full year and a chart shorter than a year is returned whole. Every research
    reader (the chart engines, the creation engine, the blends and studies, the library re-runs, the
    request.security lead) calls this; only the exempt callers named at full_series read the older bars.
    The cache keeps the whole series, so the two reads share it. Same keywords as full_series.
    """
    rows = full_series(root, timeframe, include_live=include_live, until_hole=until_hole)
    if not rows:
        return rows
    return rows[bisect_left(rows, _cut_of(rows), key=lambda row: int(row["t"])):]


def full_series(root: str, timeframe: str, *, include_live: bool = True, until_hole: bool = False) -> list[dict]:
    """Every bar for one chart, oldest first, as {t, o, h, l, c, v, source} with t in epoch seconds.

    This is the uncut read, from the first bar on disk. Only live trading (live_trading._downloaded),
    the TradingView parity check (tv_checks.check_export), the chart page (chart_view._research_history)
    and the owner's full-data test (full_data_test) call it; research calls research_series.
    include_live adds the alert candles after a TradingView export. A Strategy
    Tester comparison leaves them out, because those minutes are not the chart
    the backtest ran on. until_hole stops the alert candles at the first hole in the
    alert feed (HOLE_MINUTES), so no backtest trade fills across it; research asks for
    that, live trading does not. The bar dicts are shared between callers; the list is a copy.
    """
    width = _WIDTH.get(timeframe)
    if width is None:
        return []
    key = (str(root or "").upper(), timeframe)
    stamp = _sources(root, timeframe)
    kept = _SERIES.get(key)
    if kept is not None and kept[0] == stamp:
        return _with_live_tail(root, timeframe, width, kept[1], until_hole) if include_live else list(kept[1])
    with _BUILD:
        kept = _SERIES.get(key)
        if kept is not None and kept[0] == stamp:
            return _with_live_tail(root, timeframe, width, kept[1], until_hole) if include_live else list(kept[1])
        historical = _historical(root)
        if historical:
            rows = _databento_series(root, timeframe, width, historical)
            _SERIES[key] = (_sources(root, timeframe), rows)
            if rows:
                # A file changed, and Yahoo's fills the live tail too: read the tail again now, not at its next turn.
                _LIVE_TAIL.pop((*key, int(rows[-1]["t"]) + width), None)
            return _with_live_tail(root, timeframe, width, rows, until_hole) if include_live else list(rows)
    return _export_series(root, timeframe, width, include_live, until_hole)


def _with_live_tail(root: str, timeframe: str, width: int, rows: list[dict], until_hole: bool = False) -> list[dict]:
    """The download, then the TradingView alert candles that came in after its last bar.

    The download stops on the day it was taken. The alerts keep arriving each minute, so
    without them the 7-day stage tests the same old week until someone downloads again.
    Only minutes after the download's last bar are added, so no alert minute replaces a
    download or export bar. The bar still forming is left out. With until_hole the candles
    stop where the alert feed has its first hole; a gap between the download and the
    first alert candle is a hole too, and then no alert candle is added.
    """
    if not rows:
        return []
    after = int(rows[-1]["t"]) + width
    key = (str(root or "").upper(), timeframe, after)
    bucket = int(time.time() // LIVE_REFRESH)
    kept = _LIVE_TAIL.get(key)
    if kept is None or kept[0] != bucket:
        try:
            minutes = {epoch: row for epoch, row in _live(root).items() if epoch >= after}
        except (OSError, ValueError, TypeError, KeyError):
            minutes = {}
        now = time.time()
        tail = [
            {"t": epoch, "o": row[0], "h": row[1], "l": row[2], "c": row[3], "v": row[4], "source": "alert"}
            for epoch, row in sorted(_fold(minutes, width, partial=True, offset=_open_offset(root, width)).items())
            if epoch + width <= now
        ]
        # A Yahoo 5-minute bar stands in for the alert minutes a hole lost (yahoo_bars), so a filled hole is no hole.
        # The minutes Yahoo covers are counted from its own 5-minute bars, whatever the chart width: an hour bar the
        # alert feed built from its last twenty minutes keeps its place, and the forty minutes before them count as
        # covered when Yahoo has them, the way the 15-minute chart already sees them.
        tail = _with_yahoo(root, width, tail, after=after, before=now)
        covered = set(minutes) | _yahoo_minutes(root, after, now)
        kept = (bucket, tail, _hole_at(after, sorted(covered), root))
        _LIVE_TAIL[key] = kept
    tail = kept[1]
    if until_hole and kept[2] is not None:
        tail = [bar for bar in tail if int(bar["t"]) < kept[2]]
    return list(rows) + list(tail)


def _cut_of(rows: list[dict]) -> int:
    """The quarantine epoch of a series: RESEARCH_DAYS before its newest bar. Bars at or after it are research's."""
    return int(rows[-1]["t"]) - RESEARCH_DAYS * 86400


def quarantine_cut(root: str, timeframe: str, *, include_live: bool = True, until_hole: bool = False, rows: list[dict] | None = None) -> int | None:
    """The epoch where research's year starts on one chart: RESEARCH_DAYS before the chart's newest bar.

    Pass rows to measure a series already in hand (the same keywords as full_series otherwise). None when the
    chart has no bars.
    """
    if rows is None:
        rows = full_series(root, timeframe, include_live=include_live, until_hole=until_hole)
    if not rows:
        return None
    return _cut_of(rows)


def full_periods(root: str, timeframe: str, *, include_live: bool = True, until_hole: bool = False, rows: list[dict] | None = None) -> list[tuple[str, int, int]]:
    """The three quarantined periods the owner's full-data test runs, as (name, start_epoch, end_epoch), end excluded.

    With cut = the chart's newest bar less RESEARCH_DAYS: "the year before" is cut - 365 days to cut, "two years
    before" is cut - 730 days to cut - 365 days, and "the older years" run from the first bar on disk to cut - 730
    days (an empty span when the chart is younger than that). The actual dates are stored on the row the test
    writes, because they move with the newest bar. Pass rows to use a series already in hand. Empty without bars.
    """
    if rows is None:
        rows = full_series(root, timeframe, include_live=include_live, until_hole=until_hole)
    if not rows:
        return []
    cut = _cut_of(rows)
    year = 365 * 86400
    first = int(rows[0]["t"])
    return [
        ("the year before", cut - year, cut),
        ("two years before", cut - 2 * year, cut - year),
        ("the older years", min(first, cut - 2 * year), cut - 2 * year),
    ]


def _epoch_of(bar) -> int:
    """A bar's start as an epoch: a research row's t, an engine Bar's epoch, or the number itself."""
    if isinstance(bar, dict):
        return int(bar["t"])
    epoch = getattr(bar, "epoch", None)
    return int(bar if epoch is None else epoch)


def day_session_holes(bars, root: str | None = None) -> int:
    """How many weekday day sessions between the first and the last bar have no bar at all: the data holes.

    The day session is 09:30 to 16:00 New York, or a day-session market's own hours (contracts.DAY_SESSION).
    A weekday counts when its session starts inside the bars' span and no bar starts inside the session.
    It tells a closure from a hole without the holiday calendar (exchange_days): one missing
    weekday whose gap ends exactly at the session reopen (18:00, or the day-session open) is an exchange
    closure such as Christmas or Good Friday, not a hole; two or more missing weekdays in a row are a hole
    whatever ends them, because the exchange shuts for one weekday at a time. The NQ hole of 2026-10-23 to
    2026-11-10 was 13 such sessions. Bars may be research rows, engine bars or epochs, in any order.
    """
    epochs = sorted(_epoch_of(bar) for bar in bars or [])
    if len(epochs) < 2:
        return 0
    own = _day_session(root)
    session = own or _DAY_SESSION_DEFAULT
    reopen = own[0] if own else 18 * 60
    offsets: dict[int, int] = {}

    def local_seconds(epoch: int) -> int:
        # New York's offset from UTC changes only at the clock change, so one conversion an hour serves every bar.
        hour = epoch // 3600
        offset = offsets.get(hour)
        if offset is None:
            offset = int(datetime.fromtimestamp(hour * 3600, _NEW_YORK).utcoffset().total_seconds())
            offsets[hour] = offset
        return epoch + offset

    def session_start(day: int) -> int:
        # The epoch of the day session's open on this local day (days since 1970-01-01, New York).
        when = date(1970, 1, 1) + timedelta(days=day)
        return int(datetime(when.year, when.month, when.day, session[0] // 60, session[0] % 60, tzinfo=_NEW_YORK).timestamp())

    with_session_bar: set[int] = set()
    for epoch in epochs:
        local = local_seconds(epoch)
        if session[0] <= (local % 86400) // 60 < session[1]:
            with_session_bar.add(local // 86400)
    first, last = epochs[0], epochs[-1]
    missing = [
        day for day in range(local_seconds(first) // 86400, local_seconds(last) // 86400 + 1)
        # Unix day 0 was a Thursday, so Saturday and Sunday are 5 and 6 here.
        if (day + 3) % 7 < 5 and day not in with_session_bar and first <= session_start(day) <= last
    ]
    if not missing:
        return 0
    runs: list[list[int]] = []
    for day in missing:
        # Consecutive weekdays: the next day, or Monday after a missing Friday.
        if runs and day - runs[-1][-1] <= 3 and all((step + 3) % 7 >= 5 for step in range(runs[-1][-1] + 1, day)):
            runs[-1].append(day)
        else:
            runs.append([day])
    holes = 0
    for run in runs:
        if len(run) > 1:
            holes += len(run)
            continue
        index = bisect_right(epochs, session_start(run[0]))
        if index >= len(epochs) or (local_seconds(epochs[index]) % 86400) // 60 != reopen:
            holes += 1
    return holes


def _day_session(root: str | None) -> tuple[int, int] | None:
    from futuresfund.contracts import DAY_SESSION, product_root

    return DAY_SESSION.get(product_root(root or "")) if root else None


def _market_open(epoch: int, root: str | None = None) -> bool:
    """CME Globex hours in New York time: Sunday 18:00 to Friday 17:00, halted 17:00 to 18:00 each day.

    A day-session market (contracts.DAY_SESSION: live and feeder cattle) is open only in its session, Monday to Friday.
    """
    moment = datetime.fromtimestamp(epoch, _NEW_YORK)
    day, hour = moment.weekday(), moment.hour
    session = _day_session(root)
    if session is not None:
        minute = hour * 60 + moment.minute
        return day < 5 and session[0] <= minute < session[1]
    if day == 5 or (day == 6 and hour < 18) or (day == 4 and hour >= 17):
        return False
    return hour != 17


def candle_due(epoch: int, root: str | None = None) -> bool:
    """Is a missing candle at this time really missing? Not on a holiday, when the exchange is shut."""
    return _market_open(epoch, root) and not holiday(epoch)


def _is_hole(start: int, end: int, root: str | None = None) -> bool:
    """True when the market was open HOLE_MINUTES or more between start and end and no candle came in.

    A stretch that ends at the 18:00 session open is an exchange closure and not a hole: nothing fills while
    the exchange is shut, and the holiday calendar does not know the days it shuts for once.
    """
    limit = HOLE_MINUTES * 60
    if end - start < limit:
        return False
    reopen = datetime.fromtimestamp(end, _NEW_YORK)
    session = _day_session(root)
    if session is None and reopen.hour == 18 and reopen.minute == 0:
        return False
    # A day-session market's stretch that ends at its open is a closure too (an early close before a holiday).
    if session is not None and reopen.hour * 60 + reopen.minute == session[0]:
        return False
    missing = 0
    for minute in range(start - start % 60, end, 60):
        if candle_due(minute, root):
            missing += 60
            if missing >= limit:
                return True
    return False


def _hole_at(after: int, stamps: list[int], root: str | None = None) -> int | None:
    """Where the alert feed stopped before its first hole, as an epoch, or None when it has none.

    after is where the bars before the alert minutes end; stamps are the alert minutes, oldest first.
    """
    end = after
    for stamp in stamps:
        if _is_hole(end, stamp, root):
            return end
        end = stamp + 60
    return None


def _databento_series(root: str, timeframe: str, width: int, historical: dict[int, tuple]) -> list[dict]:
    folded = dict(historical) if width == 60 else _fold(historical, width, partial=True, offset=_open_offset(root, width))
    source = {epoch: "databento" for epoch in folded}
    # A TradingView export is the chart the Strategy Tester used. Where it
    # covers a bar, that price replaces the front-month series.
    for epoch, row in _export_or_folded(root, timeframe, width).items():
        folded[epoch] = row
        source[epoch] = "tradingview"
    rows = [
        {"t": epoch, "o": row[0], "h": row[1], "l": row[2], "c": row[3], "v": row[4], "source": source[epoch]}
        for epoch, row in sorted(folded.items())
    ]
    return _with_yahoo(root, width, rows, before=rows[-1]["t"] + width if rows else None)


def _yahoo_minutes(root: str, after: int, before: float) -> set[int]:
    """The minutes from `after` to `before` that Yahoo's stored 5-minute bars cover (yahoo_bars), for the hole check."""
    from futuresfund import yahoo_bars

    try:
        bars = yahoo_bars.stored(root)
    except Exception:  # noqa: BLE001 - a damaged fill file covers nothing
        return set()
    covered: set[int] = set()
    for epoch in bars:
        if after <= epoch < before:
            covered.update(range(int(epoch), int(epoch) + yahoo_bars.WIDTH, 60))
    return covered


def _with_yahoo(root: str, width: int, rows: list[dict], after: int | None = None, before: float | None = None) -> list[dict]:
    """The rows plus Yahoo's stored 5-minute bars (yahoo_bars) where the series has no bar and the market was open.

    The 5-minute, 15-minute and 1-hour charts are filled (the research charts; a 1- or 2-minute chart cannot be built
    from 5-minute bars). after and before bound the slots looked at (epochs at or after `after`, before `before`), so a
    download's own span is filled inside _databento_series and the stretch after it inside the live tail, and a Yahoo
    bar never sits beyond the newest bar the desk has. The desk's own bars always win.
    """
    if width not in (300, 900, 3600):
        return rows
    from futuresfund import yahoo_bars

    try:
        extra = yahoo_bars.folded(root, width, offset=_open_offset(root, width))
    except Exception:  # noqa: BLE001 - a damaged fill file leaves the series as it was
        return rows
    if not extra:
        return rows
    have = {int(row["t"]) for row in rows}
    added = [
        {"t": epoch, "o": row[0], "h": row[1], "l": row[2], "c": row[3], "v": row[4], "source": "yahoo"}
        for epoch, row in extra.items()
        if epoch not in have and (after is None or epoch >= after) and (before is None or epoch < before) and _market_open(epoch, root)
    ]
    if not added:
        return rows
    return sorted(list(rows) + added, key=lambda row: int(row["t"]))


def _export_series(root: str, timeframe: str, width: int, include_live: bool, until_hole: bool = False) -> list[dict]:
    """Without a Databento download: the TradingView exports, filled from 1-minute candles.

    With until_hole the alert minutes after the exports stop at the first hole in the alert feed.
    """
    minutes = _export(root, "1m", 60)
    exported = dict(_export_or_folded(root, timeframe, width)) if timeframe != "1m" else {}
    hole = None
    if include_live:
        live = _live(root)
        if until_hole:
            ends = [max(minutes) + 60] if minutes else []
            ends += [max(exported) + width] if exported else []
            if ends:
                covered = max(ends)
                hole = _hole_at(covered, sorted(epoch for epoch in live if epoch >= covered), root)
        for epoch, row in live.items():
            if hole is not None and epoch >= hole:
                continue
            minutes.setdefault(epoch, row)
    bars = exported
    source = {epoch: "tradingview" for epoch in bars}
    for epoch, row in _fold(minutes, width, offset=_open_offset(root, width)).items():
        if epoch in bars:
            continue
        bars[epoch] = row
        source[epoch] = "tradingview"
    rows = [
        {"t": epoch, "o": row[0], "h": row[1], "l": row[2], "c": row[3], "v": row[4], "source": source[epoch]}
        for epoch, row in sorted(bars.items())
    ]
    return _with_yahoo(root, width, rows, before=rows[-1]["t"] + width if rows else None)


def contract_series(symbol: str, timeframe: str) -> list[dict]:
    """Bars for one expiration, such as MNQZ6, oldest first, in the same shape as research_series."""
    from futuresfund.historical_bars import load_outright

    width = _WIDTH.get(timeframe)
    minutes = load_outright(symbol) if width else None
    if not minutes:
        return []
    from futuresfund.historical_bars import product_of

    folded = _fold(minutes, width, partial=True, offset=_open_offset(product_of(symbol), width))
    return [
        {"t": epoch, "o": row[0], "h": row[1], "l": row[2], "c": row[3], "v": row[4], "source": "databento"}
        for epoch, row in sorted(folded.items())
    ]


def _historical(root: str) -> dict[int, tuple] | None:
    from futuresfund.historical_bars import load_minutes

    return load_minutes(root)


def _export_or_folded(root: str, timeframe: str, width: int) -> dict[int, tuple]:
    """The timeframe's own exports, or else its finer export folded up (_FOLDED_FROM).

    A folded bar is kept only when every finer bar of it is in the export, so a bar the export starts or
    ends inside is left to the download.
    """
    own = _export(root, timeframe, width)
    finer = _FOLDED_FROM.get(timeframe)
    if own or not finer:
        return own
    step = _WIDTH[finer]
    rows = _export(root, finer, step)
    groups: dict[int, list[int]] = {}
    for epoch in rows:
        groups.setdefault(epoch - epoch % width, []).append(epoch)
    need = width // step
    found = {}
    for bucket, stamps in groups.items():
        if len(stamps) < need:
            continue
        stamps.sort()
        parts = [rows[stamp] for stamp in stamps]
        found[bucket] = (parts[0][0], max(part[1] for part in parts), min(part[2] for part in parts), parts[-1][3], sum(part[4] for part in parts))
    return found


def _export(root: str, timeframe: str, width: int) -> dict[int, tuple]:
    """Every TradingView export for that timeframe. A newer file wins where two cover the same bar.

    A file's last bar is left out when the file was saved before that bar closed.
    """
    from futuresfund.chart_feed import _epoch_ms
    from futuresfund.charts import chart_exports
    from futuresfund.csv_bars import parse_tradingview_csv

    found: dict[int, tuple] = {}
    for path in chart_exports(root).get(timeframe, []):
        try:
            rows = parse_tradingview_csv(path.read_text(encoding="utf-8-sig", errors="replace"))
        except (OSError, ValueError):
            continue
        bars = {}
        for row in rows:
            stamp = _epoch_ms(row.get("t"))
            if stamp is None:
                continue
            bars[stamp // 1000] = (float(row["o"]), float(row["h"]), float(row["l"]), float(row["c"]), float(row.get("v") or 0))
        if bars:
            last = max(bars)
            if path.stat().st_mtime < last + width:
                bars.pop(last)
        found.update(bars)
    return found


# A contract quoted at the same price as the chart's own can carry its live candles (owner, 2026-11-19: the silver
# alert is on SIL, micro silver, quoted per ounce like SI). The chart's own candles win any minute both have.
SAME_PRICE = {"SI": ("SIL",)}


def _live(root: str) -> dict[int, tuple]:
    """Ingestion's 1-minute alert candles: the archive, then the newest file over it."""
    from futuresfund.chart_feed import archived_bars, live_bars

    found = {}
    names = (*SAME_PRICE.get(str(root or "").upper(), ()), root)
    for row in [item for name in names for item in archived_bars(name) + live_bars(name)]:
        if row.get("timeframe") != "1m" or not row.get("epoch"):
            continue
        epoch = int(row["epoch"]) // 1000
        found[epoch] = (float(row["o"]), float(row["h"]), float(row["l"]), float(row["c"]), float(row.get("v") or 0))
    return found


def _open_offset(root: str | None, width: int) -> int:
    """Seconds a bar's start sits past the clock's even step: 0 on CME Globex hours. A day-session market's bars
    start at its open, as TradingView builds them, so the cattle hour bars run 9:30 to 10:30 New York, not 9:00."""
    session = _day_session(root)
    return (session[0] * 60) % width if session and width > 60 else 0


def _fold(minutes: dict[int, tuple], width: int, partial: bool = False, offset: int = 0) -> dict[int, tuple]:
    """Fold 1-minute bars into one timeframe.

    A TradingView bar with a missing minute is not built. The Databento file
    leaves out quiet minutes, so those bars are built from the minutes that traded.
    """
    if width == 60:
        return dict(minutes)
    groups: dict[int, list[int]] = {}
    for epoch in minutes:
        groups.setdefault(epoch - (epoch - offset) % width, []).append(epoch)
    need = width // 60
    found = {}
    for bucket, stamps in groups.items():
        if not partial and len(stamps) < need:
            continue
        if not stamps:
            continue
        stamps.sort()
        rows = [minutes[stamp] for stamp in stamps]
        found[bucket] = (
            rows[0][0],
            max(row[1] for row in rows),
            min(row[2] for row in rows),
            rows[-1][3],
            sum(row[4] for row in rows),
        )
    return found

