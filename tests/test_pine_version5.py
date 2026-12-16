"""Pine version 6 scripts written as version 5 (owner, 2026-12-14: "for the scripts that have version=6 replace with
version=5")."""

from __future__ import annotations

import math
import shutil
import unittest
from datetime import datetime, timezone
from pathlib import Path

from futuresfund.backtrader_engine import Bar
from futuresfund.pine_version5 import NotConvertible, as_version_5, to_version_5

ROOT = Path(__file__).resolve().parent.parent

HEAD = '''//@version=6
strategy("Six", overlay=true, initial_capital=50000, default_qty_type=strategy.fixed, default_qty_value=1, pyramiding=0, process_orders_on_close=true, calc_on_every_tick=false, commission_type=strategy.commission.cash_per_contract, commission_value=5.50, slippage=1, margin_long=0, margin_short=0)
'''


def converted(body: str) -> str:
    return to_version_5(HEAD + body)[0]


class DivisionTests(unittest.TestCase):
    def test_the_version_line_reads_five_and_nothing_else_changes_without_a_division(self):
        text, notes = to_version_5(HEAD + "x = close > open\n")
        self.assertEqual(text, HEAD.replace("//@version=6", "//@version=5") + "x = close > open\n")
        self.assertEqual(notes, ["The version line now reads 5."])

    def test_a_whole_number_divisor_becomes_a_decimal(self):
        found = converted("int k = 3\na = k / 2\nb = k / -2\nc = 10 / (k + 1)\nd = close / k\ne = k / -(k + 2)\nf = x / -k\n")
        for line in ("a = k / 2.0", "b = k / -2.0", "c = 10 / float(k + 1)", "d = close / float(k)", "e = k / -float(k + 2)",
                     "f = x / -float(k)"):
            self.assertIn(line + "\n", found)

    def test_a_divisor_that_cannot_be_a_whole_number_constant_is_left_alone(self):
        body = ('pv = input.float(100, "Point")\nfloat f = 2.5\ng = 3.0\na = stop / pv\nb = k / f\nc = k / g\nd = close / close[1]\n'
                "e = k / syminfo.mintick\nh = k / ta.atr(14)\ni = k / 2.5\nj = k / own(3)\n")
        self.assertEqual(converted(body), HEAD.replace("//@version=6", "//@version=5") + body)

    def test_a_math_call_can_be_a_constant_so_it_gets_the_cast(self):
        self.assertIn("a = k / float(math.round(2.6))\n", converted("a = k / math.round(2.6)\n"))
        self.assertIn("b = k / float(int(x))\n", converted("b = k / int(x)\n"))

    def test_comments_and_strings_are_not_touched(self):
        body = 'a = 1 // was 5 / 2\ns = "9 / 3"\n'
        self.assertEqual(converted(body), HEAD.replace("//@version=6", "//@version=5") + body)

    def test_the_notes_say_what_changed(self):
        _text, notes = to_version_5(HEAD + "a = k / 2\nb = k / 4\n")
        self.assertEqual(notes, ["The version line now reads 5.", "2 divisions made decimal, so version 5 keeps the remainder as version 6 does."])

    def test_an_import_is_not_a_division(self):
        body = "import TradingView/ta/7 as tv\na = k / 2\n"
        found = converted(body)
        self.assertIn("import TradingView/ta/7 as tv\n", found)
        self.assertIn("a = k / 2.0\n", found)

    def test_an_argument_with_a_name_is_not_a_declaration(self):
        # "step = 0.5" inside the brackets names an argument; the script's own step is a whole number.
        found = converted('mult = input.float(1.5, "Mult", step = 0.5)\nstep = 3\nbars = 10\na = bars / step\nb = bars / mult\n')
        self.assertIn("a = bars / float(step)\n", found)
        self.assertIn("b = bars / mult\n", found)

    def test_a_name_that_is_a_decimal_in_one_place_only_gets_the_cast(self):
        found = converted("f() =>\n    n = 2.0\n    n\nn = 2\na = 7 / n\n")
        self.assertIn("a = 7 / float(n)\n", found)
        # A decimal number that only starts the value does not make the name a decimal: 2.5 > k ? 3 : 2 is whole.
        self.assertIn("b = 7 / float(m)\n", converted("m = 2.5 > close ? 3 : 2\nb = 7 / m\n"))

    def test_a_call_to_the_scripts_own_function_gets_the_cast(self):
        self.assertIn("a = 7 / float(half(4))\n", converted("half(x) => x\na = 7 / half(4)\n"))

    def test_another_version_comes_back_as_it_is(self):
        five = "//@version=5\nx = 5 / 2\n"
        self.assertEqual(to_version_5(five), (five, []))
        self.assertEqual(to_version_5("x = 5 / 2\n"), ("x = 5 / 2\n", []))


