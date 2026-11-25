# Evaluation mix check, 9 November 2026

Backtests only, on the desk's own data from 6 November 2025 to 30 October 2026 (257 trading days, 51 weeks).
This is not financial advice and I am not a licensed advisor.

Account rules used: $100,000 account, +$6,000 target, $3,500 trailing drawdown (the line moves at the end of
the day and is checked all day), $2,500 daily loss limit, no single trade losing more than $750.

## The short version

- The first ranking does not hold up. With real trading costs and the limits checked during the day, the
  "Balanced" mix would have broken a limit in 38% of four-week starts, not 3.8%.
- A corrected four-strategy mix finishes inside four weeks in 60% of starts and breaks a limit in 6%.
  It sits right at the drawdown limit ($3,498 of $3,500), so it has no room to spare.
- A three-strategy mix never broke a limit in the year, but it finishes inside four weeks in only 27% of
  starts. Its typical time to $6,000 is about six weeks.
- Nothing built from the desk's strategies reaches $6,000 in four weeks most of the time and also keeps a
  margin under the drawdown limit.

## What the double check changed

1. **The arithmetic was right.** Code written from scratch reproduced every number of the first ranking.
   Only week 1 moved, because the cleaned data now starts three days earlier.
2. **Two strategies were being measured with no trading costs.** The EMA VWMA Cross scripts charge no
   commission and no slippage. Every other script pays $5.50 a contract a side plus one tick. With the same
   costs added, NQ 15m EMA VWMA Cross at one contract earns $33,321 a year, not $39,950, and the GC 15m
   version's losing trades become -$781, which is over the $750 rule.
3. **The limits are now checked during the day.** The first ranking only looked at each day's closing
   result. Bar by bar, "Balanced" dipped past -$2,500 inside a day four times and fell $4,311 from a high.
4. **Every strategy now has to meet the filing needs on the clean data with costs:** $6,000 a year, 60
   trades, 40% win rate, profit factor 1.1, year profit at least three times its own drawdown, no trade worse
   than -$750. 36 strategies pass.

## The two mixes

One contract each. One strategy per contract.

### Four-week mix

| Chart | Strategy | Source | Settings |
|---|---|---|---|
| ES 5m | Delta Volume Breakout Night Shift | Research result, not in the library. Script version `futuresfund/researchNotes/script_versions/bbd98ebb4d506bb1.pine` | confirm_candles 1, cooldown_bars 20, min_delta_pct 10, min_slope 0, profile_lookback 180, profile_rows 10, session 18:00 to 08:00, skip 21:00 to 23:00 (use_skip on), stop_dollars 500, tp_dollars 750, use_breakeven off |
| GC 15m | EMA VWMA Cross | Library row `sma55_vwma144_angle_1792688964-a0172f1cb3c6`, with the stop lowered | ema_len 44, vwma_len 144, session 18:00 to 08:00, **stop_dollars 650 (the library row has 750)**, tp_dollars 1000 |
| MNQ 15m | Delta Volume Breakout Redesign 2 | Library row `DeltaVolumeBreakOutBigGainsRisky_redesign2-91524ce1b002`, as filed | ema_len 120, min_delta_pct 2.5, pivot_left 1, profile_lookback 120, profile_rows 10, session 18:00 to 16:00, skip 21:30 to 23:30, stop_dollars 700, tp_dollars 750 |
| YM 15m | Smart Trail + POC Delta Combined | Library row from `Day shift BOS Profitable 23k Delta Volume Breakout + Smart channel combined.txt`, as filed | be_trigger_dollars 75, cooldown_bars 20, min_delta_pct 3.9062, pivot_left 3, pivot_right 3, profile_lookback 30, profile_rows 7, require_trail on, sensitivity 13, session 18:00 to 16:00, skip 19:00 to 20:30, stop_dollars 700, use_price_vwma on, use_vol_filter on, vol_ma_len 20, vwma_len 50 |

The GC stop is $650 so a losing trade stays inside -$750 once costs are added (-$681). That variant was
backtested once for this check and has not been through the proving stages.

### Inside-the-limits mix

| Chart | Strategy | Source | Settings |
|---|---|---|---|
| ES 5m | Delta Volume Breakout Night Shift | Research best for this chart, not in the library | confirm_candles 2, cooldown_bars 5, min_delta_pct 6.25, profile_lookback 180, profile_rows 10, session 18:00 to 08:00, skip 21:00 to 23:00, stop_dollars 700, tp_dollars 750, use_breakeven off |
| GC 15m | Delta Volume Breakout Night Shift | Research best for this chart, not in the library | confirm_candles 3, cooldown_bars 10, min_delta_pct 12.5, profile_lookback 22, profile_rows 15, session 18:00 to 08:00, stop_dollars 700, tp_dollars 750, use_breakeven off |
| MNQ 15m | Delta Volume Breakout Redesign 2 | Library row, as filed | same as in the four-week mix |

