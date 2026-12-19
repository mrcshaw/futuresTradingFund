"""Build the Final + Evening + rides script from the owner's Final NQ Open + Trend Ride and the evening 2-to-1 + ride.

Same shape as build_combined.py (the Broad market one): the evening's identifiers carry an ev_ prefix, the two sides
never hold a trade together, each side's exits read the name of the open trade, and the ride options the analysis
added are on the Final too. Every edit is asserted, so a change in either source script fails the build.

  python build_final_combined.py [output path]
"""
import re
import sys
from pathlib import Path

WT = Path("C:/develop/Python_practice/futuresTradingFund/.claude/worktrees/objective-rosalind-c630cc/strategy_picks/NQ")
day_src = (WT / "Final NQ Open + Trend Ride 5m.pine").read_text(encoding="utf-8")
eve_src = (WT / "NQ Evening Pull 2 to 1 + Ride 5m.pine").read_text(encoding="utf-8")
OUT = Path(sys.argv[1]) if len(sys.argv) > 1 else WT / "Final NQ Open + Evening Pull 2 to 1 + Rides Combined 5m.pine"


def sub(text, old, new, count=1):
    n = text.count(old)
    assert n == count, (n, count, old[:110])
    return text.replace(old, new)


s = day_src
head_end = s.index('strategy("Final NQ Open + Trend Ride"')
old_header = s[:head_end]
start = old_header.index("// Built from: the owner's First Candle ROC strategy")
day_desc = old_header[start:]
# the single script's own results belong to that script; this one carries its own
day_desc = sub(day_desc, """//             Desk runtime, last 365 days of NQ 5-minute bars, one contract, $5.50 a side and 1 tick: the Final alone
//             237 trades, 43% won, +$46,998, drawdown $9,363; with the ride 299 trades, 41% won, +$60,891, drawdown
//             $13,597. The ride's 62 trades made +$13,893 (+$12,132 in the first half of the year, +$1,761 in the
//             second); the Final's own trades are unchanged; no day the Final won ended as a losing day. Riding on days
//             the Final took no trade lost $7,747 and moving the stop to the entry once in profit lost money at every
//             level, so neither is in. 17 December 2026: the Final's long won $1,984, the ride long from 10:00 made $5,024.
""", """//             "Ride after": Any won day (also after a won re-entry) or Open trade win only (a day with a re-entry
//             never rides). "Re-entry on a run-away day": what the re-entry does when the day is running away (the
//             ride's own run test) at the moment it would re-enter: Retry as usual / No retry against a run-away /
//             No retry on any run-away / Ride instead of the retry. Owner, 2026-12-18: "days that we try to ride the
//             trend should not be days we make a retry".
""")

new_header = """//@version=5
// Combined Final NQ Open + Evening Pull 2 to 1 + Rides (owner, 2026-12-18: "combine this final with the evening
// script and test it as well", after the same pairing was built for the Broad market script).
// Two strategies that never hold a trade at the same time, each with its own ride:
//   DAY      the Final's opening trade (09:35 New York), its one re-entry, and the day's trend ride after the Final
//            has won the day. Out by 15:55.
//   EVENING  the pull to the day's high or low, 2 to 1, from 18:05, no entry after midnight, and the evening's ride
//            after the pull has won. Flat by 09:25.
// "What to trade" switches either one off. With one off, the script trades exactly like the other script alone.
// The rules that look at "the open trade" or "the last trades" are kept to each side's own trades, read from the
// name of the trade's entry and not from the clock:
//   - the pause after losing trades counts only the Final's own trades (Open, Again, Middle): neither ride and no
//     evening trade adds to the losing run or ends it;
//   - the Final's dollar stop acts on its own trades and its ride; the 90-minute exit on the Final's own trades;
//   - the day's ride looks at the Final's own trades for the day's win; the evening's ride at the pull trade alone.
// The evening keeps its own stop ceiling, separate from the Final's stop ($1,000). The same number of contracts
// trades in both.
// RESULTS_HERE
// ------------------------------------------------ THE DAY (the Final) ---------------------------------------------
"""
eve_desc = """// --------------------------------------------- THE EVENING (2 to 1) -----------------------------------------------
// On Monday to Thursday evenings, price that gets close to the day session's high or low tends to go through it.
//   Day range = the high and low of the day session, 09:30 to 16:00 New York.
//   From 18:05 a buy stop sits "Trigger %" of that range under the day high and a sell stop the same distance over
//   the day low, each only when the 18:00 open left room to get there. The first one reached is the evening's trade;
//   the other is cancelled.
//   Stop: "Stop %" of the day's range from the trigger, never more than the evening stop ceiling.
//   Target: "Target multiple" times the stop (2 = two to one).
//   No entry after midnight. A trade still open at 09:25 is closed, before the day session.
//   One trade an evening. Orders are only placed and changed on finished candles. Evenings without a trade get a
//   label saying why, and every trade a label with its reason, as on the day side.
// Evening ride: once the evening pull trade has won, a second trade rides on the same way if the evening keeps
//   running: the close at least "Run" of a normal evening's range (the average 18:00-to-midnight range of the last
//   20 evenings) away from the 18:00 open and in the top (bottom) fifth of the evening's range so far, until "Ride
//   until". It rides until a candle closes back through the band middle and is flat by 09:25 like the pull. Its stop
//   risks only "Give back" percent of the pull's win, so an evening that was won stays a winning evening.
"""
s = new_header + day_desc + eve_desc + s[head_end:]
s = sub(s, 'strategy("Final NQ Open + Trend Ride",', 'strategy("Combined Final NQ Open + Evening Pull 2 to 1 + Rides",')

