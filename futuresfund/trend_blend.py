"""Trend blends and the long vs short report (owner, 2026-11-19).

The Trend researcher's own workflow. It reads what research found and changes nothing in research, the weekly
blends or the evaluation blends.

1. Current reruns. Every strategy in the strategy library (the one-year list: research's year test let it in;
   owner, 2026-11-25: "the year long back test should be handled in a different workflow by a different agent to
   determine if it makes it to the strategy library to even be considered for the trend blend set"), and the
   owner's own sets, is rerun on
   the latest year of its chart, up to the last bar the desk has, and each trade keeps its side (long or short).
   A trade open across a hole in the alert feed is dropped: it would fill at the first price after the hole.
   A strategy is rerun again once its chart has newer bars, at most once a day. Kept in
   researchNotes/trend_trades.json.
2. Long vs short. For each strategy, and for the top weekly and evaluation blends at their sizes, the profit of
   the longs and of the shorts over the last 2, 4 and 8 weeks and over the year.
3. The trend. Each instrument's trend is read on the 1-hour chart or higher (trend.py). The owner picks the
   indicator, timeframe and length on the page, or leaves them on Best: the setting that would have helped the
   desk's own trades the most, in both halves of the year, had only the trades with the trend been taken.
4. Trend blends. Each strategy takes only the trades with its instrument's trend: shorts in a down trend, longs
   in an up trend, both while ranging. On a trending instrument it is rerun taking only that side
   (strategy.risk.allow_entry_in, owner 2026-11-21), so its trades are the ones the script takes that way, and the
   script the page hands out takes only that side too. Until that rerun is in, its both-way trades count with the
   other side left out. The owner can set an instrument's trend by hand (owner, 2026-11-19: "next
   week I plan on only shorting gold"), and then that side is taken over the whole year. Every blend of 1 to 4
   instruments, one strategy on each, at one micro each (a full-size chart counted on its micro), must make money
   over the last 8, the last 4 and the last 2 weeks (owner, 2026-11-19: a lot of money over 4 to 8 weeks, improving
   over the last 4 and great over the last 2). Week by week (owner, 2026-11-25: the shorts-only copies "backtested
   week by week for the last four weeks" that won a very high share of their trades): a blend must also make money,
   or at least lose none, in each of the last 4 weeks on its own, and blends are ranked by their profit over those
   4 weeks on the full-size charts times their win rate over them, squared, so a blend that wins 90% of its trades
   beats one that makes a little more winning 55%. The owner's own sets (researchNotes/owner_blends, run as written)
   are shown first, at one full-size contract each. Blends whose members all trade their trend's side come before Mixed ones. The table counts each member from when its instrument's current trend began, not the year. The Trend
   column says Short when every member now takes only shorts, Long when every member takes only longs, Mixed
   otherwise. Each profit is also shown at one full-size contract on each member's chart.

The scripts are not changed: the trend picks which of a script's own trades count.
"""

from __future__ import annotations

import heapq
import threading
import time
import traceback
from bisect import bisect_left
from datetime import date, timedelta
from itertools import combinations, product

from futuresfund import trend
from futuresfund import weekly_blend as wb

WINDOWS = (1, 2, 4, 8)              # weeks in the long vs short report
PATTERN = (8, 4, 2, 1)              # weeks a trend blend is shown over, with its win rate in each (owner, 2026-11-19)
RISING = (8, 4, 2)                  # weeks a trend blend must make money in; a weekly pace rising over them confirms the trend
# A trend blend should average one trade a session day (owner, 2026-11-27: "try to average one trade a day"). A
# blend under that pace has its score cut in proportion; at or over it, no cut.
TRADES_A_DAY = 1.0
SESSIONS_A_WEEK = 5
WEEK_BY_WEEK = 4                    # a trend blend loses money in none of the last 4 weeks, each week on its own (owner, 2026-11-25)
OVERRIDES = {"auto": None, "down": -1, "up": 1, "range": 0}   # the owner's trend for one instrument
# How a trend blend's strategies take their side (owner, 2026-11-28: trading with the trend is the default for the
# trend blends). "trend": each script carries the desk side switch set to With the trend (side_switch.py), so it takes
# longs while its instrument's trend reads up and shorts while it reads down, week by week, and switches by itself when
# the trend turns; it is measured and handed out that way. "current": the side of the trend now, in every week, as
# before. An instrument whose trend the owner set by hand, and the owner's own scripts, always take the side set.
SIDE_MODES = {
    "trend": "With the trend: each script switches sides as its instrument's trend turns",
    "current": "The trend's side now, in every week",
}
DEFAULT_SETTINGS = {"indicator": "best", "timeframe": "best", "length": None, "overrides": {}, "sides": "trend"}
MIN_MEMBERS = 1
MAX_MEMBERS = 4
POOL_PER_MARKET = 10                # the best strategies on each instrument that go into the blends, one of each title
MEMBER_CAP = 3                      # a strategy is in at most this many of the shown trend blends (owner, 2026-11-20)
MIN_RECENT_TRADES = 2
# "the trend blends needs to have at least 5 trades in the last 7 days. one trade in 7 days is not much of a strategy"
# (owner, 2026-11-29): a blend with fewer trades over its last week is not listed.
MIN_LAST_WEEK_TRADES = 5
# The screen keeps SCREEN_SPREAD times the blends it sizes, then sizes the best with no strategy in more than
# SCREEN_MEMBER_CAP of them (owner, 2026-11-20: more strategies in the blends).
SCREEN_SPREAD = 10
SCREEN_MEMBER_CAP = 20
SCREENED = 400
SHOWN = 15                          # the top trend blends by profit and win rate (owner, 2026-11-19: the top 15)
BLEND_SPLIT_ROWS = 20               # weekly and evaluation blends shown in the long vs short report, per table
FRESH_DAYS = 3                      # a chart whose last bar is more than this behind the newest is left out of trend blends
# A strategy is rerun once its run is 2 hours old and its chart has newer bars, so the tables follow the trading day
# (owner, 2026-12-02: a daily rerun left the weekly table 19 hours behind, showing 100% while the script was losing).
RERUN_AFTER_SECONDS = 2 * 3600
RETRY_SECONDS = 24 * 3600
RERUN_THREADS = 4
PARTIAL_EVERY = 25
REFRESH_SECONDS = 3600
BOOT_DELAY_SECONDS = 900
RESEARCHER = "Trend researcher"

GUIDELINES = [
    "Trade with the market: shorts while an instrument trends down, longs while it trends up, both while it ranges.",
    "Each strategy trades with the trend by default: its script carries the desk side switch set to With the trend, so it "
    "takes only longs while its instrument's trend reads up, only shorts while it reads down and both while it ranges, and "
    "switches by itself when the trend turns, with a label on the chart where the side changes. A signal against the trend "
    "only closes the open trade. The page can set every strategy to the trend's side now instead.",
    "The trend turns only once the new reading holds for 3 closed bars in a row, so a bar or two the other way does not flip it.",
    "The trend is read on the 1-hour chart or higher, from closed bars only, so a backtest never sees the future.",
    "Best means the indicator and timeframe that would have helped the desk's own trades most in both halves of the year.",
    "Make a lot of money over the last 8 and the last 4 weeks, more each week over the last 4, and the most over the last 2.",
    "Week by week: a blend loses money in none of the last 4 weeks, and it wins a very high share of its trades. The 4 weeks' "
    "profit times the win rate squared ranks the blends.",
    "A blend whose members all trade their trend's side (all shorts in a down market) comes before a mixed one.",
    "Trade often: a blend takes at least 5 trades in the last 7 days, and should average one trade a session day. Under that pace its score is cut in proportion.",
    "A weekly pace that rises from 8 weeks to 4 to 2 confirms the trend's direction; a pace that falls is a warning.",
    "The owner can set an instrument's trend by hand, such as gold down: then only its shorts are taken.",
    "A few weeks of one market is a short test: expect less going forward than the recent weeks show.",
    "Change input values only. Each script keeps its own exit; the trend only picks which of its trades count.",
    "A chart whose data stopped days ago is left out until its data is current again.",
    "Only strategies in the strategy library are blended, plus the owner's own sets. The year test is research's job: "
    "a strategy that lost heavily over the year did not fit, and it never reaches the library.",
]

_LOCK = threading.Lock()
_RUN_LOCK = threading.Lock()
_STATUS = {"running": False, "step": "", "done": 0, "total": 0, "current": "", "started": "", "finished": ""}
_SUPERVISED = {"on": False}
_BOARD = {"board": None}


# The strategy library's sources: research's year test put these there. A research note's best that never reached the
# library is not blended (owner, 2026-11-25).
LIBRARY_SOURCES = {"Strategy library", "One-year list"}


def in_library(candidate: dict) -> bool:
    return candidate.get("source") in LIBRARY_SOURCES or bool(candidate.get("owner_set"))


def trend_candidates() -> list[dict]:
    """The strategies the Trend researcher reruns and blends: the strategy library and the owner's own sets."""
    return [row for row in wb.candidates(with_sides=False) if in_library(row)]


def trades_path():
    return wb._notes() / "trend_trades.json"


def result_path():
    return wb._notes() / "trend_blends.json"


def settings_path():
    return wb._notes() / "trend_settings.json"


def load_trades() -> dict:
    return wb._read(trades_path(), {})


