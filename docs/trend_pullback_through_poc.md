# Trend Pullback Through POC (study and script, 2026-12-07)

The owner's setup: read the trend from the last 40 one-hour candles, then on the 5 minute chart sell when
price pulls back ABOVE a red POC band in a downtrend (buy BELOW a green band in an uptrend). The script is
`docs/trend_pullback_through_poc.pine`, built from Day Shift Delta Volume Breakout colored Back ground Good
Copy: the same POC band (120 bars, 10 rows, 1.2837% delta), dollar stop, session and daily limits.

Data: NQ 5 minute research series, Oct 2021 to Dec 7 2026, 1 contract, $5.50 a side plus 1 tick. The study
rebuilt the script's POC band bar for bar. The desk engine then took the same 147 trades as the study on the
last 120 days.

## How far price runs above the POC before it turns

Runs of closes above a red POC while the 1 hour trend is down (1,979 runs; longs below a green POC are similar
but smaller). "Ranges" are the average 5 minute range for that time of day over the last 14 sessions.

| | Half of runs stop within | 75% within | 90% within |
|---|---|---|---|
| NQ points above the band top | 32 | 74 | 146 |
| Time-of-day ranges, all hours | 1.6 | 3.9 | 8.4 |
| 9:00–12:00 ET | 1.1–1.2 | 2.4–2.9 | 4.3–6.2 |
| 18:00–03:00 ET | 2.1–3.0 | 4.4–7.8 | 8.6–13.0 |

- In points the run is about the same day and night. Overnight bars are smaller, so the same run is more bars'
  worth of movement.
- 67% of runs came back down through the band by 20 points or more within 4 hours.
- A $1,500 stop is 75 NQ points, so an entry at the first close above the band survives about 75% of runs.

## What was tested (5 years, both sides)

| Question | Result |
|---|---|
| Is the 1 hour trend needed? | Yes. Without it the setup lost or swung by year (−$107k to +$144k). With it, every year was positive. |
| When to enter above the POC? | On the first close beyond the band: +$184k. Waiting for a run of 1, 2 or 4 time-of-day ranges made +$131k, +$42k, +$93k. Waiting for a turn candle made −$1k to +$33k. Entering when price fell back inside the band made +$1k to +$22k. |
| Only when the POC is red for shorts? | Yes. Red for shorts and green for longs: +$184k, drawdown $43k, every year up. Any color: +$201k but drawdown $76k and 2025 lost $30k. The opposite color: $0. |
| A longer EMA on the 5 minute chart? | No. Requiring price beyond a falling 200 EMA cut it to +$79k and made 2024 lose $21k. |
| How strong must the trend be? | A straight-line move of 2 one-hour ranges across the 40 candles. 1 made more (+$208k) with a larger drawdown; 3 lost two years. |
| Stop and take profit | $1,500 / $3,000: +$184k, 40% wins. $1,500 / $2,250: +$173k, 45% wins. $2,500 / $2,500: +$115k, 52% wins, 2022 and 2024 down. $750–$1,000 stops lost two years. |

Chosen values: trend strength 2, enter on the first close, red/green required, stop $1,500, take profit $3,000.
The `Wait for a run beyond the POC` input is in the script at 0 (off), so research can still search it.

## Results with the chosen values

Study, NQ, 5 years: 2,130 trades, 39.8% wins, +$183,605, drawdown $42,538. By year: 2022 +$34k, 2023 +$29k,
2024 +$4k, 2025 +$42k, 2026 +$70k. 40 of 63 months up; worst month −$20,015. Shorts +$106k, longs +$78k.

Desk engine (`prepare_backtest` copy, run to 2026-12-07):

| Chart | 7 days | 30 days | 90 days | 365 days |
|---|---|---|---|---|
| NQ 5m | −$3,100 (5 trades) | −$9,254 (34) | +$25,849 (116), 40.5% wins | +$76,573 (532), 39.7% wins, drawdown $36,386 |
| ES 5m | −$1,176 | −$3,647 | −$1,524 | +$8,366, 42% wins |
| YM 5m | −$852 | +$2,306 | +$392 | −$39,262 |
| GC 5m | no trades | no trades | no trades | −$40,236 |

- It fails the first two proving stages on NQ right now: the last 30 days lost on the long side while NQ's
  trend read up and price fell.
- The win rate is about 40%, under the library's 55% bar, and the year's drawdown is over the $25,000 limit.
- It is an NQ result. ES is flat, and YM and GC lose with these values.

## The owner's concerns

- **Price going far enough above the POC to hit the stop.** The run stops within 74 points three times in
  four, so the $1,500 stop sits just past that. Waiting for a bigger run before entering did not help: the
  runs that go further tend to keep going.
- **The uptrend on the 5 minute chart that fails (circled in red).** The script only buys while the 1 hour
  trend reads up and only sells while it reads down, and it stays out when the 40 candles show no trend.
  On Dec 4 the trend did not read down until about 07:00 ET, so the first hours of that fall were not traded.
- **Time of day.** Entries from 13:00 to 15:55 ET won 50.5% (+$49k) and 18:00–24:00 made +$76k. Entries from
  03:00 to 11:00 ET made about $0 over 5 years. No hour filter was added to the script.

## Chop while the 1 hour trend is weak right now (owner, 2026-12-07)

