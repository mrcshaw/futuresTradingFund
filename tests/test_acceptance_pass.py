"""The one-shot pass (owner, 2026-12-18): the bracket, the stop ceiling, the realised ratio, the shape and the holes.

The rows here are judged against the desk's own profile (tests.PRODUCTION_DEFAULTS: 43 percent won, 150 trades,
the profit and profit factor boxes off, the one-shot boxes on), passed in as limits so the saved book is never read.
"""

from __future__ import annotations

import inspect
import json
import re
import shutil
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock
from zoneinfo import ZoneInfo

from futuresfund import book, library, objective
from tests import PRODUCTION_DEFAULTS

ROOT = Path(__file__).resolve().parents[1]
STATIC = ROOT / "futuresfund" / "static"
LIMITS = dict(PRODUCTION_DEFAULTS)
NEEDED = {"min_profit": 3000, "profit_factor": 1.1, "min_trades": 50}
CLEAN_SHAPE = {"windows": [[570, 1020], [1080, 2010]], "declared": False, "max_per_day": 2, "max_per_window": 2,
               "retries_after_win": 0, "outside_window": 0, "days": 248}
NEW_YORK = ZoneInfo("America/New_York")


def row(**values) -> dict:
    """A Final-like year on the NQ chart that clears the one-shot profile: 233 trades, 44.2 percent won, a 2-to-1 bracket on a $1,000 stop."""
    base = {
        "instrument": "NQ", "contract": "NQ1!", "timeframe": "5m", "net_profit": 50300.0, "max_drawdown": 8000.0,
        "trades": 233, "win_rate": 44.2, "profit_factor": 1.5, "profit_ratio": 1.9, "biggest_winner": 2000.0,
        "biggest_loser": -1000.0, "stop_dollars": 1000.0, "days": 260,
        "params": {"stop_dollars": 1000, "tp_dollars": 2000, "or_minutes": 5},
        "shape": dict(CLEAN_SHAPE), "holes": 0,
    }
    base.update(values)
    return base


def misses(the_row: dict, days: int | None = None, limits: dict | None = None) -> dict:
    return objective.acceptance_misses(the_row, days=days, limits=limits or LIMITS)