class _Saver:
    """The trade store held in memory while a rerun runs, written every PARTIAL_EVERY results and at the end.

    Reading and writing the whole store for each strategy held the desk's one Python core for about 13%
    of its time on 2026-11-22. Callers hold _LOCK. A desk stopped mid-rerun loses at most the unwritten
    results, and those strategies are simply rerun next time."""

    def __init__(self, store: dict) -> None:
        self.store = store
        self.unsaved = 0

    def changed(self) -> None:
        self.unsaved += 1
        if self.unsaved >= PARTIAL_EVERY:
            self.flush()

    def flush(self) -> None:
        if self.unsaved:
            wb._write(trades_path(), self.store)
            self.unsaved = 0


# --------------------------------------------------------------------------- settings

def settings() -> dict:
    saved = wb._read(settings_path(), {})
    return clean_settings({**DEFAULT_SETTINGS, **(saved if isinstance(saved, dict) else {})})


def clean_settings(raw: dict) -> dict:
    out = dict(DEFAULT_SETTINGS)
    indicator = str(raw.get("indicator") or "best")
    out["indicator"] = indicator if indicator in trend.INDICATORS else "best"
    timeframe = str(raw.get("timeframe") or "best")
    out["timeframe"] = timeframe if timeframe in trend.TIMEFRAMES else "best"
    try:
        length = int(raw.get("length")) if raw.get("length") not in (None, "") else None
    except (TypeError, ValueError):
        length = None
    out["length"] = length if length is None or 2 <= length <= 400 else None
    overrides = raw.get("overrides") if isinstance(raw.get("overrides"), dict) else {}
    out["overrides"] = {str(root).upper()[:6]: str(value) for root, value in overrides.items()
                        if str(value) in OVERRIDES and str(value) != "auto" and str(root).isalnum()}
    sides = str(raw.get("sides") or "trend")
    out["sides"] = sides if sides in SIDE_MODES else "trend"
    return out


def save_settings(raw: dict) -> dict:
    found = clean_settings(raw or {})
    with _LOCK:
        wb._write(settings_path(), found)
    return found


def resolve(chosen: dict, scores: list[dict]) -> dict:
    """The setting in use: the owner's picks, with Best filled in from the scores."""
    indicator, timeframe = chosen["indicator"], chosen["timeframe"]
    pool = [row for row in scores if (indicator == "best" or row["indicator"] == indicator)
            and (timeframe == "best" or row["timeframe"] == timeframe)]
    best = pool[0] if pool else None
    indicator = indicator if indicator != "best" else (best["indicator"] if best else "adx")
    timeframe = timeframe if timeframe != "best" else (best["timeframe"] if best else "4h")
    length = chosen["length"] or trend.INDICATORS[indicator]["length"]
    return {"indicator": indicator, "label": trend.INDICATORS[indicator]["label"], "timeframe": timeframe,
            "length": int(length), "auto": chosen["indicator"] == "best" or chosen["timeframe"] == "best"}


# --------------------------------------------------------------------------- current reruns

def _holes(run: list, width: int, root: str | None = None) -> list[tuple[int, int]]:
    """Stretches with the market open and no bar for HOLE_MINUTES or more: (start, end) epochs."""
    from futuresfund.research_bars import _is_hole

    out = []
    for prev, nxt in zip(run, run[1:]):
        start, end = int(prev.epoch) + width, int(nxt.epoch)
        if end - start > 0 and _is_hole(start, end, root):
            out.append((start, end))
    return out


def _spans_hole(entry_epoch: int, exit_epoch: int, holes: list[tuple[int, int]]) -> bool:
    i = bisect_left(holes, (entry_epoch, 0))
    for start, end in holes[max(0, i - 1): i + 2]:
        if start < exit_epoch and end > entry_epoch:
            return True
    return False


def rerun(candidate: dict, frames: dict | None = None, side: str | None = None, setting: dict | None = None,
          days: int | None = None, keep_days: int | None = None) -> dict:
    """Rerun one strategy on the latest year of its chart and keep every trade with its side.

    With a side, the script takes only that side through the desk side switch (weekly_blend.with_side), as the trend
    blends trade it. With side "trend", the switch is set to With the trend on this trend setting; a script the switch
    cannot take comes back with "refused" and its reason.
    """
    from futuresfund.side_switch import SwitchError

    from futuresfund.backtrader_engine import _chart_of
    from futuresfund.pinets_engine import run_pinets
    from futuresfund.research_bars import _WIDTH, research_series

    frames = {} if frames is None else frames
    root, timeframe = candidate["root"], candidate["timeframe"]
    entry = {"at": time.strftime("%Y-%m-%d %H:%M:%S"), "root": root, "timeframe": timeframe}
    if side:
        entry["side"] = side
    if side == "trend":
        entry["setting"] = setting_key(setting)
    try:
        pine = wb._script_for(candidate)
        if not pine:
            raise ValueError("script not found")
        key = (root, timeframe)
        if key not in frames:
            frames[key] = research_series(root, timeframe)
        bars = frames[key]
        if not bars:
            raise ValueError("no bars")
        chart = _chart_of(bars)
        run = chart.bars(chart.first(None))
        if run and days:
            # A short rerun: only the last `days` of bars, the earlier ones there as history for the recent weeks.
            first = int(run[-1].epoch) - int(days) * 86400
            run = [bar for bar in run if bar.epoch >= first]
        if not run:
            raise ValueError("no bars")
        try:
            text = wb.measure_text(candidate, pine, side, setting if side == "trend" else None)
        except SwitchError as refused:
            entry["refused"] = str(refused)[:300]
            return entry
        raw = run_pinets(text, run, timeframe, root)
        holes = _holes(run, _WIDTH.get(timeframe, 300), root)
        trades, dropped = [], 0
        for item in raw:
            kept = wb._per_contract(item, root)
            if not kept or not kept["in"] or not kept["out"]:
                continue
            kept["side"] = "long" if item.get("side") == "long" else "short"
            opened, closed = trend.epoch_of(kept["in"]), trend.epoch_of(kept["out"])
            if opened is not None and closed is not None and _spans_hole(opened, closed, holes):
                dropped += 1
                continue
            trades.append(kept)
        if keep_days:
            since = wb._stamp(int(run[-1].epoch) - int(keep_days) * 86400)
            trades = [t for t in trades if t["in"] >= since]
        entry.update({
            "trades": trades, "count": len(trades), "dropped": dropped,
            "net_profit": round(sum(t["pnl"] for t in trades), 2),
            "from": wb._stamp(int(run[0].epoch)), "through": wb._stamp(int(run[-1].epoch)),
            "through_epoch": int(run[-1].epoch),
        })
        # Last week as TradingView's Last 7 days shows it: the script started cold at the week's start.
        entry["week"] = wb.cold_week(text, run, timeframe, root, entry["through"])
    except Exception as error:  # one strategy's failure must not stop the rest
        entry["error"] = str(error)[:300]
    return entry


def _age(entry: dict) -> float:
    try:
        return time.time() - time.mktime(time.strptime(str(entry.get("at")), "%Y-%m-%d %H:%M:%S"))
    except (TypeError, ValueError):
        return float("inf")


def _latest(root: str, timeframe: str, frames: dict) -> int | None:
    from futuresfund.research_bars import research_series

    key = (root, timeframe)
    if key not in frames:
        try:
            frames[key] = research_series(root, timeframe)
        except Exception:
            frames[key] = []
    bars = frames[key]
    return int(float(bars[-1]["t"])) if bars else None


def stale(candidate: dict, entry, frames: dict) -> bool:
    if not isinstance(entry, dict):
        return True
    if entry.get("error"):
        return _age(entry) > RETRY_SECONDS
    # Bars filled in after this run was made (owner, 2026-12-11: the Dec 7-10 alert gap filled from Yahoo): rerun.
    from futuresfund.yahoo_fill import filled_at

    if filled_at(candidate["root"]) > time.time() - _age(entry):
        return True
    if _age(entry) < RERUN_AFTER_SECONDS:
        return False
    latest = _latest(candidate["root"], candidate["timeframe"], frames)
    return latest is not None and latest > int(entry.get("through_epoch") or 0) + 3600


def _order(candidate: dict) -> tuple:
    # The quicker charts first, so the tables fill in sooner.
    return ({"1h": 0, "15m": 1, "5m": 2}.get(candidate["timeframe"], 3), candidate["root"])


def rerun_stale(limit: int | None = None, threads: int = RERUN_THREADS) -> dict:
    from concurrent.futures import ThreadPoolExecutor

    pool = trend_candidates()
    known = load_trades()
    frames: dict = {}
    todo = sorted((row for row in pool if stale(row, known.get(row["key"]), frames)), key=_order)
    if limit:
        todo = todo[:limit]
    frames.clear()
    _STATUS.update({"step": "rerunning", "done": 0, "total": len(todo), "current": ""})
    local = threading.local()
    partial = threading.Lock()
    with _LOCK:
        saver = _Saver(load_trades())

    def one(row):
        own = getattr(local, "frames", None)
        if own is None:
            own = local.frames = {}
        _STATUS["current"] = f"{row['title']} {row['root']} {row['timeframe']}"
        entry = rerun(row, own)
        with _LOCK:
            saver.store[row["key"]] = entry
            saver.changed()
            _STATUS["done"] += 1
            done = _STATUS["done"]
        if done % PARTIAL_EVERY == 0 and partial.acquire(blocking=False):
            try:
                _save(compute(pool_rows=pool))
            except Exception:
                traceback.print_exc()
            finally:
                partial.release()

    try:
        with ThreadPoolExecutor(max_workers=max(1, int(threads)), thread_name_prefix="trend-rerun") as workers:
            list(workers.map(one, todo))
    finally:
        with _LOCK:
            saver.flush()
    _STATUS["current"] = ""
    return {"rerun": len(todo), "candidates": len(pool)}


