# Switching the desk to one-or-two-trade, 2-to-1 strategies

Plan, 17 December 2026. Revised the same day for flexible trading windows, and again on the owner's notes:
43% not 45%, the last 365 days only with the older years quarantined, windows as long as the instrument needs,
the close hour to 16:55 as a choice, and the three blockers (the compiler, the data hole, the shared Ollama) dealt
with before anything else. Revised 18 December with the owner's six decisions (section 7): the search picks the
windows, no stop over $1,000, every instrument searched with gold first and never-ending re-optimization, every
researcher running at all times, a retry only after a stop. Section 0 says where the three blockers stand.

The owner's words: "finding strategies that trade once or twice with a retry plus maybe an attempt during
the evening session for a 2 to one profit ratio with at least a 45% win ratio ... focus on the market open
because of the high volume but not necessary if no opportunity can be found elsewhere." On the first draft:
"the structure sounds too rigid ... something like gold that has most of its volume at 8:20, so we need some
flexibility with respect to when it is traded." On the second: "we should only be backtesting on the last 365 days.
If that strategy meets the criteria we should file it in the not tested on full dataset library and keep the other
data quarantined to test against later."

## 0. The three blockers

**The desk's own compiler.** The desk researches a script only when its Python runtime (`pine_runtime`) compiles
it, because that runtime trades the live chart. It refused `str.format_time` and history on `time_close`
(`time_close[1]`). Both are time text: the Final writes the time of the candle it traded into its entry label
("next candle 09:40") and the combined scripts read the previous candle's close time when a trade opens. They
change no trade, but a script the gate refuses is never researched. Done 17 Dec: the runtime now has both, with
six tests, and all three scripts (the Final, the two combined) compile. The Final run on that runtime over the
last 365 days of NQ 5-minute bars takes 231 trades, 43.7% won, +$51,184 (168 opening trades, 63 re-entries);
TradingView's list has 233 trades, 44.2%, +$54,087, and PineTS +$50,279. One gap is left: the runtime's broker
takes market entries only, so the evening's stop orders (`strategy.entry(..., stop=)`) compile but would be
refused when the desk trades the script live. PineTS, the backtest engine, takes them (and its entry-bar fix is
on main). Research on the combined scripts is unblocked; live trading of the evening half on the desk's own
runtime needs stop and limit entries in the broker, the first item of Phase A.

**The data hole.** Yahoo keeps 60 days of 5-minute futures bars, and still had every missing day session on
17 Dec; the oldest, 23 October, drops out of its window around 22 December. Done 17 Dec: `yahoo_bars.py` pulls
them straight from Yahoo's chart API and keeps them in `chartData/<root>/yahoo_5m.json`; `research_bars` adds a
stored bar only where the desk has none for that slot while the market was open, source "yahoo", and a filled
hole no longer cuts the research series. Pulled for NQ, ES and GC. What is still missing: the NQ **1-minute**
archive for those eight day sessions. Yahoo keeps 1-minute bars for a week only. The desk already imports
TradingView's own 1-minute export (`tv_bars.import_bars`, on the Weekly strategies tab): an NQ 1-minute export
covering 22 October to 11 November, and a GC one for 1 to 17 November, closes the hole without buying data. The
5-minute charts, which the research runs on, are whole now. Yahoo's bars differ from TradingView's by a tick now
and then, so a trade inside a filled stretch can differ from the Strategy Tester's.

**The shared Ollama queue.** Checked 17 Dec: every sportsBet container exited two weeks ago (the scheduler was
killed, exit 137) and nothing but the desk has called Ollama since; the only model loaded is the desk's. Their
restart policy was "unless-stopped", so a Docker restart could have brought them back. Changed to "no" on all
four. The 5-minute timeouts the desk still sees are its own long replies, not sportsBet.

## 1. Where the desk stands today

The desk was built to find scripts that trade often enough, make a profit at a solved micro size, and keep
the drawdown inside a prop account. Every part of it reads one pass/fail function, `objective.acceptance_misses`,
and ranks runs by profit over drawdown. The research engines walk a script's stop up a ladder and then its
take profit, with no rule tying the two together. Beside that path run six other researchers, each with its own
table: weekly blends, trend blends, confluence checklists, winning streaks, chart patterns, and the account and
evaluation mixes.

Three things already point the way the owner wants:

- `creation_focus.py` (15 Dec) makes every new script an opening-range strategy, one trade a day, with the goal
  "take profit at least twice the stop and at least half the trades won". The Final is its worked example.
