This file is futuresfund/researchNotes/how_to_research.md.

What a strategy must make (owner, 2026-11-12; rewritten 2026-12-19)

- Every number is in the dollars of the chart the script runs on, the way the TradingView Strategy Tester shows it. The owner converts a strategy to the micro himself.
- **The figures live in one place: the boxes on the strategy library page.** They are not written down here and they are not written down anywhere else. The owner types them on that page, `book.strategy_acceptance` reads them, `objective.stage_bars` pro-rates them to each window, and `objective.acceptance_misses` is the single check every table, filing, email and count reads its pass or fail from. `objective.acceptance_line` and `objective.stage_bars_text` write the current figures out as a sentence whenever a researcher or a post needs to state them. The page's own "What each test needs" table shows what the 7, 30 and 90-day tests need beside the year.
- A figure typed into this file would be a second copy that drifts. This section used to carry one, and it said $120,000 a year, a profit factor above 1.6, 47 percent of the trades winning and a stop up to $5,000, while the boxes said something else entirely. If you want to know what a strategy must make, read the page or call `objective.acceptance_line()`. Nothing here overrides it.
- The search starts each new change from the run with the highest profit / drawdown, and the most profit, less the drawdown multiple saved on the library page (0 today), decides the direction of a change and the best run at the end. Since 2026-12-25 both are marked down when a run trades less often than the acceptance asks, or on fewer days: half the trades counts half. The profit / drawdown is also marked down while the profit is under the profit box: a third of the box counts a third. A change that raises the profit by dropping most of the trades is no longer an improvement. Of two runs with the same profit, prefer the higher profit factor and the lower drawdown. Start from the stop with the best profit for its drawdown and keep raising the take profit while the profit grows; a $2,000 stop with a $12,500 take profit beat a $5,000 stop with a $10,000 take profit. The take profit climbs to how far an average session moves on the chart. Do not simply push the stop and the take profit to their largest values to raise the profit; a big profit that comes with big losses is not as good. Push for consistency and a high win rate. Keep it simple.

Limit risk

- The session is 18:00 to 16:00 New York. Flat the trade when the session ends.
- Every trade has a dollar stop. On a full-size chart it starts at $500 with a $750 take profit and the search works it up, never past the stop ceiling box on the strategy library page ($1,000 on a full-size contract, $100 on a micro, as `objective.stage_bars` reports it). The take profit always stays larger than the stop (owner, 2026-11-13): never try a stop bigger than the take profit. Even with a losing percentage, larger take profits make up for the losses. The take profit is never larger than how far an average session moves on the chart, the median high-to-low of a trading day over the last year (owner, 2026-12-14: a $39,000 take profit on SI never happens in a session and leaves the trade open to the close). Trades should finish inside the session.
- The stop ceiling is a guideline for the most a trade may risk, not a stop to aim for (owner, 2026-12-23). One fixed stop is enough. Use a smaller one where the results are better with it. A stop that changes with the situation, as in the owner's NQV5, is welcome but no script needs one.
- After a win, a different kind of trade in the same window is allowed, such as a trend ride after the opening trade. The same kind of trade again is not. The kind is read from the entry's name, so give each kind of entry its own name.
- The open loss closes the trade when it reaches stop_dollars. No ATR stop.
- A created script waits in draftStrategies while engine 4 develops it on the last year of the instrument and chart it was written for. It enters createdStrategies only after one run clears the acceptance. Only then does another chart use it.
- A draft that never has a run clear the acceptance moves to unprovenStrategies. It is kept, and it is not tested again.
- After 20 attempts with no profit, the draft is scrapped to unprovenStrategies and a new one is written.

What a result must show (one acceptance check, objective.acceptance_misses)

Every rule and every figure comes from the boxes on the strategy library page, pro-rated to the window by
`objective.stage_bars`. Call `objective.acceptance_line()` to read today's, or look at that page. The rules it
checks are: the profit, the fewest trades, the win rate, the profit factor, the drawdown, the risk on one trade,
the bracket (the target against the stop), the stop ceiling, the realised ratio (the average win against the
average loss), the share of days traded, the one-shot shape, and on a year the months that made money and the
profit against the drawdown. The biggest losing trade must be no bigger than the biggest winning trade.

Every table, filing, email and count reads pass or fail from that one check. Do not restate its figures here.

Delta volume breakout first

- The golden strategy is a delta volume breakout: a volume profile over a lookback with up and down volume on every row, the point of control, the net delta at the point of control, and a breakout of that zone with the delta on the same side.
- The desk needs a delta volume breakout result that clears the acceptance on every instrument, on the 5-minute or the 15-minute chart. The golden strategy's results are the bar; they are for one full-size contract.
- Every chart studies the delta volume breakout scripts before any other script. On those scripts, an instrument that has no such result yet is tried first.
- New scripts are not limited to the delta volume breakout. The strategy developers write scripts of two to four setups that trade at different times of the day (setup_template.py, 2026-12-25), with the owner's active strategy, NQV5, as the example. Each setup has one reason to enter, its own stop where the trade is wrong, and either a target or a ride; the desk writes the orders, the risk and the flat time. They write only for instruments whose history is long enough for the older-years check (NQ, ES and gold today).

The stop and the take profit

The stop holds at the entry price for the whole trade. It never moves with the close, and it is in place from the first bar. The desk writes this line into every script before a backtest.

The take profit stays on the last close on purpose. A script that resends its exit every bar moves the target ahead of price, and that lets a winner run past the take profit input. A win larger than the take profit is not a fault. Do not lock it to the entry price.

