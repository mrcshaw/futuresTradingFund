"""The Confluence checklist's Pine text (owner, 2026-12-14): a strategy's own entries become one number a bar, and
several strategies' numbers become one checklist strategy.

"combine the signals of strategies to try to get a confluence for an entry. try various numbers of signals agreeing
to obtain the best entry for a trade ... a confluence checklist where multiple signals agree on a trade."
"""

from __future__ import annotations

import math
import re
import shutil
import unittest
from datetime import datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

from futuresfund import confluence_signals as cs
from futuresfund.backtrader_engine import Bar
from futuresfund.pine_check import tv_problems

ROOT = Path(__file__).resolve().parent.parent
NY = ZoneInfo("America/New_York")

HEAD = '''//@version=5
strategy("Member", overlay=true, initial_capital=50000, default_qty_type=strategy.fixed, default_qty_value=1, pyramiding=0, process_orders_on_close=true, max_bars_back=500)
'''
ENTRY = '''if close > open
    strategy.entry("Long", strategy.long)
'''

# Two small strategies that signal near each turn of the test bars' wave, a few bars apart.
CROSS = HEAD.replace('"Member"', '"EMA cross (fast)"') + '''fast_len = input.int(5, "Fast length", minval=1)
slow_len = input.int(20, "Slow length", minval=2)
fast = ta.ema(close, fast_len)
slow = ta.ema(close, slow_len)
// Long on the cross up, short on the cross down.
if ta.crossover(fast, slow) and strategy.position_size <= 0
    strategy.entry("Long", strategy.long)
    strategy.exit("XL", "Long", stop=close - 5, limit=close + 5)
if ta.crossunder(fast, slow) and strategy.position_size >= 0
    strategy.entry("Short", strategy.short)
    strategy.exit("XS", "Short", stop=close + 5, limit=close - 5)
plot(fast, "Fast")
'''
MIDDLE = HEAD.replace('"Member"', '"Middle line"') + '''len = input.int(12, "Length")
mid = ta.sma(close, len)
bool up = ta.crossover(close, mid)
bool dn = ta.crossunder(close, mid)
if up
    strategy.entry("Long", strategy.long)
else if dn
    strategy.entry("Short", strategy.short)
if strategy.position_size != 0 and strategy.openprofit < -500
    strategy.close_all(comment="Enough")
'''


def member(body: str, head: str = HEAD) -> str:
    return head + body


def code(body: str, number: int = 1) -> str:
    return cs.member_block(member(body), number)["code"]


def lines(body: str, number: int = 1) -> list[str]:
    return code(body, number).splitlines()


def member_names(text: str) -> set[str]:
    """The names in a block that belong to one member: m<number>_... and cf<number>_..."""
    return set(re.findall(r"\b(?:m|cf)\d+_\w+", text))


def refusal(text: str) -> str:
    """Why member_block refuses the script."""
    try:
        cs.member_block(text, 1)
    except cs.ConversionError as error:
        return str(error)
    raise AssertionError("The script was converted.")


def bars(count: int = 600) -> list[Bar]:
    """Five-minute bars on a wave, from 09:00 New York on a Monday."""
    start = int(datetime(2026, 11, 2, 14, 0, tzinfo=timezone.utc).timestamp())
    out, price = [], 6000.0
    for index in range(count):
        close = price + math.sin(index / 7.0) * 6.0 + (2.0 if index % 5 == 0 else -0.5)
        out.append(Bar(start + index * 300, price, max(price, close) + 1.5, min(price, close) - 1.5, close, 100.0 + index % 9))
        price = close
    return out


def stamp(epoch: int) -> str:
    return datetime.fromtimestamp(epoch, NY).strftime("%Y-%m-%d %H:%M")


def agreement(signals: list[list[int]], window: int) -> tuple[list[int], list[int]]:
    """How many members agree long and short on each bar: a member agrees with its latest signal while that signal
    is at most window - 1 bars old."""
    longs, shorts = [], []
    direction = [0] * len(signals)
    age = [cs.NO_SIGNAL_YET] * len(signals)
    for bar in range(len(signals[0])):
        on = []
        for index, signal in enumerate(signals):
            if signal[bar]:
                direction[index], age[index] = signal[bar], 0
            else:
                age[index] += 1
            on.append(direction[index] if age[index] < window else 0)
        longs.append(sum(1 for value in on if value > 0))
        shorts.append(sum(1 for value in on if value < 0))
    return longs, shorts


class TokenTests(unittest.TestCase):
    SAMPLE = ('//@version=5\r\nstrategy("A // B", overlay=true)  // the header\n'
              "x = input.int(5, 'it\\'s', minval=1)\n\ty := x >= 2 ? #FF3D00 : color.new(color.red, 80.5)\n"
              "z = strategy.closedtrades.profit(0) != 1e-3 or arr.size() <= .5 // tail é\n  w = a[1]+b%2\n")

    def test_the_pieces_join_back_to_the_same_text(self):
        found = cs.tokens(self.SAMPLE)
        self.assertEqual("".join(piece for _kind, piece in found), self.SAMPLE)
        self.assertEqual(cs.tokens(""), [])

    def test_each_kind_of_piece_is_told_apart(self):
        found = cs.tokens(self.SAMPLE)
        kinds = {kind for kind, _piece in found}
        self.assertEqual(kinds, {"comment", "string", "color", "number", "name", "op", "space", "newline"})
        for expected in (("comment", "//@version=5"), ("comment", "// the header"), ("string", '"A // B"'),
                         ("string", "'it\\'s'"), ("color", "#FF3D00"), ("number", "80.5"), ("number", "1e-3"),
                         ("number", ".5"), ("name", "input.int"), ("name", "strategy.closedtrades.profit"),
                         ("name", "arr.size"), ("op", ":="), ("op", ">="), ("op", "!="), ("op", "<="), ("op", "?"),
                         ("newline", "\r\n"), ("space", "\t"), ("comment", "// tail é")):
            self.assertIn(expected, found)

    def test_the_version_is_read_from_its_own_line(self):
        self.assertEqual(cs.pine_version(HEAD), 5)
        self.assertEqual(cs.pine_version("// a note\n  //@version=6\nindicator('x')"), 6)
        self.assertIsNone(cs.pine_version('strategy("x")\n// version=5'))


