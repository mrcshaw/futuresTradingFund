"""The ride against simply holding, and the long and short sides apart."""
import statistics
from collections import defaultdict
from ride_the_day import run, minutes_of, fold, sessions

for root in ("qqq", "tqqq"):
    bars = fold(minutes_of(root))
    book = sessions(bars)
    days = sorted(book)
    first_open = book[days[0]][0][2][0]
    last_close = book[days[-1]][-1][2][3]
    # the day session alone, and the night alone
    day_sum = night_sum = 0.0
    prev_close = None
    for day in days:
        rows = book[day]
        o, c = rows[0][2][0], rows[-1][2][3]
        day_sum += (c - o) / o * 100
        if prev_close:
            night_sum += (o - prev_close) / prev_close * 100
        prev_close = c
    trades = run(root, "with", 0.0)
    longs = [t["pct"] for t in trades if t["side"] > 0]
    shorts = [t["pct"] for t in trades if t["side"] < 0]
    print(f"\n########## {root.upper()}  {days[0]} to {days[-1]} ##########")
    print(f"  buy and hold                 {first_open:.2f} -> {last_close:.2f}   {(last_close/first_open-1)*100:+.1f}%")
    print(f"  the day session only (09:30 open to 16:00 close, every day)   {day_sum:+.1f}% summed")
    print(f"  the night only (close to the next open)                       {night_sum:+.1f}% summed")
    print(f"  the 5-minute open ride, no stop                               {sum(t['pct'] for t in trades):+.1f}% summed")
    print(f"    long days  {len(longs):4d}  {sum(1 for p in longs if p>0)/len(longs)*100:4.1f}% won  {sum(longs):+8.1f}%")
    print(f"    short days {len(shorts):4d}  {sum(1 for p in shorts if p>0)/len(shorts)*100:4.1f}% won  {sum(shorts):+8.1f}%")
    # the opening candle's own direction against the rest of the day, as a coin check
    agree = sum(1 for t in trades if t["pct"] > 0)
    print(f"    the rest of the day went the candle's way on {agree}/{len(trades)} days = {agree/len(trades)*100:.1f}%")