class PassTests(unittest.TestCase):
    def test_the_profile_is_the_owners_and_a_clean_year_passes_every_window(self):
        self.assertEqual((LIMITS["win_rate"], LIMITS["use_win_rate"], LIMITS["min_trades"], LIMITS["use_profit"], LIMITS["use_factor"]),
                         (43.0, True, 150, False, False))
        self.assertEqual((LIMITS["bracket"], LIMITS["stop_cap"], LIMITS["realised"]), (2.0, 1000.0, 1.7))
        self.assertTrue(all(LIMITS[name] for name in ("use_bracket", "use_stop_cap", "use_realised", "use_shape")))
        self.assertEqual((objective.WINDOWS_MAX, objective.PER_WINDOW_MAX, objective.PER_DAY_MAX), (2, 3, 4))
        for days in (None, 90, 30, 7):
            self.assertEqual(misses(row(), days), {}, days)

    def test_the_win_rate_box_at_43_with_the_profit_and_factor_boxes_off(self):
        self.assertEqual(misses(row(win_rate=42.9)), {"win_rate": 42.9})
        self.assertEqual(misses(row(win_rate=43.0)), {})
        self.assertEqual(misses(row(trades=149)), {"trades": 149.0})
        # The profit factor box is off, and the profit box asks only for a profit above $0.
        self.assertEqual(misses(row(profit_factor=1.0)), {})
        self.assertEqual(misses(row(net_profit=500.0, max_drawdown=100.0)), {})
        self.assertEqual(misses(row(net_profit=-500.0)), {"profit": -500.0})

    def test_the_bracket_is_read_from_the_settings(self):
        self.assertEqual(misses(row(params={"stop_dollars": 1000, "tp_dollars": 1900})), {"bracket": 1.9})
        self.assertEqual(misses(row(params={"stop_dollars": 1000, "tp_dollars": 2000})), {})
        # A template script carries the bracket as a multiple of the stop; the evening half of the combined script too.
        self.assertEqual(misses(row(params={"stop_dollars": 500, "w2_stop_dollars": 500, "target_mult": 2.5})), {})
        self.assertEqual(misses(row(params={"stop_dollars": 500, "target_mult": 1.5})), {"bracket": 1.5})
        self.assertEqual(misses(row(params={"stop_dollars": 1000, "tp_dollars": 2000, "ev_target_mult": 1.0})), {"bracket": 1.0})
        # No bracket in the settings: not judged on it. The box off: not judged either. A higher box binds.
        self.assertEqual(misses(row(params={"or_minutes": 5})), {})
        self.assertEqual(misses(row(params={"stop_dollars": 1000, "tp_dollars": 1500}), limits={**LIMITS, "use_bracket": False}), {})
        self.assertEqual(misses(row(params={"stop_dollars": 1000, "tp_dollars": 2900}), limits={**LIMITS, "bracket": 3.0}), {"bracket": 2.9})
        self.assertEqual(objective.bracket_ratio({"stop_pts": 10, "tp_pts": 25}), 2.5)
        self.assertEqual(objective.bracket_ratio({"stop_dollars": 1000, "tp_dollars": 2000, "ev_target_mult": 3.0}), 2.0)
        self.assertIsNone(objective.bracket_ratio({}))
        self.assertIsNone(objective.bracket_ratio(None))
        self.assertIsNone(objective.bracket_ratio({"stop_dollars": 0, "tp_dollars": 100}))

    def test_the_stop_ceiling_is_1000_on_a_full_size_chart_and_100_on_a_micro(self):
        self.assertEqual(misses(row(stop_dollars=1001.0)), {"stop_cap": 1001.0})
        self.assertEqual(misses(row(stop_dollars=1000.0)), {})
        micro = {"instrument": "MNQ", "contract": "MNQ1!"}
        self.assertEqual(misses(row(stop_dollars=101.0, params={"stop_dollars": 101, "tp_dollars": 202}, **micro)), {"stop_cap": 101.0})
        self.assertEqual(misses(row(stop_dollars=100.0, params={"stop_dollars": 100, "tp_dollars": 200}, **micro)), {})
        # The second window's stop is held to the same ceiling.
        self.assertEqual(misses(row(params={"stop_dollars": 1000, "tp_dollars": 2000, "w2_stop_dollars": 1200})), {"stop_cap": 1200.0})
        # Crude has no wider ceiling here: the owner's cap is absolute.
        crude = row(instrument="CL", contract="CL1!", stop_dollars=1500.0, params={"stop_dollars": 1500, "tp_dollars": 3000})
        self.assertEqual(misses(crude), {"stop_cap": 1500.0})
        self.assertEqual(misses(row(stop_dollars=1500.0), limits={**LIMITS, "use_stop_cap": False}), {})
        self.assertEqual(misses(row(stop_dollars=900.0, params={"stop_dollars": 900, "tp_dollars": 1800}), limits={**LIMITS, "stop_cap": 800.0}),
                         {"stop_cap": 900.0})
        self.assertEqual(objective.stop_ceiling({"instrument": "MES"}, {"stop_cap": 1000.0}), 100.0)
        self.assertEqual(objective.stop_ceiling({"contract": "GC1!"}, {"stop_cap": 1000.0}), 1000.0)
        self.assertEqual(objective.largest_stop(row(params={"stop_dollars": 1000, "w2_stop_dollars": 700})), 1000.0)

    def test_the_stop_ceiling_reads_the_settings_as_written(self):
        # A row filed without a recorded stop (an older library row, a hand-made row) whose settings say $2,000 ran at
        # $2,000 under the cap of its day: the ceiling reads the settings raw, never through today's clamp.
        older = row(params={"stop_dollars": 2000, "tp_dollars": 4000})
        del older["stop_dollars"]
        self.assertEqual(objective.largest_stop(older), 2000.0)
        self.assertEqual(misses(older), {"stop_cap": 2000.0})
        # The clamp stays where the risk on one trade reads the stop (stop_setting): that is not the ceiling's reading.
        self.assertEqual(objective.stop_setting(older), 1000.0)
        # A recorded stop under a setting above it: the setting is what the script asked for, and it misses.
        self.assertEqual(objective.largest_stop(row(stop_dollars=1000.0, params={"stop_dollars": 2000, "tp_dollars": 4000})), 2000.0)
        self.assertEqual(misses(row(params={"stop_dollars": 1000, "tp_dollars": 2000, "w2_stop_dollars": 2000})), {"stop_cap": 2000.0})
        self.assertIsNone(objective.largest_stop({"params": {"length": 20}}))
        self.assertIsNone(objective.largest_stop(None))

    def test_the_realised_ratio_is_the_average_win_over_the_average_loss(self):
        self.assertEqual(misses(row(profit_ratio=1.69)), {"realised": 1.69})
        self.assertEqual(misses(row(profit_ratio=1.7)), {})
        self.assertEqual(misses(row(profit_ratio=None)), {})   # a run with no losers has no ratio, and is not judged on it
        on = {**LIMITS, "use_factor": True}
        self.assertNotIn("factor", objective.acceptance_misses(row(profit_factor=None, profit_ratio=None, win_rate=100.0), limits=on))
        self.assertIn("factor", objective.acceptance_misses(row(profit_factor=None, win_rate=60.0), limits=on))   # not reported is a miss
        self.assertEqual(misses(row(profit_ratio=1.2), limits={**LIMITS, "use_realised": False}), {})
        self.assertEqual(misses(row(profit_ratio=1.9), limits={**LIMITS, "realised": 2.0}), {"realised": 1.9})

    def test_the_shape_rules_read_the_stored_shape(self):
        three = {**CLEAN_SHAPE, "windows": [[570, 630], [720, 780], [1080, 1440]], "declared": True}
        self.assertEqual(misses(row(shape=three)), {"windows": 3})
        self.assertEqual(misses(row(shape={**CLEAN_SHAPE, "declared": True, "outside_window": 2})), {"windows": 2})
        # Entries outside the inferred halves are not a miss: a script without window inputs declares none.
        self.assertEqual(misses(row(shape={**CLEAN_SHAPE, "outside_window": 1})), {})
        self.assertEqual(misses(row(shape={**CLEAN_SHAPE, "max_per_window": 4})), {"per_window": 4})
        self.assertEqual(misses(row(shape={**CLEAN_SHAPE, "max_per_window": 3})), {})
        self.assertEqual(misses(row(shape={**CLEAN_SHAPE, "max_per_day": 5})), {"per_day": 5})
        self.assertEqual(misses(row(shape={**CLEAN_SHAPE, "max_per_day": 4})), {})
        self.assertEqual(misses(row(shape={**CLEAN_SHAPE, "retries_after_win": 1})), {"retry": 1})
        bad = {**CLEAN_SHAPE, "declared": True, "outside_window": 1, "max_per_window": 4, "max_per_day": 5, "retries_after_win": 2}
        self.assertEqual(misses(row(shape=bad)), {"windows": 1, "per_window": 4, "per_day": 5, "retry": 2})
        self.assertEqual(misses(row(shape=bad), days=30), {"windows": 1, "per_window": 4, "per_day": 5, "retry": 2})
        self.assertEqual(misses(row(shape=bad), limits={**LIMITS, "use_shape": False}), {})

    def test_a_row_without_a_shape_misses_none_of_the_shape_rules(self):
        older = row()
        del older["shape"]
        del older["holes"]
        self.assertEqual(misses(older), {})
        self.assertEqual(misses(row(shape={})), {})
        self.assertEqual(misses(row(shape=None)), {})
        # An older row with none of the new fields and no realised ratio is judged as before.
        plain = {k: v for k, v in row().items() if k not in ("shape", "holes", "profit_ratio")}
        self.assertEqual(misses(plain), {})
        self.assertEqual(misses({**plain, "win_rate": 30.0}), {"win_rate": 30.0})

    def test_a_data_hole_inside_the_window_is_a_miss_on_every_window(self):
        self.assertEqual(misses(row(holes=2)), {"holes": 2})
        self.assertEqual(misses(row(holes=1), days=30), {"holes": 1})
        self.assertEqual(misses(row(holes=0)), {})
        self.assertEqual(misses(row(holes=None)), {})
        # The holes are a fact about the bars, not a box: they count with the shape box off too.
        self.assertEqual(misses(row(holes=3), limits={**LIMITS, "use_shape": False}), {"holes": 3})

    def test_research_rank_does_not_read_the_new_fields(self):
        with mock.patch("futuresfund.book.strategy_acceptance", lambda *a, **k: dict(LIMITS)):
            plain = {k: v for k, v in row().items() if k not in ("shape", "holes")}
            self.assertEqual(objective.research_rank(row()), objective.research_rank(plain))
            self.assertEqual(objective.research_rank(row(shape={**CLEAN_SHAPE, "retries_after_win": 3}, holes=4)), objective.research_rank(plain))


