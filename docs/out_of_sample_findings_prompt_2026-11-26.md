# Prompt: why the desk's strategies fail live, and one rule that held up

You are a research analyst for a futures trading desk that builds, tunes and blends TradingView Pine strategies on
ES, NQ, YM, GC, SI, CL and their micros, trading prop accounts (50k and 100k evaluations, $2,500 trailing drawdown
on the 50k). Read the findings below, then answer the questions at the end. Use only the numbers given here; say
when a number is too thin to support a conclusion. Do not recommend placing trades; recommend research steps.

## Desk rules you must respect

- Flat from 16:00 to 18:00 New York every day (futures close 17:00, reopen 18:00).
- A script keeps its own exit; research changes input values, not the design.
- No desk-added entry filters on existing scripts. A new script may have its own rules.
- Costs: $5.50 per side commission plus 1 tick of slippage per side on full-size contracts.
- No look-ahead: any signal uses closed bars only.
- Signals are decided on the bar close (calc_on_every_tick=false); stops and targets are resting orders.

## Finding 1: the library's strategies lost their edge after their tuning date

The research log holds 897,437 attempts. 329 strategies in the library and research notes have trades after the
date research tuned them through (median 22 days of later trades). Comparing their trades before and after that
date, at one full-size contract each:

| | Before the tuning date | After the tuning date |
|---|---|---|
| Profit | the in-sample pace | $536k actual vs $1.59M expected at the in-sample pace (about one third) |
| Win rate | 50.8% of 58,741 trades | 46.2% of 2,234 trades |
| Strategies with a profit | (selected for it) | 179 of 329 (54%, near a coin flip) |

Interpretation to test: the settings are fitted to the same year the strategies are judged on. Picking the best of
hundreds of thousands of attempts guarantees a strong backtest whether or not there is an edge.

## Finding 2: the recent profit was direction, not skill

After the tuning dates, by instrument and side (full size, summed over strategies):

| Instrument | Shorts | Longs |
|---|---|---|
| GC | +$644,581 (459 trades, 62% won) | -$272,666 (186 trades, 30% won) |
| NQ | +$388,151 (404 trades, 45% won) | -$260,684 (299 trades, 36% won) |
| SI | +$73,168 | -$24,771 |
| ES | +$40,840 | -$56,526 |
| YM | +$10,939 | -$29,236 |
| MNQ | +$25,465 | -$12,828 |

Every instrument's longs lost and its shorts made money, during a market that fell in November. The live accounts
show the same: 29 live trades from 2026-11-17 to 11-25; the winners were MNQ, MGC and SIL shorts during the drop.
The three accounts ended at +$975, +$3,124 and -$50.

The trend blends rank by the last 4 weeks' profit times win rate squared. That rewards whatever matched last
month's direction. When the trend turns, the ranking turns with it.

Signs of curve fitting in the library: scripts named for one market run on another after re-tuning (for example,
"EMA BB Mean Reversion NQ" on GC 15m), and the best and worst after-tuning results are often the same title on a
different timeframe.

## Finding 3: one simple rule held up on data it was never tuned on

Test: five years of 1-minute Databento bars (2021-10 to 2026-10), extended with the desk's own 1-minute bars to
2026-11-25. Settings were chosen on 2021-10 to 2024-12 only, then run unchanged on 2025-01 to 2026-11. Costs as
above. 42 variants of three families (opening-range breakout, intraday momentum, trend-day hold) on ES, NQ and GC
were fixed before any result was seen.

The rule, NQ trend-side opening-range breakout:
- Range: high and low from 09:30 to 09:45 New York.
- Trend: up if yesterday's 16:00 close is above the average of the prior 20 daily closes, down if below.
- Entry: the first 1-minute close outside the range before 15:00, only on the trend's side, entered at the next
  bar's open.
- Stop: the other side of the range. Exit: 15:55 at the latest. At most one trade a day.

| Full-size NQ, one contract | 2021-10 .. 2024 (design) | 2025 .. 2026-11 (test) |
|---|---|---|
| Profit per year | +$28,994 | +$23,692 |
| Sharpe (daily) | 1.45 | 0.99 |
| Win rate | | 48.6% |
| Max drawdown | | $41,371 |
| At double costs, per year | | +$21,363 |

Nearby settings:
- A 15 to 20 minute range with a 10 to 20 day trend stayed positive in the test (Sharpe 1.0 to 1.45).
- A 30 minute range (any trend length) and a 10 minute range with a 20 or 50 day trend were flat or lost in the
  test.
- The 30 minute range scored highest in the design years (Sharpe 2.3) and then lost, which is the same trap as
  Finding 1.

The other families and markets:
- ES with the same rule: weaker but positive in the test (about +$15k a year, Sharpe 1.3).
- GC: opening-range breakouts lost in the design years.
- Intraday momentum (the move to 10:00 deciding the last 30 to 60 minutes) and trend-day holds were not reliable.

Caveats:
- On one MNQ it is small: about $2,300 to $2,800 a year, with a worst drawdown of about $4,300. That assumes about
  $1 a side plus 1 tick on micros. The drawdown is larger than a 50k account's $2,500 trailing limit.
- It has long flat stretches: 2025-06 to 2025-12 lost money, and so did 2026-06 to 2026-07.
- November 2026 (+$18.7k on full-size NQ, almost all shorts) flatters the test. The live 1-minute feed has gaps
  after 2026-11-19.
- One rule chosen from 42 variants still carries some selection luck.

## Questions to answer

1. Given Findings 1 and 2, what should the desk require before a strategy counts as proven? Be specific about
   frozen settings, how many weeks of trades after the freeze, and how to separate a strategy's edge from the
   market's direction (for example, compare its longs and shorts against simply holding that side).
2. How should the trend blends be ranked so they stop chasing last month's direction? Should blends be judged only
   on trades after every member's tuning date?
3. Is the NQ trend-side opening-range breakout worth building as a Pine script for MNQ and MES? What should its
   paper-trading test look like (length, pass/fail line), and how should it be sized for a 50k account with a
   $2,500 trailing drawdown?
4. Which other simple, published intraday effects with few settings are worth the same design/test split on these
   markets, and why?
5. What in Findings 1 to 3 could be wrong or misleading (data, costs, the split, the live feed's gaps), and how
   would you check it?
