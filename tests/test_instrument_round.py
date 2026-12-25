"""The instrument round (owner's one-shot 2-to-1 plan, 2026-12-18): gold first on day one, an instrument with no passing
strategy before one that has one, then the one that waited longest since a study or draft for it started."""

import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from futuresfund import instrument_round as ir
from futuresfund import learn, library

ROOTS = ["ES", "GC", "NQ", "MNQ"]


def _row(root: str, strategy_id: str, passes: bool, **extra) -> dict:
    row = {"id": strategy_id, "contract": f"{root}1!", "timeframe": "5m", "title": strategy_id, "script": strategy_id,
           "net_profit": 5000.0, "max_drawdown": 1000.0, "trades": 120, "win_rate": 50.0, "_passes": passes}
    row.update(extra)
    return row


class _Fixture(unittest.TestCase):
    """A fake library (two stored tables and a pass flag per row), fresh stamps and four instruments in research."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.notes = Path(self.tmp.name) / "notes"
        self.notes.mkdir()
        self.shelf: list[dict] = []
        self.untested: list[dict] = []
        for patch in (
            mock.patch.object(learn, "NOTES", self.notes),
            mock.patch.object(library, "_NOTES", self.notes),
            mock.patch.object(library, "_load_index_rows", lambda: [dict(row) for row in self.shelf]),
            mock.patch.object(library, "_load_untested", lambda: [dict(row) for row in self.untested]),
            mock.patch.object(library, "library_ready", lambda row: bool(row.get("_passes"))),
            mock.patch("futuresfund.learn.research_instruments", lambda: list(ROOTS)),
        ):
            patch.start()
            self.addCleanup(patch.stop)
        ir._PASSING.update({"at": 0.0, "found": {}})
        self.addCleanup(lambda: ir._PASSING.update({"at": 0.0, "found": {}}))

    def _stamps(self) -> dict:
        return json.loads((self.notes / "instrument_round.json").read_text(encoding="utf-8"))


class RoundTests(_Fixture):
    def test_gold_first_on_an_empty_stamp_file_then_the_alphabet(self):
        self.assertFalse((self.notes / "instrument_round.json").exists())
        self.assertEqual(ir.order(ROOTS), ["GC", "ES", "MNQ", "NQ"])
        self.assertEqual(ir.stamps(), {})
        # Reading the order writes nothing; a pick stamps the draft's start, so the next writer moves on.
        self.assertFalse((self.notes / "instrument_round.json").exists())
        self.assertEqual(ir.next_root("5m"), "GC")
        stamped = self._stamps()
        self.assertEqual((stamped["GC"]["last_by"], stamped["GC"]["count"]), ("writer 5m", 1))
        self.assertEqual(ir.next_root("5m"), "ES")
        # MNQ and NQ are left with nothing between them: the 15-minute writer takes the second of the pair.
        self.assertEqual(ir.next_root("15m"), "NQ")
        self.assertEqual(ir.order(ROOTS), ["MNQ", "GC", "ES", "NQ"])
        self.assertEqual(ir.next_root("15m"), "MNQ")

    def test_two_writers_starting_together_take_different_instruments(self):
        # Nothing separates the four roots: the 5-minute writer's pick is gold, the 15-minute writer's the next name.
        self.assertEqual(ir.order(ROOTS, "5m")[0], "GC")
        self.assertEqual(ir.order(ROOTS, "15m")[0], "ES")
        self.assertEqual(ir.order(ROOTS, "1h")[0], "MNQ")

    def test_an_instrument_with_no_passing_strategy_comes_before_one_that_has_one(self):
        self.untested.append(_row("GC", "gc-pass", True))
        self.shelf.append(_row("NQ", "nq-fail", False))
        self.assertEqual(ir.order(ROOTS), ["ES", "MNQ", "NQ", "GC"])
        self.assertTrue(ir.has_passing("GC"))
        self.assertFalse(ir.has_passing("NQ"), "a row that fails the acceptance today is not a passing strategy")
        self.assertFalse(ir.has_passing("ES"))
        # A passing row filed later moves the instrument to the back once the scan is fresh; among the instruments
        # that have one, gold still leads while nothing is stamped.
        self.untested.append(_row("ES", "es-pass", True))
        ir.summary(fresh=True)
        self.assertEqual(ir.order(ROOTS), ["MNQ", "NQ", "GC", "ES"])

    def test_the_instrument_that_waited_longest_goes_first(self):
        (self.notes / "instrument_round.json").write_text(json.dumps({
            "ES": {"last_started": "2026-12-01 10:00:00", "last_by": "engine 1", "count": 3},
            "NQ": {"last_started": "2026-12-10 10:00:00", "last_by": "engine 6", "count": 1},
            "GC": {"last_started": "2026-12-15 10:00:00", "last_by": "writer 5m", "count": 2},
        }), encoding="utf-8")
        # MNQ was never started, so it waited longest of all; then ES, NQ and gold by their stamps.
        self.assertEqual(ir.order(ROOTS), ["MNQ", "ES", "NQ", "GC"])
        ir.touch("mnq", "engine 10")
        self.assertEqual(ir.order(ROOTS), ["ES", "NQ", "GC", "MNQ"])
        self.assertEqual(self._stamps()["MNQ"]["count"], 1)
        ir.touch("MNQ", "engine 11")
        self.assertEqual(self._stamps()["MNQ"]["count"], 2)
        self.assertEqual(self._stamps()["MNQ"]["last_by"], "engine 11")

    def test_the_stamps_are_seeded_from_the_proving_ledger(self):
        (self.notes / "proving").mkdir()
        (self.notes / "proving" / "stages.json").write_text(json.dumps({
            "a.pine|ES|5m": {"root": "ES", "timeframe": "5m", "updated": "2026-12-01 00:00:00"},
            "a.pine|NQ|5m": {"root": "NQ", "timeframe": "5m", "updated": "2026-12-05 00:00:00"},
            "b.pine|NQ|15m": {"root": "NQ", "timeframe": "15m", "updated": "2026-12-03 00:00:00"},
        }), encoding="utf-8")
        seeded = ir.stamps()
        self.assertEqual(seeded["NQ"], {"last_started": "2026-12-05 00:00:00", "last_by": "proving ledger", "count": 0})
        self.assertEqual(seeded["ES"]["last_started"], "2026-12-01 00:00:00")
        self.assertEqual(ir.order(ROOTS), ["GC", "MNQ", "ES", "NQ"])
        # The first stamp written keeps the seed.
        ir.touch("GC", "writer 5m")
        self.assertEqual(self._stamps()["NQ"]["last_by"], "proving ledger")

    def test_next_target_delegates_to_the_round(self):
        from futuresfund import delta_core

        self.assertEqual(delta_core.next_target("5m"), "GC")
        self.assertEqual(self._stamps()["GC"]["last_by"], "writer 5m")

    def test_the_root_of_a_row_knows_every_contract(self):
        self.assertEqual(ir.root_of_row({"contract": "GC1!"}), "GC")
        self.assertEqual(ir.root_of_row({"contract": "NG1!"}), "NG")
        self.assertEqual(ir.root_of_row({"contract": "LE1!"}), "LE")
        self.assertEqual(ir.root_of_row({"contract": "", "instrument": "gf"}), "GF")
        self.assertEqual(ir.root_of_row({"contract": "XX1!"}), "")


class StatusTests(_Fixture):
    def test_the_instruments_table_rows(self):
        self.untested += [
            _row("GC", "gc-a", True, win_rate=60.0, trades=200),
            _row("GC", "gc-b", True, win_rate=55.0, trades=300),
            _row("ES", "es-a", False, win_rate=70.0, trades=50),
        ]
        (self.notes / "instrument_round.json").write_text(json.dumps({
            "GC": {"last_started": "2026-12-15 10:00:00", "last_by": "writer 5m", "count": 2},
        }), encoding="utf-8")
        year = {"es-a|ES1!": {"checked_at": "2026-12-13 18:10", "passed": False, "win_rate": 30.0, "trades": 40},
                "gc-a|GC1!": {"checked_at": "2026-12-13 18:20", "passed": True, "win_rate": 58.0, "trades": 190}}
        with mock.patch("futuresfund.library_week.year_results", return_value=year):
            rows = ir.status()
        from futuresfund.roster import ENGINE_ROOTS

        self.assertEqual([row["root"] for row in rows], list(ENGINE_ROOTS))
        by_root = {row["root"]: row for row in rows}
        gold = by_root["GC"]
        self.assertTrue(gold["has_passing"])
        self.assertEqual((gold["best_id"], gold["best_win_rate"], gold["best_trades"], gold["best_passes"]), ("gc-a", 60.0, 200, True))
        self.assertEqual((gold["last_remeasured"], gold["under_bar_now"]), ("2026-12-13 18:20", 0))
        self.assertEqual((gold["last_touched"], gold["last_by"]), ("2026-12-15 10:00:00", "writer 5m"))
        self.assertGreater(gold["waiting_days"], 0)
        es = by_root["ES"]
        self.assertFalse(es["has_passing"])
        self.assertEqual((es["best_id"], es["best_passes"], es["under_bar_now"], es["last_remeasured"]), ("es-a", False, 1, "2026-12-13 18:10"))
        self.assertEqual((es["last_touched"], es["waiting_days"]), ("", None))
        # The round over the roots in research: ES, MNQ and NQ have no passing strategy and no stamp; gold has both.
        self.assertEqual([by_root[root]["next"] for root in ("ES", "MNQ", "NQ", "GC")], [1, 2, 3, 4])
        self.assertTrue(all(by_root[root]["in_round"] for root in ROOTS))
        self.assertEqual((by_root["NG"]["in_round"], by_root["NG"]["next"], by_root["NG"]["has_passing"]), (False, None, False))
        self.assertEqual(set(rows[0]), {
            "root", "has_passing", "rows", "best_id", "best_title", "best_contract", "best_timeframe", "best_win_rate",
            "best_trades", "best_passes", "last_remeasured", "under_bar_now", "last_touched", "last_by", "waiting_days",
            "in_round", "next",
        })

    def test_the_instruments_route(self):
        from fastapi import FastAPI
        from fastapi.testclient import TestClient
        from futuresfund.roster import ENGINE_ROOTS

        app = FastAPI()
        app.include_router(ir.router)
        with mock.patch("futuresfund.library_week.year_results", return_value={}):
            shown = TestClient(app).get("/api/instruments").json()
        self.assertEqual(len(shown), len(ENGINE_ROOTS))
        self.assertEqual([row["root"] for row in shown][:4], ["ES", "GC", "NQ", "YM"])
        self.assertEqual(shown[1]["next"], 1, "gold is next on an empty stamp file")


class HandoffStampTests(_Fixture):
    """strategy_team.handoff stamps the round only when a draft is queued: a reply sent back or a stopped desk leaves
    the stamps as they were, so a failing writer does not rotate the round through every instrument."""

    DESK = {"timeframe": "5m", "label": "5-minute", "developer": "5 min chart developer",
            "strategy_developer": "5 min strategy developer", "researcher": "Chart researcher", "engine": 2}
    # A fill the template takes: the two signals and nothing that places an order.
    SIGNALS = ("Title: Screen Test\n```pine\na_long = w1_first and close > open\na_short = w1_first and close < open\n"
               "b_long = w2_first and close > open\nb_short = w2_first and close < open\n```")
    # A fill that places its own orders is sent back.
    ORDERS = SIGNALS.replace("\n```", "\nif a_long\n    strategy.entry(\"L\", strategy.long)\n```")

    def _handoff(self, reply: str, stop: bool = False):
        from futuresfund import strategy_team
        from futuresfund.board import Board

        root = Path(self.tmp.name)
        picks = []

        def pick(timeframe=None, stamp=True, by=""):
            picks.append((timeframe, stamp))
            return "GC"

        board = Board()
        if stop:
            board.cancel.set()
        with mock.patch.object(strategy_team, "CREATED", root / "created"), \
                mock.patch.object(strategy_team, "DRAFTS", root / "drafts"), \
                mock.patch.object(strategy_team, "UNPROVEN", root / "unproven"), \
                mock.patch.object(strategy_team, "LEARNING", root / "learning"), \
                mock.patch.object(strategy_team, "LESSONS_PATH", root / "creation_lessons.json"), \
                mock.patch.object(strategy_team, "QUEUE_PATH", root / "queue.json"), \
                mock.patch.object(strategy_team, "TARGETS_PATH", root / "targets.json"), \
                mock.patch.object(strategy_team, "_ask", lambda *args, **kwargs: reply), \
                mock.patch("futuresfund.delta_core.coverage", return_value={}), \
                mock.patch("futuresfund.instrument_round.next_root", side_effect=pick), \
                mock.patch("futuresfund.learn.file_indicators", lambda *args, **kwargs: []), \
                mock.patch("futuresfund.exemplars.NOTES", root / "researchNotes"):
            outcome = strategy_team.handoff(board, [], "Created EMA Band", dict(self.DESK))
        return outcome, picks

    def test_a_reply_sent_back_or_a_stopped_desk_leaves_no_stamp(self):
        outcome, picks = self._handoff(self.ORDERS)
        self.assertEqual(outcome, "sent_back")
        self.assertEqual(picks, [("5m", False)], "the pick does not stamp; the queued draft does")
        self.assertFalse((self.notes / "instrument_round.json").exists())
        outcome, picks = self._handoff(self.SIGNALS, stop=True)
        self.assertEqual((outcome, picks), ("stopped", [("5m", False)]))
        self.assertFalse((self.notes / "instrument_round.json").exists())
        self.assertEqual(ir.stamps(), {})

    def test_a_queued_draft_stamps_its_instrument_once(self):
        outcome, picks = self._handoff(self.SIGNALS)
        self.assertEqual((outcome, picks), ("queued", [("5m", False)]))
        stamped = self._stamps()
        self.assertEqual(list(stamped), ["GC"])
        self.assertEqual((stamped["GC"]["last_by"], stamped["GC"]["count"]), ("writer 5m", 1))


if __name__ == "__main__":
    unittest.main()


class SeedTests(_Fixture):
    def test_gold_leads_once_even_with_a_stamp_seeded_from_the_proving_ledger(self):
        # The desk seeds the stamps from the proving ledger (count 0, last_by "proving ledger"), so on day one gold has a
        # stamp although the round never started it: it still goes first (owner, 2026-12-18: "GC is a good starting
        # point"), the next writer takes the next name, and after gold's own first start the longest wait rules.
        (self.notes / "instrument_round.json").write_text(json.dumps({
            "GC": {"last_started": "2026-12-15 10:00:00", "last_by": "proving ledger", "count": 0},
            "ES": {"last_started": "2026-12-01 10:00:00", "last_by": "proving ledger", "count": 0},
        }), encoding="utf-8")
        self.assertEqual(ir.order(ROOTS), ["GC", "MNQ", "NQ", "ES"])
        self.assertEqual(ir.order(ROOTS, "15m")[0], "GC", "the seed is its own group: nothing shares its stamp")
        self.assertEqual(ir.next_root("5m"), "GC")
        self.assertEqual(ir.order(ROOTS), ["MNQ", "NQ", "ES", "GC"])

    def test_only_instruments_a_strategy_can_be_filed_on_get_new_scripts(self):
        from unittest import mock

        with mock.patch("futuresfund.older_years.can_file", side_effect=lambda root, timeframe="5m": root in {"NQ", "ES"}):
            picks = [ir.next_root("5m") for _ in range(4)]
        self.assertEqual(sorted(picks[:2]), ["ES", "NQ"], "they take turns, also when one already has a passing strategy")
        self.assertLessEqual(set(picks), {"ES", "NQ"})
        with mock.patch("futuresfund.older_years.can_file", return_value=False):
            self.assertIn(ir.next_root("5m"), ROOTS, "with none to file on, the round's own order decides")
