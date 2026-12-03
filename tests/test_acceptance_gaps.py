import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from futuresfund.acceptance_gaps import measure


LIMITS = {
    "min_profit": 8000.0,
    "profit_factor": 1.05,
    "win_rate": 40.0,
    "min_trades": 80,
    "drawdown_pct": 20.0,
    "use_drawdown": True,
    "use_trades": True,
    "use_profit": True,
    "use_factor": True,
    "use_win_rate": True,
    "risk_cap": 500.0,
    "max_fall": 1000.0,
    "max_micros": 10,
    "micro_commission": 1.0,
}


def _row(**values):
    row = {
        "net_profit": 9000.0,
        "profit_factor": 2.0,
        "max_drawdown": 1000.0,
        "trades": 160,
        "win_rate": 50.0,
        "profit_ratio": 1.3,
        "days": 260,
    }
    row.update(values)
    return row


class AcceptanceGapTests(unittest.TestCase):
    def test_the_three_most_common_misses_are_listed_against_the_bar(self):
        with tempfile.TemporaryDirectory() as folder:
            notes = Path(folder)
            payload = {
                "trials": [
                    *[_row(net_profit=100.0, max_drawdown=30.0) for _ in range(6)],
                    *[_row(profit_factor=0.5) for _ in range(4)],
                    *[_row(max_drawdown=20000.0) for _ in range(3)],
                    _row(),
                ]
            }
            (notes / "sample.json").write_text(json.dumps(payload), encoding="utf-8")
            report = measure(notes, LIMITS, 2_500.0)

        self.assertEqual(report["trials"], 14)
        self.assertEqual(report["passed"], 1)
        self.assertEqual(
            report["lines"],
            [
                "Profit. The typical miss made $100 at its size versus acceptance above $8,000. That is $7,900 under the line. 6 of 14 backtests miss it.",
                "Profit factor. The typical miss is 0.5 versus acceptance above 1.05. That is 0.48 times the bar. 4 of 14 backtests miss it.",
                "Drawdown. The typical miss has a drawdown of $20,000 at its size versus the limit of $1,000. That is $19,000 over the limit. 3 of 14 backtests miss it.",
            ],
        )
        # Each miss names the scripts its backtests came from; this folder holds one.
        for row in report["rows"]:
            self.assertEqual(row.pop("script_count"), 1)
            self.assertEqual([item["title"] for item in row.pop("scripts")], ["sample"])
        self.assertEqual(
            report["rows"],
            [
                {"reason": "Profit", "typical": "$100 at its size", "acceptance": "Above $8,000", "compared": "$7,900 under the line", "misses": "6 of 14"},
                {"reason": "Profit factor", "typical": "0.5", "acceptance": "Above 1.05", "compared": "0.48 times the bar", "misses": "4 of 14"},
                {"reason": "Drawdown", "typical": "$20,000 at its size", "acceptance": "At most $1,000", "compared": "$19,000 over the limit", "misses": "3 of 14"},
            ],
        )

    def test_each_miss_names_the_scripts_behind_it_most_misses_first(self):
        from futuresfund.acceptance_gaps import scripts_text

        with tempfile.TemporaryDirectory() as folder:
            notes = Path(folder)
            (notes / "a.json").write_text(json.dumps({"title": "Alpha", "trials": [_row(net_profit=100.0) for _ in range(2)] + [_row()]}), encoding="utf-8")
            (notes / "b.json").write_text(json.dumps({"title": "Beta", "trials": [_row(net_profit=300.0) for _ in range(5)]}), encoding="utf-8")
            report = measure(notes, LIMITS, 2_500.0)

        profit = report["rows"][0]
        self.assertEqual(profit["reason"], "Profit")
        self.assertEqual(profit["script_count"], 2)
        self.assertEqual(
            profit["scripts"],
            [
                {"title": "Beta", "misses": 5, "tried": 5, "typical": "$300 at its size"},
                {"title": "Alpha", "misses": 2, "tried": 3, "typical": "$100 at its size"},
            ],
        )
        self.assertEqual(
            scripts_text(profit),
            "Most of these misses come from Beta (5 of 5, typical $300 at its size); Alpha (2 of 3, typical $100 at its size).",
        )

    def test_the_risk_on_one_trade_and_the_weeks_have_their_own_sentences(self):
        from futuresfund.acceptance_gaps import _line, _row

        risk = _row("trade_loss", [650.0], LIMITS, 2_500.0, 2, 10)
        self.assertEqual(
            risk,
            {"reason": "Risk on one trade", "typical": "$650 at its size", "acceptance": "At most $500", "compared": "$150 over the limit", "misses": "2 of 10"},
        )
        self.assertEqual(
            _line("trade_loss", [650.0], LIMITS, 2_500.0, 2, 10),
            "Risk on one trade. The typical miss risks $650 on one trade at its size versus the limit of $500. That is $150 over the limit. 2 of 10 backtests miss it.",
        )
        # A year with too many losing weeks is a weeks miss, not a win-rate miss.
        weeks = _row("weeks_up", [48.0], LIMITS, 2_500.0, 3, 10)
        self.assertEqual(weeks["reason"], "Weeks that made money or were flat")
        self.assertEqual(weeks["typical"], "48 percent")
        self.assertEqual(weeks["acceptance"], "At least 55 percent")
        self.assertNotIn("Win rate", _line("weeks_up", [48.0], LIMITS, 2_500.0, 3, 10))
        # A year with too few winning months shows the 60 percent bar, not a bare "Missed".
        months = _row("months_up", [41.7], LIMITS, 2_500.0, 4, 10)
        self.assertEqual(
            months,
            {"reason": "Months that made money", "typical": "41.7 percent", "acceptance": "At least 60 percent", "compared": "18.3 points under the bar", "misses": "4 of 10"},
        )
        self.assertIn("at least 60 percent", _line("months_up", [41.7], LIMITS, 2_500.0, 4, 10))
        # A miss with no sentence of its own keeps its own name.
        self.assertNotIn("Win rate", _row("worst_week", [-900.0], LIMITS, 2_500.0, 1, 10)["reason"])

    def test_the_research_page_asks_the_portfolio_manager_for_a_table(self):
        root = Path(__file__).resolve().parents[1] / "futuresfund" / "static"
        html = (root / "index.html").read_text(encoding="utf-8")
        js = (root / "app.js").read_text(encoding="utf-8")
        self.assertIn('id="rnd-gaps"', html)
        self.assertIn('id="rnd-report"', html)
        self.assertIn("function renderGaps(report)", js)
        self.assertIn("renderGaps(lab.acceptance_report)", js)
        self.assertIn("Compared with the bar", js)
        self.assertIn("app.js?v=215", html)

    def test_asking_the_portfolio_manager_publishes_the_table(self):
        from futuresfund.desk_chat import answer

        report = {
            "ready": True,
            "trials": 14,
            "passed": 1,
            "rows": [{"reason": "Profit", "typical": "$100", "acceptance": "Above $8,000", "compared": "$7,900 under the line", "misses": "6 of 14"}],
            "at": "2026-10-18 20:30",
        }
        with mock.patch("futuresfund.acceptance_gaps.publish_report", return_value=report):
            text = answer(None, "Portfolio Manager", "Why are the backtests not passing the acceptance criteria?")
        self.assertIn("1 of 14 backtests clear every acceptance box", text)
        self.assertIn("Profit", text)
        self.assertIn("$7,900 under the line", text)
        self.assertIn("table on the R&D tab", text)