# ---- what to trade, and whose trade is open (declared before the dollar stop reads it)
own_block = '''// Whose trade is open is read from the trade itself (the name of its entry), not from the clock: the Final's own
// trades (Open, Again, Middle), the Final's ride, the evening's pull (PL, PS) or the evening's ride. Each side's
// exits act only on its own trades. The day and the evening never hold a trade at the same time: the evening is flat
// by 09:25 and the day trades from 09:35 to 15:55.
string open_id = strategy.opentrades > 0 ? strategy.opentrades.entry_id(strategy.opentrades - 1) : ""
bool ride_open = open_id == "Ride"
bool final_open = open_id == "Open" or open_id == "Again" or open_id == "Middle"
bool eve_trade_open = open_id == "PL" or open_id == "PS"
bool ev_ride_open = open_id == "EveRide"
'''
s = sub(s, '''// Whose trade is open: the Final's (Open, Again, Middle) or the ride's.
string open_id = strategy.opentrades > 0 ? strategy.opentrades.entry_id(strategy.opentrades - 1) : ""
bool ride_open = open_id == "Ride"
bool final_open = strategy.position_size != 0 and not ride_open

''', "")
s = sub(s, '''if not in_session
    strategy.close_all(comment="Session")

open_minutes = input.int(5,''', '''if not in_session
    strategy.close_all(comment="Session")

// ===== WHAT TO TRADE =====
use_day     = input.bool(true, "Trade the day session (the Final's open, re-entry, trend ride)", group="What to trade")
use_evening = input.bool(true, "Trade the evening (pull to the day's high or low, 2 to 1, evening ride)", group="What to trade")
''' + own_block + '''
open_minutes = input.int(5,''')

# ---- the new ride options
s = sub(s, '''give_back    = input.float(50, "Give back: the ride risks at most this % of what the Final made that day", minval=5, maxval=100, step=5, group="Trend ride")
''', '''give_back    = input.float(50, "Give back: the ride risks at most this % of what the Final made that day", minval=5, maxval=100, step=5, group="Trend ride")
ride_after   = input.string("Open trade win only", "Ride after", options=["Any won day", "Open trade win only"], group="Trend ride", tooltip="Any won day: once the Final's own trades have made money, also after a won re-entry. Open trade win only: only when the opening trade itself won, so a day with a re-entry never rides.")
retry_on_run = input.string("Retry as usual", "Re-entry on a run-away day", options=["Retry as usual", "No retry against a run-away", "No retry on any run-away", "Ride instead of the retry"], group="Trend ride", tooltip="What the re-entry does when the day is running away (the ride's own run test) at the moment it would re-enter. Against a run-away: dropped when the run is the other way to the re-entry. Any run-away: dropped whenever the day is running away either way. Ride instead: dropped, and the ride is taken the run's way, risking the day's stop since there is no win to give back.")
''')

# ---- the dollar stop: the Final's trades and its ride only
s = sub(s, '''if strategy.position_size != 0 and not na(stop_dollars)
    if strategy.openprofit <= -stop_dollars
        strategy.close_all(comment="Open P&L > SL Risk")''', '''if (final_open or ride_open) and not na(stop_dollars)
    if strategy.openprofit <= -stop_dollars
        strategy.close_all(comment="Open P&L > SL Risk")''')

