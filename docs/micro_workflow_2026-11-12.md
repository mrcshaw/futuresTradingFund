# Signals on the full-size chart, trades on the micro (12 November 2026)

Backtests only, on the desk's own data. Not financial advice.

## What changed and why

The three scripts you meant to start, at one full-size contract each, breached both accounts in the first
week of the last year (`docs/account_blend_2026-11-12/three_scripts_backtest.html`). One full-size contract
with a $700 stop loses an account's whole drawdown in three or four trades.

So research now works the way the account blend does. A script still runs on the full-size chart, where its
volume and price signals were written. Its trades are counted on the micro contract. The workflow is also
shorter: fewer rules, one number to steer by, fewer charts.

## Where a script runs and where its trades are counted

| Signals on (the chart) | Trades counted on | One point is worth |
|---|---|---|
| ES | MES | $5 instead of $50 |
| NQ | MNQ | $2 instead of $20 |
| YM | MYM | $0.50 instead of $5 |
| GC | MGC | $10 instead of $100 |

A micro makes a tenth of each trade's price move and pays $1.00 a side. A result names both: "signals on ES,
trades on MES". In the library it stays under the chart it ran on (ES1!).

## How the size is solved

The size is no longer searched. For each result the desk works out the most micros that keep

- the risk on one trade at or under **$500**, and
- the drawdown at or under **$2,000** ($20,000 on the full-size chart),

and never more than **10** micros (ten micros are one full-size contract).

Worked example. A $3,000 stop on the ES chart is $300 on one MES, plus $2.00 commission: **$302 at risk on
one MES**. Two MES would risk $604, so the risk limit allows one. If the script makes $105,000 a year on the
ES chart with an $18,000 drawdown, one MES makes about $10,500 with an $1,800 drawdown, inside $2,000. The
result reads: signals on the ES chart, orders on 1 MES, $302 at risk on a trade, $10,500 profit and $1,800
drawdown at that size, profit / drawdown 5.8.

Every dollar you see for a result (page, email, post) is at that solved size, with the size named beside it.
A result that breaks a limit with one micro keeps one micro and fails that rule.

## The rules a result must pass

All at the solved size. The numbers are boxes on the strategy library page; the ones below are what the desk
starts with, and a change there applies at once.

| Rule | Today | 7-day test | 30-day test | 90-day test | Year |
|---|---|---|---|---|---|
| Profit | above $0, and above $10,000 a year on the micro ($100,000 on the full-size chart) | $192 | $808 | $2,462 | $10,000 |
| Risk on one trade | at most $500 | same | same | same | same |
| Drawdown | at most $2,000 ($20,000 on the full-size chart) | same | same | same | same |
| Profit factor | above 1.1 | same | same | same | same |
| Fewest trades | 50 a year | 1 | 5 | 13 | 50 |
| Losing weeks | at most 45% of the weeks lose money; a week with no trade is flat | not checked | not checked | not checked | checked |

The profit, drawdown, profit factor and trade boxes can each be turned off. The risk on one trade is always
checked. A run with an error fails.

You asked for strategies that make over $100,000 a year on the full-size chart while losing about $20,000
at most, traded on the micro. On one micro that is $10,000 a year inside a $2,000 drawdown, and that is what
the boxes are set to. A result with a smaller drawdown is sized up to more micros and judged at that size.

## The one number, and the one-month aim

The search steers by one number: **profit / drawdown**. The size cancels out of it, so a change of size never
looks like a better strategy. The drawdown in it is never counted as less than two losing trades, so a short
run that happened not to fall does not read as a perfect strategy. Wherever the desk picks the "better" of
two results it asks first whether the result passes the rules for its window, then which has the higher
profit / drawdown.

The aim is still to pass the 100k evaluation ($6,000) in one month with a blend of four scripts. Each script
then has to make $1,500 a month, $18,000 a year, inside its $2,000 drawdown: a profit / drawdown of **9**.
Each result shows that aim beside its own number, and its **months to pass**: how many months four scripts
like it would need to make the $6,000. The example above ($10,500 a year on 1 MES) needs about 1.7 months.
These two are shown, never a pass or fail rule.

## The stop on the full-size chart

The stop is set in full-size chart dollars, as before, and may now go up to **$3,000** (it was $700). On a
micro that is a tenth:

| Stop on the full-size chart | Risk on one micro (with $2.00 commission) | Size the risk limit allows |
|---|---|---|
| $2,000 | $202 | 2 micros, $404 at risk |
| $2,500 | $252 | 1 micro, $252 at risk |
| $3,000 | $302 | 1 micro, $302 at risk |

Every dollar stop opens at $2,000, whether the script was written with less or more, and the search then
measures $2,500 and $3,000. A value you emailed stays as you set it. The take profit stays larger than the
stop.

## The studies

ES, GC, NQ and YM, on the 5-minute and 15-minute charts: eight studies for each script, on eight chart
engines, plus the creation engine. The 2-minute chart and the micro charts (MES, MNQ, M2K) are no longer
studied.

## How to confirm a result in TradingView

1. Put the script, with the listed settings, on the **full-size** chart the row names (for example ES 15m),
   at one contract (the script's own count, for the few scripts that trade more).
2. The Strategy Tester shows full-size dollars. The desk keeps those same two figures (profit and drawdown
   on the full-size chart) for you to match: in the comment lines at the top of the script, and on the
   strategy library page when you hover over a row's profit or drawdown.
3. A micro makes a tenth of each trade, less $1.00 a side. With the script's $5.50 a side that is: the
   full-size profit divided by 10, minus $0.90 for every trade. The drawdown is close to a tenth.
4. Multiply by the listed size (for example 3 MES) to get the dollars on the page.

## How to trade it

Keep the script and its alerts on the full-size chart. Place the orders on the micro, at the size the row
lists.

## What was dropped

- The win-rate box and the scale-goal picker.
- The rules for profit above drawdown, profit that grows from 7 to 365 days, the best five weeks, the worst
  week, and the 130 to 600 trades a year pace.
- The steady and big tracks and the risk bands. The library keeps one row per strategy, contract and chart:
  a passing row beats a failing one, then the higher profit / drawdown wins.
- The search of the contract count on a full-size chart.
- The old drawdown rule ($2,500, then a share of profit).

## What did not change

- Values only. The search changes input values and never rewrites a script. A script keeps its own exit.
- The stages run short first: 7, 30, 90, then 365 days.
- A run with more than 900 trades is never filed; the trade cut still brings it under.
- The script you receive is the script for the full-size chart. Its code is not changed. Comment lines
  at its top say which chart to run it on, how many micros to place, and what the Strategy Tester shows.
- Results filed before today are not rewritten. The page shows them re-priced to the micro from their totals
  and marks them "Re-priced from the full-size result".

## Not done yet

The desk's own traders (the live strategies and their orders) still send **full-size** orders, with the
$700 stop limit they had. Moving them to micros is a follow-up.
