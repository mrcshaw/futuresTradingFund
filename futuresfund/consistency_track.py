"""A ledger of every counted backtest: its stop, its weeks, and whether it passed (owner, 2026-11-11).

The owner wants strategies that risk under $500 a trade (the stop times the contracts traded) and make money most weeks, on every instrument
the desk trades. The research notes keep each script's attempts, but nothing compared them across
scripts by the size of the stop. This ledger does. One line a counted attempt, appended as the search
runs, and a report that groups them by stop band, stage and instrument: how often each band passes,
how many of its weeks are up, and how bad its worst week is. The report also names the charts that
have no passing result under $500 yet, so the researchers know where to look.

From 2026-11-12 a run on a full-size chart is counted on its micro and its size is solved, so the stop
no longer says what a trade risks. Such a line keeps the contract its trades are counted on, its micros,
the risk on one trade and the profit and drawdown at that size, and the ratio (profit / drawdown). Its
net_profit and max_drawdown are for one micro. It is not put in a stop band: its band is MICRO_BAND, one
group of its own, so lines in one-micro dollars are never summed with lines in full-size dollars.
"""

from __future__ import annotations

import json
import threading
import time
from collections import defaultdict
from pathlib import Path
from statistics import median

LEDGER = Path(__file__).resolve().parent / "researchNotes" / "consistency" / "attempts.jsonl"
SMALL_STOP = 500.0           # the owner's line: a stop under this is a small stop
BANDS = (("under $500", 0.0, 500.0), ("$500 to $699", 500.0, 700.0), ("$700 and up", 700.0, float("inf")))
# The band of every line whose trades are counted on a micro. Its size is solved inside the risk limit.
MICRO_BAND = "sized on micros"
# What a micro line keeps beside its one-micro dollars, so it can be judged again as the same row.
MICRO_KEYS = ("signals_on", "trades_on", "unit_contracts", "unit_risk", "micro_commission", "full_size")
STAGES = (7, 30, 90, 365)
_LOCK = threading.Lock()


def risk_of(stop, contracts=1):
    """The dollars one losing trade risks: the stop times the contracts traded. None when the run set no stop."""
    try:
        value = float(stop)
    except (TypeError, ValueError):
        return None
    try:
        count = max(1, int(contracts or 1))
    except (TypeError, ValueError):
        count = 1
    return value * count


def stop_band(stop, contracts=1) -> str:
    """The band of the risk on one trade (stop times contracts), or 'no stop' when the run set none."""
    value = risk_of(stop, contracts)
    if value is None:
        return "no stop"
    for name, low, high in BANDS:
        if low <= value < high:
            return name
    return "no stop"


def entry(row: dict, *, file: str, root: str, timeframe: str, stage_days: int | None, passed: bool, limits: dict | None = None) -> dict:
    """One ledger line from a counted attempt's row.

    "stop" is the script's stop on its own chart. For a row counted on a micro, "risk" is the risk on one
    trade at its solved size, "sized" the profit and drawdown at that size, and "band" is MICRO_BAND;
    net_profit and max_drawdown stay for one micro. A row on its own contract keeps its stop band.
    limits are the acceptance numbers to judge with (the saved ones when left out).
    """
    from futuresfund import micro_account

    params = row.get("params") if isinstance(row.get("params"), dict) else {}
    weekly = row.get("weekly") if isinstance(row.get("weekly"), dict) else {}
    stop = params.get("stop_dollars", row.get("stop_dollars"))
    chosen = micro_account.settings(limits)
    at = micro_account.sized(row, chosen) if row.get("trades_on") else None
    return {
        "at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "file": file,
        "root": root,
        "timeframe": timeframe,
        "stage": int(stage_days) if stage_days else 365,
        "stop": stop,
        "contracts": params.get("trade_contracts", 1),
        "risk": at["risk"] if at else risk_of(stop, params.get("trade_contracts", 1)),
        "band": MICRO_BAND if at else stop_band(stop, params.get("trade_contracts", 1)),
        "micros": at["micros"] if at else None,
        "sized": {"net_profit": at["net_profit"], "max_drawdown": at["max_drawdown"]} if at else None,
        "ratio": micro_account.ratio_of(row, chosen),
        **{name: row.get(name) for name in MICRO_KEYS},
        "net_profit": row.get("net_profit"),
        "max_drawdown": row.get("max_drawdown"),
        "trades": row.get("trades"),
        "win_rate": row.get("win_rate"),
        "profit_factor": row.get("profit_factor"),
        "biggest_loser": row.get("biggest_loser"),
        "held_loser": row.get("held_loser"),
        "weeks": weekly.get("weeks"),
        "weeks_up": weekly.get("weeks_up"),
        "up_share": weekly.get("up_share"),
        "worst_week": weekly.get("worst_week"),
        "median_week": weekly.get("median_week"),
        "top_share": weekly.get("top_share"),
        "weeks_down": weekly.get("weeks_down"),
        "down_share": weekly.get("down_share"),
        "passed": bool(passed),
        "misses": misses_of(row, stage_days, limits),
        # Kept from 2026-11-12 so a near miss can be run again and filed later: the attempt's full settings,
        # the saved copy of the script it ran (researchNotes/script_versions/<source_sha>.pine, kept for a
        # profitable run) and the bars it was measured on. Before this a line kept only the stop.
        "params": params,
        "source_sha": row.get("source_sha"),
        "tested_from": row.get("tested_from"),
        "tested_through": row.get("tested_through"),
    }


