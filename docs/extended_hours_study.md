# Extended-hours patterns vs the 9:30 open and the 18:00 reopen (study, 2026-12-05)

Data: the desk's Databento one-minute continuous files. ES, NQ and GC cover 5 years
(Oct 2021 – Oct 2026), YM and M2K cover 2 years, and SI, CL, HG, PL, PA and MBT cover 1 year.
Times are New York. Costs are the desk's: $5.50 a side plus 1 tick of slippage a side.
Every rule was picked on the first 70% of sessions and checked on the last 30%.

## What was tested

Known before 9:30: the overnight move (18:00 → 9:29), the gap from the prior 16:00 close, Asia
(18:00–02:00), London (02:00–08:30), 8:30–9:29, the last 30 minutes (9:00–9:29), the price's
position in the overnight range, the price against the prior day's high and low, and the prior
day's 9:30–16:00 move.
Targets: 9:30 → 10:00, 10:30, 11:00 and 16:00.

Known at 17:00: the 9:30–16:00 move, the last hour, 16:00–17:00, the whole session, and where
the session closed inside its high–low range.
Targets: 18:00 → 19:00, 20:00, 02:00 and 9:29.

This came to 920 rule checks, either following or fading each signal, on all days or on the
largest third.

## Findings

**9:30 open.** The overnight session on its own does not tell you the direction of the open.
- Following the overnight move from 9:30 to 16:00 lost money on ES (−$159k on 1 contract over
  5 years), NQ (−$153k) and YM.
- Fading the gap back to the prior close lost on every market.
- Gold was the one exception: following its overnight move made +$134k, but with weak years
  (2021 and 2026).

**The one signal that held: the 9:00–9:29 push.** On ES and NQ the first 30 minutes after the
open tend to give part of it back, and then the session goes the push's way.
- Fading the push from 9:30 to 10:00 wins 53–58% on ES, NQ and YM. It is small and uneven.
- Entering at 10:00 in the push's direction and holding to 16:00 made money in every year on
  ES and NQ (table below).
- This is not the market's upward drift. Always being long from 9:30 to 16:00 made only about
  $4k on ES over 5 years.

**18:00 reopen.** There is a real lean, but it does not pay. When a session closes near its
high,
the first 1–2 hours after the reopen tend to go down, and the reverse holds after a close near
the low. This shows on ES, NQ, GC, HG and MBT. ES wins 55–60% of the time over 5 years, in
both the early and the later part. But the average move in that first hour is about 1–2 ES
points, which costs eat. Net it comes to about $0 a trade on ES and a loss on NQ and GC. Use it
as a warning against chasing the reopen in the direction of the close, not as a strategy.

## Strategy: pre-open push, 10:00 entry (ES / NQ)

1. Note the price at 9:00 and at 9:30 (the close of the 9:29 minute).
2. At 10:00, buy if the 9:30 price is above the 9:00 price, or sell if it is below.
3. Exit at 16:00. There is no stop or target, and there is one trade a day.

| Contract | Trades | Win | Net | Avg/trade | Max drawdown | Months up | Every year positive |
|---|---|---|---|---|---|---|---|
| ES | 1,207 | 55.1% | $214,223 | $177 | $31,648 | 72% | yes (+20k, +66k, +27k, +32k, +47k, +22k) |
| NQ | 1,223 | 52.2% | $320,987 | $262 | $49,786 | 70% | yes (+61k, +83k, +12k, +85k, +68k, +14k) |
| MES | 1,207 | 52.7% | $9,473 | $8 | $4,501 | 57% | yes, but thin |
| MNQ | 1,223 | 51.1% | $19,991 | $16 | $5,766 | 61% | no (2023 and 2026 slightly down) |
| YM (2 yrs) | 480 | 49.0% | −$6,260 | −$13 | $30,806 | 38% | no |

Caveats:
- The win rate is about 52–55%, and the edge is in the size of the winners, not how often it
  wins. At this level it does not meet the desk's acceptance bar (55% win rate and $120k).
- On micros the fixed $5.50 commission takes most of the edge.
- YM did not confirm the result.
- This rule was chosen after trying many others. Treat it as a candidate for the desk's
  proving stages, not a proven edge.

```pine
//@version=6
strategy("Pre-open push, 10:00 entry", overlay=true, process_orders_on_close=true,
     default_qty_type=strategy.fixed, default_qty_value=1,
     commission_type=strategy.commission.cash_per_contract, commission_value=5.5, slippage=1)

// Use a chart whose bar size divides 30 minutes (1, 2, 3, 5, 10, 15 or 30).
side = input.string("Both", "Trade side", options=["Both", "Long only", "Short only"])
tz = "America/New_York"
hm = hour(time_close, tz) * 100 + minute(time_close, tz)

var float p900 = na
var float p930 = na
if hm == 900
    p900 := close
if hm == 930
    p930 := close

if hm == 1000 and not na(p900) and not na(p930) and strategy.position_size == 0
    if p930 > p900 and side != "Short only"
        strategy.entry("Push long", strategy.long)
    if p930 < p900 and side != "Long only"
        strategy.entry("Push short", strategy.short)
    p900 := na
    p930 := na

if hm == 1600
    strategy.close_all("16:00 exit")
```

## Proving run (2026-12-05, desk engine, 5 min charts, desk costs)

