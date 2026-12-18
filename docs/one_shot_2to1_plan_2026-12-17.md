# Switching the desk to one-or-two-trade, 2-to-1 strategies

Plan, 17 December 2026. Nothing in this document is built yet. It says what the desk does today, what the
new purpose is in numbers, what already fits, what has to change, in what order, and what only the owner
can decide.

The owner's words: "finding strategies that trade once or twice with a retry plus maybe an attempt during
the evening session for a 2 to one profit ratio with at least a 45% win ratio ... focus on the market open
because of the high volume but not necessary if no opportunity can be found elsewhere."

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
  Broad market version) are the shape asked for: one opening trade, one re-entry after a stop, one evening
  attempt, every bracket 2-to-1.

What is missing: nothing on the desk judges a script by that shape. The acceptance box asks for $100,000 a
year, a profit factor of 1.3, 40% wins and 100 trades, judged on the last year only. The search can and does
move a stop without moving the target. Nothing counts trades a day. Nothing checks the older years before a
script is filed. Six researchers burn engine time and the shared Ollama queue on other goals.

## 2. The purpose, in numbers

A strategy passes when all of this holds, on the desk's costs ($5.50 a side and 1 tick, fees per account on
the Trades page):

| Rule | Number | Why this number |
|---|---|---|
| Entries a day session | at most 2: one entry, one retry after a stop | the owner's "once or twice with a retry" |
| Entries an evening | at most 1, from 18:05, none after midnight, flat by 09:25 | the evening study: entries after midnight added nothing |
| Bracket | target at least 2.0 times the stop, both fixed when the order is placed | 2-to-1 |
| Realised ratio | average win at least 1.7 times average loss | time exits and slippage erode a 2-to-1 bracket; the Final realises 1.6 to 1.75 |
| Win rate | at least 45% in each test period, not only the last year | at 2-to-1 the break-even is 33.3%; 45% is a real edge of about 0.35 R a trade |
| Profit | above zero in each period | a strategy that lost two of five years is not one to stick with |
| Trades | at least 150 a year for the day part on its own; at least 100 evenings a year for the evening part | a 45% measured on 50 trades can be 31% or 59%; on 200 trades the band is about ±7% |
| Drawdown | the account's own limit at the solved size, as now | unchanged |
| Hole | a trade open across the NQ data hole (23 Oct to 10 Nov 2026) is dropped, not booked | one such trade booked −$18,516 |

The periods are the four the desk already uses: Oct 2021 to Dec 2023, Dec 2023 to Dec 2024, Dec 2024 to Dec
2025, and the last 365 days.

Where the best scripts on the desk stand against that, so the size of the task is clear:

| | Trades a year | Won | Profit by period, oldest first |
|---|---|---|---|
| Final, day only (NQ 5m) | 233 | 40%, 40%, 48%, 44% | −$18.8k, −$6.3k, +$42.6k, +$50.3k |
| Evening pull 2-to-1 (NQ 5m) | about 55 | 42% to 49% | +$9.9k, +$3.8k, +$12.5k, +$19.4k |
| Final + evening combined | 300 | 40%, 40%, 48%, 45% | −$8.9k, −$2.5k, +$55.1k, +$69.6k |

The evening part already passes the profit rule in every period and sits just under 45%. The day part passes
only in the two years its values were chosen on. So the challenge is the day entry in the older years, and the
win rate of the evening.

## 3. What to keep as it is

- The engines, the five years of bars, the TradingView parity tests, the 7-30-90-365 proving stages, the
  strategy library page and its acceptance box, the Trades page with the account fees, the alerts and live
  trading, the questions-to-owner path, the loss review, the "why no trade" labels.
- The rule that scripts keep their own exits and are not rewritten by the desk; the search moves values.
- Pine version 5 everywhere.
- The engine fix for stop entries filled on the entry bar must be live before any of this is measured. It is
  on this branch, uncommitted. Every stored row from before 16 Dec is inflated.

## 4. The changes, in order

### Phase A. Teach the desk the pass (1 to 2 days)

The one function every table reads learns the new rules, so nothing else needs its own judge.