def misses_of(row: dict, stage_days: int | None, limits: dict | None = None) -> dict:
    """What this attempt misses on today's acceptance boxes, judged at its own stage. Empty when it passes."""
    try:
        from futuresfund.objective import acceptance_misses

        return acceptance_misses(row, days=stage_days, limits=limits)
    except Exception:
        return {}


def as_row(line: dict) -> dict:
    """A ledger line as an attempt row, so a line written before misses were kept can be judged again.

    The line has no profit by window or price dips, so the drawdown is read whole. A line counted on a
    micro comes back as that micro row. A line in full-size dollars names its instrument, so
    micro_account.view re-prices it on the micro like every other result stored before 2026-11-12.
    """
    weekly = {name: line.get(name) for name in ("weeks", "weeks_up", "up_share", "weeks_down", "down_share", "worst_week", "median_week", "top_share")}
    kept = line.get("params") if isinstance(line.get("params"), dict) else {}
    return {
        "params": {**kept, "stop_dollars": line.get("stop"), "trade_contracts": line.get("contracts") or 1},
        **{name: line.get(name) for name in ("source_sha", "tested_from", "tested_through") if line.get(name)},
        **{name: line.get(name) for name in MICRO_KEYS if line.get(name) is not None},
        "instrument": line.get("root"),
        "stop_dollars": line.get("stop"),
        **{name: line.get(name) for name in ("net_profit", "max_drawdown", "trades", "win_rate", "profit_factor", "biggest_loser", "held_loser")},
        "weekly": weekly if weekly.get("weeks") else {},
    }


# The ledger rotates when it grows past this, so reading it stays quick: the engines write about 90 MB of attempts
# a day, and by 2026-12-02 the one file had reached 1.9 GB and slowed every failure-reasons report (owner: the
# application was not responsive). The rotated part is gzipped beside it; reports read the live file only.
ROTATE_BYTES = 256 * 1024 * 1024


def _rotate(target: Path) -> None:
    """Move a full ledger aside and gzip it in the background. Callers hold _LOCK."""
    import gzip
    import shutil

    stamp = time.strftime("%Y-%m-%d_%H%M%S")
    aside = target.with_name(f"{target.stem}_{stamp}{target.suffix}")
    number = 1
    while aside.exists() or Path(f"{aside}.gz").exists():
        number += 1
        aside = target.with_name(f"{target.stem}_{stamp}-{number}{target.suffix}")
    target.replace(aside)

    def pack():
        try:
            with open(aside, "rb") as raw, gzip.open(f"{aside}.gz", "wb") as packed:
                shutil.copyfileobj(raw, packed)
            aside.unlink()
        except OSError:
            pass  # the plain rotated file stays; the next rotation tries again

    threading.Thread(target=pack, daemon=True, name="consistency-rotate").start()


def record(row: dict, *, file: str, root: str, timeframe: str, stage_days: int | None, passed: bool, path: Path | None = None, limits: dict | None = None) -> dict | None:
    """Append one counted attempt. A run with an error or no trades is not a result and is not kept."""
    if not isinstance(row, dict) or row.get("error") or not int(row.get("trades") or 0):
        return None
    line = entry(row, file=file, root=root, timeframe=timeframe, stage_days=stage_days, passed=passed, limits=limits)
    target = path or LEDGER
    try:
        with _LOCK:
            target.parent.mkdir(parents=True, exist_ok=True)
            try:
                if target.stat().st_size > ROTATE_BYTES:
                    _rotate(target)
            except OSError:
                pass
            with open(target, "a", encoding="utf-8") as handle:
                handle.write(json.dumps(line, default=str) + "\n")
    except OSError:
        return None
    return line


