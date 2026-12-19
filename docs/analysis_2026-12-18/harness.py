"""Backtest harness for the combined NQ script on the desk's own engine (last 365 days of 5-minute NQ bars).

Usage (always with the desk's Python):
  PY="C:/develop/Python_practice/futuresTradingFund/.venv-speech/Scripts/python"
  $PY harness.py run --tag baseline                      # defaults as written in the script
  $PY harness.py run --tag no_ride --set use_ride=false --set ev_use_ride=false
  $PY harness.py run --tag retry_any --set retry_on_run="No retry on any run-away" --set ride_after="Open trade win only"
  $PY harness.py show baseline                           # summary of a finished run
  $PY harness.py dips baseline [--min 3000]              # the drawdown episodes (peak to trough) with the trades in them
  $PY harness.py compare baseline no_ride                # trades only in one of the two runs, and the summaries side by side
  $PY harness.py trades baseline [--kind Retry] [--from 2026-03-01] [--to 2026-04-01]   # list trades
  $PY harness.py days baseline                           # per-day P&L table (day trades, rides, evening) as CSV
  $PY harness.py features                                # per-day market features (opening candle size, night range, run-away size ...) as CSV

--set accepts any input of the script: name=value. Booleans true/false, numbers, or quoted option text.
Each run is cached by its settings in runs/<hash>.json and also saved as runs/<tag>.json. A run takes about a minute.
Results are on the desk runtime (futuresfund.pine_runtime); --engine pinets uses the PineTS engine instead.
Costs: $5.50 a side and 1 tick, as the script declares. One contract. Net P&L is per trade after costs.
The year is split at 2026-06-18 into two halves (first/second) for the hindsight check.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
import tempfile
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent
MAIN = "C:/develop/Python_practice/futuresTradingFund"
SCRIPT = Path("C:/develop/Python_practice/futuresTradingFund/.claude/worktrees/objective-rosalind-c630cc/strategy_picks/NQ/Broad market NQ Open + Evening Pull 2 to 1 + Rides Combined 5m.pine")
BARS = HERE / "data" / "nq5_filled.json"
RUNS = HERE / "runs"
MID = "2026-06-18"

_tmp_home = tempfile.mkdtemp(prefix="harness_home_")
os.environ.setdefault("HOME", _tmp_home)
os.environ["USERPROFILE"] = os.environ.get("HOME", _tmp_home)
os.environ.setdefault("FUTURES_MAIL_OFF", "1")
os.environ.setdefault("FUTURES_OLLAMA_URL", "http://127.0.0.1:9")
os.environ.setdefault("FUTURES_PINETS_SERVER", "0")
if MAIN not in sys.path:
    sys.path.insert(0, MAIN)
os.chdir(MAIN)


def load_bars(path: Path = BARS):
    from futuresfund.backtrader_engine import Bar

    rows = json.load(open(path))
    return [Bar(int(r["t"]), float(r["o"]), float(r["h"]), float(r["l"]), float(r["c"]), float(r["v"])) for r in rows]


def set_input(src: str, name: str, value: str) -> str:
    """Replace the default of one input in the script text."""
    pat = re.compile(rf"^({re.escape(name)}\s*= input\.(float|int|bool|string)\()([^,]+|\"[^\"]*\"),", re.M)
    m = pat.search(src)
    if not m:
        raise SystemExit(f"no input named {name!r} in the script")
    kind = m.group(2)
    if kind == "string":
        v = value.strip().strip('"').strip("'")
        rep = f'{m.group(1)}"{v}",'
    elif kind == "bool":
        v = value.strip().lower()
        if v not in ("true", "false"):
            raise SystemExit(f"{name} is a bool: use true or false")
        rep = f"{m.group(1)}{v},"
    else:
        float(value)
        rep = f"{m.group(1)}{value.strip()},"
    return src[: m.start()] + rep + src[m.end():]


def kind_of(trade: dict) -> str:
    sig = str(trade.get("entry_signal") or "")
    if sig.startswith("Evening ride"):
        return "EveRide"
    if sig.startswith("Ride"):
        return "DayRide"
    if sig.startswith("Pull"):
        return "EvePull"
    if sig.startswith("Re-entry"):
        return "Retry"
    if sig.startswith("Fade"):
        return "Fade"
    if sig.startswith("Afternoon"):
        return "Middle"
    if sig.startswith("Open"):
        return "Open"
    return sig or "?"


def day_of(trade: dict) -> str:
    """The trading day a trade belongs to: its entry date (evening entries are 18:05 to midnight, so the evening's date)."""
    return trade["entry_time"][:10]


def run_script(settings: dict, engine: str = "runtime", bars_path: Path = BARS) -> list[dict]:
    src = SCRIPT.read_text(encoding="utf-8")
    for k, v in settings.items():
        src = set_input(src, k, v)
    bars = load_bars(bars_path)
    if engine == "pinets":
        from futuresfund.pinets_engine import run_pinets

        trades = run_pinets(src, bars, "5m", "NQ")
    else:
        from futuresfund.pine_runtime import run_pine

        trades = run_pine(src, bars, {}, root="NQ", timeframe="5m")
    out = []
    for t in trades:
        out.append({
            "entry_time": t["entry_time"][:16], "exit_time": t["exit_time"][:16], "side": t["side"],
            "entry_price": float(t["entry_price"]), "exit_price": float(t["exit_price"]), "pnl": round(float(t["pnl"]), 2),
            "entry_signal": str(t.get("entry_signal") or ""), "exit_signal": str(t.get("exit_signal") or ""),
            "kind": kind_of(t), "day": t["entry_time"][:10], "weekday": datetime.strptime(t["entry_time"][:10], "%Y-%m-%d").strftime("%a"),
        })
    out.sort(key=lambda t: (t["exit_time"], t["entry_time"]))
    return out


def stats(trades: list[dict]) -> dict:
    pnl = [t["pnl"] for t in trades]
    eq = peak = dd = 0.0
    for p in pnl:
        eq += p
        peak = max(peak, eq)
        dd = max(dd, peak - eq)
    wins = sum(1 for p in pnl if p > 0)
    return {"trades": len(trades), "won": wins, "win_pct": round(100 * wins / len(trades), 1) if trades else 0.0,
            "net": round(sum(pnl)), "drawdown": round(dd), "avg_win": round(sum(p for p in pnl if p > 0) / max(1, wins)),
            "avg_loss": round(sum(p for p in pnl if p <= 0) / max(1, len(pnl) - wins))}


def summarize(trades: list[dict]) -> dict:
    s = {"all": stats(trades)}
    s["first_half"] = stats([t for t in trades if t["day"] < MID])
    s["second_half"] = stats([t for t in trades if t["day"] >= MID])
    s["by_kind"] = {k: stats([t for t in trades if t["kind"] == k]) for k in sorted({t["kind"] for t in trades})}
    s["by_weekday"] = {k: stats([t for t in trades if t["weekday"] == k]) for k in ("Mon", "Tue", "Wed", "Thu", "Fri", "Sun")}
    s["by_month"] = {k: stats([t for t in trades if t["day"][:7] == k]) for k in sorted({t["day"][:7] for t in trades})}
    s["day_side"] = stats([t for t in trades if t["kind"] in ("Open", "Retry", "Fade", "Middle", "DayRide")])
    s["evening_side"] = stats([t for t in trades if t["kind"] in ("EvePull", "EveRide")])
    # did a ride turn a won day (or evening) into a loss?
    own = defaultdict(float)
    total = defaultdict(float)
    for t in trades:
        key = (t["day"], "eve" if t["kind"] in ("EvePull", "EveRide") else "day")
        total[key] += t["pnl"]
        if t["kind"] not in ("DayRide", "EveRide"):
            own[key] += t["pnl"]
    s["won_days_flipped_by_a_ride"] = sum(1 for k in total if own[k] > 0 and total[k] <= 0)
    s["days_with_a_trade"] = len({t["day"] for t in trades})
    return s


def settings_key(settings: dict, engine: str) -> str:
    text = json.dumps({"engine": engine, "settings": dict(sorted(settings.items())), "script": SCRIPT.stat().st_mtime_ns, "bars": BARS.stat().st_mtime_ns}, sort_keys=True)
    return hashlib.sha1(text.encode()).hexdigest()[:12]


def do_run(args):
    settings = {}
    for item in args.set or []:
        if "=" not in item:
            raise SystemExit(f"--set wants name=value, got {item!r}")
        k, v = item.split("=", 1)
        settings[k.strip()] = v.strip()
    RUNS.mkdir(exist_ok=True)
    key = settings_key(settings, args.engine)
    cached = RUNS / f"{key}.json"
    if cached.exists() and not args.fresh:
        data = json.load(open(cached))
    else:
        trades = run_script(settings, args.engine)
        data = {"tag": args.tag, "engine": args.engine, "settings": settings, "summary": summarize(trades), "trades": trades}
        json.dump(data, open(cached, "w"), indent=0)
    data["tag"] = args.tag
    json.dump(data, open(RUNS / f"{args.tag}.json", "w"), indent=0)
    print_summary(data)


def load_run(tag: str) -> dict:
    path = RUNS / f"{tag}.json"
    if not path.exists():
        raise SystemExit(f"no run named {tag!r} (looked for {path})")
    return json.load(open(path))


def fmt(s: dict) -> str:
    return f"{s['trades']:4d} tr {s['win_pct']:5.1f}% won net ${s['net']:>8,} dd ${s['drawdown']:>7,} (avg win ${s['avg_win']:,}, avg loss ${s['avg_loss']:,})"


def print_summary(data: dict):
    s = data["summary"]
    print(f"== {data['tag']}  engine={data['engine']}  settings={data['settings']}")
    print(f"all          {fmt(s['all'])}")
    print(f"first half   {fmt(s['first_half'])}")
    print(f"second half  {fmt(s['second_half'])}")
    print(f"day side     {fmt(s['day_side'])}")
    print(f"evening side {fmt(s['evening_side'])}")
    for k, v in s["by_kind"].items():
        print(f"  {k:8} {fmt(v)}")
    print("by weekday: " + "; ".join(f"{k} {v['trades']} tr {v['win_pct']}% ${v['net']:,}" for k, v in s["by_weekday"].items() if v["trades"]))
    print("by month:   " + "; ".join(f"{k} ${v['net']:,}" for k, v in s["by_month"].items()))
    print(f"won days or evenings a ride turned into a loss: {s['won_days_flipped_by_a_ride']}; days with a trade: {s['days_with_a_trade']}")


def do_show(args):
    print_summary(load_run(args.tag))


def do_dips(args):
    data = load_run(args.tag)
    trades = data["trades"]
    eq = peak = 0.0
    peak_i = 0
    episodes = []
    cur = None
    for i, t in enumerate(trades):
        eq += t["pnl"]
        if eq >= peak:
            if cur is not None:
                episodes.append(cur)
                cur = None
            peak, peak_i = eq, i
        else:
            depth = peak - eq
            if cur is None:
                cur = {"from": trades[peak_i]["exit_time"], "peak_index": peak_i, "trough": depth, "trough_index": i, "to": None}
            if depth > cur["trough"]:
                cur["trough"], cur["trough_index"] = depth, i
            cur["to"] = t["exit_time"]
    if cur is not None:
        cur["open"] = True
        episodes.append(cur)
    episodes = [e for e in episodes if e["trough"] >= args.min]
    episodes.sort(key=lambda e: -e["trough"])
    print(f"== {args.tag}: {len(episodes)} drawdown episodes deeper than ${args.min:,} (peak -> trough -> recovered)")
    for e in episodes:
        seg = trades[e["peak_index"] + 1: e["trough_index"] + 1]
        kinds = Counter(t["kind"] for t in seg)
        losers = Counter(t["kind"] for t in seg if t["pnl"] <= 0)
        print(f"-- ${e['trough']:,.0f} deep: peak {e['from']} -> trough {trades[e['trough_index']]['exit_time']} -> recovered {e['to'] if not e.get('open') else 'NOT YET'}; "
              f"{len(seg)} trades to the trough, {sum(1 for t in seg if t['pnl'] > 0)} won; kinds {dict(kinds)}; losers {dict(losers)}")
        if args.verbose:
            for t in seg:
                print(f"     {t['entry_time']} {t['side']:5} {t['kind']:8} {t['entry_price']:>9.2f} -> {t['exit_price']:>9.2f} {t['pnl']:>8,.0f} {t['exit_signal']}")


def key_of(t: dict) -> tuple:
    return (t["entry_time"], t["side"], round(t["entry_price"], 2), round(t["exit_price"], 2), round(t["pnl"]))


def do_compare(args):
    a, b = load_run(args.a), load_run(args.b)
    ka = {key_of(t): t for t in a["trades"]}
    kb = {key_of(t): t for t in b["trades"]}
    only_a = [ka[k] for k in ka if k not in kb]
    only_b = [kb[k] for k in kb if k not in ka]
    print(f"== {args.a}: {fmt(a['summary']['all'])}\n== {args.b}: {fmt(b['summary']['all'])}")
    print(f"first half   {args.a}: {fmt(a['summary']['first_half'])}\n             {args.b}: {fmt(b['summary']['first_half'])}")
    print(f"second half  {args.a}: {fmt(a['summary']['second_half'])}\n             {args.b}: {fmt(b['summary']['second_half'])}")
    print(f"-- only in {args.a}: {len(only_a)} trades, net ${sum(t['pnl'] for t in only_a):,.0f}")
    for t in only_a[: args.limit]:
        print(f"     {t['entry_time']} {t['side']:5} {t['kind']:8} {t['entry_price']:>9.2f} -> {t['exit_price']:>9.2f} {t['pnl']:>8,.0f} {t['exit_signal']}")
    print(f"-- only in {args.b}: {len(only_b)} trades, net ${sum(t['pnl'] for t in only_b):,.0f}")
    for t in only_b[: args.limit]:
        print(f"     {t['entry_time']} {t['side']:5} {t['kind']:8} {t['entry_price']:>9.2f} -> {t['exit_price']:>9.2f} {t['pnl']:>8,.0f} {t['exit_signal']}")


def do_trades(args):
    data = load_run(args.tag)
    rows = [t for t in data["trades"] if (not args.kind or t["kind"] == args.kind) and (not args.from_ or t["day"] >= args.from_) and (not args.to or t["day"] <= args.to)]
    for t in rows:
        print(f"{t['entry_time']} {t['side']:5} {t['kind']:8} {t['entry_price']:>9.2f} -> {t['exit_time'][11:]} {t['exit_price']:>9.2f} {t['pnl']:>8,.0f} {t['exit_signal']}")
    print(f"{len(rows)} trades, net ${sum(t['pnl'] for t in rows):,.0f}")


def do_days(args):
    data = load_run(args.tag)
    per = defaultdict(lambda: defaultdict(float))
    for t in data["trades"]:
        per[t["day"]][t["kind"]] += t["pnl"]
    kinds = ["Open", "Retry", "Fade", "Middle", "DayRide", "EvePull", "EveRide"]
    print("day,weekday," + ",".join(kinds) + ",total")
    for d in sorted(per):
        wd = datetime.strptime(d, "%Y-%m-%d").strftime("%a")
        vals = [per[d].get(k, 0.0) for k in kinds]
        print(f"{d},{wd}," + ",".join(f"{v:.0f}" for v in vals) + f",{sum(vals):.0f}")


def do_features(args):
    """Per-day market features from the bars themselves (no engine run), as CSV, to cross-tab against the trades."""
    from zoneinfo import ZoneInfo
    NY = ZoneInfo("America/New_York")
    rows = json.load(open(BARS))
    bars = []
    for r in rows:
        dt = datetime.fromtimestamp(int(r["t"]), NY)
        bars.append((dt, float(r["o"]), float(r["h"]), float(r["l"]), float(r["c"]), float(r["v"])))
    # day-session ranges per date and premarket candles
    by_date = defaultdict(list)
    for b in bars:
        by_date[b[0].strftime("%Y-%m-%d")].append(b)
    dates = sorted(by_date)
    day_rng = {}
    for d in dates:
        ds = [b for b in by_date[d] if 570 <= b[0].hour * 60 + b[0].minute < 960]
        if ds:
            day_rng[d] = max(b[2] for b in ds) - min(b[3] for b in ds)
    print("date,weekday,open_x,open_colour,roc9,night_x,pm_red_x,pm_grn_x,day_range_x,day_range_pts,run_up_x,run_dn_x,close_vs_open_pts,eve_open_pos")
    for i, d in enumerate(dates):
        day = by_date[d]
        idx = {b[0].hour * 60 + b[0].minute: j for j, b in enumerate(day)}
        if 570 not in idx:
            continue
        j = idx[570]
        pos = bars.index(day[j])
        prev20 = bars[pos - 20: pos]
        avg_rng = sum(b[2] - b[3] for b in prev20) / 20 if len(prev20) == 20 else None
        ob = day[j]
        open_x = round((ob[2] - ob[3]) / avg_rng, 2) if avg_rng else ""
        colour = "green" if ob[4] > ob[1] else "red" if ob[4] < ob[1] else "flat"
        closes = [b[4] for b in bars[pos - 9: pos + 1]]
        roc9 = round(100 * (closes[-1] - closes[0]) / closes[0], 3) if len(closes) == 10 else ""
        prior_days = [day_rng[x] for x in dates[:i] if x in day_rng][-20:]
        normal = sum(prior_days) / len(prior_days) if len(prior_days) == 20 else None
        night = [b for b in bars[pos - 200: pos] if (b[0].hour >= 18 or b[0].hour * 60 + b[0].minute < 570) and b[0] > bars[pos][0].replace(hour=0) - __import__("datetime").timedelta(hours=7)]
        night_x = round((max(b[2] for b in night) - min(b[3] for b in night)) / normal, 2) if normal and night else ""
        pm = [b for b in day if 480 <= b[0].hour * 60 + b[0].minute < 570]
        pm_avg = sum(b[2] - b[3] for b in pm) / len(pm) if pm else None
        reds = [b[2] - b[3] for b in pm if b[4] < b[1]]
        grns = [b[2] - b[3] for b in pm if b[4] > b[1]]
        pm_red_x = round(max(reds) / pm_avg, 2) if reds and pm_avg else ""
        pm_grn_x = round(max(grns) / pm_avg, 2) if grns and pm_avg else ""
        drx = round(day_rng[d] / normal, 2) if normal and d in day_rng else ""
        o930 = ob[1]
        window = [b for b in day if 600 <= b[0].hour * 60 + b[0].minute <= 780]
        run_up = round(max((b[4] - o930) for b in window) / normal, 2) if window and normal else ""
        run_dn = round(max((o930 - b[4]) for b in window) / normal, 2) if window and normal else ""
        ds = [b for b in day if 570 <= b[0].hour * 60 + b[0].minute < 960]
        cvo = round(ds[-1][4] - o930, 2) if ds else ""
        eve = [b for b in day if b[0].hour * 60 + b[0].minute >= 1080]
        pos18 = round((eve[0][1] - min(b[3] for b in ds)) / day_rng[d], 2) if eve and ds and day_rng.get(d) else ""
        print(f"{d},{ob[0].strftime('%a')},{open_x},{colour},{roc9},{night_x},{pm_red_x},{pm_grn_x},{drx},{round(day_rng.get(d, 0), 2)},{run_up},{run_dn},{cvo},{pos18}")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run"); r.add_argument("--tag", required=True); r.add_argument("--set", action="append"); r.add_argument("--engine", default="runtime", choices=["runtime", "pinets"]); r.add_argument("--fresh", action="store_true"); r.set_defaults(fn=do_run)
    s = sub.add_parser("show"); s.add_argument("tag"); s.set_defaults(fn=do_show)
    d = sub.add_parser("dips"); d.add_argument("tag"); d.add_argument("--min", type=float, default=3000); d.add_argument("--verbose", action="store_true"); d.set_defaults(fn=do_dips)
    c = sub.add_parser("compare"); c.add_argument("a"); c.add_argument("b"); c.add_argument("--limit", type=int, default=40); c.set_defaults(fn=do_compare)
    t = sub.add_parser("trades"); t.add_argument("tag"); t.add_argument("--kind"); t.add_argument("--from", dest="from_"); t.add_argument("--to"); t.set_defaults(fn=do_trades)
    y = sub.add_parser("days"); y.add_argument("tag"); y.set_defaults(fn=do_days)
    f = sub.add_parser("features"); f.set_defaults(fn=do_features)
    args = ap.parse_args()
    args.fn(args)


if __name__ == "__main__":
    main()