class RenameTests(unittest.TestCase):
    def test_every_name_the_script_declares_takes_the_prefix(self):
        found = lines("var float hi = na\nint count = 3\nfloat[] xs = array.new_float(0)\nhi := high + count\n" + ENTRY, 2)
        self.assertEqual(found[:5], ["int cf2_sig = 0", "var float m2_hi = na", "int m2_count = 3",
                                     "float[] m2_xs = array.new_float(0)", "m2_hi := high + m2_count"])
        self.assertEqual(found[-1], "    cf2_sig := 1")

    def test_a_name_after_a_dot_and_a_pine_name_are_left_alone(self):
        found = code("arr = array.new<float>()\nx = ta.sma(close, 5)\narr.push(x)\ny = array.get(arr, 0) + arr.size()\n" + ENTRY)
        self.assertIn("m1_arr.push(m1_x)", found)
        self.assertIn("m1_x = ta.sma(close, 5)", found)
        self.assertIn("m1_y = array.get(m1_arr, 0) + m1_arr.size()", found)

    def test_a_named_argument_is_not_renamed(self):
        found = code("length = 5\nsource = close\ne = ta.ema(source=source, length=length)\n" + ENTRY)
        self.assertIn("m1_e = ta.ema(source=m1_source, length=m1_length)", found)

    def test_a_named_argument_of_the_scripts_own_function_is_its_parameter(self):
        found = code("f(float src, int len = 3) =>\n    src * len\ny = f(close, len=4) + ta.sma(close, length=2)\n" + ENTRY)
        self.assertIn("m1_f(float m1_src, int m1_len = 3) =>", found)
        self.assertIn("    m1_src * m1_len", found)
        self.assertIn("m1_y = m1_f(close, m1_len=4) + ta.sma(close, length=2)", found)

    def test_a_function_and_its_parameters_are_renamed_everywhere(self):
        found = code("g(x) => x * 2\nscale(array<float> xs, k) =>\n    v = array.get(xs, 0) * k\n    v + g(k)\n"
                     "x = g(close)\n" + ENTRY)
        self.assertIn("m1_g(m1_x) => m1_x * 2", found)
        self.assertIn("m1_scale(array<float> m1_xs, m1_k) =>", found)
        self.assertIn("    m1_v = array.get(m1_xs, 0) * m1_k", found)
        self.assertIn("    m1_v + m1_g(m1_k)", found)
        self.assertIn("m1_x = m1_g(close)", found)

    def test_the_names_of_a_tuple_are_renamed(self):
        found = code("[macd_line, signal_line, _] = ta.macd(close, 12, 26, 9)\nup = macd_line > signal_line\n" + ENTRY)
        self.assertIn("[m1_macd_line, m1_signal_line, _] = ta.macd(close, 12, 26, 9)", found)
        self.assertIn("m1_up = m1_macd_line > m1_signal_line", found)

    def test_loop_variables_are_renamed(self):
        found = code("var float total = 0.0\nxs = array.from(1.0, 2.0)\nfor i = 0 to 3\n    total += close[i]\n"
                     "for v in xs\n    total += v\nfor [k, w] in xs\n    total += w * k\n" + ENTRY)
        for expected in ("for m1_i = 0 to 3", "    m1_total += close[m1_i]", "for m1_v in m1_xs", "    m1_total += m1_v",
                         "for [m1_k, m1_w] in m1_xs", "    m1_total += m1_w * m1_k"):
            self.assertIn(expected, found)

    def test_a_type_is_renamed_and_its_fields_are_not(self):
        found = lines("type Lvl\n    float price\n    int   bidx = 0\n    Lvl   next\nvar levels = array.new<Lvl>()\n"
                      "price = close\nbidx = bar_index\nLvl one = Lvl.new(price, bidx)\nLvl two = Lvl.new(price = price, bidx = bidx)\n"
                      "array.push(levels, one)\nif array.get(levels, 0).price > two.price and levels.get(0).next.bidx > 0\n"
                      '    strategy.entry("Long", strategy.long)\n')
        self.assertEqual(found[1:5], ["type m1_Lvl", "    float price", "    int   bidx = 0", "    m1_Lvl   next"])
        self.assertIn("var m1_levels = array.new<m1_Lvl>()", found)
        self.assertIn("m1_price = close", found)
        self.assertIn("m1_Lvl m1_one = m1_Lvl.new(m1_price, m1_bidx)", found)
        self.assertIn("m1_Lvl m1_two = m1_Lvl.new(price = m1_price, bidx = m1_bidx)", found)
        self.assertIn("if array.get(m1_levels, 0).price > m1_two.price and m1_levels.get(0).next.bidx > 0", found)

    def test_text_inside_quotes_is_never_renamed(self):
        found = code('len = 5\ntxt = "len is " + str.tostring(len) + \' // len\'\n' + ENTRY)
        self.assertIn('m1_txt = "len is " + str.tostring(m1_len) + \' // len\'', found)

    def test_a_wrapped_statement_keeps_its_line_breaks_and_loses_its_comments(self):
        found = code("a = close\nb = open\n\n// why\nbool ok = a > b and   // first\n     a > b[1] and\n     volume > 0\n"
                     "if ok\n    strategy.entry(\"Long\",\n         strategy.long)\n")
        self.assertIn("bool m1_ok = m1_a > m1_b and\n     m1_a > m1_b[1] and\n     volume > 0\nif m1_ok\n    cf1_sig := 1", found)
        self.assertNotIn("//", found)
        self.assertNotIn("\n\n", found)

    def test_a_pine_word_as_a_function_parameter_stays_as_written(self):
        found = code('pick(type, src) =>\n    type == "a" ? src : src * 2\nx = pick("a", close)\n' + ENTRY)
        self.assertIn('m1_pick(type, m1_src) =>\n    type == "a" ? m1_src : m1_src * 2', found)

    def test_a_variable_named_like_a_pine_group_leaves_the_groups_names_alone(self):
        found = code("size = 3\ns = size > 2 ? size.small : size.large\n" + ENTRY)
        self.assertIn("m1_size = 3\nm1_s = m1_size > 2 ? size.small : size.large", found)

    def test_two_members_from_the_same_script_share_no_name(self):
        one, two = cs.member_block(CROSS, 1)["code"], cs.member_block(CROSS, 2)["code"]
        self.assertEqual(one.replace("m1_", "m2_").replace("cf1_", "cf2_"), two)
        self.assertTrue(member_names(one))
        self.assertFalse(member_names(one) & member_names(two))

    def test_windows_line_endings_and_a_byte_order_mark_change_nothing(self):
        plain = cs.member_block(MIDDLE, 1)
        self.assertEqual(cs.member_block("\ufeff" + MIDDLE.replace("\n", "\r\n"), 1), plain)
        self.assertNotIn("\r", plain["code"])