# ---- the losing streak: only the Final's own trades
s = sub(s, '''        // only the Final's own trades count: a ride neither adds to the losing run nor ends it
        if strategy.closedtrades.entry_id(k) != "Ride"
            loss_run := strategy.closedtrades.profit(k) < 0 ? loss_run + 1 : 0''', '''        // only the Final's own trades count: a ride or an evening trade neither adds to the losing run nor ends it
        string lk = strategy.closedtrades.entry_id(k)
        if lk == "Open" or lk == "Again" or lk == "Middle"
            loss_run := strategy.closedtrades.profit(k) < 0 ? loss_run + 1 : 0''')

# ---- the day's win for the ride: only the Final's own trades, and whether the opening trade itself won
s = sub(s, '''    for k = final_seen to strategy.closedtrades - 1
        if strategy.closedtrades.entry_id(k) != "Ride"
            final_day_pnl += strategy.closedtrades.profit(k)
            final_side := strategy.closedtrades.size(k) > 0 ? 1 : -1''', '''    for k = final_seen to strategy.closedtrades - 1
        string pk = strategy.closedtrades.entry_id(k)
        if pk == "Open" or pk == "Again" or pk == "Middle"
            final_day_pnl += strategy.closedtrades.profit(k)
            final_side := strategy.closedtrades.size(k) > 0 ? 1 : -1''')

# ---- open_won
s = sub(s, '''var bool mid_done = false
var float day_open = na
bool new_day = ta.change(time("D")) != 0
if new_day
    step := 0''', '''var bool mid_done = false
var bool open_won = false
var float day_open = na
bool new_day = ta.change(time("D")) != 0
if new_day
    step := 0
    open_won := false''')
s = sub(s, '''if step == 1 and strategy.position_size == 0
    step := strategy.closedtrades.profit(strategy.closedtrades - 1) < 0 and not closing_time ? 2 : 3
    stopped_bar := bar_index''', '''if step == 1 and strategy.position_size == 0
    step := strategy.closedtrades.profit(strategy.closedtrades - 1) < 0 and not closing_time ? 2 : 3
    open_won := strategy.closedtrades.profit(strategy.closedtrades - 1) > 0
    stopped_bar := bar_index''')

# ---- move the run-away test above the re-entry so it can read it
run_start = s.index("var float[] ride_rngs = array.new_float(0)")
run_end = s.index("int r_side = run_up ? 1 : run_down ? -1 : 0\n") + len("int r_side = run_up ? 1 : run_down ? -1 : 0\n")
run_block = s[run_start:run_end]
s = s[:run_start] + s[run_end:]
done_start = run_block.index("// The Final is done:")
done_end = run_block.index("int ride_hhmm = clock_close")
done_text = run_block[done_start:done_end]
run_block = run_block[:done_start] + run_block[done_end:]
run_block = sub(run_block, 'int ride_hhmm = clock_close\n', '')
run_block = sub(run_block, '''var bool rode = false
var float ride_entry = na
bool r_in_day''', '''var bool rode = false
var int ride_now = 0
var float ride_entry = na
bool r_in_day''')
run_block = sub(run_block, '''    r_lo := low
    rode := false
else if r_in_day''', '''    r_lo := low
    rode := false
    ride_now := 0
else if r_in_day''')
s = sub(s, '''
// ===== losing streak pause: count losses in a row, follow a paper trade while paused =====
''', '''
// ===== the run-away day: the trend ride's trigger, also read by the re-entry (owner, 2026-12-18) =====
''' + run_block + '''
// ===== losing streak pause: count losses in a row, follow a paper trade while paused =====
''')

# ---- the re-entry on a run-away day
s = sub(s, '''        if want != 0
            again_day := day_key
        string again_why''', '''        // a run-away day (the ride's own run test): no retry against it, none at all, or the ride in its place
        if want != 0 and retry_on_run != "Retry as usual" and ((retry_on_run == "No retry on any run-away" and r_side != 0) or (retry_on_run != "No retry on any run-away" and r_side == -want))
            note(want < 0, "No re-entry: the day is running " + (r_side > 0 ? "up " : "down ") + str.tostring(math.abs(r_moved), "#") + " pts from the open (" + str.tostring(math.abs(r_moved) / normal * 100, "#") + "% of a normal day)" + (retry_on_run == "Ride instead of the retry" ? "; the ride takes its place" : ""), color.gray)
            if retry_on_run == "Ride instead of the retry"
                ride_now := r_side
            want := 0
            step := 3
        if want != 0
            again_day := day_key
        string again_why''')

