"""Created strategies are written into the desk's template (owner, 2026-12-04)."""

import re
import unittest

from futuresfund import creation_template as ct, strategy_team as st
from futuresfund.delta_core import has_core
from futuresfund.research_rules import chart_root, risk_problems

FILL = '''profile_lookback = input.int(60, "Profile Lookback", minval=10, maxval=300)
profile_rows = input.int(24, "Profile Rows", minval=6, maxval=60)
delta_min = input.float(20, "POC Delta Min (%)", minval=0, maxval=100)
ema_len = input.int(50, "Trend EMA", minval=5, maxval=400)
cooldown = input.int(6, "Cooldown Bars", minval=0, maxval=100)
hi = ta.highest(high, profile_lookback)
lo = ta.lowest(low, profile_lookback)
step = (hi - lo) / profile_rows
vol_up = array.new_float(profile_rows, 0.0)
vol_dn = array.new_float(profile_rows, 0.0)
if step > 0
    for i = 0 to profile_lookback - 1
        row = math.min(profile_rows - 1, math.max(0, int((close[i] - lo) / step)))
        if close[i] >= open[i]
            array.set(vol_up, row, array.get(vol_up, row) + volume[i])
        else
            array.set(vol_dn, row, array.get(vol_dn, row) + volume[i])
poc_row = 0
poc_vol = 0.0
for r = 0 to profile_rows - 1
    tot = array.get(vol_up, r) + array.get(vol_dn, r)
    if tot > poc_vol
        poc_vol := tot
        poc_row := r
poc_delta = poc_vol > 0 ? (array.get(vol_up, poc_row) - array.get(vol_dn, poc_row)) / poc_vol * 100 : 0.0
poc_top = lo + (poc_row + 1) * step
poc_bot = lo + poc_row * step
trend = ta.ema(close, ema_len)
var int last_signal = -1000
ready = bar_index - last_signal > cooldown
long_signal = ready and close > poc_top and close[1] <= poc_top and poc_delta >= delta_min and close > trend
short_signal = ready and close < poc_bot and close[1] >= poc_bot and poc_delta <= -delta_min and close < trend
if long_signal or short_signal
    last_signal := bar_index'''


def _reply(body, extra=""):
    return f"Title: SI 15m POC Delta Trend Breakout\nBuilt from: Golden NQ 5 min strat\n```pine\n{extra}{body}\n```"


class TemplateTests(unittest.TestCase):
    def test_the_desk_parts_taken_out_of_a_reply_and_the_script_passes_the_checker(self):
        extra = '//@version=5\nstrategy("x", overlay=true,\n  initial_capital=50000)\npv = input.float(5000, "Point Value ($)")\n'
        built = ct.build(_reply(FILL, extra), "SI", "15-minute")
        self.assertEqual(built["problems"], [])
        self.assertEqual(built["dropped"], ["the version line", "strategy()", "pv"])
        self.assertEqual(built["source"].count("//@version"), 1)
        self.assertEqual(len(re.findall(r"(?m)^pv\s*=", built["source"])), 1)
        with chart_root("SI"):
            fixed = st.repair_pine(built["source"])
            self.assertEqual(st.pine_problems(fixed), [])
        self.assertEqual(fixed.strip(), built["source"].strip())
        self.assertTrue(has_core(fixed))
        self.assertIn('strategy("SI 15m POC Delta Trend Breakout"', fixed)

    def test_a_reply_without_code_or_signals_is_sent_back_with_the_reason(self):
        self.assertIn("no code", ct.build("I could not write it.", "SI", "15-minute")["problems"][0])
        problems = ct.build(_reply("x = close"), "SI", "15-minute")["problems"]
        self.assertTrue(any("long_signal" in p for p in problems))
        entry = ct.build(_reply(FILL + '\nif long_signal\n    strategy.entry("L", strategy.long)'), "SI", "15-minute")
        self.assertTrue(any("orders" in p for p in entry["problems"]))

    def test_the_prompt_shows_the_template_and_the_library_scripts(self):
        example = {"file": "Golden NQ 5 min strat.txt", "root": "NQ", "timeframe": "5m", "net_profit": 365662.0,
                   "win_rate": 43.19, "profit_factor": 1.5, "source": "x = close"}
        prompt = ct.fill_prompt("SI", "15-minute", examples=[example])
        self.assertIn("YOUR PART", prompt)
        self.assertIn("long_signal", prompt)
        self.assertIn("Golden NQ 5 min strat.txt", prompt)
        self.assertIn("$365,662", prompt)
        again = ct.fill_prompt("SI", "15-minute", examples=[], problems="long_signal is not declared.", previous="x = close")
        self.assertIn("sent back: long_signal is not declared.", again)

    def test_a_library_script_is_shown_without_its_header_orders_or_drawings(self):
        text = ('//@version=5\nstrategy("A", overlay=true,\n  initial_capital=1)\nlen = input.int(5, "L")\n'
                'pv = input.float(20, "PV")\nplot(close)\nstrategy.entry("L", strategy.long)\nsig = close > ta.sma(close, len)\n')
        shown = ct.condensed(text)
        self.assertEqual(shown, 'len = input.int(5, "L")\nsig = close > ta.sma(close, len)')


class SilverTickTests(unittest.TestCase):
    def test_a_500_dollar_stop_on_silver_is_more_than_one_tick(self):
        source = 'pv = input.float(5000, "Point Value ($)")\nstop_dollars = input.int(500, "Stop ($)", minval=10, maxval=3000)\n'
        with chart_root("SI"):
            self.assertEqual(risk_problems(source), [])
        with chart_root("ES"):
            self.assertTrue(risk_problems(source))


if __name__ == "__main__":
    unittest.main()
