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

GOAL_PER_STRATEGY = 250.0      # dollars a week for each strategy in a blend: the floor to aim for, never a cap
MIN_WEEKS = 26                 # a blend is judged on at least this many traded weeks it was tested on together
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
REFRESH_SECONDS = 2 * 3600    # the Blend researcher looks again every two hours
BOOT_DELAY_SECONDS = 300

# The owner's two accounts (owner, 2026-11-15/16). The limits on one strategy and on a blend come from the plan:
# drawdown at most half the trail, the worst day at most a quarter of it.
ACCOUNTS = {
    "100k": {
        "label": "100k", "size": 100000, "trail": 3500.0, "lock_at": 3000.0, "open_profit": False, "end_of_day": True,
        "target": 6000.0, "drawdown": 1750.0, "worst_day": 875.0, "worst_week": -875.0,
    },
    "50k": {
        "label": "50k", "size": 50000, "trail": 2000.0, "lock_at": 2600.0, "open_profit": True, "end_of_day": False,
        "target": None, "drawdown": 1000.0, "worst_day": 500.0, "worst_week": -500.0,
    },
}
# A strategy on its own (the account-grade guide, by week). Tightened once the table shows what is reachable.
WEEKS_UP_SHARE = 60.0
RECENT_WEEKS = 6
MIN_PROFIT_FACTOR = 1.3
MIN_TRADES_A_YEAR = 50