# --------------------------------------------------------------------------- one side, as the trend blends trade it

SIDE_RUN = "trend_side"   # a store entry's rerun on its instrument's trend side only (owner, 2026-11-21)
# Why the desk side switch could not take this script (an entry it cannot guard), so it trades the trend's side now
# through TradingView's own rule instead of With the trend. The daily rerun replaces the entry, so it is checked again daily.
TREND_REFUSED = "trend_refused"


def side_of(state) -> str | None:
    return "short" if state == -1 else "long" if state == 1 else None


def sides_in_use(result: dict | None = None) -> dict[str, str]:
    """Each trending instrument's side, from the last trend blends: the owner's setting or the trend read then."""
    result = wb._read(result_path(), {}) if result is None else result
    out = {}
    for market in (result or {}).get("markets") or []:
        side = side_of(market.get("in_use"))
        if side and market.get("root"):
            out[str(market["root"])] = side
    return out


def trend_setting(result: dict | None = None) -> dict:
    """The trend setting the side runs use: the last trend blends' indicator, timeframe and length, held CONFIRM_BARS."""
    result = wb._read(result_path(), {}) if result is None else result
    used = (result or {}).get("used") or {}
    return {"indicator": used.get("indicator") or "adx", "timeframe": used.get("timeframe") or "4h",
            "length": int(used.get("length") or trend.INDICATORS[used.get("indicator") or "adx"]["length"]),
            "hold": trend.CONFIRM_BARS}


def setting_key(setting: dict | None) -> str:
    setting = setting or {}
    return f"{setting.get('indicator')}|{setting.get('timeframe')}|{setting.get('length')}|{setting.get('hold')}"


def wanted_side(candidate: dict, mode: str, sides: dict, overrides: dict) -> str | None:
    """The run a strategy needs in the trend blends: "trend" (the switch set to With the trend), "short" or "long"
    (one side), or None (its both-way run). The owner's hand-set trend and the owner's own scripts take the side set."""
    root = candidate["root"]
    manual = (overrides or {}).get(root)
    if manual:
        return side_of(OVERRIDES.get(manual))
    if mode == "trend" and not candidate.get("as_written"):
        return "trend"
    return sides.get(root)


def side_run(entry, side: str | None, within: int = 0, setting: dict | None = None) -> dict | None:
    """The entry's one-side rerun when it is for this side and runs at least as far as the entry, else None.

    The side rerun comes after the daily rerun, so it usually has a few newer bars. Until 2026-11-25 only a run on
    exactly the same bars counted: nearly every side run was thrown away and redone each hour, and the blends kept
    the both-way trades with the other side left out, which is not the script the owner trades. With `within`
    seconds, a run on bars up to that much older still counts: the blends use that while the side reruns catch up
    after the daily rerun."""
    if not side or not isinstance(entry, dict):
        return None
    own = entry.get(SIDE_RUN)
    if not isinstance(own, dict) or own.get("side") != side or own.get("error") or not isinstance(own.get("trades"), list):
        return None
    if side == "trend" and own.get("setting") != setting_key(setting):
        return None
    behind = int(entry.get("through_epoch") or 0) - int(own.get("through_epoch") or 0)
    if behind > within:
        return None
    return own


def _needs_side_run(entry: dict, side: str, setting: dict | None) -> bool:
    """True unless the entry has this side run on its bars."""
    return side_run(entry, side, setting=setting) is None


def rerun_sides(limit: int | None = None, threads: int = RERUN_THREADS, sides: dict | None = None) -> dict:
    """Rerun each strategy on a trending instrument with only its trend's side, so the trend blends count the trades
    the script takes that way, not its both-way trades with the other side left out (owner, 2026-11-21: in a down
    trend the strategy takes only shorts). Run again when the trend turns or the strategy has newer bars."""
    from concurrent.futures import ThreadPoolExecutor

    sides = sides_in_use() if sides is None else sides
    chosen = settings()
    setting = trend_setting()
    pool = trend_candidates()
    known = load_trades()
    todo = []
    for row in pool:
        side = wanted_side(row, chosen["sides"], sides, chosen.get("overrides") or {})
        entry = known.get(row["key"])
        if not isinstance(entry, dict) or entry.get("error") or not entry.get("trades"):
            continue
        if side == "trend" and entry.get(TREND_REFUSED):
            side = sides.get(row["root"])   # the switch cannot take it: the trend's side now, through TradingView's rule
        if not side:
            continue
        if _needs_side_run(entry, side, setting):
            todo.append((row, side))
    todo.sort(key=lambda pair: _order(pair[0]))
    if limit:
        todo = todo[:limit]
    _STATUS.update({"step": "rerunning on the trend side", "done": 0, "total": len(todo), "current": ""})
    local = threading.local()
    with _LOCK:
        saver = _Saver(load_trades())

    def one(pair):
        row, side = pair
        own = getattr(local, "frames", None)
        if own is None:
            own = local.frames = {}
        _STATUS["current"] = f"{row['title']} {row['root']} {row['timeframe']} " + ("with the trend" if side == "trend" else f"{side}s only")
        found = rerun(row, own, side, setting if side == "trend" else None)
        with _LOCK:
            entry = saver.store.get(row["key"])
            if isinstance(entry, dict):
                if found.get("refused"):
                    entry[TREND_REFUSED] = found["refused"]
                else:
                    entry[SIDE_RUN] = found
                saver.changed()
            _STATUS["done"] += 1

    try:
        with ThreadPoolExecutor(max_workers=max(1, int(threads)), thread_name_prefix="trend-side") as workers:
            list(workers.map(one, todo))
    finally:
        with _LOCK:
            saver.flush()
    _STATUS["current"] = ""
    return {"rerun": len(todo), "candidates": len(pool)}


# --------------------------------------------------------------------------- shorts only and longs only, recent weeks

# Each strategy's shorts-only and longs-only runs on its latest bars, for the weekly blends (owner, 2026-11-29: the
# weekly blends pick the version that won the most last week). A one-side copy is not the both-way run with one side
# left out: it also never takes the script's own reversal entries the other way, so it is rerun. Only the recent
# weeks are read, so the run is short: the last SIDE_RUN_DAYS of bars, the first 90 days of them there as history
# (that reproduced a year-long run's last week exactly), and the trades of the last SIDE_KEEP_DAYS are kept.
SIDE_RUNS = "side_runs"
SIDE_RUN_DAYS = 28 + 90
SIDE_KEEP_DAYS = 35


def rerun_recent_sides(limit: int | None = None, threads: int = RERUN_THREADS) -> dict:
    """Rerun shorts only and longs only for every strategy whose latest rerun is newer than its one-side runs."""
    from concurrent.futures import ThreadPoolExecutor

    pool = [row for row in trend_candidates() if not row.get("as_written")]
    known = load_trades()
    todo = []
    for row in pool:
        entry = known.get(row["key"])
        if not isinstance(entry, dict) or entry.get("error") or not entry.get("trades"):
            continue
        runs = entry.get(SIDE_RUNS) if isinstance(entry.get(SIDE_RUNS), dict) else {}
        for side in ("short", "long"):
            own = runs.get(side)
            if not isinstance(own, dict) or int(own.get("through_epoch") or 0) < int(entry.get("through_epoch") or 0):
                todo.append((row, side))
    todo.sort(key=lambda pair: _order(pair[0]))
    if limit:
        todo = todo[:limit]
    _STATUS.update({"step": "rerunning shorts only and longs only", "done": 0, "total": len(todo), "current": ""})
    local = threading.local()
    with _LOCK:
        saver = _Saver(load_trades())

    def one(pair):
        row, side = pair
        own = getattr(local, "frames", None)
        if own is None:
            own = local.frames = {}
        _STATUS["current"] = f"{row['title']} {row['root']} {row['timeframe']} {side}s only"
        found = rerun(row, own, side, None, days=SIDE_RUN_DAYS, keep_days=SIDE_KEEP_DAYS)
        with _LOCK:
            entry = saver.store.get(row["key"])
            if isinstance(entry, dict):
                # A run that failed is kept too, so it is tried again only when the strategy has newer bars.
                found.setdefault("through_epoch", int(entry.get("through_epoch") or 0))
                entry.setdefault(SIDE_RUNS, {})[side] = found
                saver.changed()
            _STATUS["done"] += 1

    try:
        with ThreadPoolExecutor(max_workers=max(1, int(threads)), thread_name_prefix="trend-recent-side") as workers:
            list(workers.map(one, todo))
    finally:
        with _LOCK:
            saver.flush()
    _STATUS["current"] = ""
    return {"rerun": len(todo), "candidates": len(pool)}


# --------------------------------------------------------------------------- long vs short

def _end_day(entry: dict) -> date:
    return wb.session_day(entry["through"])


def split(trades: list[dict], end: date) -> dict:
    """{"2": {"long": [profit, trades], "short": [...]}, "4": ..., "8": ..., "year": ...} up to the end day."""
    out = {}
    for weeks in (*WINDOWS, "year"):
        start = end - timedelta(days=365 if weeks == "year" else 7 * weeks)
        sides = {"long": [0.0, 0], "short": [0.0, 0]}
        for t in trades:
            day = wb.session_day(t["out"])
            if start < day <= end and t.get("side") in sides:
                sides[t["side"]][0] += float(t["pnl"])
                sides[t["side"]][1] += 1
        out[str(weeks)] = {side: [round(v[0], 2), v[1]] for side, v in sides.items()}
    return out


