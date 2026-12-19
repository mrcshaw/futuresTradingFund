"""Build the combined Broad market + Evening + rides script from the two owner scripts, with asserted edits."""
import re
import sys
from pathlib import Path

WT = Path("C:/develop/Python_practice/futuresTradingFund/.claude/worktrees/objective-rosalind-c630cc/strategy_picks/NQ")
day_src = (WT / "Broad market NQ Open Order Flow + Trend Ride 5m.pine").read_text(encoding="utf-8")
eve_src = (WT / "NQ Evening Pull 2 to 1 + Ride 5m.pine").read_text(encoding="utf-8")
OUT = Path(sys.argv[1]) if len(sys.argv) > 1 else WT / "Broad market NQ Open + Evening Pull 2 to 1 + Rides Combined 5m.pine"


def sub(text, old, new, count=1):
    n = text.count(old)
    assert n == count, (n, count, old[:100])
    return text.replace(old, new)


# ------------------------------------------------------------------ the day part (base)
s = day_src
# header: everything before strategy(
head_end = s.index('strategy("Broad market NQ Open Order Flow + Trend Ride"')
old_header = s[:head_end]
# keep the Broad market description lines (Trade 1 .. Live guard) for the day part
start = old_header.index("// Built from: the owner's First Candle ROC strategy")
day_desc = old_header[start:]
# drop the old results sentence block of the ride (it belongs to the single script) but keep the rule text
day_desc = sub(day_desc, """//             Desk runtime, last 365 days of NQ 5-minute bars, one contract, $5.50 a side and 1 tick: the strategy alone
//             211 trades, 44% won, +$51,724, drawdown $9,247; with the ride 271 trades, 42% won, +$62,079, drawdown
//             $11,542. The ride's 60 trades made +$10,355 (+$8,603 in the first half of the year, +$1,752 in the
//             second); the strategy's own trades are unchanged; no day it won ended as a losing day. Giving back 25%
//             lost money (+$49,314 in all); 75% and 100% made a little less than 50%.
""", """//             "Ride after": Any won day (also after a won re-entry or fade) or Open trade win only (a day with a
//             re-entry never rides). "Re-entry on a run-away day": what the re-entry does when the day is running
//             away (the ride's own run test) at the moment it would re-enter: Retry as usual / No retry against a
//             run-away (dropped when the run is the other way to the re-entry) / No retry on any run-away / Ride
//             instead of the retry (dropped, and the ride is taken the run's way with the day's stop, since there is
//             no win to give back). Owner, 2026-12-18: "days that we try to ride the trend should not be days we
//             make a retry; try different combinations".
""")
new_header = """//@version=5
// Combined Broad market NQ Open + Evening Pull 2 to 1 + Rides (owner, 2026-12-18: "combine the scripts", the day
// script "Broad market NQ Open Order Flow + Trend Ride" and the evening script "Smooth NQ Evening Pull 2 to 1 + Ride",
// then smooth the equity curve, make sure the rides do not hurt, raise the win rate without lowering the profit or
// raising the drawdown, and no retry on the days the trend is ridden).
// Two strategies that never hold a trade at the same time, each with its own ride:
//   DAY      the Broad market open trade (09:35 New York), its re-entry, its fade while paused, and the day's trend
//            ride after the day has been won. Out by 15:55.
//   EVENING  the pull to the day's high or low, 2 to 1, from 18:05, no entry after midnight, and the evening's ride
//            after the pull has won. Flat by 09:25.
// "What to trade" switches either one off. With one off, the script trades exactly like the other script alone.
// The rules that look at "the open trade" or "the last trades" are kept to each side's own trades, read from the
// name of the trade's entry and not from the clock:
//   - the pause after losing trades counts only the day's own trades (Open, Fade, Again, Middle): neither ride and
//     no evening trade adds to the losing run or ends it;
//   - the day's dollar stop acts on the day's trades and the day's ride; the 90-minute exit on the day's own trades;
//   - the day's ride looks at the day's own trades for the day's win; the evening's ride at the pull trade alone.
// The evening keeps its own stop ceiling ($700 after the analysis below; the two scripts had $800), separate from the
// day's stop ($1,000). The same number of contracts trades in both.
// RESULTS_HERE
// --------------------------------------------- THE DAY (Broad market) ----------------------------------------------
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
//   label saying why (no full day session, no room from the 18:00 open to a trigger, or no trigger reached by
//   midnight, with how close price came), and every trade a label with its reason, as on the day side.
// Evening ride: once the evening pull trade has won, a second trade rides on the same way if the evening keeps
//   running: the close at least "Run" of a normal evening's range (the average 18:00-to-midnight range of the last
//   20 evenings) away from the 18:00 open and in the top (bottom) fifth of the evening's range so far, until "Ride
//   until". It rides until a candle closes back through the band middle and is flat by 09:25 like the pull. Its stop
//   risks only "Give back" percent of the pull's win (never more than the evening stop ceiling), so an evening that
//   was won stays a winning evening.
"""
s = new_header + day_desc + eve_desc + s[head_end:]
s = sub(s, 'strategy("Broad market NQ Open Order Flow + Trend Ride",', 'strategy("Combined Broad market NQ Open + Evening Pull 2 to 1 + Rides",')
s = sub(s, 'max_labels_count=500, max_lines_count=500)\n', 'max_labels_count=500, max_lines_count=500)\n', 1)

