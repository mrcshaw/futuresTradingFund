"""Desk entry filters: on/off switches the researchers may turn on, each with values they may change."""

import unittest

from futuresfund import entry_filters
from futuresfund.strategy import _apply_inputs

SCRIPT = (
    '//@version=6\n'
    'strategy("Filtered", overlay=true, initial_capital=50000, default_qty_type=strategy.fixed, default_qty_value=1)\n'
    'fast = input.int(9, "Fast")\n'
    'side = close > open ? strategy.long : strategy.short\n'
    'if ta.crossover(close, ta.sma(close, fast))\n'
    '    strategy.entry("L", strategy.long)\n'
    'if ta.crossunder(close, ta.sma(close, fast))\n'
    '    strategy.entry("S", strategy.short, qty=1,\n'
    '         comment="short")\n'
    'if barstate.isfirst\n'
    '    strategy.entry("D", side)\n'
    '    strategy.entry(id="N", direction=strategy.short)\n'
)


class EntryFilterTests(unittest.TestCase):
    def test_every_switch_starts_off(self):
        text = entry_filters.add_entry_filters(SCRIPT)
        for switch in entry_filters.SWITCHES:
            self.assertIn(f'{switch} = input.bool(false,', text)

    def test_each_entry_is_guarded_by_its_direction(self):
        text = entry_filters.add_entry_filters(SCRIPT)
        self.assertIn('if flt_long_ok\n        if flt_wait_on', text)
        self.assertIn('        else\n            strategy.entry("L", strategy.long)', text)
        self.assertIn('        else\n            strategy.entry("S", strategy.short, qty=1,\n                 comment="short")', text)
        self.assertIn('if ((side) == strategy.long ? flt_long_ok : flt_short_ok)\n        if flt_wait_on', text)
        self.assertIn('flt_wait_dir := ((side) == strategy.long ? 1 : -1)', text)
        self.assertIn('flt_wait_id := "N"', text)

    def test_the_wait_switch_holds_the_entry_and_enters_later_in_its_direction(self):
        text = entry_filters.add_entry_filters(SCRIPT)
        self.assertIn('flt_wait_id := "L"\n                flt_wait_dir := 1\n                flt_wait_bar := bar_index', text)
        self.assertIn("if flt_wait_dir != 1", text)
        self.assertTrue(text.rstrip().endswith("flt_wait_dir := 0"))
        self.assertIn("strategy.entry(flt_wait_id, flt_wait_dir > 0 ? strategy.long : strategy.short)", text)

    def test_an_entry_inside_a_function_only_gets_the_guard(self):
        source = '//@version=6\nstrategy("F")\ngo() =>\n    if close > open\n        strategy.entry("L", strategy.long)\ngo()\n'
        text = entry_filters.add_entry_filters(source)
        self.assertIn('        if flt_long_ok\n            strategy.entry("L", strategy.long)', text)
        self.assertNotIn("flt_wait_id :=", text)

    def test_wait_off_trades_as_written_and_wait_on_enters_later(self):
        import math

        from futuresfund.backtrader_engine import Bar
        from futuresfund.pine_runtime import run_pine

        source = (
            '//@version=6\nstrategy("W", overlay=true)\n'
            'if ta.crossover(close, ta.sma(close, 5))\n    strategy.entry("L", strategy.long)\n'
            'if ta.crossunder(close, ta.sma(close, 5))\n    strategy.close("L")\n'
        )
        bars = [Bar(1_700_003_600 + k * 300, 100 + math.sin(k / 3) * 5, 101 + math.sin(k / 3) * 5, 99 + math.sin(k / 3) * 5,
                    100 + math.sin(k / 2.7) * 5, 10) for k in range(150)]
        written = run_pine(source, bars, root="ES", timeframe="5m")
        filtered = entry_filters.add_entry_filters(source)
        self.assertEqual([t["entry_time"] for t in run_pine(filtered, bars, root="ES", timeframe="5m")], [t["entry_time"] for t in written])
        waited = run_pine(_apply_inputs(filtered, {"flt_wait_on": True, "flt_wait_bars": 1}), bars, root="ES", timeframe="5m")
        self.assertTrue(written and waited)
        self.assertGreater(waited[0]["entry_ms"], written[0]["entry_ms"])

    def test_the_block_comes_before_the_entries_and_only_once(self):
        text = entry_filters.add_entry_filters(SCRIPT)
        self.assertLess(text.index("flt_long_ok ="), text.index('strategy.entry("L"'))
        self.assertEqual(entry_filters.add_entry_filters(text), text)

    def test_a_script_without_an_entry_is_left_as_written(self):
        bare = '//@version=6\nstrategy("No entry")\nplot(close)\n'
        self.assertEqual(entry_filters.add_entry_filters(bare), bare)

    def test_tab_indented_entries_stay_tab_indented(self):
        text = entry_filters.add_entry_filters('//@version=6\nstrategy("T")\nif close > open\n\tstrategy.entry("L", strategy.long)\n')
        self.assertIn('\tif flt_long_ok\n\t\tif flt_wait_on', text)
        self.assertIn('\t\telse\n\t\t\tstrategy.entry("L", strategy.long)', text)

    def test_researchers_can_turn_a_filter_on_and_change_its_values(self):
        text = _apply_inputs(entry_filters.add_entry_filters(SCRIPT), {"flt_rsi_on": True, "flt_rsi_level": 65, "flt_bb_mult": 2.5, "flt_skip_to_mn": 45})
        self.assertIn('flt_rsi_on = input.bool(true,', text)
        self.assertIn('flt_rsi_level = input.int(65,', text)
        self.assertIn('flt_bb_mult = input.float(2.5,', text)
        self.assertIn('flt_skip_to_mn = input.int(45,', text)

    def test_the_backtest_copy_has_no_filters_and_an_old_copy_loses_them(self):
        """Owner, 2026-11-12: scripts did better without the desk entry filters."""
        from futuresfund.strategy_team import prepare_backtest

        text = prepare_backtest(SCRIPT, "ES")
        self.assertNotIn("flt_", text)
        # A copy made while the filters were added comes back as the script was written.
        filtered = entry_filters.add_entry_filters(SCRIPT)
        self.assertIn("flt_long_ok =", filtered)
        self.assertEqual(entry_filters.remove_entry_filters(filtered).rstrip(), SCRIPT.rstrip())
        self.assertNotIn("flt_", prepare_backtest(filtered, "ES"))

    def test_filter_inputs_are_read_and_never_ignored(self):
        from futuresfund.script_diagnosis import ignored_inputs, unread_inputs

        unread = unread_inputs(entry_filters.add_entry_filters(SCRIPT))
        self.assertFalse([name for name in unread if entry_filters.is_filter_input(name)])
        self.assertEqual(ignored_inputs({"flat": ["flt_rsi_len", "fast"], "unread": ["flt_bb_on"]}), {"fast"})

    def test_no_filter_input_reads_as_an_exit_or_a_trade_cut(self):
        from futuresfund.learn import _is_exit_name, _is_tighten_name

        for name in entry_filters.NAMES:
            self.assertFalse(_is_exit_name(name), name)
            self.assertFalse(_is_tighten_name(name), name)

    def test_the_search_moves_a_filters_values_only_while_it_is_on(self):
        from futuresfund.learn import _input_order

        params = {"fast": 9, "flt_rsi_on": False, "flt_rsi_len": 14, "flt_rsi_level": 70, "flt_bb_on": False, "flt_bb_len": 20}
        order = _input_order(params)
        self.assertEqual(order, ["fast", "flt_rsi_on", "flt_bb_on"])
        order = _input_order({**params, "flt_rsi_on": True})
        self.assertEqual(order, ["fast", "flt_rsi_on", "flt_rsi_len", "flt_rsi_level", "flt_bb_on"])

    def test_the_response_test_leaves_the_filters_out(self):
        from futuresfund.learn import _response_names

        self.assertEqual(_response_names({"fast": 9, "flt_rsi_on": False, "flt_rsi_len": 14}, {"inputs": []}), ["fast"])


class OptionInputTests(unittest.TestCase):
    """A searched choice of an input.string with an option list is written into the script."""

    TEXT = (
        'mode = input.string("Off", "POC Filter Mode", options=["Off","Reject","Confirm"])\n'
        'sess = input.session("0930-1600", "Session")\n'
        'plain = input.string("a", "Plain")\n'
    )

    def test_a_listed_option_is_written(self):
        self.assertIn('mode = input.string("Reject",', _apply_inputs(self.TEXT, {"mode": "Reject"}))

    def test_a_value_not_in_the_list_is_refused(self):
        self.assertIn('mode = input.string("Off",', _apply_inputs(self.TEXT, {"mode": "Sideways"}))

    def test_sessions_and_plain_strings_still_work(self):
        text = _apply_inputs(self.TEXT, {"sess": "0800-1200", "plain": "b"})
        self.assertIn('sess = input.session("0800-1200",', text)
        self.assertIn('plain = input.string("b",', text)


if __name__ == "__main__":
    unittest.main()