def lately(windows: dict) -> str:
    """Which side carried the last 4 weeks, in words."""
    four = windows.get("4") or {}
    long_p, short_p = (four.get("long") or [0, 0])[0], (four.get("short") or [0, 0])[0]
    if not (four.get("long") or [0, 0])[1] and not (four.get("short") or [0, 0])[1]:
        return "No trades"
    if short_p > 0 >= long_p:
        return "Shorts carry it"
    if long_p > 0 >= short_p:
        return "Longs carry it"
    if long_p > 0 and short_p > 0:
        return "Both made money"
    return "Both lost"


def _size_base(candidate: dict, size_text: str) -> tuple[str, int] | None:
    from futuresfund.micro_account import MICRO_OF

    parts = str(size_text or "").split()
    if len(parts) != 2:
        return None
    try:
        count = int(parts[0])
    except ValueError:
        return None
    symbol, root = parts[1].upper(), candidate["root"]
    if symbol == MICRO_OF.get(root):
        return "micro", count
    if symbol == root:
        return ("full" if root in MICRO_OF else "own"), count
    return None


def blend_splits(store: dict, by_key: dict, fee: float) -> list[dict]:
    """The top weekly and evaluation blends at their sizes, longs against shorts, from the current reruns."""
    from futuresfund import eval_blend

    tables = []
    try:
        weekly = wb.view()
        for account, rows in (weekly.get("accounts") or {}).items():
            tables.append((f"Weekly blends, {account} account", rows))
    except Exception:
        traceback.print_exc()
    try:
        evals = eval_blend.view()
        for trail, rows in (evals.get("trails") or {}).items():
            tables.append((f"Evaluation blends, ${int(float(trail)):,} trail", rows))
    except Exception:
        traceback.print_exc()
    out = []
    for source, rows in tables:
        for number, row in enumerate(rows[:BLEND_SPLIT_ROWS], start=1):
            members, sized, missing, ends = [], [], [], []
            for member in row.get("members") or []:
                cand, entry = by_key.get(member.get("key")), store.get(member.get("key"))
                base = _size_base(cand, member.get("size")) if cand else None
                if not cand or not isinstance(entry, dict) or not entry.get("trades") or base is None:
                    missing.append(member.get("title") or "?")
                    continue
                trades = wb.bases(cand, entry["trades"], fee)[base[0]]
                sized.extend({**t, "pnl": float(t["pnl"]) * base[1]} for t in trades)
                ends.append(_end_day(entry))
                members.append(member)
            if not members:
                continue
            out.append({"source": source, "rank": number, "key": row.get("key"), "names": wb._names(row),
                        "members": row.get("members"), "missing": missing,
                        "through": max(ends).isoformat(), "windows": split(sized, max(ends))})
    return out


# --------------------------------------------------------------------------- trend blends

def _daily(trades: list[dict]) -> dict[date, float]:
    found: dict[date, float] = {}
    for t in trades:
        day = wb.session_day(t["out"])
        found[day] = found.get(day, 0.0) + float(t["pnl"])
    return found


def _curve(days: list[date], by_day: dict[date, float]) -> dict:
    profit = peak = drawdown = 0.0
    worst = 0.0
    up = traded = 0
    for day in days:
        value = by_day.get(day)
        if value is None:
            continue
        traded += 1
        up += value > 0
        worst = min(worst, value)
        profit += value
        peak = max(peak, profit)
        drawdown = max(drawdown, peak - profit)
    return {"profit": round(profit, 2), "drawdown": round(drawdown, 2), "worst_day": round(worst, 2),
            "days_traded": traded, "days_up": up}


def _type(sides: set, state) -> str:
    """What a member takes now: its own sides that the trend allows."""
    allowed = {side for side in sides if trend.allowed(state, side)}
    if allowed == {"short"}:
        return "Short"
    if allowed == {"long"}:
        return "Long"
    return "Both" if allowed else "None"


def blend_trend(types: list[str]) -> str:
    if types and all(t == "Short" for t in types):
        return "Short"
    if types and all(t == "Long" for t in types):
        return "Long"
    return "Mixed"


def _reader(root: str, found_by_root: dict, overrides: dict):
    """The side an instrument's strategies take in the trend blends: the owner's setting when he set one, else the
    indicator's reading now, for every trade in every window (owner, 2026-11-19: when the trend is short the
    strategies take no longs at all)."""
    manual = OVERRIDES.get((overrides or {}).get(root, "auto"))
    if manual is not None:
        return lambda _epoch: manual
    found = found_by_root.get(root)
    state = trend.current(found)["state"] if found else None
    return lambda _epoch: state


def _with_trend(trades: list[dict], read) -> list[dict]:
    return [t for t in trades if trend.allowed(read(trend.epoch_of(t["in"])), t["side"])]


def pattern(trades: list[dict], end: date) -> dict[int, float]:
    """Profit over the last 8, 4 and 2 weeks to the end day."""
    out = {weeks: 0.0 for weeks in PATTERN}
    for t in trades:
        day = wb.session_day(t["out"])
        for weeks in PATTERN:
            if end - timedelta(days=7 * weeks) < day <= end:
                out[weeks] += float(t["pnl"])
    return {weeks: round(value, 2) for weeks, value in out.items()}


def improving(found: dict[int, float]) -> bool:
    """Money over 8, 4 and 2 weeks and a weekly pace that rises from 8 weeks to 4 to 2."""
    if any(found[weeks] <= 0 for weeks in RISING):
        return False
    return found[2] / 2 >= found[4] / 4 >= found[8] / 8


def wins(trades: list[dict], end: date) -> dict[int, list[int]]:
    """[winning trades, trades] over the last 8, 4, 2 and 1 weeks to the end day."""
    out = {weeks: [0, 0] for weeks in PATTERN}
    for t in trades:
        day = wb.session_day(t["out"])
        for weeks in PATTERN:
            if end - timedelta(days=7 * weeks) < day <= end:
                out[weeks][1] += 1
                out[weeks][0] += float(t["pnl"]) > 0
    return out


def weekly(trades: list[dict], end: date, weeks: int = WEEK_BY_WEEK) -> list[dict]:
    """Each of the last `weeks` weeks on its own, the newest first: its profit, winning trades and trades."""
    out = [{"week": n + 1, "profit": 0.0, "won": 0, "trades": 0} for n in range(weeks)]
    for t in trades:
        n = (end - wb.session_day(t["out"])).days // 7
        if 0 <= n < weeks:
            out[n]["profit"] += float(t["pnl"])
            out[n]["trades"] += 1
            out[n]["won"] += float(t["pnl"]) > 0
    for row in out:
        row["profit"] = round(row["profit"], 2)
    return out


def no_losing_week(found: list[dict]) -> bool:
    """Money over the weeks together and no week below zero on its own (a week with no trade loses nothing)."""
    return sum(row["profit"] for row in found) > 0 and all(row["profit"] >= 0 for row in found)


def week_score(profit: float, rate: float | None, trades: int | None = None) -> float:
    """The weeks' profit times the win rate squared (owner, 2026-11-25: a very high share of the trades won), cut in
    proportion when the blend averages under one trade a session day (owner, 2026-11-27)."""
    share = (rate or 0.0) / 100.0
    pace = 1.0 if trades is None else min(1.0, trades / (TRADES_A_DAY * SESSIONS_A_WEEK * WEEK_BY_WEEK))
    return profit * share * share * pace


def drawdowns(trades: list[dict], end: date) -> dict[int, float]:
    """The largest drop from a high, on closed days, inside each of the last 8, 4, 2 and 1 weeks (owner, 2026-11-19)."""
    daily = _daily(trades)
    out = {}
    for weeks in PATTERN:
        start = end - timedelta(days=7 * weeks)
        days = sorted(day for day in daily if start < day <= end)
        out[weeks] = _curve(days, daily)["drawdown"]
    return out


def win_rate(found: dict[int, list[int]], weeks: int) -> float | None:
    won, count = found[weeks]
    return round(100.0 * won / count, 1) if count else None


def rank_score(profit: dict[int, float], won: dict[int, list[int]]) -> float:
    """Profit and win rate together: the weighted profit times the share of trades won over the 8 weeks."""
    rate = win_rate(won, 8) or 0.0
    return weighted(profit) * rate / 100.0


def weighted(found: dict[int, float]) -> float:
    """The last 2 weeks count three times, weeks 3 and 4 twice, weeks 5 to 8 once."""
    return found[8] + found[4] + found[2]