1. `objective.acceptance_misses` gains four misses: `per_day` (more than 2 day entries or more than 1 evening
   entry on any trading day), `bracket` (target under 2.0 times the stop, read from the script's inputs the way
   `research_rules` already finds stop and target names), `realised` (average win under 1.7 times average loss),
   and `win_rate_period` (under 45% in any period that has been run). Trade times already come back from the
   engine; the day/evening split is the New York clock, 09:30 to 16:00 and 18:00 to 00:00.
2. `book.ACCEPTANCE_DEFAULTS` gets the new profile: win rate 45 on, bracket 2.0 on, per-day caps on, profit
   factor box off (the win rate and bracket already imply it), the $100,000 profit box off, trades 150. The
   library page shows the new boxes, and the acceptance guard keeps them editable only there, as now.
3. `research_rules`: the stop and target ladders become one ladder of pairs. The search walks the stop, and the
   target is 2.0, 2.5 and 3.0 times it, never anything else. `learn._next_sweep` and `_raise_target_hundred`
   follow. The micro tenth scaling stays.
4. `opening_alert` thresholds move to the new pass: an email when a script passes all four periods.
5. Tests: `tests/test_objective.py`, `test_acceptance_stages.py`, `test_opening_alert.py` get a case for each
   new miss, plus the pair ladder.

### Phase B. Judge every period, not the last year (1 day)

Today a script that passes the year is filed. The recheck step already exists in the workflow
(`recheck` node). It becomes: after the year passes, run the same values on the three older periods and file
only when every one passes. A script that fails an older period goes on the "Not tested on full data set" list
with the period it failed and its win rate there, so the owner sees how close it came. The library table gets
one column per period: win rate and profit, sortable, win rate first.

The NQ hole is handled in `research_bars`: a trade whose entry and exit straddle 23 Oct to 10 Nov 2026 is
dropped from the result, with a count of dropped trades on the row.

### Phase C. Point the creation team at the shape (2 days)

1. `creation_focus`: FOCUS becomes "one or two opening trades and one evening attempt"; GOAL_WIN 45; the goal
   text names the per-day caps and the 2-to-1 bracket; EXAMPLE_FILE becomes the combined Final + evening script;
   `has_core` accepts the opening names (`or_minutes`, `or_high`, `or_low`, `or_last_hr`, `or_last_mn`) and,
   when the script has an evening part, the evening names (`ev_before_pct`, `ev_stop_pct`, `ev_target_mult`).
2. `creation_template`: the shared entries-and-exits block gets the day/evening skeleton from the combined
   script: entry ids Open, Again, PL, PS; the day bracket and the evening bracket both 2-to-1; the one-retry
   rule; the evening's one-trade-an-evening rule; the 16:00 to 18:00 flat; the "why no trade" labels on both
   sessions. Developers fill only the signal part, as now.
3. FAMILIES: keep the nine opening families. Add the evening family that held in every year (pull to the day's
   high or low). Add a list of what the desk has already measured and found to be chance, so no developer
   writes it again: carrying the day's direction into the evening, continuing the 16:00 to 17:00 move,
   rejection at the day's extremes, wick fills, the evening opening range, the evening first-candle colour,
   gap fill, VWAP cross at the open, premarket buyer-level longs, the "sell after a no-trade opening candle"
   rejection. Each with its measured win rate.
4. Engine 4 judges drafts with the new pass on the year, then the older periods, exactly as Phase B.
5. The loss review keeps asking "where does this entry lose" per draft, one revision each, as now.

### Phase D. Research on the Final's own inputs across five years (3 to 5 days of engine time)

This is the hard part and the one most likely to decide whether a 45%-every-year day entry exists on NQ. The
desk does not rewrite the Final. It searches its existing inputs for values that hold in all four periods:
opening candle size (3.5x and up), the seller/buyer level rules, the re-entry type and its last hour, the pause
after losses, the quiet-night skip, the time exit. What is already known, so it is not redone:

