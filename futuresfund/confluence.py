"""The Confluence researcher (owner, 2026-12-14): checklists where several strategies' signals agree on a trade.

The owner asked the desk to "combine the signals of strategies to try to get a confluence for an entry. try various
numbers of signals agreeing to obtain the best entry for a trade that has a 100% win rate as its goal or at least 80%.
a lower win rate is ok if the wins cover the losses plus some to a reasonable degree", as "a new feature in the
application as well, so we can have ongoing research for strategies that have a confluence checklist where multiple
signals agree on a trade."

What a checklist is. On one chart, each library strategy (Pine version 5, one version of each strategy) is read as a
signal: 1 on a bar where its own code reaches a long entry, -1 for a short one, with the strategy run as if it never
holds a trade (confluence_signals). A checklist is two to four different strategies, how many of them must agree, and
how many bars a signal stays good. One script holds it, on the desk's own created-strategy skeleton: it enters on the
first bar where enough signals agree one way and none points the other way, with the desk's dollar stop and take
profit, flat by 16:00.

How one is found and judged. The search (confluence_search) tries every set, count, window, stop and target on the 90
days before the last 28 (the "find" days) and keeps the best few. Those 28 days and everything after them are "unseen":
the search never reads them. A kept checklist is then run through the engine started cold on the first unseen day, the
way TradingView's date range starts a script, and it is followed from that same day for as long as it is listed.

What the numbers do and do not prove (measured on GC and NQ, 2026-12-14):
- The strategies' own values were tuned on the year, so the find days are their own tuning data. A checklist that
  looks perfect there proves nothing: with each day's real signals moved onto another day's prices, the search still
  listed checklists that won 85% of their find-day trades. So every search is run again on shuffled days, and a chart
  whose real search does no better says so on its rows.
- "Held" needs at least 10 unseen trades, a profit, and a win rate that is sure (the low end of its 99% range) to
  clear the break-even rate, and the rate of entering on every bar, by 10 points. Under 10 trades a row is "too early
  to say". A quick test ("3 trades, 60% won") was passed by luck by one shuffled row in six.
- Rows are listed by the find days alone and are never kept, dropped or ranked by their unseen result, so that result
  stays a fair test. A row that does not hold is shown as such and then archived with its verdict.
- A signal is not the strategy's backtest. Run as if flat, a strategy also signals while its own trade would be open;
  a wait counted from its last exit never applies; an entry armed by its last losing trade never fires; its own
  trades-a-day counter counts signals; a daily loss or profit lock never engages.
- A script started cold needs its own history first. A strategy whose cold signals do not match its signals with
  history within a few days is left out, and a row counts only the trades after every one of its strategies caught up
  and after the latest date any of them was tuned on.
- The stop is never smaller than the chart's typical bar: inside one bar the engine, and TradingView, guess whether the
  stop or the target came first. A trade open across a hole in the desk's bars is counted apart and left out.
"""

from __future__ import annotations

import gzip
import hashlib
import json
import re
import threading
import time
import traceback
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from futuresfund import confluence_search as cs
from futuresfund import confluence_signals as sg
from futuresfund import weekly_blend as wb
from futuresfund.safe_write import write_text

RESEARCHER = "Confluence researcher"
NEW_YORK = ZoneInfo("America/New_York")
CHARTS = ("5m", "15m", "1h")     # the charts research runs (learn.RESEARCH_CHARTS)
BAR_SECONDS = {"5m": 300, "15m": 900, "1h": 3600}
FIND_DAYS = 90                   # a checklist is found on the 90 days before the unseen days
UNSEEN_DAYS = 28                 # the last four weeks are never read by the search (the weekly blends' window)
POOL = 12                        # the most strategies searched on one chart: 12 give 781 sets of two to four
MIN_SIGNALS = 10                 # a strategy with fewer signals on the find days cannot make 10 trades with another
MIN_RECALL = 60.0                # percent of a strategy's own entries its signal must carry, or it is not that strategy
SAME_SIGNAL = 80.0               # two strategies whose signals fall together this often, both ways, are one signal
SAME_CODE = 80.0                 # two scripts sharing this share of their lines are one strategy under two names
NEAR_BARS = 2                    # "fall together": within this many bars, the same side
COLD_DAYS = 5                    # a strategy started cold gives its own signals within this many days, or it is left out
LEAD_DAYS = 60                   # bars before a cold start given to request.security, as the engine does (pinets_engine)
LIST_PER_CHART = 3               # open checklists followed on one chart, the best of the search by the find days
NULL_RUNS = 20                   # searches on shuffled days; a real search has to beat 19 of the 20
TERM_WEEKS = 12                  # a row with under 10 unseen trades after this long is closed as "too few trades"
CLOSED_DAYS = 7                  # a closed row stays on the page this long with its verdict, then goes to the archive
SEARCH_DAYS = 7                  # a chart with room for a new row is searched again after this many days
MAX_WEIGHT = 3.0                 # engine seconds per 1,000 bars a checklist's strategies may add up to: a checklist
                                 # costs the sum of its strategies on every bar, and TradingView stops a slow script
MAX_BLOCKS = 450                 # TradingView allows about 500 if/for blocks in one script
RUN_MEMORY_MB = 2048             # one engine run's memory cap; the desk has about 2 GB to spare (measured 2026-12-14)
MEMORY_WAIT_SECONDS = 30 * 60    # a pass waits this long in all for memory, then stops and keeps what it has
TV_BARS = 20000                  # a range longer than this may not fit a TradingView chart
WEIGHT_DAYS = 7                  # a strategy's measured weight is trusted this long, then measured again
FAILED_PASSES = 5                # a row whose script could not be run this many passes in a row is closed
SEARCH_SECONDS = 3 * 3600        # one chart's search is given this long (a 5-minute chart with 12 strategies took 16 minutes)
SHOWN_TRADES = 60                # a row's newest unseen trades kept for the page
REFRESH_SECONDS = 6 * 3600
BOOT_DELAY_SECONDS = 3600        # after the other researchers' first passes (the streak search starts at 20 minutes)

_LOCK = threading.Lock()
_RUN_LOCK = threading.Lock()
_STATUS = {"running": False, "step": "", "done": 0, "total": 0, "current": "", "started": "", "finished": ""}
_SUPERVISED = {"on": False}
_BOARD = {"board": None}


# A row that is no longer followed, with why: these are counted in the record and archived after CLOSED_DAYS.
CLOSED = ("not held", "too few trades", "could not be run")
_TOO_SLOW = ("it is too slow to share a script: the engine takes {weight:.1f} seconds for each 1,000 bars on it alone, "
             "and a checklist costs the sum of its strategies on every bar")


class _Stop(RuntimeError):
    """The pass has to end here (memory stayed low, or research was stopped). What is done so far is kept."""


def result_path() -> Path:
    return wb._notes() / "confluence.json"


def state_path() -> Path:
    return wb._notes() / "confluence_state.json"


def scripts_dir() -> Path:
    """Each kept checklist's script, frozen as it was run. A folder inside researchNotes is not read as a note."""
    return wb._notes() / "confluence"


def archive_dir() -> Path:
    return wb._notes() / "archive_confluence"


def rules() -> dict:
    return {"find_days": FIND_DAYS, "unseen_days": UNSEEN_DAYS, "min_find_trades": cs.RULES["min_trades"],
            "min_factor": cs.RULES["min_factor"], "held_trades": cs.HELD_TRADES, "held_margin": cs.HELD_MARGIN,
            "goal_win": cs.GOAL_WIN, "goal_trades": cs.GOAL_TRADES, "list_per_chart": LIST_PER_CHART,
            "null_runs": NULL_RUNS, "term_weeks": TERM_WEEKS, "cold_days": COLD_DAYS, "tv_bars": TV_BARS}