GUIDELINES = [
    "Consistency is the key: look for strategies that make money every week, or at least every two weeks. A blend usually has one strategy going for big wins and steadier ones that cover its losses.",
    "Start from a strategy that already makes money on its own. The job is weeks of $250 or more for each strategy, not rescuing a losing script.",
    "$250 a week is the least to aim for, not a target to stop at. Push each strategy's profit as high as it will go.",
    "Set the stop and the target to whatever the strategy needs to reach the profit goal. There is no limit on what one trade risks.",
    "A blend runs on one account, so its strategies are judged together as one result: the worst week, the worst day, the drawdown and no breach of the 50k or 100k trail on any start day are the blend's, never one strategy's alone.",
    "Change input values only. Each script keeps its own exit, and no entry filter is added.",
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


def _read(path: Path, default):
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return default
    return data if isinstance(data, type(default)) else default


def _write(path: Path, data) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(path.name + ".tmp")
    temp.write_text(json.dumps(data, separators=(",", ":"), sort_keys=True), encoding="utf-8")
    os.replace(temp, path)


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


def note_candidates(folder: Path, source: str) -> list[dict]:
    out = []
    for path in sorted(folder.glob("*.json")):
        try:
            notes = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        if not isinstance(notes, dict) or not isinstance(notes.get("instruments"), dict):
            continue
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


def measure_text(candidate: dict, pine: str | None = None, side: str | None = None) -> str:
    """The copy the desk measures: run_text on the side asked for, with a backtest account that cannot run out."""
    text = on_side(run_text(candidate, pine), side)
    return _CAPITAL.sub(f"initial_capital={MEASURE_CAPITAL}", text, count=1)


def candidates() -> list[dict]:
    """Every profitable backtested strategy, once each: the owner's own sets first, then the library, the one-year
    list and the notes. A strategy with a lookback past TradingView's 5,000 bars is left out: it cannot run there."""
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
        if str(row.get("title") or "").strip().lower() in NOT_IN_BLENDS or over_lookback(row.get("params")):
            continue
        seen.add(row["key"])
        out.append(row)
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


def script_view(candidate: dict, side: str | None = None) -> dict | None:
    """The script a blend member runs, as the desk reran it: its settings filled in, the desk's costs and daily close
    added, and for a trend blend member, the one side its trend allows."""
    pine = _script_for(candidate)
    if not pine:
        return None
    root = candidate["root"]
    side = side if side in SIDES else None
    if candidate.get("as_written"):
        # The owner's own script: handed back as written, with only the trend's side added when it is not there.
        own = on_side(pine, side) if side and SIDES[side] not in pine else pine
        return {"title": f"{candidate['title']} — {root} {candidate['timeframe']} (your script)", "pine": own,
                "note": f"Your own script from {candidate.get('source')}, run as written."}
    header = (
        f"// Desk export {time.strftime('%Y-%m-%d')}: {candidate['title']}, {root} {candidate['timeframe']}, from {candidate.get('source') or 'the desk'}.\n"
        f"// Source file: {candidate.get('file') or 'n/a'}  version (source_sha): {candidate.get('source_sha') or 'n/a'}\n"
        "// The exact copy the desk reran for the blends: the settings filled in, desk costs and the 16:00-18:00 flat added.\n"
    )
    if side:
        header += f"// Trend blend copy: {side}s only, the side of {root}'s trend. A {'long' if side == 'short' else 'short'} signal only closes the open trade.\n"
    title = f"{candidate['title']} — {root} {candidate['timeframe']}" + (f" ({side}s only)" if side else "")
    return {"title": title, "pine": header + on_side(run_text(candidate, pine), side),
            "note": f"Settings: {', '.join(f'{k} {v}' for k, v in sorted((candidate.get('params') or {}).items())) or 'as written'}."}


_KNOWN = {"at": 0.0, "by_key": {}}   # the candidates by key, so a click does not rescan every research note
KNOWN_SECONDS = 600


def remember(rows: list[dict]) -> None:
    _KNOWN.update({"at": time.time(), "by_key": {row["key"]: row for row in rows}})


def script_for_key(key: str, side: str | None = None) -> dict | None:
    candidate = _KNOWN["by_key"].get(key)
    if candidate is None or time.time() - _KNOWN["at"] > KNOWN_SECONDS:
        remember(candidates())
        candidate = _KNOWN["by_key"].get(key)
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
        raw = run_pinets(measure_text(candidate, pine), run, timeframe, root)
        trades = [kept for kept in (_per_contract(t, root) for t in raw) if kept and kept["in"] and kept["out"]]
        if not trades:
            raise ValueError("no trades")
        entry.update({
            "trades": trades, "count": len(trades), "net_profit": round(sum(t["pnl"] for t in trades), 2),
            "from": _stamp(int(run[0].epoch)), "through": _stamp(int(run[-1].epoch)),
        })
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


def measure_missing(limit: int | None = None, threads: int = MEASURE_THREADS) -> dict:
    """Measure the candidates with no trades kept yet, a few at a time, saving each as it finishes."""
    from concurrent.futures import ThreadPoolExecutor

    pool = candidates()
    known = fresh_trades()
    todo = [row for row in pool if row["key"] not in known or _retry(known[row["key"]])]
    if limit:
        todo = todo[:limit]
    _STATUS.update({"step": "measuring", "done": 0, "total": len(todo), "current": ""})
    local = threading.local()
    blending = threading.Lock()

    def one(row):
        frames = getattr(local, "frames", None)
        if frames is None:
            frames = local.frames = {}
        _STATUS["current"] = f"{row['title']} {row['root']} {row['timeframe']}"
        entry = measure_one(row, frames)
        with _LOCK:
            store = load_trades()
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
    return {"measured": len(todo), "candidates": len(pool)}


# --------------------------------------------------------------------------- time

def session_day(stamp: str) -> date:
    """The futures session day of a New York 'YYYY-MM-DD HH:MM': from 6:00pm it is the next day."""
    moment = datetime.strptime(stamp[:16], "%Y-%m-%d %H:%M")
    return (moment + timedelta(hours=6)).date()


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
        # Trades in the span on each column: a blend's expectancy is its profit over the trades its sizes take.
        self.N = np.zeros(width)
        for row in trades:
            self.N[row[6]] += 1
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
    return (found["every_period"] and found["drawdown"] <= rule["drawdown"] and -found["worst_day"] <= rule["worst_day"]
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
            if not t_found["every_period"]:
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
    years = max(1e-9, ((span[1] - span[0]).days if span else 365) / 365.0)
    weekly = found["weekly"]
    recent = float(np.sum(weekly[-RECENT_WEEKS:])) if weekly.size else 0.0
    out = {
        "profit": round(found["profit"], 2), "trades": len(pnls), "trades_a_year": round(len(pnls) / years, 1),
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
        "worst_day": round(found["worst_day"], 2), "drawdown": round(found["drawdown"], 2), "recent": round(recent, 2),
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
        "trades": out["trades_a_year"] >= MIN_TRADES_A_YEAR,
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
    return {
        "trades": taken,
        "expectancy": round(found["profit"] / taken, 2) if taken else None,
        "expectancy_r": round(weighted / counted, 3) if weighted is not None and counted else None,
        "key": blend_key(members), "account": account,
        "members": [{**_member_row(m, ladders[i][sized["steps"][i]][0]), "role": part}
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
        "average_per_strategy": round(float(np.mean(weekly)) / len(members), 2) if weekly.size else 0.0,
        "smallest_week": round(float(np.min(weekly)), 2) if weekly.size else 0.0,
        "typical_week": round(float(np.median(weekly)), 2) if weekly.size else 0.0,
        "largest_week": round(float(np.max(weekly)), 2) if weekly.size else 0.0,
        "profit": round(found["profit"], 2), "drawdown": round(found["drawdown"], 2), "worst_day": round(found["worst_day"], 2),
        "breaches": checked["breaches"], "starts": checked["starts"], "first_breach": checked["first_breach"],
        "target_starts": len(to_target),
        "days_to_target": round(sum(to_target) / len(to_target), 1) if to_target else None,
        "correlation": blend.correlation(vec),
        "from": blend.weeks[0].isoformat() if blend.weeks else None,
        "through": (blend.weeks[-1] + timedelta(days=6)).isoformat() if blend.weeks else None,
    }


def _rank(row: dict) -> tuple:
    """No breach first, then consistency (every week up, then the share of weeks up), then the goal and the average."""
    return (row["breaches"] > 0, not row.get("every_week"), -row.get("weeks_up_share", 0.0), -row["weeks_at_goal"],
            -row["average_week"], -row.get("smallest_period", 0.0))


def compute(store: dict | None = None, pool_rows: list[dict] | None = None, limits: dict | None = None) -> dict:
    """The whole table from the kept trades."""
    import numpy as np

    store = fresh_trades() if store is None else store
    pool_rows = distinct(candidates() if pool_rows is None else pool_rows, store)
    remember(pool_rows)
    fee = _micro_fee(limits)
    skip = set(deleted())
    measured, unmeasured, failed, losing = [], [], [], []
    for cand in pool_rows:
        entry = store.get(cand["key"])
        if not isinstance(entry, dict):
            unmeasured.append(cand)
            continue
        if entry.get("error") or not entry.get("trades"):
            failed.append({**_member_row(cand), "error": entry.get("error") or "no trades"})
            continue
        unit = _unit(cand, entry, fee)
        if sum(float(t["pnl"]) for t in unit) <= 0:
            losing.append(_member_row(cand))
            continue
        measured.append((cand, entry, unit))
    rows = []
    r_of = {cand["key"]: expectancy_r(cand, entry) for cand, entry, _unit in measured}
    for cand, entry, _unit_trades in measured:
        try:
            rows.append({**_member_row(cand), **_stats_one(cand, entry, fee)})
        except Exception:
            traceback.print_exc()
    found = _search(measured, skip)
    accounts: dict[str, list[dict]] = {name: [] for name in ACCOUNTS}
    unfit = {name: 0 for name in ACCOUNTS}
    sized = 0
    stats_of = {row["key"]: row for row in rows}
    for group, mix in found["kept"][:SIZED_TRIES]:
        if all(len(capped(rows_of, MEMBER_CAP)) >= SIZED_LIMIT for rows_of in accounts.values()):
            break
        members = [measured[i][0] for i in group]
        member_bases = [bases(measured[i][0], measured[i][1]["trades"], fee) for i in group]
        spans = [_span(measured[i][1]) for i in group]
        span = (max(s[0] for s in spans), min(s[1] for s in spans)) if all(spans) else None
        try:
            blend = Blend(members, member_bases, span)
        except Exception:
            traceback.print_exc()
            continue
        sized += 1
        for account in ACCOUNTS:
            ladders = [rungs(m, account) for m in members]
            result = size_blend(blend, ladders, account, start_steps(ladders, mix))
            if result is None:
                unfit[account] += 1
                continue
            accounts[account].append(_blend_row(members, blend, result, ladders, account, r_of, stats_of, any(int(u) > 1 for u in mix)))
    for account in accounts:
        accounts[account].sort(key=_rank)
        accounts[account] = capped(accounts[account], MEMBER_CAP)
    # How many sized blends each strategy is in, on each account.
    used = {name: {} for name in accounts}
    for account, listed in accounts.items():
        for row in listed:
            for member in row["members"]:
                used[account][member["key"]] = used[account].get(member["key"], 0) + 1
    for row in rows:
        row["in_blends"] = {account: used[account].get(row["key"], 0) for account in accounts}
    summary = {}
    for account, listed in accounts.items():
        averages = [row["average_per_strategy"] for row in listed]
        summary[account] = {
            "blends": len(listed), "without_breach": sum(1 for row in listed if not row["breaches"]),
            "lowest_average_per_strategy": round(min(averages), 2) if averages else None,
            "highest_average_per_strategy": round(max(averages), 2) if averages else None,
            "goal_half_the_weeks": sum(1 for row in listed if row["goal_share"] >= 50.0),
            "every_week": sum(1 for row in listed if row.get("every_week")),
            "did_not_fit": unfit[account],
        }
    hindsight = found["hindsight"]
    if hindsight:
        hindsight = {**hindsight, "members": [_member_row(measured[i][0]) for i in hindsight.pop("group")]}
    closest = [{"members": [_member_row(measured[i][0]) for i in group], "losing_periods": losing_periods,
                "average_per_strategy": round(avg, 2)} for group, losing_periods, avg in found["closest"]]
    averages = found.get("kept_averages") or []
    return {
        "computed_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "goal_per_strategy": GOAL_PER_STRATEGY, "min_weeks": MIN_WEEKS, "sized_limit": SIZED_LIMIT,
        "candidates": len(pool_rows), "measured": len(measured), "unmeasured": len(unmeasured),
        "failed": failed, "losing": losing,
        "blends_tried": found["tried"], "kept_count": found["kept_count"], "sized": sized,
        "mixed_count": found.get("mixed_count", 0), "near_count": found.get("near_count", 0), "period_weeks": PERIOD_WEEKS,
        "unit_average_range": [round(min(averages), 2), round(max(averages), 2)] if averages else None,
        "accounts": {name: listed[:SHOWN] for name, listed in accounts.items()},
        "summary": summary, "hindsight": hindsight, "closest": closest,
        "strategies": sorted(rows, key=lambda row: -row["average_week"]),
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
            known = fresh_trades()
            missing = sum(1 for row in candidates() if row["key"] not in known or _retry(known[row["key"]]))
            if missing:
                _post(f"Measuring {missing} profitable backtested strategies I have not rerun yet. The table fills in every {PARTIAL_EVERY}.", "log")
            measure_missing()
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
            "rules": saved.get("rules") or _rules()}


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
    period = int(found.get("period_weeks") or PERIOD_WEEKS)
    out = [
        f"Weekly blends (computed {found['computed_at']}): {found.get('kept_count', 0):,} blends of 2 to 4 instruments, one strategy on each, "
        f"made money in every {period}-week stretch at one micro each, and {found.get('mixed_count', 0):,} more with another size mix, "
        f"out of {found.get('blends_tried', 0):,} tried from {found.get('measured', 0)} profitable backtested strategies. "
        f"Consistency ranks first; the goal is {_money(GOAL_PER_STRATEGY)} a week for each strategy, and more ranks higher."
    ]
    for account in ("100k", "50k"):
        summary = (found.get("summary") or {}).get(account) or {}
        listed = (found.get("accounts") or {}).get(account) or []
        if not listed:
            out.append(f"{account}: no blend that made money in every {period}-week stretch fits this account's limits yet.")
            continue
        out.append(
            f"{account}: {summary.get('blends', len(listed))} sized blends, {summary.get('without_breach', 0)} with no breach on any start day, "
            f"{summary.get('every_week', 0)} up every single week. "
            f"The average for each strategy runs from {_money(summary.get('lowest_average_per_strategy'))} to "
            f"{_money(summary.get('highest_average_per_strategy'))} a week; {summary.get('goal_half_the_weeks', 0)} reach the goal in at least half the weeks."
        )
        for number, row in enumerate(listed[:top], start=1):
            target = f", +$6,000 in {row['days_to_target']:g} days on average" if row.get("days_to_target") is not None else ""
            expectancy = f"expectancy {_cents(row['expectancy'])} a trade, " if row.get("expectancy") is not None else ""
            if row.get("expectancy_r") is not None:
                expectancy = expectancy.replace(" a trade, ", f" a trade ({row['expectancy_r']:.2f}R), ")
            out.append(
                f"  {number}. {_names(row)}: up {row.get('weeks_up', row['weeks'])} of {row['weeks']} weeks"
                f"{' (every week)' if row.get('every_week') else f', every {period}-week stretch up'}, {row['weeks_at_goal']} at the goal, "
                f"{_money(row['average_per_strategy'])} a week for each strategy (smallest week {_money(row['smallest_week'])}), "
                f"{expectancy}drawdown {_money(row['drawdown'])}, worst day {_money(row['worst_day'])}, "
                f"{row['breaches']} of {row['starts']} start days breached{target}."
            )
    return out