class SentenceTests(unittest.TestCase):
    def reason(self, the_row: dict, days: int | None = None) -> str:
        return objective.acceptance_reason(the_row, days, limits=LIMITS)

    def test_each_new_miss_has_a_sentence_with_its_bar(self):
        self.assertEqual(self.reason(row()), "")
        self.assertEqual(
            self.reason(row(params={"stop_dollars": 1000, "tp_dollars": 1900})),
            "The library keeps a target at least 2 times the stop. This run's target is 1.9 times its stop, so it was not filed.",
        )
        self.assertEqual(self.reason(row(stop_dollars=1001.0)),
                         "The stop may not be above $1,000 on one contract. This run's stop is $1,001, so it was not filed.")
        self.assertEqual(
            self.reason(row(instrument="MNQ", contract="MNQ1!", stop_dollars=101.0, params={"stop_dollars": 101, "tp_dollars": 202})),
            "The stop may not be above $100 on this micro chart. This run's stop is $101, so it was not filed.",
        )
        self.assertEqual(
            self.reason(row(profit_ratio=1.69)),
            "The library keeps an average win at least 1.7 times the average loss. This run's average win is 1.69 times its average loss, so it was not filed.",
        )
        outside = {**CLEAN_SHAPE, "windows": [[570, 630], [1080, 1440]], "declared": True, "outside_window": 2}
        self.assertEqual(self.reason(row(shape=outside)),
                         "This run entered 2 times outside its windows (09:30-10:30, 18:00-00:00 New York), so it was not filed.")
        three = {**CLEAN_SHAPE, "windows": [[570, 630], [720, 780], [1080, 1440]], "declared": True}
        self.assertEqual(self.reason(row(shape=three)), "The library keeps at most 2 trading windows a day. This run declares 3, so it was not filed.")
        self.assertEqual(
            self.reason(row(shape={**CLEAN_SHAPE, "max_per_window": 4})),
            "The library keeps at most 3 entries in a window on one day. This run took 4 in one window, so it was not filed.",
        )
        self.assertEqual(self.reason(row(shape={**CLEAN_SHAPE, "max_per_day": 5})),
                         "The library keeps at most 4 entries on one trading day. This run took 5, so it was not filed.")
        self.assertEqual(
            self.reason(row(shape={**CLEAN_SHAPE, "retries_after_win": 1})),
            "The library keeps a strategy that does not take the same kind of trade again in a window after it won there. This run did 1 time, so it was not filed.",
        )
        self.assertEqual(
            self.reason(row(holes=2)),
            "The NQ 5m bars of the window tested are missing 2 day sessions, and a run across a hole is not the whole story, so it was not filed.",
        )
        # A row that names no chart keeps the plain sentence.
        bare = row(holes=1)
        for key in ("instrument", "contract", "timeframe"):
            del bare[key]
        self.assertEqual(self.reason(bare),
                         "The bars of the window tested are missing 1 day session, and a run across a hole is not the whole story, so it was not filed.")

    def test_a_stage_names_the_test_it_did_not_pass(self):
        lines = objective.stage_miss_lines(row(profit_ratio=1.5, shape={**CLEAN_SHAPE, "retries_after_win": 2}, holes=1), 30, limits=LIMITS)
        self.assertEqual(lines, [
            "The library keeps an average win at least 1.7 times the average loss. This run's average win is 1.5 times its average loss, so it did not pass the 30-day test.",
            "The library keeps a strategy that does not take the same kind of trade again in a window after it won there. This run did 2 times, so it did not pass the 30-day test.",
            "The NQ 5m bars of the window tested are missing 1 day session, and a run across a hole is not the whole story, so it did not pass the 30-day test.",
        ])

    def test_the_stage_post_names_the_hole_count_and_the_chart(self):
        # The stage post and the failed-stage question in learn.py are built from stage_miss_lines, so the hole
        # sentence reaches the board with its count and its chart (the review's NQ 2m and GC 1m holes, 2026-12-18).
        from futuresfund import learn

        source = inspect.getsource(learn)
        self.assertIn('bar_text = "" if passed else " ".join(stage_miss_lines(row, stage_days))', source)
        self.assertIn('missed = " ".join(stage_miss_lines(best, bar_days))', source)
        gold = row(instrument="GC", contract="GC1!", timeframe="1m", holes=31)
        self.assertEqual(objective.stage_miss_lines(gold, 90, limits=LIMITS), [
            "The GC 1m bars of the window tested are missing 31 day sessions, and a run across a hole is not the whole story, so it did not pass the 90-day test.",
        ])
        # The year's reason names it too, and with the shape box off the hole still stands.
        self.assertEqual(
            objective.acceptance_reason(gold, limits={**LIMITS, "use_shape": False}),
            "The GC 1m bars of the window tested are missing 31 day sessions, and a run across a hole is not the whole story, so it was not filed.",
        )
        self.assertEqual(self.reason(row(stop_dollars=1100.0), 7), "The stop may not be above $1,000 on one contract. This run's stop is $1,100, so it did not pass the 7-day test.")
        # The older rules keep their place ahead of the new ones.
        self.assertTrue(self.reason(row(trades=100, stop_dollars=1100.0)).startswith("The library keeps a strategy after at least 150 trades."))

    def test_every_new_key_has_a_label(self):
        for key, label in (("bracket", "target too small for the stop"), ("stop_cap", "stop over the ceiling"),
                           ("realised", "average win too small for the average loss"), ("windows", "entries outside the windows"),
                           ("per_window", "too many entries in a window"), ("per_day", "too many entries in a day"),
                           ("retry", "the same trade again after a win"), ("holes", "a data hole in the window")):
            self.assertEqual(objective.MISS_NAMES[key], label)
        with mock.patch("futuresfund.book.strategy_acceptance", lambda *a, **k: dict(LIMITS)):
            self.assertEqual(objective.acceptance_summary(row(shape={**CLEAN_SHAPE, "retries_after_win": 1}, holes=2)),
                             "the same trade again after a win, a data hole in the window")
            self.assertEqual(objective.acceptance_summary(row()), "")

    def test_the_bars_carry_the_boxes_unchanged_on_every_window(self):
        for days in (7, 30, 90, None):
            bars = objective.stage_bars(days, LIMITS)
            self.assertEqual((bars["use_bracket"], bars["bracket"], bars["use_stop_cap"], bars["stop_cap"]), (True, 2.0, True, 1000.0))
            self.assertEqual((bars["use_realised"], bars["realised"], bars["use_shape"]), (True, 1.7, True))
            self.assertEqual((bars["windows_max"], bars["per_window_max"], bars["per_day_max"]), (2, 3, 4))
        off = objective.stage_bars(None, {**LIMITS, "use_bracket": False, "bracket": 2.5, "stop_cap": 750, "realised": "1.9", "use_shape": False})
        self.assertEqual((off["use_bracket"], off["bracket"], off["stop_cap"], off["realised"], off["use_shape"]), (False, 2.5, 750.0, 1.9, False))
        # Limits without the keys read the code's fallbacks, so an older saved book still gives numbers.
        bare = objective.stage_bars(None, {"min_profit": 3000.0, "min_trades": 50})
        self.assertEqual((bare["bracket"], bare["stop_cap"], bare["realised"], bare["use_shape"]), (2.0, 1000.0, 1.7, False))
        view = book.acceptance_view({"strategy_acceptance": LIMITS})
        self.assertEqual([bar["bracket"] for bar in view["acceptance_stages"]], [2.0, 2.0, 2.0, 2.0, 2.0])
        self.assertEqual([bar["min_trades"] for bar in view["acceptance_stages"]], [3, 13, 37, 75, 150])
        rules = view["acceptance_rules"]
        self.assertEqual((rules["windows_max"], rules["per_window_max"], rules["per_day_max"]), (2, 3, 4))

    def test_the_shared_sentences_say_the_new_rules_when_their_boxes_are_on(self):
        with mock.patch("futuresfund.book.strategy_acceptance", lambda *a, **k: dict(LIMITS)):
            text = objective.stage_bars_text(None)
            line = objective.acceptance_line()
        for part in ("a target at least 2 times the stop", "a stop at or under $1,000 on one full-size contract ($100 on a micro chart)",
                     "an average win at least 1.7 times the average loss",
                     "at most 2 trading windows a day, 3 entries in a window, 4 a day, and never the same kind of trade again in a window after it won"):
            self.assertIn(part, text)
            self.assertIn(part, line)
        self.assertIn("at least 43 percent of the trades winning", text)
        self.assertIn("at least 150 trades", text)
        self.assertIn("a profit above $0", text)
        self.assertIn("at least 43 percent of the trades win", line)
        with mock.patch("futuresfund.book.strategy_acceptance", lambda *a, **k: {**LIMITS, "use_bracket": False, "use_stop_cap": False,
                                                                                  "use_realised": False, "use_shape": False}):
            for text in (objective.stage_bars_text(7), objective.acceptance_line()):
                for gone in ("times the stop", "full-size contract", "average win", "trading windows"):
                    self.assertNotIn(gone, text)


