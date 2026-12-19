"""Compare the three scripts over the five years and on the desk's own research window (the last 365 days)."""
import json
import os
import sys
import tempfile
from collections import defaultdict
from datetime import datetime, timedelta

_h = tempfile.mkdtemp()
os.environ.setdefault("HOME", _h)
os.environ["USERPROFILE"] = os.environ.get("HOME", _h)
os.environ.setdefault("FUTURES_MAIL_OFF", "1")
os.environ.setdefault("FUTURES_OLLAMA_URL", "http://127.0.0.1:9")
os.environ.setdefault("FUTURES_PINETS_SERVER", "0")
sys.path.insert(0, "C:/develop/Python_practice/futuresTradingFund")
os.chdir("C:/develop/Python_practice/futuresTradingFund")
sys.path.insert(0, "C:/Users/mrcsh/AppData/Local/Temp/claude/s/890445931298/scratchpad")
import fiveyear  # noqa: E402  (stats / as_row / months_up)
from futuresfund.book import strategy_acceptance  # noqa: E402
from futuresfund.objective import acceptance_misses, MISS_NAMES, stage_bars  # noqa: E402

RUNS = "C:/Users/mrcsh/AppData/Local/Temp/claude/s/890445931298/scratchpad/runs5y"
TAGS = [("Final + ride (the owner's pasted script)", "final_ride_5y"),
        ("Final + evening + rides", "final_combined_5y"),
        ("Broad market + evening + rides", "broad_combined_5y")]
limits = strategy_acceptance()
bars = stage_bars(None, limits)
print(f"acceptance: at least {bars['min_trades']} trades a year (box {'on' if bars['use_trades'] else 'OFF'}), "
      f"at least {limits['win_rate']:g}% won, drawdown at most ${bars['max_fall']:,.0f}, stop at most ${bars['risk_cap']:,.0f}, "
      f"a 2-to-1 bracket, the average win at least {limits['realised']:g}x the average loss\n")

runs = {}
for name, tag in TAGS:
    runs[tag] = json.load(open(f"{RUNS}/{tag}.json"))["trades"]

print(f"{'script':42} {'trades':>7} {'won':>7} {'net':>11} {'drawdown':>10} {'pf':>5} {'months up':>10}")
print("FIVE YEARS (2021-10-04 to 2026-12-18)")
for name, tag in TAGS:
    s = fiveyear.stats(runs[tag])
    print(f"  {name:40} {s['trades']:>7} {s['win_pct']:>6.1f}% {s['net']:>11,} {s['drawdown']:>10,} {str(s['profit_factor']):>5} {fiveyear.months_up(runs[tag]):>9.0f}%")

print("\nBY CALENDAR YEAR (net profit, and what acceptance says about that year)")
head = f"{'year':6}" + "".join(f"{name.split(' (')[0][:26]:>28}" for name, _ in TAGS)
print(head)
for y in range(2021, 2027):
    cells = []
    for name, tag in TAGS:
        part = [t for t in runs[tag] if t["day"][:4] == str(y)]
        if not part:
            cells.append(f"{'—':>28}")
            continue
        s = fiveyear.stats(part)
        row = fiveyear.as_row(part, 260)
        misses = acceptance_misses(row, limits=limits)
        mark = "PASS" if not misses else ",".join(sorted(misses))[:14]
        cells.append(f"{s['net']:>13,} {s['win_pct']:>5.1f}% {mark:>7}")
    print(f"{y:6}" + "".join(cells))

print("\nTHE DESK'S RESEARCH WINDOW: the last 365 days (2025-12-18 to 2026-12-18)")
cut = "2025-12-18"
for name, tag in TAGS:
    part = [t for t in runs[tag] if t["day"] >= cut]
    s = fiveyear.stats(part)
    row = fiveyear.as_row(part, 260)
    # the shape the one-shot boxes read: a 2-to-1 bracket on a $1,000 stop, the windows the script trades
    row.update({"stop_dollars": 1000.0, "params": {"stop_dollars": 1000, "tp_dollars": 2000},
                "shape": {"windows": [[570, 960], [1080, 1440]], "declared": False, "max_per_day": 3,
                          "max_per_window": 2, "retries_after_win": 0, "outside_window": 0, "days": 248},
                "holes": 0})
    misses = acceptance_misses(row, limits=limits)
    kinds = defaultdict(list)
    for t in part:
        kinds[t["kind"]].append(t["pnl"])
    by_kind = "; ".join(f"{k} {len(v)} tr ${round(sum(v)):,}" for k, v in sorted(kinds.items()))
    print(f"  {name}")
    print(f"     {s['trades']} tr {s['win_pct']}% won, net ${s['net']:,}, drawdown ${s['drawdown']:,}, "
          f"profit factor {s['profit_factor']}, {fiveyear.months_up(part):.0f}% of months up, "
          f"avg win ${s['avg_win']:,} vs avg loss ${abs(s['avg_loss']):,} ({abs(s['avg_win']/s['avg_loss']):.2f}x)")
    print(f"     {by_kind}")
    print(f"     acceptance: " + ("PASSES every box" if not misses else "misses " + ", ".join(MISS_NAMES.get(k, k) for k in misses)))
