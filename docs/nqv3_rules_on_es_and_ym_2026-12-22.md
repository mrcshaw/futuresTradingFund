# NQV3's rules on the ES and YM scripts (2026-12-22)

Owner: run NQV3 with the London fade off, make similar updates to ES, check YM, keep only what holds "with no extra drawdown or very
small amount". One contract, $5.50 a side and one tick, filled the way the TradingView tester fills. ES five years, YM two (its prices
start in November 2024). Years run 18 December to 18 December, the last one to 2026-12-21. The script pasted as YM was the ES script
again; the YM work uses the saved "Losers Out Smoothed" file.

## ES: each rule alone, against the No Friday Level Sweep script (five years: +$68.7k)

| rule | five-year net | drawdown 2025-26 / 24-25 / 23-24 / 22-23 / 21-22 | kept |
|---|---|---|---|
| today | +$68.7k | 2.19 / 3.36 / 2.44 / 6.48 / 5.62k | |
| Fed day skip | +$68.5k | 2.19 / 3.36 / 2.23 / 6.54 / 5.62k | no: changes nothing |
| pre-CPI skip | +$66.4k | 2.19 / 3.36 / 2.89 / 5.67 / 4.95k | no: costs $2.4k this year |
| refunding trade | +$70.8k | 2.38 / 3.83 / 2.43 / 4.77 / 5.62k | no: 0 of 4 this year |
| pause 4 | +$68.5k | 2.19 / 4.13 / 3.49 / 6.34 / 4.28k | no |
| evening start, NQ's setting (1.5x, up only) | +$78.2k | 2.14 / 3.83 / 2.71 / 6.86 / 6.85k | no: deeper in four years |
| **evening start 1.75x, both ways** | **+$80.8k** | **2.14 / 3.36 / 2.50 / 6.54 / 5.62k** | **yes** |
| the same + London fade 1.75x | +$90.4k | 2.32 / 2.70 / 2.83 / 4.75 / 5.75k | switch, off |

Evening start 1.75x: 38 of 67 won, +$12,088; it lost $532 in 2023-24 and made money in the other four years. Every neighbour tried with
both ways (30 to 90 minutes, 1.25x to 2x, targets 1 to 3 times, two stops) was positive over five years. At 1.5x, 0.01% of random
evening picks did as well. 1.75x was chosen from those neighbours for its drawdown.

## YM (two years: +$45.5k and +$1.2k, drawdown $5.93k and $9.08k)

- Fed skip, pre-CPI skip, refunding trade, pause 4: each lowers the two-year profit. Evening start: 10 of 17 up starts, +$1.9k, but
  $1.2k more drawdown in 2024-25; both ways it loses. Not added.
- Ride stop from its own fill (already in NQ and ES): +$46.1k / +$1.7k, drawdown $5.93k / $8.79k. Added.
- London fade 1.75x: 36 of 55, +$10.7k, but +$1.6k of it this year, and the last 90 days fall $3.7k instead of $2.5k. Switch, off.
- YM prices after 2026-11-01 are Yahoo's. One false candle (2026-11-09 05:45, a 390-point dip that did not happen) had turned a losing
  London trade into +$1,544; removed before these figures.

## London on NQ, by window (NQV3, 1.5x)

Year +$9.3k with $1.4k more drawdown; last 180 days +$1.2k in 16 trades. At 1.75x: year +$4.7k with $0.7k more; last 180 days -$0.1k.

## One account, one contract each

NQV3 + ES: the fall by year with the new ES file against the old one is $6.12k v $6.07k, $5.30k v $5.30k, $6.07k v $5.60k, $8.67k v
$8.67k, $14.96k v $14.96k. NQ and ES both had an evening start on 27 nights in five years and both lost on 7.

Files: `strategy_picks/ES/... Level Sweep Evening Start London Switch.pine` (ES_V2), `strategy_picks/YM/... Losers Out Smoothed London
Switch.pine` (YM_V2). Neither has been run in TradingView yet.