# ---- the ride's own entry: the new gates
s = sub(s, '''    final_seen := strategy.closedtrades
''' + run_block.split("var float[] ride_rngs")[0] if False else '''if use_ride and bar_done and in_session and not rode and final_done and final_day_pnl > 0 and r_side == final_side and not paused and strategy.position_size == 0 and r_in_day and ride_hhmm > ride_from and ride_hhmm <= ride_until and not closing_time
    rode := true
    ride_entry := close
    // the ride risks only part of the Final's win: the day stays a winning day
    float risk = math.min(stop_dollars, give_back / 100 * final_day_pnl)
    float r_stop = math.round_to_mintick(close - r_side * risk / pv)
    string r_why = (r_side > 0 ? "a run up of " : "a run down of ") + str.tostring(math.abs(r_moved), "#") + " pts from the open (" + str.tostring(math.abs(r_moved) / normal * 100, "#") + "% of a normal day), the same way as the Final's win of $" + str.tostring(final_day_pnl, "#")
''', done_text + '''bool ride_won_day = final_done and final_day_pnl > 0 and r_side == final_side and (ride_after == "Any won day" or open_won) and clock_close > ride_from and clock_close <= ride_until
// the dropped re-entry's ride: the run's way, while the run holds, in the re-entry's own hours
bool ride_for_retry = ride_now != 0 and r_side == ride_now and reentry_hours
if use_day and use_ride and bar_done and in_session and not rode and (ride_won_day or ride_for_retry) and not paused and strategy.position_size == 0 and r_in_day and not closing_time
    rode := true
    ride_now := 0
    ride_entry := close
    // after a won day the ride risks only part of the Final's win, so the day stays a winning day; in place of a re-entry it risks the Final's stop
    float risk = ride_won_day ? math.min(stop_dollars, give_back / 100 * final_day_pnl) : stop_dollars
    float r_stop = math.round_to_mintick(close - r_side * risk / pv)
    string r_why = (r_side > 0 ? "a run up of " : "a run down of ") + str.tostring(math.abs(r_moved), "#") + " pts from the open (" + str.tostring(math.abs(r_moved) / normal * 100, "#") + "% of a normal day)" + (ride_won_day ? ", the same way as the Final's win of $" + str.tostring(final_day_pnl, "#") : ", in place of the re-entry after the opening trade lost")
''')

# ---- the day switch on the day's entries and labels
s = sub(s, '''if strategy.position_size == 0 and not closing_time and bar_done
    if step == 0 and (first_close or waiting_now)''', '''if use_day and strategy.position_size == 0 and not closing_time and bar_done
    if step == 0 and (first_close or waiting_now)''')
s = sub(s, '''if use_midband and afternoon and not mid_done''', '''if use_day and use_midband and afternoon and not mid_done''')
s = sub(s, '''if show_levels and first_close
    if not na(red_rng)''', '''if use_day and show_levels and first_close
    if not na(red_rng)''')

# ------------------------------------------------------------------ the evening part
e = eve_src
e = e[e.index("// ===== THE TRADE ====="):e.index("// ===== DESK DAILY CLOSE")]
for line in [
    'pv            = input.float(20, "Point Value ($)", group="Trade")\n',
    'label_width   = input.int(30, "Label width (characters a line)", minval=12, maxval=80, group="Chart")\n',
    'bb_length     = input.int(20, "Band length (chart candles)", minval=2, group="Evening ride")\n',
    'int bar_min = hour(time, "America/New_York") * 60 + minute(time, "America/New_York")\n',
    'int close_min = hour(time_close, "America/New_York") * 60 + minute(time_close, "America/New_York")\n',
    'float basis = ta.sma(close, bb_length)\n',
]:
    e = sub(e, line, "")
e = sub(e, '''// Whose trade is open: the pull's (PL, PS) or the ride's.
string open_id = strategy.opentrades > 0 ? strategy.opentrades.entry_id(strategy.opentrades - 1) : ""
bool pull_open = open_id == "PL" or open_id == "PS"
bool ride_open = open_id == "Ride"

''', "")
h_start = e.index("// ===== chart labels: above the candles")
h_end = e.index("note(bool above, string msg, color tint) =>")
h_end = e.index("\n\n", h_end) + 2
e = e[:h_start] + e[h_end:]

