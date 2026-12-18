"""The owner pauses research on an instrument (GC and NQ) so the engines focus on the others (owner, 2026-11-14)."""

import tempfile
import unittest
from pathlib import Path
from unittest import mock

from futuresfund import research_pause


class ResearchPauseTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "research_paused.json"
        for patch in (
            mock.patch.object(research_pause, "PATH", self.path),
            mock.patch.dict(research_pause._STATE, {"loaded": False, "paused": set()}),
            mock.patch("futuresfund.charts.chart_roots", return_value=["ES", "GC", "NQ", "YM"]),
        ):
            patch.start()
            self.addCleanup(patch.stop)

    def test_paused_instruments_leave_research_and_come_back(self):
        from futuresfund.learn import pending_instruments, research_instruments

        self.assertEqual(research_instruments(), ["ES", "GC", "NQ", "YM"])
        research_pause.set_paused("MNQ", True)
        research_pause.set_paused("MNQ", False)
        research_pause.set_paused("gc", True)
        research_pause.set_paused("NQ", True)
        self.assertEqual(research_instruments(), ["ES", "YM"])
        self.assertEqual(pending_instruments({}), ["ES", "YM"])
        research_pause._STATE["loaded"] = False  # a restart reads the saved list
        self.assertEqual(research_pause.paused(), {"GC", "NQ"})
        research_pause.set_paused("GC", False)
        self.assertEqual(research_instruments(), ["ES", "GC", "YM"])
        self.assertEqual(research_pause.view()["instruments"][:4],
                         [{"root": "ES", "paused": False}, {"root": "GC", "paused": False},
                          {"root": "NQ", "paused": True}, {"root": "YM", "paused": False}])

    def test_only_research_instruments_and_never_all_of_them(self):
        with self.assertRaises(ValueError):
            research_pause.set_paused("QO", True)
        # NG, LE and GF are back in the round since 2026-12-18 (roster.ENGINE_ADDED_ROOTS), so GF is the last one standing.
        for root in ("ES", "GC", "NQ", "YM", "MNQ", "MES", "M2K", "SI", "CL", "HG", "MBT", "PA", "PL", "NG", "LE"):
            research_pause.set_paused(root, True)
        with self.assertRaises(ValueError):
            research_pause.set_paused("GF", True)
        self.assertEqual(research_pause.paused(), {"ES", "GC", "NQ", "YM", "MNQ", "MES", "M2K", "SI", "CL", "HG", "MBT", "PA", "PL", "NG", "LE"})

    def test_the_route_pauses_and_resumes(self):
        from fastapi import HTTPException

        from futuresfund import server

        with mock.patch.object(server.board, "post") as post:
            view = server.research_instrument_pause("GC", "pause")
            self.assertTrue(next(row for row in view["instruments"] if row["root"] == "GC")["paused"])
            view = server.research_instrument_pause("GC", "resume")
            self.assertFalse(next(row for row in view["instruments"] if row["root"] == "GC")["paused"])
            with self.assertRaises(HTTPException):
                server.research_instrument_pause("GC", "stop")
        self.assertEqual(post.call_count, 2)

    def test_a_paused_instruments_engine_card_says_it_is_paused_and_whom_it_helps(self):
        # The NQ card read "Engine 6 · NQ 5m" while it ran ES (owner, 2026-11-14).
        app = (Path(__file__).resolve().parents[1] / "futuresfund" / "static" / "app.js").read_text(encoding="utf-8")
        heading = app[app.index("function engineHeading"):app.index("function renderUnderTheHood")]
        self.assertIn("pausedRoots.has(root)", heading)
        self.assertIn("paused${", heading)
        self.assertIn("helping ${running}", heading)
        self.assertIn("pausedRoots = new Set(", app)


if __name__ == "__main__":
    unittest.main()
