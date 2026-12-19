# QQQ and TQQQ: the 5-minute open, no stop, ride the move to the close

Owner, 2026-12-18: *"i wnant to tback test the stratey of our 5 min candle open where there will be no stop we will
ride the moce dor the day. I want to see the result of doing so."*

## The data

The owner's Databento XNAS.ITCH one-minute batch (`XNAS-20261219-HCGCYBC6U3`, QQQ and TQQQ, 2021-12-18 to
2026-12-17) is filed one folder an instrument, the same way the futures download is:

* `chartData/qqq/` — 1,094,022 minutes, and `databento-1m.csv`, the desk's own series
* `chartData/tqqq/` — 1,133,230 minutes, and `databento-1m.csv`

1,254 day sessions each, an 09:30 candle on every one. The regular session holds 488,430 QQQ minutes of a possible
489,060, the difference being quiet minutes the file leaves out and the half days.

`historical_bars.organize_stocks(folder)` files the next such download the same way; `historical_bars.belongs_to`
is what lets a folder with one symbol and no expiration build its own series. Pinned by
`tests/test_stock_folders.py`.

## The rule measured

At the close of the first 5-minute candle of the regular session (09:30 to 09:35 New York), buy a green candle and
sell a red one. **No stop and no target.** Hold through everything and close on the last candle of the session
(16:00). One trade a day. One cent a side for the spread, no commission. Each day is scored as a percentage of the
entry, so the totals are percentage points summed over one trade a day.

## The result

| | trades | won | summed | compounded | deepest fall | profit factor | worst day |
|---|---|---|---|---|---|---|---|
| QQQ, with the candle | 1,250 | 53.4% | +14.6% | +6.0% | 29.0 pts | 1.03 | −5.11% |
| QQQ, against the candle | 1,250 | 46.2% | −26.4% | −29.7% | 54.2 pts | 0.95 | −11.49% |
| TQQQ, with the candle | 1,239 | 52.1% | −28.2% | −65.7% | 118.0 pts | 0.98 | −14.46% |
| TQQQ, against the candle | 1,239 | 46.7% | −80.4% | −80.1% | 162.2 pts | 0.95 | −34.11% |

By calendar year, QQQ with the candle: 2022 −5.2%, 2023 −6.5%, 2024 +4.7%, 2025 +9.3%, 2026 +14.8%.
TQQQ: 2022 −39.3%, 2023 −27.9%, 2024 +11.6%, 2025 +4.1%, 2026 +29.7%.

## Why it does not work

**The candle is a coin toss.** The rest of the day went the opening candle's way on 668 of 1,250 QQQ days (53.4%)
and 646 of 1,239 TQQQ days (52.1%).

**What little lean there is belongs to the market, not the candle.** On QQQ the 630 long days won 56.8% and made
+18.9%; the 620 short days won 50.0% and lost −4.2%. On TQQQ the long days made +22.8% and the short days lost
−51.0% — shorting a three-times-long fund through a rising market.

**Holding beat it five times over.** QQQ went 379.58 to 667.46 over the same five years, +75.8%, against the ride's
+14.6% and its 29-point drawdown. The day session alone (09:30 open to 16:00 close, every day, no rule at all) was
+23.2% on QQQ and +66.1% on TQQQ, so the rule gives back more than it adds.

**No stop is what it costs.** The median trade went 0.48% against the entry before the close on QQQ and 1.48% on
TQQQ; the deepest went 6.58% and 19.37% against; the longest losing run was 13 days in a row on both.

**A bigger opening candle lifts the win rate but not the profit.** Raising the bar from 1x to 6x the average of the
20 candles before it takes QQQ's win rate from 53.4% to 60.8%, but the summed profit goes −3.4% at 3.0x, −0.7% at
3.5x, +9.9% at 4.0x, +22.1% at 5.0x, +14.5% at 6.0x, with the profit factor between 0.99 and 1.33. There is no
trend in it. The filter is left off in the script for that reason.

## What the desk still cannot cost

It has no tick size and no share fee for a stock, so a desk run charges a quarter a side where the real spread is
a cent. The harness here charges the cent. The script carries the same warning.

## Files

* `file_stocks.py` — the filing run
* `ride_the_day.py` — the harness (the rule, the costs, the per-trade report)
* `sweep.py` — the opening-candle size sweep
* `bench.py` — the ride against buy and hold, and the long and short sides apart
* `strategy_picks/QQQ/QQQ Open Ride the Day no stop 5m.pine` — the same rule for a chart