class SettingTests(unittest.TestCase):
    def test_a_whole_number_setting_is_written_as_a_value_that_is_not_a_constant(self):
        # Pine 5 drops the remainder of 47 / 3 only between two constants; an input kept it, and so does nz(47).
        found = code('lookback = input.int(47, "Lookback", minval=30, maxval=100)\nthird = close * lookback / 3\n'
                     'n = input(14, "Plain")\nk = input.int(defval=-3, title="K",\n     minval=-10)\n' + ENTRY)
        self.assertIn("m1_lookback = nz(47)\nm1_third = close * m1_lookback / 3", found)
        self.assertIn("m1_n = nz(14)", found)
        self.assertIn("m1_k = nz(-3)\n", found)

    def test_a_decimal_setting_written_as_a_whole_number_stays_a_decimal(self):
        found = code('pv = input.float(100, "Point Value ($)")\nstop = input.int(450, "Stop ($)")\nmult = input.float(1.5, "M")\n'
                     'low_end = input.float(defval=-2, title="L")\nodd = input.float(2 * 3, "O")\nj = input(2.5, "J")\n'
                     "dist = stop / pv\n" + ENTRY)
        self.assertIn("m1_pv = 100.0\nm1_stop = nz(450)\nm1_mult = 1.5\nm1_low_end = -2.0\nm1_odd = float(2 * 3)\nm1_j = 2.5\n"
                      "m1_dist = m1_stop / m1_pv", found)

    def test_other_settings_become_their_default_as_written(self):
        found = code('on = input.bool(true, "On")\nkind = input.string("EMA", "Kind", options=["EMA", "SMA"])\n'
                     'tint = input.color(color.rgb(1, 2, 3), "Tint", group="Look (all)")\nsrc = input.source(close, "Source")\n'
                     'tf = input.timeframe("240", "Chart")\nhours = input.session("0930-1600", "Hours")\n'
                     'e = ta.ema(src, input.int(20, "Inline")) / 2\n' + ENTRY)
        self.assertIn('m1_on = true\nm1_kind = "EMA"\nm1_tint = color.rgb(1, 2, 3)\nm1_src = close\nm1_tf = "240"\n'
                      'm1_hours = "0930-1600"\nm1_e = ta.ema(m1_src, nz(20)) / 2', found)

    def test_the_block_has_no_input_left_and_counts_them(self):
        block = cs.member_block(member('a = input.int(1, "A")\nb = input.float(2, "B")\nc = input.bool(false, "C")\n' + ENTRY), 1)
        self.assertNotIn("input", block["code"])
        self.assertEqual(block["dropped"]["inputs"], 3)

    def test_an_input_without_a_default_is_refused(self):
        self.assertIn("no default value", refusal(member('a = input.int(title="A")\n' + ENTRY)))


class StrategyValueTests(unittest.TestCase):
    BODY = '''long_stop = strategy.position_size > 0 ? strategy.position_avg_price - 5 : close - 5
pnl = strategy.openprofit + strategy.netprofit
var int last_exit = -1000
if strategy.closedtrades > 0 and strategy.closedtrades.exit_bar_index(strategy.closedtrades - 1) > last_exit
    last_exit := strategy.closedtrades.exit_bar_index(strategy.closedtrades - 1)
lost = strategy.closedtrades.profit(strategy.closedtrades - 1) < 0
left = strategy.closedtrades.exit_time(
     strategy.closedtrades - 1)
open_now = strategy.opentrades
side = strategy.position_size[1] > 0 ? strategy.long : strategy.short
if bar_index - last_exit > 5 and strategy.position_size == 0 and not lost
    strategy.entry("Long", strategy.long)
'''

    def test_each_strategy_value_reads_as_if_no_trade_was_ever_taken(self):
        found = code(self.BODY)
        for expected in ("m1_long_stop = cf1_pos > 0 ? cf1_avg - 5 : close - 5", "m1_pnl = cf1_zero + cf1_zero",
                         "if cf1_cnt > 0 and cf1_nai > m1_last_exit", "    m1_last_exit := cf1_nai", "m1_lost = cf1_nap < 0",
                         "m1_left = cf1_nai\n", "m1_open_now = cf1_cnt",
                         "m1_side = cf1_pos[1] > 0 ? strategy.long : strategy.short",
                         "if bar_index - m1_last_exit > 5 and cf1_pos == 0 and not m1_lost"):
            self.assertIn(expected, found)
        self.assertNotIn("strategy.position", found)
        self.assertNotIn("strategy.closedtrades", found)

    def test_the_values_are_declared_first_in_a_fixed_order_and_only_when_used(self):
        self.assertEqual(lines(self.BODY)[:6], ["int cf1_sig = 0", "float cf1_pos = 0.0", "float cf1_avg = na",
                                                "float cf1_zero = 0.0", "int cf1_cnt = 0", "int cf1_nai = na"])
        self.assertEqual(lines("flat = strategy.position_size == 0\n" + ENTRY, 3)[:3],
                         ["int cf3_sig = 0", "float cf3_pos = 0.0", "m3_flat = cf3_pos == 0"])
        self.assertEqual(lines(ENTRY)[:2], ["int cf1_sig = 0", "if close > open"])