RENAME = {
    "before_pct": "ev_before_pct", "stop_pct": "ev_stop_pct", "stop_dollars": "ev_stop_ceiling", "target_mult": "ev_target_mult",
    "room_pct": "ev_room_pct", "trade_side": "ev_side", "day_from_hr": "ev_day_from_hr", "day_from_mn": "ev_day_from_mn",
    "day_to_hr": "ev_day_to_hr", "day_to_mn": "ev_day_to_mn", "eve_hr": "ev_open_hr", "eve_mn": "ev_open_mn",
    "live_minutes": "ev_live_minutes", "entry_minutes": "ev_entry_minutes", "out_minutes": "ev_out_minutes",
    "show_notes": "ev_show_notes", "use_ride": "ev_use_ride", "run_share": "ev_run_share", "edge_share": "ev_edge_share",
    "ride_minutes": "ev_ride_minutes", "give_back": "ev_give_back", "pull_open": "eve_trade_open", "ride_open": "ev_ride_open",
    "day_from": "ev_day_from", "day_to": "ev_day_to", "eve_from": "ev_from", "date_key": "ev_date_key", "chart_min": "ev_chart_min",
    "in_day": "ev_in_day", "d_hi": "ev_d_hi", "d_lo": "ev_d_lo", "d_bars": "ev_d_bars", "d_key": "ev_d_key", "eve_on": "ev_on",
    "day_high": "ev_day_high", "day_low": "ev_day_low", "rng": "ev_rng", "o18": "ev_o18", "eve_hi": "ev_hi", "eve_lo": "ev_lo",
    "traded": "ev_traded", "trades_seen": "ev_trades_seen", "eve_first": "ev_first", "since_close": "ev_since",
    "stop_dist": "ev_stop_dist", "trig_hi": "ev_trig_hi", "trig_lo": "ev_trig_lo", "stop_long": "ev_stop_long",
    "stop_short": "ev_stop_short", "tgt_long": "ev_tgt_long", "tgt_short": "ev_tgt_short", "room_long": "ev_room_long",
    "room_short": "ev_room_short", "want_long": "ev_want_long", "want_short": "ev_want_short", "said": "ev_said",
    "buy_txt": "ev_buy_txt", "sell_txt": "ev_sell_txt", "gap_up": "ev_gap_up", "gap_dn": "ev_gap_dn", "closest": "ev_closest",
    "eve_rngs": "ev_rngs", "eve_logged": "ev_logged", "pull_win": "ev_pull_win", "pull_side": "ev_pull_side",
    "pull_seen": "ev_pull_seen", "rode": "ev_rode", "normal_eve": "ev_normal", "e_moved": "ev_moved", "e_rng": "ev_span",
    "e_run_up": "ev_run_up", "e_run_down": "ev_run_down", "e_side": "ev_run_side", "id_k": "ev_id_k", "risk": "ev_risk",
    "r_stop": "ev_r_stop", "r_why": "ev_why", "full_day": "ev_full_day",
}
pattern = re.compile(r"\b(" + "|".join(sorted(map(re.escape, RENAME), key=len, reverse=True)) + r")\b")


def rename_line(line: str) -> str:
    """Rename identifiers in code only: string literals and the // comment are left alone."""
    out, i, n, code = [], 0, len(line), []
    while i < n:
        ch = line[i]
        if ch == '"':
            j = i + 1
            while j < n and line[j] != '"':
                j += 2 if line[j] == "\\" else 1
            out.append(pattern.sub(lambda m: RENAME[m.group(1)], "".join(code))); code = []
            out.append(line[i:j + 1]); i = j + 1
        elif ch == "/" and i + 1 < n and line[i + 1] == "/":
            out.append(pattern.sub(lambda m: RENAME[m.group(1)], "".join(code))); code = []
            out.append(line[i:]); i = n
        else:
            code.append(ch); i += 1
    out.append(pattern.sub(lambda m: RENAME[m.group(1)], "".join(code)))
    return "".join(out)


e = "\n".join(rename_line(line) for line in e.split("\n"))
e = e.replace("barstate.isconfirmed", "bar_done")
e = sub(e, '"Ride"', '"EveRide"', 6)
e = sub(e, '"XR"', '"XER"', 2)
e = sub(e, 'comment="Ride long"', 'comment="Evening ride long"')
e = sub(e, 'comment="Ride short"', 'comment="Evening ride short"')
e = sub(e, '"Ride long: "', '"Evening ride long: "')
e = sub(e, '"Ride short: "', '"Evening ride short: "')
e = e.replace('group="Trade")', 'group="Evening trade")').replace('group="Clock")', 'group="Evening clock")')
e = sub(e, 'ev_show_notes    = input.bool(true, "Label why each evening traded or did not", group="Chart")',
        'ev_show_notes    = input.bool(true, "Label why each evening traded or did not", group="Evening chart")')