## The numbers

| | Earlier "Balanced", measured again | Four-week mix | Inside-the-limits mix |
|---|---|---|---|
| Finished (+$6,000) inside 4 weeks | 43% of starts | 60% | 27% |
| Broke a limit inside 4 weeks | 38% | 6.3% | 0% |
| Typical days to $6,000, no time limit | not measured | 18 trading days | 31 trading days |
| Typical 20-day gain | $6,341 | $6,222 | $3,762 |
| Worst 20 days | -$1,936 | -$2,250 | -$2,063 |
| Weeks up | 37 of 51 | 39 of 51 | 34 of 51 |
| Typical week | +$1,797 | +$1,133 | +$788 |
| Worst week | -$3,444 | -$1,846 | -$1,718 |
| Deepest drop from a high, any time of day | $4,311 | $3,498 | $3,319 |
| Lowest point inside one day | -$3,244 | -$2,796 | -$1,890 |
| Win rate | 55% | 56% | 58% |
| Average loss | $510 | $443 | $445 |
| Year | $74,587 | $74,462 | $50,652 |

All of the four-week mix's breaks come from one day, 7 April 2026, when it lost $2,796: $296 past the daily
limit. July 2026 was flat for it ($0 for the month).

## Tracking it week by week

Running total after each 5 trading days, from every possible start day in the year.

| After | Four-week mix: typical | Four-week mix: slow quarter | Four-week mix: 1 in 10 worse than | Inside-the-limits: typical | Inside-the-limits: slow quarter |
|---|---|---|---|---|---|
| Week 1 | +$1,403 | +$128 | -$743 | +$725 | -$100 |
| Week 2 | +$2,965 | +$1,129 | -$52 | +$1,812 | +$429 |
| Week 3 | +$4,574 | +$2,736 | +$1,232 | +$2,813 | +$1,165 |
| Week 4 | +$6,222 | +$4,128 | +$2,441 | +$3,762 | +$2,240 |

A running total under the "1 in 10" column means the mix is doing worse than it did in nine starts out of ten.

## How far to trust it

- **These mixes were picked with hindsight.** Of 2,940 mixes built from the 36 passing strategies, 22 stayed
  inside both limits all year.
- **Picking on half the year and measuring on the other half:** the 50 best mixes chosen on November to April
  finished inside four weeks 33% of the time on May to October and broke a limit 23% of the time. Chosen on
  May to October and measured on November to April: finished 29%, broke a limit 46%.
- **If live trading keeps less of the profit than the backtest** (four-week mix, no time limit):

| Share of backtest profit kept | Finishes first | Breaks a limit first |
|---|---|---|
| All of it | 92% | 8% |
| Three quarters | 73% | 27% |
| Half | 47% | 53% |

- **An account-wide daily stop was tested** at $1,000 to $2,000. It did not help reliably. On the four-week
  mix a $1,750 stop removed the breaks, but a $2,000 stop left them at 5.5% and a $1,500 stop raised them to
  8.8%.
- Every strategy's settings were tuned on this same year.

## New strategies since the last run

Three new library strategies and 80 more full-year research results were added to the comparison.

- **YM 2m Smart Trail + POC dual time (library):** $24,907 on clean data with a 59% win rate, but one trade
  lost $966, over the $750 rule. Left out.
- **NQ 5m Liquidity Structure Order Flow POC (library):** $29,760, but its own drop is $6,816, nearly twice
  the account limit. In no mix that stays inside the limits.
- **GC 15m Liquidity Structure Order Flow POC (library):** $14,222. In 213 mixes, none inside the limits.

## Problems found on the desk

- **No costs on some scripts.** EMA VWMA Cross (all versions), Delta VWMA BOS Night v1 and POC Momentum
  Reversal v1 declare no commission or slippage, so research ranks them too high. The library's NQ 15m EMA
  VWMA Cross at 5 contracts shows $140,950; on clean data with costs it is $97,690.
- **A trade over the $750 rule was filed.** YM 2m Smart Trail + POC dual time has a -$966 trade.
- **Stored results still include the fake gap fills** until the library is rechecked. Examples, stored then
  clean: YM 15m Delta Volume Breakout Night Shift $16,772 then $6,738; YM 5m Delta Volume Breakout $14,894
  then $7,006.

## Week by week, all 51 weeks