class BookTests(unittest.TestCase):
    """The boxes are saved from the page and read back. The book lives in a temp folder."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "book.json"
        patcher = mock.patch.object(book, "BOOK_PATH", self.path)
        patcher.start()
        self.addCleanup(patcher.stop)

    def on_disk(self) -> dict:
        return json.loads(self.path.read_text(encoding="utf-8"))["strategy_acceptance"]

    def test_a_book_saved_before_the_change_reads_the_new_keys_from_the_defaults(self):
        limits = book.strategy_acceptance({"strategy_acceptance": {"min_profit": 6000.0, "profit_factor": 1.1, "min_trades": 50}})
        self.assertEqual((limits["bracket"], limits["stop_cap"], limits["realised"]), (2.0, 1000.0, 1.7))
        for name in ("use_bracket", "use_stop_cap", "use_realised", "use_shape", "use_active_days", "use_older"):
            self.assertIs(limits[name], bool(book.ACCEPTANCE_DEFAULTS[name]))
        self.assertEqual(book.SHAPE_FLAGS, ("use_bracket", "use_stop_cap", "use_realised", "use_shape", "use_active_days", "use_older"))
        for name in book.SHAPE_FLAGS:
            self.assertIn(name, book.ACCEPTANCE_FLAGS)

    def test_the_page_save_keeps_and_pins_the_new_boxes(self):
        from futuresfund import acceptance_guard

        sent = {**NEEDED, "win_rate": 43, "use_win_rate": True, "use_drawdown": True, "use_trades": True, "use_profit": False,
                "use_factor": False, "bracket": 2.5, "use_bracket": True, "stop_cap": 800, "use_stop_cap": True, "realised": 2.0,
                "use_realised": True, "use_shape": True, "use_active_days": True, "use_older": True}
        saved = book.save_strategy_acceptance(sent)
        self.assertEqual((saved["bracket"], saved["stop_cap"], saved["realised"]), (2.5, 800.0, 2.0))
        self.assertEqual({name: saved[name] for name in book.SHAPE_FLAGS}, {name: True for name in book.SHAPE_FLAGS})
        self.assertEqual(book.strategy_acceptance(), saved)
        self.assertEqual(self.on_disk(), saved)
        self.assertEqual(acceptance_guard.pinned(), saved)
        # A row is judged on the saved boxes at once (the sizing numbers are the tests' fixture: $500 risk, $1,000 fall).
        limits = {**book.strategy_acceptance(), "risk_cap": 5000.0, "max_fall": 25000.0}
        self.assertEqual(misses(row(profit_ratio=1.9, stop_dollars=800.0, params={"stop_dollars": 800, "tp_dollars": 2000}), limits=limits), {"realised": 1.9})
        self.assertEqual(misses(row(profit_ratio=2.0, stop_dollars=900.0, params={"stop_dollars": 900, "tp_dollars": 2250}), limits=limits), {"stop_cap": 900.0})
        self.assertEqual(misses(row(profit_ratio=2.0, stop_dollars=800.0, params={"stop_dollars": 800, "tp_dollars": 1600}), limits=limits), {"bracket": 2.0})

    def test_a_save_that_leaves_the_new_keys_out_keeps_the_saved_ones(self):
        book.save_strategy_acceptance({**NEEDED, "bracket": 2.5, "stop_cap": 800, "realised": 2.0, "use_bracket": True, "use_stop_cap": True,
                                       "use_realised": True, "use_shape": True, "use_active_days": True, "use_older": True, "use_drawdown": True,
                                       "use_trades": True, "use_profit": True, "use_factor": True})
        # Only the three needed numbers: everything of the one-shot profile stays.
        saved = book.save_strategy_acceptance(dict(NEEDED))
        self.assertEqual((saved["bracket"], saved["stop_cap"], saved["realised"]), (2.5, 800.0, 2.0))
        self.assertEqual({name: saved[name] for name in book.SHAPE_FLAGS}, {name: True for name in book.SHAPE_FLAGS})
        # An older page that sends only the five old boxes does not switch the new ones off.
        saved = book.save_strategy_acceptance({**NEEDED, "use_drawdown": True, "use_trades": True, "use_profit": False, "use_factor": False, "use_win_rate": True})
        self.assertEqual({name: saved[name] for name in book.SHAPE_FLAGS}, {name: True for name in book.SHAPE_FLAGS})
        self.assertIs(saved["use_profit"], False)
        # A box sent off is off; one number alone changes only that number.
        saved = book.save_strategy_acceptance({**NEEDED, "use_shape": False, "realised": 1.8})
        self.assertEqual((saved["use_shape"], saved["use_bracket"], saved["realised"], saved["bracket"]), (False, True, 1.8, 2.5))
        self.assertEqual(self.on_disk(), saved)

    def test_bad_numbers_are_refused_and_nothing_is_saved(self):
        book.save_strategy_acceptance({**NEEDED, "bracket": 2.0, "stop_cap": 1000, "realised": 1.7})
        before = self.on_disk()
        for values in ({"bracket": 0.5}, {"bracket": 101}, {"bracket": "wide"}, {"bracket": True}, {"stop_cap": 0}, {"stop_cap": -1},
                       {"stop_cap": "a lot"}, {"realised": -0.1}, {"realised": 101}, {"realised": float("nan")}):
            with self.subTest(values=values), self.assertRaises(ValueError) as caught:
                book.save_strategy_acceptance({**NEEDED, **values})
            self.assertTrue(str(caught.exception).endswith("."))
        self.assertEqual(self.on_disk(), before)


SCRIPT = '//@version=5\nstrategy("Shape", overlay=true)\nstop_dollars = input.int(500, "Stop ($)", minval=50, maxval=1500)\n'
WINDOW_SCRIPT = SCRIPT + (
    'w1_start = input.int(1000, "Window 1 start (HHMM, New York)", minval=0, maxval=2359, step=5)\n'
    'w1_minutes = input.int(60, "Window 1 length (minutes)", minval=5, maxval=720, step=15)\n'
    'w2_start = input.int(1800, "Window 2 start (HHMM, New York)", minval=0, maxval=2359, step=5)\n'
    'w2_minutes = input.int(0, "Window 2 length (minutes, 0 = no window 2)", minval=0, maxval=900, step=15)\n'
)
PER_DAY = 8
# A window of 10:00 to 10:15 whose only signal is on the window's last bar (10:10 on a 5-minute chart).
LAST_BAR_SCRIPT = (
    '//@version=5\nstrategy("Last bar", overlay=true)\n'
    'w1_start = input.int(1000, "Window 1 start (HHMM, New York)", minval=0, maxval=2359, step=5)\n'
    'w1_minutes = input.int(15, "Window 1 length (minutes)", minval=5, maxval=720, step=15)\n'
    'stop_dollars = input.int(500, "Stop ($), window 1", minval=10, maxval=1000, step=10)\n'
    'ny_minute = hour(time, "America/New_York") * 60 + minute(time, "America/New_York")\n'
    'w1_from = math.floor(w1_start / 100) * 60 + w1_start % 100\n'
    'bool w1_in = (ny_minute - w1_from + 1440) % 1440 < w1_minutes\n'
    'if w1_in and ny_minute == w1_from + w1_minutes - 5 and strategy.position_size == 0\n'
    '    strategy.entry("W1", strategy.long)\n'
    'if strategy.position_size != 0 and ny_minute >= w1_from + 60\n'
    '    strategy.close_all(comment="Done")\n'
)


def _five_minute_bars() -> list[dict]:
    """Three sessions of 5-minute bars, 09:00 to 17:00 New York from Monday 2026-01-05, drifting up a little."""
    rows = []
    price = 20000.0
    for day in range(3):
        when = datetime(2026, 1, 5, 9, 0, tzinfo=NEW_YORK) + timedelta(days=day)
        for index in range(12 * 8):
            price += 1.0 if index % 2 else -0.5
            rows.append({"t": int(when.timestamp()), "o": price - 0.5, "h": price + 2.0, "l": price - 2.0, "c": price, "v": 10})
            when += timedelta(minutes=5)
    return rows


def _bars() -> list[dict]:
    """Two weeks of sessions, Monday 2026-01-05 to Friday 2026-01-16: eight 15-minute bars a day from 10:00 New York."""
    rows = []
    monday = datetime(2026, 1, 5, 15, 0, tzinfo=timezone.utc)
    price = 20000.0
    for day in (0, 1, 2, 3, 4, 7, 8, 9, 10, 11):
        base = int((monday + timedelta(days=day)).timestamp())
        for index in range(PER_DAY):
            price += 2.0 if index % 3 else -3.0
            rows.append({"t": base + index * 900, "o": price - 1, "h": price + 4, "l": price - 4, "c": price, "v": 10 + index})
    return rows


def _nq_trade(bars, session: int, at: int, pnl: float, last: int) -> dict:
    opened, closed = bars[session * PER_DAY + at], bars[session * PER_DAY + last]
    return {
        "entry_time": opened.when.strftime("%Y-%m-%d %H:%M"), "exit_time": closed.when.strftime("%Y-%m-%d %H:%M"),
        "side": "long", "entry_price": 20000.0, "exit_price": 20000.0 + pnl / 20.0, "size": 1, "pnl": pnl,
        "entry_signal": "Open", "exit_signal": "Target" if pnl > 0 else "Stop", "adverse": -40.0, "favorable": 60.0,
    }


def _trades(source, bars, timeframe, root, candles_key=None):
    """A stand-in for run_pinets: Monday a win at 10:15 and a second entry at 10:45 after it closed; Tuesday one trade."""
    return [_nq_trade(bars, 0, 1, 400.0, 2), _nq_trade(bars, 0, 3, -200.0, 5), _nq_trade(bars, 1, 1, 400.0, 4)]


class EngineRowTests(unittest.TestCase):
    """execute_script stores the shape and the holes while it still holds the trade list."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        patcher = mock.patch.object(book, "BOOK_PATH", Path(folder.name) / "book.json")
        patcher.start()
        self.addCleanup(patcher.stop)
        # The hole count stands in for research_bars.day_session_holes and records what it was asked about, so a
        # test that reads holes 0 proves the call reached it, not that a failure was counted as 0 with a note.
        self.counted: list[tuple] = []
        self.no_holes = lambda bars, root=None: self.counted.append((len(bars), root)) or 0

    def _run(self, text: str, holes=None, trades=_trades, width=None):
        from contextlib import ExitStack

        from futuresfund import backtrader_engine as engine

        with ExitStack() as stack:
            stack.enter_context(mock.patch("futuresfund.pinets_engine.run_pinets", trades))
            stack.enter_context(mock.patch.object(engine, "script_as_run", lambda source, inputs, root="NQ", **kept: text))
            stack.enter_context(mock.patch("futuresfund.research_bars.day_session_holes", holes if holes is not None else self.no_holes))
            if width is not None:
                stack.enter_context(mock.patch.object(engine, "_bar_seconds", lambda timeframe, epochs: width))
            return engine.execute_script(SCRIPT, _bars(), "15m", {}, "NQ", "shape", 1)

    def test_the_row_carries_the_shape_on_the_day_and_night_halves(self):
        measured = self._run(SCRIPT)
        self.assertEqual(measured["trades"], 3)
        self.assertEqual(measured["shape"], {"windows": [[570, 1020], [1080, 2010]], "declared": False, "max_per_day": 2, "max_per_window": 2,
                                             "retries_after_win": 1, "outside_window": 0, "days": 2})
        self.assertEqual(measured["holes"], 0)
        self.assertEqual(self.counted, [(PER_DAY * 10, "NQ")])   # asked once, about every bar of the window, on this chart
        self.assertFalse(any("holes" in line for line in measured["logs"]))   # counted, not noted as a failure
        self.assertEqual(measured["stop_dollars"], 500.0)
        json.dumps(measured)   # the row crosses the worker boundary as JSON

    def test_a_run_copy_with_window_inputs_declares_its_windows(self):
        measured = self._run(WINDOW_SCRIPT)
        self.assertEqual(measured["shape"]["windows"], [[600, 660]])
        self.assertIs(measured["shape"]["declared"], True)
        self.assertEqual((measured["shape"]["outside_window"], measured["shape"]["retries_after_win"]), (0, 1))
        self.assertEqual(self.counted, [(PER_DAY * 10, "NQ")])
        self.assertFalse(any("holes" in line for line in measured["logs"]))

    def test_a_fill_on_the_bar_after_the_window_is_inside_it(self):
        from futuresfund import backtrader_engine as engine

        # The signal on the window's last bar (10:45 on this 15-minute chart) fills on the 11:00 bar, the window's end
        # minute, and the engine stamps the entry with it: the engine passes the bar width, so that entry is inside.
        def last_bar(source, bars, timeframe, root, candles_key=None):
            return [_nq_trade(bars, 0, 4, 400.0, 6)]

        measured = self._run(WINDOW_SCRIPT, trades=last_bar)
        self.assertEqual((measured["shape"]["outside_window"], measured["shape"]["max_per_window"]), (0, 1))
        # Without the width the same fill is outside: the width is what the engine adds.
        measured = self._run(WINDOW_SCRIPT, trades=last_bar, width=0)
        self.assertEqual(measured["shape"]["outside_window"], 1)
        self.assertEqual(engine._bar_seconds("15m", []), 900)
        self.assertEqual(engine._bar_seconds("1h", []), 3600)
        self.assertEqual(engine._bar_seconds("odd", [100, 400, 700]), 300)   # a timeframe the desk does not name reads the bars' step
        self.assertEqual(engine._bar_seconds("odd", []), 0)

    @unittest.skipUnless(shutil.which("node"), "PineTS needs node")
    def test_pinets_stamps_the_last_bar_signal_with_the_next_bar_and_the_row_keeps_it_inside(self):
        # The real engine: a window of 10:00 to 10:15 on a 5-minute chart, the signal on its last bar (10:10). PineTS
        # fills the market order on the next bar and stamps the entry 10:15, the window's end minute (probe, 2026-12-18).
        # The row measures that entry inside the window, because execute_script passes the bar width.
        from futuresfund import backtrader_engine as engine

        with mock.patch("futuresfund.research_bars.day_session_holes", self.no_holes):
            measured = engine.execute_script(LAST_BAR_SCRIPT, _five_minute_bars(), "5m", {}, "NQ", "last bar", 1)
        self.assertEqual(measured["trades"], 3)
        self.assertEqual(measured["shape"], {"windows": [[600, 615]], "declared": True, "max_per_day": 1, "max_per_window": 1,
                                             "retries_after_win": 0, "outside_window": 0, "days": 3})

    def test_the_hole_count_is_stored_and_a_failure_counts_as_none(self):
        self.assertEqual(self._run(SCRIPT, holes=lambda bars, root=None: 3)["holes"], 3)

        def broken(bars, root=None):
            raise RuntimeError("no clock")

        measured = self._run(SCRIPT, holes=broken)
        self.assertEqual(measured["holes"], 0)
        self.assertTrue(any("holes" in line and "no clock" in line for line in measured["logs"]))


