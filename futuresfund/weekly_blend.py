"""Weekly blends: strategies the desk has backtested, run together, that made money every week (owner, 2026-11-16).

A workflow of its own. It does not touch research, the proving stages, the $120,000 acceptance bar, the
learning folder, filing, or the account mix and steady mix tables. It reads what research already found.

1. Candidates. Every strategy the desk backtested on a year that made money on its own, on any chart and
   instrument, filed or not: the strategy library, the one-year list, and each research note's best year
   result (researchNotes/*.json, and the notes kept aside before the 2026-11-15 restart). Each is rerun once
   on the bars and settings it was tested on, and its trades are kept per contract in
   researchNotes/weekly_blend_trades.json (measure_missing). A candidate counts only if its trades at its
   smallest size made money.
2. Blends. Every mix of 2 to 4 candidates, one for each instrument (a micro and its full-size contract are one
   instrument, so a blend never has two strategies on one instrument), at the smallest size of each (one micro;
   a full-size chart's trades counted on its micro). A blend is kept when every PERIOD_WEEKS-week stretch in a
   row made money (owner, 2026-11-16: every 2 weeks, not every week). A week in which no member traded (a
   holiday, a data gap) counts as $0 and is shown as quiet. A near miss is tried again at other size mixes
   (3 MGC to 1 MNQ, for example), and a mix that makes every stretch money is kept with its sizes. The most
   consistent blends come first (owner: consistency is the key): every week up, then the share of weeks up.
3. Sizes and the accounts. The best SIZED_LIMIT kept blends are sized for each account: each member steps up
   from one micro through its micros to full-size contracts (a micro chart steps through its own contracts)
   while every week still makes money, the drawdown and the worst day stay inside the account's limits, and
   the contracts stay inside the account's maximum (a micro is a tenth). Then every session day is tried as
   a start: the 50k account breaches when the balance, open trades at their worst, touches the floor $2,000
   under its highest point with open profit counted, a floor that stops at +$600 once the balance reaches
   +$2,600; the 100k account breaches at $3,500 under its highest end-of-day balance, a floor that stops at
   -$500 once that balance reaches +$3,000. A sized blend that breaches steps a member down until it stops,
   or keeps the breach count when even the smallest sizes breach.
4. Ranked: no breach first, then the most weeks at the goal ($250 a week for each strategy in the blend;
   more is better and has no upper limit), then the highest average week, then the highest smallest week.

The trades are judged trade by trade, the cautious way: every open trade at its worst price at the same
moment, and the 50k high point taken from each trade's best open profit. The desk's daily close keeps every
script flat from 4:00pm to 6:00pm, so each session day starts with nothing open, which is what lets every
start day be read from one pass over the trades.
"""

from __future__ import annotations

import hashlib
import heapq
import json
import os
import re
import threading
import time
import traceback
from datetime import date, datetime, timedelta
from itertools import combinations, product
from pathlib import Path

# The owner's target for a weekly blend (2026-11-27): "over 80% wins and over 40,000 on 2000 draw down".
TARGET = {"win_rate": 80.0, "profit": 40000.0, "drawdown": 2000.0}
# A blend is listed only when it makes at least this much a week on average: its profit over every calendar week
# it covers, quiet weeks included (owner, 2026-11-28: "do not add a weekly blend that makes less than 3000 a week").
MIN_PER_WEEK = 3000.0
GOAL_PER_STRATEGY = 250.0      # dollars a week for each strategy in a blend: the floor to aim for, never a cap
# Recent weeks only (owner, 2026-11-28: "no weekly blend should be testing an entire year. it is called a weekly blend
# because it is for a week. recent weeks only 4 weeks and 2 weeks is just a gauge for testing the last week"). The year
# is research's gate: a strategy is only a candidate because it made money on its year. Blends, sizing, limits, the
# floor and the ranking all read the last WINDOW_WEEKS weeks of each strategy's latest rerun (recent_store).
WINDOW_WEEKS = 4
LAST_WEEK_DAYS = 7             # the last week: the last 7 days of the window, the gauge the owner reads on TradingView
MIN_TRADES_WINDOW = 4          # a strategy took at least this many trades in the window
# The purpose (owner, 2026-11-29): "not to be profitable over the last 4 weeks, but to trade at a high rate according to
# the recent market conditions based on a strategy that has been profitable over the last year. if it has a bad week 3
# weeks ago but the last week has a 100% win rate then that strategy is good from a weekly blend point of view."
# So the year is the entry ticket (research's test, never run again here), the last week's win rate is the test, and
# the last 2 and 4 weeks are gauges shown beside it that never drop a strategy or a blend.
WIN_LINE = 80.0                # a strategy is in for the week when its version won this share of last week's trades
MIN_LAST_WEEK_TRADES = 3       # on at least this many trades (the owner's example had 3)
POOL_PER_MARKET = 6            # the best versions on each instrument that go into the week's blends
VERSIONS = ("both", "short", "long", "trend")
STALE_DAYS = 3                 # a strategy whose rerun ends more than this many days before the newest is left out
MIN_WEEKS = 3                  # a blend is judged on at least this many weeks it was tested on together
MIN_MEMBERS = 2
MAX_MEMBERS = 4
SIZED_LIMIT = 150              # kept blends sized for the accounts, the most consistent first
# A kept blend that fits neither account at its smallest sizes does not take a place: the sizing goes on down the kept
# list until each account has SIZED_LIMIT blends that fit, trying at most this many (2026-11-19: one-contract SI blends,
# $5,000 a point, filled every place and left both tables empty).
SIZED_TRIES = 1500
PERIOD_WEEKS = 2               # a blend is kept when every stretch of this many weeks in a row made money (owner, 2026-11-16)
NEAR_MISS = 3                  # losing stretches at one micro each that another size mix may still cover
NEAR_LIMIT = 3000              # near misses tried at other size mixes, the nearest first
MIX_LIMITS = {2: 10, 3: 6, 4: 4}   # the largest size of a member in a mix, in one-micro units: 10 to 1, 6 to 1, 4 to 1
SHOWN = 100                    # rows kept for each account
KEPT_LIMIT = 200000            # kept blends remembered, the most consistent first
SESSIONS_A_YEAR = 252.0
REFRESH_SECONDS = 3600        # the Blend researcher looks again every hour (owner, 2026-12-02: keep up with the day)
BOOT_DELAY_SECONDS = 300

# The owner's two accounts (owner, 2026-11-15/16). The desk once also capped a blend's worst day at a quarter of the
# trail ($875 / $500); the owner removed that on 2026-11-28 ("there is a limit in place that we do not want"). What
# holds now: the drawdown he sets on the page, the account's trail (checked from every start day), its contract
# limit, and no strategy whose stop risks more than STOP_CAP on one trade. The drawdown is $2,000 on both since
# 2026-11-27 (owner: "over 40,000 on 2000 draw down"); the start-day breach check still reports the 50k trail.
ACCOUNTS = {
    "100k": {
        "label": "100k", "size": 100000, "trail": 3500.0, "lock_at": 3000.0, "open_profit": False, "end_of_day": True,
        "target": 6000.0, "drawdown": 2000.0, "worst_day": None, "worst_week": None,
    },
    "50k": {
        "label": "50k", "size": 50000, "trail": 2000.0, "lock_at": 2600.0, "open_profit": True, "end_of_day": False,
        "target": None, "drawdown": 2000.0, "worst_day": None, "worst_week": None,
    },
}
_BUILT_IN_DRAWDOWN = {name: rule["drawdown"] for name, rule in ACCOUNTS.items()}
# The owner sets each account's drawdown on the Weekly blends page (2026-11-28). It is kept beside the book, outside
# the code, and read at the start of every blend run.
DRAWDOWN_RANGE = (100.0, 100_000.0)
_SETTINGS_CACHE: dict = {}


def settings_path() -> Path:
    from futuresfund.book import BOOK_PATH

    return Path(BOOK_PATH).parent / "weekly_blend_settings.json"


def blend_settings() -> dict:
    """{"drawdown": {account: dollars}} as saved on the page; an account never saved keeps its built-in drawdown.
    On the desk's shared folder a file being replaced looks missing for a moment, so a read is retried and then
    the last good copy is used."""
    path = settings_path()
    saved = _SETTINGS_CACHE.get(str(path))
    for _attempt in range(8):
        try:
            saved = json.loads(path.read_text(encoding="utf-8"))
            _SETTINGS_CACHE[str(path)] = saved
            break
        except (OSError, ValueError):
            time.sleep(0.05)
    saved = saved if isinstance(saved, dict) else {}
    chosen = saved.get("drawdown") if isinstance(saved.get("drawdown"), dict) else {}
    out = {}
    for name, rule in ACCOUNTS.items():
        try:
            value = float(chosen[name])
        except (KeyError, TypeError, ValueError):
            value = _BUILT_IN_DRAWDOWN[name]
        out[name] = value
    return {"drawdown": out, "changed_at": saved.get("changed_at") or ""}


def apply_settings() -> dict:
    """Put the saved drawdowns on the accounts before a run."""
    chosen = blend_settings()
    for name, value in chosen["drawdown"].items():
        ACCOUNTS[name]["drawdown"] = value
    return chosen


def save_settings(drawdown: dict) -> dict:
    """Save the drawdown for one or more accounts from the page."""
    current = blend_settings()["drawdown"]
    for name, value in (drawdown or {}).items():
        if name not in ACCOUNTS:
            raise ValueError(f"There is no {name} account here.")
        try:
            number = float(value)
        except (TypeError, ValueError):
            raise ValueError(f"The {name} drawdown must be a dollar amount.") from None
        low, high = DRAWDOWN_RANGE
        if not low <= number <= high:
            raise ValueError(f"The {name} drawdown must be between ${low:,.0f} and ${high:,.0f}.")
        current[name] = round(number, 2)
    path = settings_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    data = {"drawdown": current, "changed_at": time.strftime("%Y-%m-%d %H:%M:%S")}
    temp = path.with_name(path.name + ".tmp")
    temp.write_text(json.dumps(data, indent=1), encoding="utf-8")
    os.replace(temp, path)
    _SETTINGS_CACHE[str(path)] = data
    apply_settings()
    return blend_settings()


# A strategy on its own (the account-grade guide, by week). Tightened once the table shows what is reachable.
WEEKS_UP_SHARE = 60.0
RECENT_WEEKS = 6
MIN_PROFIT_FACTOR = 1.3
MIN_TRADES_A_YEAR = 50

GUIDELINES = [
    "Recent weeks only: a blend is judged on its strategies' last 4 weeks, with the last 2 weeks and the last week as the "
    "gauges. The year is research's test, and a strategy is here only because it passed it; the blends never test it again.",
    "Get the most out of the market now, at a very high win rate: the most a week over the last 4 weeks, with the win rate "
    "counted heavily.",
    "Consistency is the key: look for strategies that make money every week, or at least every two weeks. A blend usually has one strategy going for big wins and steadier ones that cover its losses.",
    "Start from a strategy that already makes money on its own. The job is weeks of $250 or more for each strategy, not rescuing a losing script.",
    "$250 a week is the least to aim for, not a target to stop at. Push each strategy's profit as high as it will go.",
    "Set the stop and the target to whatever the strategy needs to reach the profit goal. There is no limit on what one trade risks.",
    "A blend runs on one account, so its strategies are judged together as one result: the worst week, the worst day, the drawdown and no breach of the 50k or 100k trail on any start day are the blend's, never one strategy's alone.",
    "Change input values only. Each script keeps its own exit, and no entry filter is added.",
    "Split a strategy by side when one side carries it: a strategy whose longs lost while its shorts made money (or the "
    "other way) is also measured as a shorts-only (or longs-only) copy, with the desk side switch's Trade side set to "
    "that side. The copy competes like any other strategy, and its script is handed out with that side set.",
    "One strategy for each instrument, on 2 to 4 instruments. A micro and its full-size contract are the same instrument (MNQ is NQ, MGC is GC), so a blend never holds two strategies on one instrument.",
    "Every instrument is in contention: full-size ES, NQ, YM and GC as well as the micros.",
    "A strategy whose losing weeks fall on different dates from the other members' is worth more than a bigger earner that loses the same weeks. Say which weeks it covers.",
    "Report each result by week: the weeks up, the share of weeks at $250 or more, the smallest and the worst week, and the breach count on both accounts.",
]

_LOCK = threading.Lock()          # the files
_RUN_LOCK = threading.Lock()      # one refresh at a time
_STATUS = {"running": False, "step": "", "done": 0, "total": 0, "current": "", "started": "", "finished": ""}
_SUPERVISED = {"on": False}


# --------------------------------------------------------------------------- files

def _notes() -> Path:
    from futuresfund.learn import NOTES

    return NOTES


def trades_path() -> Path:
    return _notes() / "weekly_blend_trades.json"


def result_path() -> Path:
    return _notes() / "weekly_blends.json"


def deleted_path() -> Path:
    return _notes() / "weekly_blend_deleted.json"


# The stores read once per change: a 50 MB trade store was parsed on every page view and every measurement (owner,
# 2026-12-11: "the scripts take a really long time to load"). A file is parsed again only when its size or time changes.
_FILES: dict[str, tuple[tuple, object]] = {}
_FILES_LOCK = threading.Lock()


def _file_mark(path: Path):
    try:
        found = os.stat(path)
    except OSError:
        return None
    return (found.st_mtime_ns, found.st_size)


def _read(path: Path, default):
    mark = _file_mark(path)
    if mark is None:
        return default
    name = str(path)
    with _FILES_LOCK:
        kept = _FILES.get(name)
    if kept is None or kept[0] != mark:
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return default
        if not isinstance(data, type(default)):
            return default
        with _FILES_LOCK:
            _FILES[name] = (mark, data)
    else:
        data = kept[1]
    # The top level is the caller's own; the entries are shared, and every caller that changes one writes the store.
    return dict(data) if isinstance(data, dict) else list(data)


def _write(path: Path, data) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(path.name + ".tmp")
    temp.write_text(json.dumps(data, separators=(",", ":"), sort_keys=True), encoding="utf-8")
    os.replace(temp, path)
    with _FILES_LOCK:
        _FILES[str(path)] = (_file_mark(path), dict(data) if isinstance(data, dict) else list(data))


