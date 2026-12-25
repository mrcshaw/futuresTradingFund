"""The template a created strategy is written into since 25 December 2026: two to four setups in one script.

The owner's NQV5 is the only created-by-hand script that keeps making money, and it is built from several trades that
never overlap: the opening candle, a re-entry at the band's edge, a ride after a win, a night trend. The template before
this one (creation_template, the two-window skeleton) held one signal. Of 77 scripts written on it on 23 and 24 December
none passed: one signal does not trade on two of every five days, and every filter added to it made that worse.

The developer writes the setups: for each one a name, a long and a short condition, the price that proves the trade
wrong, and whether it rides. The desk writes the rest, with NQV5's rules:

- the windows, the flat time, one trade at a time, PER_WINDOW entries a window and PER_DAY a day;
- a setup gets a second try in a window only after its first one lost, and never again after it won;
- the stop sits at the setup's own level, never further away than the window's stop in dollars; only the first trade of
  window 1 may use all of it, every later trade at most `later_share` of it;
- a setup either has a target `target_mult` times what it risks, or rides until a close past the band's middle;
- the market read (trending or ranging), the bands, the day's and the night's levels and the last trade's result are
  worked out before the developer's part, so a setup can use them.

Every setup has a switch (a_on to d_on), so the search can leave out one that loses.
"""

from __future__ import annotations

import random
import re

from futuresfund import creation_template as base
from futuresfund.objective import PER_DAY_MAX, PER_WINDOW_MAX

LETTERS = ("a", "b", "c", "d")
LABEL = "a strategy of several setups"
SETUPS_MIN = 2
FILL_LINES = 150
NAME_CHARS = 28
# Official dates, New York, as year-month-day: the Fed's decision days and the day before each CPI report. They come from
# the owner's NQV5 (2026-12-21) and run to the end of 2027. ADD NEW DATES EACH YEAR.
FED_DAYS = (
    20211103, 20211215, 20220126, 20220316, 20220504, 20220615, 20220727, 20220921, 20221102, 20221214,
    20230201, 20230322, 20230503, 20230614, 20230726, 20230920, 20231101, 20231213, 20240131, 20240320,
    20240501, 20240612, 20240731, 20240918, 20241107, 20241218, 20250129, 20250319, 20250507, 20250618,
    20250730, 20250917, 20251029, 20251210, 20260128, 20260318, 20260429, 20260617, 20260729, 20260916,
    20261028, 20261209, 20270127, 20270317, 20270428, 20270609, 20270728, 20270915, 20271027, 20271117,
)
CPI_EVES = (
    20220111, 20220209, 20220309, 20220411, 20220510, 20220609, 20220712, 20220809, 20220912, 20221012,
    20221109, 20221212, 20230111, 20230213, 20230313, 20230411, 20230509, 20230612, 20230711, 20230809,
    20230912, 20231011, 20231113, 20231211, 20240110, 20240212, 20240311, 20240409, 20240514, 20240611,
    20240710, 20240813, 20240910, 20241009, 20241112, 20241210, 20250114, 20250211, 20250311, 20250409,
    20250512, 20250610, 20250714, 20250811, 20250910, 20251023, 20251217, 20260112, 20260212, 20260310,
    20260409, 20260511, 20260609, 20260713, 20260811, 20260910, 20261013, 20261109, 20261209, 20270112,
    20270210, 20270309, 20270412, 20270511, 20270609, 20270713, 20270810, 20270913, 20271013, 20271109,
    20271209,
)

_RISK_INPUTS = "\n".join([
    'later_share = input.float(0.6, "Every trade after window 1\'s first risks at most this share of the stop", minval=0.2, maxval=1.0, step=0.1)',
    'ride_room = input.float(0.5, "A ride ends on a close this many average candles past the band\'s middle", minval=0.1, maxval=3.0, step=0.1)',
    'setup_tries_max = input.int(1, "Tries of one setup in a window (a second only after a loss)", minval=1, maxval=2)',
    'news_skip = input.bool(false, "No window 1 trade on a Fed day and on the day before CPI")',
    'time_out = input.bool(false, "Close a window 1 trade that has a target after trade_minutes")',
    'trade_minutes = input.int(90, "Minutes a window 1 trade may take", minval=15, maxval=360, step=15)',
])