# --------------------------------------------------------------------------- bars and windows

def _stamp(epoch: int) -> str:
    return wb._stamp(int(epoch))


def _epoch(stamp) -> int:
    return int(wb._epoch_of(stamp) or 0)


def session_end(bars: list, width: int) -> list:
    """The bars up to the last 17:00 New York the chart has reached: a session still trading is left for the next
    pass, so a pass run twice in one day reads the same bars."""
    if not bars:
        return []
    closed = datetime.fromtimestamp(int(bars[-1].epoch) + width, NEW_YORK)
    cut = closed.replace(hour=17, minute=0, second=0, microsecond=0)
    if closed < cut:
        cut -= timedelta(days=1)
    limit = int(cut.timestamp())
    keep = len(bars)
    while keep and int(bars[keep - 1].epoch) >= limit:
        keep -= 1
    return bars[:keep]


def _year(root: str, timeframe: str, frames: dict) -> list:
    """The chart's last year of bars, to the last session end."""
    from futuresfund.backtrader_engine import _chart_of
    from futuresfund.research_bars import research_series

    key = (root, timeframe)
    if key not in frames:
        frames[key] = research_series(root, timeframe)
    chart = _chart_of(frames[key])
    return session_end(chart.bars(chart.first(None)), BAR_SECONDS[timeframe])


def windows(last_epoch: int) -> dict:
    """The first unseen midnight (New York, UNSEEN_DAYS before the last bar's day) and the first find midnight."""
    day = datetime.fromtimestamp(int(last_epoch), NEW_YORK).date()
    unseen = day - timedelta(days=UNSEEN_DAYS)
    find = unseen - timedelta(days=FIND_DAYS)
    return {"unseen_from": f"{unseen.isoformat()} 00:00", "find_from": f"{find.isoformat()} 00:00"}


def hole_places(bars: list, width: int, root: str) -> list[int]:
    """The bars after which the desk's data has a hole: the market was open 90 minutes or more and no bar came in
    (the weekly blends' line, weekly_blend.WEEK_HOLE_MINUTES). An exchange closure is not a hole."""
    from futuresfund.research_bars import _is_hole, _market_open

    out = []
    for place in range(len(bars) - 1):
        start, end = int(bars[place].epoch) + width, int(bars[place + 1].epoch)
        if end - start < wb.WEEK_HOLE_MINUTES * 60 or not _is_hole(start, end, root):
            continue
        missing = sum(60 for minute in range(start - start % 60, end, 60) if _market_open(minute, root))
        if missing >= wb.WEEK_HOLE_MINUTES * 60:
            out.append(place)
    return out


def _signs(values, count: int):
    """A plot's values as a signal on every bar: 1, -1 or 0."""
    import numpy as np

    out = np.zeros(count, dtype=np.int8)
    for place, value in enumerate(list(values or [])[:count]):
        if value:
            out[place] = 1 if value > 0 else -1
    return out


def _sparse(signal) -> list[list[int]]:
    import numpy as np

    return [[int(place), int(signal[place])] for place in np.flatnonzero(signal).tolist()]


def _dense(pairs, count: int):
    import numpy as np

    out = np.zeros(count, dtype=np.int8)
    for place, way in pairs or []:
        if 0 <= int(place) < count:
            out[int(place)] = 1 if int(way) > 0 else -1
    return out


# --------------------------------------------------------------------------- the strategies of one chart

def library_pool() -> list[dict]:
    """The desk's library strategies, once each version (the blends' pool). A research note's best that never reached
    the library is not used (owner, 2026-11-25), nor is a script the owner runs as written."""
    from futuresfund.trend_blend import in_library

    return [row for row in wb.candidates(with_sides=False) if in_library(row) and not row.get("as_written")]


def _own(candidate: dict, store: dict) -> list[dict]:
    entry = store.get(candidate["key"])
    trades = entry.get("trades") if isinstance(entry, dict) and not entry.get("error") else None
    return trades if isinstance(trades, list) else []


def version_rank(candidate: dict, store: dict, find_from: str, unseen_from: str) -> tuple:
    """How a strategy's versions are ordered, the larger the better, on its own kept trades of the find days only: at
    least 10 trades first, then the win rate, then more trades, then the profit noted. The unseen days are not read:
    picked by its last 90 days instead, the chosen versions won 56% on the unseen days against 52% (2026-12-14)."""
    trades = [trade for trade in _own(candidate, store) if find_from <= str(trade.get("in") or "") < unseen_from]
    wins = sum(1 for trade in trades if float(trade.get("pnl") or 0) > 0)
    try:
        noted = float(candidate.get("noted_profit") or 0)
    except (TypeError, ValueError):
        noted = 0.0
    return (len(trades) >= 10, round(wins / len(trades), 4) if trades else 0.0, len(trades), noted)


def pick_versions(pool: list[dict], root: str, timeframe: str, store: dict, when: dict, picked: dict) -> tuple[list[dict], list[dict]]:
    """One version of each strategy on this chart, the best first, and the strategies left out with the reason. A
    version tuned on the unseen days is not used; the version picked at the last search is kept while it is listed."""
    by_name: dict[str, list[dict]] = {}
    for row in pool:
        if row["root"] == root and row["timeframe"] == timeframe:
            by_name.setdefault(wb.strategy_name(row), []).append(row)
    chosen, left = [], []
    for name, versions in sorted(by_name.items()):
        clean = [row for row in versions if str(row.get("tested_through") or "") and str(row["tested_through"]) < when["unseen_from"]]
        if not clean:
            left.append({"name": versions[0]["title"], "reason": "its values were tuned on the unseen days, so they would not be a fair test"})
            continue
        kept = next((row for row in clean if row["key"] == picked.get(name)), None)
        best = kept or max(clean, key=lambda row: version_rank(row, store, when["find_from"], when["unseen_from"]))
        chosen.append(best)
    chosen.sort(key=lambda row: version_rank(row, store, when["find_from"], when["unseen_from"]), reverse=True)
    return chosen, left


def recall(signal, trades: list[dict], places: dict, on_close: bool) -> float | None:
    """The share, in percent, of a strategy's own entries whose bar carries its signal on the same side (the bar
    before, when the strategy's own orders fill on the next open). None with fewer than 10 entries to read."""
    hits = total = 0
    for trade in trades:
        place = places.get(_epoch(trade.get("in")))
        if place is None:
            continue
        total += 1
        side = 1 if trade.get("side") == "long" else -1
        place = place if on_close else place - 1
        if place >= 0 and int(signal[place]) == side:
            hits += 1
    return round(100.0 * hits / total, 1) if total >= 10 else None


def same_signal(one, other, reach: int = NEAR_BARS) -> float:
    """How often two strategies' signals fall together, in percent: the share of each one's signals that have the
    other's signal of the same side within `reach` bars, and of the two shares the smaller. Both ways, so a rare
    trigger that sits inside another strategy's standing state is not called the same signal."""
    import numpy as np

    def share(first, second) -> float:
        count = int(np.count_nonzero(first))
        if not count:
            return 0.0
        return 100.0 * float(np.count_nonzero(_matches(first, second, reach))) / count

    return round(min(share(one, other), share(other, one)), 1)


def _matches(first, second, reach: int):
    """For each bar where `first` signals: whether `second` has the same side within `reach` bars."""
    import numpy as np

    found = np.zeros(len(first), dtype=bool)
    for shift in range(-reach, reach + 1):
        moved = np.roll(second, shift)
        if shift > 0:
            moved[:shift] = 0
        elif shift < 0:
            moved[shift:] = 0
        found |= (first != 0) & (moved == first)
    return found


