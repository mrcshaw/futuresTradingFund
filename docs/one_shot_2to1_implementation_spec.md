# Implementation spec: the one-shot 2-to-1 desk

Companion to `docs/one_shot_2to1_plan_2026-12-17.md`. The plan says what and why; this file says exactly what each
change does, the names every part shares, how it is judged done, and which tests prove it. Written 18 December 2026
on branch `one-shot-2to1` from the code map of the same day (the maps, with file:line anchors and the current code
of every change point, are in the coordinator's scratchpad `maps/` folder: acceptance, search, quarantine, creation,
runtime, library_ui, engine_tests, round). Where this spec and a map disagree, this spec wins; where this spec and the
plan disagree, this spec wins (it is later and holds the owner's 18 December decisions).

## 0. Rules for every change

- Every researcher keeps running at all times. No change holds, pauses or starves an existing study; new work joins
  the queue. Nothing is deleted.
- Scripts are Pine version 5. The desk changes values, never a script's logic. New scripts come from the template.
- No research reader sees a bar older than `RESEARCH_DAYS` (365) except the owner-run full-data test.
- No stop above $1,000 on one full-size contract ($100 on a micro), anywhere, ever.
- Every change ships with tests under `tests/`, plain `unittest`, run with
  `C:/develop/Python_practice/futuresTradingFund/.venv-speech/Scripts/python -m unittest tests.<module>` from the
  worktree with `PYTHONPATH=.` and `HOME`/`USERPROFILE` pointed at a fresh temp folder, `FUTURES_MAIL_OFF=1`,
  `FUTURES_OLLAMA_URL=http://127.0.0.1:9`, `FUTURES_PINETS_SERVER=0`. PineTS is reachable in the worktree through the
  `.tools` junction to the main checkout (already in place).
- Nothing is committed to main or pushed without the owner's word. Work is committed on `one-shot-2to1`.
- File ownership (two writers never touch the same file):
  - **acceptance**: `objective.py`, `book.py`, `acceptance_guard.py`, `backtrader_engine.py` (the measured row),
    `tv_broker.tv_metrics` is read-only for it; one surgical edit each in `learn.py` (the row copy near 3750-3800 and
    the filing entry near 7221-7256) and `library.py` (`_passed_entry`) to carry the new row fields.
  - **search**: `research_rules.py`, `risk_style.py`, `strategy.py`, `learn.py` (the exit sweep, the clamps, the
    steppers, the input bounds; stay out of the two acceptance regions above and out of the instrument-order code).
  - **quarantine**: `research_bars.py`, the exempt callers (`live_trading.py`, `tv_checks.py`, `chart_view.py`,
    `pinets_engine._lead_for`), new `full_data_test.py`, `library.py` only for `record_profitable`/the move to the
    shelf if needed (coordinate: one small function), `workflow_design.py` is NOT yours (UI registers the knob).
  - **creation**: `creation_focus.py`, `creation_template.py`, `strategy_team.py`, `opening_alert.py`,
    `delta_core.py` only where it gates the new core, `learningStrategies/` (the example file).
  - **runtime**: `tv_broker.py`, `pine_runtime.py`, `live_trading.py` only `pending()` consumers if needed.
  - **round**: `roster.py`, new `instrument_round.py`, new `library_week.py`, `notifications.py`, `delta_core.py`
    only `next_target`, `learn.py` only the instrument-order code (`research_instruments`, `_spare_charts`,
    `uncovered_first` call sites).
  - **ui**: `static/index.html`, `static/app.js`, `static/styles.css`, `static/workflow.js`, `server.py`,
    `workflow_design.py`, tests that pin `?v=` numbers.
  - **engine suite**: `tests/test_engine_golden.py`, `tests/tv_cases/**`, `tests/make_engine_golden.py`.
  Every agent may add its own test files under `tests/` named for its area.

## 1. Shared names

### 1.1 Window inputs (new scripts from the template; older scripts have none)

| Input | Meaning |
|---|---|
| `w1_start = input.int(930, "Window 1 start (HHMM, New York)", minval=0, maxval=2359, step=5)` | window 1 opens |
| `w1_minutes = input.int(60, "Window 1 length (minutes)", minval=5, maxval=720, step=15)` | window 1 length; no fixed cap in the plan, the input's maxval is the practical one |
| `w2_start = input.int(1800, "Window 2 start (HHMM, New York)", minval=0, maxval=2359, step=5)` | window 2 opens |
| `w2_minutes = input.int(360, "Window 2 length (minutes, 0 = no window 2)", minval=0, maxval=900, step=15)` | window 2 length; 0 switches it off |
| `flat_at = input.int(1600, "Flat by (HHMM): a day trade is closed by this time", minval=1600, maxval=1655, step=5)` | the day's close, 16:00 to 16:55 |
| `stop_dollars = input.int(500, "Stop ($), window 1", minval=10, maxval=1000, step=10)` | window 1 stop |
| `w2_stop_dollars = input.int(500, "Stop ($), window 2", minval=10, maxval=1000, step=10)` | window 2 stop |
| `target_mult = input.float(2.0, "Target multiple (target = this many times the stop)", minval=2.0, maxval=3.0, step=0.5)` | the bracket |

A time written as HHMM is one integer input (930, 1800, 1655), never an hour/minute pair, so the search can move it
as one key. Entry ids: `W1`, `W1R` (the retry), `W2`, `W2R`. Exit ids: `XW1`, `XW1R`, `XW2`, `XW2R`.
`var string why_no_trade = ""` is declared by the template; the developer's fill may assign it.

### 1.2 Acceptance keys (`book.ACCEPTANCE_DEFAULTS`, the library page form, `objective.acceptance_misses`)

New or changed defaults: `win_rate 43.0` with `use_win_rate True`; `min_trades 150`; `use_profit False`;
`use_factor False`; `bracket 2.0` with `use_bracket True`; `stop_cap 1000.0` with `use_stop_cap True`;
`realised 1.7` with `use_realised True`; `use_shape True` (the caps `WINDOWS_MAX = 2`, `PER_WINDOW_MAX = 2`,
`PER_DAY_MAX = 3` are constants in `objective.py`, not boxes). Everything else keeps today's value.

Miss keys returned by `acceptance_misses`: existing ones, plus `bracket` (target under `bracket` times the stop),
`stop_cap` (the stop above `stop_cap` full-size, a tenth on a micro), `realised` (`profit_ratio` under `realised`),
`windows` (more than `WINDOWS_MAX` windows declared, or an entry outside the declared windows), `per_window`
(more than `PER_WINDOW_MAX` entries in one window on one trading day), `per_day` (more than `PER_DAY_MAX` entries on
one trading day), `retry` (a second entry in a window on a day after the window's first trade won), `holes` (a
day-session hole inside the window tested).

### 1.3 Row fields (computed in `backtrader_engine.execute_script` while the trade list is in hand)

`measured["shape"]`:

```
{"windows": [[570, 1020], [1080, 2010]],   # minutes of the New York day; declared from params when the script has
                                           # w1_start/w1_minutes/w2_*, else the two halves of the trading day:
                                           # day 09:30 to 17:00 and night 18:00 to 09:30 next morning
 "declared": false,                        # true when the windows came from the inputs
 "max_per_day": 2, "max_per_window": 2,    # the most entries on one trading day / in one window on one day
 "retries_after_win": 0,                   # second entries in a window on a day whose first trade of that window won
 "outside_window": 0,                      # entries outside every window
 "days": 248}                              # trading days with at least one entry
```

A trading day is the New York calendar date for entries from 09:30 to midnight; an entry between midnight and 09:30
belongs to the previous calendar date (its evening). A declared window instance belongs to the calendar date on which
it opened (the date that holds its start minute), so a window that straddles 09:30 is one window: the per-window and
retry rules key on (window open date, window); the template resets each window's counters on the window's first bar.
A fill stamped at a window's end minute is inside the window (a market order signalled on the last in-window bar fills
on the next bar), so the fill range is [start, end + bar width). `measured["holes"]` is the number of day sessions missing
inside the tested window (`research_bars.day_session_holes`). `profit_ratio` (average win over average loss) already
exists on the row and is the realised ratio. The bracket comes from the run's `params` through
`research_rules.reward_pair`, extended to read `target_mult` (target = mult x stop) when a script has it.