# what to trade
s = sub(s, '''if not in_session
    strategy.close_all(comment="Session")

open_minutes = input.int(5,''', '''if not in_session
    strategy.close_all(comment="Session")

// ===== WHAT TO TRADE =====
use_day     = input.bool(true, "Trade the day session (Broad market open, re-entry, fade, trend ride)", group="What to trade")
use_evening = input.bool(true, "Trade the evening (pull to the day's high or low, 2 to 1, evening ride)", group="What to trade")
// Whose trade is open is read from the trade itself (the name of its entry), not from the clock: the day's own
// trades (Open, Fade, Again, Middle), the day's ride, the evening's pull (PL, PS) or the evening's ride. Each side's
// exits act only on its own trades. The day and the evening never hold a trade at the same time: the evening is flat
// by 09:25 and the day trades from 09:35 to 15:55.
string open_id = strategy.opentrades > 0 ? strategy.opentrades.entry_id(strategy.opentrades - 1) : ""
bool ride_open = open_id == "Ride"
bool own_open = open_id == "Open" or open_id == "Fade" or open_id == "Again" or open_id == "Middle"
bool eve_trade_open = open_id == "PL" or open_id == "PS"
bool ev_ride_open = open_id == "EveRide"

open_minutes = input.int(5,''')

# new ride options
s = sub(s, '''give_back    = input.float(50, "Give back: the ride risks at most this % of what the strategy made that day", minval=5, maxval=100, step=5, group="Trend ride")
''', '''give_back    = input.float(50, "Give back: the ride risks at most this % of what the strategy made that day", minval=5, maxval=100, step=5, group="Trend ride")
ride_after   = input.string("Any won day", "Ride after", options=["Any won day", "Open trade win only"], group="Trend ride", tooltip="Any won day: once the day's own trades have made money, also after a won re-entry or fade. Open trade win only: only when the opening trade itself won, so a day with a re-entry never rides.")
retry_on_run = input.string("Retry as usual", "Re-entry on a run-away day", options=["Retry as usual", "No retry against a run-away", "No retry on any run-away", "Ride instead of the retry"], group="Trend ride", tooltip="What the re-entry does when the day is running away (the ride's own run test) at the moment it would re-enter. Against a run-away: dropped when the run is the other way to the re-entry. Any run-away: dropped whenever the day is running away either way. Ride instead: dropped, and the ride is taken the run's way, risking the day's stop since there is no win to give back.")
''')