# Two strategies sit on one checklist only when, on the find days, their signals meet the same way at least
# PAIR_MEETS times within PAIR_REACH bars, and at least PAIR_TIMES as often as they meet the opposite way (owner,
# 2026-12-15: "pair strategies together that are searching for similar signals and not the opposite, because they
# will never agree"). PAIR_REACH is the search's longest window.
PAIR_REACH = 8
PAIR_MEETS = 5
PAIR_TIMES = 2.0


def lean(one, other, reach: int = PAIR_REACH) -> dict:
    """How two strategies' signals meet: {"same": signals of either with the other's signal of the same side within
    `reach` bars, "opposite": the same with the other side, "agrees": whether they may share a checklist}."""
    import numpy as np

    one, other = np.asarray(one), np.asarray(other)
    same = int(np.count_nonzero(_matches(one, other, reach)) + np.count_nonzero(_matches(other, one, reach)))
    opposite = int(np.count_nonzero(_matches(one, -other, reach)) + np.count_nonzero(_matches(other, -one, reach)))
    return {"same": same, "opposite": opposite, "agrees": bool(same >= PAIR_MEETS and same >= PAIR_TIMES * opposite)}


def pairings(members: list[dict], first: int, last: int) -> list[dict]:
    """Every two strategies of a chart measured on bars first..last (the find days only): {"a", "b" (names),
    "a_key", "b_key", "same", "opposite", "agrees"}."""
    from itertools import combinations

    found = []
    for one, other in combinations(members, 2):
        met = lean(one["signal"][first:last + 1], other["signal"][first:last + 1])
        found.append({"a": one["name"], "b": other["name"], "a_key": one["key"], "b_key": other["key"], **met})
    return found


def same_code(one: str, other: str) -> float:
    """The share, in percent, of the shorter script's lines that the other script also has, with each strategy's own
    prefix taken off the names and every number read as the same number, so one script under two titles, or with
    two sets of values, is seen for what it is. On NQ 5m two "different" strategies shared 225 of 238 lines
    (2026-12-14)."""
    from collections import Counter

    def lines(code: str) -> Counter:
        plain = re.sub(r"\b(?:m|cf)\d+_", "", code or "")
        plain = re.sub(r"(?<![\w.])-?\d+(?:\.\d+)?(?![\w.])", "0", plain)
        return Counter(" ".join(line.split()) for line in plain.splitlines() if line.strip())

    first, second = lines(one), lines(other)
    least = min(sum(first.values()), sum(second.values()))
    if not least:
        return 0.0
    return round(100.0 * sum((first & second).values()) / least, 1)


def _probe(block: dict, bars: list, timeframe: str, root: str, lead=None) -> tuple:
    """One strategy's signal on every one of these bars, from one engine run of its probe, and the seconds it took
    (None when the engine needed a second attempt, so the time says nothing)."""
    from futuresfund.pinets_engine import run_pinets_plots

    title = sg.PLOT_SIGNAL.format(n=sg._number_of(block))
    began = time.monotonic()
    found = run_pinets_plots(sg.probe_script(block), bars, timeframe, root, [title], lead=lead, memory_mb=RUN_MEMORY_MB)
    values = found["plots"].get(title)
    if values is None:
        raise ValueError("the probe gave no signal")
    # A run that stalled and was run again took the stall's five minutes too: that is not the strategy's weight.
    seconds = time.monotonic() - began if int(found.get("attempts") or 1) == 1 else None
    return _signs(values, len(bars)), seconds


def _kept_probe(state: dict, kind: str, key: str, bars: list):
    """A probe already run on exactly these bars, or None."""
    kept = (state.get(kind) or {}).get(key)
    mark = [int(bars[0].epoch), int(bars[-1].epoch), len(bars)]
    if isinstance(kept, dict) and kept.get("mark") == mark:
        return kept
    return None


def _keep_probe(state: dict, kind: str, key: str, bars: list, signal, seconds: float | None) -> None:
    state.setdefault(kind, {})[key] = {"mark": [int(bars[0].epoch), int(bars[-1].epoch), len(bars)],
                                       "signals": _sparse(signal),
                                       "seconds": None if seconds is None else round(float(seconds), 2)}


def _known_weight(state: dict, key: str) -> float | None:
    """A strategy's weight (engine seconds for each 1,000 bars) measured in the last WEIGHT_DAYS days, or None."""
    kept = (state.get("weights") or {}).get(key)
    if not isinstance(kept, dict) or time.time() - float(kept.get("at") or 0) > WEIGHT_DAYS * 86400:
        return None
    return float(kept.get("weight") or 0)


