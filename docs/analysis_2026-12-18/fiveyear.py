"""Run a Pine script over five years of NQ 5-minute bars and report each calendar year, plus the desk's acceptance verdict.

  python fiveyear.py "<path to .pine>" <tag> [--engine runtime|pinets]

Writes runs5y/<tag>.json with every trade, and prints: the whole span, each calendar year, each half of the
last year, by kind, the deepest drawdown episodes, and what objective.acceptance_misses says about each
year (the desk's own one acceptance check, read with the live book's boxes).
"""
from __future__ import annotations

import json
import os
import sys
import tempfile
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent
MAIN = "C:/develop/Python_practice/futuresTradingFund"
_h = tempfile.mkdtemp()
os.environ.setdefault("HOME", _h)
os.environ["USERPROFILE"] = os.environ.get("HOME", _h)
os.environ.setdefault("FUTURES_MAIL_OFF", "1")
os.environ.setdefault("FUTURES_OLLAMA_URL", "http://127.0.0.1:9")
os.environ.setdefault("FUTURES_PINETS_SERVER", "0")
sys.path.insert(0, MAIN)
os.chdir(MAIN)

BARS = HERE / "data" / "nq5_5y.json"
RUNS = HERE / "runs5y"


def kind_of(signal: str) -> str:
    s = str(signal or "")
    if s.startswith("Evening ride"):
        return "EveRide"
    if s.startswith("Ride"):
        return "DayRide"
    if s.startswith("Pull"):
        return "EvePull"
    if s.startswith("Re-entry"):
        return "Retry"
    if s.startswith("Fade"):
        return "Fade"
    if s.startswith("Afternoon"):
        return "Middle"
    if s.startswith("Open"):
        return "Open"
    return s or "?"


def stats(trades: list[dict]) -> dict:
    pnl = [t["pnl"] for t in trades]
    eq = peak = dd = 0.0
    for p in pnl:
        eq += p
        peak = max(peak, eq)
        dd = max(dd, peak - eq)
    wins = [p for p in pnl if p > 0]
    losses = [p for p in pnl if p <= 0]
    return {
        "trades": len(trades), "won": len(wins),
        "win_pct": round(100 * len(wins) / len(trades), 1) if trades else 0.0,
        "net": round(sum(pnl)), "drawdown": round(dd),
        "avg_win": round(sum(wins) / len(wins)) if wins else 0,
        "avg_loss": round(sum(losses) / len(losses)) if losses else 0,
        "biggest_winner": round(max(pnl)) if pnl else 0,
        "biggest_loser": round(min(pnl)) if pnl else 0,
        "profit_factor": round(sum(wins) / abs(sum(losses)), 2) if losses and sum(losses) else None,
    }


def fmt(s: dict) -> str:
    pf = f" pf {s['profit_factor']}" if s["profit_factor"] else ""
    return f"{s['trades']:4d} tr {s['win_pct']:5.1f}% won net ${s['net']:>9,} dd ${s['drawdown']:>8,}{pf}"


def months_up(trades: list[dict]) -> float:
    per = defaultdict(float)
    for t in trades:
        per[t["day"][:7]] += t["pnl"]
    return round(100 * sum(1 for v in per.values() if v > 0) / len(per), 1) if per else 0.0


def as_row(trades: list[dict], sessions: int) -> dict:
    """A run in the shape the desk's acceptance check reads (objective.acceptance_misses)."""
    s = stats(trades)
    per_day = defaultdict(float)
    for t in trades:
        per_day[t["day"]] += t["pnl"]
    return {
        "root": "NQ", "timeframe": "5m", "contract": "NQ",
        "trades": s["trades"], "net_profit": float(s["net"]), "max_drawdown": float(s["drawdown"]),
        "win_rate": s["win_pct"] / 100.0, "winning_trades": s["won"],
        "profit_factor": s["profit_factor"], "biggest_winner": float(s["biggest_winner"]),
        "biggest_loser": float(s["biggest_loser"]), "avg_win": float(s["avg_win"]),
        "avg_loss": float(s["avg_loss"]), "sessions": sessions, "days": sessions,
        "months_up": months_up(trades), "risk": 1000.0,
        "monthly": {k: round(v) for k, v in sorted(_per_month(trades).items())},
    }


def _per_month(trades: list[dict]) -> dict:
    per = defaultdict(float)
    for t in trades:
        per[t["day"][:7]] += t["pnl"]
    return per