| Week | Dates | Four-week mix | Inside-the-limits mix |
|---|---|---|---|
| 1 | 2025-11-06 to 2025-11-12 | -$596 | $1,825 |
| 2 | 2025-11-13 to 2025-11-19 | -$570 | -$348 |
| 3 | 2025-11-20 to 2025-11-26 | $4,582 | $2,664 |
| 4 | 2025-11-27 to 2025-12-03 | -$1,696 | -$131 |
| 5 | 2025-12-04 to 2025-12-10 | $2,073 | -$438 |
| 6 | 2025-12-11 to 2025-12-17 | -$1,403 | $1,729 |
| 7 | 2025-12-18 to 2025-12-24 | $1,352 | $834 |
| 8 | 2025-12-25 to 2025-12-31 | $1,403 | $270 |
| 9 | 2026-01-01 to 2026-01-07 | $3,626 | $2,200 |
| 10 | 2026-01-08 to 2026-01-14 | $1,311 | -$235 |
| 11 | 2026-01-15 to 2026-01-21 | $727 | $2,198 |
| 12 | 2026-01-22 to 2026-01-28 | $1,493 | $1,015 |
| 13 | 2026-01-29 to 2026-02-04 | $1,133 | -$848 |
| 14 | 2026-02-05 to 2026-02-11 | $6,005 | $356 |
| 15 | 2026-02-12 to 2026-02-18 | $1,542 | -$1,084 |
| 16 | 2026-02-19 to 2026-02-25 | $950 | $1,464 |
| 17 | 2026-02-26 to 2026-03-04 | $10 | -$1,718 |
| 18 | 2026-03-05 to 2026-03-11 | $1,038 | $203 |
| 19 | 2026-03-12 to 2026-03-18 | $438 | $2,208 |
| 20 | 2026-03-19 to 2026-03-25 | $3,298 | $3,204 |
| 21 | 2026-03-26 to 2026-04-01 | $3,697 | $1,072 |
| 22 | 2026-04-02 to 2026-04-08 | -$1,766 | $788 |
| 23 | 2026-04-09 to 2026-04-15 | $822 | -$310 |
| 24 | 2026-04-16 to 2026-04-22 | $2,294 | $784 |
| 25 | 2026-04-23 to 2026-04-29 | $388 | -$704 |
| 26 | 2026-04-30 to 2026-05-06 | $4,217 | $5,235 |
| 27 | 2026-05-07 to 2026-05-13 | -$1,846 | -$116 |
| 28 | 2026-05-14 to 2026-05-20 | $3,458 | -$453 |
| 29 | 2026-05-21 to 2026-05-27 | $4,230 | $192 |
| 30 | 2026-05-28 to 2026-06-03 | -$425 | $263 |
| 31 | 2026-06-04 to 2026-06-10 | $1,324 | -$244 |
| 32 | 2026-06-11 to 2026-06-17 | $2,801 | $5,112 |
| 33 | 2026-06-18 to 2026-06-24 | -$252 | -$1,496 |
| 34 | 2026-06-25 to 2026-07-01 | $4,832 | $3,793 |
| 35 | 2026-07-02 to 2026-07-08 | -$308 | $2,062 |
| 36 | 2026-07-09 to 2026-07-15 | -$756 | $428 |
| 37 | 2026-07-16 to 2026-07-22 | -$670 | -$460 |
| 38 | 2026-07-23 to 2026-07-29 | $1,145 | -$11 |
| 39 | 2026-07-30 to 2026-08-05 | $5,486 | $3,258 |
| 40 | 2026-08-06 to 2026-08-12 | $585 | -$250 |
| 41 | 2026-08-13 to 2026-08-19 | $983 | $2,463 |
| 42 | 2026-08-20 to 2026-08-26 | $2,278 | $2,352 |
| 43 | 2026-08-27 to 2026-09-02 | $36 | $852 |
| 44 | 2026-09-03 to 2026-09-09 | $4,968 | $2,900 |
| 45 | 2026-09-10 to 2026-09-16 | $2,038 | $170 |
| 46 | 2026-09-17 to 2026-09-23 | $3,899 | -$680 |
| 47 | 2026-09-24 to 2026-09-30 | $2,918 | $1,104 |
| 48 | 2026-10-01 to 2026-10-07 | $1,117 | $1,850 |
| 49 | 2026-10-08 to 2026-10-14 | $279 | $1,002 |
| 50 | 2026-10-15 to 2026-10-21 | $298 | $3,090 |
| 51 | 2026-10-22 to 2026-10-28 | -$1,046 | $1,237 |

## How this was measured

- Every trade list was rebuilt on the desk's engine with the research data as the desk now reads it (alert
  candles stop at the first hole).
- Each trade counts on the trading day it closed; 18:00 New York starts the next trading day.
- Inside a day, each open trade is marked at the worst price of every bar it is in, and the strategies are
  added on one clock. No trade is marked worse than the engine's own worst point for it.
- "Starts" are every trading day of the year as a possible first day, each followed for 20 trading days.
- Weeks are blocks of 5 trading days from 6 November 2025.