def members_of(root: str, timeframe: str, versions: list[dict], store: dict, year: list, when: dict, state: dict,
               ready=None, keep=None) -> tuple[list[dict], list[dict]]:
    """The strategies of one chart that can sit on a checklist, the best first, and those left out with the reason.

    Each is converted (confluence_signals), probed on the year for its signal, checked against its own kept entries
    on the bars before the unseen days, and probed again started cold on the first unseen day. `ready` is called
    before every engine run (it waits for memory, or stops the pass) and `keep` after every one (it saves the
    signals read so far, so a pass that is cut short does not read them again)."""
    import numpy as np
    from futuresfund.pine_check import tv_problems

    ready = ready or (lambda: None)
    keep = keep or (lambda: None)
    epochs = [int(bar.epoch) for bar in year]
    places = {epoch: place for place, epoch in enumerate(epochs)}
    unseen_epoch = _epoch(when["unseen_from"])
    unseen_at = int(np.searchsorted(np.asarray(epochs), unseen_epoch, side="left"))
    find_at = int(np.searchsorted(np.asarray(epochs), _epoch(when["find_from"]), side="left"))
    cold = year[unseen_at:]
    lead = [bar for bar in year[:unseen_at] if int(bar.epoch) >= unseen_epoch - LEAD_DAYS * 86400]
    members, left = [], []
    for candidate in versions:
        name = candidate["title"]

        def out(reason: str) -> None:
            left.append({"name": name, "reason": reason})

        try:
            text = wb.run_text(candidate)
        except Exception as error:  # one strategy's failure must not stop the rest
            out(f"its script could not be prepared ({str(error)[:120]})")
            continue
        if not text.strip():
            out("its script was not found")
            continue
        try:
            block = sg.member_block(text, 1)
            refused = tv_problems(sg.probe_script(block))
        except sg.ConversionError as error:
            out(str(error))
            continue
        except Exception as error:  # a script the conversion has never met must not stop the chart
            traceback.print_exc()
            out(f"its script could not be read as a signal ({str(error)[:120]})")
            continue
        if refused:
            out(f"the desk's script check refused its signal: {refused[0]}")
            continue
        slow = _known_weight(state, candidate["key"])
        if slow is not None and slow > MAX_WEIGHT:
            # Measured this week: reading its signal again would take minutes for a strategy no checklist can hold.
            out(_TOO_SLOW.format(weight=slow))
            continue
        try:
            kept = _kept_probe(state, "probes", candidate["key"], year)
            if kept is None:
                ready()
                signal, seconds = _probe(block, year, timeframe, root)
                _keep_probe(state, "probes", candidate["key"], year, signal, seconds)
                if seconds is not None:
                    measured = round(1000.0 * seconds / max(1, len(year)), 3)
                    # A busy desk only ever makes a run slower, so the lowest measure of the week is the strategy's own.
                    state.setdefault("weights", {})[candidate["key"]] = {
                        "weight": measured if slow is None else min(measured, slow), "at": round(time.time())}
                keep()
            else:
                signal, seconds = _dense(kept["signals"], len(year)), kept.get("seconds")
        except _Stop:
            raise
        except Exception as error:
            out(f"its signal could not be read ({str(error)[:160]})")
            continue
        measures = [value for value in (round(1000.0 * float(seconds) / max(1, len(year)), 3) if seconds is not None else None,
                                        _known_weight(state, candidate["key"])) if value is not None]
        weight = min(measures) if measures else 0.0
        if weight > MAX_WEIGHT:
            out(_TOO_SLOW.format(weight=weight))
            continue
        found = int(np.count_nonzero(signal[find_at:unseen_at]))
        if found < MIN_SIGNALS:
            out(f"too few signals on the find days ({found})")
            continue
        before = [trade for trade in _own(candidate, store) if str(trade.get("in") or "") < when["unseen_from"]]
        carried = recall(signal, before, places, bool(block.get("on_close")))
        if carried is not None and carried < MIN_RECALL:
            out(f"its signal is not its own entries: only {carried:g}% of them fall on a signal")
            continue
        # Started cold on the first unseen day, as TradingView's date range starts it.
        caught_at = None
        if cold:
            try:
                key = f"{candidate['key']}|{when['unseen_from']}"
                kept = _kept_probe(state, "cold", key, cold)
                if kept is None:
                    ready()
                    cold_signal, cold_seconds = _probe(block, cold, timeframe, root, lead)
                    _keep_probe(state, "cold", key, cold, cold_signal, cold_seconds)
                    keep()
                else:
                    cold_signal = _dense(kept["signals"], len(cold))
            except _Stop:
                raise
            except Exception as error:
                out(f"its signal could not be read started cold ({str(error)[:160]})")
                continue
            differs = np.flatnonzero(cold_signal != signal[unseen_at:])
            first_same = int(differs[-1]) + 1 if differs.size else 0
            if first_same >= len(cold) or int(cold[first_same].epoch) > unseen_epoch + COLD_DAYS * 86400:
                out(f"it needs more history than TradingView's date range gives: started cold, its signals still differ after {COLD_DAYS} days")
                continue
            caught_at = int(cold[first_same].epoch)
        year_before = signal[:unseen_at]
        signals_before = int(np.count_nonzero(year_before))
        repeats = int(np.count_nonzero((year_before[1:] != 0) & (year_before[1:] == year_before[:-1])))
        own_before = sum(1 for trade in before if _epoch(trade.get("in")) in places)
        per_trade = round(signals_before / own_before, 1) if own_before else None
        repeat_share = round(100.0 * repeats / signals_before, 1) if signals_before else 0.0
        members.append({
            "key": candidate["key"], "name": name, "strategy": wb.strategy_name(candidate), "candidate": candidate,
            "text": text, "code": block["code"], "signal": signal, "signals": found, "recall": carried,
            "weight": weight, "per_trade": per_trade, "repeats": repeat_share,
            # A strategy that signals on most bars of a stretch is a standing state, not a trigger (2026-12-14).
            "standing": bool((per_trade or 0) > 3 or repeat_share > 50),
            "caught_up": _stamp(caught_at) if caught_at else when["unseen_from"],
            "tuned_through": str(candidate.get("tested_through") or ""),
        })
    # One strategy under two names, or two that give one signal: the better-ranked stays.
    kept_members: list[dict] = []
    for member in members:
        twin = next((other for other in kept_members if same_code(member["code"], other["code"]) >= SAME_CODE), None)
        if twin is not None:
            left.append({"name": member["name"], "reason": f"the same script as {twin['name']} under another name"})
            continue
        twin = next((other for other in kept_members
                     if same_signal(member["signal"][:unseen_at], other["signal"][:unseen_at]) >= SAME_SIGNAL), None)
        if twin is not None:
            left.append({"name": member["name"], "reason": f"it gives the same signal as {twin['name']}"})
            continue
        kept_members.append(member)
    for member in kept_members[POOL:]:
        left.append({"name": member["name"], "reason": f"the chart already has {POOL} strategies ranked above it"})
    return kept_members[:POOL], left


# --------------------------------------------------------------------------- one checklist

def row_key(root: str, timeframe: str, member_keys: list[str], need: int, window: int, side: str, stop: float, target: float) -> str:
    text = json.dumps([root, timeframe, sorted(member_keys), int(need), int(window), side, float(stop), float(target)])
    return hashlib.sha1(text.encode("utf-8")).hexdigest()[:16]


def _short(name: str, limit: int = 22) -> str:
    return " ".join(str(name or "").split())[:limit].strip()