# whose trade is open: declared with the switches at the top (PineTS and TradingView need it before the dollar stop reads it)
s = sub(s, '''// Whose trade is open: the strategy's own (Open, Again, Middle, Fade) or the ride's.
string open_id = strategy.opentrades > 0 ? strategy.opentrades.entry_id(strategy.opentrades - 1) : ""
bool ride_open = open_id == "Ride"
bool own_open = strategy.position_size != 0 and not ride_open

''', "")

# dollar stop: the day's trades and the day's ride only
s = sub(s, '''if strategy.position_size != 0 and not na(stop_dollars)
    if strategy.openprofit <= -stop_dollars
        strategy.close_all(comment="Open P&L > SL Risk")''', '''if (own_open or ride_open) and not na(stop_dollars)
    if strategy.openprofit <= -stop_dollars
        strategy.close_all(comment="Open P&L > SL Risk")''')

# losing streak: the day's own trades only
s = sub(s, '''        // only the strategy's own trades count: a ride neither adds to the losing run nor ends it
        if strategy.closedtrades.entry_id(k) != "Ride"
            loss_run := strategy.closedtrades.profit(k) < 0 ? loss_run + 1 : 0''', '''        // only the day's own trades count: a ride or an evening trade neither adds to the losing run nor ends it
        string lk = strategy.closedtrades.entry_id(k)
        if lk == "Open" or lk == "Fade" or lk == "Again" or lk == "Middle"
            loss_run := strategy.closedtrades.profit(k) < 0 ? loss_run + 1 : 0''')

# the day's win for the ride: the day's own trades only, and whether the opening trade itself won
s = sub(s, '''        if strategy.closedtrades.entry_id(k) != "Ride"
            own_day_pnl += strategy.closedtrades.profit(k)
            own_side := strategy.closedtrades.size(k) > 0 ? 1 : -1''', '''        string pk = strategy.closedtrades.entry_id(k)
        if pk == "Open" or pk == "Fade" or pk == "Again" or pk == "Middle"
            own_day_pnl += strategy.closedtrades.profit(k)
            own_side := strategy.closedtrades.size(k) > 0 ? 1 : -1''')

# open_won: set when the opening trade closes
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

