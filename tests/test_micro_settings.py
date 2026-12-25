"""The saved acceptance boxes and the four numbers that size a result on micros (owner, 2026-11-12).

Every test points book.BOOK_PATH at a temporary file, so the owner's saved book is never read or written.
"""

from __future__ import annotations

import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import mock

from futuresfund import book, micro_account

# What the desk had saved before the change: the win rate box on, the goal on the win rate, no sizing numbers.
OLD_SAVED = {
    "min_profit": 6000.0, "profit_factor": 1.1, "win_rate": 35.0, "min_trades": 50, "drawdown_pct": 2.0,
    "goal": "win_rate",
    "use_drawdown": True, "use_trades": True, "use_profit": True, "use_factor": True, "use_win_rate": True,
}
SIZING = {"micro_commission": 1.0, "risk_cap": 500.0, "max_fall": 1000.0, "max_micros": 10}
NEEDED = {"min_profit": 3000, "profit_factor": 1.1, "min_trades": 50}


class _TempBook(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "book.json"
        patcher = mock.patch.object(book, "BOOK_PATH", self.path)
        patcher.start()
        self.addCleanup(patcher.stop)

    def write(self, saved: dict, **other) -> None:
        self.path.write_text(json.dumps({"strategy_acceptance": saved, **other}), encoding="utf-8")

    def on_disk(self) -> dict:
        return json.loads(self.path.read_text(encoding="utf-8"))["strategy_acceptance"]


class DefaultTests(_TempBook):
    def test_a_book_with_nothing_saved_reads_the_micro_defaults(self):
        self.assertEqual(book.strategy_acceptance(), {
            "min_profit": 3000.0, "profit_factor": 1.1, "win_rate": 0.0, "min_trades": 50, "drawdown_pct": 1.5,
            "goal": "min_profit",
            "use_drawdown": True, "use_trades": True, "use_profit": True, "use_factor": True, "use_win_rate": False,
            **SIZING, "min_profit_micro": 300.0, "drawdown_times": 0.0,
            # The one-shot boxes (owner, 2026-12-18) are off in the tests' fixture (tests/__init__.py); their numbers are the desk's.
            "bracket": 2.0, "use_bracket": False, "stop_cap": 1000.0, "use_stop_cap": False, "realised": 1.7, "use_realised": False,
            "use_shape": False, "active_days": 40.0, "use_active_days": False, "older_up": 2.0, "use_older": False,
            # Nothing saved reads the defaults, and the defaults are the current profile (book.ACCEPTANCE_PROFILE).
            "profile": "one-shot-2to1",
        })
        self.assertFalse(self.path.exists())

    def test_the_sizing_defaults_are_the_ones_micro_account_falls_back_to(self):
        # The micro chart's profit box is saved and kept like the sizing numbers; it does not size a result.
        self.assertEqual(set(book.ACCEPTANCE_SIZING), set(micro_account.DEFAULTS) | {"min_profit_micro"})
        self.assertEqual({key: book.ACCEPTANCE_DEFAULTS[key] for key in micro_account.DEFAULTS}, micro_account.DEFAULTS)
        self.assertEqual(micro_account.settings(), SIZING)

    def test_every_older_key_is_still_returned(self):
        limits = book.strategy_acceptance({})
        for key in OLD_SAVED:
            self.assertIn(key, limits)


class OldFileTests(_TempBook):
    def test_the_file_saved_before_the_change_loads_cleanly(self):
        self.write(OLD_SAVED)
        limits = book.strategy_acceptance()
        # Kept: the keys that still mean something.
        self.assertEqual(limits["min_profit"], 6000.0)
        self.assertEqual(limits["profit_factor"], 1.1)
        self.assertEqual(limits["min_trades"], 50)
        self.assertEqual(limits["drawdown_pct"], 2.0)
        for box in ("use_drawdown", "use_trades", "use_profit", "use_factor"):
            self.assertIs(limits[box], True)
        # The win rate is a rule again: its saved box and number are read. The goal is the profit, whatever was saved.
        self.assertIs(limits["use_win_rate"], True)
        self.assertEqual(limits["win_rate"], 35.0)
        self.assertEqual(limits["goal"], "min_profit")
        # The sizing numbers are at their defaults.
        self.assertEqual({key: limits[key] for key in SIZING}, SIZING)
        self.assertEqual(micro_account.settings(), SIZING)
        # Reading does not rewrite the file.
        self.assertEqual(self.on_disk(), OLD_SAVED)

    def test_a_box_that_was_saved_off_stays_off(self):
        self.write({**OLD_SAVED, "use_profit": False, "use_factor": False})
        limits = book.strategy_acceptance()
        self.assertIs(limits["use_profit"], False)
        self.assertIs(limits["use_factor"], False)
        self.assertEqual(limits["goal"], "min_profit")

    def test_a_saved_sizing_number_that_cannot_be_used_reads_as_the_default(self):
        self.write({**OLD_SAVED, "risk_cap": 0, "max_fall": "deep", "micro_commission": -1, "max_micros": 2.5})
        self.assertEqual({key: book.strategy_acceptance()[key] for key in SIZING}, SIZING)
        self.write({**OLD_SAVED, "risk_cap": "350", "max_fall": 700, "micro_commission": 0, "max_micros": 4.0})
        limits = book.strategy_acceptance()
        self.assertEqual((limits["risk_cap"], limits["max_fall"], limits["micro_commission"]), (350.0, 700.0, 0.0))
        self.assertEqual(limits["max_micros"], 4)
        self.assertIsInstance(limits["max_micros"], int)


class SaveTests(_TempBook):
    def test_the_new_keys_are_saved_and_read_back(self):
        saved = book.save_strategy_acceptance({
            "min_profit": 2400, "profit_factor": 1.2, "min_trades": 40,
            "risk_cap": 400, "max_fall": 800, "micro_commission": 0.62, "max_micros": 5,
        })
        self.assertEqual((saved["min_profit"], saved["profit_factor"], saved["min_trades"]), (2400.0, 1.2, 40))
        sizing = {"micro_commission": 0.62, "risk_cap": 400.0, "max_fall": 800.0, "max_micros": 5}
        self.assertEqual({key: saved[key] for key in SIZING}, sizing)
        self.assertEqual(saved["min_profit_micro"], 240.0)
        self.assertEqual(book.strategy_acceptance(), saved)
        self.assertEqual(micro_account.settings(), sizing)

    def test_a_commission_of_zero_is_kept(self):
        book.save_strategy_acceptance({**NEEDED, "micro_commission": 0})
        self.assertEqual(book.strategy_acceptance()["micro_commission"], 0.0)
        self.assertEqual(micro_account.settings()["micro_commission"], 0.0)

    def test_a_save_that_leaves_the_new_keys_out_keeps_the_saved_ones(self):
        book.save_strategy_acceptance({**NEEDED, "risk_cap": 400, "max_fall": 800, "micro_commission": 0.62, "max_micros": 5, "drawdown_pct": 2.0})
        saved = book.save_strategy_acceptance({"min_profit": 2500, "profit_factor": 1.3, "min_trades": 30})
        self.assertEqual((saved["min_profit"], saved["profit_factor"], saved["min_trades"]), (2500.0, 1.3, 30))
        self.assertEqual(
            {key: saved[key] for key in SIZING},
            {"micro_commission": 0.62, "risk_cap": 400.0, "max_fall": 800.0, "max_micros": 5},
        )
        self.assertEqual(saved["drawdown_pct"], 2.0)
        # One new key alone changes only that key.
        saved = book.save_strategy_acceptance({**NEEDED, "max_fall": 1200})
        self.assertEqual((saved["risk_cap"], saved["max_fall"], saved["max_micros"]), (400.0, 1200.0, 5))
        self.assertEqual(self.on_disk(), saved)

    def test_the_micro_chart_profit_box_is_a_tenth_of_the_full_size_box(self):
        # A micro is a tenth of its contract, so its box is a tenth of min_profit (owner, 2026-11-17).
        full = float(NEEDED["min_profit"])
        self.assertEqual(book.save_strategy_acceptance(dict(NEEDED))["min_profit_micro"], round(full / 10, 2))
        saved = book.save_strategy_acceptance({**NEEDED, "min_profit_micro": 9000})
        self.assertEqual(saved["min_profit_micro"], round(full / 10, 2))
        saved = book.save_strategy_acceptance({**NEEDED, "min_profit": 105000})
        self.assertEqual(saved["min_profit_micro"], 10500.0)
        self.assertEqual(book.strategy_acceptance()["min_profit_micro"], 10500.0)

    def test_the_older_page_saving_over_the_old_file_gets_the_default_sizing(self):
        self.write(OLD_SAVED)
        saved = book.save_strategy_acceptance(dict(OLD_SAVED))
        self.assertEqual({key: saved[key] for key in SIZING}, SIZING)
        self.assertEqual((saved["min_profit"], saved["min_trades"], saved["drawdown_pct"]), (6000.0, 50, 2.0))
        self.assertEqual((saved["win_rate"], saved["goal"], saved["use_win_rate"]), (35.0, "min_profit", True))

    def test_the_win_rate_is_kept_and_the_goal_is_taken_and_not_kept(self):
        saved = book.save_strategy_acceptance({**NEEDED, "win_rate": 48, "goal": "win_rate", "use_win_rate": True})
        self.assertEqual((saved["win_rate"], saved["goal"], saved["use_win_rate"]), (48.0, "min_profit", True))
        limits = book.strategy_acceptance()
        self.assertEqual((limits["win_rate"], limits["goal"], limits["use_win_rate"]), (48.0, "min_profit", True))
        # A win rate outside 0 to 100, or not a number, is refused and the saved one stays.
        for sent in ({"win_rate": 250, "goal": "sharpe"}, {"win_rate": "high", "goal": ""}):
            with self.subTest(sent=sent):
                with self.assertRaises(ValueError):
                    book.save_strategy_acceptance({**NEEDED, **sent})
                limits = book.strategy_acceptance()
                self.assertEqual((limits["win_rate"], limits["goal"], limits["use_win_rate"]), (48.0, "min_profit", True))
        # A save that leaves the win rate and its box out keeps the saved ones; the goal is never kept.
        saved = book.save_strategy_acceptance({**NEEDED, "goal": "sharpe"})
        self.assertEqual((saved["win_rate"], saved["goal"], saved["use_win_rate"]), (48.0, "min_profit", True))

    def test_the_boxes_are_saved_as_sent_and_default_to_on_when_none_is_sent(self):
        saved = book.save_strategy_acceptance(dict(NEEDED))
        # The one-shot boxes left out keep their saved state (the fixture's defaults: off), like the win-rate box.
        self.assertEqual(
            {name: saved[name] for name in book.ACCEPTANCE_FLAGS},
            {"use_drawdown": True, "use_trades": True, "use_profit": True, "use_factor": True, "use_win_rate": False,
             "use_bracket": False, "use_stop_cap": False, "use_realised": False, "use_shape": False, "use_active_days": False, "use_older": False},
        )
        saved = book.save_strategy_acceptance({**NEEDED, "use_drawdown": False, "use_trades": True, "use_profit": False, "use_factor": True})
        self.assertEqual((saved["use_drawdown"], saved["use_trades"], saved["use_profit"], saved["use_factor"]), (False, True, False, True))
        self.assertEqual(book.strategy_acceptance()["use_profit"], False)

    def test_bad_values_are_refused_and_nothing_is_saved(self):
        book.save_strategy_acceptance({**NEEDED, "risk_cap": 400, "max_fall": 800})
        before = self.on_disk()
        bad = (
            {"risk_cap": 0}, {"risk_cap": -500}, {"risk_cap": "a lot"}, {"risk_cap": float("nan")},
            {"max_fall": 0}, {"max_fall": -1}, {"max_fall": float("inf")},
            {"micro_commission": -0.5}, {"micro_commission": "free"},
            {"max_micros": 0}, {"max_micros": 101}, {"max_micros": 2.5}, {"max_micros": True},
            {"min_profit": None}, {"min_profit": -1}, {"profit_factor": 0}, {"min_trades": 0}, {"min_trades": "many"},
            {"drawdown_pct": 0}, {"drawdown_pct": 101}, {"drawdown_pct": "wide"},
        )
        for values in bad:
            with self.subTest(values=values), self.assertRaises(ValueError):
                book.save_strategy_acceptance({**NEEDED, **values})
        self.assertEqual(self.on_disk(), before)

    def test_the_refusal_is_a_plain_sentence(self):
        with self.assertRaises(ValueError) as caught:
            book.save_strategy_acceptance({**NEEDED, "max_micros": 2.5})
        self.assertIn("whole number from 1 to 100", str(caught.exception))
        with self.assertRaises(ValueError) as caught:
            book.save_strategy_acceptance({"min_profit": 3000, "profit_factor": 1.1})
        self.assertEqual(str(caught.exception), "Profit, profit factor, and trades must be numbers.")

    def test_a_save_leaves_the_rest_of_the_book_alone(self):
        self.write(OLD_SAVED, account_rules={"account": "Sample", "size": 50000.0}, orders=[{"time": "t"}])
        book.save_strategy_acceptance({**NEEDED, "risk_cap": 450})
        data = json.loads(self.path.read_text(encoding="utf-8"))
        self.assertEqual(data["account_rules"], {"account": "Sample", "size": 50000.0})
        self.assertEqual(data["orders"], [{"time": "t"}])
        self.assertEqual(data["strategy_acceptance"]["risk_cap"], 450.0)


class ViewTests(_TempBook):
    def test_the_page_gets_the_four_tests_and_the_sizing_numbers(self):
        view = book.acceptance_view({"strategy_acceptance": {**NEEDED, **SIZING}})
        self.assertEqual(set(view), {"acceptance_stages", "acceptance_rules"})
        self.assertEqual([bar["days"] for bar in view["acceptance_stages"]], [7, 30, 90, 180, 365])
        rules = view["acceptance_rules"]
        for key in ("stage_sessions", "research_sessions", "weeks_per_year", "min_trades_floor", "trades_per_week_floor",
                    "risk_cap", "max_fall", "max_micros", "micro_commission", "goal_ratio", "weeks_down_max"):
            self.assertIn(key, rules)
        self.assertEqual({key: rules[key] for key in SIZING}, SIZING)
        self.assertEqual(rules["goal_ratio"], 18.0)
        self.assertEqual(rules["weeks_down_max"], 45.0)
        self.assertEqual(rules["trade_loss"], rules["risk_cap"])
        self.assertEqual(rules["stage_sessions"], {"7": 5.0, "30": 21.0, "90": 64.0, "180": 130.0, "365": 260.0})

    def test_the_numbers_of_the_dropped_rules_are_not_sent(self):
        rules = book.acceptance_view({"strategy_acceptance": dict(OLD_SAVED)})["acceptance_rules"]
        for key in ("trades_year_max", "drawdown_start", "drawdown_target", "drawdown_share", "win_rate"):
            self.assertNotIn(key, rules)

    def test_the_view_follows_the_saved_sizing(self):
        rules = book.acceptance_view({"strategy_acceptance": {**NEEDED, "risk_cap": 250, "max_fall": 500, "max_micros": 4, "micro_commission": 0.5}})["acceptance_rules"]
        self.assertEqual((rules["risk_cap"], rules["max_fall"], rules["max_micros"], rules["micro_commission"]), (250.0, 500.0, 4, 0.5))
        # $6,000 from four scripts in one month is $18,000 a year from each: 36 times a $500 drawdown.
        self.assertEqual(rules["goal_ratio"], 36.0)
        self.assertEqual(rules["trade_loss"], 250.0)

    def test_the_view_reads_the_saved_book(self):
        book.save_strategy_acceptance({**NEEDED, "max_fall": 750})
        self.assertEqual(book.acceptance_view()["acceptance_rules"]["max_fall"], 750.0)


class FirmRecordTests(_TempBook):
    def test_a_library_row_is_told_at_its_solved_size(self):
        row = {
            "title": "Sample", "contract": "ES1!", "timeframe": "5m",
            "net_profit": 20000.0, "max_drawdown": 3000.0, "trades": 100, "stop_dollars": 1000.0,
        }
        shown = micro_account.view(row, SIZING)
        at = micro_account.sized(shown, SIZING)
        self.assertEqual((at["micros"], at["net_profit"], at["max_drawdown"]), (3, 5730.0, 900.0))

        def shelf(contract=None, query=""):
            return {"strategies": [row] if contract == "ES1!" else [], "untested": []}

        with mock.patch("futuresfund.library.search_library", shelf), mock.patch("futuresfund.research.load_bars", lambda *a, **k: []):
            text = book.firm_record({})
        self.assertIn("Library ES Sample: 5m, profit 5730.0, drawdown 900.0 at 3 MES, trades 100.", text)
        self.assertIn("Library Dow: 0 profitable scripts.", text)
        self.assertNotIn("600 trades a year", text)
        # The most profitable run is the best one again (owner, 2026-11-12).
        self.assertIn("The most profitable run is the best one.", text)
        self.assertIn("the higher profit / drawdown", text)


class RouteTests(_TempBook):
    """The route function is called directly: no request is sent."""

    @classmethod
    def setUpClass(cls):
        import futuresfund.server as server

        cls.server = server

    def setUp(self):
        super().setUp()
        patcher = mock.patch.object(self.server.board, "on_error", None)
        patcher.start()
        self.addCleanup(patcher.stop)

    def post(self, body: dict) -> dict:
        return self.server.strategy_acceptance(self.server.StrategyAcceptance.model_validate(body))["strategy_acceptance"]

    def test_the_older_page_body_is_still_taken(self):
        self.write(OLD_SAVED)
        saved = self.post(dict(OLD_SAVED))
        self.assertEqual((saved["min_profit"], saved["profit_factor"], saved["min_trades"], saved["drawdown_pct"]), (6000.0, 1.1, 50, 2.0))
        self.assertEqual((saved["win_rate"], saved["goal"], saved["use_win_rate"]), (35.0, "min_profit", True))
        self.assertEqual({key: saved[key] for key in SIZING}, SIZING)
        self.assertEqual(self.on_disk(), saved)

    def test_the_new_body_needs_no_win_rate_and_saves_the_sizing(self):
        saved = self.post({
            "min_profit": 3000, "profit_factor": 1.1, "min_trades": 50,
            "risk_cap": 450, "max_fall": 900, "micro_commission": 0.62, "max_micros": 6,
            "use_drawdown": True, "use_trades": True, "use_profit": True, "use_factor": False,
        })
        self.assertEqual(
            {key: saved[key] for key in SIZING},
            {"micro_commission": 0.62, "risk_cap": 450.0, "max_fall": 900.0, "max_micros": 6},
        )
        self.assertIs(saved["use_factor"], False)
        self.assertEqual(book.strategy_acceptance(), saved)

    def test_a_body_without_a_number_does_not_reset_it(self):
        self.post({**NEEDED, "risk_cap": 450, "max_fall": 900, "micro_commission": 0.62, "max_micros": 6, "drawdown_pct": 2.0})
        saved = self.post({"min_profit": 2000, "profit_factor": 1.2, "min_trades": 45})
        self.assertEqual((saved["min_profit"], saved["profit_factor"], saved["min_trades"]), (2000.0, 1.2, 45))
        self.assertEqual(
            {key: saved[key] for key in SIZING},
            {"micro_commission": 0.62, "risk_cap": 450.0, "max_fall": 900.0, "max_micros": 6},
        )
        self.assertEqual(saved["drawdown_pct"], 2.0)

    def test_a_body_without_boxes_saves_the_boxes_at_their_defaults(self):
        saved = self.post(dict(NEEDED))
        self.assertEqual(
            {name: saved[name] for name in book.ACCEPTANCE_FLAGS},
            {"use_drawdown": True, "use_trades": True, "use_profit": True, "use_factor": True, "use_win_rate": False,
             "use_bracket": False, "use_stop_cap": False, "use_realised": False, "use_shape": False, "use_active_days": False, "use_older": False},
        )

    def test_a_bad_number_is_answered_with_400_and_the_sentence(self):
        from fastapi import HTTPException

        self.post(dict(NEEDED))
        before = self.on_disk()
        for values in ({"max_micros": 2.5}, {"max_micros": 0}, {"risk_cap": 0}, {"max_fall": -5}, {"micro_commission": -1}, {"profit_factor": 0}):
            with self.subTest(values=values):
                with self.assertRaises(HTTPException) as caught:
                    self.post({**NEEDED, **values})
                self.assertEqual(caught.exception.status_code, 400)
                self.assertTrue(str(caught.exception.detail).endswith("."))
        self.assertEqual(self.on_disk(), before)

    def test_the_model_still_needs_the_three_numbers(self):
        from pydantic import ValidationError

        with self.assertRaises(ValidationError):
            self.server.StrategyAcceptance.model_validate({"min_profit": 3000, "profit_factor": 1.1})

    def test_the_restart_posts_say_the_new_rules_from_the_saved_numbers(self):
        book.save_strategy_acceptance({**NEEDED, "risk_cap": 450, "max_fall": 900, "micro_commission": 0.62, "max_micros": 6})
        text = self.server._micro_rules()
        for part in ("full-size chart", "counted on the micro at $0.62 a side", "up to 6", "at or under $450", "at or under $900", "profit / drawdown"):
            self.assertIn(part, text)
        import inspect

        source = inspect.getsource(self.server)
        for old in ("Commission is $5.50 a side", "130 to 600 trades a year", "no more than 600 trades a year", "engines 1-3 are ES, 5-7 GC", "most profitable run"):
            self.assertNotIn(old, source)
        self.assertIn("{engine_layout()}", source)



# Counting on the micro is switched off on the desk (micro_account.COUNT_ON_MICRO, owner 2026-11-12).
# These tests keep checking that switchable workflow, so they turn it on for this module.
_SAVED_SWITCH = None


def setUpModule():
    global _SAVED_SWITCH
    from futuresfund import micro_account

    _SAVED_SWITCH = micro_account.COUNT_ON_MICRO
    micro_account.COUNT_ON_MICRO = True


def tearDownModule():
    from futuresfund import micro_account

    micro_account.COUNT_ON_MICRO = _SAVED_SWITCH


if __name__ == "__main__":
    unittest.main()