def prune_store(path: Path, keep: set[str], label: str) -> dict:
    """Move the store's entries for strategies no longer measured to a dated gzip in researchNotes/archive_trades,
    so the store holds only the current pool (owner, 2026-12-11: 3,328 entries, 643 current, 51 MB; the old ones
    were read and written on every measurement). Returns the counts."""
    import gzip

    store = _read(path, {})
    gone = {key: entry for key, entry in store.items() if key not in keep}
    if not gone:
        return {"kept": len(store), "archived": 0}
    folder = path.parent / "archive_trades"
    folder.mkdir(parents=True, exist_ok=True)
    target = folder / f"{label}_{time.strftime('%Y-%m-%d_%H%M%S')}.json.gz"
    with gzip.open(target, "wt", encoding="utf-8") as handle:
        json.dump(gone, handle, separators=(",", ":"))
    _write(path, {key: entry for key, entry in store.items() if key in keep})
    return {"kept": len(store) - len(gone), "archived": len(gone), "file": str(target)}


def prune_trades() -> dict:
    """Keep this store to the strategies the blends measure now."""
    pool = {row["key"] for row in candidates(fresh_trades(), with_sides=False)}
    return prune_store(trades_path(), pool, "weekly_blend_trades")


def load_trades() -> dict:
    return _read(trades_path(), {})


def fresh_trades() -> dict:
    """Each strategy's newest rerun: this store's, or the Trend researcher's daily rerun when it runs further
    (owner, 2026-11-20: most of this store stopped at Oct 30 to Nov 3). Read only; no extra reruns."""
    from futuresfund.trend_blend import load_trades as trend_trades

    store = dict(load_trades())
    for key, entry in trend_trades().items():
        if not isinstance(entry, dict) or entry.get("error") or not entry.get("trades"):
            continue
        mine = store.get(key)
        if not isinstance(mine, dict) or mine.get("error") or not mine.get("trades")                 or str(entry.get("through") or "") > str(mine.get("through") or ""):
            store[key] = entry
    return store


def recent_store(store: dict, weeks: int | None = None) -> dict:
    """Each strategy's trades of the last `weeks` weeks (WINDOW_WEEKS), up to the newest bar any rerun has. A strategy
    whose rerun stopped more than STALE_DAYS before that is kept out with the reason. None for weeks keeps the store."""
    weeks = WINDOW_WEEKS if weeks is None else weeks
    if not weeks:
        return store
    ends = [_epoch_of(e.get("through")) for e in store.values() if isinstance(e, dict) and e.get("trades")]
    ends = [e for e in ends if e]
    if not ends:
        return store
    newest = max(ends)
    start = _stamp(newest - weeks * 7 * 86400)
    out = {}
    for key, entry in store.items():
        if not isinstance(entry, dict) or entry.get("error") or not entry.get("trades"):
            out[key] = entry
            continue
        through = _epoch_of(entry.get("through")) or 0
        if newest - through > STALE_DAYS * 86400:
            out[key] = {**entry, "trades": [], "error": f"its rerun ends {entry.get('through')}, before the last {weeks} weeks"}
            continue
        recent = [t for t in entry["trades"] if str(t.get("in") or "") >= start]
        out[key] = {**entry, "trades": recent, "from": start, "count": len(recent),
                    **({} if recent else {"error": f"no trades in the last {weeks} weeks"})}
    return out


def distinct(pool_rows: list[dict], store: dict) -> list[dict]:
    """The candidates once each: two that took exactly the same trades are the same strategy listed twice (the
    library and a research note, or an input that changes nothing), so the first listed is kept."""
    seen, out = set(), []
    for row in pool_rows:
        entry = store.get(row["key"])
        trades = entry.get("trades") if isinstance(entry, dict) else None
        if trades:
            mark = (row["root"], row["timeframe"],
                    tuple((t.get("in"), t.get("out"), round(float(t.get("pnl") or 0), 2)) for t in trades))
            if mark in seen:
                continue
            seen.add(mark)
        out.append(row)
    return out


# A strategy is in at most this many of the shown blends, so one strong member does not fill the table
# (owner, 2026-11-20: one GC strategy was in 99 of the 100 weekly blends).
MEMBER_CAP = 10


def spread(top: list[tuple], limit: int, cap: int) -> list[tuple]:
    """The best screened (score, group) pairs, best first, with no strategy in more than `cap` of them, so the blends
    that are sized are not all built around one member."""
    used, out = {}, []
    for score, group in sorted(top, reverse=True):
        if any(used.get(i, 0) >= cap for i in group):
            continue
        for i in group:
            used[i] = used.get(i, 0) + 1
        out.append((score, group))
        if len(out) >= limit:
            break
    return out


def capped(rows: list[dict], cap: int, limit: int | None = None) -> list[dict]:
    """Rows in their order, skipping one whose member is already in `cap` rows above it."""
    used, out = {}, []
    for row in rows:
        keys = [m.get("key") for m in row.get("members", [])]
        if any(used.get(k, 0) >= cap for k in keys):
            continue
        for k in keys:
            used[k] = used.get(k, 0) + 1
        out.append(row)
        if limit is not None and len(out) >= limit:
            break
    return out


def deleted() -> list[str]:
    return [str(key) for key in _read(deleted_path(), [])]


def delete_blend(key: str) -> bool:
    """Hide one blend from the table and from later runs. Nothing else is removed."""
    key = str(key or "").strip()
    if not key:
        return False
    with _LOCK:
        gone = deleted()
        if key not in gone:
            gone.append(key)
            _write(deleted_path(), gone)
    return True


# --------------------------------------------------------------------------- candidates

MARKETS = {
    "NQ": "Nasdaq", "MNQ": "Nasdaq", "ES": "S&P 500", "MES": "S&P 500", "YM": "Dow", "MYM": "Dow",
    "GC": "Gold", "MGC": "Gold", "RTY": "Russell", "M2K": "Russell", "CL": "Oil", "MCL": "Oil",
    "HG": "Copper", "MHG": "Copper",
}


def _root(text) -> str:
    return str(text or "").upper().replace("1!", "").replace("2!", "").strip()


def candidate_key(source_sha, file, root, timeframe, params) -> str:
    text = json.dumps([str(source_sha or file or ""), root, timeframe, params or {}], sort_keys=True, default=str)
    return hashlib.sha1(text.encode("utf-8")).hexdigest()[:16]


def _candidate(title, file, root, timeframe, params, source_sha, tested_from, tested_through, profit, source) -> dict:
    root = _root(root)
    return {
        "key": candidate_key(source_sha, file, root, timeframe, params),
        "title": str(title or file or "Untitled").split(" — ")[0].strip(),
        "file": str(file or ""), "root": root, "timeframe": str(timeframe or ""),
        "market": MARKETS.get(root, root), "params": dict(params or {}), "source_sha": str(source_sha or ""),
        "tested_from": str(tested_from or ""), "tested_through": str(tested_through or ""),
        "noted_profit": profit, "source": source,
    }


def _year_best(chart: dict) -> dict | None:
    """A research note's best result on one chart when it ran the year search and made money."""
    if not isinstance(chart, dict) or chart.get("error") or chart.get("blocked"):
        return None
    best = chart.get("best")
    if not isinstance(best, dict) or best.get("error") or best.get("fatal"):
        return None
    stages = chart.get("stages") if isinstance(chart.get("stages"), dict) else {}
    try:
        days = float(best.get("days") or 0)
        profit = float(best.get("net_profit") or 0)
    except (TypeError, ValueError):
        return None
    if not ("365" in stages or 365 in stages or days >= 200):
        return None
    return best if profit > 0 else None


# Each research note's candidates, kept by the file's time and size: a note holds every trial of every chart (up to
# 32 MB) and parsing them all took 82 seconds on the desk for one click on a script (owner, 2026-12-11).
_NOTE_ROWS: dict[str, tuple[tuple, list[dict]]] = {}
_NOTE_ROWS_LOCK = threading.Lock()


def note_candidates(folder: Path, source: str) -> list[dict]:
    out = []
    for path in sorted(folder.glob("*.json")):
        mark = _file_mark(path)
        if mark is None:
            continue
        name = f"{path}|{source}"
        with _NOTE_ROWS_LOCK:
            kept = _NOTE_ROWS.get(name)
        if kept is not None and kept[0] == mark:
            out.extend(dict(row) for row in kept[1])
            continue
        rows = _note_rows(path, source)
        with _NOTE_ROWS_LOCK:
            _NOTE_ROWS[name] = (mark, rows)
        out.extend(dict(row) for row in rows)
    return out


def _note_rows(path: Path, source: str) -> list[dict]:
    out: list[dict] = []
    try:
        notes = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return out
    if not isinstance(notes, dict) or not isinstance(notes.get("instruments"), dict):
        return out
    for root, record in notes["instruments"].items():
        charts = record.get("charts") if isinstance(record, dict) else None
        if not isinstance(charts, dict):
            continue
        for timeframe, chart in charts.items():
            best = _year_best(chart)
            if best is None:
                continue
            out.append(_candidate(
                notes.get("title") or notes.get("file"), notes.get("file"), best.get("contract") or root, timeframe,
                best.get("params"), best.get("source_sha"), best.get("tested_from"), best.get("tested_through"),
                best.get("net_profit"), source,
            ))
    return out


# Strategies the owner keeps out of every blend (owner, 2026-11-20: AIO Toolkit's ATR value is too large for TradingView).
NOT_IN_BLENDS = {"aio toolkit"}
# Markets taken off the desk (owner, 2026-12-02: "remove cattle, feeder cattle and natural gas. our scripts do not
# work on them"). Their old results stay in the notes but no blend holds them.
ROOTS_OFF_DESK = {"LE", "GF", "NG", "MNG"}


OWNER_SETS = "owner_blends"
OWNER_SOURCE = "Owner's set"


def owner_dir() -> Path:
    """researchNotes/owner_blends: one folder per set the owner hands the desk, each with set.json and its scripts."""
    return _notes() / OWNER_SETS


def owner_sets(folder: Path | None = None) -> list[dict]:
    """The owner's own blends (owner, 2026-11-25: four shorts-only scripts, GC, NQ, SI and YM 5m, that won most of
    their trades). set.json: {"name", "added", "note", "members": [{"file", "root", "timeframe", "title"}]}."""
    folder = owner_dir() if folder is None else folder
    out = []
    if not folder.is_dir():
        return out
    for path in sorted(folder.iterdir()):
        found = _read(path / "set.json", {}) if path.is_dir() else None
        if not isinstance(found, dict) or not isinstance(found.get("members"), list):
            continue
        members = []
        for member in found["members"]:
            script = path / str(member.get("file") or "")
            if not script.is_file():
                continue
            members.append({**member, "path": str(script)})
        if members:
            out.append({**found, "folder": path.name, "name": str(found.get("name") or path.name), "members": members})
    return out


_WRITTEN_STOP = re.compile(r"^\s*stop_dollars\s*=\s*input\.(?:int|float)\(\s*([0-9.]+)", re.M)


def owner_candidates(folder: Path | None = None) -> list[dict]:
    """Each script in the owner's sets as a candidate. It runs as written: its own values, sides, costs and exits,
    as the owner backtested it on TradingView. Its key follows the script's text, so an edited script is rerun."""
    out = []
    for found in owner_sets(folder):
        for member in found["members"]:
            text = Path(member["path"]).read_text(encoding="utf-8")
            sha = hashlib.sha1(text.encode("utf-8")).hexdigest()[:16]
            row = _candidate(member.get("title") or Path(member["path"]).stem, Path(member["path"]).name,
                             member.get("root"), member.get("timeframe"), {}, sha, "", "", None,
                             f"{OWNER_SOURCE}: {found['name']}")
            row.update({"pine_path": member["path"], "as_written": True, "owner_set": found["name"]})
            # The dollar stop the script sets, for the risk each member shows (the script is not changed).
            stop = _WRITTEN_STOP.search(text)
            if stop:
                row["written_stop"] = float(stop.group(1))
            out.append(row)
    return out


def run_text(candidate: dict, pine: str | None = None) -> str:
    """The script exactly as the desk runs it: an owner's script as written; any other with its settings filled in,
    the desk's costs and the 16:00-18:00 flat added."""
    from futuresfund.backtrader_engine import script_as_run
    from futuresfund.learn import _with_contract_point

    pine = _script_for(candidate) if pine is None else pine
    root = candidate["root"]
    if candidate.get("as_written"):
        return script_as_run(pine, None, root, as_written=True)
    return script_as_run(pine, _with_contract_point(dict(candidate.get("params") or {}), root), root)


# The backtest account the desk measures with. A script's own initial_capital (often 50,000) runs out when the year
# before the recent weeks lost money, and the engine then takes no more trades: the owner's NQ 5m shorts-only script
# lost about $48,500 by May and showed no trade since, while TradingView's last 7 days had 7 of 9 won
# (2026-11-25). Each trade is one contract either way, so only the account size changes, not a trade.
MEASURE_CAPITAL = 100_000_000
_CAPITAL = re.compile(r"initial_capital\s*=\s*[0-9_.eE+]+")


def measure_text(candidate: dict, pine: str | None = None, side: str | None = None, trend: dict | None = None) -> str:
    """The copy the desk measures: run_text on the side asked for (a one-side copy's own side when none is asked),
    with a backtest account that cannot run out."""
    side = side or candidate.get("side")
    if candidate.get("as_written"):
        # The owner's own script runs as written: only TradingView's own one-side rule is added, as it is handed back.
        text = on_side(run_text(candidate, pine), side if side in SIDES else None)
    else:
        text, _note = with_side(run_text(candidate, pine), side, trend)
    return _CAPITAL.sub(f"initial_capital={MEASURE_CAPITAL}", text, count=1)


def with_side(pine: str, side: str | None, trend: dict | None = None) -> tuple[str, str | None]:
    """The script on one side, or with the trend, through the desk side switch (owner, 2026-11-28).

    Returns the script and None, or, when the switch cannot guard every entry, the script on the one side through
    TradingView's own rule (on_side) and the reason. With the trend has no such fallback: it raises SwitchError."""
    from futuresfund import side_switch

    if side not in side_switch.SIDES or side == "both":
        return pine, None
    try:
        return side_switch.add(pine, side, trend), None
    except side_switch.SwitchError as error:
        if side == "trend":
            raise
        return on_side(pine, side), str(error)