### 1.4 Modules and routes

| Module | Exposes |
|---|---|
| `research_bars` | `RESEARCH_DAYS = 365`; `research_series(...)` cut to the last RESEARCH_DAYS days back from the newest bar it holds; `full_series(...)` uncut; `quarantine_cut(root, timeframe)` the epoch; `full_periods(root, timeframe)` the three periods as `[(name, start_epoch, end_epoch)]`: "two years before" (cut-730d to cut-365d), "the year before" (cut-365d to cut) ... see 3; `day_session_holes(bars, root)` |
| `full_data_test` | `router` (FastAPI `APIRouter`): `POST /api/library/full-test` body `{"ids": [...]}` starts a background run; `GET /api/library/full-test` returns progress and the last results; `run(ids)` the function |
| `instrument_round` | `next_root(timeframe)`, `touch(root)`, `router`: `GET /api/instruments` |
| `library_week` | `remeasure_all()`, `supervise(board)`, `router`: `POST /api/library/remeasure`, `GET /api/library/year-now` |
| `volume_clock` | exists; `table()`, `hours(root)`, `text(root)`, `supervise(board)`; the UI adds `GET /api/volume-clock` in `server.py` |

`server.py` (UI agent only) includes every `router` above through one tolerant loop (import the module, include
`router` when present, post a board line when an import fails) and starts `volume_clock.supervise(board)` and
`library_week.supervise(board)` beside `yahoo_bars.supervise(board)`.

