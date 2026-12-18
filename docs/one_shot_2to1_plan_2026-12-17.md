# Switching the desk to one-or-two-trade, 2-to-1 strategies

Plan, 17 December 2026, revised the same day for flexible trading windows. Nothing in this document is built yet.
It says what the desk does today, what the new purpose is in numbers, what already fits, what has to change,
in what order, and what only the owner can decide.

The owner's words: "finding strategies that trade once or twice with a retry plus maybe an attempt during
the evening session for a 2 to one profit ratio with at least a 45% win ratio ... focus on the market open
because of the high volume but not necessary if no opportunity can be found elsewhere." And on the first
draft: "the structure sounds too rigid and would only produce strategies that trade in those two times, the open
and the evening session open. This would not account for something like gold that has most of its volume at
8:20, so we need some flexibility with respect to when it is traded."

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
year, a profit factor of 1.3, 40% wins and 100 trades, judged on the last year only. The search can and does
move a stop without moving the target. Nothing counts trades a day. Nothing checks the older years before a
script is filed. Nothing knows when each instrument is busy. Six researchers burn engine time and the shared
Ollama queue on other goals.

## 2. The purpose, in numbers

The unit is a **trading window**: a start time and a length, in New York time, inside which a strategy may
enter. A strategy has one or two windows a trading day. Where they sit is the strategy's own business, chosen by
the researcher from where the instrument's volume is (section 3). 09:30 on NQ, 08:20 or 09:30 on gold, 13:35 on
crude, 18:00 for an evening attempt, are all just windows.

A strategy passes when all of this holds, on the desk's costs ($5.50 a side and 1 tick, fees per account on
the Trades page):

| Rule | Number | Why this number |
|---|---|---|
| Windows | at most 2 a trading day, each at most 2 hours long, both declared as inputs | "once or twice ... plus maybe an attempt" in a second session |
| Entries a window | at most 2: one entry, one retry after a stop | the owner's "once or twice with a retry" |
| Entries a trading day | at most 3 across both windows | one window with its retry, plus one attempt in the other |
| Bracket | target at least 2.0 times the stop, both fixed when the order is placed | 2-to-1 |
| Realised ratio | average win at least 1.7 times average loss | time exits and slippage erode a 2-to-1 bracket; the Final realises 1.6 to 1.75 |
| Win rate | at least 45% in each test period, not only the last year | at 2-to-1 the break-even is 33.3%; 45% is a real edge of about 0.35 R a trade |
| Profit | above zero in each period | a strategy that lost two of five years is not one to stick with |
| Trades | at least 150 a year from the strategy as a whole; at least 100 a year from any window judged on its own | a 45% measured on 50 trades can be 31% or 59%; on 200 trades the band is about ±7% |
| Drawdown | the account's own limit at the solved size, as now | unchanged |
| Flat | no position from 16:00 to 18:00, and any evening position closed before the next day window opens | the desk's daily close; the two windows never hold a trade at the same time |
| Hole | a trade open across the NQ data hole (23 Oct to 10 Nov 2026) is dropped, not booked | one such trade booked −$18,516 |

The periods are the four the desk already uses: Oct 2021 to Dec 2023, Dec 2023 to Dec 2024, Dec 2024 to Dec
2025, and the last 365 days. A window is judged on its own as well as with its partner, so the owner can see
which half of a strategy carries it.

Where the best scripts on the desk stand against that, so the size of the task is clear:

| | Windows | Trades a year | Won by period, oldest first | Profit by period |
|---|---|---|---|---|
| Final, day only (NQ 5m) | 09:30 | 233 | 40%, 40%, 48%, 44% | −$18.8k, −$6.3k, +$42.6k, +$50.3k |
| Evening pull 2-to-1 (NQ 5m) | 18:00 | about 55 | 42% to 49% | +$9.9k, +$3.8k, +$12.5k, +$19.4k |
| Final + evening combined | 09:30 and 18:00 | 300 | 40%, 40%, 48%, 45% | −$8.9k, −$2.5k, +$55.1k, +$69.6k |

