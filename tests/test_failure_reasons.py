"""Why scripts fail: each failed chart counted once, by what its closest attempt still missed."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from unittest import mock

from futuresfund import consistency_track, failure_reasons, micro_account

LIMITS = {
    "use_profit": True, "min_profit": 6000.0, "use_drawdown": True, "use_trades": True, "min_trades": 60,
    "use_factor": True, "profit_factor": 1.1, "use_win_rate": True, "win_rate": 35.0,
}


def line(file, root, stage, profit, trades, factor, misses, win=45.0):
    return {
        "at": "2026-11-11 10:00:00", "file": file, "root": root, "timeframe": "15m", "stage": stage, "stop": 700,
        "contracts": 1, "risk": 700.0, "band": "$700 and up", "net_profit": profit, "max_drawdown": 400.0, "trades": trades,
        "win_rate": win, "profit_factor": factor, "passed": not misses, "misses": misses,
    }


class FailureReasonTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.notes = root / "notes"
        (self.notes / "proving").mkdir(parents=True)
        stages = {
            "a.txt|ES|15m": {"file": "a.txt", "root": "ES", "timeframe": "15m", "stage": 7, "status": "failed", "updated": "2026-11-11 09:00:00"},
            "b.txt|NQ|15m": {"file": "b.txt", "root": "NQ", "timeframe": "15m", "stage": 30, "status": "failed", "updated": "2026-11-11 09:00:00"},
            "c.txt|GC|15m": {"file": "c.txt", "root": "GC", "timeframe": "15m", "stage": 7, "status": "failed", "updated": "2026-11-09 09:00:00"},
            "d.txt|YM|15m": {"file": "d.txt", "root": "YM", "timeframe": "15m", "stage": 90, "status": "passed", "updated": "2026-11-11 09:00:00"},
            "e.txt|ES|15m": {"file": "e.txt", "root": "ES", "timeframe": "15m", "stage": 7, "status": "failed", "updated": "2026-11-11 09:00:00"},
        }
        (self.notes / "proving" / "stages.json").write_text(json.dumps(stages), encoding="utf-8")
        self.ledger = root / "attempts.jsonl"
        rows = [
            # a: the closest attempt missed only the profit; a worse one missed profit and factor.
            line("a.txt", "ES", 7, 90.0, 4, 1.3, {"profit": 90.0}),
            line("a.txt", "ES", 7, -50.0, 4, 0.8, {"profit": -50.0, "factor": 0.8}),
            # b: profit and too few trades.
            line("b.txt", "NQ", 30, 200.0, 2, 2.0, {"profit": 200.0, "trades": 2.0}),
            # c: failed before the cut-off, only the profit factor.
            line("c.txt", "GC", 7, 300.0, 5, 1.0, {"factor": 1.0}),
            # d passed; its line does not count.
            line("d.txt", "YM", 90, 2000.0, 30, 1.5, {}),
        ]
        self.ledger.write_text("\n".join(json.dumps(r) for r in rows) + "\n", encoding="utf-8")

    def tearDown(self):
        self.tmp.cleanup()

    def test_each_failed_chart_counts_once_by_its_closest_attempt(self):
        charts = failure_reasons.failed_charts(self.notes, LIMITS, ledger=self.ledger)
        found = {c["file"]: c for c in charts}
        self.assertEqual(sorted(found), ["a.txt", "b.txt", "c.txt"])
        self.assertEqual(found["a.txt"]["misses"], {"profit": 90.0})
        self.assertEqual(found["a.txt"]["attempts"], 2)

    def test_the_top_reasons_and_the_one_miss_count(self):
        found = failure_reasons.report(self.notes, LIMITS, ledger=self.ledger)
        self.assertEqual(found["failed_charts"], 3)
        self.assertEqual(found["reasons"][0]["reason"], "profit")
        self.assertEqual(found["reasons"][0]["charts"], 2)
        self.assertEqual(found["reasons"][0]["only_miss"], 1)
        self.assertEqual(found["one_miss_from_passing"], 2)
        # e.txt failed but no attempt of it was kept anywhere.
        self.assertEqual(found["unread"], 1)

    def test_since_keeps_only_recent_failures(self):
        found = failure_reasons.report(self.notes, LIMITS, since="2026-11-10", ledger=self.ledger)
        self.assertEqual(found["failed_charts"], 2)
        # c.txt failed on the profit factor before the cut-off, so the factor is not a reason here.
        self.assertNotIn("factor", [r["reason"] for r in found["reasons"]])

    def test_a_line_without_misses_is_judged_again(self):
        old = line("a.txt", "ES", 7, 500.0, 6, 2.0, {})
        del old["misses"]
        self.ledger.write_text(json.dumps(old) + "\n", encoding="utf-8")
        charts = failure_reasons.failed_charts(self.notes, LIMITS, ledger=self.ledger)
        a = next(c for c in charts if c["file"] == "a.txt")
        self.assertIsInstance(a["misses"], dict)

    def test_the_sentences(self):
        text = "\n".join(failure_reasons.lines(self.notes, LIMITS, ledger=self.ledger))
        self.assertIn("3 charts failed a proving stage", text)
        self.assertIn("1. Profit: missed by the closest attempt on 2 of 3 failed charts", text)
        self.assertIn("1 more failed with no attempt left to read", text)

    def test_the_ledger_keeps_each_attempts_misses(self):
        row = {"params": {"stop_dollars": 700}, "net_profit": 50.0, "max_drawdown": 100.0, "trades": 3, "win_rate": 33.0, "profit_factor": 1.05}
        # Judged on the test's own boxes, not the owner's saved ones: $50 in a week is under the 7-day share of $6,000.
        kept = consistency_track.entry(row, file="x.txt", root="ES", timeframe="5m", stage_days=7, passed=False, limits=LIMITS)
        self.assertIn("misses", kept)
        self.assertIn("profit", kept["misses"])

    def test_the_drawdown_and_the_risk_sentences_name_their_limits(self):
        drawdown = failure_reasons._typical_text({"reason": "drawdown", "typical": 1400.0}, LIMITS)
        self.assertEqual(drawdown, " The typical closest attempt: a drawdown of $1,400 at its size, over the $1,000 limit.")
        risk = failure_reasons._typical_text({"reason": "trade_loss", "typical": 650.0}, LIMITS)
        self.assertEqual(risk, " The typical closest attempt: $650 at risk on one trade at its size, over the $500 limit.")
        # A reason kept on a line from before the change still has its sentence.
        self.assertEqual(failure_reasons._typical_text({"reason": "win_rate", "typical": 31.0}, LIMITS), " The typical closest attempt: 31 percent.")

    def test_a_failed_chart_says_the_size_its_closest_attempt_is_at(self):
        micro = line("a.txt", "ES", 7, 90.0, 4, 1.3, {"profit": 270.0})
        micro.update({"band": consistency_track.MICRO_BAND, "stop": 1000.0, "max_drawdown": 300.0, "signals_on": "ES", "trades_on": "MES",
                      "unit_contracts": 1, "unit_risk": 102.0, "micro_commission": 1.0})
        self.ledger.write_text(json.dumps(micro) + "\n", encoding="utf-8")
        # Results are in the chart's own dollars (owner, 2026-11-12): the line has no micro size, and the risk on one
        # trade is its $1,000 ES stop.
        a = next(c for c in failure_reasons.failed_charts(self.notes, LIMITS, ledger=self.ledger) if c["file"] == "a.txt")
        self.assertEqual((a.get("trades_on"), a["size"], a["risk"]), (None, "", 1000.0))
        self.assertEqual(a["sized"], {"net_profit": 90.0, "max_drawdown": 300.0})
        self.assertEqual((a["net_profit"], a["stop"]), (90.0, 1000.0))
        # With the switchable micro count on, the line is told at its solved size again.
        with mock.patch.object(micro_account, "COUNT_ON_MICRO", True):
            a = next(c for c in failure_reasons.failed_charts(self.notes, LIMITS, ledger=self.ledger) if c["file"] == "a.txt")
        # One MES made $90 with a $300 drawdown: three fit, so the account figures are three times those.
        self.assertEqual((a["trades_on"], a["size"], a["risk"]), ("MES", "3 MES", 306.0))
        self.assertEqual(a["sized"], {"net_profit": 270.0, "max_drawdown": 900.0})
        self.assertEqual((a["net_profit"], a["stop"]), (90.0, 1000.0))


if __name__ == "__main__":
    unittest.main()
