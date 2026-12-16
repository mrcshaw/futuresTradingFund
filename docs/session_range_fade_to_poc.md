# Session Range Fade to POC (study and script, 2026-12-09)

The owner's idea, from a chart of ES on Dec 9: a channel at the session high, a channel at the session low and
the session's POC in the middle. In a ranging market, sell from the top channel and buy from the bottom channel
with the POC as the target. The session starts at 18:00 New York; the 19, 55 and 200 VWMAs help with direction
and entries. The script is `docs/session_range_fade_to_poc.pine`, in the desk's format.

Data: ES and NQ 5 minute research series, Oct 2021 to Dec 7 2026, 1 contract, $5.50 a side plus 1 tick on
market and stop fills. The desk engine took the same trades as the study on the last year of ES ($25,436 both).

## How the channels are built

- **High and low channels:** the running session high and low since 18:00, each with a band 10% of the session's
  range deep.
- **POC row:** the session's volume by price row since 18:00, a row being 0.03% of price (2.25 ES points now).
  The row with the most volume is the POC. It is the take profit: its top for a short, its bottom for a long.
- **Stop:** 3 rows outside the session high (short) or low (long), never further than the dollar stop ($1,500).

## What was tested

1. **The plain fade loses.** Selling every visit to the top channel and buying every visit to the bottom one lost
   on both markets with every stop: ES −$75k to −$230k over 5 years, NQ −$93k to −$187k. Trend days run through
   the channel. Broken down by hour, by how old the high or low was, by the size of the range and by each VWMA
   reading, nearly every group lost; the average trade lost about the cost of trading it.
2. **A grid of 384 rule sets on each market,** judged on the first 3 years and then checked on the last 2:
   channel depth, time into the session, age of the high or low, a rejection bar or the 19 VWMA turning toward
   the POC as the entry, four range checks from the VWMAs, the stop buffer, and the smallest reward for the risk.
   - ES: 23 rule sets made money in both parts. They share three things: the entry is the 19 VWMA turning
     toward the POC, the reward to the POC is at least the risk to the stop, and the stop is 3 rows outside.
   - NQ: 8 of 313 made money in both parts, with nothing in common. No NQ version is kept.
3. **The range check.** Trading only when price is on the far side of the 200 VWMA from the POC was best
   (+$36,028). A flat 200 VWMA made $28,430 on a third of the trades with half the drawdown ($5,962). Requiring
   the three VWMAs close together left too few trades and lost.

## Results with the chosen values (ES 5m)

Study, 5 years: 935 trades, 46.4% wins, +$36,028, drawdown $11,986. By year: 2022 +$5.2k, 2023 +$15.2k,
2024 +$1.6k, 2025 −$8.9k, 2026 +$25.3k. Longs from the low channel made $34,076; shorts from the high channel
made $1,952.

Desk engine (`prepare_backtest` copy, to 2026-12-07):