The evening window makes money every year and sits just under 45%. The 09:30 window reaches 45% only in the
two years its values were chosen on. So the challenge is a window that holds 45% in the older years too, on
NQ or on another instrument.

## 3. The volume clock: where each instrument's windows are

Measured today from the desk's own 5-minute bars, last 365 days, weekdays, average volume by time of day.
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
  14:30 settlement. A strategy on either that only traded 09:30 would miss its instrument's own clock.
- The index futures are the 09:30 open, then the 15:00 to 16:00 close. The close is the one busy hour the desk
  has never studied as a window.
- Cattle has no evening at all.

The clock becomes a small module, `volume_clock.py`, run once a week per instrument and shown on the library
page, so researchers and developers read it instead of assuming 09:30.

## 4. What to keep as it is

- The engines, the five years of bars, the TradingView parity tests, the 7-30-90-365 proving stages, the
  strategy library page and its acceptance box, the Trades page with the account fees, the alerts and live
  trading, the questions-to-owner path, the loss review, the "why no trade" labels.
- The rule that scripts keep their own exits and are not rewritten by the desk; the search moves values.
- Pine version 5 everywhere.
- The engine fix for stop entries filled on the entry bar is now on main. It is live only after the desk
  restarts, which needs the owner's word. Every stored row from before 16 Dec is inflated.

## 5. The changes, in order

### Phase A. Teach the desk the pass (1 to 2 days)

The one function every table reads learns the new rules, so nothing else needs its own judge.

1. `objective.acceptance_misses` gains five misses: `windows` (entries outside the declared windows, or more
   than two windows), `per_window` (more than 2 entries in one window on a day), `per_day` (more than 3 entries
   on a trading day), `bracket` (target under 2.0 times the stop, read from the script's inputs the way
   `research_rules` already finds stop and target names), `realised` (average win under 1.7 times average loss),
   and `win_rate_period` (under 45% in any period that has been run). Trade times already come back from the
   engine; windows are read from the script's inputs (Phase C names them).
2. `book.ACCEPTANCE_DEFAULTS` gets the new profile: win rate 45 on, bracket 2.0 on, window caps on, profit
   factor box off (the win rate and bracket already imply it), the $100,000 profit box off, trades 150. The
   library page shows the new boxes, and the acceptance guard keeps them editable only there, as now.
3. `research_rules`: the stop and target ladders become one ladder of pairs. The search walks the stop, and the
   target is 2.0, 2.5 and 3.0 times it, never anything else. `learn._next_sweep` and `_raise_target_hundred`
   follow. The micro tenth scaling stays.
4. The search may also move a window: its start by 5-minute steps within the busiest two hours the volume clock
   gives for that instrument, and its length between 15 minutes and 2 hours. A window never moves outside the
   clock's top three hours, so the search cannot drift into a quiet hour to fit noise.
5. `opening_alert` thresholds move to the new pass: an email when a script passes all four periods.
6. Tests: `tests/test_objective.py`, `test_acceptance_stages.py`, `test_opening_alert.py` get a case for each
   new miss, plus the pair ladder and the window moves.

### Phase B. The volume clock and judging every period (1 day)

1. `volume_clock.py`: for each research instrument, the average volume by 5-minute slot over the last 365 days,
   the busiest 30-minute and 60-minute windows, the evening and day shares. Stored in researchNotes, refreshed
   weekly, shown as a table on the library page and handed to the developers in their prompt.
2. Today a script that passes the year is filed. The recheck step already exists in the workflow
   (`recheck` node). It becomes: after the year passes, run the same values on the three older periods and file
   only when every one passes. A script that fails an older period goes on the "Not tested on full data set"
   list with the period it failed and its win rate there, so the owner sees how close it came.
