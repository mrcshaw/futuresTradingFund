"""Dollar risk on a backtest, and a suggestion the risk manager can add to the guide."""

import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import mock

from futuresfund.backtrader_engine import Bar
from futuresfund.pine_runtime import compile_pine, run_pine, run_pine_live
from futuresfund.risk_style import RISK_DEFAULTS, apply, deny, merge_risk, note_risk, suggestions


def _bars(closes, start=1_788_307_200):
    bars = []
    for k, close in enumerate(closes):
        open_ = closes[k - 1] if k else close
        bars.append(Bar(start + k * 120, open_, max(open_, close) + 0.5, min(open_, close) - 0.5, close, 10))
    return bars


HEADER = (
    '//@version=5\n'
    'strategy("Risk", overlay=true, initial_capital=25000, default_qty_type=strategy.fixed, default_qty_value=1,\n'
    '  commission_type=strategy.commission.cash_per_contract, commission_value=5.50, slippage=1, pyramiding=0,\n'
    '  process_orders_on_close=true)\n'
)

RISK_BLOCK = (
    'pv = input.float(50, "Point Value ($)")\n'
    'stop_dollars = input.float(1000, "Stop ($)")\n'
    'tp_dollars = input.float(1500, "Take Profit ($)")\n'
    'use_trail = input.bool(false, "Enable Trailing Stop")\n'
    'trail_pct = input.float(50, "Trail: Keep % of Peak Profit")\n'
    'trail_step_amt = input.float(500, "Trail: Tighten every $X profit")\n'
    'trail_step_pct = input.float(50, "Trail: Tighten by X% per step")\n'
    'trail_min_dollars = input.float(1000, "Trail: Min Profit Before Trailing ($)")\n'
)


