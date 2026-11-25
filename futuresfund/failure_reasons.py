"""Why scripts fail: the top reasons, counted per failed chart (owner, 2026-11-11).

The acceptance gaps report counts every miss of every attempt, so a chart that ran 300 attempts weighs
300 times. This counts each failed chart once. For every script and chart whose proving stage failed, it
takes the attempt that came closest at that stage (the fewest misses, then the most profit) and judges it
again on today's acceptance boxes. What that attempt still misses is why the chart failed. A reason that is
the closest attempt's only miss is counted on its own too: fixing that one thing would have passed it.

The attempts come from the consistency ledger, which keeps every counted attempt and, from 2026-11-11, what
it missed. A line written before that is judged again here. A chart with no ledger line falls back to the
few attempts its research note keeps.
"""

from __future__ import annotations

import json
import threading
import time
from collections import Counter, defaultdict
from pathlib import Path
from statistics import median

_CACHE = {"at": 0.0, "key": None, "payload": None}
_LOCK = threading.Lock()
CACHE_SECONDS = 600
STAGE_NAMES = {7: "7-day stage", 30: "30-day stage", 90: "90-day stage", 365: "year"}


def _notes() -> Path:
    from futuresfund.learn import NOTES

    return NOTES


def _stages_path(notes: Path) -> Path:
    return notes / "proving" / "stages.json"


def _trials_by_file(notes: Path) -> dict[str, list[dict]]:
    """Every research note's attempts, by the script file the note belongs to."""
    from futuresfund.acceptance_gaps import _SKIP, _trials_of

    found: dict[str, list[dict]] = defaultdict(list)
    for path in notes.glob("*.json"):
        if path.name in _SKIP:
            continue
        try:
            if path.stat().st_size > 8_000_000:
                continue
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        if not isinstance(data, dict) or not data.get("file"):
            continue
        found[str(data["file"])].extend(row for row in _trials_of(data) if isinstance(row, dict))
    return found


def _stage_days(row: dict) -> int:
    from futuresfund.acceptance_gaps import _stage_of

    return _stage_of(row) or 365


def _ledger_by_chart(path: Path | None = None) -> dict[tuple, list[dict]]:
    """The consistency ledger's lines, by script file, instrument, chart and stage."""
    from futuresfund import consistency_track

    found: dict[tuple, list[dict]] = defaultdict(list)
    for line in consistency_track.load(path):
        found[(line.get("file"), line.get("root"), line.get("timeframe"), int(line.get("stage") or 365))].append(line)
    return found


def _closest(rows: list[dict], days: int, limits: dict) -> tuple[dict, dict] | None:
    """The attempt with the fewest misses at this stage, then the most profit, with its misses.

    A ledger line carries its misses. A note's attempt, or a line written before misses were kept, is judged here.
    The attempt comes back as it is shown today (micro_account.view), and the profit that breaks a tie is the
    profit at its solved size, so an attempt kept in full-size dollars is not ranked above one kept on a micro.
    """
    from futuresfund import micro_account
    from futuresfund.consistency_track import as_row
    from futuresfund.objective import acceptance_misses

    best = None
    for item in rows:
        line = "band" in item
        row = as_row(item) if line else item
        if row.get("error") or not int(row.get("trades") or 0):
            continue
        recorded = item.get("misses") if line else None
        missed = recorded if isinstance(recorded, dict) else acceptance_misses(row, days=None if days >= 365 else days, limits=limits)
        row = micro_account.view(row, limits)
        try:
            profit = float(micro_account.account_dollars(row, "net_profit", limits) or 0)
        except (TypeError, ValueError):
            profit = 0.0
        key = (len(missed), -profit)
        if best is None or key < best[0]:
            best = (key, row, missed)
    return (best[1], best[2]) if best else None


