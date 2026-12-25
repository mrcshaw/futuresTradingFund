"""The shape of a run's trades (trade_shape.shape_of): entries a trading day and a window, retries after a win.

The owner's one-shot rule (2026-12-18): at most two windows a trading day, one entry and one retry after a stop in a
window, three entries a day. The engine measures the shape from the trade list and the pass reads the stored shape.
"""

from __future__ import annotations

import unittest

from futuresfund import trade_shape

TEMPLATE_WINDOWS = {"w1_start": 930, "w1_minutes": 60, "w2_start": 1800, "w2_minutes": 360}


def trade(entry: str, pnl: float, exit_time: str | None = None) -> dict:
    """One closed trade as PineTS lists it: New York 'YYYY-MM-DD HH:MM' times and a dollar result."""
    return {"entry_time": entry, "exit_time": exit_time or entry[:11] + "16:00", "pnl": pnl, "side": "long"}


class ClockTests(unittest.TestCase):
    def test_an_hhmm_clock_is_minutes_of_the_day(self):
        self.assertEqual(trade_shape.hhmm_minutes(930), 570)
        self.assertEqual(trade_shape.hhmm_minutes(1800), 1080)
        self.assertEqual(trade_shape.hhmm_minutes(0), 0)
        self.assertEqual(trade_shape.hhmm_minutes(2359), 1439)
        self.assertEqual(trade_shape.hhmm_minutes("930"), 570)
        self.assertEqual(trade_shape.hhmm_minutes(930.0), 570)
        # Not a clock: minutes past 59, a negative number, a flag, nothing.
        for bad in (975, -5, 2400, True, None, "soon"):
            self.assertIsNone(trade_shape.hhmm_minutes(bad), bad)

    def test_the_trading_day_starts_at_nine_thirty_new_york(self):
        self.assertEqual(trade_shape.trading_day("2026-03-02 09:30"), "2026-03-02")
        self.assertEqual(trade_shape.trading_day("2026-03-02 15:55"), "2026-03-02")
        self.assertEqual(trade_shape.trading_day("2026-03-02 18:05"), "2026-03-02")
        self.assertEqual(trade_shape.trading_day("2026-03-02 23:59"), "2026-03-02")
        # Midnight to 09:29 is the evening of the day before.
        self.assertEqual(trade_shape.trading_day("2026-03-03 00:00"), "2026-03-02")
        self.assertEqual(trade_shape.trading_day("2026-03-03 09:29"), "2026-03-02")
        self.assertEqual(trade_shape.trading_day("2026-01-01 03:00"), "2025-12-31")
        self.assertIsNone(trade_shape.trading_day(""))
        self.assertIsNone(trade_shape.trading_day("yesterday"))

    def test_a_window_may_cross_midnight(self):
        windows = [[570, 630], [1080, 2010]]
        self.assertEqual(trade_shape.window_index(575, windows), 0)
        self.assertEqual(trade_shape.window_index(629, windows), 0)
        self.assertIsNone(trade_shape.window_index(630, windows))   # the end is not inside
        self.assertEqual(trade_shape.window_index(1100, windows), 1)
        self.assertEqual(trade_shape.window_index(60, windows), 1)   # 01:00 is still the night window
        self.assertEqual(trade_shape.window_index(569, windows), 1)  # 09:29 too
        self.assertIsNone(trade_shape.window_index(1030, [list(w) for w in trade_shape.INFERRED_WINDOWS]))  # 17:10, the halt
        self.assertEqual(trade_shape.window_text([[570, 1020], [1080, 2010]]), "09:30-17:00, 18:00-09:30")
        self.assertEqual(trade_shape.window_text([[1080, 1440]]), "18:00-00:00")
        # A fill stamped inside the bar after the end was signalled on the window's last bar: with the bar width it is inside.
        self.assertEqual(trade_shape.window_index(630, windows, 5), 0)
        self.assertEqual(trade_shape.window_index(634, windows, 5), 0)
        self.assertIsNone(trade_shape.window_index(635, windows, 5))
        # The slot says which date the window opened on: the entry's own, or the day before past midnight.
        self.assertEqual(trade_shape.window_slot(575, windows), (0, 0))
        self.assertEqual(trade_shape.window_slot(1100, windows), (1, 0))
        self.assertEqual(trade_shape.window_slot(60, windows), (1, 1))
        self.assertIsNone(trade_shape.window_slot(1030, windows))
        self.assertEqual(trade_shape.window_opened("2026-03-03 01:00", 1), "2026-03-02")
        self.assertEqual(trade_shape.window_opened("2026-03-03 23:00", 0), "2026-03-03")
        self.assertIsNone(trade_shape.window_opened("soon", 0))


