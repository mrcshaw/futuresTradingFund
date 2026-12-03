"""The account mix: the weekly rule judged on the strategies run together (owner, 2026-11-11).

The owner wants the account to make money in at least 2 of every 4 weeks in a row, with no losing week worse
than $1,000. Hardly any single script can do that: one stop of $500 to $700 and a bad day already cost
$1,000. A mix can, because markets rarely have their bad weeks together. So each script keeps the per-script
rules in objective.py, and this module judges the filed strategies together.

It takes every filed strategy (the library and the one-year list), lines their profit up by calendar week,
and tries every mix of up to four, at most one strategy per market (Nasdaq, S&P 500, Dow, gold, ...). A mix
passes when, over the weeks all its strategies were tested on:
  - every run of 4 weeks in a row has at least 2 weeks that made money,
  - no week lost more than the limit ($1,000 unless the owner sets another),
  - the weeks add up to a profit.

The numbers are hindsight: the mix is chosen on the same year it is judged on. The report also picks a mix on
the first half of the weeks and shows how it did on the second half, which is closer to what running it
would give.

Strategies filed before weeks were kept by calendar week have no week series. measure_missing() reruns them
on the engine and keeps the weeks in researchNotes/account_mix_weeks.json.

Every strategy counts at the size the account trades it (owner, 2026-11-12). A strategy on a full-size chart
(ES, NQ, YM, GC) is counted on its micro: its weeks are kept in one-micro dollars and multiplied by its solved
number of micros (micro_account.sized), so the weeks of a mix are account dollars and the $1,000 week is the
account's. Kept weeks say which contract they are counted on ("trades_on"). Weeks kept for such a chart
before that date are full-size dollars: they are not used, and measure_missing() measures the row again.
"""

from __future__ import annotations

import hashlib
import json
import threading
import time
from itertools import combinations
from pathlib import Path

MIX_WINDOW_WEEKS = 4
MIX_UP_IN_WINDOW = 2
MIX_WORST_WEEK = -1000.0
MIX_MAX_SIZE = 4
MIX_MIN_WEEKS = 26
# A rerun whose trade count differs from the filed count by more than this share is flagged: its weeks may not
# be the weeks of the filed result. The profit is not compared: a row filed before costs were charged on every
# script (ensure_costs) shows more profit than the rerun, and the rerun's after-cost weeks are the ones used.
MATCH_SHARE = 0.05

MARKETS = {
    "NQ": "Nasdaq", "MNQ": "Nasdaq", "ES": "S&P 500", "MES": "S&P 500", "YM": "Dow", "MYM": "Dow",
    "GC": "Gold", "MGC": "Gold", "RTY": "Russell", "M2K": "Russell", "CL": "Oil", "MCL": "Oil",
    "HG": "Copper", "MHG": "Copper",
}

_LOCK = threading.Lock()
_CACHE = {"at": 0.0, "key": None, "payload": None}
CACHE_SECONDS = 300
_MEASURING = {"running": False, "done": 0, "total": 0, "started": ""}


def _store_path() -> Path:
    from futuresfund.learn import NOTES

    return NOTES / "account_mix_weeks.json"


def root_of(row: dict) -> str:
    contract = str(row.get("contract") or row.get("instrument") or "").upper()
    return contract.replace("1!", "").replace("2!", "")


def market_of(row: dict) -> str:
    root = root_of(row)
    return MARKETS.get(root, root)


def row_key(row: dict) -> str:
    """One filed result: its strategy, chart and tested settings."""
    text = json.dumps([row.get("id"), row.get("contract"), row.get("timeframe"), row.get("params") or {}], sort_keys=True, default=str)
    return hashlib.sha1(text.encode("utf-8")).hexdigest()[:16]