## 2. The runtime's broker takes stop and limit entries (runtime agent)

`tv_broker.Broker` gains waiting entries: `entry(id, side, qty, stop=None, limit=None)` with a price places a
waiting order (replacing a waiting order of the same id); `cancel(id)` and `cancel_all()` drop them; `pending()`
gains `"waiting": [{id, side, qty, stop, limit}]`. Each bar, before the open trade's exits are walked, the waiting
orders are checked along `bar_path(bar)` (open, nearer extreme, other extreme, close): the first order reached fills
(a stop at `max(open, stop)` for a buy / `min(open, stop)` for a sell plus slippage in the entry's direction; a limit
at `min(open, limit)` / `max(open, limit)` with no slippage), later orders stay waiting for the next bar; a stop or
limit the market is already past when the order is placed fills at the next bar's open. On the fill bar, only the
rest of the path can reach the trade's own exits: a stop entry's target by the move that filled it, its stop only by
the adverse extreme when the profit extreme came first or else by the close; a limit entry the mirror; a fill at the
open keeps the whole bar. That is PineTS desk patch "exit on the entry bar" (`pinets_run.mjs` 132-158) and the two
entry patches, mirrored. `Runtime.st_entry` stops raising and passes stop/limit through; `_entry_is_shut` is judged on
the bar's start. The crossed-at-the-close exit rule is out of scope (a separate commit later).

Settled by the 18 December review: entry prices are rounded in the order's direction, never across the level (a buy
stop and a sell limit up to the next tick, a sell stop and a buy limit down), and `round_tick` snaps so an on-tick
price on a 0.1 or 0.01 tick is exact. When an open trade's exit and a waiting opposite entry are both reached on one
bar, both engines fill the waiting entry first and then walk the open trade's exits (PineTS and the runtime agree;
TradingView would take the nearer level first; no owner script reaches it, because the evening scripts cancel the
other side on the fill bar). The live trader does not trade a script whose pending orders hold a waiting stop or limit
entry: it posts once that the broker cannot rest the order yet and takes no action.

