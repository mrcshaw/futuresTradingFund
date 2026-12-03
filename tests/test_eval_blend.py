"""Evaluation blends: +$6,000 within 30 days on a 100k evaluation, on a $3,500 or a $3,000 trail (owner, 2026-11-16)."""

import json
import unittest
from datetime import timedelta
from pathlib import Path
from unittest import mock

from futuresfund import eval_blend as eb
from futuresfund import weekly_blend as wb
from tests.test_weekly_blend import START, LIMITS, NotesHome, trade


def days(count, pnl, first=None, adverse=None):
    """One trade each weekday from START: pnl(i) for the i-th."""
    out, day, i = [], START, 0
    while len(out) < count:
        if day.weekday() < 5:
            value = pnl(i) if callable(pnl) else pnl
            out.append(trade(day, value, adverse=None if adverse is None else adverse(i)))
            i += 1
        day += timedelta(days=1)
    return out


def micro(name="N", title=None, sha=None):
    return wb._candidate(title or name, f"{name}.txt", "MNQ", "15m", {"stop_dollars": 400}, sha or name, "", "", 1000, "test")


def entry_of(trades):
    return {"trades": trades, "from": f"{trades[0]['in']}", "through": f"{trades[-1]['out']}"}


def judged(trades, trail=3500.0, count=1):
    blend = wb.Blend([micro()], [{"own": trades}])
    return eb.judge(blend, blend.vector([("own", count)]), trail)


class WindowTests(unittest.TestCase):
    def test_a_start_passes_when_it_reaches_6000_before_the_floor(self):
        found = judged(days(80, 700))
        self.assertGreater(found["starts"], 0)
        self.assertEqual(found["passed"], found["starts"])
        # $700 a weekday: the ninth trade makes +$6,300, eleven or twelve calendar days after the start.
        self.assertTrue(all(10 <= d <= 14 for d in found["days"]), found["days"])

    def test_the_floor_first_is_a_breach_and_too_slow_runs_out_of_time(self):
        crash = judged(days(80, lambda i: -3600 if i == 2 else 300, adverse=lambda i: -3600 if i == 2 else 0))
        self.assertGreater(crash["breached"], 0)
        slow = judged(days(80, 10))
        self.assertEqual(slow["passed"], 0)
        self.assertEqual(slow["out_of_time"], slow["starts"])

    def test_a_tighter_trail_breaches_where_the_wider_one_does_not(self):
        trades = days(80, lambda i: -3200 if i == 2 else 700, adverse=lambda i: -3200 if i == 2 else 0)
        wide, tight = judged(trades, 3500.0), judged(trades, 3000.0)
        self.assertEqual(wide["breached"], 0)
        self.assertGreater(tight["breached"], 0)

    def test_only_starts_with_30_days_after_them_count(self):
        found = judged(days(40, 700))
        # 40 weekdays span 56 calendar days: only the first 26 or so days can start a full window.
        self.assertLess(found["starts"], 40)


class SizeTests(unittest.TestCase):
    def test_the_sizes_climb_until_the_windows_pass(self):
        trades = days(80, 40, adverse=lambda i: -10)
        blend = wb.Blend([micro()], [{"own": trades}])
        with mock.patch.object(wb, "max_contracts", lambda account: 6):
            ladders = [wb.rungs(micro(), "100k")]
            sized = eb.size_for(blend, ladders, 3500.0)
        self.assertEqual(sized["found"]["passed"], sized["found"]["starts"])
        count = ladders[0][sized["steps"][0]][2]
        # $40 a weekday for each micro: about 21 weekdays in 30 days needs at least 8 micros for $6,000.
        self.assertGreaterEqual(count, 8)


class ComputeTests(NotesHome):
    def _pool(self):
        fast = micro("F")
        twin = micro("F2", title="F", sha="F2")   # the same script listed twice
        gold = wb._candidate("G", "G.txt", "MGC", "15m", {"stop_dollars": 400}, "G", "", "", 1000, "test")
        fast_trades = days(120, 60, adverse=lambda i: -20)
        gold_trades = days(120, lambda i: 30 if i % 2 else -10)
        pool = [fast, twin, gold]
        store = {fast["key"]: entry_of(fast_trades), twin["key"]: entry_of(fast_trades), gold["key"]: entry_of(gold_trades)}
        return pool, store

    def test_both_trails_are_sized_and_ranked_and_a_twin_shows_once(self):
        pool, store = self._pool()
        with mock.patch.object(wb, "max_contracts", lambda account: 6):
            found = eb.compute(store, pool, LIMITS)
        self.assertEqual(set(found["trails"]), {"3500", "3000"})
        rows = found["trails"]["3500"]
        self.assertTrue(rows)
        self.assertGreaterEqual(rows[0]["pass_share"], rows[-1]["pass_share"])
        marks = [tuple(sorted((m["title"], m["size"]) for m in row["members"])) + (row["passed"], row["profit"]) for row in rows]
        self.assertEqual(len(marks), len(set(marks)))
        self.assertIn("profit", rows[0])
        self.assertTrue(any(line.startswith("  1. ") for line in eb.lines(found)))

    def test_the_evaluation_researcher_runs_it_and_says_what_it_found(self):
        from futuresfund.board import Board
        from futuresfund.roster import ROSTER

        self.assertIn("Evaluation researcher", {agent["name"] for agent in ROSTER})
        pool, store = self._pool()
        board = Board()
        with mock.patch.object(eb, "_BOARD", {"board": board}), \
                mock.patch.object(wb, "candidates", lambda *_a, **_k: pool), \
                mock.patch.object(wb, "load_trades", lambda: store), \
                mock.patch.object(wb, "max_contracts", lambda account: 6), \
                mock.patch.object(wb, "_micro_fee", lambda limits=None: 1.0):
            result = eb.refresh()
        self.assertTrue(result["started"])
        said = [m["text"] for m in board.snapshot()["messages"] if m.get("author") == "Evaluation researcher"]
        self.assertTrue(any("Evaluation blends" in line for line in said), said)
        self.assertEqual(len(said), len(set(said)))
        self.assertEqual(board.snapshot()["agent_status"]["Evaluation researcher"], "idle")
        self.assertTrue(json.loads(eb.result_path().read_text(encoding="utf-8"))["computed_at"])


class WiringTests(unittest.TestCase):
    def test_the_page_routes_and_the_5pm_email(self):
        from futuresfund import mailer, server

        static = Path(server.__file__).resolve().parent / "static"
        html = (static / "index.html").read_text(encoding="utf-8")
        app = (static / "app.js").read_text(encoding="utf-8")
        self.assertIn('id="evals-table"', html)
        self.assertIn('<option value="50k">50k live (the PA account)', html)
        self.assertIn(">Profit over the year</th>", html)
        self.assertIn('{ name: "Evaluation blends", id: "evals"', app)
        self.assertIn("/api/eval-blends", app)
        paths = {route.path for route in server.app.routes}
        self.assertTrue({"/api/eval-blends", "/api/eval-blends/refresh"} <= paths)
        self.assertIn("EVALUATION BLENDS", Path(mailer.__file__).read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