def load_store(path: Path | None = None) -> dict:
    try:
        data = json.loads((path or _store_path()).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    return data if isinstance(data, dict) else {}


def _write_store(store: dict, path: Path | None = None) -> None:
    target = path or _store_path()
    target.parent.mkdir(parents=True, exist_ok=True)
    temp = target.with_suffix(".tmp")
    temp.write_text(json.dumps(store, indent=1, sort_keys=True), encoding="utf-8")
    temp.replace(target)


def at_size(row: dict, limits: dict | None = None) -> tuple[dict, int]:
    """The row as it is shown today (micro_account.view), and how many times its one-micro dollars count at its solved size."""
    from futuresfund import micro_account

    seen = micro_account.view(row, limits)
    return seen, int(micro_account.sized(seen, limits)["times"])


def kept_weeks_fit(row: dict, kept: dict) -> bool:
    """False for weeks kept in full-size dollars for a chart whose trades are now counted on a micro."""
    from futuresfund import micro_account

    return bool(kept.get("trades_on")) or not micro_account.signal_root(root_of(row))


def weeks_of(row: dict, store: dict, limits: dict | None = None) -> dict:
    """The row's profit by calendar week at its solved size: its own weeks when it was filed with them, else the rerun's.

    A row on a full-size chart has one-micro weeks (a row filed in full-size dollars is re-priced by
    micro_account.view); they are multiplied by its solved number of micros. A row on its own contract
    is read as it stands.
    """
    seen, times = at_size(row, limits)
    weekly = seen.get("weekly") if isinstance(seen.get("weekly"), dict) else {}
    own = weekly.get("by_week")
    if isinstance(own, dict) and own:
        return {str(k): float(v) * times for k, v in own.items()}
    kept = store.get(row_key(row))
    if isinstance(kept, dict) and isinstance(kept.get("by_week"), dict) and kept_weeks_fit(row, kept):
        return {str(k): float(v) * times for k, v in kept["by_week"].items()}
    return {}


def judge(series: list[dict], worst_limit: float = MIX_WORST_WEEK, weeks: list[str] | None = None) -> dict:
    """The mix's weeks added together, over the weeks every strategy in it was tested on (or the weeks given)."""
    if weeks is None:
        common = set(series[0]) if series else set()
        for one in series[1:]:
            common &= set(one)
        weeks = sorted(common)
    totals = [sum(one.get(week, 0.0) for one in series) for week in weeks]
    count = len(totals)
    ups = [value > 0 for value in totals]
    short = [
        weeks[i] for i in range(0, max(0, count - MIX_WINDOW_WEEKS + 1))
        if sum(ups[i:i + MIX_WINDOW_WEEKS]) < MIX_UP_IN_WINDOW
    ]
    worst = min(totals) if totals else 0.0
    profit = sum(totals)
    breaks = sum(1 for value in totals if value < worst_limit)
    passes = count >= MIX_MIN_WEEKS and not short and worst >= worst_limit and profit > 0
    return {
        "weeks": count,
        "weeks_up": sum(ups),
        "up_share": round(100.0 * sum(ups) / count, 1) if count else 0.0,
        "profit": round(profit, 2),
        "worst_week": round(worst, 2),
        "weeks_over_limit": breaks,
        "short_runs": len(short),
        "first_short_run": short[0] if short else None,
        "from": weeks[0] if weeks else None,
        "through": weeks[-1] if weeks else None,
        "passes": passes,
    }


def _member(row: dict) -> dict:
    """A strategy as a mix lists it. net_profit is at its solved size and "size" names that size ("3 MES", or "" on
    its own contract). "stop" is the script's stop on its own chart and "contracts" what the script trades there."""
    from futuresfund import micro_account

    chosen = micro_account.settings()
    seen, _times = at_size(row, chosen)
    return {
        "id": row.get("id"), "title": row.get("title"), "contract": row.get("contract"), "timeframe": row.get("timeframe"),
        "market": market_of(row), "net_profit": micro_account.account_dollars(seen, "net_profit", chosen),
        "size": micro_account.size_text(seen, chosen), "trades_on": seen.get("trades_on"),
        "stop": (row.get("params") or {}).get("stop_dollars", row.get("stop_dollars")),
        "contracts": (row.get("params") or {}).get("trade_contracts", 1),
    }


def _mixes(candidates: list[tuple[dict, dict]], max_size: int):
    for size in range(1, max_size + 1):
        for group in combinations(range(len(candidates)), size):
            markets = [market_of(candidates[i][0]) for i in group]
            if len(set(markets)) == len(markets):
                yield group


def _closeness(found: dict) -> tuple:
    """How near a failing mix came: fewest short runs, then the fewest weeks over the limit, then the mildest worst week."""
    return (found["short_runs"], found["weeks_over_limit"], -found["worst_week"], -found["profit"])


def find(rows: list[dict], store: dict | None = None, worst_limit: float = MIX_WORST_WEEK, top: int = 5, max_size: int = MIX_MAX_SIZE) -> dict:
    """Every mix of the filed strategies judged on the weekly rule, each at its solved size; the passing ones by profit, else the closest."""
    from futuresfund import micro_account

    store = load_store() if store is None else store
    chosen = micro_account.settings()
    candidates = []
    missing = []
    for row in rows:
        series = weeks_of(row, store, chosen)
        if len(series) >= MIX_MIN_WEEKS:
            candidates.append((row, series))
        else:
            missing.append(_member(row))
    passing, others = [], []
    tried = 0
    for group in _mixes(candidates, max_size):
        tried += 1
        series = [candidates[i][1] for i in group]
        found = judge(series, worst_limit)
        if found["weeks"] < MIX_MIN_WEEKS:
            continue
        (passing if found["passes"] else others).append((group, found))
    passing.sort(key=lambda item: -item[1]["profit"])
    others.sort(key=lambda item: _closeness(item[1]))

    def shown(items):
        return [{"members": [_member(candidates[i][0]) for i in group], **found} for group, found in items[:top]]

    return {
        "rule": rule_text(worst_limit),
        "worst_limit": worst_limit,
        "strategies": len(rows),
        "with_weeks": len(candidates),
        "without_weeks": missing,
        "mixes_tried": tried,
        "passing_count": len(passing),
        "passing": shown(passing),
        "closest": [] if passing else shown(others),
        "single_passing": sum(1 for group, _ in passing if len(group) == 1),
        "hindsight": hindsight(candidates, worst_limit, max_size),
    }


def hindsight(candidates: list[tuple[dict, dict]], worst_limit: float, max_size: int) -> dict:
    """Pick the most profitable passing mix on the first half of its weeks, then judge it on the second half."""
    best = None
    for group in _mixes(candidates, max_size):
        series = [candidates[i][1] for i in group]
        common = set(series[0])
        for one in series[1:]:
            common &= set(one)
        weeks = sorted(common)
        if len(weeks) < MIX_MIN_WEEKS:
            continue
        half = len(weeks) // 2
        first = judge(series, worst_limit, weeks[:half])
        clean = not first["short_runs"] and first["worst_week"] >= worst_limit and first["profit"] > 0
        if clean and (best is None or first["profit"] > best[1]["profit"]):
            best = (group, first, weeks[half:], series)
    if best is None:
        return {"picked": None}
    group, first, later, series = best
    after = judge(series, worst_limit, later)
    after["passes"] = not after["short_runs"] and after["worst_week"] >= worst_limit and after["profit"] > 0
    return {"members": [_member(candidates[i][0]) for i in group], "picked": first, "after": after}


def rule_text(worst_limit: float = MIX_WORST_WEEK) -> str:
    return (f"The mix makes money in at least {MIX_UP_IN_WINDOW} of every {MIX_WINDOW_WEEKS} weeks in a row, "
            f"loses no more than ${abs(worst_limit):,.0f} in any week, and ends in profit. "
            "Each strategy counts at its solved size: the micros named beside it, or its own contract.")


def filed_rows() -> list[dict]:
    """The library and the one-year list, without repeats."""
    from futuresfund import library

    seen, out = set(), []
    for row in list(library._rows()) + list(library._untested_rows()):
        key = row_key(row)
        if key not in seen:
            seen.add(key)
            out.append(row)
    return out


def report(worst_limit: float = MIX_WORST_WEEK, top: int = 5) -> dict:
    rows = filed_rows()
    found = find(rows, load_store(), worst_limit, top)
    return {**found, "measuring": dict(_MEASURING), "lines": lines(found)}


def cached_report(worst_limit: float = MIX_WORST_WEEK, top: int = 5) -> dict:
    key = (round(float(worst_limit), 2), int(top))
    with _LOCK:
        if _CACHE["payload"] is not None and _CACHE["key"] == key and time.time() - _CACHE["at"] < CACHE_SECONDS and not _MEASURING["running"]:
            return {**_CACHE["payload"], "measuring": dict(_MEASURING)}
    payload = report(worst_limit, top)
    with _LOCK:
        _CACHE.update({"at": time.time(), "key": key, "payload": payload})
    return payload


def _money(value) -> str:
    number = float(value or 0)
    return f"-${abs(number):,.0f}" if number < 0 else f"${number:,.0f}"


def _names(members: list[dict]) -> str:
    return " + ".join(
        f"{m['contract']} {m['timeframe']} {str(m['title'] or '').split(' — ')[0]}" + (f" ({m['size']})" if m.get("size") else "")
        for m in members
    )


def _numbers(found: dict) -> str:
    return (f"{_money(found['profit'])} over {found['weeks']} weeks, up in {found['weeks_up']} ({found['up_share']:g}%), "
            f"worst week {_money(found['worst_week'])}")


def lines(found: dict) -> list[str]:
    out = [found["rule"]]
    if found["without_weeks"]:
        out.append(f"{len(found['without_weeks'])} of {found['strategies']} filed strategies have no weeks recorded yet and were left out.")
    out.append(f"{found['mixes_tried']:,} mixes of {found['with_weeks']} strategies tried (up to {MIX_MAX_SIZE}, one per market). "
               f"{found['passing_count']} pass.")
    for number, mix in enumerate(found["passing"], start=1):
        out.append(f"{number}. {_names(mix['members'])}: {_numbers(mix)}.")
    for number, mix in enumerate(found["closest"], start=1):
        reasons = []
        if mix["short_runs"]:
            reasons.append(f"{mix['short_runs']} runs of 4 weeks with fewer than 2 up weeks")
        if mix["weeks_over_limit"]:
            reasons.append(f"{mix['weeks_over_limit']} weeks lost more than ${abs(found['worst_limit']):,.0f}")
        out.append(f"Closest {number}. {_names(mix['members'])}: {_numbers(mix)}. Missed by {', '.join(reasons) or 'a loss'}.")
    hind = found.get("hindsight") or {}
    if hind.get("picked"):
        after = hind["after"]
        out.append(f"Picked on the first half: {_names(hind['members'])}. Second half: {_numbers(after)}, "
                   + ("still passes." if after["passes"] else "does not pass.") + " Expect real results nearer the second half.")
    return out


def _epoch_of(text) -> int | None:
    """A New York 'YYYY-MM-DD HH:MM' time as a UTC epoch."""
    from datetime import datetime

    from futuresfund.objective import ET

    try:
        return int(datetime.strptime(str(text or "")[:16], "%Y-%m-%d %H:%M").replace(tzinfo=ET).timestamp())
    except ValueError:
        return None


def measure_missing(slot: int = 3, limit: int | None = None, redo: bool = False) -> dict:
    """Rerun filed strategies with no calendar weeks on the engine and keep their weeks.

    The engine counts a full-size chart's trades on its micro, so the weeks kept for such a row are
    one-micro dollars and the entry names the micro ("trades_on"). Weeks kept in full-size dollars
    before that are not read by weeks_of, so their rows are measured again here.
    """
    from futuresfund.backtrader_engine import run_script
    from futuresfund.learn import _with_contract_point
    from futuresfund.library import _measured_script
    from futuresfund.research_bars import research_series
    from futuresfund.strategy import pine_text

    if _MEASURING["running"]:
        return {"started": False, "reason": "already measuring"}
    store = load_store()
    todo = [row for row in filed_rows() if redo or len(weeks_of(row, store)) < MIX_MIN_WEEKS]
    if limit:
        todo = todo[:limit]
    _MEASURING.update({"running": True, "done": 0, "total": len(todo), "started": time.strftime("%Y-%m-%d %H:%M:%S")})
    frames: dict = {}
    done = []
    try:
        for row in todo:
            root, timeframe = root_of(row), str(row.get("timeframe") or "")
            pine = _measured_script(row.get("source_sha")) or pine_text(str(row.get("file") or ""))
            entry = {"id": row.get("id"), "at": time.strftime("%Y-%m-%d %H:%M:%S")}
            if not pine:
                entry["error"] = "script not found"
            else:
                through = _epoch_of(row.get("tested_through"))
                frame_key = (root, timeframe, bool(through))
                if frame_key not in frames:
                    frames[frame_key] = research_series(root, timeframe, until_hole=not through)
                bars = frames[frame_key]
                if through:
                    # The year the row was filed on: its bars end where its test ended.
                    bars = [bar for bar in bars if int(bar.get("t") or 0) <= through]
                params = _with_contract_point(dict(row.get("params") or {}), root)
                measured = run_script(pine, bars, timeframe, params, None, root, "account mix weeks", slot) or {}
                weekly = measured.get("weekly") if isinstance(measured.get("weekly"), dict) else {}
                if measured.get("error") or not weekly.get("by_week"):
                    entry["error"] = str(measured.get("error") or "no weeks returned")
                else:
                    # The filed profit in the rerun's dollars: one micro on a full-size chart.
                    filed = float(at_size(row)[0].get("net_profit") or 0)
                    rerun = float(measured.get("net_profit") or 0)
                    entry.update({
                        "trades_on": measured.get("trades_on"),
                        "by_week": weekly["by_week"], "net_profit": rerun, "filed_profit": filed, "trades": measured.get("trades"),
                        "filed_trades": row.get("trades"), "tested_from": measured.get("tested_from"), "tested_through": measured.get("tested_through"),
                        "matches": abs(int(measured.get("trades") or 0) - int(row.get("trades") or 0)) <= MATCH_SHARE * max(int(row.get("trades") or 0), 1),
                    })
            store = load_store()
            store[row_key(row)] = entry
            _write_store(store)
            done.append(entry)
            _MEASURING["done"] += 1
    finally:
        _MEASURING["running"] = False
        with _LOCK:
            _CACHE["payload"] = None
    return {"measured": len(done), "errors": sum(1 for e in done if e.get("error")), "mismatched": sum(1 for e in done if e.get("by_week") and not e.get("matches"))}


def measure_in_background(slot: int = 3) -> dict:
    if _MEASURING["running"]:
        return {"started": False, **_MEASURING}
    threading.Thread(target=measure_missing, kwargs={"slot": slot}, daemon=True, name="account-mix-weeks").start()
    return {"started": True}


if __name__ == "__main__":
    import sys

    limit = float(sys.argv[1]) if len(sys.argv) > 1 else MIX_WORST_WEEK
    print("\n".join(report(-abs(limit))["lines"]))
