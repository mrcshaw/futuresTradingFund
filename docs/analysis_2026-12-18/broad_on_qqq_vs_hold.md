# The Broad market strategy on QQQ, against buying and holding QQQ

Owner, 2026-12-19: *"add the stock costs and try the broad stragey on qqq. versus just buying and holding qqq."*

## The costs that were added first

A share is not a contract. Before this the desk had no tick size and no fee for one, so a run of a stock script
was charged a futures tick — a quarter a side, 25 times the real spread on a 600 dollar share — and any script
written for NQ also carried its own `$5.50 a contract`, which on one QQQ share is more than the trade itself.
Now (`contracts.py`, `strategy_team.stock_costs`):

| | QQQ and TQQQ |
|---|---|
| tick size | $0.01 — US shares at a dollar or more quote in cents under Reg NMS rule 612; the half-penny amendment is not in force (the SEC moved its compliance date to the first business day of November 2027) |
| point value | 1 — a dollar of price is a dollar; the position is a share count, not a contract count |
| session | 9:30 to 16:00 New York, so bars are built from the open the way the cattle bars are |
| broker | `SHARE_FEE`, $0.00 — nothing at a retail broker on QQQ or TQQQ |
| regulator | `SHARE_FEE_PERCENT`, 0.00103% a side — the SEC's Section 31 fee on the sell leg, $20.60 a million dollars from 4 April 2026, charged half on each leg so a round trip pays it once |

A commission in dollars a contract is the wrong *kind* of figure for a share, so a stock run replaces it with
the share fee. A stock script that charges its own percentage keeps what it wrote. Pinned by
`tests/test_stock_costs.py`.

## How the strategy was ported

Values only, as the desk's rule says: the entries, the exits and the stop logic are the script's own, and the
only thing changed is the point value — how many shares one point of QQQ moves. On NQ at 25,000 with a point
worth $20, the script's $1,000 stop is 50 points, 0.20% of the price, and its $2,000 target is 0.40%. The share
count is set so the stop is the same share of QQQ's price, and every result is turned back into a percentage of
what the position was worth so it can be set beside holding. Five years of QQQ 5-minute bars, 239,615 of them,
2021-12-17 to 2026-12-17.

## The result

| | stop | trades | won | summed | compounded | deepest fall | profit factor |
|---|---|---|---|---|---|---|---|
| Broad market + Trend Ride | 0.10% | 1,015 | 30.0% | +4.3% | +4.3% | 5.1 | 1.06 |
| Broad market + Trend Ride | 0.20% | 1,058 | 32.5% | +15.8% | +16.4% | 9.7 | 1.12 |
| Broad market + Trend Ride | 0.40% | 1,040 | 36.2% | +17.4% | +17.5% | 11.0 | 1.10 |
| **Broad market + Trend Ride** | **0.80%** | **1,038** | **40.2%** | **+28.7%** | **+31.1%** | **14.5** | **1.16** |
| Broad market + Trend Ride | 1.60% | 1,034 | 40.2% | +19.5% | +19.4% | 16.0 | 1.10 |
| Broad market + Evening + Rides | 0.10% | 1,364 | 32.0% | +12.5% | +13.0% | 3.5 | 1.14 |
| Broad market + Evening + Rides | 0.20% | 1,404 | 34.7% | +24.0% | +26.2% | 9.1 | 1.15 |
| Broad market + Evening + Rides | 0.40% | 1,380 | 38.0% | +26.1% | +28.1% | 7.9 | 1.13 |
| **Broad market + Evening + Rides** | **0.80%** | **1,371** | **41.1%** | **+34.7%** | **+39.0%** | **12.3** | **1.16** |
| Broad market + Evening + Rides | 1.60% | 1,364 | 41.2% | +25.6% | +26.7% | 13.8 | 1.12 |
| **buy and hold QQQ** | — | — | — | **+75.8%** | **+75.8%** | **35.5** | — |

QQQ went 379.58 to 667.46 over the 1,254 sessions, +75.8%, and fell 35.5% from a closing high on the way.

## What it says

**Holding made about twice the money and took nearly three times the drawdown.** The best version of the
strategy, the Broad market pairing with the evening and the rides at a 0.80% stop, compounded +39.0% with a
12.3-point fall. Holding compounded +75.8% with a 35.5% fall. Per point of drawdown the strategy returned 3.2
and holding 2.1, so the strategy is the better ride and the worse return, and it is in the market for a few
hours a day rather than for five years.

**The stop wants to be four times wider than it is on NQ.** 0.80% is the best width for both scripts, and the
NQ-equivalent 0.20% gives up half the profit. Tighter than that is strangled: at 0.10% the win rate falls to
30% and the profit to +4.3%.

**The evening half earns its place on QQQ too**, which was not a given — the pull to the day's high or low from
18:05 is after the closing bell for a share. It adds 313 trades, a point of win rate and 8 points of compounded
profit at the 0.80% stop, and it cuts the drawdown.

**Neither beats holding on profit, and that is the honest headline.** A strategy that trades 1,371 times over
five years to make half of what one purchase made is not worth its costs unless the drawdown it avoids is the
point. It may be — a 35.5% fall is the sort that gets a position sold at the bottom — but on profit alone,
holding won.

## Files

* `broad_qqq.py` — one script on QQQ with the run printed by year and by kind
* `broad_vs_hold.py` — the stop-width sweep and buy and hold beside it