- `opening_alert.py` emails when an opening script wins 70% or reaches 2-to-1 with 50%.
- The two combined scripts (`strategy_picks/NQ/Final NQ Open + Evening Pull 2 to 1 Combined 5m.pine` and the
  Broad market version) are the shape asked for: one trade in a window, one re-entry after a stop, one attempt
  in a second window, every bracket 2-to-1.

What is missing: nothing on the desk judges a script by that shape. The acceptance box asks for $100,000 a
year, a profit factor of 1.3, 40% wins and 100 trades. The search can and does move a stop without moving the
target. Nothing counts trades a day. Nothing knows when each instrument is busy. The research engines can see all
five years of bars. Six researchers burn engine time on other goals.

## 2. The purpose, in numbers

The unit is a **trading window**: a start time and a length, in New York time, inside which a strategy may
enter. A strategy has one or two windows a trading day. Where they sit and how long they run is the strategy's
own business, set as inputs and backtested like any other input, chosen from where the instrument's volume is
(section 3). 09:30 on NQ, 08:20 or 09:30 on gold, 13:35 on crude, 18:00 for an evening attempt, the last hour of
the day, are all just windows.

A strategy passes when all of this holds on the **last 365 days**, on the desk's costs ($5.50 a side and 1
tick, fees per account on the Trades page):

| Rule | Number | Why this number |
|---|---|---|
| Windows | at most 2 a trading day, each declared as inputs: start hour, start minute, length; the search picks them | the owner: "the researchers should research this and find the most fitting while meeting the criteria" |
| Window length | the instrument's and the strategy's own, an input the search moves; no fixed cap | the owner: "this should be determined by the instrument and part of the inputs backtested" |
| Entries a window | at most 2: one entry, and one retry only after a stop; a trade that won ends the window | the owner: "only after a stop, if the trade won do not retry" |
| Entries a trading day | at most 3 across both windows; after a won day trade the next trade is the evening window | the owner: "next trade should be at the evening session after a successful day trade" |
| Stop | never more than $1,000 on one full-size contract ($100 on a micro), in any window on any instrument | the owner: "stop should be no more than 1000" |
| Bracket | target at least 2.0 times the stop, both fixed when the order is placed | 2-to-1 |
| Realised ratio | average win at least 1.7 times average loss | time exits and slippage erode a 2-to-1 bracket; the Final realises 1.6 to 1.75 |
| Win rate | at least 43% | at 2-to-1 the break-even is 33.3%; 43% is an edge of about 0.29 R a trade |
| Profit | above zero | |
| Trades | at least 150 a year from the strategy as a whole; at least 100 a year from any window judged on its own | a 43% measured on 50 trades can be 29% or 57%; on 200 trades the band is about ±7% |
| Drawdown | the account's own limit at the solved size, as now | unchanged |
| Close of day | an input, "Flat by": 16:00 as now, or up to 16:55, so the last hour can be traded or avoided | the owner: the last hour often goes against the day; test whether it helps or hurts, and let the time move |
| Flat | no position across 17:00, and an evening position closed before the next day window opens | the two windows never hold a trade at the same time |
| Data | the series must have no day-session hole in the year; a filled bar counts | one trade across the October hole booked −$18,516 |

**Only the last 365 days are tested.** The three older periods the desk has (Oct 2021 to Dec 2023, Dec 2023 to
Dec 2024, Dec 2024 to Dec 2025) are quarantined: the research engines, the creation team and their researchers
never load bars older than 365 days. A script that passes on the year is filed on the "Not tested on full data set"
list, as the desk does today. Once that list holds candidates, the owner runs the full-data test on them from
the library page, in one batch, and the older years are read then and only then. That keeps the older years as
true unseen data instead of a second tuning set, which is what happened to the Final.

Where the best scripts on the desk stand against that, so the size of the task is clear (the older-period
figures below are the last time those years will be read until the full-data test):

| | Windows | Trades a year | Won, last 365 | Profit, last 365 | The three older periods |
|---|---|---|---|---|---|
| Final, day only (NQ 5m) | 09:30 | 233 | 44% | +$50.3k | 40%, 40%, 48% won; −$18.8k, −$6.3k, +$42.6k |
| Evening pull 2-to-1 (NQ 5m) | 18:00 | about 55 | 42 to 49% | +$19.4k | profit every year, +$9.9k, +$3.8k, +$12.5k |
| Final + evening combined | 09:30 and 18:00 | 300 | 45% | +$69.6k | 40%, 40%, 48%; −$8.9k, −$2.5k, +$55.1k |