**Tests** (`tests/test_pine_runtime.py`, a new class): the mirror of every CostTests stop/limit case in
`tests/test_tv_match.py` with the same bars and expected prices; two waiting orders on one bar, the first on the path
fills; cancel drops a waiting order; an exit placed before the fill applies from the fill bar; and the engine suite's
evening case (section 9) flips from skipped to asserted.

## 3. The quarantine and the full-data test (quarantine agent)

`research_series` returns bars no older than `newest_bar - RESEARCH_DAYS * 86400` (from the newest bar the series
holds, so a stalled feed still gives a full year). `full_series` is today's uncut result; only these call it:
`live_trading._downloaded`, `tv_checks.check_export`, `chart_view._research_history`, `full_data_test`. Every other
caller keeps calling `research_series` and is cut (that includes the blends' reruns at a row's `tested_through`,
accepted by the owner's "all researchers take the cut"). `pinets_engine._lead_for` keeps calling `research_series`,
so a higher-timeframe lead older than the cut is simply absent. A test injects a series with bars 400 days old and
proves `research_series` drops them and `full_series` keeps them, and a second test walks every `research_series`
caller named in the quarantine map to assert none imports `full_series` except the four above (an import-graph check).

`full_periods`: with `cut = newest - 365d`: ("the year before", cut - 365d, cut), ("two years before", cut - 730d,
cut - 365d), ("the older years", series start, cut - 730d). The actual dates are stored on the row.

`full_data_test.run(ids)`: for each id on the untested list, open the exact filed script
(`library.library_script(id, contract)`), slice `full_series(root, timeframe)` to each period, run
`backtrader_engine.execute_script(..., full=True)` cold from the period's first bar (no warm-up), store on the
untested row `periods: {name: {from, to, trades, win_rate, net_profit, max_drawdown, profit_ratio, days, shape, holes,
passed, misses}}` judged with `acceptance_misses` on the engine row plus the row's own `params`, `instrument`,
`contract` and `timeframe`, so the bracket rule applies (no pro-rating; the older-years period is held to the year's trade count, which
is the conservative side), and when every period passes, move the row to the shelf with `full_dataset: True`,
`window: "full dataset"`, keeping the filing year's figures as the headline and the periods beside them. It runs on
engine slot 3's pool worker like `recheck_recent`, one row at a time, behind a lock; 2-minute rows are skipped with a
reason. Progress and the last results are kept in `researchNotes/full_data_test.json`.

## 4. The pass (acceptance agent)

Section 1.2 and 1.3 are the contract. `acceptance_misses` reads `row["shape"]`, `row["holes"]`, `row["profit_ratio"]`,
`row["params"]` (through `reward_pair`/`target_mult`) and `row["stop_dollars"]`; a row without `shape` (older rows,
hand-made rows in tests) misses none of the shape rules. `acceptance_summary`/`MISS_NAMES`, `acceptance_reason`,
`_stage_lines`, `_words` in the guard, `save_strategy_acceptance`, the pydantic `StrategyAcceptance` model in
`server.py` (tell the UI agent the field names; do not edit `server.py` yourself) all learn the new keys.
`stage_bars` passes the new boxes through unchanged (no pro-rating). The new row fields travel: `learn.py` row copy
(3750-3800), the filing entry (7221-7256), `library._passed_entry`, `proving._METRICS` if it lists metrics.
`research_rank` is unchanged. Update `docs/research_process.md` section 5 to the new defaults in one short paragraph.

**Tests**: one per miss with hand-made rows and trade lists (the shape computation gets its own tests on synthetic
trade lists: day/evening split at midnight, the retry-after-win case, declared vs inferred windows), the defaults,
the guard's words, `tests/test_acceptance_stages.py` updated for the new form names (coordinate the names with the
UI agent through this spec: form inputs are named exactly as the keys).