class EntryTests(unittest.TestCase):
    def test_a_long_entry_sets_the_signal_to_one_and_a_short_entry_to_minus_one(self):
        found = code('if close > open\n    strategy.entry("Long", strategy.long)\nelse if close < open\n'
                     '    strategy.entry(id="Short", direction=strategy.short, comment="s")\n', 4)
        self.assertEqual(found, "int cf4_sig = 0\nif close > open\n    cf4_sig := 1\nelse if close < open\n    cf4_sig := -1")

    def test_an_entry_with_its_own_condition_sets_the_signal_only_when_it_holds(self):
        found = code('ok = close > open\nstrategy.entry("Long", strategy.long, when=ok and\n     volume > 0)\n')
        self.assertIn("cf1_sig := (m1_ok and volume > 0) ? 1 : cf1_sig", found)

    def test_the_block_says_what_it_holds(self):
        block = cs.member_block(member(ENTRY), 2)
        self.assertEqual(set(block), {"code", "signal", "prefix", "max_bars_back", "lines", "dropped", "on_close"})
        self.assertEqual((block["signal"], block["prefix"], block["max_bars_back"], block["on_close"]), ("cf2_sig", "m2_", 500, True))
        self.assertEqual(block["lines"], len(block["code"].splitlines()))
        late = cs.member_block('//@version=5\nstrategy("Next open",\n  overlay=true, process_orders_on_close=false)\n' + ENTRY, 1)
        self.assertEqual((late["max_bars_back"], late["on_close"]), (None, False))


class RemovalTests(unittest.TestCase):
    def test_exits_closes_and_cancels_are_taken_out(self):
        block = cs.member_block(member('if close > open\n    strategy.entry("Long", strategy.long)\n'
                                       '    strategy.exit("XL", "Long", stop=low,\n         limit=high)\n'
                                       'if close < open\n    strategy.cancel("Long")\n    strategy.entry("Short", strategy.short)\n'
                                       '    strategy.cancel_all()\nstrategy.close("Long", comment="c")\nstrategy.close_all()\n'), 1)
        self.assertEqual(block["code"], "int cf1_sig = 0\nif close > open\n    cf1_sig := 1\nif close < open\n    cf1_sig := -1")
        self.assertEqual(block["dropped"]["orders"], 5)

    def test_a_block_is_never_left_empty(self):
        found = code('in_session = hour(time) < 16\nif not in_session\n    strategy.close_all(comment="Session")\n'
                     "if strategy.position_size != 0\n    if strategy.openprofit <= -100\n        strategy.close_all()\n"
                     'if close > open\n    strategy.entry("Long", strategy.long)\nelse\n    strategy.cancel_all()\n')
        self.assertIn("if not m1_in_session\n    int cf1_skip1 = 0\n", found)
        self.assertIn("if cf1_pos != 0\n    if cf1_zero <= -100\n        int cf1_skip2 = 0\n", found)
        self.assertTrue(found.endswith("if close > open\n    cf1_sig := 1\nelse\n    int cf1_skip3 = 0"))
        self.assertEqual(tv_problems(cs.probe_script(cs.member_block(member(
            'if close > open\n    strategy.entry("Long", strategy.long)\nelse\n    strategy.cancel_all()\n'), 1))), [])

    def test_a_function_keeps_a_last_statement(self):
        found = code("closer() =>\n    x = 1\n    strategy.close_all()\ncloser()\n" + ENTRY)
        self.assertIn("m1_closer() =>\n    m1_x = 1\n    int cf1_skip1 = 0\nm1_closer()", found)

    def test_tradingviews_one_side_rule_takes_the_other_sides_signal_out(self):
        body = ('if close > open\n    strategy.entry("Long", strategy.long)\nif close < open\n    strategy.entry("Short", strategy.short)\n'
                "strategy.risk.allow_entry_in(strategy.direction.{side})\n")
        self.assertEqual(code(body.format(side="long")),
                         "int cf1_sig = 0\nif close > open\n    cf1_sig := 1\nif close < open\n    int cf1_skip1 = 0")
        self.assertEqual(code(body.format(side="short")),
                         "int cf1_sig = 0\nif close > open\n    int cf1_skip1 = 0\nif close < open\n    cf1_sig := -1")
        self.assertIn("cf1_sig := 1", code(body.format(side="all")))
        self.assertIn("cf1_sig := -1", code(body.format(side="all")))
        named = body.replace("allow_entry_in(strategy", "allow_entry_in(value = strategy").format(side="short")
        self.assertEqual(code(named), code(body.format(side="short")))
        self.assertIn("works its side out", refusal(member("side = strategy.direction.long\n" + ENTRY + "strategy.risk.allow_entry_in(side)\n")))