class CarryTests(unittest.TestCase):
    """The new row fields travel from the engine row to the trial row, the filed entry and the library."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.home = Path(folder.name)
        for patcher in (mock.patch.object(book, "BOOK_PATH", self.home / "book.json"),
                        mock.patch.object(library, "_NOTES", self.home / "notes"),
                        mock.patch("futuresfund.learn.NOTES", self.home / "notes")):
            patcher.start()
            self.addCleanup(patcher.stop)

    def _passing(self, **values) -> dict:
        """A year on the ES chart that clears the tests' fixture boxes ($3,000, factor 1.1, 50 trades, $500 risk, $1,000 fall)."""
        base = {"engine": "pinets", "runner": "pinets", "instrument": "ES", "timeframe": "5m", "net_profit": 50000.0, "max_drawdown": 900.0,
                "trades": 170, "days": 260, "win_rate": 65, "profit_factor": 1.4, "profit_ratio": 1.2, "stop_dollars": 300.0,
                "params": {"length": 10, "stop_dollars": 300}, "shape": dict(CLEAN_SHAPE), "holes": 0}
        base.update(values)
        return base

    def test_the_trial_row_copies_the_shape_and_the_holes_from_the_engine_row(self):
        from futuresfund import learn

        source = inspect.getsource(learn)
        self.assertIn('"shape": measured.get("shape") or {},', source)
        self.assertIn('"holes": measured.get("holes") or 0,', source)

    def test_a_passed_entry_from_the_notes_carries_them(self):
        with mock.patch.object(library, "_has_script", return_value=True):
            entry = library._passed_entry({"title": "Held", "file": "held.pine"}, self.home / "notes" / "held.json", self._passing())
            self.assertIsNotNone(entry)
            self.assertEqual(entry["shape"], CLEAN_SHAPE)
            self.assertNotIn("holes", entry)   # no hole is nothing to carry
            # A row with a hole does not pass, so it is not a passed entry.
            self.assertIsNone(library._passed_entry({"title": "Held", "file": "held.pine"}, self.home / "notes" / "held.json", self._passing(holes=2)))

    def test_the_filed_entry_carries_them(self):
        from futuresfund.board import Board
        from futuresfund.learn import _offer_library

        filed = []
        with mock.patch("futuresfund.library.record_profitable", lambda entry: False), \
                mock.patch("futuresfund.library.record_untested", lambda entry, **kwargs: filed.append(dict(entry)) or True), \
                mock.patch("futuresfund.learn._stage_gate", mock.Mock(check=None, older=None)):
            self.assertTrue(_offer_library(Board(), {"title": "Overnight Drift"}, Path("overnight_drift.pine"), self._passing()))
            self.assertEqual(filed[0]["shape"], CLEAN_SHAPE)
            self.assertNotIn("holes", filed[0])
            # A hole inside the year keeps the run off the list.
            self.assertFalse(_offer_library(Board(), {"title": "Overnight Drift"}, Path("overnight_drift.pine"), self._passing(holes=1)))
            self.assertEqual(len(filed), 1)

    def test_a_resumed_stage_pass_keeps_them(self):
        from futuresfund import proving

        for key in ("shape", "holes", "profit_ratio"):
            self.assertIn(key, proving._METRICS)