class RiskStyleTests(unittest.TestCase):
    def setUp(self):
        # An empty book holds the default limits, so the owner's saved boxes are not read.
        from futuresfund import book as bookmod

        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        patcher = mock.patch.object(bookmod, "BOOK_PATH", Path(folder.name) / "book.json")
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_the_risk_block_compiles_and_the_dollar_stop_closes_the_trade(self):
        source = HEADER + RISK_BLOCK + 'if bar_index == 1\n    strategy.entry("Long", strategy.long)\n'
        compile_pine(source)
        held = run_pine(source, _bars([100, 100, 100, 100]), merge_risk({}, "ES"), root="ES", timeframe="2m")
        self.assertEqual(held, [])
        # The desk stop is $500 and the target $1,000 on the full-size chart, a 2-to-1 bracket (owner, 2026-12-18):
        # 10 and 20 ES points from the fill.
        stopped = run_pine(source, _bars([100, 100, 50, 50]), merge_risk({}, "ES"), root="ES", timeframe="2m")
        self.assertEqual(len(stopped), 1)
        self.assertGreater(stopped[0]["exit_price"], 89)
        self.assertLess(stopped[0]["exit_price"], 91)
        self.assertEqual(stopped[0]["pnl"], -500.0)
        targeted = run_pine(source, _bars([100, 100, 200, 200]), merge_risk({}, "ES"), root="ES", timeframe="2m")
        self.assertEqual(len(targeted), 1)
        self.assertGreater(targeted[0]["exit_price"], 119)
        self.assertLess(targeted[0]["exit_price"], 121)

    def test_a_script_without_the_block_still_gets_the_dollar_stop(self):
        source = HEADER + 'if bar_index == 1\n    strategy.entry("Long", strategy.long)\n'
        # $500 at $20 a point is 25 NQ points.
        stopped = run_pine(source, _bars([200, 200, 80, 80]), merge_risk({}, "NQ"), root="NQ", timeframe="2m")
        self.assertEqual(len(stopped), 1)
        self.assertGreater(stopped[0]["exit_price"], 173)
        self.assertLess(stopped[0]["exit_price"], 176)
        self.assertEqual(stopped[0]["pnl"], -500.0)

    def test_an_atr_stop_cannot_lose_more_than_the_dollar_stop(self):
        source = (
            '//@version=5\n'
            'strategy("Wide", overlay=true, initial_capital=50000, default_qty_type=strategy.fixed, default_qty_value=1)\n'
            'if bar_index == 1\n'
            '    strategy.entry("Long", strategy.long)\n'
            'strategy.exit("Long", "Long", stop=close - 80, limit=close + 80)\n'
        )
        closes = [100, 100] + [100 - k for k in range(1, 56)]
        bars = []
        previous = closes[0]
        for k, close in enumerate(closes):
            bars.append(Bar(1_788_307_200 + k * 120, previous, max(previous, close) + 0.25, min(previous, close) - 0.25, close, 10))
            previous = close
        stopped = run_pine(source, bars, merge_risk({}, "ES"), root="ES", timeframe="2m")
        self.assertEqual(len(stopped), 1)
        # The desk's $500 stop is 10 ES points under the fill, well inside the script's 80.
        self.assertGreaterEqual(stopped[0]["exit_price"], 89.5)
        self.assertLessEqual(stopped[0]["exit_price"], 90.5)
        self.assertGreater(stopped[0]["pnl"], -600)
        self.assertLess(stopped[0]["pnl"], -400)

    def test_the_pending_stop_stays_at_the_dollar_stop_after_the_script_widens_it(self):
        source = (
            '//@version=5\n'
            'strategy("Wide", overlay=true, initial_capital=50000, default_qty_type=strategy.fixed, default_qty_value=1)\n'
            'if bar_index == 1\n'
            '    strategy.entry("Long", strategy.long)\n'
            'strategy.exit("Long", "Long", stop=close - 80, limit=close + 80)\n'
        )
        state = run_pine_live(source, _bars([100, 100, 100, 100, 100]), merge_risk({}, "ES"), root="ES", timeframe="2m")
        pending = state["pending"]["exit"]
        self.assertIsNotNone(pending)
        self.assertGreater(pending["stop"], 89)
        self.assertLess(pending["stop"], 91)

    def test_a_stop_above_1000_is_capped_and_the_target_has_no_maximum(self):
        from futuresfund.risk_style import merge_risk

        # The desk's own defaults are a 2-to-1 bracket: a $500 stop with a $1,000 take profit, so a script given them
        # opens the search on its own pair.
        self.assertEqual((RISK_DEFAULTS["stop_dollars"], RISK_DEFAULTS["tp_dollars"]), (500.0, 1000.0))
        filled = merge_risk({}, "ES")
        self.assertEqual((filled["stop_dollars"], filled["tp_dollars"]), (500.0, 1000.0))
        # The owner's cap (2026-12-18): $1,000 on one full-size contract, $100 on a micro, on every run.
        merged = merge_risk({"stop_dollars": 6400, "tp_dollars": 7000}, "ES")
        self.assertEqual(merged["stop_dollars"], 1000)
        self.assertEqual(merged["tp_dollars"], 7000)
        kept = merge_risk({"stop_dollars": 600, "tp_dollars": 1200}, "NQ")
        self.assertEqual(kept["stop_dollars"], 600)
        self.assertEqual(kept["tp_dollars"], 1200)
        self.assertEqual(merge_risk({"stop_dollars": 600, "tp_dollars": 1200}, "MNQ")["stop_dollars"], 100)
        # A percent stop is a share of the $50,000 account, capped at 2 percent. The target has no cap.
        typed = merge_risk({"stop_pct": 1.5, "tp_pct": 4}, "ES")
        self.assertEqual(typed["stop_dollars"], 750)
        self.assertEqual(typed["tp_dollars"], 2000)
        capped = merge_risk({"stop_pct": 12, "tp_pct": 13}, "ES")
        self.assertEqual(capped["stop_dollars"], 1000)
        self.assertEqual(capped["tp_dollars"], 6500)
        # On a micro chart a percent stop is held at the micro cap as well: 2 percent is $1,000, ten times the $100.
        micro = merge_risk({"stop_pct": 2.0, "tp_pct": 4.0}, "MES")
        self.assertEqual((micro["stop_dollars"], micro["stop_pct"], micro["tp_dollars"]), (100.0, 0.2, 2000.0))

    def test_the_most_common_problem_in_the_last_hour_is_the_suggestion(self):
        # One MES already risks more on a trade than the $500 limit, so no size fits the account.
        loss = {
            "net_profit": -4200,
            "max_drawdown": 5100,
            "trades": 40,
            "days": 260,
            "biggest_loser": -2400,
            "timeframe": "5m",
            "instrument": "ES",
            "trades_on": "MES",
            "unit_risk": 2400.0,
        }
        often = {
            "net_profit": -800,
            "max_drawdown": 700,
            "trades": 900,
            "days": 260,
            "biggest_loser": -200,
            "timeframe": "2m",
            "instrument": "NQ",
        }
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            guide = root / "guide.md"
            store = root / "risk_suggestions.json"
            guide.write_text("Read the script before changing a number.\n", encoding="utf-8")
            started = 1_700_000_000
            with mock.patch("futuresfund.risk_style.GUIDE_PATH", guide), mock.patch("futuresfund.risk_style.SUGGESTIONS_PATH", store):
                self.assertIn("1 of 1", note_risk(loss, "sample.pine", "Sample", now=started))
                self.assertIsNone(note_risk(often, "often.pine", "Often", now=started + 10))
                message = note_risk(often, "often-two.pine", "Often Two", now=started + 3601)
                self.assertIn("tighten the entry", message)
                self.assertIn("2 of 2", message)
                pending = [item for item in suggestions() if item["status"] == "pending"]
                self.assertEqual([item["id"] for item in pending], ["loss-past-stop", "losing-and-too-many-trades"])
                self.assertEqual(pending[1]["stats"]["issue_runs"], 2)
                self.assertEqual(pending[1]["stats"]["hour_runs"], 2)

    def test_apply_writes_the_guide_and_deny_leaves_it(self):
        loss = {
            "net_profit": -4200,
            "max_drawdown": 5100,
            "trades": 40,
            "days": 260,
            "biggest_loser": -2400,
        }
        often = {
            "net_profit": -800,
            "max_drawdown": 700,
            "trades": 900,
            "days": 260,
            "biggest_loser": -200,
        }
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            guide = root / "guide.md"
            store = root / "risk_suggestions.json"
            guide.write_text("Read the script before changing a number.\n", encoding="utf-8")
            started = 1_700_000_000
            with mock.patch("futuresfund.risk_style.GUIDE_PATH", guide), mock.patch("futuresfund.risk_style.SUGGESTIONS_PATH", store):
                note_risk(often, "often.pine", "Often", now=started)
                denied = deny(suggestions()[0]["id"], now=started + 10)
                self.assertEqual(denied["status"], "denied")
                self.assertNotIn("tighten the entry", guide.read_text(encoding="utf-8"))
                self.assertIsNone(note_risk(often, "often-two.pine", "Often Two", now=started + 20))
                self.assertFalse(any(item["status"] == "pending" for item in suggestions()))
                message = note_risk(loss, "sample.pine", "Sample", now=started + 4000)
                self.assertIn("Do not raise the stop to cover a fill", message)
                self.assertIn("-2400", message)
                saved = apply(next(item["id"] for item in suggestions() if item["status"] == "pending"))
            self.assertEqual(saved["status"], "applied")
            text = guide.read_text(encoding="utf-8")
            self.assertIn("Risk adjustments", text)
            self.assertIn("Do not raise the stop to cover a fill", text)
            self.assertNotIn("tighten the entry", text)

    def test_a_backtest_older_than_an_hour_drops_out_of_the_count(self):
        loss = {
            "net_profit": -4200,
            "max_drawdown": 5100,
            "trades": 40,
            "days": 260,
            "biggest_loser": -2400,
        }
        often = {
            "net_profit": -800,
            "max_drawdown": 700,
            "trades": 900,
            "days": 260,
            "biggest_loser": -200,
        }
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            guide = root / "how_to_research.md"
            store = root / "risk_suggestions.json"
            guide.write_text("Read the script before changing a number.\n", encoding="utf-8")
            started = 1_700_000_000
            with mock.patch("futuresfund.risk_style.GUIDE_PATH", guide), mock.patch("futuresfund.risk_style.SUGGESTIONS_PATH", store):
                note_risk(loss, "old.pine", "Old", now=started)
                message = note_risk(often, "new.pine", "New", now=started + 7200)
                self.assertIn("tighten the entry", message)
                rows = suggestions(now=started + 7200)
            self.assertEqual(rows[0]["stats"]["hour_runs"], 1)
            self.assertEqual(rows[0]["stats"]["issue_runs"], 1)