On the new bar the combined script and the Final already pass the win rate on the last year. The task is to find
more of them, on more windows and instruments, and to let the quarantined years judge them later.

## 3. The volume clock: where each instrument's windows are

Measured 17 Dec from the desk's own 5-minute bars, last 365 days, weekdays, average volume by time of day.
The share is of the whole 23-hour day's volume.

| Instrument | Busiest hour | Second | Third | Evening 18:00 to 01:00 | Day 09:30 to 16:00 |
|---|---|---|---|---|---|
| NQ | 09:30-10:30, 21.7% | 10:30-11:30, 12.9% | 15:05-16:05, 11.2% | 8.8% | 73.1% |
| ES | 09:30-10:30, 19.4% | 15:05-16:05, 16.6% | 10:30-11:30, 13.5% | 4.6% | 79.2% |
| YM | 09:30-10:30, 24.2% | 10:30-11:30, 11.7% | 15:05-16:05, 11.6% | 6.3% | 71.0% |
| M2K | 09:30-10:30, 24.3% | 10:30-11:30, 13.2% | 15:05-16:05, 9.7% | 7.8% | 72.5% |
| GC gold | 09:30-10:30, 11.9% | 08:20-09:20, 8.9% | 10:30-11:30, 8.5% | 19.8% | 41.7% |
| SI silver | 09:30-10:30, 11.7% | 08:25-09:25, 9.3% | 10:30-11:30, 8.3% | 20.7% | 43.5% |
| PL platinum | 09:30-10:30, 11.2% | 08:20-09:20, 9.8% | 10:30-11:30, 8.4% | 20.1% | 40.2% |
| HG copper | 09:30-10:30, 11.3% | 08:30-09:30, 9.8% | 10:30-11:30, 8.6% | 17.2% | 41.0% |
| CL crude | 13:35-14:35, 10.4% | 09:30-10:30, 10.3% | 10:35-11:35, 9.7% | 9.4% | 52.3% |
| NG natural gas | 08:55-09:55, 14.2% | 13:35-14:35, 13.5% | 10:30-11:30, 12.1% | 3.9% | 60.3% |
| LE, GF cattle | 09:30-10:30, 36.7% | 13:05-14:05, 20.5% | 10:30-11:30, 19.7% | none | 100% |
| MBT bitcoin | 09:30-10:30, 14.4% | 10:30-11:30, 9.6% | 11:30-12:30, 7.0% | 17.9% | 50.4% |

What it says for the plan:

- Gold's 08:20 is real but second: the 09:30 hour carries more. Both are windows worth a strategy. Gold, silver,
  platinum and copper also do a fifth of their volume in the evening, twice NQ's share, so the evening window
  matters more there than on the index futures.
- Crude's busiest hour is the 14:30 settlement, not the open. Natural gas peaks at 09:00 and again at the
  14:30 settlement.
- The index futures are the 09:30 open, then the 15:00 to 16:00 close. The close is the one busy hour the desk
  has never studied as a window, and the last hour often runs against the day. The "Flat by" input (16:00 to
  16:55) is what lets a strategy trade it or stay out, and the search measures both.
- Cattle has no evening at all.

The clock becomes a small module, `volume_clock.py`, run once a week per instrument and shown on the library
page, so researchers and developers read it instead of assuming 09:30. It reads the last 365 days only.

## 4. What to keep as it is

- The engines, the TradingView parity tests, the 7-30-90-365 proving stages, the strategy library page and its
  acceptance box, the "Not tested on full data set" list, the Trades page with the account fees, the alerts and
  live trading, the questions-to-owner path, the loss review, the "why no trade" labels.
- The rule that scripts keep their own exits and are not rewritten by the desk; the search moves values.
- Pine version 5 everywhere.
- The engine fix for stop entries filled on the entry bar and the fee fix are on main. They are live only after
  the desk restarts, which needs the owner's word. Every stored row from before 16 Dec is inflated.

## 5. The changes, in order

### Phase A. The runtime, the quarantine and the pass (2 to 3 days)

1. `pine_runtime`: stop and limit entries in the broker (`strategy.entry` with `stop=` or `limit=`), filled the
   way TradingView fills them and the way the PineTS entry-bar fix does: a stop entry fills at its price or the
   open beyond it, and on that bar only the rest of the bar's path can reach the exit. `strategy.cancel` drops a
   waiting entry. Tests against the evening script's TradingView list (77 trades) as the parity check.