The owner's chart showed three longs stopped in a row in a sideways stretch while the 1 hour trend still read
up, and asked for the VWMA back. Each guard below was tested on the base rule (NQ, 5 years, $1,500 / $3,000).

| Guard | 5 years | Drawdown | Notes |
|---|---|---|---|
| None (base) | +$183,605 | $42,538 | every year up |
| POC band moved the trend's way over 240 bars | +$198,489 | $39,013 | the 279 trades it removes lost $25k at 36% wins; 180–300 bars give +$181k to +$206k |
| VWMA 55 slope with the trade | +$68,119 | $90,326 | 2024 −$37k, 2025 −$16k |
| VWMA 75 slope with the trade | +$87,335 | $54,298 | 2024 and 2025 down |
| Band guard + VWMA 55 slope | +$65,212 | $90,532 | 2024 −$33k, 2025 −$21k, 2026 +$49k |
| Last 3, 6 or 10 one-hour candles agree | −$51k to +$136k | $46k–$85k | worse |
| 5 minute efficiency ratio with the trend | −$18k to +$162k | — | worse |
| Wait 12–144 bars after a loss | +$90k to +$118k | $47k–$75k | worse |
| Stop a side after 2 losses in a session | +$158,060 | $40,576 | slightly worse |
| Daily loss limit $1,500 / $3,000 | +$143k / +$162k | $44k | worse |

The win rate stayed between 38% and 42% under every guard. Strings of stopped trades are part of this entry; the
profit comes from the 2-to-1 take profit, not from avoiding them.

Desk engine, NQ 5m, to 2026-12-07, with the band guard on:

| VWMA 55 slope | 7 days | 30 days | 90 days | 365 days |
|---|---|---|---|---|
| Off | −$3,100 | −$6,212 | +$25,474 | +$86,168, 40.4% wins, drawdown $35,390 |
| On (the script's default) | +$1,463 (2 trades) | +$7,593, 47% wins | +$19,970, 46% wins | +$54,170, 42.6% wins, drawdown $24,227 |

The VWMA does what the owner expected on the recent chart: it passes the 7, 30 and 90 day stages and keeps the
year's drawdown under the $25,000 limit. Over 5 years it gave up two thirds of the profit and lost in 2024 and
2025. The script ships with it on and with a switch (`Require the VWMA slope with the trade`).

## When to enter: the 19 SMA, crossovers and Bollinger bands (owner, 2026-12-07)

The owner asked for a 19 SMA with crossovers, then Bollinger bands to time the entry against the pullback, and
suggested waiting until the SMA points the trade's way because the script gets in too early. In each test the
close beyond the POC arms the side, and the entry is the trigger below within a set number of bars. NQ, 5 years,
$1,500 / $3,000, band guard on.

| Entry | 5 years | Drawdown | Years |
|---|---|---|---|
| First close beyond the POC (before) | +$198,489 | $39,013 | 2024 flat, the rest up |
| **19 SMA turns the trade's way, within 30 bars** | **+$220,820** | **$27,831** | every year up: +21k, +43k, +9k, +59k, +82k |
| Price crosses the 19 SMA, within 30 bars | +$155,315 | $29,208 | every year up |
| 19 SMA crosses the 55 VWMA, within 36 bars | +$41,560 | $57,088 | 2024 −$28k |
| 19 SMA as a filter only (side of the VWMA, or its slope) | +$35k to +$69k | $46k–$83k | worse |
| Bollinger (20, 2): close beyond the outer band, within 30 | +$166,403 | $48,424 | 2024 −$15k |
| Bollinger (20, 2): close back inside the band, within 30 | +$109,240 | $58,082 | 2024 and 2025 down |
| Bollinger (20, 2.5) and (40, 2), every version | −$6k to +$115k | $27k–$105k | worse |

- Waiting for the SMA to turn is the best entry tested. It holds at nearby values: 18 to 48 bars made +$170k to
  +$237k, and a 22 SMA made +$200k. A 13 or 16 SMA is worse (+$131k, +$135k).
- 42% of trades win, against 40% before. 40 of 63 months were up; the worst month lost $15,052.
- Bollinger bands did not help. Selling at the upper band gets in while the pullback is still running.
- With the SMA turn, the VWMA slope filter costs profit over 5 years (+$119,578) and over the last year.

The script's entry is now `SMA turns the trend's way` (19 SMA, 30 bars). The first-close and crossover entries are
still choices of the `Entry` input, and the VWMA filter is off.

Desk engine, NQ 5m, to 2026-12-07:

| Entry | 7 days | 30 days | 90 days | 365 days |
|---|---|---|---|---|
| 19 SMA turns (the script's default) | +$2,926 (4 trades) | +$11,588, 45% wins | +$40,774, 47% wins | +$92,315, 42.4% wins, drawdown $24,562 |
| Same, take profit $2,250 | +$1,426 | +$11,598, 55% wins | +$29,511, 51% wins | +$52,013, 45.7% wins, drawdown $27,589 |
| Price crosses the 19 SMA | −$3,100 | +$5,562 | +$15,325 | +$62,121, drawdown $29,133 |
| First close beyond the POC | −$3,100 | −$6,212 | +$25,474 | +$86,168, drawdown $35,390 |

With the default entry the year clears the $34,000 profit bar and the $25,000 drawdown limit. The win rate (42%)
is still under the 55% bar. ES made $6,720 over the year with these values and YM lost $16,936.