## 5. The exit ladder of pairs, the $1,000 cap, the window moves (search agent)

- `risk_style.STOP_CAP = 1000`; `WIDE_STOP_CAPS` empty (crude too; the owner's cap is absolute); `stop_cap(root)`
  never above 1000 full-size (100 micro). `strategy.lift_stop_maxval` becomes `fit_stop_maxval`: a stop maxval above
  the cap is lowered to it, a missing or lower one raised to it. `merge_risk` clamps at the cap.
- `research_rules.STOP_LADDER = (100, 250, 500, 750, 1000)`; `TARGET_MULTIPLES = (2.0, 2.5, 3.0)`;
  `PAIR_LADDER = [(stop, mult) ...]` in pair order (100@2.0, 100@2.5, 100@3.0, 250@2.0, ...); micro a tenth of the
  stops. `reward_pair` reads `target_mult` scripts too. A pair whose target would exceed the session reach
  (`target_cap`) is skipped.
- `learn._next_sweep`/`_raise_stop_hundred`/`_raise_target_hundred`/`_exit_phase_plan`/`_exit_phase_reason`: walk
  `PAIR_LADDER`, setting the stop and the target together (target dollars = mult x stop for `tp_dollars` scripts,
  `target_mult` for template scripts); the opening run keeps the script's own pair when its stop is at or under the
  cap and its target at least 2.0 times the stop, otherwise it starts at the first pair; every later move of a stop or
  target by `_step_one`/`_probe_steps`/`_lower_exit`/`_raise_exit` keeps the pair (moving a stop moves its target;
  a target may only move to the next multiple).
- `_is_stop_name`/`_is_target_name`/`_exit_kind`: a name is a stop or target only when `reward_pair` names it or it is
  in the exact tuples; `ev_stop_pct`, `ev_stop_ceiling`, `ev_target_mult`, `w2_stop_dollars` are handled explicitly:
  `w2_stop_dollars` is a second stop with the same cap and walks the same ladder; `ev_stop_ceiling` is capped at
  1000 and not walked.
- Clock inputs: a name in (`w1_start`, `w2_start`, `flat_at`) or ending in `_hhmm` is an HHMM clock; the stepper
  moves it in 5-minute steps (convert to minutes, step, convert back) and `_clamp` keeps it inside the instrument's
  busiest hours (`volume_clock.hours(root)`; the whole window start must sit inside a span; when the clock is
  unmeasured the start stays where the script put it) and `flat_at` inside 1600..1655. `w1_minutes`/`w2_minutes`
  move in 15-minute steps between the input's minval and maxval. The `_clamp` rule that caps any name containing
  "minute" at 59 is removed (it is a latent bug for `exit_minutes`/`wait_minutes` too); hour inputs keep 0..23 and
  minute-of-hour inputs (`*_mn`) 0..59.
- `_start_on_the_ladder`/`opening_stop_value`: see the opening-run rule above.

**Tests**: the pair ladder and its order; the cap on every path (`fit_stop_maxval`, `merge_risk`, `stop_cap`); the
opening-run rule; a window start never leaves the clock's hours; the HHMM stepper; `flat_at` bounds; the 59-cap
removal; the existing `tests/test_research_rules.py` and `tests/test_learning*.py` updated where they assumed the old
ladders.

## 6. The creation team (creation agent)

- `creation_focus`: `FOCUS = "one or two trading windows"`, `LABEL`, `CORE_TEXT` (two windows a day where the
  instrument is busy, one entry and one retry after a stop in each, a 2-to-1 bracket, never above $1,000, flat by
  `flat_at`), `CORE_NAMES` = the inputs of section 1.1, `GOAL_WIN = 43.0`, `GOAL_RATIO = 2.0`, `has_core` = the
  window names present; `EXAMPLE_FILE = "Final NQ Open + Evening Pull 2 to 1 Combined.txt"` copied from
  `strategy_picks/NQ/Final NQ Open + Evening Pull 2 to 1 Combined 5m.pine` into `learningStrategies/` (so the chart
  engines study it too; the Broad market combined script is already there); `library_examples` shows the owner's
  example at up to 9,000 characters. FAMILIES: the nine opening families as signals usable in any window, plus the
  evening pull to the day's high or low, the settlement hour on crude and natural gas (13:35 to 14:35), and the index
  close (15:05 to flat_at). A new `CHANCE_RESULTS` tuple the prompt lists so no developer writes them again, each with
  its measured win rate: carrying the day's direction into the evening (45 to 54% same way, no edge); continuing the
  16:00 to 17:00 move at 18:05 at 2-to-1 (30 to 39% reach the target, chance 33%); rejection at the day's extremes in
  the evening (chance); wick fills (chance); the evening opening range and the evening first-candle colour (chance or
  worse); gap fill and VWAP cross at the open (49 to 56%); premarket buyer-level longs (28 to 32% won, lost every
  year); "sell after a no-trade opening candle" at the premarket ceiling (8 of 37 and 16 of 45 won); the first
  5-minute candle's ROC direction alone (53%); delta spike size on gold 2m/5m (no continuation); 24 chart patterns
  (49 to 55% of even brackets).
- `creation_template`: the ENTRIES block becomes the two-window skeleton with the inputs of 1.1 and this logic: a
  New York clock from `time`; `in_w1`/`in_w2` from the HHMM inputs and lengths (a window may cross midnight);
  `W1` on `long_signal`/`short_signal` while `in_w1`, no trade open, no entry yet in window 1 today; `W1R` once, only
  after `W1` closed at a loss in the same window; `W2`/`W2R` the same in window 2 with `w2_stop_dollars`; every exit a
  dollar bracket: stop = the window's stop, target = `target_mult` x stop, placed with `strategy.exit`; no two trades
  open at once; `strategy.close_all` at `flat_at` and at 17:00 for any trade, on the trading-day split bar for any trade
  still open, and for a window-2 trade when window 1 opens; each window's own counters and loss flag reset on that
  window's first bar (a window that straddles 09:30 is one window) and only the day count on the trading-day split (as
  in 1.3); on a day-session market (live and feeder cattle) the flat time is the session end and `flat_at`'s bounds are
  13:10 to 14:05; a label at a window's end
  when it took no trade: "No trade in window 1: " + (`why_no_trade` if set, else "no signal"). The template still
  compiles on `pine_runtime.compile_pine` (its probe found every needed construct supported) and on PineTS. The
  developers' fill stays `long_signal`/`short_signal` (plus optional `why_no_trade := ...`). Rule 5 of the prompt
  becomes the window rule. `fill_prompt` adds `volume_clock.text(root)` so the developer picks windows from the clock.