class RefusalTests(unittest.TestCase):
    def refusal(self, body: str) -> str:
        with self.assertRaises(NotConvertible) as raised:
            to_version_5(HEAD + body)
        return str(raised.exception)

    def test_what_version_five_does_not_have_is_refused(self):
        self.assertIn("enum", self.refusal("enum Side\n    long\n    short\n"))
        self.assertIn("negative index", self.refusal("v = arr.get(-1)\n"))
        self.assertIn("negative index", self.refusal("v = array.get(arr, -1)\n"))
        self.assertIn("inside a block", self.refusal('if close > open\n    z = request.security(syminfo.tickerid, "60", close)\n'))
        # At the top of the script a request is fine, and so is an index from the front.
        self.assertIn("//@version=5", converted('z = request.security(syminfo.tickerid, "60", close)\nv = arr.get(0)\n'))

    def test_a_call_that_keeps_history_on_the_right_of_and_or_is_refused(self):
        self.assertIn('"and ... ta.crossover(...)"', self.refusal("x = close > open and ta.crossover(close, open)\n"))
        self.assertIn('"or ... f(...)"', self.refusal("f(x) => ta.ema(x, 5)\nif close > open or f(close) > 1\n    y = 1\n"))
        # Plain comparisons on the right, a call on the left, and a call in a ?: arm all run the same in both versions.
        for body in ("ok = close > open and close[1] > open[1]\n", "ok = ta.crossover(close, open) and close > 5\n",
                     "w = up and down ? ta.ema(close, 5) : 0\n", "ok = a and b\nm = ta.ema(close, 5)\n"):
            self.assertIn("//@version=5", converted(body), body)

    def test_the_right_side_is_followed_onto_the_next_line_inside_brackets(self):
        # Inside brackets the statement goes on however the next line is indented.
        self.assertIn('"and ... ta.crossover(...)"', self.refusal("go = (close > open and\n    ta.crossover(close, open))\n"))
        self.assertIn('"and ... ta.crossover(...)"', self.refusal("go = (close > open and\n     ta.crossover(close, open))\n"))
        # Outside brackets a line indented by four starts the next statement.
        self.assertIn("//@version=5", converted("if a and b\n    m = ta.ema(close, 5)\n"))

    def test_only_a_call_that_just_reads_may_stand_on_the_right(self):
        self.assertIn('"and ... math.sum(...)"', self.refusal("x = close > open and math.sum(volume, 5) > 100\n"))
        self.assertIn('"and ... arr.shift(...)"', self.refusal("x = close > open and arr.shift() > 1\n"))
        self.assertIn('"or ... timeframe.change(...)"', self.refusal('x = close > open or timeframe.change("D")\n'))
        for body in ("x = a and math.abs(close - open) > 1\n", "x = a and not (b > c)\n", "x = a and nz(b) > 0 and not na(c)\n",
                     "x = a and arr.size() > 2\n", 'x = a and str.contains(s, "x")\n',
                     "x = a and strategy.opentrades.entry_price(0) > close\n", "x = a and strategy.position_size > 0\n"):
            self.assertIn("//@version=5", converted(body), body)

    def test_an_item_read_behind_its_guard_is_refused(self):
        # Version 5 reads the item anyway, and TradingView stops the script when it is not there.
        self.assertIn("behind a test of the list", self.refusal("x = arr.size() > 0 and arr.last() > close\n"))
        self.assertIn("behind a test of the list", self.refusal("x = array.size(arr) > 0 and array.get(arr, 0) > close\n"))
        self.assertIn("behind a test of the list", self.refusal("x = i >= 0 and arr.get(i) > close\n"))
        # With no test of the list on the left, the read was never guarded by the and: both versions read it.
        for body in ("x = t == 1 and pv > arr.last()\n", "x = (t == 1 and pv > arr.last()) or (t == -1 and pv < arr.last())\n",
                     "x = close > open and arr.get(0) > 1\n"):
            self.assertIn("//@version=5", converted(body), body)

    def test_a_field_of_an_object_that_may_not_be_there_is_refused(self):
        self.assertIn('sets or tests "z" as na', self.refusal("var Zone z = na\nx = ready and z.top > close\n"))
        self.assertIn('sets or tests "z" as na', self.refusal("z = Zone.new(1.0)\nx = not na(z) and z.top > close\n"))
        self.assertIn('sets or tests "z" as na', self.refusal("z = Zone.new(1.0)\nif gone\n    z := na\nx = ready and z.top > close\n"))
        # An object that is always there, and a field tested for na (the object itself is there), convert.
        for body in ("var z = Zone.new(na, na)\nx = flipped and not na(z.top) and z.top > close\n",
                     "for p in pools\n    if p.dir > 0 and high > p.level\n        y = 1\n"):
            self.assertIn("//@version=5", converted(body), body)

    def test_a_script_that_cannot_be_converted_keeps_its_version_where_the_desk_prepares_it(self):
        bad = HEAD + "x = close > open and ta.crossover(close, open)\n"
        self.assertEqual(as_version_5(bad), bad)
        self.assertIn("//@version=5", as_version_5(HEAD + "x = close > open\n"))