def candidates(store: dict | None = None, with_sides: bool = True) -> list[dict]:
    """Every profitable backtested strategy, once each: the owner's own sets first, then the library, the one-year
    list and the notes. A strategy with a lookback past TradingView's 5,000 bars is left out: it cannot run there.

    With with_sides, a strategy whose longs lost while its shorts made money (or the other way) also comes as a
    one-side copy (side_copies), judged from its kept trades in store (fresh_trades when not given)."""
    from futuresfund import library
    from futuresfund.research_rules import over_lookback

    found: list[dict] = []
    try:
        found += owner_candidates()
    except Exception:
        import traceback

        traceback.print_exc()
    for rows, source in ((library._rows(), "Strategy library"), (library._untested_rows(), "One-year list")):
        for row in rows:
            try:
                if float(row.get("net_profit") or 0) <= 0:
                    continue
            except (TypeError, ValueError):
                continue
            found.append(_candidate(
                row.get("title"), row.get("file"), row.get("contract") or row.get("instrument"), row.get("timeframe"),
                row.get("params"), row.get("source_sha"), row.get("tested_from"), row.get("tested_through"),
                row.get("net_profit"), source,
            ))
    notes = _notes()
    found += note_candidates(notes, "Research notes")
    if (notes / "before_repair").is_dir():
        found += note_candidates(notes / "before_repair", "Research notes before the 2026-11-15 restart")
    seen, out = set(), []
    for row in found:
        if row["key"] in seen or not row["root"] or not row["timeframe"]:
            continue
        if row["root"] in ROOTS_OFF_DESK:
            continue
        if str(row.get("title") or "").strip().lower() in NOT_IN_BLENDS or over_lookback(row.get("params")):
            continue
        seen.add(row["key"])
        out.append(row)
    return out


# --------------------------------------------------------------------------- one-side copies (owner, 2026-11-28)

# "have the researchers consider dividing the scripts up into ones that only take shorts or only take longs for the
# weekly blends" (owner, 2026-11-28). A strategy whose longs lost money while its shorts made money over its measured
# year (or the other way) is also measured as a copy that takes only its winning side, with the desk side switch
# (side_switch.py) set to that side. The copy competes like any other strategy; one strategy per instrument still holds.
SIDE_COPY_MIN_TRADES = 4        # the winning side took at least this many trades in the recent weeks


def side_copy_key(key: str, side: str) -> str:
    return f"{key}:{side}"


def side_copies(pool: list[dict], store: dict) -> list[dict]:
    """The one-side copies worth measuring: the side that made money when the other side lost."""
    from futuresfund.side_switch import WORDS

    out = []
    for cand in pool:
        if cand.get("as_written") or cand.get("side"):
            continue
        entry = store.get(cand["key"])
        trades = entry.get("trades") if isinstance(entry, dict) and not entry.get("error") else None
        if not trades or not all(t.get("side") in ("long", "short") for t in trades):
            continue
        made = {"long": [0.0, 0], "short": [0.0, 0]}
        for t in trades:
            made[t["side"]][0] += float(t.get("pnl") or 0)
            made[t["side"]][1] += 1
        for side, other in (("long", "short"), ("short", "long")):
            if made[side][0] > 0 and made[other][0] < 0 and made[side][1] >= SIDE_COPY_MIN_TRADES:
                out.append({**cand, "key": side_copy_key(cand["key"], side), "side": side, "side_of": cand["key"],
                            "title": f"{cand['title']} ({WORDS[side]})"})
    return out


# --------------------------------------------------------------------------- measuring

def _per_contract(trade: dict, root: str) -> dict | None:
    """One engine trade as one contract had it: times, profit, the move before costs, worst and best open profit."""
    from futuresfund.contracts import POINT_VALUE

    try:
        side = 1.0 if trade.get("side") == "long" else -1.0
        qty = abs(float(trade.get("size") or 1)) or 1.0
        gross = (float(trade["exit_price"]) - float(trade["entry_price"])) * side * float(POINT_VALUE.get(root, 50)) * qty
        pnl = float(trade["pnl"])
    except (KeyError, TypeError, ValueError):
        return None
    adverse = trade.get("adverse")
    favorable = trade.get("favorable")
    adverse = float(adverse) if adverse is not None else min(0.0, pnl)
    favorable = float(favorable) if favorable is not None else max(0.0, pnl)
    return {"in": str(trade.get("entry_time") or ""), "out": str(trade.get("exit_time") or ""),
            "side": "long" if side > 0 else "short",
            "pnl": round(pnl / qty, 4), "gross": round(gross / qty, 4),
            "adverse": round(min(adverse, 0.0) / qty, 4), "favorable": round(favorable / qty, 4)}


def _epoch_of(text) -> int | None:
    from futuresfund.account_mix import _epoch_of as epoch

    return epoch(text)


def _script_for(candidate: dict) -> str:
    from futuresfund.library import _measured_script
    from futuresfund.strategy import pine_text

    if candidate.get("pine_path"):
        try:
            return Path(candidate["pine_path"]).read_text(encoding="utf-8")
        except OSError:
            return ""
    return _measured_script(candidate.get("source_sha")) or pine_text(candidate.get("file") or "")


SIDES = {"long": "strategy.direction.long", "short": "strategy.direction.short"}


def on_side(pine: str, side: str | None) -> str:
    """The script trading only one side, for the trend blends (owner, 2026-11-21: in a down trend only shorts).

    TradingView's own rule, strategy.risk.allow_entry_in, goes at the end, after any the script sets, so it is
    the one that holds. An entry the other way then only closes the open trade; it never opens one. The
    script's entries and exits are otherwise as written.
    """
    if side not in SIDES:
        return pine
    word = "shorts" if side == "short" else "longs"
    return (pine.rstrip("\n") + "\n"
            f"// ===== DESK TREND SIDE: {word} only, the side of this instrument's trend =====\n"
            f"strategy.risk.allow_entry_in({SIDES[side]})\n")


def tv_check_words(root: str, timeframe: str) -> str:
    """How to check a desk copy on TradingView so its trades match the desk's (owner, 2026-12-07: an NQ 5m copy showed
    no trades on a 15 minute chart with the Last 7 days range). The desk runs every strategy on its full history,
    as a live alert chart does. TradingView's Last 7 days range starts the script cold at the range start, so a
    script that needs history first (a volume profile, a VWMA, pivots, the 4 hour trend) can show none of last
    week's trades there."""
    return (f"Check it on TradingView on {root}1! {timeframe}, the chart the desk measured: on another chart size the "
            "trades are different. The desk's last week is measured the way TradingView's Last 7 days range shows it: "
            "the script started cold at midnight 7 days back (owner, 2026-12-11). Bars the desk filled from Yahoo "
            "while the alerts were down can still differ; the Weekly strategies tab names them, and TradingView's own "
            "1 minute export replaces them.")


def tv_check_line(root: str, timeframe: str) -> str:
    return (f"// TradingView check: {root}1! on the {timeframe} chart only, Last 7 days: the desk measures last week the "
            "same way, the script started cold at midnight 7 days back.\n")


def script_view(candidate: dict, side: str | None = None, trend: dict | None = None) -> dict | None:
    """The script a blend member runs, as the desk reran it: its settings filled in, the desk's costs and daily close
    added, and for a one-side copy or a trend blend member, the desk side switch set to its side or to With the trend."""
    from futuresfund import side_switch

    pine = _script_for(candidate)
    if not pine:
        return None
    root = candidate["root"]
    side = side or candidate.get("side")
    side = side if side in side_switch.SIDES and side != "both" else None
    if candidate.get("as_written"):
        # The owner's own script: handed back as written, with only the trend's side added when it is not there.
        own = on_side(pine, side) if side in SIDES and SIDES[side] not in pine else pine
        return {"title": f"{candidate['title']} — {root} {candidate['timeframe']} (your script)", "pine": own,
                "note": f"Your own script from {candidate.get('source')}, run as written."}
    header = (
        f"// Desk export {time.strftime('%Y-%m-%d')}: {candidate['title']}, {root} {candidate['timeframe']}, from {candidate.get('source') or 'the desk'}.\n"
        f"// Source file: {candidate.get('file') or 'n/a'}  version (source_sha): {candidate.get('source_sha') or 'n/a'}\n"
        "// The exact copy the desk reran for the blends: the settings filled in, desk costs and the 16:00-18:00 flat added.\n"
        + tv_check_line(root, candidate["timeframe"])
    )
    note = f"Settings: {', '.join(f'{k} {v}' for k, v in sorted((candidate.get('params') or {}).items())) or 'as written'}."
    note += " " + tv_check_words(root, candidate["timeframe"])
    body = run_text(candidate, pine)
    if side:
        try:
            text, fallback = with_side(body, side, trend)
        except side_switch.SwitchError as error:
            text, fallback, side = body, None, None
            note += f" The side switch could not be added ({error}), so this copy trades both sides as written."
        if side and fallback:
            header += (f"// {side_switch.WORDS[side].capitalize()}: strategy.risk.allow_entry_in at the end, because the side "
                       f"switch could not be added ({fallback}). A {'long' if side == 'short' else 'short'} signal only "
                       "closes the open trade.\n")
        elif side == "trend":
            header += (f"// Trade side is With the trend in the Desk side switch inputs: longs while {root}'s trend reads up, "
                       "shorts while it reads down, both while it ranges. Each change of side is labelled on the chart.\n")
        elif side:
            header += (f"// Trade side is {side_switch.SIDES[side]} in the Desk side switch inputs: a "
                       f"{'long' if side == 'short' else 'short'} signal only closes the open trade. Set it to Both sides "
                       "to trade the script as written, or With the trend to switch sides as the trend turns.\n")
        body = text
    words = f" ({side_switch.describe(side, trend)})" if side and not candidate.get("side") else ""
    title = f"{candidate['title']} — {root} {candidate['timeframe']}{words}"
    return {"title": title, "pine": header + body, "note": note, "side": side}


_KNOWN = {"at": 0.0, "by_key": {}}   # the candidates by key, so a click does not rescan every research note
KNOWN_SECONDS = 600


def remember(rows: list[dict]) -> None:
    _KNOWN.update({"at": time.time(), "by_key": {row["key"]: row for row in rows}})


def script_for_key(key: str, side: str | None = None) -> dict | None:
    # A version's key is its strategy's key and the side: "<key>:short", "<key>:long" or "<key>:trend".
    base, _colon, own_side = str(key).partition(":")
    side = side or (own_side if own_side in ("short", "long", "trend") else None)
    candidate = _KNOWN["by_key"].get(base)
    if candidate is None or time.time() - _KNOWN["at"] > KNOWN_SECONDS:
        remember(candidates())
        candidate = _KNOWN["by_key"].get(base)
    return script_view(candidate, side) if candidate else None


def measure_one(candidate: dict, frames: dict | None = None) -> dict:
    """Rerun one candidate on the bars it was tested on and keep its trades per contract."""
    from futuresfund.backtrader_engine import _chart_of
    from futuresfund.pinets_engine import run_pinets
    from futuresfund.research_bars import research_series

    frames = {} if frames is None else frames
    root, timeframe = candidate["root"], candidate["timeframe"]
    entry = {"at": time.strftime("%Y-%m-%d %H:%M:%S"), "root": root, "timeframe": timeframe}
    try:
        pine = _script_for(candidate)
        if not pine:
            raise ValueError("script not found")
        through = _epoch_of(candidate.get("tested_through"))
        frame_key = (root, timeframe, bool(through))
        if frame_key not in frames:
            frames[frame_key] = research_series(root, timeframe, until_hole=not through)
        bars = frames[frame_key]
        if through:
            bars = [bar for bar in bars if int(bar.get("t") or 0) <= through]
        if not bars:
            raise ValueError("no bars")
        # The same window the year search and the steady mix rerun use: the last year of bars up to the tested end.
        chart = _chart_of(bars)
        run = chart.bars(chart.first(None))
        if not run:
            raise ValueError("no bars")
        text = measure_text(candidate, pine)
        raw = run_pinets(text, run, timeframe, root)
        trades = [kept for kept in (_per_contract(t, root) for t in raw) if kept and kept["in"] and kept["out"]]
        if not trades:
            raise ValueError("no trades")
        entry.update({
            "trades": trades, "count": len(trades), "net_profit": round(sum(t["pnl"] for t in trades), 2),
            "from": _stamp(int(run[0].epoch)), "through": _stamp(int(run[-1].epoch)),
        })
        entry["week"] = cold_week(text, run, timeframe, root, entry["through"])
    except Exception as error:  # one candidate's failure must not stop the rest
        entry["error"] = str(error)[:300]
    return entry


def _stamp(epoch: int) -> str:
    from zoneinfo import ZoneInfo

    return datetime.fromtimestamp(int(epoch), ZoneInfo("America/New_York")).strftime("%Y-%m-%d %H:%M")


MEASURE_THREADS = 3           # reruns at once; research keeps its own engines and workers
PARTIAL_EVERY = 25            # the table is computed again after this many new measurements
RETRY_SECONDS = 24 * 3600     # a rerun that failed is tried again after a day


def _retry(entry) -> bool:
    if not isinstance(entry, dict) or not entry.get("error"):
        return False
    try:
        at = time.mktime(time.strptime(str(entry.get("at")), "%Y-%m-%d %H:%M:%S"))
    except (TypeError, ValueError):
        return True
    return time.time() - at > RETRY_SECONDS


def behind(row: dict, entry, frames: dict) -> bool:
    """True for a strategy the Trend researcher does not rerun (a research note) whose kept trades stop before its
    chart's newest bars and were measured over a day ago (owner, 2026-12-02: the blends keep improving with the new
    backtests and price data that come in). The library and the owner's sets are rerun daily by the Trend researcher."""
    from futuresfund import trend_blend

    if not isinstance(entry, dict) or entry.get("error") or not entry.get("trades") or trend_blend.in_library(row):
        return False
    return trend_blend.stale(row, entry, frames)


def todo_rows(pool: list[dict], known: dict) -> list[dict]:
    """The candidates to measure: never measured, failed over a day ago, or behind their chart's newest bars."""
    frames: dict = {}
    return [row for row in pool
            if row["key"] not in known or _retry(known[row["key"]]) or behind(row, known[row["key"]], frames)]