- `strategy_team.add_daily_close`: a script with `flat_at` is flattened at `flat_at` and from 17:00 to 18:00 instead
  of the fixed 16:00 (the owner's 18 December decision supersedes the 12 November flat-from-16:00 for window
  scripts; other scripts keep 16:00). `prepare_backtest` uses `strategy.fit_stop_maxval` (section 5; call the new
  name, the search agent provides it; until then keep a local clamp to 1000). `pine_problems` accepts
  `w2_stop_dollars` as a stop. The checker gate uses `creation_focus.has_core`. `delta_core.has_core` gates in
  `learn.py` 1392/1401/3094/5958 are left to the round agent's instrument work except that nothing may refuse a
  window script.
- `opening_alert`: `WIN_ALERT` stays 70; the goal email fires on `GOAL_WIN 43` with the bracket at 2.0 and the shape
  misses empty (read `row["shape"]`).

**Tests**: a template filled with a trivial signal compiles on both engines; on synthetic bars it takes at most two
entries per window and three a day, never retries after a win, closes at `flat_at`, and labels an empty window;
`has_core` on the skeleton; `fill_problems` still refuses strategy.* calls; the prompt contains the clock sentence
and the chance list; `add_daily_close` with and without `flat_at`.

## 7. The round and the weekly re-measure (round agent)