# move the run detection up, before the losing streak section, so the re-entry can read it
run_block_start = s.index("var float[] ride_rngs = array.new_float(0)")
run_block_end = s.index("int r_side = run_up ? 1 : run_down ? -1 : 0\n") + len("int r_side = run_up ? 1 : run_down ? -1 : 0\n")
run_block = s[run_block_start:run_block_end]
s = s[:run_block_start] + s[run_block_end:]
# the moved block must not carry own_done (it needs step after the entry block); own_done is between r_side's inputs
assert "bool own_done" in run_block
own_done_line_start = run_block.index("// The strategy is done:")
own_done_line_end = run_block.index("float r_moved = close - r_open")
own_done_text = run_block[own_done_line_start:own_done_line_end]
run_block = run_block[:own_done_line_start] + run_block[own_done_line_end:]
run_block = sub(run_block, '''var bool rode = false
bool r_in_day''', '''var bool rode = false
var int ride_now = 0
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
# own_done goes back just before the ride entry
s = sub(s, '''// ===== the trend ride: only after the strategy won the day, the same way =====
''', '''// ===== the trend ride: after the day's own trades won, the same way; or in place of a dropped re-entry =====
''')
s = sub(s, '''    own_seen := strategy.closedtrades
if use_ride and bar_done and in_session and not rode and own_done and own_day_pnl > 0 and r_side == own_side and strategy.position_size == 0 and r_in_day and clock_close > ride_from and clock_close <= ride_until and not closing_time
    rode := true
    // the ride risks only part of the day's win: the day stays a winning day
    float risk = math.min(stop_dollars, give_back / 100 * own_day_pnl)
    float r_stop = math.round_to_mintick(close - r_side * risk / pv)
    string r_why = (r_side > 0 ? "a run up of " : "a run down of ") + str.tostring(math.abs(r_moved), "#") + " pts from the open (" + str.tostring(math.abs(r_moved) / normal * 100, "#") + "% of a normal day), the same way as the day's win of $" + str.tostring(own_day_pnl, "#")
''', '''    own_seen := strategy.closedtrades
''' + own_done_text + '''bool ride_won_day = own_done and own_day_pnl > 0 and r_side == own_side and (ride_after == "Any won day" or open_won) and clock_close > ride_from and clock_close <= ride_until
// the dropped re-entry's ride: the run's way, while the run holds, in the re-entry's own hours
bool ride_for_retry = ride_now != 0 and r_side == ride_now and reentry_hours
if use_day and use_ride and bar_done and in_session and not rode and (ride_won_day or ride_for_retry) and strategy.position_size == 0 and r_in_day and not closing_time
    rode := true
    ride_now := 0
    // after a won day the ride risks only part of the day's win, so the day stays a winning day; in place of a re-entry it risks the day's stop
    float risk = ride_won_day ? math.min(stop_dollars, give_back / 100 * own_day_pnl) : stop_dollars
    float r_stop = math.round_to_mintick(close - r_side * risk / pv)
    string r_why = (r_side > 0 ? "a run up of " : "a run down of ") + str.tostring(math.abs(r_moved), "#") + " pts from the open (" + str.tostring(math.abs(r_moved) / normal * 100, "#") + "% of a normal day)" + (ride_won_day ? ", the same way as the day's win of $" + str.tostring(own_day_pnl, "#") : ", in place of the re-entry after the opening trade lost")
''')

# the re-entry on a run-away day
s = sub(s, '''        if reentry_flow and want != 0 and ((want > 0 and flow_before > 0) or (want < 0 and flow_before < 0))
            note(want < 0, "No re-entry: the " + (want > 0 ? "buying" : "selling") + " of the last " + str.tostring(flow_bars) + " candles was already on its side", color.gray)
            want := 0
            step := 3
''', '''        if reentry_flow and want != 0 and ((want > 0 and flow_before > 0) or (want < 0 and flow_before < 0))
            note(want < 0, "No re-entry: the " + (want > 0 ? "buying" : "selling") + " of the last " + str.tostring(flow_bars) + " candles was already on its side", color.gray)
            want := 0
            step := 3
        // a run-away day (the ride's own run test): no retry against it, none at all, or the ride in its place
        if want != 0 and retry_on_run != "Retry as usual" and ((retry_on_run == "No retry on any run-away" and r_side != 0) or (retry_on_run != "No retry on any run-away" and r_side == -want))
            note(want < 0, "No re-entry: the day is running " + (r_side > 0 ? "up " : "down ") + str.tostring(math.abs(r_moved), "#") + " pts from the open (" + str.tostring(math.abs(r_moved) / normal * 100, "#") + "% of a normal day)" + (retry_on_run == "Ride instead of the retry" ? "; the ride takes its place" : ""), color.gray)
            if retry_on_run == "Ride instead of the retry"
                ride_now := r_side
            want := 0
            step := 3
''')

# the day switch on the day's entries
s = sub(s, '''if strategy.position_size == 0 and not closing_time and bar_done
    if step == 0 and (first_close or waiting_now)''', '''if use_day and strategy.position_size == 0 and not closing_time and bar_done
    if step == 0 and (first_close or waiting_now)''')
s = sub(s, '''if use_midband and afternoon and not mid_done''', '''if use_day and use_midband and afternoon and not mid_done''')
s = sub(s, '''if show_levels and first_close
    if not na(red_rng)''', '''if use_day and show_levels and first_close
    if not na(red_rng)''')

# ------------------------------------------------------------------ the evening part
e = eve_src
e_start = e.index("// ===== THE TRADE =====")
e_end = e.index("// ===== DESK DAILY CLOSE")
e = e[e_start:e_end]
# drop what the combined script already has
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
    """Rename identifiers in code only: string literals and the // comment are left as they are."""
    out, i, n = [], 0, len(line)
    code = []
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
e = sub(e, 'ev_show_notes    = input.bool(true, "Label why each evening traded or did not", group="Chart")', 'ev_show_notes    = input.bool(true, "Label why each evening traded or did not", group="Evening chart")')
e = sub(e, 'ev_stop_ceiling  = input.int(800, "Stop ceiling ($): the stop is never more than this (0 = no ceiling)"', 'ev_stop_ceiling  = input.int(800, "Evening stop ceiling ($): the evening stop is never more than this (0 = no ceiling)"')
e = sub(e, "// ===== THE TRADE =====", "// ============================== THE EVENING: pull to the day's high or low, 2 to 1 ==============================\n// ===== THE EVENING TRADE =====")
e = sub(e, "// ===== THE CLOCK (New York) =====", "// ===== THE EVENING CLOCK (New York) =====")
e = sub(e, "    ev_on := ev_full_day and not na(ev_d_hi) and ev_d_hi > ev_d_lo", "    ev_on := use_evening and ev_full_day and not na(ev_d_hi) and ev_d_hi > ev_d_lo")
e = sub(e, '    if dayofweek(time, "America/New_York") != dayofweek.sunday and not ev_on', '    if use_evening and dayofweek(time, "America/New_York") != dayofweek.sunday and not ev_on')
assert "pull_open" not in e and "eve_on" not in e and " rng " not in e, "rename missed"
for leftover in ("barstate", "trade_side", "since_close", "normal_eve", "e_side", "float basis"):
    assert leftover not in e, leftover

# splice the evening before the desk close
s = sub(s, '''plot(lower, "Band lower", color=#089981)
// ===== DESK DAILY CLOSE''', '''plot(lower, "Band lower", color=#089981)

''' + e + '''// ===== DESK DAILY CLOSE''')
RESULTS = """// Checked 2026-12-18 on the desk engine (and on PineTS, which differs only on the two April opens it misses), NQ
// 5-minute, the last 365 days, with the owner's Databento bars filling the Oct 23 - Nov 10 hole: with the evening off
// the script takes the day script's 271 trades, with the day off the evening script's 98, and with both on those 369
// and no others, never two at once. The 98 evening trades are identical to the owner's TradingView export (minute,
// side, prices, net); the day export (Dec 11-18 only) matches too.
// Analysis (owner, 2026-12-18; some 160 backtests of the inputs, each judged on both halves of the year, split at
// 2026-06-18, so a setting that only fits one half is not taken):
//   - Ride days and retry days: in the year only 3 days had both a re-entry and a ride, and those three rides lost
//     $753 together, so "Ride after: Open trade win only" keeps the two apart from the ride side at no cost. Dropping
//     the re-entry on a run-away day instead (either "No retry" option) lost $1,717 (the 3 dropped retries won 2 of 3)
//     and riding in its place lost $2,990, so the re-entry stays as it was.
//   - Day rides entered at or after 12:00 lost 9 of 12 (with the window to 13:00 and to 14:00), so the ride now
//     stops entering at 12:00.
//   - The evening stop ceiling: $600 to $750 all lower the drawdown in both halves and lift the pull's win rate
//     (50% -> 51-55%) with the net flat to higher; $700, the middle of that plateau, is set ($800 was its edge).
//   - Everything else stays. Of some 60 single changes of the day's entry and loss-handling inputs none raised the
//     win rate without losing money or adding drawdown in one half (the few that passed on paper were one trade
//     each). tp_dollars 2250-2750 makes more in both halves but lowers the win rate; dir_mode "ROC" shrinks the
//     June dip but costs $12.9k in the first half; ride_from 10:45-11:15 adds about $22k but on a knife-edge (10:15
//     is the worst value of all, 11:05 loses one $7.6k ride) and adds $266 of first-half drawdown, so 10:00 stays.
//   - Are the rides harming? Not on this year: each ride adds net in both halves, no won day or evening was turned
//     into a loss (the give-back stop makes that impossible), and the day ride lowers the first-half drawdown. But
//     the day ride's profit is four trend days ($25.6k of its net) against 32 stops, and it won 6 of 28 in the
//     second half; the evening ride's is one evening (2026-11-03, +$9,014). Each can be switched off on its own.
//   - The three deep dips (Jun 5 - Jul 6, Oct 19-27, Feb 6-24) are losing streaks of the opening trade: 22 of its
//     26 legs inside them were stopped, which a 42.5%-won two-to-one trade produces (about 9 runs of 5 losses a
//     year). No input removes them without losing profit in one half; the evening ceiling shaves them.
// Results, one contract, $5.50 a side and 1 tick, 2025-12-18 to 2026-12-18:
//   the two scripts as they were: 369 trades, 43.6% won, +$93,211, max drawdown $10,767
//                                  first half 175 tr 44.6% +$32,400 dd $9,780; second half 194 tr 42.8% +$60,811 dd $9,941
//   with these settings:           363 trades, 44.1% won, +$97,742, max drawdown $9,666
//                                  first half 171 tr 44.4% +$33,304 dd $9,610; second half 192 tr 43.8% +$64,438 dd $9,666
//   day side 263 tr 42.2% +$64,427 (Open 179 tr 42.5% +$40,886; Retry 24 tr 58.3% +$9,991; Fade 8 tr 37.5% +$847;
//   DayRide 52 tr 34.6% +$12,703); evening side 100 tr 49.0% +$33,315 (EvePull 76 tr 52.6% +$24,454; EveRide 24 tr
//   37.5% +$8,861). Deepest dips: $9,666 (Oct 19-27, 11 straight losses), $9,610 (Feb 6-24), $9,173 (Jun 5 - Jul 6).
// Five years (owner, 2026-12-18: "test this over the five year period"), the whole Databento download
// 2021-10-04 to 2026-12-18 (369,395 bars, no day session missing): 1,510 trades, 41.3% won, +$157,220, max
// drawdown $35,522, profit factor 1.21. By calendar year: 2021 (a quarter) -$15,306, 2022 +$2,830, 2023 +$1,467,
// 2024 +$8,651, 2025 +$60,943, 2026 +$98,635. Acceptance passes 2025 and 2026 and fails the four years before
// them (the drawdown box is $12,000, and 2022-2024 also miss the 43 percent win rate). The deepest drawdown ran
// from October 2021 to April 2022 and was not recovered until January 2025. Of the three scripts measured that
// day this is the best on every count: the Final + Trend Ride alone made +$80,311 with a $42,214 drawdown and the
// Final + Evening + Rides +$140,161 with $39,618.
"""

# ------------------------------------------------------------------ the settings the analysis chose (owner, 2026-12-18)
s = sub(s, 'ride_after   = input.string("Any won day", "Ride after",', 'ride_after   = input.string("Open trade win only", "Ride after",')
s = sub(s, 'ride_until   = input.int(1300, "Ride entries until (HHMM, New York)"', 'ride_until   = input.int(1200, "Ride entries until (HHMM, New York)"')
s = sub(s, 'ev_stop_ceiling  = input.int(800, "Evening stop ceiling ($)', 'ev_stop_ceiling  = input.int(700, "Evening stop ceiling ($)')
s = sub(s, "// RESULTS_HERE\n", RESULTS)

OUT.write_text(s, encoding="utf-8")
print("written", OUT.name, s.count("\n"), "lines")
# sanity: no duplicate top-level declarations of inputs
names = re.findall(r"^([a-z_][a-z0-9_]*)\s*= input\.", s, flags=re.M)
dups = sorted({n for n in names if names.count(n) > 1})
print("duplicate inputs:", dups)