def build_script(root: str, timeframe: str, chosen: list[dict], need: int, window: int, side: str, stop: float,
                 target: float, when: dict) -> str:
    """The checklist's script exactly as the desk runs it and hands it out. Raises ValueError with the reason when a
    desk gate refuses it: the script must come back unchanged from the desk's own preparation, and pass the desk's
    script checks, on this chart's tick."""
    from futuresfund import research_rules
    from futuresfund.pine_check import tv_problems
    from futuresfund.strategy_team import pine_problems, prepare_backtest

    blocks = [sg.member_block(member["text"], number) for number, member in enumerate(chosen, start=1)]
    names = [member["name"] for member in chosen]
    lead = f"Confluence {root} {timeframe} {need} of {len(chosen)} "
    # TradingView cuts a title at 90 characters: every strategy keeps the same share of what is left.
    room = max(8, (sg.TITLE_CHARS - len(lead) - 3 * (len(names) - 1)) // len(names))
    title = lead + " + ".join(_short(name, room) for name in names)
    built = "the entry signals of " + ", ".join(names)
    with research_rules.chart_root(root):
        text = sg.checklist_script(title, built, blocks, names, root, need=need, window=window, stop=stop,
                                   target=target, side=side)
        lines = text.split("\n")
        note = [
            f"// Confluence checklist for {root}1! on the {timeframe} chart only. It was found on the 90 days before "
            f"{when['unseen_from'][:10]}; the desk never searched the bars from that day on.",
            f"// TradingView check: Strategy Tester date range from {when['unseen_from'][:10]}: the desk ran this "
            "script started cold on that date, as that range does.",
        ]
        # After the version line and the template's "Built from" line, above the declaration.
        text = "\n".join(lines[:2] + note + lines[2:])
        if prepare_backtest(text, root) != text:
            raise ValueError("the desk's preparation would change the script")
        refused = tv_problems(text) or pine_problems(text)
        if refused:
            raise ValueError(f"the desk's script check refused it: {refused[0]}")
    blocks_count = len(re.findall(r"(?m)^[ \t]*(?:if|else|for|while|switch)\b", text))
    if blocks_count > MAX_BLOCKS:
        raise ValueError(f"it has {blocks_count} if and for blocks, more than TradingView allows in one script")
    return text


def _same_trades(engine: list[dict], ours: list[dict]) -> str:
    """"" when the engine's trades are the desk replay's trades (entry bar, side and profit to the cent), else what
    differs first."""
    if len(engine) != len(ours):
        return f"the engine took {len(engine)} trades and the desk's replay {len(ours)}"
    for theirs, mine in zip(engine, ours):
        side = 1 if theirs.get("side") == "long" else -1
        if _epoch(theirs.get("entry_time")) != int(mine["in"]) or side != int(mine["side"]):
            return f"the trade entered {theirs.get('entry_time')} is not in the desk's replay"
        if abs(float(theirs.get("pnl") or 0) - float(mine["pnl"])) > 0.011:
            return f"the trade entered {theirs.get('entry_time')} made {theirs.get('pnl')} in the engine and {mine['pnl']} in the desk's replay"
    return ""


def prove(script: str, row: dict, year: list, ready=None) -> dict:
    """One kept checklist run through the engine started cold on its first unseen day, to the newest bar.

    Returns {"unseen", "after", "line", "every_bar", "break_even", "verdict", "goal", "matches", "differs", "bars",
    "through", "trades", "clean_from"}: the figures of the trades entered from clean_from on (after every strategy
    caught up and after the latest date any was tuned on), those entered after the row was listed, the win rate
    the row has to beat, and the engine's trades checked against the desk's own replay of the same signals."""
    import numpy as np
    from futuresfund.pinets_engine import run_pinets_plots

    root, timeframe = row["root"], row["timeframe"]
    width = BAR_SECONDS[timeframe]
    unseen_epoch = _epoch(row["unseen_from"])
    cold = [bar for bar in year if int(bar.epoch) >= unseen_epoch]
    if len(cold) < 2:
        raise ValueError("the chart has no bars on the unseen days yet")
    lead = [bar for bar in year if unseen_epoch - LEAD_DAYS * 86400 <= int(bar.epoch) < unseen_epoch]
    count = int(row["of"])
    titles = [sg.PLOT_SIGNAL.format(n=number) for number in range(1, count + 1)] + [sg.PLOT_LONGS, sg.PLOT_SHORTS]
    # The desk's measuring account: one that cannot run out (weekly_blend.MEASURE_CAPITAL).
    text = wb._CAPITAL.sub(f"initial_capital={wb.MEASURE_CAPITAL}", script, count=1)
    (ready or (lambda: None))()
    found = run_pinets_plots(text, cold, timeframe, root, titles, lead=lead, memory_mb=RUN_MEMORY_MB)
    tape = cs.Tape.from_bars(cold, root, bar_seconds=width, holes=hole_places(cold, width, root))
    signals = [_signs(found["plots"].get(title), len(cold)) for title in titles[:count]]
    states = [cs.latch(signal, int(row["window"]), tape.breaks) for signal in signals]
    longs, shorts = cs.agreement(states, int(row["need"]))
    ours = cs.run(tape, longs, shorts, row["side"], float(row["stop"]), float(row["target"]))
    differs = _same_trades(found["trades"], ours)
    if differs:
        # The engine is the judge: its trades are kept, read with the desk's hole test.
        places = {int(epoch): place for place, epoch in enumerate(tape.epochs.tolist())}
        trades = []
        for trade in found["trades"]:
            entry, leave = places.get(_epoch(trade.get("entry_time"))), places.get(_epoch(trade.get("exit_time")))
            trades.append({"in": _epoch(trade.get("entry_time")), "out": _epoch(trade.get("exit_time")),
                           "side": 1 if trade.get("side") == "long" else -1, "pnl": float(trade.get("pnl") or 0),
                           "reason": str(trade.get("exit_signal") or ""), "guessed": False,
                           "holed": bool(entry is not None and leave is not None and tape.spans_hole(entry, leave))})
    else:
        trades = ours
    clean_epoch = max(unseen_epoch, _epoch(row.get("clean_from")))
    listed_epoch = _epoch(row.get("found_through")) or int(cold[-1].epoch)
    counted = [trade for trade in trades if int(trade["in"]) >= clean_epoch]
    unseen = cs.measure(counted)
    after = cs.measure([trade for trade in counted if int(trade["in"]) > listed_epoch])
    clean_at = int(np.searchsorted(tape.epochs, clean_epoch, side="left"))
    every = cs.every_bar(tape, row["side"], float(row["stop"]), float(row["target"]), clean_at, tape.count - 1)
    even = cs.break_even(float(row["stop"]), float(row["target"]), tape.tick * tape.point, tape.commission)
    line = max(even, float(every["win"] or 0.0))
    said = cs.verdict(unseen, line)
    guessed = 100.0 * unseen["guessed"] > cs.RULES["max_guessed"] * max(1, unseen["trades"])
    if said == "held" and guessed:
        said = "not held"
    unseen["sure"] = cs.sure_win(unseen["wins"], unseen["trades"])
    for days, name in ((14, "last14"), (7, "last7")):
        since = int(cold[-1].epoch) + width - days * 86400
        part = cs.measure([trade for trade in counted if int(trade["in"]) >= since])
        unseen[name] = {"trades": part["trades"], "wins": part["wins"], "profit": part["profit"]}
    return {
        "unseen": unseen, "after": {key: after[key] for key in ("trades", "wins", "win", "profit")},
        "line": round(line, 1), "break_even": even, "every_bar": every, "verdict": said,
        "goal": bool(said == "held" and (unseen["win"] or 0) >= cs.GOAL_WIN and unseen["trades"] >= cs.GOAL_TRADES),
        "matches": not differs, "differs": differs, "bars": len(cold), "through": _stamp(int(cold[-1].epoch)),
        "guessed_too_many": bool(guessed),
        "trades": [[_stamp(int(trade["in"])), "long" if int(trade["side"]) > 0 else "short", round(float(trade["pnl"]), 2),
                    str(trade.get("reason") or ""), bool(trade.get("holed"))] for trade in counted[-SHOWN_TRADES:]],
    }


def _plain(value):
    """A value json can write: numpy numbers become Python's, and nothing else changes."""
    if isinstance(value, dict):
        return {str(key): _plain(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_plain(item) for item in value]
    if hasattr(value, "item") and not isinstance(value, (str, bytes)):
        try:
            return value.item()
        except (AttributeError, ValueError):
            return value
    return value


def _status_of(row: dict, proved: dict, now_epoch: int) -> str:
    """Where a row stands: "following" while it is too early to say, "held", "not held", or "too few trades" when the
    term ran out before it had enough."""
    said = proved["verdict"]
    if said == "too early":
        weeks = (now_epoch - _epoch(row["unseen_from"])) / (7 * 86400.0)
        return "too few trades" if weeks >= TERM_WEEKS else "following"
    return said


def _apply(row: dict, proved: dict) -> dict:
    """The row with a new proof run folded in. A new dict: the stored row is never changed in place."""
    out = dict(row)
    now_epoch = _epoch(proved["through"])
    out.update({
        "unseen": proved["unseen"], "after": proved["after"], "line": proved["line"], "break_even": proved["break_even"],
        "every_bar": proved["every_bar"], "goal": proved["goal"], "screen_matches": proved["matches"],
        "differs": proved["differs"], "bars": proved["bars"], "followed_through": proved["through"],
        "trades": proved["trades"], "guessed_too_many": proved["guessed_too_many"],
        "too_long": bool(proved["bars"] > TV_BARS),
    })
    out.pop("error", None)
    out.pop("failures", None)
    status = _status_of(row, proved, now_epoch)
    if status != out.get("status"):
        out["status"] = status
        if status in CLOSED and not out.get("closed_at"):
            out["closed_at"] = time.strftime("%Y-%m-%d %H:%M:%S")
    return out


def _failed(row: dict, error) -> dict:
    """The row after a proof run that could not be made: the error is kept, and after FAILED_PASSES in a row the row
    is closed as "could not be run", so the engine is not sent the same failing script every pass for ever."""
    out = {**row, "error": str(error)[:200], "failures": int(row.get("failures") or 0) + 1}
    if out["failures"] >= FAILED_PASSES:
        out["status"] = "could not be run"
        out["closed_at"] = time.strftime("%Y-%m-%d %H:%M:%S")
    return out


# --------------------------------------------------------------------------- one chart

def _search_apart(job: dict) -> dict:
    """One chart's search and its shuffled-day searches (confluence_search.search_job) in a process of its own: in
    the desk's own process those minutes of arithmetic slow every other thread, the price alerts among them.

    The process is the search module run as a program, with the job and the result in two files, so it starts the
    same way whatever started the desk (a pool of the multiprocessing kind ran the caller's own start-up code again
    in a test on 2026-12-14). Raises RuntimeError when the search does not finish: it is never run in the desk's own
    process instead, because a search that ran out of memory there would take the desk with it."""
    import pickle
    import subprocess
    import sys
    import tempfile

    with tempfile.TemporaryDirectory(prefix="confluence_") as folder:
        job_file, result_file = Path(folder) / "job.pickle", Path(folder) / "found.pickle"
        with open(job_file, "wb") as handle:
            pickle.dump(job, handle, protocol=pickle.HIGHEST_PROTOCOL)
        try:
            done = subprocess.run([sys.executable, "-m", "futuresfund.confluence_search", str(job_file), str(result_file)],
                                  cwd=str(Path(__file__).resolve().parent.parent), capture_output=True, text=True,
                                  timeout=SEARCH_SECONDS, check=False)
        except subprocess.TimeoutExpired as error:
            raise RuntimeError(f"it took more than {SEARCH_SECONDS // 3600} hours") from error
        except OSError as error:
            raise RuntimeError(f"its process could not be started ({error})") from error
        if done.returncode != 0 or not result_file.is_file():
            said = " ".join(str(done.stderr or "").split())[-200:]
            raise RuntimeError(f"its process ended with code {done.returncode}" + (f" ({said})" if said else ""))
        with open(result_file, "rb") as handle:
            return pickle.load(handle)


def chart_key(root: str, timeframe: str) -> str:
    return f"{root} {timeframe}"


def _open_rows(rows: dict, key: str) -> list[dict]:
    return [row for row in rows.values() if chart_key(row["root"], row["timeframe"]) == key and row.get("status") in ("following", "held")]


def _due(pool_block: dict | None, open_count: int, force: bool) -> bool:
    """Whether the chart is searched this pass: it has room for a new row and was never searched, or not for
    SEARCH_DAYS days. A chart is searched at most once a day, whatever is asked."""
    if open_count >= LIST_PER_CHART:
        return False
    searched = str((pool_block or {}).get("searched_at") or "")
    if not searched:
        return True
    try:
        age = time.time() - time.mktime(time.strptime(searched, "%Y-%m-%d %H:%M:%S"))
    except ValueError:
        return True
    return age >= (86400 if force else SEARCH_DAYS * 86400)


def search_chart(root: str, timeframe: str, year: list, versions: list[dict], left: list[dict], store: dict, when: dict,
                 state: dict, rows: dict, ready=None, keep=None) -> tuple[dict, list[dict]]:
    """Search one chart. Returns the chart's block for the table (its strategies, those left out, what the search
    tried and what shuffled days gave) and the new rows to list, each with its frozen script under "pine"."""
    import numpy as np

    width = BAR_SECONDS[timeframe]
    members, more_left = members_of(root, timeframe, versions, store, year, when, state, ready, keep)
    left = list(left) + more_left
    block = {
        "root": root, "timeframe": timeframe, "market": wb.MARKETS.get(root, root),
        "searched_at": time.strftime("%Y-%m-%d %H:%M:%S"), "through": _stamp(int(year[-1].epoch)),
        "find_from": when["find_from"], "unseen_from": when["unseen_from"],
        "members": [{"name": member["name"], "signals": member["signals"], "recall": member["recall"],
                     "weight": member["weight"], "per_trade": member["per_trade"], "repeats": member["repeats"],
                     "standing": member["standing"], "caught_up": member["caught_up"],
                     "tuned_through": member["tuned_through"]} for member in members],
        "left_out": left, "tried": 0, "passed": 0, "sets_passed": 0, "distinct": 0, "chance": None, "note": "", "pairs": [],
    }
    if len(members) < 2:
        block["note"] = "Fewer than two strategies can sit on a checklist here, so there is nothing to combine."
        return block, []
    epochs = np.asarray([int(bar.epoch) for bar in year], dtype=np.int64)
    unseen_at = int(np.searchsorted(epochs, _epoch(when["unseen_from"]), side="left"))
    find_at = int(np.searchsorted(epochs, _epoch(when["find_from"]), side="left"))
    if unseen_at - find_at < 100:
        block["note"] = "The chart has too few bars on the find days."
        return block, []
    tape = cs.Tape.from_bars(year, root, bar_seconds=width, holes=hole_places(year, width, root))
    find = (find_at, unseen_at - 1)
    block["find_first"], block["find_last"] = _stamp(int(epochs[find_at])), _stamp(int(epochs[unseen_at - 1]))
    # The smallest stop is the chart's own typical bar: inside one bar the fill is a guess (2026-12-09).
    exits = cs.exits_for(root, floor=tape.bar_dollars(*find))
    if not exits:
        block["note"] = "No stop on the desk's ladder is as large as this chart's typical bar and still under its target."
        return block, []
    signals = {member["key"]: member["signal"] for member in members}
    # Only strategies that look for the same thing share a checklist, measured on the find days alone.
    met = pairings(members, find_at, unseen_at - 1)
    block["pairs"] = [{key: pair[key] for key in ("a", "b", "same", "opposite", "agrees")} for pair in met]
    allowed = [[pair["a_key"], pair["b_key"]] for pair in met if pair["agrees"]]
    if not allowed:
        block["note"] = "No two strategies here signal the same way often enough to share a checklist."
        return block, []
    seed = int(hashlib.sha1(f"{root}|{timeframe}|{when['unseen_from']}".encode("utf-8")).hexdigest()[:8], 16)
    try:
        searched = _search_apart({
            "epochs": tape.epochs, "o": tape.o, "h": tape.h, "l": tape.l, "c": tape.c, "point": tape.point,
            "tick": tape.tick, "bar_seconds": tape.bar_seconds, "holes": hole_places(year, width, root),
            "signals": signals, "find": find, "exits": exits, "runs": NULL_RUNS, "seed": seed, "allowed": allowed,
        })
    except RuntimeError as error:
        traceback.print_exc()
        # Not searched: the chart stays due, so the next pass tries again.
        block["note"] = f"The search could not be run at {block['searched_at']}: {error}. The next pass tries again."
        block["searched_at"] = ""
        return block, []
    found, null = searched["found"], searched["null"]
    block.update({"tried": int(found["tried"]), "passed": int(found["passed"]), "sets_passed": int(found["sets_passed"]),
                  "distinct": len(found["rows"])})
    if found["rows"] and null:
        as_good = sum(1 for passed in null["passed"] if passed >= found["passed"])
        wins = [win for win in null["top_win"] if win is not None]
        top = found["rows"][:6]
        block["chance"] = {
            "runs": NULL_RUNS, "as_good": as_good, "beats": bool(as_good <= 1),
            "passed_middle": int(sorted(null["passed"])[len(null["passed"]) // 2]), "passed_most": int(max(null["passed"])),
            "top_win": round(sum(row["find"]["win"] for row in top) / len(top), 1),
            "shuffled_top_win": round(sorted(wins)[len(wins) // 2], 1) if wins else None,
        }
    by_key = {member["key"]: member for member in members}
    room = LIST_PER_CHART - len(_open_rows(rows, chart_key(root, timeframe)))
    listed, skipped = [], 0
    for candidate_row in found["rows"]:
        if len(listed) >= room:
            break
        chosen = [by_key[key] for key in candidate_row["members"]]
        key = row_key(root, timeframe, [member["key"] for member in chosen], candidate_row["need"],
                      candidate_row["window"], candidate_row["side"], candidate_row["stop"], candidate_row["target"])
        if key in rows:
            continue
        if sum(member["weight"] for member in chosen) > MAX_WEIGHT:
            skipped += 1
            continue
        try:
            pine = build_script(root, timeframe, chosen, candidate_row["need"], candidate_row["window"],
                                candidate_row["side"], candidate_row["stop"], candidate_row["target"], when)
        except (ValueError, sg.ConversionError) as error:
            block["note"] = (block["note"] + f" A checklist was left out: {error}.").strip()
            continue
        states = [cs.latch(member["signal"], candidate_row["window"], tape.breaks) for member in chosen]
        longs, shorts = cs.agreement(states, candidate_row["need"])
        year_trades = cs.run(tape, longs, shorts, candidate_row["side"], candidate_row["stop"], candidate_row["target"],
                             0, unseen_at - 1)
        year_figures = cs.measure([trade for trade in year_trades if trade["exit"] < unseen_at])
        clean = max([when["unseen_from"]] + [member["caught_up"] for member in chosen]
                    + [member["tuned_through"] for member in chosen if member["tuned_through"]])
        row = {
            "key": key, "root": root, "timeframe": timeframe, "market": wb.MARKETS.get(root, root),
            "title": f"{candidate_row['need']} of {len(chosen)}: " + " + ".join(member["name"] for member in chosen),
            "members": [{"name": member["name"], "key": member["key"], "recall": member["recall"],
                         "standing": member["standing"]} for member in chosen],
            "need": int(candidate_row["need"]), "of": len(chosen), "window": int(candidate_row["window"]),
            "side": candidate_row["side"], "stop": float(candidate_row["stop"]), "target": float(candidate_row["target"]),
            "found": {**candidate_row["find"], "from": block["find_first"], "to": block["find_last"]},
            "year": {**year_figures, "from": _stamp(int(epochs[0])), "to": block["find_last"]},
            "unseen_from": when["unseen_from"], "clean_from": clean, "found_at": time.strftime("%Y-%m-%d %H:%M:%S"),
            "found_through": _stamp(int(epochs[-1])), "script": f"{key}.pine", "status": "following",
            "chance": block["chance"], "pine": pine,
        }
        listed.append(row)
    tape.forget()
    if skipped:
        block["note"] = (block["note"] + f" {skipped} checklists were passed over: their strategies together are too "
                         "slow to run in one script.").strip()
    return block, listed


# --------------------------------------------------------------------------- running it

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


def _load() -> dict:
    """The saved table. A file that is there and cannot be read stops the pass: writing over it would lose every
    followed row and the day each was found."""
    path = result_path()
    saved = wb._read(path, {})
    if not saved and path.is_file() and path.stat().st_size > 2:
        raise RuntimeError(f"{path.name} is there and cannot be read, so the pass stops and the file is left as it is")
    saved.setdefault("rows", {})
    saved.setdefault("pools", {})
    saved.setdefault("record", {"listed": 0, "not held": 0, "too few trades": 0})
    return saved


def _count_closed(saved: dict, before: dict, after: dict) -> None:
    """Add a row that has just closed to the record, once: the row leaves the page a week later and the record is
    then all that says it was ever listed."""
    status = after.get("status")
    if status in CLOSED and before.get("status") != status:
        saved["record"][status] = int(saved["record"].get(status) or 0) + 1


def _prune(state: dict, pool: list[dict]) -> None:
    """Forget what is kept for versions the library no longer holds, and cold starts of earlier weeks."""
    live = {str(row.get("key")) for row in pool}
    for kind in ("probes", "weights"):
        if isinstance(state.get(kind), dict):
            state[kind] = {key: value for key, value in state[kind].items() if key in live}
    cold = state.get("cold")
    if isinstance(cold, dict) and cold:
        def day(key: str) -> int:
            try:
                return _epoch(str(key).rsplit("|", 1)[-1])
            except (ValueError, TypeError):
                return 0
        newest = max(day(key) for key in cold)
        state["cold"] = {key: value for key, value in cold.items()
                         if str(key).rsplit("|", 1)[0] in live and newest - day(key) <= 3 * 86400}


def _save(saved: dict, state: dict) -> None:
    with _LOCK:
        wb._write(result_path(), _plain(saved))
        wb._write(state_path(), _plain(state))


def _archive(saved: dict) -> int:
    """Move the rows closed more than CLOSED_DAYS ago, with their scripts, to a dated file in archive_confluence."""
    limit = time.time() - CLOSED_DAYS * 86400
    gone = {}
    for key, row in saved["rows"].items():
        closed = str(row.get("closed_at") or "")
        if not closed:
            continue
        try:
            if time.mktime(time.strptime(closed, "%Y-%m-%d %H:%M:%S")) > limit:
                continue
        except ValueError:
            continue
        gone[key] = row
    if not gone:
        return 0
    folder = archive_dir()
    folder.mkdir(parents=True, exist_ok=True)
    packed = {}
    for key, row in gone.items():
        script = scripts_dir() / str(row.get("script") or "")
        try:
            pine = script.read_text(encoding="utf-8")
        except OSError:
            pine = ""
        packed[key] = {**row, "pine": pine}
    target = folder / f"confluence_{time.strftime('%Y-%m-%d_%H%M%S')}.json.gz"
    with gzip.open(target, "wt", encoding="utf-8") as handle:
        json.dump(_plain(packed), handle, separators=(",", ":"))
    for key, row in gone.items():
        saved["rows"].pop(key, None)
        try:
            (scripts_dir() / str(row.get("script") or "")).unlink()
        except OSError:
            pass
    return len(gone)


def _ready(waited: dict):
    """What every engine run waits on: research not stopped, and memory above the research floor. A pass waits
    MEMORY_WAIT_SECONDS in all, then stops with what it has."""
    def ready() -> None:
        from futuresfund.engine_workers import memory_low

        board = _BOARD["board"]
        while True:
            if board is not None and getattr(board, "cancel", None) is not None and board.cancel.is_set():
                raise _Stop("research was stopped")
            if not memory_low():
                return
            if waited["seconds"] >= MEMORY_WAIT_SECONDS:
                raise _Stop("the desk's memory stayed low")
            _STATUS["step"] = "waiting for memory"
            time.sleep(30)
            waited["seconds"] += 30
    return ready


def refresh(markets: list[str] | None = None, force: bool = False) -> dict:
    """One pass: follow every kept checklist on the newest bars, then search the charts that are due, the charts
    never searched first. The table is saved after each chart, so a pass that is cut short loses one chart at most."""
    from futuresfund import research_pause
    from futuresfund.roster import ENGINE_ROOTS

    with _RUN_LOCK:
        if _STATUS["running"]:
            return {"started": False, "reason": "already running"}
        _STATUS.update({"running": True, "step": "reading the library", "done": 0, "total": 0, "current": "",
                        "started": time.strftime("%Y-%m-%d %H:%M:%S")})
    _set_status("working")
    listed_now = 0
    try:
        saved = _load()
        state = wb._read(state_path(), {})
        pool = library_pool()
        if not pool:
            raise RuntimeError("the library gave no strategies, so nothing was changed")
        _prune(state, pool)
        store = wb.fresh_trades()
        roots = [root for root in ENGINE_ROOTS if not markets or root in markets]
        charts = sorted({(row["root"], row["timeframe"]) for row in pool if row["root"] in roots and row["timeframe"] in CHARTS})
        charts += [(row["root"], row["timeframe"]) for row in saved["rows"].values()
                   if (row["root"], row["timeframe"]) not in charts and (not markets or row["root"] in markets)]
        charts = list(dict.fromkeys(charts))     # a chart with two kept rows and no library row was listed twice
        # Kept rows first, then the charts never searched, then the ones searched longest ago.
        charts.sort(key=lambda chart: (not _open_rows(saved["rows"], chart_key(*chart)),
                                       str((saved["pools"].get(chart_key(*chart)) or {}).get("searched_at") or "")))
        _STATUS.update({"step": "following and searching", "total": len(charts)})
        _post(f"Looking for checklists where two to four library strategies agree on a trade: {len(charts)} charts, "
              f"found on the {FIND_DAYS} days before the last {UNSEEN_DAYS} and judged on the bars after them, each "
              "script started cold as TradingView's date range does.", "log")
        waited = {"seconds": 0}
        ready = _ready(waited)

        def keep() -> None:
            with _LOCK:
                wb._write(state_path(), _plain(state))

        frames: dict = {}
        for root, timeframe in charts:
            key = chart_key(root, timeframe)
            _STATUS["current"] = key
            stopped = None
            try:
                year = _year(root, timeframe, frames)
                if len(year) < 200:
                    continue
                # Follow what is kept on this chart.
                for row in list(_open_rows(saved["rows"], key)):
                    if row.get("followed_through") == _stamp(int(year[-1].epoch)):
                        continue
                    try:
                        pine = (scripts_dir() / row["script"]).read_text(encoding="utf-8")
                        saved["rows"][row["key"]] = _apply(row, prove(pine, row, year, ready))
                    except _Stop:
                        raise
                    except Exception as error:
                        traceback.print_exc()
                        saved["rows"][row["key"]] = _failed(row, error)
                    _count_closed(saved, row, saved["rows"][row["key"]])
                # Search it when it has room and is due.
                open_count = len(_open_rows(saved["rows"], key))
                if not research_pause.is_paused(root) and _due(saved["pools"].get(key), open_count, force):
                    when = windows(int(year[-1].epoch))
                    picked = dict((state.get("picked") or {}).get(key) or {})
                    versions, left = pick_versions(pool, root, timeframe, store, when, picked)
                    state.setdefault("picked", {})[key] = {wb.strategy_name(row): row["key"] for row in versions}
                    block, new_rows = search_chart(root, timeframe, year, versions, left, store, when, state,
                                                   saved["rows"], ready, keep)
                    for row in new_rows:
                        pine = row.pop("pine")
                        try:
                            proved = prove(pine, row, year, ready)
                        except _Stop:
                            raise
                        except Exception as error:
                            traceback.print_exc()
                            block["note"] = (block["note"] + f" A checklist could not be run: {str(error)[:160]}.").strip()
                            continue
                        scripts_dir().mkdir(parents=True, exist_ok=True)
                        write_text(scripts_dir() / row["script"], pine)
                        saved["rows"][row["key"]] = _apply(row, proved)
                        saved["record"]["listed"] = int(saved["record"].get("listed") or 0) + 1
                        # A row with ten unseen trades already may fail the day it is listed: that counts too.
                        _count_closed(saved, row, saved["rows"][row["key"]])
                        listed_now += 1
                    saved["pools"][key] = block
            except _Stop as stop:
                stopped = stop      # what this chart had done is saved below, then the pass ends
            except Exception:
                traceback.print_exc()
            finally:
                _STATUS["done"] += 1
            _archive(saved)
            saved["computed_at"] = time.strftime("%Y-%m-%d %H:%M:%S")
            saved["rules"] = rules()
            _save(saved, state)
            if stopped is not None:
                raise stopped
        _post(" ".join(lines(view())))
        return {"started": True, "listed": listed_now}
    except _Stop as stop:
        _post(f"The confluence pass stopped early: {stop}. What it had done is kept.", "log")
        return {"started": True, "listed": listed_now, "stopped": str(stop)}
    except Exception as error:
        _post(f"The confluence search stopped: {error}", "error")
        raise
    finally:
        _STATUS.update({"running": False, "step": "", "current": "", "finished": time.strftime("%Y-%m-%d %H:%M:%S")})
        _set_status("idle")


def refresh_in_background() -> dict:
    if _STATUS["running"]:
        return {"started": False, **status()}
    threading.Thread(target=_safe_refresh, daemon=True, name="confluence").start()
    return {"started": True}


def _safe_refresh() -> None:
    try:
        refresh()
    except Exception:
        traceback.print_exc()


def supervise(board=None) -> None:
    """The Confluence researcher works on its own: an hour after the desk starts, then every six hours."""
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

    threading.Thread(target=loop, daemon=True, name="confluence-supervisor").start()


def status() -> dict:
    return dict(_STATUS)


def view() -> dict:
    """The table for the page: every kept checklist in the order it was listed, each chart's strategies and what its
    search tried, the record of every row ever listed, the rules and the status."""
    saved = wb._read(result_path(), {})
    rows = sorted((saved.get("rows") or {}).values(), key=lambda row: str(row.get("found_at") or ""))
    record = dict(saved.get("record") or {})
    record["held"] = sum(1 for row in rows if row.get("status") == "held")
    record["following"] = sum(1 for row in rows if row.get("status") == "following")
    pools = sorted((saved.get("pools") or {}).values(), key=lambda block: (str(block.get("market")), str(block.get("timeframe"))))
    return {"computed_at": saved.get("computed_at") or "", "rows": rows, "pools": pools, "record": record,
            "rules": saved.get("rules") or rules(), "status": status()}


def script(key: str) -> dict | None:
    """A kept checklist's script, exactly as the desk ran it, with how to check it on TradingView."""
    saved = wb._read(result_path(), {})
    row = (saved.get("rows") or {}).get(str(key))
    if not isinstance(row, dict):
        return None
    try:
        pine = (scripts_dir() / str(row.get("script") or "")).read_text(encoding="utf-8")
    except OSError:
        return None
    start = str(row.get("unseen_from") or "")[:10]
    unseen = row.get("unseen") or {}
    note = (f"TradingView check: {row['root']}1! on the {row['timeframe']} chart only, Strategy Tester date range from "
            f"{start}: the desk ran this script started cold on {start}, as that range does, and counts the trades "
            f"entered from {str(row.get('clean_from') or start)[:16]} on. There it took {unseen.get('trades', 0)} trades "
            f"and won {unseen.get('wins', 0)}. The checklist was chosen on the 90 days before {start}; that is not a test.")
    if row.get("too_long"):
        note += f" The range is now {row.get('bars')} bars, which may be more than a TradingView chart holds."
    return {"title": f"Confluence {row['root']} {row['timeframe']}: {row['title']}", "pine": pine, "note": note,
            "side": row.get("side")}


# --------------------------------------------------------------------------- words

def lines(found: dict | None = None) -> list[str]:
    found = view() if found is None else found
    if not found.get("computed_at"):
        return ["Confluence researcher: the first pass has not finished yet."]
    rows = found.get("rows") or []
    record = found.get("record") or {}
    out = [f"Confluence checklists as of {found['computed_at']}: {len(rows)} on the page, {record.get('held', 0)} held "
           f"on unseen bars, {record.get('following', 0)} too early to say; {record.get('listed', 0)} listed in all, "
           f"{record.get('not held', 0)} did not hold."]
    if record.get("could not be run"):
        out[0] += f" {record['could not be run']} could not be run and were closed."
    for row in rows:
        if row.get("status") != "held":
            continue
        unseen = row.get("unseen") or {}
        out.append(f"{row['market']} {row['timeframe']}, {row['title']}: {unseen.get('wins', 0)} of {unseen.get('trades', 0)} "
                   f"won since {str(row.get('clean_from') or '')[:10]}, ${float(unseen.get('profit') or 0):,.0f}.")
    beaten = [block for block in found.get("pools") or [] if (block.get("chance") or {}).get("beats")]
    out.append(f"{len(beaten)} of {len(found.get('pools') or [])} charts' searches did better than shuffled days.")
    return out
