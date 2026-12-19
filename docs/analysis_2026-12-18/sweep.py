"""Does a bigger opening candle pay? The same no-stop ride, filtered by the candle's size."""
from ride_the_day import run

def line(label, trades):
    if len(trades) < 20:
        print(f"  {label:26s} {len(trades):5d} trades  (too few to judge)"); return
    pcts = [t["pct"] for t in trades]
    wins = [p for p in pcts if p > 0]
    losses = [p for p in pcts if p <= 0]
    equity = peak = fall = 0.0
    for p in pcts:
        equity += p; peak = max(peak, equity); fall = max(fall, peak - equity)
    pf = sum(wins) / abs(sum(losses)) if losses else float("inf")
    print(f"  {label:26s} {len(trades):5d} trades  {len(wins)/len(pcts)*100:4.1f}% won  "
          f"{sum(pcts):+8.1f}%  fall {fall:5.1f}  PF {pf:4.2f}  worst day {min(pcts):+6.2f}%")

for root in ("qqq", "tqqq"):
    print(f"\n########## {root.upper()} ##########")
    for rule in ("with", "fade"):
        trades = run(root, rule, 0.0)
        print(f"  -- {'with the candle' if rule == 'with' else 'against the candle'} --")
        for flt in (0.0, 1.0, 1.5, 2.0, 2.5, 3.0, 3.5, 4.0, 5.0, 6.0):
            kept = [t for t in trades if not flt or (t["open_x"] is not None and t["open_x"] >= flt)]
            line("every day" if not flt else f"opening candle {flt:.1f}x+", kept)