- `roster.ENGINE_ROOTS` gains `NG`, `LE`, `GF` back (every chartData root is in the round; the engine table grows by
  nine chart engines; `engine_workers` sizes its pool from cores, unchanged).
- `instrument_round.next_root(timeframe)`: among `learn.research_instruments()`, prefer roots with no passing
  strategy (no shelf row and no untested row passing `library_ready` on that root), then the longest since
  `touch(root)` (a stamp written when a study or draft for the root starts, kept in
  `researchNotes/instrument_round.json`, seeded from the proving ledger's `updated`); ties alphabetical; `GC` first on
  an empty stamp file. `strategy_team.handoff` and the engine-4 spare-chart path use it instead of
  `delta_core.next_target` (the every-other-turn trending pick is dropped; the trend researcher runs on its own);
  the chart engines' per-chart queues are unchanged (they already serve every root).
- `library_week.remeasure_all()`: every shelf and untested row, exact values (`library.library_script`), on the newest
  `RESEARCH_DAYS` through `research_series` (already cut) with `execute_script` on the year (sessions None), stored in
  `researchNotes/library_year_now.json` as `{id|contract: {checked_at, trades, win_rate, net_profit, max_drawdown,
  profit_ratio, passed, misses}}`, judged with the row's own `params`; `under_bar` = `acceptance_misses(row_now)` not
  empty. It runs weekly on Saturday
  from `supervise(board)` on engine slot 3's queue after the day's recent check, one row at a time, and on demand from
  `POST /api/library/remeasure`. A row is re-opened only when it fell: its filed figures pass today's bar and its newest-year figures do not (a row filed
  under an older bar is marked under the bar and left where it is); at most `library_week.REOPEN_WEEKLY_CAP` (5) rows per
  run, the oldest filed first. Such a row is copied to `learningStrategies/` as `reopened_<slug>.txt` with a note file naming `reopened_from` (the old id) and put first
  in the learning queue, so the chart engines search its inputs (values only) on the newest year; when that search
  files a passing row, `library.record_untested` keeps the old row and files the new one beside it (the shelf key gets
  the `reopened_from` id), and `notifications.check_library` emails both ids in one message ("re-searched: old values
  under the bar, new values filed"). `GET /api/instruments` returns, per root in `ENGINE_ROOTS`: `has_passing`,
  `best_id`, `best_win_rate`, `best_trades`, `last_remeasured`, `under_bar_now`, `last_touched`, `waiting_days`.
- `_with_recent` attaches `year_now` beside `recent` for the page.

**Tests**: `next_root` ordering with a fake library and stamps (gold first, then no-pass before pass, then waited
longest); `remeasure_all` on one row with a fake engine; the reopen copy and the keep-both filing; the instruments
route payload shape.

## 8. The library page (UI agent)

- The acceptance form: inputs named exactly as the keys in 1.2 (`bracket`, `use_bracket`, `stop_cap`,
  `use_stop_cap`, `realised`, `use_realised`, `use_shape`); `ACCEPTANCE_NUMBERS`/`ACCEPTANCE_BOXES`, the submit
  handler, `acceptanceSaved`, the "What each test needs" table rows; the pydantic `StrategyAcceptance` in `server.py`
  gains the same fields. `tests/test_acceptance_stages.py` pins are updated.
- Library and Not tested tables: new columns "Shape" (passes / the first miss in words), "Windows" (from
  `row.shape.windows` as HH:MM-HH:MM), "Year now" (from `year_now`: win %, net), and on the Not tested table the
  per-period columns ("Year before", "Two years before", "Older years": win % and net, blank until run); the button
  "Test on the full data set" above the Not tested table posts the visible rows' ids to `POST /api/library/full-test`
  and shows progress from `GET /api/library/full-test`. Both tables adopt the owner's rule: default sort win rate
  desc, then trades desc, time last; sortable by every heading with the shared `sortBy`/`markSorted` helpers; the
  `<th>`/`<td>` counts pinned in `tests/test_micro_pages.py` are updated.
- New tables on the library page: "When each instrument is busy" from `GET /api/volume-clock`, and "Instruments" from
  `GET /api/instruments`, both sortable.
- `server.py`: `GET /api/volume-clock` returning `volume_clock.table()`; the tolerant router loop of 1.4;
  `volume_clock.supervise(board)` and `library_week.supervise(board)` at startup beside `yahoo_bars.supervise`.
- `workflow_design.py`: a knob for `research_bars.RESEARCH_DAYS` ("Days of bars research may see", node `bars`,
  low 90, high 365) and one for `risk_style.STOP_CAP` ("The stop cap, $", low 100, high 1000).
- Bump `app.js?v=`, `styles.css?v=` and fix the tests that pin them (`test_acceptance_gaps.py:141`,
  `test_engine_progress.py:357,369`).

**Tests**: the routes with FastAPI's TestClient (patch the backends), the pinned counts, the knob rows.

## 9. The engine suite (engine-suite agent)

- `tests/tv_cases/engine_golden/nq_5m_2026-08-11_to_2026-10-30.json`: NQ 5-minute bars for the 58 Globex sessions from
  2026-08-11 18:00 to 2026-10-30 17:00 New York, as `[epoch, o, h, l, c, v]` rows, made by
  `tests/make_engine_golden.py` from the MAIN checkout's `research_bars.full_series("NQ", "5m")` (run it with
  `PYTHONPATH=C:/develop/Python_practice/futuresTradingFund`, the main checkout's own HOME, and `python -P`); the
  window has no Yahoo-filled bars and no hole.
- Cases: the five scripts of `tests/tv_cases/tradingview_lists` (the Final = `strategy_picks/NQ/Final NQ Open
  ROC+Band Re-entry Any Chart bar-close guard 5m.pine`; the 2-to-1 evening = `strategy_picks/NQ/NQ Evening Pull to
  the Day High-Low 2 to 1 1m.pine` run on the 5m bars; the 1-to-1 evening = `strategy_picks/NQ/NQ Evening Pull to the
  Day High-Low 5m.pine`; the two combined scripts). For each case and each engine (PineTS through
  `pinets_engine.run_pinets`; the runtime through `pine_runtime.run_pine`) the maker stores the golden trade list
  (entry time, side, entry price, exit time, exit price, pnl) under `tests/tv_cases/engine_golden/<case>.<engine>.json`
  and the TradingView comparison counts after a 25-session cold-start margin (matched, tv_only, engine_only).
- `tests/test_engine_golden.py`: for each case, both engines reproduce their golden list exactly (prices to the tick,
  pnl to the cent); the TradingView comparison counts are at least the stored ones; a stop-entry script on the
  runtime is skipped with the message "the runtime does not take stop entries yet" while `run_pine` raises
  `PineUnsupported` for it, and asserted once it runs; the whole module skips cleanly, with a message, when PineTS is
  absent (`.tools/pinets/node_modules` missing); the fixture checks and the runtime goldens are pure Python and run
  everywhere. Keep the run under two minutes; mark the runtime half with `FUTURES_FAST_TESTS=1` to skip.
- Repair `tests/test_pine_runtime.py` `TradingViewExportTests` to skip with a message when its CSV is missing instead
  of erroring.

## 10. Order and verification

All agents run at once on disjoint files. When they are done the coordinator: wires `server.py` includes if the UI
agent could not; runs the whole suite (`-m unittest discover -s tests -t .`) and compares with the baseline
(`baseline_tests.txt`: 17 failures, 5 errors, all pre-existing); regenerates the engine goldens for the runtime after
the broker lands; runs the three NQ scripts on both engines over the fixture window and on the last 365 days;
reviews every area's diff adversarially; commits per area on `one-shot-2to1`.