def measure_missing(limit: int | None = None, threads: int = MEASURE_THREADS, announce: bool = False) -> dict:
    """Measure the candidates with no trades kept yet, and rerun on the latest bars the ones that fell behind, a few at
    a time, saving each as it finishes."""
    from concurrent.futures import ThreadPoolExecutor

    known = fresh_trades()
    pool = candidates(known)
    todo = todo_rows(pool, known)
    again = {row["key"] for row in todo if row["key"] in known and not known[row["key"]].get("error")}
    if limit:
        todo = todo[:limit]
    if announce and todo:
        _post(f"Measuring {len(todo)} profitable backtested strategies: {len(todo) - len(again)} new and {len(again)} "
              f"rerun on the latest bars. The table fills in every {PARTIAL_EVERY}.", "log")
    _STATUS.update({"step": "measuring", "done": 0, "total": len(todo), "current": ""})
    local = threading.local()
    blending = threading.Lock()

    def one(row):
        frames = getattr(local, "frames", None)
        if frames is None:
            frames = local.frames = {}
        _STATUS["current"] = f"{row['title']} {row['root']} {row['timeframe']}"
        if row["key"] in again:
            from futuresfund.trend_blend import rerun

            # On the latest year of its chart, up to the newest bar, like the Trend researcher's daily rerun.
            entry = rerun(row, frames)
        else:
            entry = measure_one(row, frames)
        with _LOCK:
            store = load_trades()
            if row["key"] in again and entry.get("error") and isinstance(store.get(row["key"]), dict):
                # A failed rerun keeps the trades already kept, and is tried again after a day.
                entry = {**store[row["key"]], "at": entry["at"], "rerun_error": entry["error"]}
            store[row["key"]] = entry
            _write(trades_path(), store)
            _STATUS["done"] += 1
            done = _STATUS["done"]
        # The table fills in while the rest are measured.
        if done % PARTIAL_EVERY == 0 and blending.acquire(blocking=False):
            try:
                _write(result_path(), compute(pool_rows=pool))
            except Exception:
                traceback.print_exc()
            finally:
                blending.release()

    with ThreadPoolExecutor(max_workers=max(1, int(threads)), thread_name_prefix="weekly-blend-measure") as workers:
        list(workers.map(one, todo))
    _STATUS["current"] = ""
    weeks = measure_weeks(threads=threads, announce=announce)
    return {"measured": len(todo), "candidates": len(pool), "weeks": weeks["measured"]}


# --------------------------------------------------------------------------- time

def session_day(stamp: str) -> date:
    """The futures session day of a New York 'YYYY-MM-DD HH:MM': from 6:00pm it is the next day."""
    moment = datetime.strptime(stamp[:16], "%Y-%m-%d %H:%M")
    return (moment + timedelta(hours=6)).date()


def win_streak(trades: list[dict] | None) -> dict:
    """The run's current winning streak, back from its newest trade (owner, 2026-12-06: a tab for strategies on
    several wins in a row, and the five-day email from the Weekly strategies). wins is the winning trades in a row;
    days is the days in a row with a trade on which every trade won; first and last are the streak's first and newest
    days. A day is the session day the trade was placed (owner, 2026-12-06: "a day won is only a day where a trade was
    placed"): a day with no trade is neither a win nor a loss, and a trade that closed at 18:00 counts on the day it
    was placed, not on the next session."""
    ordered = []
    for trade in trades or []:
        try:
            out = str(trade.get("out") or trade.get("exit_time"))
            placed = str(trade.get("in") or trade.get("entry_time") or out)
            ordered.append((out, placed, float(trade["pnl"])))
        except (KeyError, TypeError, ValueError):
            continue
    ordered.sort()
    wins, profit, first = 0, 0.0, None
    for _out, placed, pnl in reversed(ordered):
        if pnl <= 0:
            break
        wins += 1
        profit += pnl
        first = placed
    by_day: dict[date, list[float]] = {}
    for _out, placed, pnl in ordered:
        try:
            by_day.setdefault(session_day(placed), []).append(pnl)
        except ValueError:
            continue
    days, day_trades, day_profit, day_first = 0, 0, 0.0, None
    for day in sorted(by_day, reverse=True):
        if not all(p > 0 for p in by_day[day]):
            break
        days += 1
        day_trades += len(by_day[day])
        day_profit += sum(by_day[day])
        day_first = day
    last = session_day(ordered[-1][1]).isoformat() if ordered and wins else None
    return {"wins": wins, "profit": round(profit, 2), "first": session_day(first).isoformat() if first else None,
            "last": last, "days": days, "day_trades": day_trades, "day_profit": round(day_profit, 2),
            "day_first": day_first.isoformat() if day_first else None}


def week_of(day: date) -> date:
    return day - timedelta(days=day.weekday())


# --------------------------------------------------------------------------- sizes

def _micro_fee(limits: dict | None = None) -> float:
    from futuresfund.micro_account import settings

    return float(settings(limits)["micro_commission"])


def as_micro(trades: list[dict], fee: float) -> list[dict]:
    """One full-size contract's trades as one micro had them: a tenth of the move and the micro's commission."""
    out = []
    for t in trades:
        half = (float(t["gross"]) - float(t["pnl"])) / 2.0
        gross = float(t["gross"]) * 0.1
        out.append({**t, "gross": gross, "pnl": gross - 2 * fee,
                    "adverse": min(0.0, (float(t["adverse"]) + half) * 0.1) - fee,
                    "favorable": (float(t["favorable"]) + half) * 0.1 - fee})
    return out


def max_contracts(account: str) -> int:
    from futuresfund.prop_rules import for_account

    return int(for_account(ACCOUNTS[account]["size"])["max_contracts"])


def bases(candidate: dict, trades: list[dict], fee: float) -> dict:
    """The candidate's trade lists by the contract they are counted on: 'micro' and 'full' for a full-size chart."""
    from futuresfund.micro_account import MICRO_OF

    if candidate["root"] in MICRO_OF:
        return {"micro": as_micro(trades, fee), "full": trades}
    return {"own": trades}


def rungs(candidate: dict, account: str) -> list[tuple[str, str, int, float]]:
    """The sizes one candidate steps through on an account: (text, base, count, contracts counted)."""
    from futuresfund.micro_account import MICRO_OF

    top = max_contracts(account)
    root = candidate["root"]
    if root in MICRO_OF:
        micro = MICRO_OF[root]
        return [(f"{n} {micro}", "micro", n, round(0.1 * n, 1)) for n in range(1, 10)] + \
               [(f"{n} {root}", "full", n, float(n)) for n in range(1, top + 1)]
    if root.startswith("M") and root in MARKETS:
        return [(f"{n} {root}", "own", n, round(0.1 * n, 1)) for n in range(1, top * 10 + 1)]
    return [(f"{n} {root}", "own", n, float(n)) for n in range(1, top + 1)]


# --------------------------------------------------------------------------- one blend, every size

class Blend:
    """A blend's trades laid out once, so any sizes are judged with a few vector sums.

    Each member has one or two trade lists (bases); a size puts a count on one of them. Every quantity the
    checks need is a sum over trades, so it is linear in the counts: per exit, the banked profit before it
    (Bb), the worst open loss of every trade open then (A), the exiting trade's best open profit (F) and its
    profit (P); and per week and per day the profit and whether anything traded.
    """

    def __init__(self, members: list[dict], member_bases: list[dict], span: tuple[date, date] | None = None):
        import numpy as np

        self.members = members
        self.columns: list[tuple[int, str]] = []
        for index, own in enumerate(member_bases):
            for name in own:
                self.columns.append((index, name))
        start, end = span if span else (date.min, date.max)
        trades = []
        for column, (index, name) in enumerate(self.columns):
            for t in member_bases[index][name]:
                day_in, day_out = session_day(t["in"]), session_day(t["out"])
                if day_in < start or day_out > end:
                    continue
                trades.append((t["in"], t["out"], day_out, float(t["pnl"]), float(t["adverse"]), float(t["favorable"]), column))
        trades.sort(key=lambda row: (row[1], row[0]))
        entries = sorted(range(len(trades)), key=lambda i: trades[i][0])
        width = len(self.columns)
        count = len(trades)
        self.Bb = np.zeros((count, width))
        self.A = np.zeros((count, width))
        self.F = np.zeros((count, width))
        self.P = np.zeros((count, width))
        banked = np.zeros(width)
        open_loss = np.zeros(width)
        pointer = 0
        days = []
        for e, (stamp_in, stamp_out, day_out, pnl, adverse, favorable, column) in enumerate(trades):
            while pointer < count and trades[entries[pointer]][0] <= stamp_out:
                other = trades[entries[pointer]]
                open_loss[other[6]] += other[4]
                pointer += 1
            self.Bb[e] = banked
            self.A[e] = open_loss
            self.F[e, column] = favorable
            self.P[e, column] = pnl
            open_loss[column] -= adverse
            banked[column] += pnl
            days.append(day_out)
        self.count = count
        self.days = days
        # The last day of the window, for the last week's figures (owner, 2026-11-28).
        self.end = end if span else (max(days) if days else None)
        # Trades in the span on each column: a blend's expectancy is its profit over the trades its sizes take.
        self.N = np.zeros(width)
        # Winning trades on each column, for the blend's and each member's win rate (owner, 2026-11-27).
        self.WON = np.zeros(width)
        for row in trades:
            self.N[row[6]] += 1
            self.WON[row[6]] += row[3] > 0
        # Each session day's first exit, in order: where a day starts and where an account can start.
        self.day_starts = [i for i in range(count) if i == 0 or days[i] != days[i - 1]]
        self.day_list = [days[i] for i in self.day_starts]
        # Every week of the span, traded or quiet; with no span, the weeks something closed in.
        all_weeks = sorted({week_of(d) for d in days})
        if span:
            all_weeks = []
            week, last = week_of(start), week_of(end)
            while week <= last:
                all_weeks.append(week)
                week += timedelta(weeks=1)
        self.weeks = all_weeks
        index_of = {week: i for i, week in enumerate(all_weeks)}
        self.W = np.zeros((len(all_weeks), width))
        self.traded = np.zeros(len(all_weeks), dtype=bool)
        for e in range(count):
            w = index_of.get(week_of(days[e]))
            if w is None:
                continue
            self.W[w] += self.P[e]
            self.traded[w] = True
        self.D = np.zeros((len(self.day_starts), width))
        for k, first in enumerate(self.day_starts):
            last = self.day_starts[k + 1] if k + 1 < len(self.day_starts) else count
            self.D[k] = self.P[first:last].sum(axis=0)

    def vector(self, sizes: list[tuple[str, int]]):
        """Counts by column from each member's (base, count)."""
        import numpy as np

        out = np.zeros(len(self.columns))
        for column, (index, name) in enumerate(self.columns):
            base, count = sizes[index]
            if base == name:
                out[column] = count
        return out

    def measure(self, s) -> dict:
        """Weeks, the PERIOD_WEEKS-week stretches, profit, cautious drawdown and the worst day at these counts."""
        import numpy as np

        full = self.W @ s
        judged = full[self.traded]
        if len(full) >= PERIOD_WEEKS:
            stretch, busy = _periods(full, self.traded.astype(float))
            stretches = stretch[busy]
        else:
            stretches = np.zeros(0)
        periods = {
            "periods": int(stretches.size), "periods_up": int(np.sum(stretches > 0)),
            "every_period": bool(stretches.size and np.all(stretches > 0)),
            "smallest_period": float(stretches.min()) if stretches.size else 0.0,
        }
        if not self.count:
            return {"weeks": 0, "every_week": False, "profit": 0.0, "drawdown": 0.0, "worst_day": 0.0, "weekly": judged, "losing_weeks": 0, **periods}
        bb = self.Bb @ s
        after = bb + self.P @ s
        worst = bb + self.A @ s
        peak_before = np.concatenate(([0.0], np.maximum.accumulate(np.maximum(after, 0.0))[:-1]))
        drawdown = float(np.max(peak_before - worst)) if worst.size else 0.0
        starts = np.array(self.day_starts)
        day_low = np.minimum.reduceat(worst, starts) - bb[starts]
        return {
            "weeks": int(judged.size), "every_week": bool(judged.size and np.all(judged > 0)),
            "losing_weeks": int(np.sum(judged <= 0)), "profit": float(after[-1]),
            "drawdown": max(0.0, drawdown), "worst_day": float(min(0.0, day_low.min())), "weekly": judged, **periods,
        }

    def last_week(self, s, member: int | None = None, days: int | None = None) -> dict:
        """The last LAST_WEEK_DAYS days of the window at these counts (one member's columns with `member`): the profit,
        the trades, how many won and how many session days had a trade (owner, 2026-11-28: "a static for what the
        strategies made over the last week", "there needs to be at least one trade day")."""
        import numpy as np

        if not self.count or self.end is None:
            return {"profit": 0.0, "trades": 0, "won": 0, "days": 0}
        sizes = np.array(s, dtype=float)
        if member is not None:
            sizes = np.array([sizes[c] if owner == member else 0.0 for c, (owner, _name) in enumerate(self.columns)])
        # The first day counts, as in window_stats (owner, 2026-12-02: the TradingView last-7-days reading).
        since = self.end - timedelta(days=days or LAST_WEEK_DAYS)
        profit, trades, won, days = 0.0, 0, 0, set()
        for e in range(self.count):
            if self.days[e] < since:
                continue
            taken = self.P[e] * sizes
            used = np.nonzero((self.P[e] != 0) & (sizes > 0))[0]
            if not used.size:
                continue
            value = float(taken.sum())
            profit += value
            trades += 1
            won += value > 0
            days.add(self.days[e])
        return {"profit": round(profit, 2), "trades": trades, "won": won, "days": len(days)}

    def breaches(self, s, account: str) -> dict:
        """Every session day as a start: how many breached the account's trail, and the days to its target."""
        import numpy as np

        rule = ACCOUNTS[account]
        if not self.count:
            return {"starts": 0, "breaches": 0, "to_target": [], "first_breach": None}
        bb = self.Bb @ s
        after = bb + self.P @ s
        worst = bb + self.A @ s
        best = np.maximum(bb + self.F @ s, after)
        trail, lock_floor = rule["trail"], rule["lock_at"] - rule["trail"]
        starts = self.day_starts
        bounds = np.array(starts + [self.count])
        lengths_all = np.diff(bounds)
        closes_all = after[bounds[1:] - 1]
        breached, to_target, first = 0, [], None
        for k, s0 in enumerate(starts):
            base = bb[s0]
            low = worst[s0:] - base
            if rule["open_profit"]:
                peak = np.maximum.accumulate(np.maximum(best[s0:] - base, 0.0))
            else:
                # The high point moves only at each day's close: the day's own trades are judged against the floor set before it.
                highs = np.maximum.accumulate(np.maximum(closes_all[k:] - base, 0.0))
                before = np.concatenate(([0.0], highs[:-1]))
                peak = np.repeat(before, lengths_all[k:])
            floor = np.minimum(peak - trail, lock_floor)
            hit = np.nonzero(low <= floor)[0]
            breach_at = int(hit[0]) if hit.size else None
            if breach_at is not None:
                breached += 1
                if first is None:
                    first = self.days[s0 + breach_at].isoformat()
            if rule.get("target"):
                reached = np.nonzero(after[s0:] - base >= rule["target"])[0]
                if reached.size and (breach_at is None or reached[0] < breach_at):
                    to_target.append((self.days[s0 + int(reached[0])] - self.days[s0]).days)
        return {"starts": len(starts), "breaches": breached, "to_target": to_target, "first_breach": first}

    def correlation(self, s) -> float | None:
        """The highest correlation of daily profit between two members at these counts."""
        import numpy as np

        if len(self.members) < 2 or len(self.day_starts) < 10:
            return None
        series = []
        for index in range(len(self.members)):
            cols = [c for c, (owner, _name) in enumerate(self.columns) if owner == index]
            series.append(self.D[:, cols] @ s[cols])
        top = None
        for a, b in combinations(range(len(series)), 2):
            if np.std(series[a]) == 0 or np.std(series[b]) == 0:
                continue
            value = float(np.corrcoef(series[a], series[b])[0, 1])
            top = value if top is None else max(top, value)
        return None if top is None else round(top, 2)