def _market() -> str:
    """What the setups may read, worked out before the developer's part."""
    return "\n".join([
        "// ===== THE MARKET (desk): YOUR PART may read every name declared here =====",
        'bb_length = input.int(20, "Band length (candles)", minval=10, maxval=60)',
        'bb_mult = input.float(2.0, "Band width (standard deviations)", minval=1.0, maxval=3.0, step=0.25)',
        'trend_share = input.float(0.5, "Trending: price is at least this share of the window\'s range away from its open", minval=0.2, maxval=0.9, step=0.05)',
        "float bb_mid = ta.sma(close, bb_length)",
        "float bb_spread = bb_mult * ta.stdev(close, bb_length)",
        "float bb_top = bb_mid + bb_spread",
        "float bb_low = bb_mid - bb_spread",
        "// The average range of the 20 candles before this one.",
        "float usual_candle = ta.sma(high - low, 20)[1]",
        "bool w1_first = w1_in and not w1_in[1]",
        "bool w2_first = w2_in and not w2_in[1]",
        "// The open, high and low since the last window opened, and the minutes since then.",
        "var float win_open = na",
        "var float win_high = na",
        "var float win_low = na",
        "if w1_first or w2_first",
        "    win_open := open",
        "    win_high := high",
        "    win_low := low",
        "else",
        "    win_high := math.max(win_high, high)",
        "    win_low := math.min(win_low, low)",
        "int since_open = w1_in ? (ny_minute - w1_from + 1440) % 1440 : w2_in ? (ny_minute - w2_from + 1440) % 1440 : -1",
        "float win_move = win_high > win_low ? (close - win_open) / (win_high - win_low) : 0.0",
        "bool trending_up = win_move >= trend_share",
        "bool trending_down = win_move <= -trend_share",
        "bool ranging = not trending_up and not trending_down",
        "// The day session (09:30 to 16:00) and the night (18:00 to 09:30): the running one, or the last one when it is over.",
        "bool day_bar = ny_minute >= 570 and ny_minute < 960",
        "bool night_bar = ny_minute >= 1080 or ny_minute < 570",
        "var float day_high = na",
        "var float day_low = na",
        "var float day_open = na",
        "var float[] day_ranges = array.new_float(0)",
        "var float night_open = na",
        "var float night_high = na",
        "var float night_low = na",
        "if day_bar",
        "    bool day_starts = not day_bar[1] or ny_date != ny_date[1]",
        "    if day_starts and day_high > day_low",
        "        array.push(day_ranges, day_high - day_low)",
        "        if array.size(day_ranges) > 20",
        "            array.shift(day_ranges)",
        "    day_open := day_starts ? open : day_open",
        "    day_high := day_starts ? high : math.max(day_high, high)",
        "    day_low := day_starts ? low : math.min(day_low, low)",
        "if night_bar",
        "    bool night_starts = not night_bar[1]",
        "    night_open := night_starts ? open : night_open",
        "    night_high := night_starts ? high : math.max(night_high, high)",
        "    night_low := night_starts ? low : math.min(night_low, low)",
        "// The average range of the last 20 day sessions.",
        "float usual_day = array.size(day_ranges) >= 10 ? array.avg(day_ranges) : na",
        "var int[] fed_days = array.from(" + ", ".join(map(str, FED_DAYS)) + ")",
        "var int[] cpi_eves = array.from(" + ", ".join(map(str, CPI_EVES)) + ")",
        "bool news_day = array.includes(fed_days, ny_date) or array.includes(cpi_eves, ny_date)",
        "// What this window's last trade did: won_side is 1 after a winning long, -1 after a winning short, else 0; lost_side the same for a loss.",
        "var int won_side = 0",
        "var int lost_side = 0",
        "// A setup's tries and wins in each window: places 0 to 3 are setups A to D in window 1, 4 to 7 in window 2.",
        "var int[] setup_tries = array.new_int(8, 0)",
        "var int[] setup_wins = array.new_int(8, 0)",
        "var int open_place = -1",
        "var int closed_seen = 0",
        "if strategy.closedtrades > closed_seen",
        "    int last_trade = strategy.closedtrades - 1",
        "    float last_profit = strategy.closedtrades.profit(last_trade)",
        "    int last_side = strategy.closedtrades.size(last_trade) > 0 ? 1 : -1",
        "    won_side := last_profit > 0 ? last_side : 0",
        "    lost_side := last_profit < 0 ? last_side : 0",
        "    if last_profit > 0 and open_place >= 0",
        "        array.set(setup_wins, open_place, 1)",
        "    closed_seen := strategy.closedtrades",
        "if w1_first or w2_first",
        "    won_side := 0",
        "    lost_side := 0",
    ])


MARKET_NAMES = (
    "bb_length", "bb_mult", "trend_share", "bb_mid", "bb_spread", "bb_top", "bb_low", "usual_candle", "w1_first", "w2_first",
    "win_open", "win_high", "win_low", "since_open", "win_move", "trending_up", "trending_down", "ranging", "day_bar", "night_bar",
    "day_high", "day_low", "day_open", "day_ranges", "usual_day", "night_open", "night_high", "night_low", "fed_days", "cpi_eves", "news_day", "won_side", "lost_side",
    "setup_tries", "setup_wins", "open_place", "closed_seen",
)
_ENTRY_NAMES = (
    "later_share", "ride_room", "setup_tries_max", "news_skip", "time_out", "trade_minutes", "trade_from", "window_now", "window_tries", "first_place", "can_enter", "picked", "trade_side",
    "trade_level", "trade_cap", "trade_ride", "trade_stop", "trade_target", "ride_open", "desk_tell", "flat_now", "day_split",
    "a_on", "b_on", "c_on", "d_on",
)
RESERVED = tuple(dict.fromkeys(
    [name for name in base.RESERVED if name not in ("w1_lost", "w2_lost", "open_id")] + list(MARKET_NAMES) + list(_ENTRY_NAMES)))
SIGNALS = ("long_signal", "short_signal")


def _named(fill: str, name: str) -> bool:
    return bool(re.search(rf"(?m)^(?:(?:var|bool|float|string|int)\s+)*{name}\s*=(?!=)", fill or ""))