| Chart | 7 days | 30 days | 90 days | 365 days |
|---|---|---|---|---|
| ES 5m | +$4,282 (5 trades) | +$8,097, 57% wins | +$3,217, 43% wins | +$25,436, 51.3% wins, 191 trades, drawdown $9,896 |
| NQ 5m | | +$1,546 | +$4,193 | −$4,648, drawdown $40,984 |
| YM 5m | | +$868 | +$3,042 | −$1,933 |
| GC 5m | | −$6,897 | −$11,689 | −$33,865 |
| CL 5m | | −$7,286 | −$13,908 | −$23,037 |
| MES 5m | | +$106 | −$310 | −$1,289 (the $5.50 fee takes the micro's edge) |

## The ending time

Entries by hour over 5 years on ES: 22:00 to 02:00 was the best stretch (75 trades, 59% wins, about $215 a trade).
02:00 to 04:00 and 08:00 to 09:30 lost. The afternoon from 12:30 to 14:30 made $11k.

| Last entry | Trades | Win | 5 years | Drawdown |
|---|---|---|---|---|
| 02:00 | 78 | 60.3% | +$17,554 | $2,074 |
| 08:00 | 449 | 46.3% | +$23,786 | $8,778 |
| 12:00 | 594 | 45.6% | +$29,954 | $18,293 |
| 14:00 | 738 | 45.7% | +$33,057 | $14,550 |
| 15:55 (the script's default) | 935 | 46.4% | +$36,028 | $11,986 |

Stopping at 02:00 gives the highest win rate and almost no drawdown but only about 16 trades a year. Trading to
15:55 makes the most. No ending time in between is better than both.

## Against the library bar

The bar is 55% wins, $34,000 a year, 60 trades and a drawdown under $25,000. On ES the last year made $25,436 at
51.3% wins with a $9,896 drawdown: it clears the trades and the drawdown, and misses the profit and the win rate.
Over 5 years it averaged about $7,000 a year, and 2025 lost. It is an ES result only.

What did not help: a tighter stop (1 row outside: −$38k), a smaller reward than the risk (−$20k), waiting 2 hours
or more into the session to start (8 hours: +$14.5k), a rejection bar as the entry.

## The owner's correction: bands from the day session, traded overnight (2026-12-09)

The owner explained the bands: they sit at the high and low where price held during the day's heaviest volume,
and the idea is that those levels hold in the overnight session, when volume is lower, so a couple of trades can
be taken from a band toward the opposite one. This was tested separately from the script above, which uses the
running high and low of the session from 18:00.

Levels: the 9:30–16:00 session's high, low and POC row (and, as a second reading, its 70% value area), fixed from
18:00 until 9:30. ES and NQ, 5 years, 1,287 nights each.

**Volume really is lower overnight.** ES averages 520–850 contracts a 5 minute bar from 18:00 to 02:00, 1,300 from
02:00 to 07:00 and 3,300 from 07:00 to 9:30.

**The levels do not hold.** After the overnight first trades into a band:

| Until | ES: level held | ES: reached the POC first | NQ: level held | NQ: reached the POC first |
|---|---|---|---|---|
| Midnight | 44% | 22% | 38% | 19% |
| 02:00 | 42% | 24% | 35% | 21% |
| 04:00 | 37% | 26% | 32% | 22% |
| 09:30 | 30% | 31% | 26% | 26% |

"Held" means no 5 minute close more than one row beyond the day's high or low. Even in the quietest hours the level
gave way more often than it held, and price got back to the POC before breaking in about one night in four. The
value area held less often (16% on ES, 14% on NQ, to 9:30). Only 101 ES nights in 1,287 reached both bands.

**No fade from these bands made money.** 192 rule sets on each market: touch, rejection bar or the 19 VWMA turn as
the entry; the POC, 4 rows, 8 rows or a quarter of the day's range as the target; a stop 2 or 4 rows outside the
level; last entry at midnight, 02:00, 04:00 or 9:25. None was profitable in the first 3 years on ES or on NQ. The
best ES set lost $4,668 over 5 years at 54% wins. The first-look runs with wider targets lost $27k to $96k.

**Trading with the break does not work either.** Buying the first overnight close above the day's high (selling
below the low) with a stop back inside lost on ES in every version (−$18k to −$72k). On NQ it was between −$49k and
+$12k, with 2026 down in every version.

Result: the day session's high and low are not levels the overnight respects, in either direction, so no overnight
version of the script was written. The version above, built on the session's own running high and low, is the
only form of the idea that made money, and only on ES.

## Only when the 1 hour chart is ranging (owner, 2026-12-09)

"The market needs to be ranging on the hour chart." Six readings of ranging on the 1 hour chart, from closed hour
candles only: the straight-line move across 40 candles under 1 or 2 hour ranges, the 40-candle efficiency ratio
under 0.10, ADX(14) under 20 or 15, and a 40-candle span under 8 hour ranges.

**Overnight fade from the day's bands.** Ranging on the hour chart did not make the day's high and low hold: on ES
they held to 02:00 on 24–41% of ranging nights against 42% on all nights (NQ 30–33% against 35%). Of 204 ES rule sets
1 made money in both the first 3 years and the last 2 (+$2,483 over 5 years); of 206 NQ sets 5 did, the best
+$20,362 with almost all of it in 2025. No overnight version is kept.

**The ES session script.** The hour-chart check helps here. With the script's other values unchanged (ES, 5 years):

| Hour chart | Trades | Win | 5 years | Drawdown | Years |
|---|---|---|---|---|---|
| No check (before) | 935 | 46.4% | +$36,028 | $11,986 | 2025 −$8.9k |
| **ADX under 20** | 273 | 48.4% | +$23,584 | $5,880 | every year up: +6.9k, +0.3k, +4.8k, +0.7k, +10.2k |
| ADX under 25 | 460 | 44.8% | +$17,390 | $9,110 | 2025 −$1.0k |
| Efficiency under 0.20 | 545 | 45.7% | +$22,355 | $13,350 | 2022 and 2025 down |
| Straight-line move under 2 ranges | 297 | 46.1% | +$13,896 | $6,786 | 2022 and 2025 down |

The script now trades only while the 1 hour ADX(14) is under 20 (`Only when the 1 hour chart is ranging`, on).

**EMA crossovers as extra confluence.** On top of ADX under 20, requiring a 9/21, 9/19, 5/13 or 19/55 EMA crossover
toward the POC within 0–12 bars of the entry left 1 to 186 trades in 5 years and at best +$7,742 (9/19 within 12
bars, 61 trades). Every version made less than the hour-chart check alone, so no crossover was added.

Desk engine, to 2026-12-07, with the hour-chart check:

| Chart | 7 days | 30 days | 90 days | 365 days |
|---|---|---|---|---|
| ES 5m | no trades | +$416 (2 trades) | +$3,192 (11), 64% wins | +$11,342, 61 trades, 57.4% wins, drawdown $4,696 |
| NQ 5m | | | | −$26,643 |
| YM 5m | | | | −$8,486 |

On ES the year now clears the 55% win rate, the 60 trades and the drawdown limit, and misses the $34,000 profit
($11,342). It is a quiet, low-risk ES script: about 55 trades a year.

## Bollinger bands overnight in a ranging hour chart (owner, 2026-12-09)

The owner set the session script aside ("don't file it") and asked for Bollinger bands instead: overnight, in a
ranging hour chart, short at the upper band, long at the lower, out at $500 or $1,000 profit. Tested on ES and NQ,
5 years, entries 18:00 to 02:00 or to 9:25 and flat by 9:25: BB(20, 2) and (20, 2.5); entry on a touch of the band,
a close beyond it, or a close back inside; no ranging check or one of four (1 hour ADX under 20 or 25, straight-line
move under 2 hour ranges, efficiency under 0.2); take profit $500 or $1,000; four stops. 480 rule sets on each.

- **As described** (BB 20, 2, a touch, ADX under 20, $500 out): ES −$15,622 to −$71,336 over 5 years with every stop
  tried; NQ −$117,191 to −$157,297. It wins 49–72% of trades, but the losers are larger than the $500 winners.
- **ES:** 9 of 480 sets made money in both the first 3 years and the last 2. The best is BB(20, 2.5), a touch, ADX
  under 20, $1,000 take profit, $1,000 stop, entries until 02:00: 551 trades, 53.9% wins, +$32,952, drawdown
  $8,844, last year +$16,615. By year +11.7k, +2.6k, +0.2k, −0.8k, +15.8k. Longs made $39,282 and shorts lost
  $6,330, so most of it is the index's rise overnight rather than the band.
- **NQ:** none of the 480 made money in both parts.

No version clears the library's $34,000 a year, and the best is about one setting in fifty, so no script was written.

## Bollinger on the 5 minute chart: fade when ranging, middle band when trending (owner, 2026-12-09)

The owner's design: everything on the 5 minute chart, no 1 hour check. When the 5 minute chart is ranging, fade the
bands (a bar pokes outside the band and closes back inside); when it is trending, enter at the middle band in the
trend's direction (a bar touches the middle band and closes back on the trend side). Out at $500 or $1,000, a fixed
stop. Ranging and trending were read from the middle band's slope over 10 or 20 bars, in half band widths. Tested
overnight (18:00–9:25) and over the whole session, each half alone and both together: 288 rule sets on each market.

| | ES: profitable in both parts | ES best (5 years) | NQ: profitable in both parts | NQ best (5 years) |
|---|---|---|---|---|
| Both together | 2 of 96 | +$22,458, avg $9 a trade, drawdown $43,133 | 0 of 96 | −$28,292 |
| Fade when ranging | 2 of 96 | +$15,251, last year −$27,770 | 0 of 96 | −$97,300 |
| Middle band when trending | 0 of 96 | −$36,422 | 8 of 96 | +$25,525 overnight, avg $16, drawdown $34,429 |

The best versions make $9 to $16 a trade over 1,500 to 2,500 trades, with drawdowns of $34k to $69k: about what the
costs and luck allow either way. The fade worked a little on ES and lost on NQ; the trend pullback did the opposite.
No version is a strategy, so no script was written.