2. **Quarantine.** One switch in `research_bars`, `RESEARCH_DAYS = 365`: every series the research engines, the
   creation engine, the loss review, the volume clock and the researchers' prompts receive stops 365 days back.
   The older bars stay on disk and are read by one path only: the full-data test the owner starts from the
   library page (Phase B). A test proves no research caller can get an older bar.
3. `objective.acceptance_misses` gains the shape misses: `windows` (entries outside the declared windows, or more
   than two windows), `per_window` (more than 2 entries in one window on a day), `per_day` (more than 3 entries
   on a trading day), `bracket` (target under 2.0 times the stop, read from the script's inputs the way
   `research_rules` already finds stop and target names), `realised` (average win under 1.7 times average loss),
   and `holes` (a day-session hole inside the window tested). Trade times already come back from the engine;
   windows are read from the script's inputs (Phase C names them).
4. `book.ACCEPTANCE_DEFAULTS` gets the new profile: win rate 43 on, bracket 2.0 on, window caps on, profit
   factor box off (the win rate and bracket already imply it), the $100,000 profit box off, trades 150. The
   library page shows the new boxes, and the acceptance guard keeps them editable only there, as now.
5. `research_rules`: the stop and target ladders become one ladder of pairs. The search walks the stop up to
   $1,000 and no further (the owner's cap; $100 on a micro), and the target is 2.0, 2.5 and 3.0 times it, never
   anything else. A script whose stop input allows more is given maxval 1000 at preparation. `learn._next_sweep`
   and `_raise_target_hundred` follow. The micro tenth scaling stays.
6. The search may move a window: its start by 5-minute steps and its length by 15-minute steps, inside the busiest
   three hours the volume clock gives for that instrument plus the evening, and the "Flat by" time between 16:00
   and 16:55 by 5-minute steps. A window never moves into an hour outside the clock's list, so the search cannot
   drift into a quiet hour to fit noise.
7. `opening_alert` thresholds move to the new pass.
8. Tests: `tests/test_objective.py`, `test_acceptance_stages.py`, `test_opening_alert.py`, `test_research_bars.py`
   get a case for each new miss, the pair ladder, the window moves and the quarantine.

### Phase B. The volume clock and the full-data test (1 day)

1. `volume_clock.py`: for each research instrument, the average volume by 5-minute slot over the last 365 days,
   the busiest 30-minute and 60-minute windows, the evening and day shares. Stored in researchNotes, refreshed
   weekly, shown as a table on the library page and handed to the developers in their prompt.
2. **The full-data test.** A button on the library page, "Test on the full data set", for the rows on the
   "Not tested on full data set" list. It runs each row's exact values on the three quarantined periods, writes
   the per-period win rate and profit on the row, and moves the row to the library when every period passes the
   same bar (43%, profit above zero, the shape). A row that fails stays on the list with the period it failed, so
   the owner sees how close it came. Only this path reads bars older than 365 days. It is never run by a
   researcher or an engine on its own.
3. The hole rule: a run whose year has a day-session hole in a window is marked, not filed, until the hole is
   filled (section 0 says how).

### Phase C. Point the creation team at the shape (2 days)

1. `creation_focus`: FOCUS becomes "one or two windows a day where the instrument is busy, one entry and one
   retry in each, 2-to-1"; GOAL_WIN 43; the goal text names the caps and the bracket; EXAMPLE_FILE becomes the
   combined Final + evening script; `has_core` accepts the window names below. The opening-range names
   (`or_minutes`, `or_high`, `or_low`) stay valid as one family's signal, not as the core.
2. `creation_template`: the shared entries-and-exits block gets the two-window skeleton from the combined
   script, made general: inputs `w1_start_hr`, `w1_start_mn`, `w1_minutes`, `w2_start_hr`, `w2_start_mn`,
   `w2_minutes` (window 2 off when its minutes are 0), `flat_hr`, `flat_mn` (16:00 by default, up to 16:55);
   entry ids W1, W1R, W2, W2R; a 2-to-1 bracket in each window with its own stop ceiling, never above $1,000;
   the retry rule (W1R only after W1 was stopped, never after a win or a time exit at a profit; the same in
   window 2); the "no two trades open at once" rule; the flat across 17:00; the "why no trade" label for each
   window.
   Developers fill only the signal part, as now, and choose the windows from the volume clock they are given.
3. FAMILIES: keep the nine opening families as signals that can run in any window, not only 09:30. Add the
   evening family that held every year (pull to the day's high or low), the settlement-hour family for crude and
   natural gas (13:35 to 14:35), and the close family for the index futures (15:05 to 16:55, trading the last
   hour's turn against the day or its continuation, both measured). Add a list of what the desk has already
   measured and found to be chance, so no developer writes it again: carrying the day's direction into the
   evening, continuing the 16:00 to 17:00 move, rejection at the day's extremes, wick fills, the evening opening
   range, the evening first-candle colour, gap fill, VWAP cross at the open, premarket buyer-level longs, "sell
   after a no-trade opening candle". Each with its measured win rate.
4. Engine 4 judges drafts with the new pass on the last 365 days only.
5. The loss review keeps asking "where does this entry lose" per draft, one revision each, as now, on the last
   365 days only.

### Phase D. Research on the Final's and the Broad market script's own inputs (3 to 5 days of engine time)

The desk does not rewrite either script. It searches their existing inputs on the **last 365 days only**, the
researchers never seeing the older years: opening candle size (3.5x and up), the seller/buyer level rules, the
re-entry type and its last hour, the pause after losses, the quiet-night skip, the time exit, the Broad script's
order-flow and fade rules, and now the window itself (start 09:30 to 10:30, length 30 minutes up) and "Flat by"
(16:00 to 16:55). Both scripts' day halves and the evening half are searched, each judged on its own and together.
What is already known from the last year, so it is not redone:

- No reading known at 09:35 separates winners from losers.
- Smaller brackets did not raise the win rate.
- The buyer-level long is the weakest entry. Dropping it is the first thing to measure under the new pass.
- The 10:30 strong-morning entry won 36 to 41% at 2-to-1, the second-best opening read measured.

The passing versions go on the "Not tested on full data set" list, where the full-data test (Phase B) later reads
the quarantined years. Nothing from the older years is shown to the researchers or used to choose a value. The
search runs on NQ 5m first, then NQ 1m, then MNQ for sizing. `response_surface` and `input_effects` already exist
for this; they only need the new pass.

### Phase E. Every researcher keeps running

The owner's decision: "all researchers should be running at all times." Weekly blends, trend blends, confluence,
streaks, chart patterns, the account and evaluation mixes and the chart engines all keep their schedules. The new
work joins them: the creation team writes to the new focus, the chart engines judge with the new pass, and the
shape search of Phase D runs as one more study in the research queue. Nothing is held and nothing is deleted. The
one thing that changes for all of them is the quarantine (Phase A item 2): none of them reads a bar older than
365 days.

### Phase F. Show it (1 day)

- The library page: win rate and profit on the year, the windows, the "Flat by" time, entries a day, the bracket
  ratio, the realised ratio, each window's own figures. Sortable, win rate first.
- The volume clock table.
- A "shape check" on each row: passes / which rule it misses.
- The "Not tested on full data set" list with its "Test on the full data set" button and, after it runs, the
  per-period columns.
- The TradingView check for a row: the owner's exported list against the desk's trades, as the tv_checks
  folder does now.
- Scripts handed out print in full with a link, as now.

### Phase G. Every instrument, gold first

The owner's decision: "we have a strategy already for NQ, we want all of them searched but GC is a good starting
point." So the search covers every instrument the desk has bars for, in a round that never ends (Phase H), and
the first round starts with gold. The windows inside each instrument come from the volume clock and the search,
not from this list; the list is what the desk already knows, so no researcher starts from nothing:

1. **Gold** 09:30 and 08:20: both windows; the Final's logic scaled by the first-hour range was positive in the
   last year from 08:20; never tried from 09:30 with the window as an input. Gold's evening (20% of volume) with
   the pull to the day's high or low, never tried.
2. **NQ**: the Final's and the Broad script's inputs (Phase D) and the evening pull (the trigger distance, the
   room rule, Monday to Thursday only, the stop ceiling), each with "Flat by" tried at 16:00 and at 16:55 so the
   last hour is in or out by measurement, and the time left adjustable if neither helps. Then 10:30 to 11:30, the
   second busiest hour.
3. **ES**: 09:30 on 1m won 41% last year with too many losing runs; the close, 15:05 to 16:55, never studied.
4. **Crude** 13:35 to 14:35 and **natural gas** 08:55 to 09:55 and 13:35 to 14:35: the settlement hours, never
   studied.
5. **Silver, platinum, copper**: the same two morning windows as gold and the same evening share; never studied.
6. **YM, M2K / RTY, cattle, bitcoin**: the open, and for cattle the 13:05 close hour. YM at the open and M2K
   lost before; they are searched again only because the owner wants every instrument covered, and their rows
   say so.

Not worth repeating anywhere: the list of chance results in Phase C.

### Phase H. Never finished: a strategy for each instrument, then kept current

The owner's decision: "ultimately we want continuous testing of them all until we have a strategy for each and
then ongoing optimization as market conditions change we will need to update the strategies."

1. **The round.** The creation engine and the chart engines take the instruments in turn, always starting with
   the instrument that has no passing strategy yet and has waited longest (gold first on day one). An instrument
   with a passing strategy on the Not tested list is not finished: it comes round again after the others, with a
   different family, until the owner's full-data test has moved one of its strategies into the library.
2. **Keeping them current.** Every strategy in the library and on the Not tested list is re-measured every week
   on the newest 365 days, exact values, no search (the week's bars enter, the oldest week leaves). The row
   carries its current year beside the year it was filed on. When a row falls under the bar (43%, profit above
   zero, the shape), the desk re-opens the search on that script's inputs, values only, on the newest 365 days,
   and files the new values as a new row on the Not tested list beside the old one; the owner is emailed with
   both. The old values are never overwritten and the owner chooses on TradingView, as now.
3. **What the owner sees.** The library page gets an "instruments" table: for each instrument, whether it has a
   passing strategy, which one, when it was last re-measured, and whether it is under the bar now.
4. **The limit.** Re-measuring is one run per strategy per week; it runs after the proving stages in the engine
   queue so it never starves new research. With 60 strategies and twelve instruments that is a few hours a week.

## 6. Order of work and what each step needs

| Step | Needs | Done when |
|---|---|---|
| Restart the desk so the engine fix, the fee fix, the compiler fix and the Yahoo fill are live | the owner's word (given 18 Dec) | the Trades page matches NinjaTrader; the three scripts pass the gate on the desk; the NQ 5m year has no hole |
| The NQ and GC 1-minute exports from TradingView, imported on the Weekly strategies tab | the owner | the 1-minute year has no day-session hole |
| Phase A | nothing else | stop entries run on the runtime against the evening's 77 TradingView trades; no research caller sees a bar older than 365 days; the library page shows the new boxes; the tests pass |
| Phase B | A | the clock table is on the page; the full-data test button runs on the Not tested list |
| Phase C | A, B | the first developer draft arrives with the two-window skeleton and is judged on the year |
| Phase D | A | the Final's and the Broad script's input searches have run on NQ 5m on the year, with a table of what passed and is filed |
| Phase F | A, B | the owner reads the year's results and the window figures on the library page |
| Phase G | C, D | gold's two windows have been searched under the new pass, then the round moves on |
| Phase H | B, G | every instrument is in the round; the weekly re-measure runs; the instruments table is on the page |

## 7. The owner's decisions (18 December)

1. **Windows:** the search picks them. "The researchers should research this and find the most fitting while
   meeting the criteria."
2. **Stop:** never more than $1,000 on one full-size contract. The Final's $1,000 and the evening's $800 both
   fit; nothing may go above.
3. **Instruments:** all of them, gold first, in a round that never ends, with re-optimization as the market
   changes (Phase H).
4. **Researchers:** all running at all times. Nothing is held (Phase E).
5. **Retry:** only after a stop. A trade that won ends its window; after a won day trade the next trade is the
   evening.
6. **The desk restart:** done 18 December. The 1-minute hole still waits on the TradingView exports.

## 8. Risks

- Sample size. 43% on 230 trades a year is a ±6% band. One year at 43% can still be a 37% strategy. The
  quarantined years are the answer to that, which is why no researcher may touch them.
- A movable window and a movable "Flat by" are two more things to overfit on one year. They are held inside the
  volume clock's hours and 16:00 to 16:55, and the full-data test judges them later.
- The runtime's stop entries (Phase A item 1) must match TradingView to the trade before the evening half is
  trusted live; the 77-trade list is the check.
- Yahoo's bars differ from TradingView's by a tick now and then; the filled stretch is eight day sessions of the
  year on NQ 5m, so a trade that crosses it may differ from the Strategy Tester.