def fits(found: dict, account: str, equivalents: float) -> bool:
    rule = ACCOUNTS[account]
    day_ok = rule.get("worst_day") is None or -found["worst_day"] <= rule["worst_day"]
    # Sized on the last week (owner, 2026-11-29): it made money there, inside the drawdown the owner set.
    return (found["profit"] > 0 and found["drawdown"] <= rule["drawdown"] and day_ok
            and equivalents <= max_contracts(account) + 1e-9)


def start_steps(ladders: list[list[tuple]], mix) -> list[int]:
    """The rung of each member that holds its share of a size mix (in one-micro units): 3 is 3 MGC, 10 is 1 GC."""
    steps = []
    for ladder, units in zip(ladders, mix or [1] * len(ladders)):
        units = max(1, int(units))
        index = 0
        for position, (_text, _base, _count, contracts) in enumerate(ladder):
            if contracts * 10 <= units + 1e-9 or position == 0:
                index = position
        steps.append(index)
    return steps


def size_blend(blend: Blend, ladders: list[list[tuple]], account: str, start: list[int] | None = None) -> dict | None:
    """Step members up from their mix while the blend still fits the account, the largest profit gain first; then step down past breaches."""
    steps = list(start) if start else [0] * len(ladders)

    def state(at):
        sizes = [(ladders[i][at[i]][1], ladders[i][at[i]][2]) for i in range(len(ladders))]
        vec = blend.vector(sizes)
        return vec, blend.measure(vec), sum(ladders[i][at[i]][3] for i in range(len(ladders)))

    vec, found, used = state(steps)
    if not fits(found, account, used):
        return None
    # Consistency is the key (owner, 2026-11-16): a blend up every week at its starting sizes keeps that when it grows.
    every_week = bool(found["every_week"])
    while True:
        best = None
        for i in range(len(ladders)):
            if steps[i] + 1 >= len(ladders[i]):
                continue
            trial = list(steps)
            trial[i] += 1
            t_vec, t_found, t_used = state(trial)
            if not fits(t_found, account, t_used) or (every_week and not t_found["every_week"]):
                continue
            gain = t_found["profit"] - found["profit"]
            if gain > 0 and (best is None or gain > best[0]):
                best = (gain, trial, t_vec, t_found)
        if best is None:
            break
        _gain, steps, vec, found = best
    checked = blend.breaches(vec, account)
    while checked["breaches"]:
        best = None
        for i in range(len(ladders)):
            if steps[i] == 0:
                continue
            trial = list(steps)
            trial[i] -= 1
            t_vec, t_found, t_used = state(trial)
            if t_found["profit"] <= 0:
                continue
            t_checked = blend.breaches(t_vec, account)
            score = (t_checked["breaches"], -t_found["profit"])
            if best is None or score < best[0]:
                best = (score, trial, t_vec, t_found, t_checked)
        if best is None:
            break
        _score, steps, vec, found, checked = best
    return {"steps": steps, "vector": vec, "found": found, "checked": checked}


# --------------------------------------------------------------------------- the search

def _span(entry: dict) -> tuple[date, date] | None:
    try:
        return session_day(entry["from"]), session_day(entry["through"])
    except (KeyError, TypeError, ValueError):
        trades = entry.get("trades") or []
        if not trades:
            return None
        return min(session_day(t["in"]) for t in trades), max(session_day(t["out"]) for t in trades)


STOP_CAP = {"full": 5000.0, "micro": 500.0}


def stop_over_cap(candidate: dict) -> str | None:
    """Why a strategy's stop risks too much on one trade, or None. A full-size chart counted on its micro risks a tenth."""
    from futuresfund.research_rules import is_micro

    risk = stop_risk(candidate)
    if risk is None:
        return None
    cap = STOP_CAP["micro"] if is_micro(candidate["root"]) else STOP_CAP["full"]
    if risk > cap:
        return f"its stop risks {_money(risk)} on one trade, over the {_money(cap)} cap for {candidate['root']}"
    return None


def _worst_day(trades: list[dict]) -> float:
    """The worst day of closed profit, or the worst open loss of one trade when that is worse (open trades count at
    their worst price, as the blends judge them)."""
    days: dict = {}
    for trade in trades:
        day = session_day(trade["out"])
        days[day] = days.get(day, 0.0) + float(trade["pnl"])
    closed = min(days.values()) if days else 0.0
    opened = min((float(trade.get("adverse") or 0.0) for trade in trades), default=0.0)
    return min(closed, opened)


def _unit(candidate: dict, entry: dict, fee: float) -> list[dict]:
    """The candidate's trades at its smallest size: one micro (a full-size chart counted on its micro), or one of its own."""
    own = bases(candidate, entry["trades"], fee)
    return own.get("micro") or own["own"]


def stop_risk(candidate: dict) -> float | None:
    """1R: what one trade of the candidate risks on its own chart, its dollar stop for one contract. None without one."""
    params = candidate.get("params") if isinstance(candidate.get("params"), dict) else {}
    try:
        stop = float(params.get("stop_dollars", candidate.get("written_stop")))
    except (TypeError, ValueError):
        return None
    return stop if stop > 0 else None


def expectancy_r(candidate: dict, entry: dict) -> float | None:
    """The expectancy in R: one contract's average trade on its own chart over its dollar stop. The size cancels out."""
    risk = stop_risk(candidate)
    trades = entry.get("trades") or []
    if risk is None or not trades:
        return None
    return round(sum(float(t["pnl"]) for t in trades) / len(trades) / risk, 3)


def _stats_one(candidate: dict, entry: dict, fee: float) -> dict:
    """One candidate alone at its smallest size, with the checks on what it does by itself."""
    import numpy as np

    trades = _unit(candidate, entry, fee)
    span = _span(entry)
    blend = Blend([candidate], [{"unit": trades}], span)
    vec = blend.vector([("unit", 1)])
    found = blend.measure(vec)
    pnls = [float(t["pnl"]) for t in trades]
    wins = [p for p in pnls if p > 0]
    losses = [p for p in pnls if p <= 0]
    weekly = found["weekly"]
    last = blend.last_week(vec)
    out = {
        "profit": round(found["profit"], 2), "trades": len(pnls),
        "last_week": last["profit"], "last_week_trades": last["trades"], "last_week_days": last["days"],
        # Expectancy: what one trade makes on average after costs (win rate x average win - loss rate x average loss).
        "expectancy": round(sum(pnls) / len(pnls), 2) if pnls else None,
        # In R: the average trade over its dollar stop, both on one contract of its own chart (owner, 2026-11-16).
        "expectancy_r": expectancy_r(candidate, entry), "risk": stop_risk(candidate),
        "win_rate": round(100.0 * len(wins) / len(pnls), 1) if pnls else None,
        "average_win": round(sum(wins) / len(wins), 2) if wins else None,
        "average_loss": round(sum(losses) / len(losses), 2) if losses else None,
        "profit_factor": round(sum(wins) / -sum(losses), 2) if losses and sum(losses) < 0 else None,
        "weeks": found["weeks"], "weeks_up_share": round(100.0 * float(np.sum(weekly > 0)) / weekly.size, 1) if weekly.size else 0.0,
        "average_week": round(float(np.mean(weekly)), 2) if weekly.size else 0.0,
        "worst_week": round(float(np.min(weekly)), 2) if weekly.size else 0.0,
        "worst_day": round(found["worst_day"], 2), "drawdown": round(found["drawdown"], 2), "recent": last["profit"],
        "biggest_win": round(max(wins), 2) if wins else 0.0, "biggest_loss": round(min(losses), 2) if losses else 0.0,
    }
    # Owner, 2026-11-16: the strategies of a blend run on one account, so the account's limits (the worst week,
    # the worst day, the drawdown and the trail) are judged on the blend as one result, never on a strategy alone.
    # A strategy is checked only on what it does by itself.
    checks = {
        "makes_money": out["profit"] > 0,
        "goal_week": out["average_week"] >= GOAL_PER_STRATEGY,
        "weeks_up": out["weeks_up_share"] >= WEEKS_UP_SHARE,
        "recent": out["recent"] > 0,
        "profit_factor": (out["profit_factor"] or 0) >= MIN_PROFIT_FACTOR,
        "trades": out["trades"] >= MIN_TRADES_WINDOW,
        "loss_not_over_win": -out["biggest_loss"] <= out["biggest_win"],
    }
    out.update({"checks": checks, "passed": sum(checks.values()), "of": len(checks)})
    return out


def _mix_weights(size: int):
    """Size mixes to try on a near miss, in one-micro units, without repeats of the same ratio."""
    import math

    import numpy as np

    top = MIX_LIMITS.get(size, 4)
    rows = [w for w in product(range(1, top + 1), repeat=size) if math.gcd(*w) == 1 and max(w) > 1]
    return np.array(rows, dtype=float) if rows else np.zeros((0, size))


def _periods(weekly, traded):
    """Every PERIOD_WEEKS-week stretch in a row of a weekly series (quiet weeks count as $0), and which ones are judged.

    A stretch is judged when something traded in it. weekly and traded are (rows, weeks) arrays inside the span.
    """
    import numpy as np

    total = sum(weekly[..., k:weekly.shape[-1] - PERIOD_WEEKS + 1 + k] for k in range(PERIOD_WEEKS))
    busy = sum(traded[..., k:traded.shape[-1] - PERIOD_WEEKS + 1 + k] for k in range(PERIOD_WEEKS)) > 0
    return total, busy