def setups_in(fill: str) -> list[str]:
    """The letters of the setups a filled part declares: a setup is its long and its short condition."""
    return [letter for letter in LETTERS if _named(fill, f"{letter}_long") or _named(fill, f"{letter}_short")]


def is_setup_fill(fill: str) -> bool:
    return bool(setups_in(fill))


def completed(fill: str) -> str:
    """The filled part with what a setup may leave out: the side it does not trade, its level (the window's stop is used),
    its ride (it has a target) and its name."""
    extra = []
    for letter in setups_in(fill):
        for name, value in ((f"{letter}_name", f'"Setup {letter.upper()}"'), (f"{letter}_long", "false"), (f"{letter}_short", "false"),
                            (f"{letter}_stop_long", "float(na)"), (f"{letter}_stop_short", "float(na)"), (f"{letter}_ride", "false")):
            if not _named(fill, name):
                extra.append(f"{name} = {value}")
    return fill.rstrip() + ("\n" + "\n".join(extra) if extra else "")


def _pick(letters: list[str]) -> list[str]:
    """The first setup, A before D, that has a signal and may still trade in this window."""
    out = []
    for letter in letters:
        place = LETTERS.index(letter)
        out += [
            f"    if picked == 0 and {letter}_on and ({letter}_long or {letter}_short) and array.get(setup_tries, first_place + {place}) < setup_tries_max "
            f"and array.get(setup_wins, first_place + {place}) == 0",
            f"        picked := {place + 1}",
            f"        trade_side := {letter}_long ? 1 : -1",
            f"        trade_level := {letter}_long ? {letter}_stop_long : {letter}_stop_short",
            f"        trade_ride := {letter}_ride",
        ]
    return out


def _orders(letters: list[str]) -> list[str]:
    """One entry and its exit for each setup and side, with literal order ids. The comment starts with "Setup A", which is
    how the acceptance tells the kinds of trade apart (trade_shape.setup_of)."""
    out = []
    word = "if"
    for letter in letters:
        for side, direction in (("long", "> 0"), ("short", "< 0")):
            name = f"Setup {letter.upper()}"
            what = f'"{name}: " + {letter}_name + " {side}"'
            out += [
                f"    {word} picked == {LETTERS.index(letter) + 1} and trade_side {direction}",
                f'        strategy.entry("{name}", strategy.{side}, comment={what}, alert_message=desk_tell({what}, trade_stop, trade_target))',
                f'        strategy.exit("X{letter.upper()}", "{name}", stop=trade_stop, limit=trade_target)',
            ]
            word = "else if"
    return out