I rewrote the script in the desk's format, with a protective stop, a session close and the Trade side
input. It passes `pine_problems` and runs on `pine_runtime`. The windows below end on 2026-12-04, and
the last two months fall after the study's data, so they are new to the rule.

| Chart | Stop | 7 days | 30 days | 90 days | 365 days |
|---|---|---|---|---|---|
| ES | $1,500 | −$2,680 | +$3,554 | +$1,406 | +$11,070, 47% win, DD $22k |
| ES | $5,000 | −$3,418 | −$5,210 | −$833 | +$31,604, 54% win, DD $24k |
| NQ | $1,500 | −$3,545 | −$14,753 | −$12,814 | −$3,055 |
| NQ | $5,000 | −$2,100 | −$12,828 | +$10,742 | +$9,358, 50% win, DD $54k |
| MES | $500 | −$391 | −$940 | −$426 | +$898 |
| MNQ | $500 | −$260 | −$405 | +$2,160 | +$146 |

Result: it fails the first stage (7 days) on every chart, and the 30-day stage too, except ES
at a $1,500 stop.
- Over the past year, only ES with a wide stop still makes money: +$31.6k at a 54% win rate. That
  is far under the $120k bar.
- A tighter stop hurts. The setup needs room for the 10:00–16:00 swing.

The scripts that produced these numbers are in the session scratchpad: `session_study.py`
(the 920-rule scan), `setups.py` (bar-by-bar checks of the setups) and `check_b10.py` (the
10:00 version).

## Owner's idea: trade against the other session (2026-12-06)

Each rule trades against the other session and exits at the next session boundary. The 5-year
results use the Databento minutes, and the last-year windows use the desk's 5 min research
series up to 2026-12-04. Desk costs are included.

**The day session against the overnight move** (overnight up → sell at 9:30, out at 16:00):

| Contract | 5 years | Years | Last 365 days | 90 days | 30 days | 7 days |
|---|---|---|---|---|---|---|
| ES | +$77k, 50% win | 2025 +$95k carries it; 2024 −$14k, 2026 −$30k | −$10k | +$13k | +$5k | −$2k |
| NQ | +$112k, 51% | 2025 +$190k; 2024 −$44k, 2026 −$105k | −$85k | +$0k | +$5k | −$6k |
| YM (2 yrs) | +$66k, 51% | every year up | +$25k | +$25k | +$12k | +$4k |
| GC, SI, HG | large losses | metals follow the overnight move instead | | | | |

**The overnight against the day session** (9:30–16:00 up → sell at 18:00, out at 9:29):

| Contract | 5 years | Last 365 days | 90 days | 30 days | 7 days |
|---|---|---|---|---|---|
| NQ | +$95k, 50% (2021 and 2024 down) | +$88k, 53% | +$14k | +$13k | +$11k |
| ES | −$36k (2021–2024 down) | +$38k, 48% | +$31k | +$17k | +$4k |
| HG (1 yr) | +$45k, 58% | +$47k | +$17k | −$8k | +$0k |

Result:
- Trading the day session against the overnight move does not hold up on ES and NQ. It made
  money only in 2025, and lost over the last year.
- The reverse, holding the overnight against the day session's move, has worked on NQ and ES
  since 2025, but not before.
- Every version wins about 48–58% of trades, so none reaches the desk's 55% win rate and $120k
  bar.

## Metals: when they break from the overnight move (2026-12-06)

Question: on which days do GC, SI, HG, PL and PA go against their overnight move in the 9:30–16:00
session, and can that be turned into an indicator?

How often the day goes the overnight move's way, split into quarters by each signal known at 9:29 (size
of the overnight move, the gap, the prior day, Asia, London, 8:30–9:29, the last 30 minutes, the place
in the overnight range, the prior day's high and low) and by day of the week:
- **GC, 5 years:** every bucket goes the overnight move's way 47–57% of the time, and nothing climbs
  steadily from one quarter to the next. The bigger dollar result from going with the overnight move
  comes from the size of the winners, not how often it wins (53%).
- **SI and PA, 1 year:** a small overnight move went the same way more often (about 60%), and SI went
  against the overnight move 60% of the time when the prior day had moved the other way. HG and PL
  did not agree, and 60 sessions per bucket is too few to rely on.

Trades from 9:30 to 16:00, with a $1,500 stop on full size and a $400 stop on micros, and a take profit
of 1R, 2R or none. Desk costs included:

| Rule | GC (5 yrs) | Last 365 days |
|---|---|---|
| Go with the overnight move, TP 1R | +$57k, 51% win, every year but 2021 and 2025 up | −$3k |
| Go with the overnight move, no TP | +$59k, 45% win | −$25k |
| Go against the overnight move when the prior day moved the other way, TP 1R | −$55k, 47% win | −$4k |
| MGC, $400 stop, any TP | about $0 to −$2k | −$3k to −$5k |

SI, HG, PL and PA lost or came out near even over the year with every combination. The $1,500 stop
is about 0.3 points on SI, so it gets hit most days (21–36% wins without a 1R take profit).

Result: nothing at 9:29 reliably says when the metals will turn against the overnight move, so no
indicator was built. Going with the overnight move on GC made money from 2022 to 2024, but it has
lost over the last year.