def _search(pool: list[tuple[dict, dict, list[dict]]], skip: set[str]) -> dict:
    """Every blend of 2 to 4 instruments, one strategy on each (NQ and MNQ are one instrument), at one micro each.

    A blend is kept when every PERIOD_WEEKS-week stretch in a row made money (owner, 2026-11-16: every 2 weeks, not
    every week). A near miss, at most NEAR_MISS losing stretches at one micro each, is tried again at other size
    mixes (MIX_LIMITS); a mix that makes every stretch money is kept with its sizes. Best average first.
    """
    import numpy as np

    empty = {"kept": [], "kept_count": 0, "mixed_count": 0, "near_count": 0, "tried": 0, "closest": [], "hindsight": None, "kept_averages": []}
    if not pool:
        return empty
    weeks = sorted({week_of(session_day(t["out"])) for _c, _e, trades in pool for t in trades})
    spans = [_span(entry) for _c, entry, _t in pool]
    if spans and all(spans):
        first = week_of(min(s[0] for s in spans))
        last = week_of(max(s[1] for s in spans))
        weeks = []
        week = first
        while week <= last:
            weeks.append(week)
            week += timedelta(weeks=1)
    if len(weeks) < PERIOD_WEEKS:
        return empty
    index_of = {w: i for i, w in enumerate(weeks)}
    width = len(weeks)
    values = np.full((len(pool), width), np.nan)
    counts = np.zeros((len(pool), width))
    for row, (_cand, entry, trades) in enumerate(pool):
        span = spans[row]
        if span:
            lo, hi = index_of.get(week_of(span[0]), 0), index_of.get(week_of(span[1]), width - 1)
            values[row, lo:hi + 1] = 0.0
        for t in trades:
            w = index_of.get(week_of(session_day(t["out"])))
            if w is None:
                continue
            if np.isnan(values[row, w]):
                values[row, w] = 0.0
            values[row, w] += float(t["pnl"])
            counts[row, w] += 1
    groups: dict[str, list[int]] = {}
    for row, (cand, _e, _t) in enumerate(pool):
        groups.setdefault(cand["market"], []).append(row)
    markets = sorted(groups)
    kept: list = []          # heap of (per-strategy average a week, indices, sizes in one-micro units)
    kept_count = 0
    tried = 0
    closest: list = []       # heap of (-losing stretches, average, indices): the nearest misses
    near: list = []          # heap of the near misses a size mix may still turn
    picked = None            # the hindsight pick

    def skipped(group) -> bool:
        return bool(skip) and blend_key([pool[i][0] for i in group]) in skip

    def keep(item) -> None:
        if len(kept) < KEPT_LIMIT:
            heapq.heappush(kept, item)
        elif item > kept[0]:
            heapq.heapreplace(kept, item)

    for size in range(MIN_MEMBERS, MAX_MEMBERS + 1):
        for chosen in combinations(markets, size):
            # The market with the most candidates is the one judged all at once.
            widest = max(chosen, key=lambda m: len(groups[m]))
            head = [m for m in chosen if m != widest]
            tail = groups[widest]
            tail_values, tail_counts = values[tail], counts[tail]
            for heads in product(*(groups[m] for m in head)):
                total = values[list(heads)].sum(axis=0) + tail_values
                traded = counts[list(heads)].sum(axis=0) + tail_counts
                inside = ~np.isnan(total)
                valid = inside & (traded > 0)
                n = valid.sum(axis=1)
                tried += len(tail)
                enough = n >= MIN_WEEKS
                if not enough.any():
                    continue
                safe = np.where(inside, total, 0.0)
                stretch, busy = _periods(safe, traded)
                both_inside = inside[:, :width - PERIOD_WEEKS + 1] & inside[:, PERIOD_WEEKS - 1:]
                judged = busy & both_inside
                losing = np.sum(judged & (stretch <= 0), axis=1)
                average = np.where(n > 0, np.where(valid, safe, 0.0).sum(axis=1) / np.maximum(n, 1) / size, 0.0)
                # Consistency first (owner, 2026-11-16): the share of weeks up, then the average week.
                up_share = np.where(n > 0, 1.0 - np.sum(valid & (safe <= 0), axis=1) / np.maximum(n, 1), 0.0)
                for j in np.nonzero(enough & (losing == 0))[0]:
                    group = tuple(sorted(list(heads) + [tail[int(j)]]))
                    if skipped(group):
                        continue
                    kept_count += 1
                    keep((round(float(up_share[j]), 4), float(average[j]), group, tuple(1 for _ in group)))
                misses = np.nonzero(enough & (losing > 0))[0]
                if misses.size:
                    order = misses[np.lexsort((-average[misses], losing[misses]))]
                    for j in order[:10]:
                        group = tuple(sorted(list(heads) + [tail[int(j)]]))
                        item = (-int(losing[j]), float(average[j]), group)
                        if len(closest) < 10:
                            heapq.heappush(closest, item)
                        elif item > closest[0]:
                            heapq.heapreplace(closest, item)
                        else:
                            break
                    for j in order:
                        if losing[j] > NEAR_MISS:
                            break
                        group = tuple(sorted(list(heads) + [tail[int(j)]]))
                        item = (-int(losing[j]), float(average[j]), group)
                        if len(near) < NEAR_LIMIT:
                            heapq.heappush(near, item)
                        elif item > near[0]:
                            heapq.heapreplace(near, item)
                        else:
                            break
                # The hindsight test: the blend picked on the first half of its weeks, judged on the second half.
                position = np.cumsum(valid, axis=1)
                half = n // 2
                later = position[:, PERIOD_WEEKS - 1:]
                first_stretches = judged & (later <= half[:, None])
                first_up = enough & ~np.any(first_stretches & (stretch <= 0), axis=1)
                if not first_up.any():
                    continue
                first = valid & (position <= half[:, None])
                first_avg = np.where(first_up, (safe * first).sum(axis=1) / np.maximum(half, 1) / size, -np.inf)
                j = int(np.argmax(first_avg))
                if first_avg[j] > 0 and (picked is None or first_avg[j] > picked[0]):
                    group = tuple(sorted(list(heads) + [tail[j]]))
                    after_weeks = safe[j][valid[j] & (position[j] > half[j])]
                    after_stretches = stretch[j][judged[j] & (later[j] > half[j])]
                    picked = (float(first_avg[j]), group, {
                        "weeks": int(after_weeks.size), "weeks_up": int(np.sum(after_weeks > 0)),
                        "periods": int(after_stretches.size), "periods_up": int(np.sum(after_stretches > 0)),
                        "average_per_strategy": round(float(np.mean(after_weeks)) / size, 2) if after_weeks.size else 0.0,
                        "worst_week": round(float(np.min(after_weeks)), 2) if after_weeks.size else 0.0,
                    })
    # Size mixes on the near misses: a mix that makes every stretch money is kept with its sizes.
    mixed_count = 0
    grids: dict[int, object] = {}
    for _neg, _avg, group in sorted(near, reverse=True):
        if skipped(group):
            continue
        size = len(group)
        weights = grids.setdefault(size, _mix_weights(size))
        if not len(weights):
            continue
        block = values[list(group)]
        inside = ~np.isnan(block).any(axis=0)
        cols = np.nonzero(inside)[0]
        if cols.size < MIN_WEEKS:
            continue
        weekly = weights @ block[:, cols]
        busy_weeks = counts[list(group)][:, cols].sum(axis=0) > 0
        stretch, busy = _periods(weekly, np.broadcast_to(busy_weeks, weekly.shape))
        ok = np.all(np.where(busy, stretch > 0, True), axis=1)
        if not ok.any():
            continue
        units = weights.sum(axis=1)
        # The mix with the most weeks up, then the widest margin on its worst stretch for each micro it holds.
        up = np.where(ok, np.sum((weekly > 0) & busy_weeks, axis=1) / max(1, int(busy_weeks.sum())), -1.0)
        margin = np.where(ok, np.where(busy, stretch, np.inf).min(axis=1) / units, -np.inf)
        best = int(np.lexsort((margin, up))[-1])
        chosen = weights[best]
        average = float(np.mean(weekly[best][busy_weeks])) / float(units[best]) if busy_weeks.any() else 0.0
        mixed_count += 1
        keep((round(float(up[best]), 4), average, group, tuple(int(w) for w in chosen)))
    kept.sort(reverse=True)
    closest.sort(reverse=True)
    return {
        "kept": [(group, mix) for _up, _avg, group, mix in kept], "kept_count": kept_count, "mixed_count": mixed_count,
        "near_count": len(near), "tried": tried,
        "kept_averages": [avg for _up, avg, _g, _m in kept],
        "closest": [(group, -neg, avg) for neg, avg, group in closest],
        "hindsight": None if picked is None else {"group": picked[1], "first_average_per_strategy": round(picked[0], 2), "after": picked[2]},
    }


def blend_key(members: list[dict]) -> str:
    return "+".join(sorted(m["key"] for m in members))


def _member_row(candidate: dict, size_text: str = "") -> dict:
    return {"key": candidate["key"], "title": candidate["title"], "root": candidate["root"], "timeframe": candidate["timeframe"],
            "market": candidate["market"], "source": candidate["source"], "size": size_text}


def roles(stats: list[dict | None]) -> list[str]:
    """Each member's part in its blend (owner, 2026-11-16): the one whose average win is largest against its average
    loss goes for the big wins; the others are the steady ones that cover its losses. Unknown figures give no label."""
    def ratio(one):
        try:
            win, loss = float(one.get("average_win")), float(one.get("average_loss"))
        except (AttributeError, TypeError, ValueError):
            return None
        return win / -loss if loss < 0 else None

    found = [ratio(one) for one in stats]
    if len(stats) < 2 or any(value is None for value in found):
        return ["" for _ in stats]
    top = max(range(len(found)), key=lambda i: found[i])
    return ["big wins" if i == top else "steady" for i in range(len(found))]


def _blend_row(members: list[dict], blend: Blend, sized: dict, ladders: list, account: str, r_of: dict | None = None,
               stats_of: dict | None = None, mixed: bool = False) -> dict:
    import numpy as np

    found, checked, vec = sized["found"], sized["checked"], sized["vector"]
    # The blend's expectancy in R: each member's, weighted by the trades it takes at these sizes.
    r_of = r_of or {}
    weighted, counted = 0.0, 0
    for index, member in enumerate(members):
        taken_m = int(sum(blend.N[c] for c, (owner, _name) in enumerate(blend.columns) if owner == index and vec[c] > 0))
        value = r_of.get(member["key"])
        if value is None:
            weighted, counted = None, 0
            break
        weighted += value * taken_m
        counted += taken_m
    weekly = found["weekly"]
    goal = GOAL_PER_STRATEGY * len(members)
    to_target = checked["to_target"]
    taken = int(sum(blend.N[c] for c in range(len(vec)) if vec[c] > 0))
    won = int(sum(blend.WON[c] for c in range(len(vec)) if vec[c] > 0))

    def member_win(index):
        used = [c for c, (owner, _name) in enumerate(blend.columns) if owner == index and vec[c] > 0]
        count = sum(blend.N[c] for c in used)
        return round(100.0 * sum(blend.WON[c] for c in used) / count, 1) if count else None

    win_rate = round(100.0 * won / taken, 1) if taken else None
    last = blend.last_week(vec)
    # The drawdown in the target is the account's, as set on the page.
    meets = bool(win_rate is not None and win_rate >= TARGET["win_rate"] and found["profit"] >= TARGET["profit"]
                 and found["drawdown"] <= ACCOUNTS[account]["drawdown"])
    return {
        "trades": taken, "win_rate": win_rate, "meets_target": meets,
        "expectancy": round(found["profit"] / taken, 2) if taken else None,
        "expectancy_r": round(weighted / counted, 3) if weighted is not None and counted else None,
        "key": blend_key(members), "account": account,
        "members": [{**_member_row(m, ladders[i][sized["steps"][i]][0]), "role": part, "win": member_win(i),
                     "last_week": blend.last_week(vec, i)}
                    for i, (m, part) in enumerate(zip(members, roles([(stats_of or {}).get(m["key"]) for m in members])))],
        "mixed": mixed,
        "every_week": bool(found["every_week"]),
        "periods": found["periods"], "periods_up": found["periods_up"], "smallest_period": round(found["smallest_period"], 2),
        "weeks_up_share": round(100.0 * float(np.sum(weekly > 0)) / weekly.size, 1) if weekly.size else 0.0,
        "contracts": round(sum(ladders[i][sized["steps"][i]][3] for i in range(len(members))), 1),
        "weeks": int(weekly.size), "quiet_weeks": int(len(blend.weeks) - weekly.size),
        "weeks_up": int(np.sum(weekly > 0)), "weeks_at_goal": int(np.sum(weekly >= goal)),
        "goal_share": round(100.0 * float(np.sum(weekly >= goal)) / weekly.size, 1) if weekly.size else 0.0,
        "goal_week": goal,
        "average_week": round(float(np.mean(weekly)), 2) if weekly.size else 0.0,
        "per_week": round(found["profit"] / len(blend.weeks), 2) if blend.weeks else 0.0,
        "average_per_strategy": round(float(np.mean(weekly)) / len(members), 2) if weekly.size else 0.0,
        "smallest_week": round(float(np.min(weekly)), 2) if weekly.size else 0.0,
        "typical_week": round(float(np.median(weekly)), 2) if weekly.size else 0.0,
        "largest_week": round(float(np.max(weekly)), 2) if weekly.size else 0.0,
        "profit": round(found["profit"], 2), "drawdown": round(found["drawdown"], 2), "worst_day": round(found["worst_day"], 2),
        "last_week": last["profit"], "last_week_trades": last["trades"], "last_week_days": last["days"],
        "last_week_win": round(100.0 * last["won"] / last["trades"], 1) if last["trades"] else None,
        # If every member is stopped once at these sizes: its stop times its contracts (a micro risks a tenth).
        "at_risk": round(sum((stop_risk(m) or 0.0) * ladders[i][sized["steps"][i]][2]
                             * (0.1 if ladders[i][sized["steps"][i]][1] == "micro" else 1.0) for i, m in enumerate(members)), 2),
        "breaches": checked["breaches"], "starts": checked["starts"], "first_breach": checked["first_breach"],
        "target_starts": len(to_target),
        "days_to_target": round(sum(to_target) / len(to_target), 1) if to_target else None,
        "correlation": blend.correlation(vec),
        "from": blend.weeks[0].isoformat() if blend.weeks else None,
        "through": (blend.weeks[-1] + timedelta(days=6)).isoformat() if blend.weeks else None,
    }


def _rank(row: dict) -> tuple:
    """Last week's win rate first, then last week's profit; the 2- and 4-week win rates only break a tie
    (owner, 2026-11-29)."""
    return (-(row.get("last_week_win") or 0.0), -(row.get("last_week") or 0.0),
            -(row.get("win2") or 0.0), -(row.get("win4") or 0.0))


# A thin market (palladium overnight) can trade nothing for half an hour; an alert outage runs hours or days.
WEEK_HOLE_MINUTES = 90