class DeclaredWindowTests(unittest.TestCase):
    def test_the_template_inputs_declare_the_windows(self):
        self.assertEqual(trade_shape.declared_windows(TEMPLATE_WINDOWS), [[570, 630], [1080, 1440]])
        # Window 2 is off at zero minutes; a window past midnight ends past 1440.
        self.assertEqual(trade_shape.declared_windows({**TEMPLATE_WINDOWS, "w2_minutes": 0}), [[570, 630]])
        self.assertEqual(trade_shape.declared_windows({**TEMPLATE_WINDOWS, "w2_start": 2200, "w2_minutes": 300}), [[570, 630], [1320, 1620]])
        # Values arrive as floats from the run copy.
        self.assertEqual(trade_shape.declared_windows({"w1_start": 1000.0, "w1_minutes": 90.0}), [[600, 690]])

    def test_a_script_without_window_inputs_declares_none(self):
        self.assertIsNone(trade_shape.declared_windows({}))
        self.assertIsNone(trade_shape.declared_windows(None))
        self.assertIsNone(trade_shape.declared_windows({"stop_dollars": 1000, "tp_dollars": 2000, "or_minutes": 5}))

    def test_the_window_inputs_are_read_from_the_run_copy(self):
        text = (
            '//@version=5\nstrategy("One shot", overlay=true)\n'
            'w1_start = input.int(935, "Window 1 start (HHMM, New York)", minval=0, maxval=2359, step=5)\n'
            'w1_minutes = input.int(45, "Window 1 length (minutes)", minval=5, maxval=720, step=15)\n'
            'w2_start = input.int(1800, "Window 2 start (HHMM, New York)", minval=0, maxval=2359, step=5)\n'
            'w2_minutes = input.int(0, "Window 2 length (minutes, 0 = no window 2)", minval=0, maxval=900, step=15)\n'
            'stop_dollars = input.int(500, "Stop ($), window 1", minval=10, maxval=1000, step=10)\n'
        )
        self.assertEqual(trade_shape.window_inputs(text), {"w1_start": 935.0, "w1_minutes": 45.0, "w2_start": 1800.0, "w2_minutes": 0.0})
        self.assertEqual(trade_shape.declared_windows(trade_shape.window_inputs(text)), [[575, 620]])
        self.assertEqual(trade_shape.window_inputs('stop_dollars = input.int(1000, "Stop ($)")'), {})
        self.assertEqual(trade_shape.window_inputs(None), {})