def _entries(letters: list[str], day_end: int | None) -> str:
    names = " : ".join(f"picked == {LETTERS.index(letter) + 1} ? {letter}_name" for letter in letters) + ' : ""'
    return "\n".join([
        base.FILL_END,
        f"// One trade at a time, at most {PER_WINDOW_MAX} entries a window and {PER_DAY_MAX} a trading day. A setup gets a second try in a window only",
        "// after its first one lost. Each setup can be switched off.",
        *[f'{letter}_on = input.bool(true, "Setup {letter.upper()} on")' for letter in letters],
        "// The alert of an entry tells the desk its name, its stop and its target.",
        "desk_tell(string what, float stp, float tgt) =>",
        '    "signal=" + what + ";\\ndesk_stop=" + str.tostring(math.round_to_mintick(stp)) + (na(tgt) ? "" : ";\\ndesk_target=" + str.tostring(math.round_to_mintick(tgt)))',
        "var int w1_entries = 0",
        "var int w2_entries = 0",
        "var int day_entries = 0",
        "// The open trade's stop, target (none for a ride) and the most it may lose.",
        "var float trade_stop = na",
        "var float trade_target = na",
        "var float trade_cap = na",
        "var bool ride_open = false",
        "var int trade_from = na",
        *base._empty_window_label("w1"),
        *base._empty_window_label("w2"),
        "if w1_first",
        "    w1_entries := 0",
        "    for k = 0 to 3",
        "        array.set(setup_tries, k, 0)",
        "        array.set(setup_wins, k, 0)",
        "if w2_first",
        "    w2_entries := 0",
        "    for k = 4 to 7",
        "        array.set(setup_tries, k, 0)",
        "        array.set(setup_wins, k, 0)",
        "if new_trading_day",
        "    day_entries := 0",
        *base._flat_rule(day_end),
        "bool day_split = new_trading_day or (ny_minute < 570 and ny_close_minute >= 570)",
        "int window_now = w1_in ? 1 : w2_in ? 2 : 0",
        "int window_tries = w1_in ? w1_entries : w2_entries",
        "int first_place = window_now == 2 ? 4 : 0",
        f"bool can_enter = window_now > 0 and strategy.position_size == 0 and in_session and not flat_now and window_tries < {PER_WINDOW_MAX} "
        f"and day_entries < {PER_DAY_MAX} and barstate.isconfirmed and not na(usual_candle) and not (news_skip and w1_in and news_day)",
        "int picked = 0",
        "int trade_side = 0",
        "float trade_level = na",
        "bool trade_ride = false",
        "if can_enter",
        *_pick(letters),
        "if picked > 0",
        "    // The stop sits at the setup's own level, no closer than a quarter of the most this trade may risk and never past it.",
        "    trade_cap := (w1_in ? stop_dollars : w2_stop_dollars) * (w1_in and w1_entries == 0 ? 1.0 : later_share)",
        "    float room = na(trade_level) ? trade_cap / pv : math.min(trade_cap / pv, math.max((close - trade_level) * trade_side, 0.25 * trade_cap / pv))",
        "    trade_stop := close - trade_side * room",
        "    trade_target := trade_ride ? na : close + trade_side * target_mult * room",
        "    ride_open := trade_ride",
        "    trade_from := time_close",
        "    open_place := first_place + picked - 1",
        "    array.set(setup_tries, open_place, array.get(setup_tries, open_place) + 1)",
        "    day_entries += 1",
        "    if w1_in",
        "        w1_entries += 1",
        "    else",
        "        w2_entries += 1",
        *_orders(letters),
        f"    string setup_text = {names}",
        '    string market_text = trending_up ? "market trending up" : trending_down ? "market trending down" : "market ranging"',
        '    label.new(bar_index, na, setup_text + (trade_side > 0 ? " long" : " short") + "\\n" + market_text + "\\nrisk $" + str.tostring(room * pv, "#") + '
        '(trade_ride ? ", ride to the band\'s middle" : ", target $" + str.tostring(target_mult * room * pv, "#")), '
        "yloc=trade_side > 0 ? yloc.belowbar : yloc.abovebar, style=trade_side > 0 ? label.style_label_up : label.style_label_down, "
        "color=color.new(trade_side > 0 ? color.teal : color.red, 20), textcolor=color.white, size=size.small)",
        "// A signal in a window that has not traded yet while a trade is still open: the label says so, not \"no signal\".",
        "if strategy.position_size != 0 and in_window and window_tries == 0",
        '    why_no_trade := "a trade was open"',
        "// A ride is over on a close past the band's middle.",
        "if ride_open and strategy.position_size > 0 and close < bb_mid - ride_room * usual_candle",
        '    strategy.close_all(comment="Ride over: under the band\'s middle")',
        "if ride_open and strategy.position_size < 0 and close > bb_mid + ride_room * usual_candle",
        '    strategy.close_all(comment="Ride over: over the band\'s middle")',
        "if time_out and strategy.position_size != 0 and not ride_open and open_place < 4 and time_close - trade_from >= trade_minutes * 60000",
        '    strategy.close_all(comment="Time is up")',
        "if strategy.position_size != 0 and flat_now",
        '    strategy.close_all(comment="Flat by")',
        "// A night trade, or one left from an earlier day (an early close), is out before 09:30; window 2's is out when window 1",
        "// opens. A trade window 1 took this morning before 09:30 stays (gold's window opens at 08:20).",
        "if strategy.position_size != 0 and day_split and (open_place >= 4 or time_close - trade_from > 6 * 3600000)",
        '    strategy.close_all(comment="Out before the day session")',
        "if strategy.position_size != 0 and open_place >= 4 and w1_first",
        '    strategy.close_all(comment="Out before window 1")',
        "// The desk's backstop: a trade this far against its entry at a bar's close is closed, whatever its stop order did.",
        "if strategy.position_size != 0 and not na(stop_dollars)",
        "    if strategy.openprofit <= -stop_dollars or strategy.openprofit <= -trade_cap",
        '        strategy.close_all(comment="Open P&L > SL Risk")',
    ])


def window_values(root: str) -> dict:
    """The windows a script with several setups starts with: window 1 runs three hours, so a second and a third setup have
    time to appear after the opening trade, and window 2 runs from the evening open to 08:00."""
    found = base.window_defaults(root)
    found["w1_minutes"] = max(int(found["w1_minutes"]), 180)
    if found.get("w2_minutes"):
        found["w2_minutes"] = max(int(found["w2_minutes"]), 840)
    return found


def window_inputs(root: str) -> str:
    low, high = base.flat_bounds(root)
    return base._WINDOW_INPUTS.format(**window_values(root), flat_min=low, flat_max=high)


# The stop a new script starts from, on one full-size contract; every other instrument starts at $500. NQ's and gold's
# levels sit further away than $500 most days: the example below lost money there with $500 and made it with $1,000.
START_STOP = {"NQ": 1000, "MNQ": 1000, "GC": 1000, "MGC": 1000}


def risk_inputs(root: str) -> str:
    from futuresfund.contracts import POINT_VALUE
    from futuresfund.research_rules import is_micro

    text = base._window_risk_for(root, POINT_VALUE.get(root, 50))
    if root not in START_STOP:
        return text
    start = START_STOP[root] // 10 if is_micro(root) else START_STOP[root]
    return re.sub(r"(stop_dollars = input\.int\()\d+", rf"\g<1>{start}", text)