class DrawingTests(unittest.TestCase):
    BODY = '''ma = ta.sma(close, 10)
p1 = plot(ma, "MA")
p2 = plot(close)
fill(p1, p2, color=color.new(color.blue, 90))
plotshape(close > ma, "up", shape.triangleup)
bgcolor(close > ma ? color.green : na)
barcolor(color.gray)
h = hline(1)
hline(0)
alertcondition(close > ma, "x", "y")
var table panel = table.new(position.top_right, 1, 1)
tbl = table.new(position.top_right, 1, 1)
var label lbl = na
label mark = close > ma ? label.new(bar_index, high, "x") : na
var array<box> boxes = array.new<box>()
box b = box.new(bar_index, high, bar_index + 1, low)
array.push(boxes, b)
if array.size(boxes) > 50
    box.delete(array.shift(boxes))
if barstate.islast
    table.cell(panel, 0, 0, "x")
    lbl := label.new(bar_index, high,
         "hi")
    lbl.set_text("there")
    label.set_xy(lbl, bar_index, high)
    line.new(bar_index, low, bar_index + 1, low)
    log.info("done")
    alert("x")
if close > ma
    label.delete(lbl[1])
    strategy.entry("Long", strategy.long)
'''

    def test_drawings_and_alerts_are_taken_out(self):
        block = cs.member_block(member(self.BODY), 1)
        self.assertEqual(block["code"].splitlines(), [
            "int cf1_sig = 0",
            "m1_ma = ta.sma(close, 10)",
            "var table m1_panel = na",
            "table m1_tbl = na",
            "var label m1_lbl = na",
            "label m1_mark = na",
            "var array<box> m1_boxes = array.new<box>()",
            "box m1_b = na",
            "array.push(m1_boxes, m1_b)",
            "if array.size(m1_boxes) > 50",
            "    box.delete(array.shift(m1_boxes))",
            "if barstate.islast",
            "    int cf1_skip1 = 0",
            "if close > m1_ma",
            "    cf1_sig := 1",
        ])
        self.assertEqual(tv_problems(cs.probe_script(block)), [])

    def test_a_drawing_inside_another_statement_is_left(self):
        found = code("var array<label> marks = array.new<label>()\nif close > open\n    array.push(marks, label.new(bar_index, high, \"x\"))\n" + ENTRY)
        self.assertIn('    array.push(m1_marks, label.new(bar_index, high, "x"))', found)

    def test_a_value_read_back_from_a_drawing_is_refused(self):
        said = refusal(member("var line level = line.new(bar_index, high, bar_index + 1, high)\n"
                              'if close > line.get_price(level, bar_index)\n    strategy.entry("Long", strategy.long)\n'))
        self.assertIn("reads a value back from a drawing (line.get_price)", said)


class RefusalTests(unittest.TestCase):
    def test_only_version_five_is_carried(self):
        self.assertIn("is Pine version 6", refusal('//@version=6\nstrategy("x")\n' + ENTRY))
        self.assertIn("has no //@version line", refusal('strategy("x")\n' + ENTRY))

    def test_libraries_methods_and_tick_values_are_refused(self):
        self.assertIn("imports a library", refusal(member("import TradingView/ta/7 as tv\n" + ENTRY)))
        self.assertIn("declares a method", refusal(member("method double(float x) => x * 2\n" + ENTRY)))
        self.assertIn("varip", refusal(member("varip int n = 0\n" + ENTRY)))

    def test_an_entry_that_is_not_one_plain_signal_is_refused(self):
        self.assertIn("strategy.order", refusal(member('if close > open\n    strategy.order("L", strategy.long)\n')))
        self.assertIn("works its direction out", refusal(member('dir = close > open ? strategy.long : strategy.short\nstrategy.entry("Go", dir)\n')))
        self.assertIn("waits at a price (stop=)", refusal(member('strategy.entry("L", strategy.long, stop=high)\n')))
        self.assertIn("waits at a price (limit=)", refusal(member('strategy.entry("L", strategy.long, limit=low)\n')))
        self.assertIn("limit or stop price", refusal(member('strategy.entry("L", strategy.long, 1, low)\n')))
        self.assertIn("inside a function", refusal(member('go() =>\n    strategy.entry("L", strategy.long)\ngo()\n')))
        self.assertIn("shares its statement", refusal(member('go() => strategy.entry("L", strategy.long)\ngo()\n')))
        self.assertIn("shares its statement", refusal(member('switch\n    close > open => strategy.entry("L", strategy.long)\n')))

    def test_a_strategy_value_without_a_flat_reading_is_refused(self):
        self.assertIn("reads strategy.equity", refusal(member("eq = strategy.equity\n" + ENTRY)))
        self.assertIn("strategy.close_all is used inside another statement", refusal(member(ENTRY + "switch\n    close < open => strategy.close_all()\n")))
        self.assertIn("strategy.risk.max_drawdown is used inside another statement",
                      refusal(member(ENTRY + "x = strategy.risk.max_drawdown(5, strategy.cash)\n")))

    def test_a_script_without_a_strategy_or_without_an_entry_is_refused(self):
        self.assertIn("no strategy() declaration", refusal('//@version=5\nindicator("x")\nplot(close)\n'))
        self.assertIn("no strategy.entry", refusal(member("x = close\n")))
        self.assertIn("no strategy.entry", refusal(member('if close > open\n    strategy.entry("S", strategy.short)\n'
                                                          "strategy.risk.allow_entry_in(strategy.direction.long)\n")))

    def test_a_script_wide_name_that_pine_owns_is_refused(self):
        self.assertIn('declares its own "close"', refusal(member("close = 5\n" + ENTRY)))
        self.assertIn('declares its own "nz"', refusal(member("nz(x) => x\n" + ENTRY)))


class ProbeTests(unittest.TestCase):
    def test_the_probe_plots_the_signal_hidden_under_its_title(self):
        block = cs.member_block(CROSS, 3)
        probe = cs.probe_script(block)
        rows = probe.splitlines()
        self.assertEqual(rows[0], "//@version=5")
        self.assertTrue(rows[1].startswith('strategy("Confluence probe", overlay=true, initial_capital=50000, default_qty_type=strategy.fixed, '
                                           "default_qty_value=1, pyramiding=0, process_orders_on_close=true, calc_on_every_tick=false, "))
        self.assertTrue(rows[1].endswith("commission_value=5.50, slippage=1, max_bars_back=500)"))
        self.assertEqual(rows[-1], 'plot(cf3_sig, "Signal 3", display=display.none)')
        self.assertEqual(cs.PLOT_SIGNAL.format(n=3), "Signal 3")
        self.assertIn(block["code"], probe)
        self.assertNotIn("strategy.entry", probe)
        self.assertEqual(tv_problems(probe), [])

    def test_no_lookback_is_written_when_the_member_set_none(self):
        block = cs.member_block('//@version=5\nstrategy("Plain", overlay=true)\n' + ENTRY, 1)
        self.assertIn("slippage=1)\n", cs.probe_script(block))


class ChecklistTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.blocks = [cs.member_block(CROSS, 1), cs.member_block(MIDDLE, 2)]
        cls.names = ['EMA cross (fast) "v2"', "Middle line strategy (new)"]

    def script(self, **changes) -> str:
        settings = {"need": 2, "window": 3, "stop": 100, "target": 150}
        settings.update(changes)
        return cs.checklist_script("Confluence ES 5m 2 of 2 EMA cross (fast) + Middle line", "EMA cross (fast), Middle line",
                                   self.blocks, self.names, "ES", **settings)

    def test_the_fill_holds_the_inputs_the_members_the_count_and_the_two_signals(self):
        fill = cs.checklist_fill(self.blocks, self.names, 2, 3)
        for expected in ('cf_need   = input.int(2, "Signals that must agree", minval=1, maxval=2)',
                         'cf_window = input.int(3, "Bars a signal stays good", minval=1, maxval=50)',
                         'cf_use_1  = input.bool(true, "Use signal 1: EMA cross fast v2")',
                         'cf_use_2  = input.bool(true, "Use signal 2: Middle line strategy new")',
                         "// Signal 1: EMA cross fast v2",
                         "var int cf_dir_1 = 0\nvar int cf_dir_2 = 0\nvar int cf_age_1 = 1000000\nvar int cf_age_2 = 1000000\n",
                         "bool cf_break = not na(time[1]) and time - time[1] - (time_close - time) > 30 * 60 * 1000\n"
                         "if cf_break\n    cf_age_1 := 1000000\n    cf_age_2 := 1000000\n",
                         "if cf2_sig != 0\n    cf_dir_2 := cf2_sig\n    cf_age_2 := 0\n"
                         "else\n    cf_age_2 := cf_age_2 + 1\nint cf_on_2 = cf_use_2 and cf_age_2 < cf_window ? cf_dir_2 : 0",
                         "int cf_longs  = (cf_on_1 > 0 ? 1 : 0) + (cf_on_2 > 0 ? 1 : 0)",
                         "int cf_shorts = (cf_on_1 < 0 ? 1 : 0) + (cf_on_2 < 0 ? 1 : 0)",
                         "bool cf_long_ok  = cf_longs >= cf_need and cf_shorts == 0",
                         "bool long_signal  = cf_long_ok and not cf_long_ok[1]",
                         "bool short_signal = cf_short_ok and not cf_short_ok[1]",
                         'plot(cf1_sig, "Signal 1", display=display.none)', 'plot(cf2_sig, "Signal 2", display=display.none)',
                         'plot(cf_longs, "Agree long", display=display.none)', 'plot(cf_shorts, "Agree short", display=display.none)',
                         "if barstate.islast\n    table.cell(cf_table, 0, 0,"):
            self.assertIn(expected, fill)
        self.assertIn(self.blocks[0]["code"], fill)
        self.assertIn(self.blocks[1]["code"], fill)
        # A comment that holds "strategy (" stops the engine's run, so a name loses its brackets.
        self.assertFalse(any(re.search(r"strategy\s*\(", row) for row in fill.splitlines() if row.startswith("//")))
        self.assertIn("// Signal 2: Middle line strategy new", fill)

    def test_a_long_name_is_cut_in_the_input_title(self):
        fill = cs.checklist_fill(self.blocks, ["A" * 80, "B"], 1, 1)
        self.assertIn(f'"Use signal 1: {"A" * 60}")', fill)

    def test_a_checklist_needs_two_to_four_different_members_and_sane_numbers(self):
        with self.assertRaises(ValueError):
            cs.checklist_fill(self.blocks[:1], self.names[:1], 1, 1)
        with self.assertRaises(ValueError):
            cs.checklist_fill([cs.member_block(CROSS, number) for number in range(1, 6)], list("abcde"), 2, 1)
        with self.assertRaises(ValueError):
            cs.checklist_fill([self.blocks[0], self.blocks[0]], self.names, 2, 1)
        with self.assertRaises(ValueError):
            cs.checklist_fill(self.blocks, self.names, 3, 1)
        with self.assertRaises(ValueError):
            cs.checklist_fill(self.blocks, self.names, 2, 0)
        with self.assertRaises(ValueError):
            self.script(side="sideways")

    def test_the_script_is_the_desks_template_with_the_stop_the_target_and_the_lookback(self):
        from futuresfund import creation_template
        from futuresfund.strategy_team import DAILY_CLOSE

        text = self.script()
        rows = text.splitlines()
        self.assertEqual(rows[0], "//@version=5")
        self.assertEqual(rows[1], "// Built from: EMA cross fast , Middle line")
        self.assertTrue(rows[2].startswith('strategy("Confluence ES 5m 2 of 2 EMA cross fast + Middle line", overlay=true, initial_capital=50000, '))
        for expected in ("max_bars_back=500", "commission_value=5.50", "slippage=1", "process_orders_on_close=true"):
            self.assertIn(expected, rows[2])
        self.assertIn('stop_dollars      = input.int(100, "Stop ($)"', text)
        self.assertIn('tp_dollars        = input.int(150, "Take Profit ($)"', text)
        self.assertIn(creation_template.ENTRIES, text)
        self.assertTrue(text.endswith(DAILY_CLOSE + "\n"))
        self.assertEqual(creation_template.fill_of(text), cs.checklist_fill(self.blocks, self.names, 2, 3))

    def test_the_desk_and_tradingviews_rules_take_the_script_as_it_is(self):
        from futuresfund import strategy_team

        for side in ("both", "short", "trend"):
            with self.subTest(side=side):
                text = self.script(side=side, trend={"indicator": "ema_slope", "timeframe": "1h", "length": 20, "hold": 3})
                self.assertEqual(strategy_team.prepare_backtest(text, "ES"), text)
                self.assertEqual(strategy_team.pine_problems(text), [])
                self.assertEqual(tv_problems(text), [])

    def test_a_stop_the_desk_would_change_is_refused_and_not_written_differently(self):
        # The desk lowers a stop that is not under the take profit, and holds it inside the input's limits.
        with self.assertRaises(ValueError):
            self.script(stop=300, target=200)
        with self.assertRaises(ValueError):
            self.script(stop=900000, target=1000000)
        self.assertIn('stop_dollars      = input.int(125, "Stop ($)"', self.script(stop=125.0, target=250.4))
        self.assertIn('tp_dollars        = input.int(250, "Take Profit ($)"', self.script(stop=125.0, target=250.4))

    def test_a_side_puts_the_desk_side_switch_on_the_checklists_own_entries(self):
        from futuresfund import side_switch

        self.assertFalse(side_switch.has(self.script()))
        short = self.script(side="short")
        self.assertEqual(side_switch.side_in(short), "short")
        self.assertIn('        if desk_short_ok\n            strategy.entry("Short", strategy.short)', short)
        trend = self.script(side="trend", trend={"indicator": "supertrend", "timeframe": "1D", "length": 10, "hold": 2})
        self.assertEqual(side_switch.side_in(trend), "trend")
        self.assertIn('desk_trend_ind = input.string("Supertrend"', trend)


