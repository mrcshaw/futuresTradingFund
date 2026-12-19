"""The Broad market strategy on QQQ at several stop widths, beside buying and holding QQQ."""
import sys, statistics
from collections import defaultdict
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

sys.path.insert(0, r"C:\develop\Python_practice\futuresTradingFund\.claude\worktrees\objective-rosalind-c630cc")
sys.path.insert(0, r"C:\Users\mrcsh\AppData\Local\Temp\claude\s\447734709565\scratchpad")
from ride_the_day import minutes_of, fold, sessions
from broad_qqq import bars_for, WORKTREE
from futuresfund.pine_runtime import run_pine
from futuresfund.strategy_team import ensure_costs

NY = ZoneInfo("America/New_York")
PATHS = {
    "Broad market + Trend Ride": rf"{WORKTREE}\strategy_picks\NQ\Broad market NQ Open Order Flow + Trend Ride 5m.pine",
    "Broad market + Evening + Rides": rf"{WORKTREE}\strategy_picks\NQ\Broad market NQ Open + Evening Pull 2 to 1 + Rides Combined 5m.pine",
}

def stats(trades):
    pcts, equity, peak, fall = [], 0.0, 0.0, 0.0
    comp, cpeak, cfall = 1.0, 1.0, 0.0
    for t in trades:
        pct = float(t["pnl"]) / float(t["entry_price"]) * 100
        pcts.append(pct)
        equity += pct; peak = max(peak, equity); fall = max(fall, peak - equity)
        comp *= 1 + pct / 100; cpeak = max(cpeak, comp); cfall = max(cfall, (cpeak - comp) / cpeak * 100)
    if not pcts:
        return None
    wins = [p for p in pcts if p > 0]
    losses = [p for p in pcts if p <= 0]
    return {
        "n": len(pcts), "won": len(wins) / len(pcts) * 100, "sum": sum(pcts), "comp": (comp - 1) * 100,
        "fall": fall, "cfall": cfall, "worst": min(pcts),
        "pf": sum(wins) / abs(sum(losses)) if losses else float("inf"),
        "win": statistics.mean(wins) if wins else 0.0, "loss": statistics.mean(losses) if losses else 0.0,
    }

rows = bars_for("qqq")
print(f"QQQ {len(rows):,} five-minute bars, "
      f"{datetime.fromtimestamp(rows[0].epoch, timezone.utc).astimezone(NY):%Y-%m-%d} to "
      f"{datetime.fromtimestamp(rows[-1].epoch, timezone.utc).astimezone(NY):%Y-%m-%d}\n")
print(f"{'script / stop':46s} {'stop':>6s} {'trades':>7s} {'won':>6s} {'summed':>9s} {'comp':>8s} {'fall':>6s} {'PF':>5s} {'worst':>7s}")
for name, path in PATHS.items():
    src = ensure_costs(open(path, encoding="utf-8").read(), "QQQ")
    for shares, pct_stop in ((1667, 0.10), (833, 0.20), (417, 0.40), (208, 0.80), (104, 1.60)):
        trades = run_pine(src, rows, {"pv": float(shares)}, root="QQQ", timeframe="5m") or []
        s = stats(trades)
        if not s:
            print(f"  {name:44s} {pct_stop:5.2f}%  no trades"); continue
        print(f"  {name:44s} {pct_stop:5.2f}% {s['n']:7d} {s['won']:5.1f}% {s['sum']:+8.1f}% {s['comp']:+7.1f}% "
              f"{s['fall']:5.1f} {s['pf']:5.2f} {s['worst']:+6.2f}%")

# buy and hold, with its own drawdown
book = sessions(fold(minutes_of("qqq")))
days = [d for d in sorted(book) if book[d][0][0] >= rows[0].epoch]
opened = book[days[0]][0][2][0]
peak = fall = 0.0
high = opened
for d in days:
    c = book[d][-1][2][3]
    high = max(high, c)
    fall = max(fall, (high - c) / high * 100)
closed = book[days[-1]][-1][2][3]
print(f"\n  {'buy and hold QQQ':44s} {'-':>6s} {len(days):7d} {'-':>6s} {(closed/opened-1)*100:+8.1f}% "
      f"{(closed/opened-1)*100:+7.1f}% {fall:5.1f} {'-':>5s} {'-':>7s}")
print(f"    {opened:.2f} -> {closed:.2f} over {len(days)} sessions; deepest fall from a closing high {fall:.1f}%")