- No reading known at 09:35 separates winners from losers in all three recent years.
- Smaller brackets do not fix the older years.
- "Seller only" plus "last re-entry 13:00" made money in four of five calendar years. That is the best lead.
- The buyer-level long loses every year. Dropping it is the first thing to measure under the new pass.

The search runs on NQ 5m first, then NQ 1m, then MNQ for sizing. `response_surface` and `input_effects` already
exist for this; they only need the new pass and the four-period judge.

### Phase E. Move the other researchers out of the way (half a day)

Weekly blends, trend blends, confluence, streaks, chart patterns, account mix and evaluation blends keep their
code and their tables, but get one Hold switch each on the Research workflow Design tab, default on, so engine
time and the shared Ollama queue go to Phases C and D. The tables stay readable. Nothing is deleted.

### Phase F. Show it (1 day)

- The library page: per-period win rate and profit columns, entries a day, the bracket ratio, the realised
  ratio. Sortable, win rate first.
- A "shape check" on each row: passes / which rule it misses.
- The TradingView check for a row: the owner's exported list against the desk's trades, as the tv_checks
  folder does now, extended with the per-period figures.
- Scripts handed out print in full with a link, as now.

### Phase G. Where to look when the open does not give it

In the order of the evidence the desk already has:

1. The NQ evening pull to the day's high or low: profit every year, 42 to 49% won. Raise the win rate: the
   trigger distance, the room rule, Monday-to-Thursday only, the stop ceiling.
2. The 10:30 strong-morning entry on NQ: 36 to 41% at 2-to-1, the second-best opening read measured.
3. ES 1m open with the Final's logic: 41% won, positive three years, too many losing runs for a large account.
4. Gold from the 08:20 open: positive in the recent years, flat to negative before.
5. RTY full size at the open: small profit.

Not worth a second look: YM at the open, M2K (costs), anything in the list of chance results in Phase C.

## 5. Order of work and what each step needs

| Step | Needs | Done when |
|---|---|---|
| Commit the engine fix and the fee fix, merge, restart the desk | the owner's word | the desk's trades page matches NinjaTrader and the engine passes the 12 entry-bar tests live |
| Phase A | nothing else | the library page shows the new boxes; 135 tests plus the new ones pass |
| Phase B | A | a script that passes the year is run on the older periods before filing |
| Phase E | nothing | the other researchers are held; engine 4 and the chart engines run only the new focus |
| Phase C | A, B | the first developer draft arrives with the day/evening skeleton and is judged on four periods |
| Phase D | A, B | the Final's input search has run on NQ 5m across the four periods, with a table of what held |
| Phase F | A, B | the owner reads per-period results on the library page |
| Phase G | D | the evening and the 10:30 entry have been searched under the new pass |

## 6. What only the owner can decide

1. 45% in each period, or 45% on the five years pooled with no period under 40%? The first is stricter; today
   nothing passes it. The plan assumes the first.
2. The stop ceiling in dollars for one NQ contract. The Final uses $1,000, the evening $800. The plan keeps both.
3. Which instruments: NQ only, or NQ then ES, GC, RTY as in Phase G.
4. Whether the other researchers are held (Phase E) or keep running alongside.
5. Whether "a retry" means only a re-entry after a stop, or also a second entry after a target. The plan reads
   it as after a stop only.
6. The commit of the engine fix and the fee fix. Nothing measured before the engine fix is live can be trusted.

## 7. Risks

- Sample size. 45% on 230 trades a year is a ±6% band. Two years at 45% can still be a 40% strategy.
- The Final's two good years are the years its values were chosen on. Phase D may find that no setting holds
  45% in 2021 to 2024 on NQ. If so, the honest result is "the evening part passes, the day part does not", and
  the owner chooses between a lower bar for the day or the evening alone.
- The desk's own Pine compiler rejects `str.format_time` and history on `time_close`, both in the combined
  scripts. Either the compiler learns them or the template avoids them.
- The Ollama queue is shared with sportsBet; developer drafts already hit 5-minute timeouts.
- Fees: $5.74 a side on NQ at TOF turns a 2-to-1 $1,000/$2,000 bracket into about 1.98-to-1. Small, but the
  realised-ratio rule catches it.