e = sub(e, 'ev_stop_ceiling  = input.int(800, "Stop ceiling ($): the stop is never more than this (0 = no ceiling)"',
        'ev_stop_ceiling  = input.int(700, "Evening stop ceiling ($): the evening stop is never more than this (0 = no ceiling)"')
e = sub(e, "// ===== THE TRADE =====", "// ============================== THE EVENING: pull to the day's high or low, 2 to 1 ==============================\n// ===== THE EVENING TRADE =====")
e = sub(e, "// ===== THE CLOCK (New York) =====", "// ===== THE EVENING CLOCK (New York) =====")
e = sub(e, "    ev_on := ev_full_day and not na(ev_d_hi) and ev_d_hi > ev_d_lo", "    ev_on := use_evening and ev_full_day and not na(ev_d_hi) and ev_d_hi > ev_d_lo")
e = sub(e, '    if dayofweek(time, "America/New_York") != dayofweek.sunday and not ev_on', '    if use_evening and dayofweek(time, "America/New_York") != dayofweek.sunday and not ev_on')
for leftover in ("pull_open", "eve_on", "barstate", "trade_side", "since_close", "normal_eve", "float basis"):
    assert leftover not in e, leftover

s = sub(s, '''plot(lower, "Band lower", color=#089981)
// ===== DESK DAILY CLOSE''', '''plot(lower, "Band lower", color=#089981)

''' + e + '''// ===== DESK DAILY CLOSE''')

# the ride window the analysis chose
RESULTS = """// Checked 2026-12-18 on the desk engine and on PineTS (which differs only on the two April opens it misses): with
// the evening off this script takes the Final's own 299 trades, with the day off the evening script's 98, and with
// both on those 397 and no others, never two at once.
// The ride values are the ones the analysis of 2026-12-18 chose on the Broad market pairing: the ride only after the
// opening trade itself won (so a day with a re-entry never rides) and no ride entered after 12:00; the evening's
// stop ceiling is $700.
// Five years (owner, 2026-12-18), desk runtime, NQ 5-minute, 2021-10-04 to 2026-12-18 (369,395 bars, no day session
// missing), one contract, $5.50 a side and 1 tick: 1,644 trades, 41.4% won, +$140,161, max drawdown $39,618,
// profit factor 1.18. By calendar year: 2021 (a quarter) -$15,805, 2022 +$3,932, 2023 +$2,033, 2024 +$2,393,
// 2025 +$52,485, 2026 +$95,123. The deepest drawdown ran October 2021 to September 2024 and was recovered in
// February 2025. On the desk's acceptance boxes 2025 and 2026 PASS and the four years before them do not (the
// drawdown box is $12,000; 2022 and 2024 also miss the 43 percent win rate).
// The last 365 days, the window research uses: 385 trades, 43.4% won, +$94,225, drawdown $10,687, profit factor
// 1.48, 77% of the months up, average win $1,730 against an average loss of $893 (1.94x). It PASSES every
// acceptance box. The Final alone over the same window took 298 trades, won 40.9%, made +$60,917 with a $13,597
// drawdown and missed two boxes, so the evening is what carries this pairing over the line: it lifts the win rate
// from 40.9 to 43.4 percent and cuts the drawdown by $2,910.
// Against the Broad market pairing over the same five years (+$157,220, drawdown $35,522, factor 1.21) this one
// makes $17,059 less with $4,096 more drawdown, so the Broad market pairing is the better of the two.
// Day side by kind, the last 365 days: Open 169 tr +$43,821; Retry 64 tr +$5,321; DayRide 52 tr +$11,768.
// Evening side: EvePull 76 tr +$24,454; EveRide 24 tr +$8,861.
"""

s = sub(s, "// RESULTS_HERE\n", RESULTS)
s = sub(s, 'ride_until   = input.int(1300, "Ride entries until (HHMM, New York)"', 'ride_until   = input.int(1200, "Ride entries until (HHMM, New York)"')

OUT.write_text(s, encoding="utf-8")
print("written", OUT.name, s.count("\n"), "lines")
names = re.findall(r"^([a-z_][a-z0-9_]*)\s*= input\.", s, flags=re.M)
print("duplicate inputs:", sorted({n for n in names if names.count(n) > 1}))