def template(title: str, built_from: str, fill: str, *, root: str = "NQ") -> str:
    """The whole script: the desk's parts around the developer's setups."""
    root = str(root or "NQ").upper()
    letters = setups_in(fill) or list(LETTERS[:3])
    safe_title = str(title or "Created strategy").replace('"', "'").strip()[:90]
    built = " ".join(str(built_from or "the strategy library").split())[:200]
    return "\n".join([
        "//@version=5",
        f"// Built from: {built}",
        f'strategy("{safe_title}", overlay=true, initial_capital=50000, default_qty_type=strategy.fixed, '
        "default_qty_value=1, pyramiding=0, process_orders_on_close=true, calc_on_every_tick=false, max_labels_count=500)",
        window_inputs(root),
        risk_inputs(root),
        _RISK_INPUTS,
        base.WINDOW_SESSION_INPUTS,
        base.SESSION_LOGIC,
        base.WINDOW_CLOCK,
        _market(),
        base.FILL_START,
        completed(str(fill or "")),
        _entries(letters, base.day_session_end(root)),
        "",
    ])


def fill_problems(fill: str) -> list[str]:
    """Why a filled part cannot go into the template, in words its developer can act on."""
    text = fill or ""
    if not text.strip():
        return ["There was no code in the reply. Reply with YOUR PART inside one ```pine block."]
    problems = []
    letters = setups_in(text)
    if len(letters) < SETUPS_MIN:
        problems.append(f"YOUR PART declares {len(letters) or 'no'} setup{'' if len(letters) == 1 else 's'}. Write at least {SETUPS_MIN}, "
                        "each as a_name, a_long, a_short, a_stop_long, a_stop_short and a_ride (b_, c_ and d_ for the next ones).")
    elif letters != list(LETTERS[:len(letters)]):
        problems.append("The setups must be a, b, c, d in that order with none left out.")
    if base._STRATEGY_CALL.search(text):
        problems.append("YOUR PART places or closes orders. Leave strategy.entry, strategy.exit and strategy.close to the template.")
    if len(text.splitlines()) > FILL_LINES * 2:
        problems.append(f"YOUR PART is {len(text.splitlines())} lines. Keep it under {FILL_LINES}.")
    return problems


def clean_names(fill: str) -> str:
    """The setups' names cut to NAME_CHARS and without a word that says another go at the last trade: "Second push" would
    be read as a repeat of whatever traded before it."""
    def fix(match) -> str:
        text = re.sub(r"[^A-Za-z0-9 '&/-]", "", match.group(2)).strip()[:NAME_CHARS].strip() or "Setup"
        return f'{match.group(1)}"{text}"'

    return re.sub(r'(?m)^((?:string\s+)?[a-d]_name\s*=\s*)"([^"]*)".*$', fix, fill or "")


def build(reply: str, root: str, chart: str) -> dict:
    """The script from one reply, or the problems to send back."""
    title, built, raw = base.parse_reply(reply, signals=r"\ba_(?:long|short)\s*=")
    fill, dropped = base.clean_fill(raw, RESERVED)
    fill = clean_names(fill)
    problems = fill_problems(fill)
    title = title or f"{root} {chart} Setups Strategy"
    source = template(title, built, fill, root=root) if not problems else ""
    return {"title": title, "built_from": built, "fill": fill, "dropped": dropped, "problems": problems, "source": source}


# ----- what the developer is asked for -----

# NQV5's trades in the template's own words: the opening candle, the band's edge on a ranging day, the ride after a win
# and the night trend. The figures are the research year on NQ, 5-minute chart, at $1,000 stops, one try a setup.
EXAMPLE_FILL = '''
// A: the opening candle. A first candle far bigger than usual sets the side.
a_size = input.float(3.5, "A: opening candle at least this many usual candles", minval=1.0, maxval=6.0, step=0.5)
a_name = "Opening candle"
a_quiet = input.float(0.35, "A: no trade when the night's range was under this share of a usual day", minval=0.05, maxval=1.0, step=0.05)
bool a_big = w1_first and high - low >= a_size * usual_candle and night_high - night_low >= a_quiet * usual_day
a_long = a_big and close > open
a_short = a_big and close < open
a_stop_long = float(na)
a_stop_short = float(na)
a_ride = false
// B: the band's edge in a range. Price went outside the band and closes back inside; wrong past the swing.
b_swing = input.int(6, "B: stop past the high or low of this many candles", minval=2, maxval=20)
b_name = "Band edge"
b_long = w1_in and since_open >= 15 and ranging and close[1] < bb_low[1] and close >= bb_low and close < bb_mid
b_short = w1_in and since_open >= 15 and ranging and close[1] > bb_top[1] and close <= bb_top and close > bb_mid
b_stop_long = ta.lowest(low, b_swing) - 0.25 * usual_candle
b_stop_short = ta.highest(high, b_swing) + 0.25 * usual_candle
b_ride = false
// C: the ride. The window's trade won, the night drifted the same way, and price has run a good part of a usual day.
c_after = input.int(30, "C: minutes after the window opened", minval=10, maxval=180, step=5)
c_run = input.float(0.4, "C: the run is at least this share of a usual day's range", minval=0.1, maxval=1.5, step=0.05)
c_edge = input.float(0.2, "C: within this share of the window's range from its extreme", minval=0.05, maxval=0.5, step=0.05)
c_name = "Ride after a win"
float c_span = win_high - win_low
c_long = w1_in and won_side > 0 and since_open >= c_after and win_open > night_open and close - win_open >= c_run * usual_day and close >= win_high - c_edge * c_span
c_short = w1_in and won_side < 0 and since_open >= c_after and win_open < night_open and win_open - close >= c_run * usual_day and close <= win_low + c_edge * c_span
c_stop_long = float(na)
c_stop_short = float(na)
c_ride = true
// D: the night trend. Most candles closed on one side of the band's middle; enter when price comes back near it.
d_bars = input.int(48, "D: candles counted", minval=12, maxval=96, step=4)
d_share = input.float(0.8, "D: share of them on the trend's side of the band's middle", minval=0.5, maxval=1.0, step=0.05)
d_near = input.float(0.5, "D: came back within this share of the way from the middle to the band", minval=0.0, maxval=1.0, step=0.1)
float d_over = math.sum(close > bb_mid ? 1.0 : 0.0, d_bars) / d_bars
d_name = "Night trend"
d_long = w2_in and since_open >= 120 and trending_up and d_over >= d_share and low <= bb_mid + d_near * (bb_top - bb_mid) and close > bb_mid
d_short = w2_in and since_open >= 120 and trending_down and 1 - d_over >= d_share and high >= bb_mid - d_near * (bb_mid - bb_low) and close < bb_mid
d_stop_long = bb_low
d_stop_short = bb_top
d_ride = false
'''.strip()
EXAMPLE_RESULT = (
    "Four of them together made about $46,000 in 484 trades on the last year of the NQ 5-minute chart, 38% won. The opening candle made $16,400 in "
    "122 trades, the band's edge $13,500 in 146, the night trend $15,500 in 193 and the ride about nothing in 23. No setup trades "
    "often enough alone; together they do. Its win rate is still short of the acceptance."
)