def failed_charts(notes: Path | None = None, limits: dict | None = None, since: str = "", ledger: Path | None = None) -> list[dict]:
    """One line per failed chart: the script, the chart, the stage it failed, and what its closest attempt missed.

    net_profit and max_drawdown are the attempt's own dollars (one micro when "trades_on" names a micro).
    "sized" holds them at the solved size, "size" names that size, and "risk" is the risk on one trade there.
    "stop" is the script's stop on its own chart.
    """
    from futuresfund import micro_account

    notes = notes or _notes()
    if limits is None:
        from futuresfund.book import strategy_acceptance

        limits = strategy_acceptance()
    try:
        stages = json.loads(_stages_path(notes).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return []
    trials = _trials_by_file(notes)
    by_chart = _ledger_by_chart(ledger)
    out = []
    for entry in stages.values() if isinstance(stages, dict) else []:
        if not isinstance(entry, dict) or entry.get("status") != "failed":
            continue
        if since and str(entry.get("updated") or "") < since:
            continue
        days = int(entry.get("stage") or 365)
        root, timeframe = str(entry.get("root") or ""), str(entry.get("timeframe") or "")
        rows = by_chart.get((entry.get("file"), root, timeframe, days)) or [
            row for row in trials.get(str(entry.get("file") or ""), [])
            if str(row.get("instrument") or "") == root and str(row.get("timeframe") or "") == timeframe and _stage_days(row) == days
        ]
        closest = _closest(rows, days, limits)
        if closest is None:
            continue
        row, missed = closest
        at = micro_account.sized(row, limits)
        out.append({
            "file": entry.get("file"), "root": root, "timeframe": timeframe, "stage": days, "updated": entry.get("updated"),
            "attempts": len(rows), "misses": missed, "net_profit": row.get("net_profit"), "max_drawdown": row.get("max_drawdown"),
            "trades": row.get("trades"), "win_rate": row.get("win_rate"), "profit_factor": row.get("profit_factor"),
            "stop": (row.get("params") or {}).get("stop_dollars", row.get("stop_dollars")),
            "trades_on": row.get("trades_on"), "size": micro_account.size_text(row, limits), "risk": at["risk"],
            "sized": {"net_profit": at["net_profit"], "max_drawdown": at["max_drawdown"]},
        })
    return out


def _failed_count(notes: Path | None, since: str) -> int:
    try:
        stages = json.loads(_stages_path(notes or _notes()).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return 0
    return sum(
        1 for entry in stages.values()
        if isinstance(entry, dict) and entry.get("status") == "failed" and (not since or str(entry.get("updated") or "") >= since)
    )


def _typical(charts: list[dict], name: str) -> float | None:
    values = [float(c["misses"][name]) for c in charts if c["misses"].get(name) is not None]
    return round(median(values), 2) if values else None


def report(notes: Path | None = None, limits: dict | None = None, since: str = "", top: int = 3, ledger: Path | None = None) -> dict:
    """The reasons the most failed charts' closest attempts still miss, most common first."""
    from futuresfund.objective import MISS_NAMES

    charts = failed_charts(notes, limits, since, ledger)
    # Failed charts with no attempt left to read: neither the ledger nor the note kept one.
    unread = max(0, _failed_count(notes, since) - len(charts))
    counts: Counter = Counter()
    alone: Counter = Counter()
    by_stage: dict = defaultdict(Counter)
    for chart in charts:
        for name in chart["misses"]:
            counts[name] += 1
            by_stage[name][chart["stage"]] += 1
        if len(chart["misses"]) == 1:
            alone[next(iter(chart["misses"]))] += 1
    reasons = []
    for name, count in counts.most_common(top):
        hit = [c for c in charts if name in c["misses"]]
        reasons.append({
            "reason": name,
            "name": MISS_NAMES.get(name, name),
            "charts": count,
            "share": round(100.0 * count / len(charts), 1) if charts else 0.0,
            "only_miss": alone.get(name, 0),
            "typical": _typical(hit, name),
            "stages": {STAGE_NAMES.get(stage, str(stage)): n for stage, n in sorted(by_stage[name].items())},
        })
    return {
        "failed_charts": len(charts),
        "stages": dict(Counter(STAGE_NAMES.get(c["stage"], str(c["stage"])) for c in charts)),
        "reasons": reasons,
        "one_miss_from_passing": sum(alone.values()),
        "unread": unread,
        "since": since,
    }


def _money(value) -> str:
    number = float(value)
    return f"-${abs(number):,.0f}" if number < 0 else f"${number:,.0f}"


def _typical_text(reason: dict, limits: dict | None = None) -> str:
    """The typical value of a miss, in a sentence. The drawdown and the risk on one trade name the limit they are held to.

    A miss recorded from 2026-11-12 holds its number at the solved size. A reason from before that date
    (win rate, trades a year, profit under the drawdown, worst week) keeps its sentence for the lines that hold it.
    """
    from futuresfund import micro_account

    value = reason["typical"]
    if value is None:
        return ""
    name = reason["reason"]
    if name == "drawdown":
        return (f" The typical closest attempt: a drawdown of {_money(value)} at its size, "
                f"over the {_money(micro_account.settings(limits)['max_fall'])} limit.")
    if name == "trade_loss":
        return (f" The typical closest attempt: {_money(value)} at risk on one trade at its size, "
                f"over the {_money(micro_account.settings(limits)['risk_cap'])} limit.")
    if name == "profit":
        return f" The typical closest attempt: {_money(value)} at its size."
    if name in ("under_drawdown", "worst_week"):
        return f" The typical closest attempt: {_money(value)}."
    if name in ("win_rate", "weeks_up", "best_weeks"):
        return f" The typical closest attempt: {value:g} percent."
    if name == "factor":
        return f" The typical closest attempt: a profit factor of {value:g}."
    if name in ("trades", "pace"):
        return f" The typical closest attempt: {value:g} trades."
    return ""


def lines(notes: Path | None = None, limits: dict | None = None, since: str = "", top: int = 3, ledger: Path | None = None) -> list[str]:
    """The report in sentences, for the board, the page and the owner."""
    found = report(notes, limits, since, top, ledger)
    total = found["failed_charts"]
    if not total:
        return ["No failed chart has an attempt to read yet."]
    where = ", ".join(f"{n} at the {stage}" for stage, n in sorted(found["stages"].items(), key=lambda item: -item[1]))
    out = [f"{total} charts failed a proving stage{' since ' + since if since else ''} ({where}). "
           f"{found['one_miss_from_passing']} of them came within one rule of passing."
           + (f" {found['unread']} more failed with no attempt left to read." if found["unread"] else "")]
    for number, reason in enumerate(found["reasons"], start=1):
        stages = ", ".join(f"{n} at the {stage}" for stage, n in reason["stages"].items())
        only = f" For {reason['only_miss']} it was the only miss." if reason["only_miss"] else ""
        out.append(f"{number}. {reason['name'].capitalize()}: missed by the closest attempt on {reason['charts']} of {total} failed charts "
                   f"({reason['share']:g}%; {stages}).{only}{_typical_text(reason, limits)}")
    return out


def cached_report(top: int = 3) -> dict:
    """The report for the page, worked out at most every CACHE_SECONDS."""
    with _LOCK:
        if _CACHE["payload"] is not None and time.time() - _CACHE["at"] < CACHE_SECONDS and _CACHE["key"] == top:
            return _CACHE["payload"]
    payload = {**report(top=top), "lines": lines(top=top)}
    with _LOCK:
        _CACHE.update({"at": time.time(), "key": top, "payload": payload})
    return payload


if __name__ == "__main__":
    import sys

    print("\n".join(lines(since=sys.argv[1] if len(sys.argv) > 1 else "")))