def _archive_minutes(root: str, cache: dict) -> tuple[list[int], list[int]]:
    """The alert archive's minutes for a root's family (a micro and its full-size contract share their candles) from
    its last two monthly files: every minute, and the minutes that came from Yahoo rather than TradingView."""
    from futuresfund.chart_feed import _archive_dir
    from futuresfund.script_trades import SAME_PRICE

    family = next((group for group in SAME_PRICE if root in group), (root,))
    key = tuple(sorted(family))
    if key not in cache:
        stamps, yahoo = set(), set()
        folder = _archive_dir()
        for member in family:
            for path in sorted(folder.glob(f"{member}_*.jsonl"))[-2:]:
                try:
                    lines = path.read_text(encoding="utf-8").splitlines()
                except OSError:
                    continue
                for line in lines:
                    try:
                        row = json.loads(line)
                        stamp = row.get("epoch")
                    except (ValueError, AttributeError):
                        continue
                    if stamp:
                        stamps.add(int(stamp) // 1000)
                        if row.get("source") == "yahoo":
                            yahoo.add(int(stamp) // 1000)
                        else:
                            yahoo.discard(int(stamp) // 1000)   # a later TradingView row for the minute replaces Yahoo's
        cache[key] = (sorted(stamps), sorted(yahoo))
    return cache[key]


def filled_spans(root: str, through: str, days: int = LAST_WEEK_DAYS, cache: dict | None = None) -> list[str]:
    """Where last week's bars came from Yahoo rather than TradingView, as 'start → end' New York times (owner,
    2026-12-11: trades on those bars can differ from TradingView's until its own bars are imported)."""
    end = _epoch_of(through)
    if not end:
        return []
    start = end - days * 86400
    _all, yahoo = _archive_minutes(root, {} if cache is None else cache)
    out, span = [], None
    for stamp in yahoo:
        if not start <= stamp <= end:
            continue
        if span and stamp - span[1] <= 3 * 3600:   # the 17:00-18:00 halt does not split a span; a weekend does
            span[1] = stamp
        else:
            if span:
                out.append(span)
            span = [stamp, stamp]
    if span:
        out.append(span)
    return [f"{_stamp(a)} → {_stamp(b + 60)}" for a, b in out]


def week_holes(root: str, through: str, days: int = LAST_WEEK_DAYS, cache: dict | None = None) -> list[str]:
    """Where the market's alert candles stopped for WEEK_HOLE_MINUTES or more while it was open, inside the last `days`
    days up to `through`, as 'start → end' New York times (owner, 2026-12-11: the alerts stopped Dec 7 to Dec 10, the
    week showed Alpha Signal Engine's 3 winners from Dec 3-4 and none of TradingView's Dec 8-10 trades). A micro and its
    full-size contract share their candles. The newest bars come from the alerts, so a hole there is a hole in the run."""
    from futuresfund.research_bars import _is_hole

    end = _epoch_of(through)
    if not end:
        return []
    start = end - days * 86400
    stamps_all, _yahoo = _archive_minutes(root, {} if cache is None else cache)
    if not stamps_all or stamps_all[0] > start:
        return []   # no alert candles reach back that far: the run's bars came from elsewhere and cannot be judged here
    stamps = [stamp for stamp in stamps_all if start <= stamp <= end]
    out, prev = [], start
    for stamp in stamps + [end]:
        if stamp - prev >= WEEK_HOLE_MINUTES * 60 and _is_hole(prev, stamp, root):
            out.append(f"{_stamp(prev)} → {_stamp(stamp)}")
        prev = max(prev, stamp + 60)
    return out


def one_version_each(rows: list[dict], measured: list[tuple]) -> tuple[list[dict], list[tuple]]:
    """One version of each strategy on each market, its best (owner, 2026-12-11: nine copies of Alpha Signal Engine on
    MNQ 15m, each with an input moved slightly, filled the week). Best is in for the week first, then last week's win
    rate, last week's profit and the year's profit; the others are counted on the kept row as `hidden_versions`."""
    def rank(row):
        return (bool(row.get("in_week")), row.get("win1") or 0.0, row.get("chart_week") or 0.0, row.get("profit") or 0.0)

    best: dict[tuple, dict] = {}
    count: dict[tuple, int] = {}
    for row in rows:
        group = (row.get("market") or row.get("root"), str(row.get("title") or "").strip().lower())
        count[group] = count.get(group, 0) + 1
        if group not in best or rank(row) > rank(best[group]):
            best[group] = row
    for group, row in best.items():
        row["hidden_versions"] = count[group] - 1
    kept = {id(row) for row in best.values()}
    keys = {row["key"] for row in best.values()}
    return [row for row in rows if id(row) in kept], [item for item in measured if item[0].get("key") in keys]


def window_stats(trades: list[dict], through: str, days: int) -> dict:
    """{trades, won, profit, win} of the trades that closed in the last `days` days up to the run's last bar.

    The first day counts (owner, 2026-12-02): TradingView's "Last 7 days" on the GC 15m export kept the trades of
    the session day 7 days back, so the desk keeps them too; before this the window slid past a -$4,961 trade."""
    end = session_day(through)
    kept = [t for t in trades if end - timedelta(days=days) <= session_day(t["out"]) <= end]
    won = sum(1 for t in kept if float(t["pnl"]) > 0)
    return {"trades": len(kept), "won": won, "profit": round(sum(float(t["pnl"]) for t in kept), 2),
            "win": round(100.0 * won / len(kept), 1) if kept else None}


# TradingView's "Last 7 days" (owner, 2026-12-11: "TradingView is the validation"): the Strategy Tester starts the
# script cold at midnight New York on the day 7 days back and shows the trades from there. A script run with the
# year's history can differ on that first day: Delta Volume Breakout NQ 15m won at 21:00 on Dec 3, so its $375 daily
# profit limit blocked the Dec 4 10:45 short that TradingView took (-$721) and the desk showed +$2,674 to TradingView's
# -$36. Each run keeps a cold run over that week ("week"), and the tables read the week from it.
def week_start(through: str) -> str:
    """Midnight New York on the day LAST_WEEK_DAYS before the run's last bar's day, as 'YYYY-MM-DD HH:MM'."""
    day = datetime.strptime(str(through)[:10], "%Y-%m-%d").date() - timedelta(days=LAST_WEEK_DAYS)
    return f"{day.isoformat()} 00:00"


def cold_week(text: str, run: list, timeframe: str, root: str, through: str) -> dict:
    """The script run cold over the bars from week_start(through) to the run's end: TradingView's last-7-days view."""
    from futuresfund.pinets_engine import run_pinets

    start = week_start(through)
    since = _epoch_of(start) or 0
    bars = [bar for bar in run if int(bar.epoch) >= since]
    out = {"from": start, "through": through, "at": time.strftime("%Y-%m-%d %H:%M:%S")}
    try:
        trades = []
        for item in run_pinets(text, bars, timeframe, root) if bars else []:
            kept = _per_contract(item, root)
            if kept and kept["in"] and kept["out"]:
                kept["side"] = "long" if item.get("side") == "long" else "short"
                trades.append(kept)
        out["trades"] = trades
    except Exception as error:
        out["error"] = str(error)[:300]
    return out


def has_week(run) -> bool:
    """True when the run carries its TradingView week on the same bars (an errored week counts: it is not retried)."""
    week = run.get("week") if isinstance(run, dict) else None
    return isinstance(week, dict) and week.get("through") == run.get("through")


def tv_week(run):
    """The run as TradingView's Last 7 days shows it: the year's trades before the week's session day, then the cold
    week's trades. A run without its week comes back unchanged (its "week_from" is absent: measured with history)."""
    if not isinstance(run, dict) or not isinstance(run.get("trades"), list) or not has_week(run):
        return run
    week = run["week"]
    if week.get("error") or not isinstance(week.get("trades"), list):
        return run
    start = str(week["from"])
    first = session_day(start)
    trades = [t for t in run["trades"] if session_day(str(t.get("out") or start)) < first] + list(week["trades"])
    return {**run, "trades": trades, "week_from": start}


def add_week(candidate: dict, entry: dict, frames: dict | None = None, side: str | None = None,
             trend: dict | None = None) -> dict:
    """The TradingView week for a kept run that lacks it, on the run's own bars (up to its last bar)."""
    from futuresfund.backtrader_engine import _chart_of
    from futuresfund.research_bars import research_series

    frames = {} if frames is None else frames
    root, timeframe = candidate["root"], candidate["timeframe"]
    through = str(entry.get("through") or "")
    end = _epoch_of(through)
    if not end:
        return {"through": through, "error": "no last bar"}
    try:
        key = (root, timeframe)
        if key not in frames:
            frames[key] = research_series(root, timeframe)
        chart = _chart_of(frames[key])
        run = [bar for bar in chart.bars(chart.first(None)) if int(bar.epoch) <= end]
        text = measure_text(candidate, None, side, trend)
        return cold_week(text, run, timeframe, root, through)
    except Exception as error:
        return {"from": week_start(through), "through": through, "error": str(error)[:300]}


def measure_weeks(limit: int | None = None, threads: int = MEASURE_THREADS, announce: bool = False) -> dict:
    """Add the TradingView week to every kept run in this store that lacks it. A week runs in a second or two, so
    this catches the whole store up without a year's rerun each."""
    from concurrent.futures import ThreadPoolExecutor

    known = load_trades()
    pool = candidates(fresh_trades(), with_sides=False)
    todo = [row for row in pool
            if isinstance(known.get(row["key"]), dict) and known[row["key"]].get("trades") and not has_week(known[row["key"]])]
    if limit:
        todo = todo[:limit]
    if announce and todo:
        _post(f"Measuring last week as TradingView's Last 7 days shows it for {len(todo)} strategies.", "log")
    _STATUS.update({"step": "measuring last week", "done": 0, "total": len(todo), "current": ""})
    local = threading.local()

    def one(row):
        frames = getattr(local, "frames", None)
        if frames is None:
            frames = local.frames = {}
        _STATUS["current"] = f"{row['title']} {row['root']} {row['timeframe']} last week"
        entry = known[row["key"]]
        week = add_week(row, entry, frames, entry.get("side"))
        with _LOCK:
            store = load_trades()
            kept = store.get(row["key"])
            if isinstance(kept, dict) and kept.get("through") == entry.get("through"):
                kept["week"] = week
                _write(trades_path(), store)
            _STATUS["done"] += 1

    with ThreadPoolExecutor(max_workers=max(1, int(threads)), thread_name_prefix="weekly-blend-week") as workers:
        list(workers.map(one, todo))
    _STATUS["current"] = ""
    return {"measured": len(todo)}


def version_runs(candidate: dict, entry: dict, trend_entry: dict | None) -> dict:
    """A strategy's runs by version: both sides (its own rerun), and from the Trend researcher's reruns its copy with
    the trend, shorts only and longs only, when they run as far as its own. The owner's own scripts run as written."""
    out = {"both": entry}
    if candidate.get("as_written") or not isinstance(trend_entry, dict):
        return out
    reach = _epoch_of(entry.get("through")) or 0

    def current(run) -> bool:
        return (isinstance(run, dict) and not run.get("error") and isinstance(run.get("trades"), list)
                and (_epoch_of(run.get("through")) or 0) >= reach - STALE_DAYS * 86400)

    own = trend_entry.get("trend_side")
    if current(own) and own.get("side") == "trend":
        out["trend"] = own
    sides = trend_entry.get("side_runs") if isinstance(trend_entry.get("side_runs"), dict) else {}
    for side in ("short", "long"):
        if current(sides.get(side)):
            out[side] = sides[side]
    return out


def pick_version(runs: dict) -> tuple[str, dict]:
    """The version that won the largest share of its trades last week, on at least MIN_LAST_WEEK_TRADES trades and
    not at a loss; more profit breaks a tie, and both sides wins an exact tie. With none, both sides and its figures."""
    best = None
    for side in VERSIONS:
        run = runs.get(side)
        if run is None:
            continue
        week = window_stats(run["trades"], run["through"], LAST_WEEK_DAYS)
        if week["trades"] < MIN_LAST_WEEK_TRADES or week["profit"] <= 0:
            continue
        score = (week["win"], week["profit"])
        if best is None or score > best[0]:
            best = (score, side, week)
    if best is None:
        both = runs["both"]
        return "both", window_stats(both["trades"], both["through"], LAST_WEEK_DAYS)
    return best[1], best[2]


def as_version(candidate: dict, side: str) -> dict:
    from futuresfund.side_switch import WORDS

    if side == "both":
        return candidate
    return {**candidate, "key": side_copy_key(candidate["key"], side), "side": side, "side_of": candidate["key"],
            "title": f"{candidate['title']} ({WORDS[side]})"}


def single_sizes(candidate: dict, run: dict, fee: float) -> dict:
    """{account: {size, last_week, trades, won, drawdown, at_risk, breaches, starts}} for one strategy on its own,
    sized on the last week the way a blend is; an account it does not fit at its smallest size is left out."""
    out = {}
    span = _span(run)
    if not span:
        return out
    last = span[1]
    try:
        blend = Blend([candidate], [bases(candidate, run["trades"], fee)], (last - timedelta(days=LAST_WEEK_DAYS - 1), last))
    except Exception:
        traceback.print_exc()
        return out
    for account in ACCOUNTS:
        ladders = [rungs(candidate, account)]
        sized = size_blend(blend, ladders, account)
        if sized is None:
            continue
        rung = ladders[0][sized["steps"][0]]
        week = blend.last_week(sized["vector"])
        out[account] = {
            "size": rung[0], "last_week": week["profit"], "trades": week["trades"], "won": week["won"],
            "drawdown": round(sized["found"]["drawdown"], 2),
            "at_risk": round((stop_risk(candidate) or 0.0) * rung[2] * (0.1 if rung[1] == "micro" else 1.0), 2),
            "breaches": sized["checked"]["breaches"], "starts": sized["checked"]["starts"],
        }
    return out


def strategy_name(candidate: dict) -> str:
    """The strategy a candidate runs, whatever its values, chart or side: its title without the side words."""
    title = str(candidate.get("title") or "")
    side = candidate.get("side")
    if side:
        from futuresfund.side_switch import WORDS

        suffix = f" ({WORDS.get(side, side)})"
        if title.endswith(suffix):
            title = title[: -len(suffix)]
    return " ".join(title.lower().split())


def week_groups(measured: list[tuple], skip: set[str]) -> tuple[list[tuple], int]:
    """Every blend of 2 to 4 of the week's strategies on different instruments, the highest last-week win rate first,
    then the most profit at one of each. Returns the best SIZED_TRIES groups (indexes into measured) and how many
    were tried. Each instrument offers its POOL_PER_MARKET best versions.

    Each blend holds different strategies (owner, 2026-12-01): one strategy run with other values, on another chart
    of the same instrument, is offered once, the highest last week, and no blend holds the same strategy twice."""
    import heapq
    from itertools import combinations, product

    by_market: dict[str, list[int]] = {}
    week = {}
    for index, (cand, entry, unit) in enumerate(measured):
        week[index] = window_stats(unit, entry["through"], LAST_WEEK_DAYS)
        by_market.setdefault(cand["market"], []).append(index)
    name = {index: strategy_name(measured[index][0]) for index in week}
    for market, items in by_market.items():
        items.sort(key=lambda i: (-(week[i]["win"] or 0.0), -week[i]["profit"]))
        seen, best = set(), []
        for i in items:
            if name[i] in seen:
                continue
            seen.add(name[i])
            best.append(i)
        by_market[market] = best[:POOL_PER_MARKET]
    tried = 0
    scored = []
    markets = sorted(by_market)
    for size in range(MIN_MEMBERS, MAX_MEMBERS + 1):
        for chosen in combinations(markets, size):
            for group in product(*(by_market[m] for m in chosen)):
                tried += 1
                if len({name[i] for i in group}) < len(group):
                    continue
                if skip and blend_key([measured[i][0] for i in group]) in skip:
                    continue
                trades = sum(week[i]["trades"] for i in group)
                won = sum(week[i]["won"] for i in group)
                profit = sum(week[i]["profit"] for i in group)
                scored.append((won / trades if trades else 0.0, profit, group))
    best = heapq.nlargest(SIZED_TRIES, scored, key=lambda item: (item[0], item[1]))
    return [group for _win, _profit, group in best], tried


def compute(store: dict | None = None, pool_rows: list[dict] | None = None, limits: dict | None = None,
            trend_store: dict | None = None) -> dict:
    """The whole table (owner, 2026-11-29): each strategy's version is picked on last week's win rate, the strategies
    that clear WIN_LINE are blended 2 to 4 at a time on different instruments, and each blend is sized, floored and
    ranked on the last week. The last 2 and 4 weeks are gauges only."""
    apply_settings()
    store = fresh_trades() if store is None else store
    pool_rows = candidates(store) if pool_rows is None else pool_rows
    if trend_store is None:
        try:
            from futuresfund.trend_blend import load_trades as trend_trades

            trend_store = trend_trades()
        except Exception:
            traceback.print_exc()
            trend_store = {}
    # Every version of every strategy, cut to the recent weeks; a run that stopped days ago is left out. Each as
    # TradingView's Last 7 days shows it (tv_week).
    by_version = {key: tv_week(entry) for key, entry in store.items()}
    sides_of: dict[str, list[str]] = {}
    for cand in pool_rows:
        entry = store.get(cand["key"])
        if not isinstance(entry, dict) or entry.get("error") or not entry.get("trades"):
            continue
        for side, run in version_runs(cand, entry, trend_store.get(cand["key"])).items():
            if side != "both":
                by_version[side_copy_key(cand["key"], side)] = tv_week(run)
                sides_of.setdefault(cand["key"], []).append(side)
    recent = recent_store(by_version)
    pool_rows = distinct(pool_rows, recent)
    remember(pool_rows)
    fee = _micro_fee(limits)
    skip = set(deleted())
    measured, unmeasured, failed, rows = [], [], [], []
    hole_cache: dict = {}
    for cand in pool_rows:
        entry = recent.get(cand["key"])
        if not isinstance(entry, dict):
            unmeasured.append(cand)
            continue
        if entry.get("error") and not entry.get("trades") and "no trades in the last" not in str(entry.get("error")):
            failed.append({**_member_row(cand), "error": entry.get("error")})
            continue
        # The owner's stop rule (2026-11-28): no trade risks more than $5,000 on a full-size contract or $500 on a micro.
        over = stop_over_cap(cand)
        if over:
            failed.append({**_member_row(cand), "error": over})
            continue
        runs = {"both": entry}
        for side in sides_of.get(cand["key"], []):
            run = recent.get(side_copy_key(cand["key"], side))
            if isinstance(run, dict) and isinstance(run.get("trades"), list) and "ends" not in str(run.get("error") or ""):
                runs[side] = run
        side, week = pick_version(runs)
        chosen, run = as_version(cand, side), runs[side]
        gauges = {days: window_stats(run["trades"], run["through"], days) for days in (14, 28)}
        holes = week_holes(cand["root"], run.get("through") or "", cache=hole_cache)
        in_week = bool(week["trades"] >= MIN_LAST_WEEK_TRADES and week["profit"] > 0 and (week["win"] or 0.0) >= WIN_LINE
                       and not holes)
        compared = {name: window_stats(other["trades"], other["through"], LAST_WEEK_DAYS) for name, other in runs.items()}
        row = {**_member_row(chosen), "version": side, "in_week": in_week, "versions": compared,
               # Where last week's figures come from: TradingView's Last 7 days view (a cold run from week_from), or
               # the year's run with history until the strategy's next rerun adds that view.
               "week_view": "tradingview" if run.get("week_from") else "history", "week_from": run.get("week_from"),
               "filled_bars": filled_spans(cand["root"], run.get("through") or "", cache=hole_cache),
               "win1": week["win"], "trades1": week["trades"], "win2": gauges[14]["win"], "trades2": gauges[14]["trades"],
               "win4": gauges[28]["win"], "trades4": gauges[28]["trades"],
               # On one contract of its own chart, the way TradingView shows the script (Weekly strategies tab).
               "chart_week": week["profit"], "chart_profit2": gauges[14]["profit"], "chart_profit4": gauges[28]["profit"],
               "market": cand["market"]}
        # The streak runs on the version's whole rerun, not only the recent weeks, so a long run of wins shows in full.
        full = by_version.get(cand["key"] if side == "both" else side_copy_key(cand["key"], side)) or run
        row["streak"] = win_streak(full.get("trades") if isinstance(full, dict) else run.get("trades"))
        row["through"] = str((full if isinstance(full, dict) else run).get("through") or run.get("through") or "")
        if run.get("trades"):
            try:
                row.update(_stats_one(chosen, run, fee))
            except Exception:
                traceback.print_exc()
        row["checks"] = {"trades": week["trades"] >= MIN_LAST_WEEK_TRADES, "makes_money": week["profit"] > 0,
                         "win": (week["win"] or 0.0) >= WIN_LINE, "full_week": not holes}
        row["data_holes"] = holes
        row.update({"passed": sum(row["checks"].values()), "of": len(row["checks"])})
        rows.append(row)
        if in_week:
            measured.append((chosen, run, _unit(chosen, run, fee)))
            # The strategy alone on each account (owner, 2026-11-30: the Weekly strategies tab, one strategy instead of
            # a blend): sized on the last week inside the drawdown set and the contract limit, like a blend.
            row["accounts"] = single_sizes(chosen, run, fee)
    rows, measured = one_version_each(rows, measured)
    r_of = {cand["key"]: expectancy_r(cand, entry) for cand, entry, _unit_trades in measured}
    stats_of = {row["key"]: row for row in rows}
    groups, tried = week_groups(measured, skip)
    accounts: dict[str, list[dict]] = {name: [] for name in ACCOUNTS}
    unfit = {name: 0 for name in ACCOUNTS}
    sized = 0
    for group in groups:
        members = [measured[i][0] for i in group]
        member_bases = [bases(measured[i][0], measured[i][1]["trades"], fee) for i in group]
        spans = [_span(measured[i][1]) for i in group]
        if not all(spans):
            continue
        last = min(s[1] for s in spans)
        try:
            # Sized and judged on the last week; the same sizes over the 4 weeks give the gauges.
            week_blend = Blend(members, member_bases, (last - timedelta(days=LAST_WEEK_DAYS), last))
            month_blend = Blend(members, member_bases, (max(s[0] for s in spans), last))
        except Exception:
            traceback.print_exc()
            continue
        sized += 1
        for account in ACCOUNTS:
            ladders = [rungs(m, account) for m in members]
            result = size_blend(week_blend, ladders, account)
            if result is None:
                unfit[account] += 1
                continue
            row = _blend_row(members, week_blend, result, ladders, account, r_of, stats_of)
            for label, days in (("2", 14), ("4", 28)):
                gauge = month_blend.last_week(result["vector"], days=days)
                row[f"profit{label}"] = gauge["profit"]
                row[f"trades{label}"] = gauge["trades"]
                row[f"win{label}"] = round(100.0 * gauge["won"] / gauge["trades"], 1) if gauge["trades"] else None
            row["per_week"] = row["last_week"]
            accounts[account].append(row)
    below = {name: {"count": 0, "best": None} for name in ACCOUNTS}
    quiet = {name: 0 for name in ACCOUNTS}
    for account in accounts:
        # Under MIN_PER_WEEK for the last week a blend is not listed; the page says how many and the best of them.
        for row in accounts[account]:
            if row["last_week"] < MIN_PER_WEEK:
                below[account]["count"] += 1
                if below[account]["best"] is None or row["last_week"] > below[account]["best"]:
                    below[account]["best"] = row["last_week"]
        accounts[account] = [row for row in accounts[account] if row["last_week"] >= MIN_PER_WEEK]
        quiet[account] = sum(1 for row in accounts[account] if not row.get("last_week_days"))
        accounts[account] = [row for row in accounts[account] if row.get("last_week_days")]
        accounts[account].sort(key=_rank)
        accounts[account] = capped(accounts[account], MEMBER_CAP)
    used = {name: {} for name in accounts}
    for account, listed in accounts.items():
        for row in listed:
            for member in row["members"]:
                used[account][member["key"]] = used[account].get(member["key"], 0) + 1
    for row in rows:
        row["in_blends"] = {account: used[account].get(row["key"], 0) for account in accounts}
    summary = {}
    for account, listed in accounts.items():
        summary[account] = {
            "blends": len(listed), "without_breach": sum(1 for row in listed if not row["breaches"]),
            "did_not_fit": unfit[account],
            "below_per_week": below[account]["count"], "best_below_per_week": below[account]["best"],
            "quiet_last_week": quiet[account],
        }
    rows.sort(key=lambda row: (not row["in_week"], -(row.get("win1") or 0.0), -(row.get("last_week") or 0.0)))
    return {
        "computed_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "goal_per_strategy": GOAL_PER_STRATEGY, "min_per_week": MIN_PER_WEEK, "min_weeks": MIN_WEEKS, "sized_limit": SIZED_LIMIT,
        "win_line": WIN_LINE, "min_last_week_trades": MIN_LAST_WEEK_TRADES, "window_weeks": WINDOW_WEEKS,
        "candidates": len(pool_rows), "measured": len(rows), "in_week": len(measured), "unmeasured": len(unmeasured),
        "versions_picked": {side: sum(1 for cand, _e, _u in measured if (cand.get("side") or "both") == side) for side in VERSIONS},
        "failed": failed, "losing": [],
        "blends_tried": tried, "kept_count": len(groups), "sized": sized,
        "mixed_count": 0, "near_count": 0, "period_weeks": PERIOD_WEEKS, "unit_average_range": None,
        "accounts": {name: listed[:SHOWN] for name, listed in accounts.items()},
        "summary": summary, "hindsight": None, "closest": [],
        "strategies": rows,
        "rules": _rules(),
    }


# --------------------------------------------------------------------------- running it

RESEARCHER = "Blend researcher"
_BOARD = {"board": None}


def _post(text: str, kind: str = "report") -> None:
    """The Blend researcher says what it is doing on the desk board, on its own channel."""
    board = _BOARD["board"]
    if board is None:
        return
    try:
        # A log line already lands on the researcher's channel; posting it as well showed it twice.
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


def refresh(measure: bool = True) -> dict:
    """The Blend researcher's run: measure what is missing, then blend, size, rank and save. One run at a time."""
    with _RUN_LOCK:
        if _STATUS["running"]:
            return {"started": False, "reason": "already running"}
        _STATUS.update({"running": True, "step": "", "started": time.strftime("%Y-%m-%d %H:%M:%S")})
    _set_status("working")
    try:
        if measure:
            pruned = prune_trades()
            if pruned.get("archived"):
                _post(f"Archived the kept trades of {pruned['archived']} strategies no longer measured to "
                      f"researchNotes/archive_trades; {pruned['kept']} stay.", "log")
            measure_missing(announce=True)
        _STATUS.update({"step": "blending", "current": ""})
        _post(f"Blending: every 2 to 4 instruments, one strategy on each, kept when every {PERIOD_WEEKS}-week stretch made money; "
              "near misses tried again at other size mixes.", "log")
        result = compute()
        _write(result_path(), result)
        _post(" ".join(lines(result, top=2)))
        return {"started": True, "kept": result["kept_count"]}
    except Exception as error:
        _post(f"The weekly blends run stopped: {error}", "error")
        raise
    finally:
        _STATUS.update({"running": False, "step": "", "finished": time.strftime("%Y-%m-%d %H:%M:%S")})
        _set_status("idle")


def refresh_in_background() -> dict:
    if _STATUS["running"]:
        return {"started": False, **status()}
    threading.Thread(target=_safe_refresh, daemon=True, name="weekly-blends").start()
    return {"started": True}


def _safe_refresh() -> None:
    try:
        refresh()
    except Exception:
        traceback.print_exc()


def supervise(board=None) -> None:
    """The Blend researcher works on its own: a few minutes after the desk starts, then every two hours."""
    if board is not None:
        _BOARD["board"] = board
    if _SUPERVISED["on"]:
        return
    _SUPERVISED["on"] = True

    def loop():
        # The strategy list first, so a script opens at once from the tables after a restart.
        try:
            remember(candidates())
        except Exception:
            traceback.print_exc()
        time.sleep(BOOT_DELAY_SECONDS)
        while True:
            _safe_refresh()
            time.sleep(REFRESH_SECONDS)

    threading.Thread(target=loop, daemon=True, name="weekly-blends-supervisor").start()


def status() -> dict:
    return dict(_STATUS)


def view() -> dict:
    """The saved table without the deleted blends, with the run status and the guide."""
    saved = _read(result_path(), {})
    gone = set(deleted())
    if saved.get("accounts"):
        saved["accounts"] = {name: [row for row in rows if row.get("key") not in gone] for name, rows in saved["accounts"].items()}
    return {**saved, "status": status(), "guidelines": GUIDELINES, "deleted": len(gone),
            "rules": saved.get("rules") or _rules(), "settings": blend_settings()}


def _rules() -> dict:
    return {name: {**{k: v for k, v in rule.items() if k != "size"}, "max_contracts": max_contracts(name)} for name, rule in ACCOUNTS.items()}


# --------------------------------------------------------------------------- words

def _money(value) -> str:
    if value is None:
        return "n/a"
    number = float(value)
    return f"-${abs(number):,.0f}" if number < 0 else f"${number:,.0f}"


def _cents(value) -> str:
    number = float(value)
    return f"-${abs(number):,.2f}" if number < 0 else f"${number:,.2f}"


def _names(row: dict) -> str:
    def one(m):
        detail = ", ".join(part for part in (m.get("size"), m.get("role")) if part)
        return f"{m['title']} {m['root']} {m['timeframe']}" + (f" ({detail})" if detail else "")

    return " + ".join(one(m) for m in row["members"])


def lines(found: dict | None = None, top: int = 3) -> list[str]:
    """The 5:00pm email's weekly blends: the summary for each account and its best blends."""
    found = view() if found is None else found
    if not found.get("computed_at"):
        return ["Weekly blends: the first run has not finished yet."]
    line = found.get("win_line", WIN_LINE)
    out = [
        f"Weekly blends (computed {found['computed_at']}): {found.get('in_week', 0)} of {found.get('measured', 0)} strategies won "
        f"{line:g}% or more of at least {found.get('min_last_week_trades', MIN_LAST_WEEK_TRADES)} trades last week, each as the version "
        f"that won the most (both sides, shorts only, longs only or with the trend). {found.get('blends_tried', 0):,} blends of 2 to 4 "
        "of them on different instruments were tried. Last week's win rate ranks first; the last 2 and 4 weeks are gauges."
    ]
    for account in ("100k", "50k"):
        summary = (found.get("summary") or {}).get(account) or {}
        listed = (found.get("accounts") or {}).get(account) or []
        if not listed:
            out.append(f"{account}: no blend made {_money(found.get('min_per_week', MIN_PER_WEEK))} last week inside this account's limits.")
            continue
        out.append(f"{account}: {summary.get('blends', len(listed))} blends, {summary.get('without_breach', 0)} with no breach on any start day last week.")
        for number, row in enumerate(listed[:top], start=1):
            out.append(
                f"  {number}. {_names(row)}: last week {_money(row.get('last_week'))} on {row.get('last_week_trades')} trades, "
                f"{row.get('last_week_win')}% won; 2 weeks {row.get('win2')}% won, 4 weeks {row.get('win4')}% won; "
                f"drawdown {_money(row['drawdown'])}, at risk if every strategy is stopped once {_money(row.get('at_risk'))}."
            )
    return out