def example_fill(leave_out=(), root: str = "") -> str:
    """The example without the setups whose kinds the script is asked for, lettered from a: shown the answer, the model
    copied it line by line (2026-12-25). A kind that lost on this instrument is left out too while another is left."""
    parts = re.split(r"(?m)^(?=// [A-D]: )", EXAMPLE_FILL)[1:]
    kinds = (OPENING[0], LATER[0], LATER[2], NIGHT[0])
    kept = [(part, lost_on) for part, (text, lost_on) in zip(parts, kinds) if text not in leave_out]
    kept = [item for item in kept if str(root).upper() not in item[1]] or kept
    out = []
    for new, (part, _lost_on) in zip(LETTERS, kept):
        old = part[3].lower()
        part = re.sub(rf"\b{old}_(\w+)", rf"{new}_\1", part)
        out.append(part.replace(f"// {old.upper()}: ", f"// {new.upper()}: ").replace(f'"{old.upper()}: ', f'"{new.upper()}: '))
    return "".join(out).strip()


# The kinds of setup a script is put together from, one from each part of the day: the opening, later in window 1, the
# night. Each is (what it is, the instruments it lost on). The first of each part comes from NQV5. Ideas the desk measured
# as chance (creation_focus.CHANCE_RESULTS) are not here: VWAP, the gap, and buying the biggest green premarket candle.
OPENING = (
    ("The opening candle: the first candle of window 1, when it is far bigger than usual, traded its own way; nothing after a "
     "quiet night.", ()),
    ("Range break and retest: the high and low of window 1's first minutes; after a close outside, enter on the first pullback "
     "that holds the broken level, stop on the other side of it.", ()),
    ("Failed break: price takes out the night's high or low, or the first minutes' range, and closes back inside; enter the "
     "other way, stop past the extreme it made.", ()),
)
LATER = (
    ("The band's edge on a ranging day: price was outside the Bollinger Band and closes back inside; sell near the top, buy near "
     "the bottom, stop past the swing.", ("ES", "MES", "YM", "MYM")),
    ("The band's middle on a trending day: price comes back to the band's middle and closes on the trend's side again; stop past "
     "the pullback.", ()),
    ("The ride after a win: this window's trade won (won_side), the night drifted the same way and price is still running near "
     "its extreme; ride it (c_ride = true).", ()),
    ("The second push: after the first move off the open and its pullback, price breaks the first move's extreme the same way; "
     "stop under the pullback.", ()),
    ("The better re-entry: this window's trade lost (lost_side), price then closed outside the band against it and comes back "
     "inside; enter the first trade's way again at that better price, stop past the swing.", ("ES", "MES", "YM", "MYM")),
    ("Momentum burst: a candle or a 9-bar rate of change at least twice its usual size in window 1's middle or late part, taken "
     "with the move; stop at the burst's start.", ()),
    ("The night's high or low: price breaks one of them after the opening minutes and holds it for a close or two; stop back "
     "inside the night's range.", ()),
)
NIGHT = (
    ("The night trend: most candles since the evening open closed on one side of the band's middle and price is far from the "
     "open; enter when it comes back near the middle, stop at the far side of the band.", ("ES", "MES")),
    ("The big evening start: the evening's first hour covered far more than usual; go its way.", ()),
    ("The bounce: the night already travelled a long way and reaches the day's high or low; trade away from it with a small stop "
     "past the level. Without that long trip first it is chance.", ()),
    ("The pull to the day's high or low: from the evening open price breaks through the day's high (buy) or low (sell) with room "
     "to run.", ("ES", "MES", "YM", "MYM")),
)
_TURN = {"n": random.randrange(84)}   # a restarted desk does not begin at the same three every time