A stop can only fill at the next price that trades. When price jumps past the stop between bars, the trade loses more than the stop. That is the market and not a broken stop, so do not repair the script for it. Profit and drawdown still count all of it.

A script whose stop, take profit, or input does not work is never refused. It keeps running, the researcher repairs it, and its charts run again on the repaired script.

Values only (owner)

The search changes input values. It does not rewrite or redesign a script, and every script keeps its own exit. A repair that only connects an input the script already declares is measured at the same settings and stays when it costs no profit.

Research the script before tuning it

- Before the first backtest, every input is moved to both ends on the last month. An input that changes no trade is left out of the search, and the researcher is told.
- The researcher reads the script when it is first opened, when settings stop moving the result, and when a stage fails. No engine waits for it: the engines keep backtesting, and the answer is used the next time a chart opens that script.
- A script that ignores its own settings is broken. Repair it before changing a setting. An exit that uses another input for its stop or target should read stop_dollars and tp_dollars.

Skip the time of day that keeps losing

- Every backtest keeps its closed trades by the half hour they entered, New York time.
- When a stage fails, find the stretch of the day, half an hour to two hours long, where the trades lost the most together. It must hold at least 4 trades and a quarter of the run's losses, from a run of at least 12 trades.
- A script that has skip-window or session inputs has those values moved; the window is measured at the same settings and stays only when it holds.

Prove in stages

- Every script is backtested on the last 7 days first, then the last 30 days, then the last 90 days, then the full 365 days. A stage counts back from the last bar, in futures sessions: 7 days is 5 sessions, 30 days is 21, 90 days is 64.
- A script does not move to the next stage until it passes the one it is on. A failed stage ends the study there. The longer backtests are not run.
- A stage passes when it meets the acceptance above for its length, at the solved size.
- The settings that pass a stage are where the next stage starts, with their stop.
- A script is filed only when the year meets every acceptance rule.
- This applies to every script the chart researchers study. Do not skip a stage because a script did well somewhere else.

Then raise profit

- Change one input at a time. Keep a step that raises the profit. Reverse a step that lowers it.
- An input that leaves the result exactly as it was (the same profit, drawdown, trade count and win rate) did nothing that way. The search does not move it that way again.
- What each input did is kept in researchNotes/input_effects, one file per script. Use it to tell which inputs matter.
- Read the description at the top of the script, the lines under "How this script works". Think about how a change affects the trade that description names, then change the value that raises the profit.
- If a week is under 2 trades, loosen the entry. A run with more than 900 trades, or a stage at a pace over 900 a year, starts the trade cut.
- Daily limits (owner, 2026-11-09): keep desk_daily_profit at least as high as desk_daily_loss, for example a $150 loss limit with a $300 profit limit. To cut trades, lower desk_max_trades_day first.
- Every script uses this style of exit.

```
stop_dollars = input.int(500, "Stop ($)", minval=50, maxval=5000)
tp_dollars = input.int(750, "Take Profit ($)", minval=50)
long_stop = strategy.position_size > 0 ? strategy.position_avg_price - stop_dollars / pv : close - stop_dollars / pv
long_limit = close + tp_dollars / pv
short_stop = strategy.position_size < 0 ? strategy.position_avg_price + stop_dollars / pv : close + stop_dollars / pv
short_limit = close - tp_dollars / pv
if strategy.position_size != 0 and not na(stop_dollars)
    if strategy.openprofit <= -stop_dollars
        strategy.close_all(comment="Open P&L > SL Risk")
```

## Monthly consistency (owner, 2026-11-12)

The year should grow month by month. A year is filed only when at least 60 percent of its months made money. When too many months lose, prefer a value that takes profit more steadily: a nearer take profit, or a trade-count or session value that spreads the trades across the month.

## Split by side (owner, 2026-11-28)

The owner asked for scripts divided into ones that take only longs and ones that take only shorts, with a switch inside the script and a mark on the chart where the side changes, and said the researchers decide it from the backtest results. The desk side switch does this (futuresfund/side_switch.py). It is a block of inputs written after the strategy() line, with a guard on every strategy.entry:

- Trade side: Both sides trades exactly as written. Longs only or Shorts only takes one side; a signal the other way only closes the open trade, the way TradingView's strategy.risk.allow_entry_in does. With the trend takes longs while the instrument's trend reads up, shorts while it reads down and both while it ranges, the trend read the way the desk reads it (the Trend blends page's indicator, timeframe and length, from closed bars, turning only after 3 closed bars).
- The chart shows the side: a Shorts only or Longs only label on the bar where the side changes, a box in the bottom-right corner with the side in use and the trend reading, and a shade by side when that input is on.
- The script's own entries, exits and values are not changed. The side is one more value of the run (desk_trade_side), like any other input.

How research decides: every backtest records what its longs and its shorts made. When the best run of a search has them going opposite ways (one side made money, the other lost it), the search tries the same settings on the winning side only, then with the trend: two attempts at most in one search. Each is ranked like any other run. The better result is kept and the worse one is dropped, so the side stays on only when it beat both sides. A side that wins a stage carries into the next stage and the year, and a filed script keeps its side: its library Copy has the switch set to it. A run with the switch takes about three times as long as one without it, because it reads the trend chart, which is why it is only tried when the sides split.

The blends use it too: the weekly blends also measure a shorts-only (or longs-only) copy of a strategy whose other side lost money over the year, and every trend blend copy is set to With the trend.