class LibraryPagePinTests(unittest.TestCase):
    """The page's names are the book's keys, so the UI and the pass stay in step (spec 1.2 and 8)."""

    def test_the_form_has_the_one_shot_boxes_named_as_the_keys(self):
        html = (STATIC / "index.html").read_text(encoding="utf-8")
        form = html[html.index('id="acceptance-rules"'):html.index('id="acceptance-stages"')]
        for name in ("bracket", "use_bracket", "stop_cap", "use_stop_cap", "realised", "use_realised", "use_shape"):
            self.assertIn(f'name="{name}"', form)
        js = (STATIC / "app.js").read_text(encoding="utf-8")
        numbers = re.findall(r'"(\w+)"', re.search(r"const ACCEPTANCE_NUMBERS = (.+);", js).group(1))
        boxes = re.findall(r'"(\w+)"', re.search(r"const ACCEPTANCE_BOXES = (.+);", js).group(1))
        for name in ("bracket", "stop_cap", "realised"):
            self.assertIn(name, numbers)
        for name in ("use_bracket", "use_stop_cap", "use_realised", "use_shape"):
            self.assertIn(name, boxes)
        for name in (*numbers, *boxes):
            self.assertIn(name, book.ACCEPTANCE_DEFAULTS)

    def test_the_change_table_has_words_for_every_miss_key(self):
        flow = (STATIC / "workflow.js").read_text(encoding="utf-8")
        block = flow[flow.index("const MISS_TEXT = {"):]
        block = block[:block.index("};")]
        labels = dict(re.findall(r'^\s+(\w+): "([^"]+)",$', block, re.MULTILINE))
        self.assertEqual(set(objective.MISS_NAMES) - set(labels), set())


if __name__ == "__main__":
    unittest.main()