class EnginesAgreeTests(unittest.TestCase):
    """Shapes the desk's engine runs and TradingView reads differently are refused (found on library scripts)."""

    def test_a_name_that_is_set_and_never_declared_is_refused(self):
        said = refusal(member("if close > open\n    entry_price := close\n    strategy.entry(\"Long\", strategy.long)\n"))
        self.assertIn('sets "entry_price" and never declares it', said)
        # Declared first, it is the member's own name.
        self.assertIn("m1_entry_price := close", code("var float entry_price = na\nif close > open\n    entry_price := close\n"
                                                      '    strategy.entry("Long", strategy.long)\n'))

    def test_a_crossover_inside_a_block_is_refused(self):
        said = refusal(member("fast = ta.ema(close, 5)\nslow = ta.ema(close, 20)\nif close > open\n"
                              "    if ta.crossover(fast, slow)\n        strategy.entry(\"Long\", strategy.long)\n"))
        self.assertIn("ta.crossover inside a block", said)
        # On the top line of an if it runs on every bar.
        self.assertIn("if ta.crossover(m1_fast, m1_slow)", code("fast = ta.ema(close, 5)\nslow = ta.ema(close, 20)\n"
                                                                'if ta.crossover(fast, slow)\n    strategy.entry("Long", strategy.long)\n'))

    def test_a_crossover_that_does_not_run_on_every_bar_is_refused_wherever_it_stands(self):
        head = "fast = ta.ema(close, 5)\nslow = ta.ema(close, 20)\n"
        said = refusal(member(head + 'if close > open\n    strategy.entry("Long", strategy.long)\n'
                                     'else if ta.crossunder(fast, slow)\n    strategy.entry("Short", strategy.short)\n'))
        self.assertIn("ta.crossunder in an else test", said)
        said = refusal(member(head + "bool up = close > open ? ta.crossover(fast, slow) : false\n"
                                     'if up\n    strategy.entry("Long", strategy.long)\n'))
        self.assertIn("ta.crossover in one arm of a ?:", said)
        # In front of the "?" it runs on every bar.
        self.assertIn("ta.crossover(m1_fast, m1_slow) ? 1 : 0", code(head + "int up = ta.crossover(fast, slow) ? 1 : 0\n"
                                                                    'if up == 1\n    strategy.entry("Long", strategy.long)\n'))

    def test_a_whole_number_setting_with_its_type_in_front_is_still_a_setting(self):
        said = refusal(member('int look = input.int(31, "Lookback")\navg = ta.sma(close, look / 3)\n'
                              'if close > avg\n    strategy.entry("Long", strategy.long)\n'))
        self.assertIn("divides 31 by 3", said)
        said = refusal(member('look = input.int(31, "Lookback")\nint third = look / 3\navg = ta.sma(close, third)\n'
                              'if close > avg\n    strategy.entry("Long", strategy.long)\n'))
        self.assertIn("a whole-number setting", said)

    def test_a_whole_number_setting_divided_into_a_length_with_a_remainder_is_refused(self):
        setting = 'lookback = input.int(47, "Lookback")\n'
        self.assertIn("divides 47 by 3", refusal(member(setting + "fast = ta.ema(close, math.max(2, lookback / 3))\n" + ENTRY)))
        # Also when the answer is named first and handed over afterwards.
        self.assertIn("ta.* function", refusal(member(setting + "third = lookback / 3\nfast = ta.ema(close, third)\n" + ENTRY)))
        # A division made whole again, one with no remainder, and plain arithmetic all stay.
        self.assertIn("ta.ema(close, int(m1_lookback / 3))", code(setting + "fast = ta.ema(close, int(lookback / 3))\n" + ENTRY))
        self.assertIn("ta.ema(close, m1_lookback / 47)", code(setting + "fast = ta.ema(close, lookback / 47)\n" + ENTRY))
        self.assertIn("m1_part = close * m1_lookback / 3", code(setting + "part = close * lookback / 3\n" + ENTRY))

    def test_a_closed_trades_profit_reads_as_no_value(self):
        found = code('lost = strategy.closedtrades.profit(strategy.closedtrades - 1) < 0\nif not lost\n'
                     '    strategy.entry("Long", strategy.long)\n')
        self.assertIn("float cf1_nap = na", found)
        self.assertIn("m1_lost = cf1_nap < 0", found)


