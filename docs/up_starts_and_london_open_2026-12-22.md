# When the up starts won, and the 2am/3am open (2026-12-22)

NQ, one contract, $21 costs a trade, five years 18 December to 18 December. Script figures are V2's own trades.

## Up starts: not a rising-market effect

Won by script year, oldest first: 4 of 7, 5 of 6, 5 of 8, 6 of 7, 7 of 9. Last 90 days 2 of 2 (+$3,978), last 180 days 4 of 5 (+$6,940). NQ was down 8.4% over those 90 days.

- After NQ had fallen for 20 days: 14 of 19, +$16.6k. After it had risen: 13 of 18, +$8.5k.
- Buying at 19:00 on every Monday-to-Thursday night: 47% won, -$12 a trade. On normal nights with price up: -$18. On big up starts: 78%, +$705 (40 nights, outside the script).
- Down starts: last 90 days 2 of 5 (+$930), last 180 days 2 of 6 (-$86).

## 2am against the day

02:00 New York is Frankfurt's open and 03:00 London's. Tokyo opens at 19:00 (winter) or 20:00 (summer). 1,225 days, NQ and ES.

- Direction: the 02:00-03:00 and 02:00-04:00 moves go the same way as the day session 51% of the time (big moves 50-51%), and as the 09:30 candle 49-50%. Breaking the Asian high or low does not carry into the day either.
- Size: a busy 02:00-04:00 comes before a day 1.21 times normal, a quiet one 0.83. The Asian session says as much.
- The script's openings won 59% when they agreed with 02:00-04:00 and 43% against, but on the bigger sample it is 43% and 42%: not real.

## Trades

216 rules around 02:00 and 03:00 (candle follow or fade, Asian range break or poke, Asian trend), three exits, NQ and ES. 70 made money on NQ, 22 on both. The best: when 03:00-03:30 covers 1.5 times its 20-day average or more, trade against it at 03:30. 50-point stop and target: NQ 175 trades, 62.9% won, +$38.5k; ES 179, 59.2%, +$8.6k. The best of all 216 by coin flip does as well 3% of the time. Candles of 25 to 40 minutes hold on both markets; 15, 20 and 60 do not, and the same rule from 02:30 or 03:30 loses.

In the full script, on top of up starts only (net, then drawdown 2025-26, 2024-25, 2023-24, 2022-23, 2021-22):

| Script | Five-year net | Yearly drawdowns |
|---|---|---|
| V1 | $181.5k | 7.4, 7.6, 7.6, 9.9, 15.3k |
| V2 | $240.9k | 7.3, 5.3, 7.4, 7.0, 10.4k |
| Up starts only | $237.5k | 7.3, 5.3, 6.4, 7.1, 10.4k |
| + London, $1,000/$1,000 | $274.6k | 9.3, 6.3, 6.5, 7.6, 11.5k |
| + London, $700/$700 | $267.2k | 8.7, 6.0, 6.7, 7.0, 9.8k |

Saved as `strategy_picks/NQ/... Level Sweep News Days Up Start London Switch 5m.pine` (title NQV3): up starts only, London fade as a switch, OFF. Setting "Both" gives V2's trades exactly.