def load(path: Path | None = None) -> list[dict]:
    rows = []
    try:
        with open(path or LEDGER, encoding="utf-8") as handle:
            for text in handle:
                try:
                    item = json.loads(text)
                except json.JSONDecodeError:
                    continue
                if isinstance(item, dict):
                    if "risk" not in item:
                        # Rows seeded before the risk field: the band follows the stop times the contracts.
                        item["risk"] = risk_of(item.get("stop"), item.get("contracts"))
                        item["band"] = stop_band(item.get("stop"), item.get("contracts"))
                    rows.append(item)
    except OSError:
        pass
    return rows


def _account_profit(line: dict) -> float | None:
    """A line's profit in account dollars: at its solved size when it is counted on a micro, else as it ran."""
    sized = line.get("sized") if isinstance(line.get("sized"), dict) else {}
    value = sized.get("net_profit") if sized.get("net_profit") is not None else line.get("net_profit")
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _best_profit(rows: list[dict]) -> float | None:
    return max((profit for profit in map(_account_profit, rows) if profit is not None), default=None)


def _summary(rows: list[dict]) -> dict:
    """One group's counts. best_profit is in account dollars (_account_profit); worst_week is as the lines hold it."""
    passed = [r for r in rows if r.get("passed")]
    shares = [float(r["up_share"]) for r in rows if r.get("up_share") is not None]
    worst = [float(r["worst_week"]) for r in rows if r.get("worst_week") is not None]
    return {
        "attempts": len(rows),
        "passed": len(passed),
        "pass_rate": round(100.0 * len(passed) / len(rows), 1) if rows else None,
        "weeks_up_share": round(median(shares), 1) if shares else None,
        "worst_week": round(median(worst), 2) if worst else None,
        "best_profit": _best_profit(rows),
    }


def report(path: Path | None = None, roots=None) -> dict:
    """The ledger grouped by band and stage, and by instrument and band, with the charts still without a small-risk pass.

    The bands are the three stop bands and MICRO_BAND. A line sized on micros counts as a small-risk
    attempt beside the lines with a stop under $500: its size keeps the risk on one trade inside the limit.
    """
    rows = load(path)
    by_band_stage: dict = defaultdict(list)
    by_root_band: dict = defaultdict(list)
    charts: dict = defaultdict(list)
    for row in rows:
        by_band_stage[(row.get("band"), row.get("stage"))].append(row)
        by_root_band[(row.get("root"), row.get("band"))].append(row)
        charts[(row.get("root"), row.get("timeframe"))].append(row)
    bands = {}
    for name in [band[0] for band in BANDS] + [MICRO_BAND]:
        bands[name] = {str(stage): _summary(by_band_stage.get((name, stage), [])) for stage in STAGES}
    instruments: dict = defaultdict(dict)
    for (root, band), items in by_root_band.items():
        instruments[root][band] = _summary(items)
    small = (BANDS[0][0], MICRO_BAND)
    missing = []
    for root, timeframe in sorted(charts):
        items = charts[(root, timeframe)]
        small_rows = [r for r in items if r.get("band") in small]
        if not any(r.get("passed") and r.get("stage") == 365 for r in small_rows):
            missing.append({"root": root, "timeframe": timeframe, "small_stop_attempts": len(small_rows), "best_small_stop_profit": _best_profit(small_rows)})
    for root in roots or ():
        if not any(key[0] == root for key in charts):
            missing.append({"root": root, "timeframe": "all", "small_stop_attempts": 0, "best_small_stop_profit": None})
    return {"attempts": len(rows), "bands": bands, "instruments": dict(instruments), "no_small_stop_year_pass": missing}


def lines(path: Path | None = None, roots=None) -> list[str]:
    """The report in sentences, for the board and the owner."""
    found = report(path, roots)
    out = [f"{found['attempts']:,} counted attempts in the consistency ledger."]
    for band, stages in found["bands"].items():
        parts = []
        for stage, item in stages.items():
            if not item["attempts"]:
                continue
            weeks = f", {item['weeks_up_share']:g}% of weeks up" if item["weeks_up_share"] is not None else ""
            worst = f", worst week ${item['worst_week']:,.0f}" if item["worst_week"] is not None else ""
            parts.append(f"{stage}-day: {item['passed']} of {item['attempts']} passed ({item['pass_rate']:g}%){weeks}{worst}")
        if parts:
            out.append(("Sized on micros (worst week for one micro). " if band == MICRO_BAND else f"Stops {band}. ") + "; ".join(parts) + ".")
    for item in found["no_small_stop_year_pass"]:
        attempts = item["small_stop_attempts"]
        best = f", best ${item['best_small_stop_profit']:,.0f} at its size" if item["best_small_stop_profit"] is not None else ""
        out.append(f"{item['root']} {item['timeframe']}: no year pass sized on micros or with a stop under $500 yet ({attempts} such attempts{best}).")
    return out


if __name__ == "__main__":
    print("\n".join(lines()))