def _screen(pool: list[dict], recent_days: list[date], end: date) -> tuple[list, int]:
    """Every blend of 1 to 4 instruments, one strategy on each, that made money over 8, 4 and 2 weeks."""
    import numpy as np

    width = len(recent_days)
    if not pool or not width:
        return [], 0
    index = {d: i for i, d in enumerate(recent_days)}
    four = np.array([d > end - timedelta(days=7 * WEEK_BY_WEEK) for d in recent_days])
    two = np.array([d > end - timedelta(days=14) for d in recent_days])
    each_week = [np.array([0 <= (end - d).days // 7 == n for d in recent_days]) for n in range(WEEK_BY_WEEK)]
    values = np.zeros((len(pool), width))
    won = np.zeros((len(pool), width))
    counts = np.zeros((len(pool), width))
    for row, item in enumerate(pool):
        for day, pnl in item.get("full_daily", item["daily"]).items():
            if day in index:
                values[row, index[day]] += pnl
        for t in item["recent"]:
            day = wb.session_day(t["out"])
            if day in index:
                counts[row, index[day]] += 1
                won[row, index[day]] += float(t["pnl"]) > 0
    groups: dict[str, list[int]] = {}
    for row, item in enumerate(pool):
        groups.setdefault(item["candidate"]["market"], []).append(row)
    markets = sorted(groups)
    top: list = []
    tried = 0
    for size in range(MIN_MEMBERS, MAX_MEMBERS + 1):
        for chosen in combinations(markets, size):
            widest = max(chosen, key=lambda m: len(groups[m]))
            head = [m for m in chosen if m != widest]
            tail = groups[widest]
            tail_values = values[tail]
            tail_won, tail_counts = won[tail][:, four].sum(axis=1), counts[tail][:, four].sum(axis=1)
            for heads in product(*(groups[m] for m in head)):
                heads = list(heads)
                total = values[heads].sum(axis=0) + tail_values if heads else tail_values
                trades = counts[heads][:, four].sum() + tail_counts if heads else tail_counts
                winners = won[heads][:, four].sum() + tail_won if heads else tail_won
                tried += len(tail)
                p8 = total.sum(axis=1)
                p4 = total[:, four].sum(axis=1)
                p2 = total[:, two].sum(axis=1)
                cum = np.cumsum(total, axis=1)
                drop = np.max(np.maximum.accumulate(np.maximum(cum, 0.0), axis=1) - cum, axis=1)
                # Profit worth the exposure (owner, 2026-11-19): the 4 weeks' profit times their win rate squared
                # (owner, 2026-11-25), over the drawdown it took.
                rate = winners / np.maximum(trades, 1)
                pace = np.minimum(1.0, trades / (TRADES_A_DAY * SESSIONS_A_WEEK * WEEK_BY_WEEK))
                score = p4 * rate * rate * pace / np.maximum(drop, 100.0)
                steady = np.all([total[:, week].sum(axis=1) >= 0 for week in each_week], axis=0)
                for j in np.nonzero((p8 > 0) & (p4 > 0) & (p2 > 0) & steady)[0]:
                    item = (float(score[j]), tuple(sorted(heads + [tail[int(j)]])))
                    if len(top) < SCREENED * SCREEN_SPREAD:
                        heapq.heappush(top, item)
                    elif item > top[0]:
                        heapq.heapreplace(top, item)
    return wb.spread(top, SCREENED, SCREEN_MEMBER_CAP), tried


def _pace(rows: list[dict]) -> dict:
    """The average strategy's weekly pace, shorts and longs, over 8, 4 and 2 weeks."""
    out = {}
    for side in ("short", "long"):
        out[side] = {str(weeks): round(sum(r["windows"][str(weeks)][side][0] for r in rows) / len(rows) / weeks, 2) if rows else None
                     for weeks in PATTERN}
    return out


def confirms(state, pace: dict) -> str:
    """Whether the strategies' own trades agree with the trend: that side making more each week lately."""
    def rising(side):
        found = pace.get(side) or {}
        values = [found.get(str(weeks)) for weeks in RISING]
        return all(v is not None and v > 0 for v in values) and values[2] >= values[1] >= values[0]

    if state == -1:
        return "Shorts confirm it" if rising("short") else "Shorts do not confirm it yet"
    if state == 1:
        return "Longs confirm it" if rising("long") else "Longs do not confirm it yet"
    if rising("short") and not rising("long"):
        return "Shorts are rising"
    if rising("long") and not rising("short"):
        return "Longs are rising"
    return "Neither side is rising"


def compute(store: dict | None = None, pool_rows: list[dict] | None = None, limits: dict | None = None,
            chosen: dict | None = None, hourly_by_root: dict | None = None) -> dict:
    store = load_trades() if store is None else store
    pool_rows = wb.distinct(trend_candidates() if pool_rows is None else pool_rows, store)
    chosen = settings() if chosen is None else clean_settings(chosen)
    fee = wb._micro_fee(limits)
    by_key = {row["key"]: row for row in pool_rows}
    measured = []
    for cand in pool_rows:
        entry = store.get(cand["key"])
        if isinstance(entry, dict) and not entry.get("error") and entry.get("trades"):
            shown = wb.tv_week(entry)   # last week as TradingView's Last 7 days shows it
            measured.append((cand, shown, unit_trades(cand, shown, fee)))
    roots = sorted({cand["root"] for cand, _e, _u in measured})
    if hourly_by_root is None:
        hourly_by_root = {}
        for root in roots:
            try:
                hourly_by_root[root] = trend.hourly(root)
            except Exception:
                traceback.print_exc()
                hourly_by_root[root] = []

    # Which indicator suits this desk: scored on every strategy's year at one micro.
    trades_by_root: dict[str, list[dict]] = {}
    for cand, _entry, unit in measured:
        trades_by_root.setdefault(cand["root"], []).extend(unit)
    scores = trend.score(trades_by_root, hourly_by_root)
    used = resolve(chosen, scores)
    if chosen["length"] and chosen["length"] != trend.INDICATORS[used["indicator"]]["length"]:
        own = trend.score(trades_by_root, hourly_by_root, [(used["indicator"], used["timeframe"], chosen["length"])])
        used["score"] = own[0] if own else None
    else:
        used["score"] = next((row for row in scores if row["indicator"] == used["indicator"]
                              and row["timeframe"] == used["timeframe"]), None)

    found_by_root = {root: trend.series(root, used["timeframe"], used["indicator"], used["length"], bars)
                     for root, bars in hourly_by_root.items() if bars}
    now_by_root = {root: trend.current(found) for root, found in found_by_root.items()}

    # Long vs short for every strategy.
    newest = max((int(entry.get("through_epoch") or 0) for _c, entry, _u in measured), default=0)
    strategies = []
    for cand, entry, unit in measured:
        windows = split(unit, _end_day(entry))
        strategies.append({"key": cand["key"], "title": cand["title"], "root": cand["root"], "timeframe": cand["timeframe"],
                           "market": cand["market"], "source": cand["source"], "through": entry.get("through"),
                           "trades": len(unit), "dropped": entry.get("dropped", 0), "windows": windows,
                           "lately": lately(windows)})
    strategies.sort(key=lambda r: -(r["windows"]["4"]["short"][0] + r["windows"]["4"]["long"][0]))

    # The trend blends.
    newest_day = trend._session_day(newest) if newest else None
    overrides = chosen.get("overrides") or {}
    readers = {root: _reader(root, found_by_root, overrides) for root in roots}

    def state_in_use(root):
        manual = overrides.get(root)
        return OVERRIDES.get(manual) if manual else (now_by_root.get(root) or {}).get("state")

    # With the trend (owner, 2026-11-28): the trend run is the script switching sides by itself, so its trades count as
    # it took them. Until that run is in, each both-way trade counts when the trend at its entry allowed it.
    mode = chosen.get("sides") or "trend"
    setting = {"indicator": used["indicator"], "timeframe": used["timeframe"], "length": int(used["length"]),
               "hold": trend.CONFIRM_BARS}

    def timed_reader(root):
        found = found_by_root.get(root)
        return (lambda epoch: trend.state_at(found, epoch) if epoch is not None else None) if found else (lambda _epoch: None)
    pool, stale_roots = [], set()
    recent_from = newest_day - timedelta(days=7 * PATTERN[0]) if newest_day else None

    def make_item(cand, entry, unit) -> dict:
        read = readers[cand["root"]]
        # On a trending instrument, the script as it trades with only the trend's side, once that rerun is in
        # (owner, 2026-11-21). Until then, its both-way trades with the other side left out. With the trend
        # (owner, 2026-11-28), the script's own switch picks the side week by week.
        now_side = side_of(state_in_use(cand["root"]))
        side = wanted_side(cand, mode, {cand["root"]: now_side} if now_side else {}, overrides)
        if side == "trend" and entry.get(TREND_REFUSED):
            # The switch could not guard this script's entries: it counts, and is handed out, on the trend's side now
            # (TradingView's own one-side rule), as before.
            side = now_side
        own = side_run(entry, side, within=FRESH_DAYS * 86400, setting=setting if side == "trend" else None)
        source, source_unit = entry, unit
        if own:
            own = wb.tv_week(own)
            source = {**entry, "trades": own["trades"], "week_from": own.get("week_from")}
            source_unit = unit_trades(cand, source, fee)
        if side == "trend":
            timed = timed_reader(cand["root"])
            gate = (lambda trades: trades) if own else (lambda trades: _with_trend(trades, timed))
        else:
            gate = lambda trades: _with_trend(trades, read)  # noqa: E731
        gated = gate(source_unit)
        recent = [t for t in gated if wb.session_day(t["out"]) > recent_from]
        found = pattern(recent, newest_day)
        full = _full_size(cand, source, source_unit, fee)
        full_gated = gate(full) if full else gated
        full_recent = [t for t in full_gated if wb.session_day(t["out"]) > recent_from]
        return {"candidate": cand, "entry": entry, "gated": gated, "recent": recent, "full_recent": full_recent,
                "full_gated": full_gated, "has_full": bool(full),
                "daily": _daily(recent), "full_daily": _daily(full_recent), "pattern": found, "rising": improving(found),
                "score": rank_score(found, wins(recent, newest_day)), "sides": {t["side"] for t in unit},
                "side_run": side if own else None, "copy_side": side or "",
                "passes": not any(found[weeks] <= 0 for weeks in RISING) and len(recent) >= MIN_RECENT_TRADES}

    if newest_day:
        for cand, entry, unit in measured:
            if int(entry.get("through_epoch") or 0) < newest - FRESH_DAYS * 86400:
                stale_roots.add(cand["root"])
                continue
            item = make_item(cand, entry, unit)
            if item["passes"]:
                pool.append(item)
        by_market: dict[str, list] = {}
        for item in pool:
            by_market.setdefault(item["candidate"]["market"], []).append(item)
        # The best of each strategy on an instrument, so ten versions of one script do not fill its places.
        # Two scripts that take exactly the same trend-side trades are one strategy: the first listed is kept, so the
        # owner's own copy wins over the desk's export it came from (2026-11-25: the same blend was shown twice).
        pool = []
        for items in by_market.values():
            titles, marks = set(), set()
            for item in sorted(items, key=lambda i: -i["score"]):
                title = item["candidate"]["title"]
                mark = (item["candidate"]["timeframe"],
                        tuple((t["in"], t["out"], round(float(t["pnl"]), 2)) for t in item["recent"]))
                if title in titles or mark in marks:
                    continue
                titles.add(title)
                marks.add(mark)
                pool.append(item)
                if len(titles) >= POOL_PER_MARKET:
                    break
    recent_days = sorted({d for item in pool for d in (*item["daily"], *item.get("full_daily", {}))})
    top, tried = _screen(pool, recent_days, newest_day) if newest_day else ([], 0)
    def build(items: list[dict], picks: list[str]) -> dict:
        chosen = [(item["full_recent"], item["full_gated"]) if pick == "full" else (item["recent"], item["gated"])
                  for item, pick in zip(items, picks)]
        recent = [t for lot, _g in chosen for t in lot]
        won = wins(recent, newest_day)
        micro_recent = [t for item in items for t in item["recent"]]
        full_recent = [t for item in items for t in item["full_recent"]]
        found = pattern(recent, newest_day)
        micro_found, full_found = pattern(micro_recent, newest_day), pattern(full_recent, newest_day)
        drops = drawdowns(recent, newest_day)
        # Since the trend flip (owner, 2026-11-19): the blend runs only while the trend holds, so each member counts
        # its trades from when its instrument's current trend began, not the year.
        flips = [_flip_epoch(item["candidate"]["root"], now_by_root, overrides, recent_from) for item in items]
        since = [t for (_lot, gated), flip in zip(chosen, flips) for t in gated
                 if flip is None or (trend.epoch_of(t["in"]) or 0) >= flip]
        since_daily, recent_daily = _daily(since), _daily(recent)
        since_curve = _curve(sorted(since_daily), since_daily)
        since_won = sum(1 for t in since if float(t["pnl"]) > 0)
        lately_curve = _curve(sorted(recent_daily), recent_daily)
        states = [(now_by_root.get(item["candidate"]["root"]) or {}).get("state") for item in items]
        states = [OVERRIDES.get(overrides.get(item["candidate"]["root"], "auto"), None) if overrides.get(item["candidate"]["root"]) else s
                  for item, s in zip(items, states)]
        types = [_type(item["sides"], state) for item, state in zip(items, states)]
        members = []
        for item, kind, state, pick in zip(items, types, states, picks):
            cand = item["candidate"]
            manual = bool(overrides.get(cand["root"]))
            word = trend.WORDS.get(state, "—") if state is not None else "—"
            stats = member_stats(cand, item["recent"], item["full_recent"], newest_day)
            members.append({**wb._member_row(cand, _size_text(cand, pick)), "type": kind, "pick": pick,
                            "side_run": item["side_run"], "copy_side": item["copy_side"],
                            "trend": f"{word} (set by hand)" if manual else word, **stats,
                            "risk_now": stats["full_risk"] if pick == "full" else stats["risk"]})
        sides = split(recent, newest_day)
        open_worst = _worst_open_together(recent)
        risks = [m["risk_now"] for m in members]
        per_trade = found[8] / len(recent) if recent else None
        r_value = round(per_trade / (sum(risks) / len(risks)), 3) if per_trade is not None and all(r for r in risks) else None
        return {
            "key": wb.blend_key([item["candidate"] for item in items]), "members": members,
            "trend": blend_trend(types),
            "p8": found[8], "p4": found[4], "p2": found[2], "p1": found[1],
            "micro8": micro_found[8], "micro4": micro_found[4], "micro2": micro_found[2], "micro1": micro_found[1],
            "full8": full_found[8], "full4": full_found[4], "full2": full_found[2], "full1": full_found[1],
            "win8": win_rate(won, 8), "win4": win_rate(won, 4), "win2": win_rate(won, 2), "win1": win_rate(won, 1),
            "wins": {str(window): won[window] for window in PATTERN},
            # Week by week on the full-size charts (owner, 2026-11-25: "look at the profit as well on the large charts").
            "weeks": weekly(full_recent, newest_day),
            "pace8": round(found[8] / 8, 2), "pace4": round(found[4] / 4, 2), "pace2": round(found[2] / 2, 2),
            "improving": improving(found), "weighted": round(weighted(found), 2),
            "sides": {str(window): sides[str(window)] for window in PATTERN},
            "drawdown": lately_curve["drawdown"], "worst_day": lately_curve["worst_day"],
            "dd8": drops[8], "dd4": drops[4], "dd2": drops[2], "dd1": drops[1],
            "worst_open_together": open_worst,
            "accounts": account_check(drops[8], lately_curve["worst_day"], open_worst),
            "days_up": round(100.0 * lately_curve["days_up"] / lately_curve["days_traded"], 1) if lately_curve["days_traded"] else None,
            "recent_trades": len(recent), "expectancy": round(per_trade, 2) if per_trade is not None else None,
            "r": r_value,
            "since": trend._stamp(min(f for f in flips if f is not None)) if any(f is not None for f in flips) else None,
            "since_profit": since_curve["profit"], "since_drawdown": since_curve["drawdown"], "since_trades": len(since),
            "since_win": round(100.0 * since_won / len(since), 1) if since else None,
            # The last 4 weeks' profit on the full-size charts and the win rate decide (owner, 2026-11-19 and
            # 2026-11-25); the R breaks a tie.
            "trades_a_day": round(won[WEEK_BY_WEEK][1] / (SESSIONS_A_WEEK * WEEK_BY_WEEK), 2),
            "score": round(week_score(full_found[WEEK_BY_WEEK], win_rate(won, WEEK_BY_WEEK), won[WEEK_BY_WEEK][1]), 2),
        }

    rows, dropped, quiet, losing_week = [], 0, 0, 0
    for _score, group in top:
        items = [pool[i] for i in group]
        # Each member at full size where the blend still fits a trail; the member with the worst open loss steps down to
        # its micro first (owner, 2026-11-19: a micro is an option, but it limits the profit).
        picks = _sizes(items, newest_day)
        if picks is None:
            dropped += 1
            continue
        row = build(items, picks)
        if row["wins"]["1"][1] < MIN_LAST_WEEK_TRADES:
            quiet += 1  # under 5 trades in the last 7 days (owner, 2026-11-29; a trade day since 2026-11-19)
            continue
        if not no_losing_week(row["weeks"]):
            losing_week += 1   # one of the last 4 weeks lost money on the full-size charts
            continue
        rows.append(row)

    # The owner's own sets (owner, 2026-11-25: "this set of strategies [is] perfect for a weekly blend"): shown first,
    # every member at one full-size contract as the owner trades it, whether or not it passes the screen.
    owner_rows = []
    measured_by_key = {cand["key"]: (cand, entry, unit) for cand, entry, unit in measured}
    sets: dict[str, list] = {}
    for cand in pool_rows:
        if cand.get("owner_set"):
            sets.setdefault(cand["owner_set"], []).append(cand)
    for name, members in sets.items() if newest_day else ():
        found_items = [make_item(*measured_by_key[c["key"]]) for c in members if c["key"] in measured_by_key]
        waiting = [f"{c['root']} {c['timeframe']}" for c in members if c["key"] not in measured_by_key]
        if not found_items:
            owner_rows.append({"owner": name, "waiting": waiting, "members": [], "key": f"owner:{name}"})
            continue
        row = build(found_items, ["full" if item["has_full"] else "micro" for item in found_items])
        row.update({"owner": name, "waiting": waiting,
                    "checks": {"no_losing_week": no_losing_week(row["weeks"]), "traded_last_week": row["wins"]["1"][1] > 0,
                               "fits_a_trail": any(a.get("fits") for a in (row.get("accounts") or {}).values())}})
        owner_rows.append(row)
    # All on the trend's side first (owner, 2026-11-25: "this set takes all shorts to match the market trend").
    rows.sort(key=lambda r: (r["trend"] == "Mixed", -r["score"], -(r["r"] if r["r"] is not None else -1e9)))
    markets = []
    for root in sorted(set(roots) | set(now_by_root)):
        now = now_by_root.get(root) or {}
        last = max((int(entry.get("through_epoch") or 0) for cand, entry, _u in measured if cand["root"] == root), default=0)
        mine = [row for row in strategies if row["root"] == root]
        pace = _pace(mine)
        manual = overrides.get(root)
        state = OVERRIDES.get(manual) if manual else now.get("state")
        markets.append({"root": root, "market": wb.MARKETS.get(root, root), **now,
                        "override": manual or "auto", "in_use": state,
                        "pace": pace, "strategies": len(mine), "confirms": confirms(state, pace) if mine else "",
                        "data_through": trend._stamp(last) if last else None,
                        "fresh": bool(last) and last >= newest - FRESH_DAYS * 86400})
    return {
        "computed_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "settings": chosen, "used": used, "scores": scores, "markets": markets,
        "candidates": len(pool_rows), "measured": len(measured),
        "unmeasured": sum(1 for row in pool_rows if not isinstance(store.get(row["key"]), dict)),
        "newest": trend._stamp(newest) if newest else None, "pattern": list(PATTERN),
        "recent_from": recent_from.isoformat() if recent_from else None,
        "recent_through": newest_day.isoformat() if newest_day else None,
        "left_out": sorted(stale_roots), "pool": len(pool), "tried": tried,
        "rows": owner_rows + wb.capped(rows, MEMBER_CAP, SHOWN), "owner_sets": len(owner_rows),
        "dropped_for_trail": dropped, "quiet_last_week": quiet,
        "losing_week": losing_week, "week_by_week": WEEK_BY_WEEK,
        "data_holes": _week_holes(pool, trend._stamp(newest) if newest else None),
        "strategies": strategies,
        "blend_splits": blend_splits(store, by_key, fee),
    }


def member_stats(candidate: dict, recent: list[dict], full_recent: list[dict], end: date) -> dict:
    """One strategy inside a blend over the last 8 weeks, at the size counted (one micro, or one contract of a chart
    with no micro) and at full size (owner, 2026-11-19: what each trade risks and whether it could breach)."""
    stop = wb.stop_risk(candidate)
    share = micro_of(candidate["root"])[1]
    risk = round(stop * share, 2) if stop is not None else None
    losses = [float(t["pnl"]) for t in recent if float(t["pnl"]) < 0]
    won = sum(1 for t in recent if float(t["pnl"]) > 0)
    daily = _daily(recent)
    curve = _curve(sorted(daily), daily)
    full_daily = _daily(full_recent)
    full_curve = _curve(sorted(full_daily), full_daily)
    return {
        "risk": risk, "full_risk": (stop * 10 if candidate["root"] in _micro_roots() else stop) if stop is not None else None,
        "worst_trade": round(min(losses), 2) if losses else 0.0,
        "full_worst_trade": round(min((float(t["pnl"]) for t in full_recent), default=0.0), 2),
        "worst_open": round(min((float(t.get("adverse") or 0) for t in recent), default=0.0), 2),
        "full_worst_open": round(min((float(t.get("adverse") or 0) for t in full_recent), default=0.0), 2),
        "profit": curve["profit"], "drawdown": curve["drawdown"], "worst_day": curve["worst_day"],
        "full_profit": full_curve["profit"], "full_drawdown": full_curve["drawdown"], "full_worst_day": full_curve["worst_day"],
        "trades": len(recent), "win": round(100.0 * won / len(recent), 1) if recent else None,
    }


def _micro_charts() -> set[str]:
    """Full-size charts whose trades are counted on their micro (ES on MES)."""
    from futuresfund.micro_account import MICRO_OF

    return set(MICRO_OF)


def _micro_roots() -> set[str]:
    from futuresfund.micro_account import MICRO_OF

    return set(MICRO_OF.values())


def _worst_open_together(trades: list[dict]) -> float:
    """The most the blend was down at one moment with its trades open together: each open trade at its worst."""
    from futuresfund.trend import epoch_of

    events = []
    for t in trades:
        start, stop = epoch_of(t["in"]), epoch_of(t["out"])
        if start is None or stop is None:
            continue
        events.append((start, stop, min(0.0, float(t.get("adverse") or 0))))
    worst = 0.0
    for start, _stop, _loss in events:
        together = sum(loss for s, e, loss in events if s <= start < max(e, s + 1))
        worst = min(worst, together)
    return round(worst, 2)


def account_check(drawdown: float, worst_day: float, worst_open: float) -> dict:
    """The blend at its counted sizes against each account's trailing drawdown: the drop from a high on closed days
    plus the worst moment with trades open must stay inside the trail."""
    out = {}
    for name, rule in wb.ACCOUNTS.items():
        used = drawdown + max(0.0, -worst_open)
        out[name] = {"trail": rule["trail"], "used": round(used, 2), "share": round(100.0 * used / rule["trail"], 1),
                     "fits": used < rule["trail"] and -worst_day < rule["trail"]}
    return out


def _sizes(items: list[dict], end: date) -> list[str] | None:
    """"full" or "micro" for each member: full size wherever the blend still fits a trail, stepping down to the micro the
    member whose full-size trades had the worst open loss, one at a time. None when even all micros breach."""
    picks = ["full" if item["has_full"] else "micro" for item in items]
    while True:
        recent = [t for item, pick in zip(items, picks) for t in (item["full_recent"] if pick == "full" else item["recent"])]
        daily = _daily(recent)
        curve = _curve(sorted(daily), daily)
        check = account_check(drawdowns(recent, end)[8], curve["worst_day"], _worst_open_together(recent))
        if any(c["fits"] for c in check.values()):
            return picks
        fulls = [i for i, pick in enumerate(picks) if pick == "full"]
        if not fulls:
            return None
        worst = min(fulls, key=lambda i: min((float(t.get("adverse") or 0) for t in items[i]["full_recent"]), default=0.0))
        picks[worst] = "micro"


def _size_text(candidate: dict, pick: str) -> str:
    """The contract a member trades: its micro, or the full-size contract (ES for MES, NQ for an MNQ chart)."""
    from futuresfund.micro_account import MICRO_OF

    if pick == "micro":
        return _unit_text(candidate)
    root = candidate["root"]
    full = {micro: chart for chart, micro in MICRO_OF.items()}.get(root, root)
    return f"1 {'RTY' if full == 'RTY' else full}"


def _flip_epoch(root: str, now_by_root: dict, overrides: dict, fallback: date | None) -> int | None:
    """When the member's current trend began: the indicator's flip, or for a trend set by hand the indicator's flip when
    it agrees, else the start of the 8 weeks."""
    now = now_by_root.get(root) or {}
    manual = overrides.get(root)
    if manual and OVERRIDES.get(manual) != now.get("state"):
        if fallback is None:
            return None
        return int(trend.epoch_of(f"{fallback.isoformat()} 18:00") or 0) or None
    return trend.epoch_of(now.get("since")) if now.get("since") else None


# Charts with no micro on the desk's own list are traded on their micro in the trend blends, the least risk for each
# trade (owner, 2026-11-19): SIL is a fifth of SI (1,000 ounces), MCL a tenth of CL, MHG a tenth of HG (2,500 lb).
# Palladium and platinum have no micro and trade one full contract.
MICRO_SCALE = {"SI": ("SIL", 0.2), "CL": ("MCL", 0.1), "HG": ("MHG", 0.1)}


def micro_of(root: str) -> tuple[str, float]:
    """The micro a chart is traded on in the trend blends and its share of the chart's contract."""
    from futuresfund.micro_account import MICRO_OF

    if root in MICRO_OF:
        return MICRO_OF[root], 0.1
    return MICRO_SCALE.get(root, (root, 1.0))


def scaled(trades: list[dict], share: float, fee: float) -> list[dict]:
    """One contract's trades as one micro had them: its share of the move and the micro's commission each side."""
    out = []
    for t in trades:
        cost = (float(t["gross"]) - float(t["pnl"])) / 2.0
        gross = float(t["gross"]) * share
        out.append({**t, "gross": gross, "pnl": gross - 2 * fee,
                    "adverse": min(0.0, (float(t["adverse"]) + cost) * share) - fee,
                    "favorable": (float(t["favorable"]) + cost) * share - fee})
    return out


def unit_trades(candidate: dict, entry: dict, fee: float) -> list[dict]:
    """The strategy's trades at one micro: its own micro chart, or its chart's micro."""
    if candidate["root"] in MICRO_SCALE:
        return scaled(entry["trades"], MICRO_SCALE[candidate["root"]][1], fee)
    return wb._unit(candidate, entry, fee)


def _full_size(candidate: dict, entry: dict, unit: list[dict], fee: float) -> list[dict] | None:
    """One full-size contract's trades: the chart's own on a full-size chart, ten micros' on a micro chart (MNQ as NQ),
    costs included ten times, which is a little more than a full-size contract pays. None when there is no full size."""
    from futuresfund.micro_account import MICRO_OF

    if candidate["root"] in MICRO_SCALE:
        return entry["trades"]
    found = wb.bases(candidate, entry["trades"], fee).get("full")
    if found:
        return found
    if candidate["root"] in set(MICRO_OF.values()):
        return [{**t, **{k: 10.0 * float(t[k]) for k in ("pnl", "gross", "adverse", "favorable") if t.get(k) is not None}}
                for t in unit]
    return None


def _unit_text(candidate: dict) -> str:
    return f"1 {micro_of(candidate['root'])[0]}"


# --------------------------------------------------------------------------- running it

def _save(result: dict) -> None:
    with _LOCK:
        wb._write(result_path(), result)


# The owner's sets are held to the researcher's own rule (owner, 2026-12-03: "the trendblend has gone negative the blend
# is not valid and should be replaced as part of the on going research"): a set that lost money in any of the last
# WEEK_BY_WEEK weeks is moved to owner_blends/retired, kept and no longer blended, and its row leaves the table.
RETIRED_DIR = "retired"


def _week_holes(pool: list, through: str | None) -> dict[str, list[str]]:
    """Each pooled market's alert-candle holes in the last week (owner, 2026-12-11: the alerts stopped Dec 7 to Dec 10
    and the tab went empty with only "fewer than 5 trades in the last 7 days" to say why)."""
    if not through:
        return {}
    cache: dict = {}
    roots = sorted({item["candidate"]["root"] for item in pool if isinstance(item, dict) and item.get("candidate")})
    out = {}
    for root in roots:
        try:
            holes = wb.week_holes(root, through, cache=cache)
        except Exception:
            traceback.print_exc()
            continue
        if holes:
            out[root] = holes
    return out


def retire_losing_sets(result: dict, folder=None) -> list[dict]:
    """Retire every owner's set in this result that lost money in one of the last weeks. Returns what was retired."""
    import shutil

    folder = wb.owner_dir() if folder is None else folder
    by_name = {found["name"]: found["folder"] for found in wb.owner_sets(folder)}
    retired, kept = [], []
    for row in result.get("rows") or []:
        name = row.get("owner")
        weeks = row.get("weeks") or []
        if not name or not row.get("members") or not weeks or no_losing_week(weeks) or name not in by_name:
            kept.append(row)
            continue
        source = folder / by_name[name]
        target = folder / RETIRED_DIR / f"{by_name[name]} retired {date.today().isoformat()}"
        try:
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(str(source), str(target))
        except OSError:
            traceback.print_exc()
            kept.append(row)
            continue
        text = ", ".join(wb._money(float(week.get('profit') or 0)) for week in weeks)
        retired.append({"name": name, "folder": target.name, "weeks": text})
    if retired:
        result["rows"] = kept
        result["owner_sets"] = sum(1 for row in kept if row.get("owner"))
        result["retired_sets"] = retired
    return retired


def _post(text: str, kind: str = "report") -> None:
    board = _BOARD["board"]
    if board is None:
        return
    try:
        if kind == "log":
            board.log(RESEARCHER, text)
        else:
            board.post(RESEARCHER, text, kind=kind, channel=RESEARCHER)
    except Exception:
        traceback.print_exc()


def _set_status(status: str) -> None:
    board = _BOARD["board"]
    if board is None:
        return
    try:
        board.set_status(RESEARCHER, status)
    except Exception:
        traceback.print_exc()


def measure_weeks(limit: int | None = None, threads: int = RERUN_THREADS) -> dict:
    """Add the TradingView week (weekly_blend.cold_week) to every kept run in this store that lacks it: each
    strategy's own run, its trend-side run and its shorts-only and longs-only copies. A week runs in a second or two."""
    from concurrent.futures import ThreadPoolExecutor

    known = load_trades()
    setting = trend_setting()
    todo = []
    for row in trend_candidates():
        entry = known.get(row["key"])
        if not isinstance(entry, dict) or entry.get("error") or not entry.get("trades"):
            continue
        if not wb.has_week(entry):
            todo.append((row, (), None, None))
        own = entry.get(SIDE_RUN)
        if isinstance(own, dict) and own.get("trades") and not wb.has_week(own):
            if own.get("side") != "trend":
                todo.append((row, (SIDE_RUN,), own.get("side"), None))
            elif own.get("setting") == setting_key(setting):
                todo.append((row, (SIDE_RUN,), "trend", setting))
        runs = entry.get(SIDE_RUNS) if isinstance(entry.get(SIDE_RUNS), dict) else {}
        for side in ("short", "long"):
            copy = runs.get(side)
            if isinstance(copy, dict) and copy.get("trades") and not wb.has_week(copy):
                todo.append((row, (SIDE_RUNS, side), side, None))
    if limit:
        todo = todo[:limit]
    _STATUS.update({"step": "measuring last week", "done": 0, "total": len(todo), "current": ""})
    local = threading.local()
    with _LOCK:
        saver = _Saver(load_trades())

    def one(item):
        row, path, side, trend_setting_ = item
        frames = getattr(local, "frames", None)
        if frames is None:
            frames = local.frames = {}
        _STATUS["current"] = f"{row['title']} {row['root']} {row['timeframe']} last week"
        with _LOCK:
            run = saver.store.get(row["key"])
            for step in path:
                run = run.get(step) if isinstance(run, dict) else None
            run = dict(run) if isinstance(run, dict) else None
        if run is None:
            return
        week = wb.add_week(row, run, frames, side, trend_setting_)
        with _LOCK:
            target = saver.store.get(row["key"])
            for step in path:
                target = target.get(step) if isinstance(target, dict) else None
            if isinstance(target, dict) and target.get("through") == run.get("through"):
                target["week"] = week
                saver.changed()
            _STATUS["done"] += 1

    try:
        with ThreadPoolExecutor(max_workers=max(1, int(threads)), thread_name_prefix="trend-week") as workers:
            list(workers.map(one, todo))
    finally:
        with _LOCK:
            saver.flush()
    _STATUS["current"] = ""
    return {"measured": len(todo)}


def prune_trades() -> dict:
    """Keep this store to the strategies the trend blends rerun now (the library and the owner's sets)."""
    pool = {row["key"] for row in trend_candidates()}
    with _LOCK:
        return wb.prune_store(trades_path(), pool, "trend_trades")


def refresh(rerun: bool = True) -> dict:
    """Rerun what has newer bars, then read the trend, score the indicators and blend."""
    if not _RUN_LOCK.acquire(blocking=False):
        return {"started": False, "reason": "already running"}
    _STATUS.update({"running": True, "step": "starting", "started": time.strftime("%Y-%m-%d %H:%M:%S")})
    _set_status("working")
    try:
        if rerun:
            pruned = prune_trades()
            if pruned.get("archived"):
                _post(f"Archived the kept trades of {pruned['archived']} strategies no longer in the library to "
                      f"researchNotes/archive_trades; {pruned['kept']} stay.", "log")
            done = rerun_stale()
            if done["rerun"]:
                _post(f"Reran {done['rerun']} strategies on their latest bars, keeping each trade's side.", "log")
            sided = rerun_sides()
            if sided["rerun"]:
                if settings()["sides"] == "trend":
                    _post(f"Reran {sided['rerun']} strategies with the desk side switch set to With the trend: longs while "
                          "the instrument's trend reads up, shorts while it reads down, switching as the trend turns.", "log")
                else:
                    _post(f"Reran {sided['rerun']} strategies on trending instruments taking only the trend's side: shorts in a "
                          "down trend, longs in an up trend.", "log")
            recent = rerun_recent_sides()
            if recent["rerun"]:
                _post(f"Reran {recent['rerun']} shorts-only and longs-only copies on their latest bars, for the weekly blends.", "log")
            weeks = measure_weeks()
            if weeks["measured"]:
                _post(f"Measured last week as TradingView's Last 7 days shows it for {weeks['measured']} runs.", "log")
        _STATUS["step"] = "blending"
        result = compute()
        for retired in retire_losing_sets(result):
            _post(f"Retired the owner's set {retired['name']}: it lost money in one of the last {WEEK_BY_WEEK} weeks "
                  f"({retired['weeks']}), so it no longer fits the market. Its scripts are kept in "
                  f"researchNotes/{wb.OWNER_SETS}/{RETIRED_DIR}/{retired['folder']}; the researcher's blends take its place.")
        _save(result)
        _post(" ".join(lines(result, top=2)))
        return {"started": True, "rows": len(result["rows"])}
    except Exception as error:
        _post(f"The trend blends run stopped: {error}", "error")
        raise
    finally:
        _STATUS.update({"running": False, "step": "", "current": "", "finished": time.strftime("%Y-%m-%d %H:%M:%S")})
        _set_status("idle")
        _RUN_LOCK.release()


def _safe_refresh(rerun: bool = True) -> None:
    try:
        refresh(rerun)
    except Exception:
        traceback.print_exc()


def refresh_in_background(rerun: bool = True) -> dict:
    if _STATUS["running"]:
        return {"started": False, **dict(_STATUS)}
    threading.Thread(target=_safe_refresh, args=(rerun,), daemon=True, name="trend-blends").start()
    return {"started": True}


def supervise(board=None) -> None:
    """The Trend researcher works on its own: fifteen minutes after the desk starts, then every hour."""
    if board is not None:
        _BOARD["board"] = board
    if _SUPERVISED["on"]:
        return
    _SUPERVISED["on"] = True

    def loop():
        time.sleep(BOOT_DELAY_SECONDS)
        while True:
            _safe_refresh()
            time.sleep(REFRESH_SECONDS)

    threading.Thread(target=loop, daemon=True, name="trend-blends-supervisor").start()


def view() -> dict:
    saved = wb._read(result_path(), {})
    return {**saved, "status": dict(_STATUS), "guidelines": GUIDELINES, "choices": {
        "indicators": {key: value["label"] for key, value in trend.INDICATORS.items()},
        "default_lengths": {key: value["length"] for key, value in trend.INDICATORS.items()},
        "timeframes": list(trend.TIMEFRAMES), "overrides": list(OVERRIDES), "sides": SIDE_MODES},
        "saved_settings": settings()}


# --------------------------------------------------------------------------- words

def lines(found: dict | None = None, top: int = 3) -> list[str]:
    found = view() if found is None else found
    if not found.get("computed_at"):
        return ["Trend blends: the first run has not finished yet."]
    used = found.get("used") or {}
    downs = [m["root"] for m in found.get("markets") or [] if m.get("state") == -1]
    ups = [m["root"] for m in found.get("markets") or [] if m.get("state") == 1]
    out = [f"Trend blends (computed {found['computed_at']}), trend from {used.get('label')} {used.get('length')} on the "
           f"{used.get('timeframe')} chart: down {', '.join(downs) or 'none'}; up {', '.join(ups) or 'none'}."]
    for number, row in enumerate((found.get("rows") or [])[:top], start=1):
        names = " + ".join(f"{m['title']} {m['root']} {m['timeframe']} ({m['type']})" for m in row["members"])
        out.append(f"  {number}. {row['trend']}: {names}: {wb._money(row['p8'])} over 8 weeks, {wb._money(row['p4'])} over 4, "
                   f"{wb._money(row['p2'])} over 2 at one micro each ({wb._money(row['full2'])} over 2 weeks at full size)"
                   f"{'; the pace is rising' if row['improving'] else ''}.")
    return out
