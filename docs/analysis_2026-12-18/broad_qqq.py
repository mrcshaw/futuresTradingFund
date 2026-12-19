"""The Broad market NQ Open strategy on QQQ, against simply buying and holding QQQ.

Ported values only, as the desk's rule says: the script keeps its own exits and entries, and what changes is
the point value (how many shares one point moves) and nothing else. The stop and take profit stay at the
script's own $1,000 and $2,000, and the share count is set so those are the same share of the price as on NQ:
on NQ at 25,000 with a point worth $20, a $1,000 stop is 50 points, 0.20% of the price, and the $2,000 target
is 100 points, 0.40%. On QQQ near $600 that is $1.20 and $2.40 a share, so one point must be worth about 833
shares. Every result is then turned back into a percentage of what the position was worth, so it can be set
beside buying and holding.
"""
import csv, sys, statistics
from collections import defaultdict
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

sys.path.insert(0, r"C:\develop\Python_practice\futuresTradingFund\.claude\worktrees\objective-rosalind-c630cc")
sys.path.insert(0, r"C:\Users\mrcsh\AppData\Local\Temp\claude\s\447734709565\scratchpad")
from ride_the_day import minutes_of, fold, sessions
from futuresfund.pine_runtime import run_pine
from futuresfund.backtrader_engine import Bar
from futuresfund.strategy_team import ensure_costs

NY = ZoneInfo("America/New_York")
WORKTREE = r"C:\develop\Python_practice\futuresTradingFund\.claude\worktrees\objective-rosalind-c630cc"
SHARES = 833

def bars_for(root, years=5):
    folded = fold(minutes_of(root))
    stamps = sorted(folded)
    cut = stamps[-1] - int(years * 366) * 86400
    return [Bar(t, *folded[t]) for t in stamps if t >= cut]

def report(name, trades, rows, shares=SHARES):
    if not trades:
        print(f"{name}: no trades"); return None
    pcts, equity, peak, fall = [], 0.0, 0.0, 0.0
    comp, cpeak, cfall = 1.0, 1.0, 0.0
    by_year = defaultdict(list)
    by_kind = defaultdict(lambda: [0, 0.0])
    for t in trades:
        # the engine trades one unit, so the profit is dollars a share; the position's worth is one share
        pct = float(t["pnl"]) / float(t["entry_price"]) * 100
        pcts.append(pct)
        equity += pct; peak = max(peak, equity); fall = max(fall, peak - equity)
        comp *= 1 + pct / 100; cpeak = max(cpeak, comp); cfall = max(cfall, (cpeak - comp) / cpeak * 100)
        year = int(t["entry_time"][:4])
        by_year[year].append(pct)
        kind = by_kind[t.get("entry_id") or "?"]
        kind[0] += 1; kind[1] += pct
    wins = [p for p in pcts if p > 0]
    losses = [p for p in pcts if p <= 0]
    print(f"\n=== {name} ===")
    print(f"  trades {len(pcts)}  won {len(wins)/len(pcts)*100:.1f}%  "
          f"average win {statistics.mean(wins) if wins else 0:+.3f}%  average loss {statistics.mean(losses) if losses else 0:+.3f}%")
    print(f"  sum of the moves {sum(pcts):+.1f}%   compounded {(comp-1)*100:+.1f}%")
    print(f"  deepest fall {fall:.1f} points of % (compounded {cfall:.1f}%)  "
          f"profit factor {sum(wins)/abs(sum(losses)) if losses else float('inf'):.2f}  worst day {min(pcts):+.2f}%")
    for year in sorted(by_year):
        r = by_year[year]
        print(f"    {year}: {len(r):4d} trades  {sum(1 for p in r if p>0)/len(r)*100:4.1f}% won  {sum(r):+8.2f}%")
    print("    by kind: " + ", ".join(f"{k} {v[0]} tr {v[1]:+.2f}%" for k, v in sorted(by_kind.items())))
    return sum(pcts)

if __name__ == "__main__":
    which = sys.argv[1] if len(sys.argv) > 1 else "broad"
    path = {
        "broad": rf"{WORKTREE}\strategy_picks\NQ\Broad market NQ Open Order Flow + Trend Ride 5m.pine",
        "combined": rf"{WORKTREE}\strategy_picks\NQ\Broad market NQ Open + Evening Pull 2 to 1 + Rides Combined 5m.pine",
        "final": rf"{WORKTREE}\strategy_picks\NQ\Final NQ Open + Trend Ride 5m.pine",
    }[which]
    src = ensure_costs(open(path, encoding="utf-8").read(), "QQQ")
    rows = bars_for("qqq")
    first = datetime.fromtimestamp(rows[0].epoch, timezone.utc).astimezone(NY)
    last = datetime.fromtimestamp(rows[-1].epoch, timezone.utc).astimezone(NY)
    print(f"QQQ {len(rows):,} five-minute bars, {first:%Y-%m-%d} to {last:%Y-%m-%d}, {SHARES} shares a point")
    trades = run_pine(src, rows, {"pv": float(SHARES)}, root="QQQ", timeframe="5m") or []
    report(f"{which} on QQQ", trades, rows)
    # buy and hold over the same bars
    book = sessions(fold(minutes_of("qqq")))
    days = [d for d in sorted(book) if book[d][0][0] >= rows[0].epoch]
    o = book[days[0]][0][2][0]
    c = book[days[-1]][-1][2][3]
    print(f"\n=== buy and hold QQQ ===\n  {o:.2f} -> {c:.2f}   {(c/o-1)*100:+.1f}% over {len(days)} sessions")