class DeskTests(unittest.TestCase):
    SCRIPT = HEAD + '''int span = 5
half = span / 2
if close > open and bar_index % 7 == 0
    strategy.entry("Long", strategy.long)
    strategy.exit("XL", "Long", stop=close - half, limit=close + half)
'''

    def test_every_copy_the_desk_prepares_is_version_five(self):
        from futuresfund.strategy_team import prepare_backtest

        prepared = prepare_backtest(self.SCRIPT, "ES")
        self.assertIn("//@version=5", prepared)
        self.assertNotIn("//@version=6", prepared)
        self.assertIn("half = span / 2.0", prepared)
        # Preparing it again changes nothing more.
        self.assertEqual(prepare_backtest(prepared, "ES"), prepared)

    def test_a_version_five_script_is_prepared_as_before(self):
        from futuresfund.strategy_team import prepare_backtest

        five = self.SCRIPT.replace("//@version=6", "//@version=5")
        self.assertIn("half = span / 2\n", prepare_backtest(five, "ES"))


def bars(count: int = 500) -> list[Bar]:
    start = int(datetime(2026, 11, 2, 14, 0, tzinfo=timezone.utc).timestamp())
    out, price = [], 6000.0
    for index in range(count):
        close = price + math.sin(index / 7.0) * 6.0 + (2.0 if index % 5 == 0 else -0.5)
        out.append(Bar(start + index * 300, price, max(price, close) + 1.5, min(price, close) - 1.5, close, 100.0 + index % 9))
        price = close
    return out


@unittest.skipUnless(shutil.which("node") and (ROOT / ".tools" / "pinets" / "node_modules").is_dir(), "PineTS is not installed here")
class EngineTests(unittest.TestCase):
    SCRIPT = HEAD + '''int span = 5
half = span / 2
if half > 2.2 and close > open and bar_index % 7 == 0 and strategy.position_size == 0
    strategy.entry("Long", strategy.long)
    strategy.exit("XL", "Long", stop=close - 3, limit=close + 3)
'''

    def test_the_converted_script_takes_the_version_six_scripts_trades(self):
        from futuresfund.pinets_engine import run_pinets

        series = bars()
        six = run_pinets(self.SCRIPT, series, "5m", "ES")
        five = run_pinets(to_version_5(self.SCRIPT)[0], series, "5m", "ES")
        self.assertGreater(len(six), 5)
        self.assertEqual(five, six)
        # The version line alone is not enough: 5 / 2 would be 2, and "half > 2.2" would never hold.
        self.assertEqual(run_pinets(self.SCRIPT.replace("//@version=6", "//@version=5"), series, "5m", "ES"), [])


if __name__ == "__main__":
    unittest.main()
