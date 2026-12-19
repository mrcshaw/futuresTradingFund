"""The 5-minute open, no stop, ride the move to the close. QQQ and TQQQ, five years.

Entry: the close of the first 5-minute candle of the day session (09:30 to 09:35 New York),
in the direction that candle closed. No stop, no target.
Exit:  the close of the day session's last candle (15:55 to 16:00 New York).
Costs: one cent a side (the penny spread), no commission.
"""
import csv, sys, statistics
from collections import defaultdict
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

NY = ZoneInfo("America/New_York")
EDGE = 0.01  # a cent a side

def minutes_of(root):
    found = {}
    with open(rf"C:\develop\Python_practice\futuresTradingFund\chartData\{root}\databento-1m.csv", newline="") as handle:
        for row in csv.DictReader(handle):
            found[int(row["t"])] = (float(row["o"]), float(row["h"]), float(row["l"]), float(row["c"]), float(row["v"]))
    return found

def fold(minutes, width=300, partial=True):
    groups = defaultdict(list)
    for epoch in minutes:
        groups[epoch - epoch % width].append(epoch)
    out = {}
    for bucket, stamps in groups.items():
        if not partial and len(stamps) < width // 60:
            continue
        stamps.sort()
        rows = [minutes[s] for s in stamps]
        out[bucket] = (rows[0][0], max(r[1] for r in rows), min(r[2] for r in rows), rows[-1][3], sum(r[4] for r in rows))
    return out

def sessions(bars):
    """Each day session's 5-minute bars, 09:30 to 16:00 New York, in order."""
    days = defaultdict(list)
    for epoch in sorted(bars):
        t = datetime.fromtimestamp(epoch, timezone.utc).astimezone(NY)
        m = t.hour * 60 + t.minute
        if 570 <= m < 960:
            days[t.date()].append((epoch, m, bars[epoch]))
    return {day: rows for day, rows in days.items() if rows and rows[0][1] == 570 and len(rows) >= 60}

def premarket(bars, day_rows):
    """The 5-minute candles that closed from 08:00 to 09:30 before this session."""
    first = day_rows[0][0]
    out = []
    for epoch in range(first - 90 * 60, first, 300):
        if epoch in bars:
            t = datetime.fromtimestamp(epoch, timezone.utc).astimezone(NY)
            out.append((epoch, t.hour * 60 + t.minute, bars[epoch]))
    return out

def run(root, rule="with", size_filter=0.0):
    bars = fold(minutes_of(root))
    book = sessions(bars)
    trades = []
    prior = []  # the 20 five-minute ranges before the open, for the size filter
    for day in sorted(book):
        rows = book[day]
        epoch, _m, (o, h, l, c, _v) = rows[0]
        pre = premarket(bars, rows)
        sizes = [r[2][1] - r[2][2] for r in pre][-20:]
        average = sum(sizes) / len(sizes) if sizes else None
        times = (h - l) / average if average and average > 0 else None
        side = 1 if c > o else -1 if c < o else 0
        if rule == "fade":
            side = -side
        if size_filter and (times is None or times < size_filter):
            continue
        if side == 0:
            continue
        entry = c + side * EDGE
        last = rows[-1]
        exit_price = last[2][3] - side * EDGE
        # how far it went against and for the trade after the entry
        rest = rows[1:]
        worst = min((r[2][2] - entry) * side for r in rest) if rest else 0.0
        best = max((r[2][1] - entry) * side for r in rest) if rest else 0.0
        move = (exit_price - entry) * side
        trades.append({
            "day": day, "side": side, "entry": entry, "exit": exit_price,
            "move": move, "pct": move / entry * 100,
            "worst": worst, "worst_pct": worst / entry * 100,
            "best_pct": best / entry * 100,
            "open_x": times,
        })
    return trades

def report(name, trades):
    if not trades:
        print(f"{name}: no trades"); return
    pcts = [t["pct"] for t in trades]
    wins = [p for p in pcts if p > 0]
    losses = [p for p in pcts if p <= 0]
    total = sum(pcts)
    # one trade a day at a fixed share count, and the same compounded
    equity, peak, fall = 0.0, 0.0, 0.0
    comp, cpeak, cfall = 1.0, 1.0, 0.0
    run_loss, worst_run = 0, 0
    for t in trades:
        equity += t["pct"]; peak = max(peak, equity); fall = max(fall, peak - equity)
        comp *= 1 + t["pct"] / 100; cpeak = max(cpeak, comp); cfall = max(cfall, (cpeak - comp) / cpeak * 100)
        run_loss = run_loss + 1 if t["pct"] <= 0 else 0
        worst_run = max(worst_run, run_loss)
    by_year = defaultdict(list)
    for t in trades:
        by_year[t["day"].year].append(t["pct"])
    print(f"\n=== {name} ===")
    print(f"  trades {len(trades)}  won {len(wins)/len(trades)*100:.1f}%  "
          f"average win {statistics.mean(wins) if wins else 0:+.2f}%  average loss {statistics.mean(losses) if losses else 0:+.2f}%")
    print(f"  sum of the moves {total:+.1f}%   compounded {(comp-1)*100:+.1f}%")
    print(f"  worst day {min(pcts):+.2f}%  best day {max(pcts):+.2f}%  "
          f"profit factor {sum(wins)/abs(sum(losses)) if losses else float('inf'):.2f}")
    print(f"  deepest fall {fall:.1f} points of % (compounded {cfall:.1f}%)  longest losing run {worst_run}")
    print(f"  worst open drawdown in a trade: median {statistics.median(t['worst_pct'] for t in trades):.2f}%, "
          f"deepest {min(t['worst_pct'] for t in trades):.2f}%")
    for year in sorted(by_year):
        rows = by_year[year]
        w = sum(1 for p in rows if p > 0) / len(rows) * 100
        print(f"    {year}: {len(rows):4d} trades  {w:4.1f}% won  {sum(rows):+8.1f}%")

if __name__ == "__main__":
    for root in ("qqq", "tqqq"):
        for rule, flt, label in (("with", 0.0, "with the candle, every day"),
                                 ("fade", 0.0, "against the candle, every day")):
            report(f"{root.upper()} - {label}", run(root, rule, flt))