def main():
    script_path = Path(sys.argv[1])
    tag = sys.argv[2]
    engine = sys.argv[4] if len(sys.argv) > 4 and sys.argv[3] == "--engine" else "runtime"
    from futuresfund.backtrader_engine import Bar

    rows = json.load(open(BARS))
    bars = [Bar(int(r["t"]), float(r["o"]), float(r["h"]), float(r["l"]), float(r["c"]), float(r["v"])) for r in rows]
    src = script_path.read_text(encoding="utf-8")
    print(f"== {tag}: {script_path.name}, {len(bars):,} bars, engine {engine}", flush=True)
    if engine == "pinets":
        from futuresfund.pinets_engine import run_pinets
        raw = run_pinets(src, bars, "5m", "NQ")
    else:
        from futuresfund.pine_runtime import run_pine
        raw = run_pine(src, bars, {}, root="NQ", timeframe="5m")
    trades = sorted(({
        "entry_time": t["entry_time"][:16], "exit_time": t["exit_time"][:16], "side": t["side"],
        "entry_price": float(t["entry_price"]), "exit_price": float(t["exit_price"]),
        "pnl": round(float(t["pnl"]), 2), "entry_signal": str(t.get("entry_signal") or ""),
        "exit_signal": str(t.get("exit_signal") or ""), "kind": kind_of(t.get("entry_signal")),
        "day": t["entry_time"][:10],
    } for t in raw), key=lambda t: (t["exit_time"], t["entry_time"]))
    RUNS.mkdir(exist_ok=True)
    json.dump({"tag": tag, "script": str(script_path), "engine": engine, "trades": trades},
              open(RUNS / f"{tag}.json", "w"), indent=0)

    sessions_all = len({r["t"] // 86400 for r in rows})
    print(f"whole span   {fmt(stats(trades))}   ({trades[0]['day']} to {trades[-1]['day']})")
    print(f"by kind:     " + "; ".join(f"{k} {stats([t for t in trades if t['kind'] == k])['trades']} tr "
                                       f"{stats([t for t in trades if t['kind'] == k])['win_pct']}% "
                                       f"${stats([t for t in trades if t['kind'] == k])['net']:,}"
                                       for k in sorted({t["kind"] for t in trades})))
    print()
    from futuresfund.objective import acceptance_misses, stage_bars, MISS_NAMES
    from futuresfund.book import strategy_acceptance
    limits = strategy_acceptance()
    bars_year = stage_bars(None, limits)
    print(f"acceptance boxes: at least {bars_year['min_trades']} trades a year (box {'on' if bars_year['use_trades'] else 'OFF'}), "
          f"win rate {limits.get('win_rate')}% (box {'on' if limits.get('use_win_rate') else 'off'}), "
          f"drawdown at most ${bars_year['max_fall']:,.0f} (box {'on' if bars_year['use_drawdown'] else 'off'}), "
          f"stop at most ${bars_year['risk_cap']:,.0f}")
    print(f"{'year':6} {'result':62} {'months up':>10}  acceptance")
    for y in range(2021, 2027):
        part = [t for t in trades if t["day"][:4] == str(y)]
        if not part:
            continue
        sess = len({r["t"] // 86400 for r in rows if datetime.utcfromtimestamp(r["t"]).year == y})
        row = as_row(part, sess)
        misses = acceptance_misses(row, limits=limits)
        verdict = "PASSES" if not misses else "misses " + ", ".join(MISS_NAMES.get(k, k) for k in misses)
        print(f"{y:6} {fmt(stats(part)):62} {months_up(part):9.0f}%  {verdict}")
    row_all = as_row(trades, sessions_all)
    misses_all = acceptance_misses(row_all, limits=limits)
    print(f"{'5y':6} {fmt(stats(trades)):62} {months_up(trades):9.0f}%  " +
          ("PASSES" if not misses_all else "misses " + ", ".join(MISS_NAMES.get(k, k) for k in misses_all)))
    print()
    # the deepest drawdown episodes over the whole span
    eq = peak = 0.0
    peak_i = 0
    episodes = []
    cur = None
    for i, t in enumerate(trades):
        eq += t["pnl"]
        if eq >= peak:
            if cur:
                episodes.append(cur)
                cur = None
            peak, peak_i = eq, i
        else:
            depth = peak - eq
            if cur is None:
                cur = {"from": trades[peak_i]["exit_time"], "pi": peak_i, "depth": depth, "ti": i, "to": None}
            if depth > cur["depth"]:
                cur["depth"], cur["ti"] = depth, i
            cur["to"] = t["exit_time"]
    if cur:
        cur["open"] = True
        episodes.append(cur)
    episodes.sort(key=lambda e: -e["depth"])
    print("deepest drawdown episodes:")
    for e in episodes[:6]:
        seg = trades[e["pi"] + 1: e["ti"] + 1]
        print(f"  ${e['depth']:>9,.0f}  {e['from'][:10]} -> {trades[e['ti']]['exit_time'][:10]} -> "
              f"{'NOT RECOVERED' if e.get('open') else e['to'][:10]}; {len(seg)} trades, {sum(1 for t in seg if t['pnl'] > 0)} won; "
              f"{dict(Counter(t['kind'] for t in seg))}")


if __name__ == "__main__":
    main()