class ShapeTests(unittest.TestCase):
    def test_a_script_without_windows_is_judged_on_the_day_and_night_halves(self):
        trades = [
            # Monday: a winning day trade, a second day entry after it (a retry after a win), one evening entry.
            trade("2026-03-02 09:35", 300.0, "2026-03-02 10:00"),
            trade("2026-03-02 10:05", -150.0, "2026-03-02 10:30"),
            trade("2026-03-02 18:30", 100.0, "2026-03-02 19:00"),
            # Tuesday: a loss, then a win, then a third day entry; the night entry comes after midnight.
            trade("2026-03-03 09:40", -150.0, "2026-03-03 10:00"),
            trade("2026-03-03 10:10", 300.0, "2026-03-03 10:40"),
            trade("2026-03-03 11:00", 50.0, "2026-03-03 11:30"),
            trade("2026-03-04 00:30", -150.0, "2026-03-04 01:00"),
        ]
        shape = trade_shape.shape_of(trades, {"stop_dollars": 1000, "tp_dollars": 2000}, "NQ")
        self.assertEqual(shape, {
            "windows": [[570, 1020], [1080, 2010]],
            "declared": False,
            "max_per_day": 4,        # Tuesday: three day entries and the one after midnight
            "max_per_window": 3,     # Tuesday's day window
            "retries_after_win": 2,  # Monday's second day entry and Tuesday's third; Tuesday's second came after a loss
            "outside_window": 0,
            "days": 2,
        })

    def test_declared_windows_count_the_entries_outside_them(self):
        trades = [
            trade("2026-03-02 09:45", 300.0, "2026-03-02 10:15"),
            trade("2026-03-02 10:45", -150.0, "2026-03-02 11:00"),   # after window 1 closed at 10:30
            trade("2026-03-02 18:05", 200.0, "2026-03-02 19:00"),
            trade("2026-03-02 23:50", -150.0, "2026-03-03 00:00"),   # window 2 again after its first trade won
            trade("2026-03-03 00:10", 50.0, "2026-03-03 00:30"),     # window 2 ended at midnight
        ]
        shape = trade_shape.shape_of(trades, TEMPLATE_WINDOWS)
        self.assertEqual(shape["windows"], [[570, 630], [1080, 1440]])
        self.assertIs(shape["declared"], True)
        self.assertEqual((shape["outside_window"], shape["retries_after_win"]), (2, 1))
        self.assertEqual((shape["max_per_day"], shape["max_per_window"], shape["days"]), (5, 2, 1))

    def test_a_retry_counts_only_after_the_first_trade_closed_with_a_profit(self):
        won_first = [trade("2026-03-02 09:35", 300.0, "2026-03-02 10:30"), trade("2026-03-02 10:35", -100.0, "2026-03-02 11:00")]
        self.assertEqual(trade_shape.shape_of(won_first)["retries_after_win"], 1)
        lost_first = [trade("2026-03-02 09:35", -300.0, "2026-03-02 10:30"), trade("2026-03-02 10:35", 400.0, "2026-03-02 11:00")]
        self.assertEqual(trade_shape.shape_of(lost_first)["retries_after_win"], 0)
        flat_first = [trade("2026-03-02 09:35", 0.0, "2026-03-02 10:30"), trade("2026-03-02 10:35", 400.0, "2026-03-02 11:00")]
        self.assertEqual(trade_shape.shape_of(flat_first)["retries_after_win"], 0)
        # A second entry while the first trade is still open is a scale-in, not a retry.
        open_first = [trade("2026-03-02 09:35", 300.0, "2026-03-02 10:30"), trade("2026-03-02 10:00", -100.0, "2026-03-02 10:20")]
        self.assertEqual(trade_shape.shape_of(open_first)["retries_after_win"], 0)
        self.assertEqual(trade_shape.shape_of(open_first)["max_per_window"], 2)
        # An entry on the bar the first trade closed on counts as after it, as a reversal does.
        same_bar = [trade("2026-03-02 09:35", 300.0, "2026-03-02 10:30"), trade("2026-03-02 10:30", -100.0, "2026-03-02 11:00")]
        self.assertEqual(trade_shape.shape_of(same_bar)["retries_after_win"], 1)
        # The same two trades the other way round in the list give the same answer: the entries are put in time order.
        self.assertEqual(trade_shape.shape_of(list(reversed(won_first)))["retries_after_win"], 1)

    def test_a_different_kind_of_trade_may_follow_a_win_and_the_same_kind_may_not(self):
        def two(first, second, pnl=300.0):
            return trade_shape.shape_of([{**trade("2026-03-02 09:35", pnl, "2026-03-02 10:30"), "entry_signal": first},
                                         {**trade("2026-03-02 10:35", -100.0, "2026-03-02 11:00"), "entry_signal": second}])["retries_after_win"]

        self.assertEqual(two("Open long", "Ride long"), 0)              # a trend ride after the opening trade won
        self.assertEqual(two("Open long", "Open short"), 1)             # the same kind, whatever its side
        self.assertEqual(two("W1", "W1R"), 1)                           # the template's retry is the same trade
        self.assertEqual(two("Open long", "Re-entry long"), 1)          # a re-entry is another go at the trade before it
        self.assertEqual(two("Open long", "Re-entry long", -300.0), 0)
        for unnamed in (("Long", "Short"), ("Long", "Long 2"), ("Open long", "Long"), ("", "Ride long")):
            self.assertEqual(two(*unnamed), 1, unnamed)                 # a name that says only the side excuses nothing
        # A win, then another kind that lost: a re-entry after the loss is allowed, the winning kind again is not.
        news = [{**trade("2026-03-02 09:35", 300.0, "2026-03-02 09:50"), "entry_signal": "News long"},
                {**trade("2026-03-02 10:00", -100.0, "2026-03-02 10:20"), "entry_signal": "Open long"}]
        for name, repeats in (("Re-entry long", 0), ("News short", 1)):
            again = {**trade("2026-03-02 10:30", 50.0, "2026-03-02 11:00"), "entry_signal": name}
            self.assertEqual(trade_shape.shape_of(news + [again])["retries_after_win"], repeats, name)

    def test_the_evening_after_midnight_belongs_to_the_day_before(self):
        # Two evening entries in one night window, one before midnight and one after, are one day's two entries.
        trades = [trade("2026-03-02 18:30", -100.0, "2026-03-02 20:00"), trade("2026-03-03 01:05", 200.0, "2026-03-03 02:00")]
        shape = trade_shape.shape_of(trades)
        self.assertEqual((shape["days"], shape["max_per_window"], shape["max_per_day"], shape["retries_after_win"]), (1, 2, 2, 0))
        # The declared night window of six hours ends at midnight, so the 01:05 entry is outside it.
        declared = trade_shape.shape_of(trades, TEMPLATE_WINDOWS)
        self.assertEqual((declared["days"], declared["max_per_window"], declared["outside_window"]), (1, 1, 1))

    def test_a_fill_at_the_window_end_minute_is_inside_the_window(self):
        # A market order signalled on the window's last bar (10:25 on a 5-minute chart) fills on the next bar, and the
        # engine stamps the entry 10:30: the window's end minute. With the chart's bar width that fill is inside.
        windows = {"w1_start": 930, "w1_minutes": 60}
        last_bar = [trade("2026-03-02 10:30", 300.0, "2026-03-02 11:00")]
        with_width = trade_shape.shape_of(last_bar, windows, "NQ", bar_seconds=300)
        self.assertEqual((with_width["outside_window"], with_width["max_per_window"], with_width["windows"]), (0, 1, [[570, 630]]))
        without = trade_shape.shape_of(last_bar, windows, "NQ")
        self.assertEqual((without["outside_window"], without["max_per_window"]), (1, 0))
        # The bar after that is outside: a signal on it came after the window closed.
        later = trade_shape.shape_of([trade("2026-03-02 10:35", 300.0)], windows, "NQ", bar_seconds=300)
        self.assertEqual(later["outside_window"], 1)
        # A 15-minute chart reaches 15 minutes past the end; the width is whole minutes.
        quarter = trade_shape.shape_of([trade("2026-03-02 10:44", 1.0)], windows, "NQ", bar_seconds=900)
        self.assertEqual(quarter["outside_window"], 0)
        # The template's night window ends at midnight: the fill of its last bar, stamped 00:00 the next date, is in
        # that window and counted on the date the window opened, so after the 18:05 win it is a retry.
        night = [trade("2026-03-02 18:05", 200.0, "2026-03-02 19:00"), trade("2026-03-03 00:00", -100.0, "2026-03-03 00:30")]
        shape = trade_shape.shape_of(night, TEMPLATE_WINDOWS, "NQ", bar_seconds=300)
        self.assertEqual((shape["outside_window"], shape["max_per_window"], shape["retries_after_win"], shape["days"]), (0, 2, 1, 1))

    def test_a_window_that_straddles_nine_thirty_is_one_window(self):
        # 08:00 for two hours (plausible on the volume clock): the entries before and after 09:30 are in one window
        # instance, keyed on the date the window opened, so the third entry and the two retries after the 08:30 win count.
        straddle = {"w1_start": 800, "w1_minutes": 120}
        trades = [trade("2026-03-02 08:30", 300.0, "2026-03-02 08:45"), trade("2026-03-02 09:00", -150.0, "2026-03-02 09:20"),
                  trade("2026-03-02 09:45", 100.0, "2026-03-02 09:55")]
        shape = trade_shape.shape_of(trades, straddle, "CL")
        self.assertEqual((shape["windows"], shape["max_per_window"], shape["retries_after_win"], shape["outside_window"]), ([[480, 600]], 3, 2, 0))
        # The trading day still turns at 09:30: the first two entries are the evening of 1 March, the third is 2 March.
        self.assertEqual((shape["days"], shape["max_per_day"]), (2, 2))
        # The same three entries in a window that does not straddle give the same per-window numbers.
        later = [trade("2026-03-02 10:30", 300.0, "2026-03-02 10:45"), trade("2026-03-02 11:00", -150.0, "2026-03-02 11:20"),
                 trade("2026-03-02 11:45", 100.0, "2026-03-02 11:55")]
        same = trade_shape.shape_of(later, {"w1_start": 1000, "w1_minutes": 120}, "CL")
        self.assertEqual((same["max_per_window"], same["retries_after_win"], same["days"], same["max_per_day"]), (3, 2, 1, 3))

    def test_a_declared_window_past_midnight_is_one_window(self):
        # 22:00 for five hours: the 23:00 win and the 01:00 entry are one window instance, opened on 2 March.
        trades = [trade("2026-03-02 23:00", 200.0, "2026-03-02 23:30"), trade("2026-03-03 01:00", -100.0, "2026-03-03 01:30")]
        shape = trade_shape.shape_of(trades, {"w1_start": 2200, "w1_minutes": 300}, "NQ")
        self.assertEqual((shape["windows"], shape["max_per_window"], shape["retries_after_win"], shape["outside_window"], shape["days"]),
                         ([[1320, 1620]], 2, 1, 0, 1))

    def test_the_inferred_halves_keep_the_nine_thirty_split(self):
        # 09:25 is the night half of the day before; 09:30 opens the day half of its own date: two windows, two trading days.
        trades = [trade("2026-03-03 09:25", 100.0, "2026-03-03 09:40"), trade("2026-03-03 09:30", -100.0, "2026-03-03 10:00")]
        shape = trade_shape.shape_of(trades, None, "NQ", bar_seconds=300)
        self.assertEqual((shape["max_per_window"], shape["retries_after_win"], shape["days"], shape["max_per_day"], shape["outside_window"]), (1, 0, 2, 1, 0))

    def test_an_empty_or_odd_list_gives_zeros(self):
        empty = trade_shape.shape_of([])
        self.assertEqual(empty, {"windows": [[570, 1020], [1080, 2010]], "declared": False, "max_per_day": 0, "max_per_window": 0,
                                 "retries_after_win": 0, "outside_window": 0, "days": 0})
        self.assertEqual(trade_shape.shape_of(None)["days"], 0)
        odd = trade_shape.shape_of([{"pnl": 1.0}, "not a trade", {"entry_time": "", "pnl": 2.0}, trade("2026-03-02 09:35", 1.0)])
        self.assertEqual((odd["days"], odd["max_per_day"]), (1, 1))
        # A declared window of no length keeps the script declared with no window: every entry is outside.
        none = trade_shape.shape_of([trade("2026-03-02 09:35", 1.0)], {"w1_start": 930, "w1_minutes": 0})
        self.assertEqual((none["declared"], none["windows"], none["outside_window"]), (True, [], 1))

    def test_the_shape_is_plain_json(self):
        import json

        shape = trade_shape.shape_of([trade("2026-03-02 09:35", 1.0)], TEMPLATE_WINDOWS)
        self.assertEqual(json.loads(json.dumps(shape)), shape)


if __name__ == "__main__":
    unittest.main()