3. The NQ hole is handled in `research_bars`: a trade whose entry and exit straddle 23 Oct to 10 Nov 2026 is
   dropped from the result, with a count of dropped trades on the row.

### Phase C. Point the creation team at the shape (2 days)

1. `creation_focus`: FOCUS becomes "one or two windows a day where the instrument is busy, one entry and one
   retry in each, 2-to-1"; GOAL_WIN 45; the goal text names the caps and the bracket; EXAMPLE_FILE becomes the
   combined Final + evening script; `has_core` accepts the window names below. The opening-range names
   (`or_minutes`, `or_high`, `or_low`) stay valid as one family's signal, not as the core.
2. `creation_template`: the shared entries-and-exits block gets the two-window skeleton from the combined
   script, made general: inputs `w1_start_hr`, `w1_start_mn`, `w1_minutes`, `w2_start_hr`, `w2_start_mn`,
   `w2_minutes` (window 2 off when its minutes are 0); entry ids W1, W1R, W2, W2R; a 2-to-1 bracket in each
   window with its own stop ceiling; the one-retry rule; the "no two trades open at once" rule; the 16:00 to
   18:00 flat; the "why no trade" label for each window. Developers fill only the signal part, as now, and
   choose the windows from the volume clock they are given.
3. FAMILIES: keep the nine opening families as signals that can run in any window, not only 09:30. Add the
   evening family that held in every year (pull to the day's high or low), the settlement-hour family for crude
   and natural gas (the 13:35 to 14:35 window), and the close family for the index futures (15:05 to 16:05, the
   one busy hour never studied). Add a list of what the desk has already measured and found to be chance, so no
   developer writes it again: carrying the day's direction into the evening, continuing the 16:00 to 17:00 move,
   rejection at the day's extremes, wick fills, the evening opening range, the evening first-candle colour, gap
   fill, VWAP cross at the open, premarket buyer-level longs, "sell after a no-trade opening candle". Each with
   its measured win rate.
4. Engine 4 judges drafts with the new pass on the year, then the older periods, exactly as Phase B.
5. The loss review keeps asking "where does this entry lose" per draft, one revision each, as now.

### Phase D. Research on the Final's own inputs across five years (3 to 5 days of engine time)

This is the hard part and the one most likely to decide whether a 45%-every-year 09:30 window exists on NQ. The
desk does not rewrite the Final. It searches its existing inputs for values that hold in all four periods:
opening candle size (3.5x and up), the seller/buyer level rules, the re-entry type and its last hour, the pause
after losses, the quiet-night skip, the time exit, and now the window itself (start 09:30 to 10:30, length 30
minutes to 2 hours). What is already known, so it is not redone:

- No reading known at 09:35 separates winners from losers in all three recent years.
- Smaller brackets do not fix the older years.
- "Seller only" plus "last re-entry 13:00" made money in four of five calendar years. That is the best lead.
- The buyer-level long loses every year. Dropping it is the first thing to measure under the new pass.
- The 10:30 strong-morning entry won 36 to 41% at 2-to-1, the second-best opening read measured.

The search runs on NQ 5m first, then NQ 1m, then MNQ for sizing. `response_surface` and `input_effects` already
exist for this; they only need the new pass and the four-period judge.

### Phase E. Move the other researchers out of the way (half a day)

Weekly blends, trend blends, confluence, streaks, chart patterns, account mix and evaluation blends keep their
code and their tables, but get one Hold switch each on the Research workflow Design tab, default on, so engine
time and the shared Ollama queue go to Phases C and D. The tables stay readable. Nothing is deleted.

### Phase F. Show it (1 day)

- The library page: per-period win rate and profit columns, the windows, entries a day, the bracket ratio, the
  realised ratio, each window's own figures. Sortable, win rate first.
- The volume clock table.
- A "shape check" on each row: passes / which rule it misses.
- The TradingView check for a row: the owner's exported list against the desk's trades, as the tv_checks
  folder does now, extended with the per-period figures.
- Scripts handed out print in full with a link, as now.

### Phase G. Which windows to search, by instrument

In the order of the evidence the desk already has, then the volume clock:

1. NQ 09:30 (the Final's inputs, Phase D) and NQ 18:00 (the evening pull: profit every year, 42 to 49% won;
   raise the win rate through the trigger distance, the room rule, Monday to Thursday only, the stop ceiling).
2. NQ 10:30 to 11:30, the second busiest hour: the strong-morning entry and the Final's signals moved there.
3. Gold 09:30 and 08:20: both windows, the Final's logic scaled by the first-hour range was positive in the
   recent years from 08:20 and flat to negative before; never tried from 09:30 with the window as an input.
   Gold's evening (20% of volume) with the pull to the day's high or low, never tried.
4. ES 09:30 on 1m: 41% won, positive three years, too many losing runs for a large account.
5. Crude 13:35 to 14:35 and natural gas 08:55 to 09:55 and 13:35 to 14:35: the settlement hours, never studied.
6. The index close, 15:05 to 16:05, on NQ and ES: never studied as a window.
7. RTY full size at the open: small profit.

Not worth a second look: YM at the open, M2K (costs), anything in the list of chance results in Phase C.

## 6. Order of work and what each step needs

| Step | Needs | Done when |
|---|---|---|
| Restart the desk so the engine fix and the fee fix are live | the owner's word | the Trades page matches NinjaTrader and the engine passes the 12 entry-bar tests live |
| Phase A | nothing else | the library page shows the new boxes; 135 tests plus the new ones pass |
| Phase B | A | the clock table is on the page; a script that passes the year is run on the older periods before filing |
| Phase E | nothing | the other researchers are held; engine 4 and the chart engines run only the new focus |
| Phase C | A, B | the first developer draft arrives with the two-window skeleton and is judged on four periods |
| Phase D | A, B | the Final's input search has run on NQ 5m across the four periods, with a table of what held |
| Phase F | A, B | the owner reads per-period and per-window results on the library page |
| Phase G | D | gold's two windows, NQ 10:30, the settlement hours and the close have been searched under the new pass |

## 7. What only the owner can decide

1. 45% in each period, or 45% on the five years pooled with no period under 40%? The first is stricter; today
   nothing passes it. The plan assumes the first.
2. Windows chosen by the search inside the volume clock's busiest hours (the plan), or set by hand per
   instrument.
3. The stop ceiling in dollars per window and instrument. The Final uses $1,000 on NQ, the evening $800.
4. Which instruments first: NQ, then gold, then the rest of Phase G.
5. Whether the other researchers are held (Phase E) or keep running alongside.
6. Whether "a retry" means only a re-entry after a stop, or also a second entry after a target. The plan reads
   it as after a stop only.
7. The desk restart. Nothing measured before the engine fix is live can be trusted.

## 8. Risks

- Sample size. 45% on 230 trades a year is a ±6% band. Two years at 45% can still be a 40% strategy.
- The Final's two good years are the years its values were chosen on. Phase D may find that no setting holds
  45% in 2021 to 2024 on NQ. If so, the honest result is "the evening window passes, the 09:30 window does not",
  and the owner chooses between a lower bar for the day or another instrument's window.
- A movable window is one more thing to overfit. That is why it is held inside the volume clock's top hours and
  judged on four periods.
- The desk's own Pine compiler rejects `str.format_time` and history on `time_close`, both in the combined
  scripts. Either the compiler learns them or the template avoids them.
- The Ollama queue is shared with sportsBet; developer drafts already hit 5-minute timeouts.
- Fees: $5.74 a side on NQ at TOF turns a 2-to-1 $1,000/$2,000 bracket into about 1.98-to-1. Small, but the
  realised-ratio rule catches it.