def next_kinds(root: str) -> list[str]:
    """Three kinds of setup for the next script, one for each part of the day. The three lists have lengths with no common
    factor, so 84 scripts pass before the same three come together again. A market without an evening gets a second later one."""
    name = str(root or "").upper()
    turn = _TURN["n"]
    _TURN["n"] += 1

    def pick(kinds, step: int) -> str:
        for ahead in range(len(kinds)):
            text, lost_on = kinds[(step + ahead) % len(kinds)]
            if name not in lost_on:
                return text
        return kinds[0][0]

    last = pick(NIGHT, turn) if base.window_defaults(name).get("w2_minutes") else pick(LATER, turn + 3)
    return [pick(OPENING, turn), pick(LATER, turn), last]


HOW_IT_WORKS = (
    "The desk already wrote the version line, strategy(), the windows, the market readings, the orders, the stops and targets, the "
    "size of the risk and the flat time. You write only YOUR PART: two to four setups, a to d. For each setup:\n"
    '- a_name = "Opening candle": two or three words.\n'
    "- a_long and a_short: true on the candle to enter on, false on every other one.\n"
    "- a_stop_long and a_stop_short: the price that proves the trade wrong, such as past the swing or the level, or float(na) for "
    "the full stop in dollars. The desk moves a level that is too far away or too close.\n"
    "- a_ride = false for a target target_mult times the risk, or true to ride until a close past the band's middle.\n"
    "One trade is open at a time. When two setups fire on one candle the first letter goes, so put the best one first."
)
WHAT_WORKS = (
    "What the desk learned from the owner's active strategy, NQV5, and from 77 scripts that all failed:\n"
    "- Several simple setups that trade at different times beat one setup with many filters. Most of the 77 had one idea and six "
    "filters, and ended with too few trades. Give each setup one reason to enter and at most one filter of its own.\n"
    "- Read the market first: on a ranging day buy near the bottom of the band and sell near the top, never the middle; on a "
    "trending day go with the trend from the middle, never against it. Never sell at the bottom of the band or buy at the top, "
    "except with a break.\n"
    "- The stop goes where the trade is wrong, not at a round number of dollars.\n"
    "- The setups must not contradict each other: two of them should not want opposite sides on the same candle."
)


def goal_text() -> str:
    """The acceptance as the library page's boxes stand now, so the prompt never holds a copy of its own."""
    from futuresfund.objective import stage_bars_text

    return "What the script must reach on the last year, all setups together: " + stage_bars_text(None)


def _setup_word(fill: str) -> str:
    return "part" if is_setup_fill(fill) else "part (it was written for the older template, with one signal)"


def fill_prompt(root: str, chart: str, *, kinds: list[str] | None = None, example: dict | None = None, problems: str = "", previous: str = "",
                reviews: list[dict] | None = None, revise: dict | None = None) -> str:
    """Ask for the setups only; the desk's template holds everything else.

    kinds are the kinds of setup to write (next_kinds when none are given); a second try passes the same ones.
    example is one library script to learn from beside the NQV5 setups. reviews are lessons of the last drafts on this chart.
    revise is one draft engine 4 tested that made money but did not pass: its developer answers the review once.
    """
    from futuresfund.creation_focus import chance_line
    from futuresfund.strategy_team import _trend_line

    kinds = [] if revise else kinds or next_kinds(root)
    if revise:
        fill = str(revise.get("fill") or "")
        lines = [
            f"Revise YOUR PART of the draft below for {root} on the {chart} chart. Engine 4 tested it: {revise.get('result')}",
            "Do what these say, and keep every setup that made money, with its input names, as it is:",
            *[f"- {line}" for line in (revise.get("findings") or [])[:3]],
            HOW_IT_WORKS,
        ]
        if fill and not previous:
            lines += ["", f"The draft's {_setup_word(fill)}:", "```pine", fill, "```"]
        if fill and not is_setup_fill(fill):
            lines.append("Make its signal setup a, and add one or two setups that trade at another time of the day.")
    else:
        lines = [
            f"Write {LABEL} for {root} on the {chart} chart, in the template below.",
            HOW_IT_WORKS,
            "",
            "Build it from these kinds of setup, one each, in your own version; a fourth setup is welcome when it trades at "
            "another time:",
            *[f"- {kind}" for kind in kinds],
            "",
            WHAT_WORKS,
            chance_line(),
        ]
    lines += ["", goal_text()]
    lines += base._clock_lines(root, window_values(root))
    trend = _trend_line(root)
    if trend:
        lines.append(trend)
    shown = [] if revise else [row for row in reviews or () if row.get("review")][-2:]
    if shown:
        lines += ["", "What the last drafts on this chart showed when engine 4 tested them:"]
        for row in shown:
            lines.append(f"- {row.get('title') or row.get('name')}: " + " ".join(row["review"][:2]))
    lines += [
        "",
        "Rules for YOUR PART:",
        "1. Every tunable value is input.int or input.float with minval and maxval, three or fewer a setup, and its name "
        "starts with the setup's letter, such as a_size. A clock time is one input.int as HHMM (930 is 09:30).",
        "2. You may read the names in the template's window, clock and market parts below. Declare none of the desk's names "
        "yourself: " + ", ".join(RESERVED) + ".",
        "3. No //@version, strategy(), strategy.entry, strategy.exit or strategy.close.",
        "4. Only Pine v5 built-ins (ta., math., array.), if/else and for loops. No request.security, plots, labels, tables or alerts, "
        "and no var inside a function. Work out ta. values on their own line, never inside an if or a ? :.",
        f"5. Under {FILL_LINES} lines. Declare every name before it is used.",
        "6. Each condition must be able to come true at least twice a month. ta.highest(high, n) counts the candle itself, so a "
        "close is never above it: compare with ta.highest(high, n)[1], or win_high[1], night_high[1] and the like. The first "
        "minutes' range is kept in a var set while since_open is under that many minutes. A night's range reaches a whole "
        "usual_day only a few times a year, and an hour's range about a quarter of it.",
        "",
        "Reply with Title: <a new title> on the first line, Built from: <what you used> on the second, then YOUR PART only, "
        "inside one ```pine block.",
        "",
        "The template:",
        "```pine",
        prompt_template(root),
        "```",
        "",
        "How setups of NQV5 look as YOUR PART, for the form. " + EXAMPLE_RESULT,
        "```pine",
        example_fill(kinds, root),
        "```",
    ]
    if example:
        made = ""
        if example.get("net_profit") is not None:
            made = (f" It made ${float(example['net_profit']):,.0f} in a year on {example.get('root')} {example.get('timeframe')}, "
                    f"win rate {example.get('win_rate')}%, profit factor {example.get('profit_factor')}.")
        lines += ["", f"A script from the strategy library, for ideas: {example['file']}.{made}", "```pine", example["source"], "```"]
    if problems:
        lines += ["", "Your last answer was sent back: " + problems,
                  "Fix only what is wrong and reply with the whole YOUR PART again."]
        if previous:
            lines += ["Your last YOUR PART:", "```pine", previous, "```"]
    return "\n".join(lines).strip()