@unittest.skipUnless(shutil.which("node") and (ROOT / ".tools" / "pinets" / "node_modules").is_dir(), "PineTS is not installed here")
class PineTSTests(unittest.TestCase):
    """On PineTS, the engine the desk measures with."""

    @classmethod
    def setUpClass(cls):
        cls.series = bars()

    def probe(self, block: dict) -> list[int]:
        from futuresfund.pinets_engine import run_pinets_plots

        title = cs.PLOT_SIGNAL.format(n=int(block["signal"][2:-4]))
        found = run_pinets_plots(cs.probe_script(block), self.series, "5m", "ES", [title])
        self.assertEqual(found["trades"], [])
        return [int(value or 0) for value in found["plots"][title]]

    def test_a_members_signal_sits_on_every_bar_its_own_script_enters(self):
        from futuresfund.pinets_engine import run_pinets

        signal = self.probe(cs.member_block(CROSS, 1))
        at = {stamp(bar.epoch): index for index, bar in enumerate(self.series)}
        trades = run_pinets(CROSS, self.series, "5m", "ES")
        self.assertGreater(len(trades), 8)
        for trade in trades:
            self.assertEqual(signal[at[trade["entry_time"]]], 1 if trade["side"] == "long" else -1, trade)

    def test_a_whole_number_setting_divides_as_the_input_did(self):
        from futuresfund.pinets_engine import run_pinets

        # 5 / 2 is 2.5 for an input and 2 between two constants: only the first passes "half > 2.2".
        script = HEAD + 'len = input.int(5, "Length")\nhalf = len / 2\nif half > 2.2 and close > open and bar_index % 7 == 0\n' \
                        '    strategy.entry("Long", strategy.long)\n    strategy.exit("XL", "Long", stop=close - 3, limit=close + 3)\n'
        trades = run_pinets(script, self.series, "5m", "ES")
        signal = self.probe(cs.member_block(script, 1))
        self.assertGreater(len(trades), 5)
        self.assertGreater(signal.count(1), 5)
        at = {stamp(bar.epoch): index for index, bar in enumerate(self.series)}
        self.assertTrue(all(signal[at[trade["entry_time"]]] == 1 for trade in trades))

    def test_a_checklists_signals_are_its_members_probes_and_it_enters_where_agreement_starts(self):
        from futuresfund.pinets_engine import run_pinets_plots

        blocks = [cs.member_block(CROSS, 1), cs.member_block(MIDDLE, 2)]
        # The two members signal about six bars apart at each turn of the wave, so a signal stays good for eight.
        need, window = 2, 8
        text = cs.checklist_script("Confluence ES 5m 2 of 2", "EMA cross, Middle line", blocks, ["EMA cross", "Middle line"], "ES",
                                   need=need, window=window, stop=100, target=150)
        found = run_pinets_plots(text, self.series, "5m", "ES", ["Signal 1", "Signal 2", cs.PLOT_LONGS, cs.PLOT_SHORTS])
        signals = [[int(value or 0) for value in found["plots"][title]] for title in ("Signal 1", "Signal 2")]
        # Each member gives the same signal inside the checklist as it does alone.
        self.assertEqual(signals[0], self.probe(blocks[0]))
        self.assertEqual(signals[1], self.probe(blocks[1]))
        self.assertGreater(min(signal.count(1) for signal in signals), 5)
        # The agreement counts follow the rule: a signal stays good for the window.
        longs, shorts = agreement(signals, window)
        self.assertEqual([int(value or 0) for value in found["plots"][cs.PLOT_LONGS]], longs)
        self.assertEqual([int(value or 0) for value in found["plots"][cs.PLOT_SHORTS]], shorts)
        # Every trade was entered on the first bar of an agreement, on its side.
        long_ok = [a >= need and b == 0 for a, b in zip(longs, shorts)]
        short_ok = [b >= need and a == 0 for a, b in zip(longs, shorts)]
        starts = {}
        for index, bar in enumerate(self.series):
            if long_ok[index] and not (index and long_ok[index - 1]):
                starts[stamp(bar.epoch)] = "long"
            if short_ok[index] and not (index and short_ok[index - 1]):
                starts[stamp(bar.epoch)] = "short"
        self.assertGreater(len(found["trades"]), 3)
        self.assertEqual({trade["side"] for trade in found["trades"]}, {"long", "short"})
        for trade in found["trades"]:
            self.assertEqual(starts.get(trade["entry_time"]), trade["side"], trade)
            self.assertIn(trade["exit_signal"], ("XL", "XS", "Open P&L > SL Risk", "Session", "Desk close 16:00"))

    def test_a_break_in_the_bars_ends_every_signals_stay(self):
        from futuresfund import confluence_search
        from futuresfund.pinets_engine import run_pinets_plots

        # The same bars with an hour missing after bar 300: a signal from before it must not agree after it.
        series = [Bar(bar.epoch + (3600 if index >= 300 else 0), bar.o, bar.h, bar.l, bar.c, bar.v) for index, bar in enumerate(self.series)]
        blocks = [cs.member_block(CROSS, 1), cs.member_block(MIDDLE, 2)]
        window = 40
        text = cs.checklist_script("Confluence ES 5m 2 of 2", "EMA cross, Middle line", blocks, ["EMA cross", "Middle line"], "ES",
                                   need=2, window=window, stop=100, target=150)
        found = run_pinets_plots(text, series, "5m", "ES", ["Signal 1", "Signal 2", cs.PLOT_LONGS, cs.PLOT_SHORTS])
        tape = confluence_search.Tape.from_bars(series, "ES", bar_seconds=300)
        self.assertEqual([index for index, cut in enumerate(tape.breaks.tolist()) if cut], [300])
        states = [confluence_search.latch([int(value or 0) for value in found["plots"][title]], window, tape.breaks)
                  for title in ("Signal 1", "Signal 2")]
        longs = [int(states[0][index] > 0) + int(states[1][index] > 0) for index in range(len(series))]
        shorts = [int(states[0][index] < 0) + int(states[1][index] < 0) for index in range(len(series))]
        self.assertEqual([int(value or 0) for value in found["plots"][cs.PLOT_LONGS]], longs)
        self.assertEqual([int(value or 0) for value in found["plots"][cs.PLOT_SHORTS]], shorts)
        # The break did end a stay: without it the count on bar 300 would still hold the signals of before.
        carried = [confluence_search.latch([int(value or 0) for value in found["plots"][title]], window) for title in ("Signal 1", "Signal 2")]
        self.assertNotEqual(int(abs(carried[0][300]) + abs(carried[1][300])), 0)
        self.assertEqual(longs[300] + shorts[300], int(abs(states[0][300]) + abs(states[1][300])))


if __name__ == "__main__":
    unittest.main()