FEW_TRADES = 5


def _never_true(fill: str, letter: str) -> str:
    """The comparison of a setup that no candle can meet: a close above a high, or below a low, that counts that same candle."""
    for name, kind in re.findall(r"(?m)^\s*(?:(?:float|var)\s+)*(\w+)\s*=\s*ta\.(highest|lowest)\([^()\n]*\)\s*(?://.*)?$", fill or ""):
        sign = ">" if kind == "highest" else "<"
        if name.startswith(f"{letter}_") and re.search(rf"\bclose\s*{sign}\s*{name}\b(?!\s*\[)", fill):
            return f"close {sign} {name}"
    return ""


def trial_problems(measured: dict, fill: str) -> tuple[list[str], list[str]]:
    """(what stops the script, what its writer should look at again) after one run on the last year as written: a setup
    that hardly trades is a condition that cannot come true as often as one that asks too much."""
    from futuresfund.objective import stage_bars

    if measured.get("error") or measured.get("fatal"):
        return [f"The engine stopped it: {measured.get('error') or 'no result'}"], []
    counts = {key[6].lower(): cell[1] for key, cell in (measured.get("setups") or {}).items()}
    trades, need = int(measured.get("trades") or 0), int(stage_bars(None)["min_trades"])
    again = []
    for letter in setups_in(fill):
        if counts.get(letter, 0) >= FEW_TRADES:
            continue
        never = _never_true(fill, letter)
        again.append(f"Setup {letter} traded {counts.get(letter, 0)} times in the last year. " + (
            f"{never} can never be true, because that value counts the same candle; compare with its value one candle back, [1]."
            if never else "Its condition asks too much: ask for less, or replace the setup with another idea for the same time of day."))
    if trades < need:
        again.append(f"All setups together traded {trades} times and need {need} a year.")
    return [], again


def prompt_template(root: str) -> str:
    """The template as the prompt shows it: everything a setup may read. The orders below YOUR PART and the list of news dates
    say nothing a developer needs."""
    whole = template("<title>", "<what you used>", "<YOUR PART>", root=root)
    text = whole[:whole.index(base.FILL_END)]
    text = re.sub(r"array\.from\([^)]*\)", "array.from(...)", text)
    return text.rstrip() + "\n// ... the desk's orders, stops, targets, labels and flat time ..."


def library_example(root: str) -> dict | None:
    """The library's best script for this instrument, or the best of all when it has none. The owner's own scripts are left
    out: the NQV5 setups already stand for them."""
    from futuresfund.creation_focus import is_owner_file

    rows = [row for row in sorted(base._library_rows(), key=base._ratio, reverse=True) if not is_owner_file(str(row["file"]))]
    for row in sorted(rows, key=lambda row: base._root(row) != str(root or "").upper()):
        path = base._script_path(str(row["file"]))
        if path is not None:
            return {"file": row["file"], "root": base._root(row), "timeframe": row.get("timeframe"), "net_profit": row.get("net_profit"),
                    "win_rate": row.get("win_rate"), "profit_factor": row.get("profit_factor"),
                    "source": base.condensed(path.read_text(encoding="utf-8", errors="replace"))}
    return None
