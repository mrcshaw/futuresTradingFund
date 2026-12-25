"""New scripts go first, and drafts never pile up (owner, 2026-12-24).

2,037 drafts had waited since early December while the engines kept retuning old scripts. The writers now stop at
QUEUE_LIMIT unfinished drafts and start again only at zero, any chart engine tests a draft before anything else, a
draft whose test was cut off is queued again, and scripts already researched run only on the workers left over.
"""

import json
import threading
import time
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import mock

from futuresfund import engine_workers, learn, strategy_team
from futuresfund.board import Board


class DraftsDrainToZero(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.drafts = self.root / "draftStrategies"
        self.drafts.mkdir()
        for name, value in (("QUEUE_PATH", self.root / "queue.json"), ("TARGETS_PATH", self.root / "targets.json"),
                            ("DRAFTS", self.drafts), ("CREATED", self.root / "createdStrategies"), ("_draining", False)):
            patch = mock.patch.object(strategy_team, name, value)
            patch.start()
            self.addCleanup(patch.stop)

    def draft(self, name):
        (self.drafts / name).write_text('strategy("x")\n', encoding="utf-8")

    def test_the_writers_stop_at_the_limit_and_start_again_only_at_zero(self):
        self.assertTrue(strategy_team.writers_may_write())
        for number in range(strategy_team.QUEUE_LIMIT):
            self.assertTrue(strategy_team.writers_may_write())
            strategy_team.enqueue_script(f"created_{number}.pine")
        self.assertFalse(strategy_team.writers_may_write())
        for _ in range(strategy_team.QUEUE_LIMIT - 1):
            strategy_team.take_queued_script()
            self.assertFalse(strategy_team.writers_may_write())
        # The last one is off the queue but still being tested, so it counts.
        last = strategy_team.take_queued_script()
        learn.mark_developing(last)
        try:
            self.assertFalse(strategy_team.writers_may_write())
        finally:
            learn.clear_developing(last)
        self.assertTrue(strategy_team.writers_may_write())

    def test_a_draft_cut_off_by_a_stop_goes_back_to_the_front(self):
        self.draft("created_cut.pine")
        strategy_team.enqueue_script("created_cut.pine")
        strategy_team.enqueue_script("created_next.pine")
        board = Board()
        seen = {}

        def develop(board_, pause, name, slot):
            seen["first"] = engine_workers.goes_first(slot)
            seen["slot"] = slot
            return "stopped"

        with mock.patch.object(strategy_team, "_develop_queued", develop):
            self.assertEqual(strategy_team.develop_one(board, None, 7), "stopped")
        self.assertEqual(seen, {"first": True, "slot": 7})
        self.assertFalse(engine_workers.goes_first(7))
        self.assertEqual(strategy_team._read_queue(), ["created_cut.pine", "created_next.pine"])

    def test_a_passed_draft_is_not_queued_again_when_research_stops(self):
        created = self.root / "createdStrategies"
        created.mkdir()
        (created / "created_good.pine").write_text("x", encoding="utf-8")
        strategy_team.enqueue_script("created_good.pine")
        board = Board()
        board.cancel.set()
        with mock.patch.object(strategy_team, "_develop_queued", return_value="studied"):
            strategy_team.develop_one(board, None)
        self.assertEqual(strategy_team._read_queue(), [])

    def test_drafts_lost_by_a_restart_are_queued_again_ahead_of_the_rest(self):
        for name in ("created_a.pine", "created_b.pine", "created_waiting.pine"):
            self.draft(name)
        strategy_team.enqueue_script("created_waiting.pine")
        self.assertEqual(strategy_team.recover_drafts(), ["created_a.pine", "created_b.pine"])
        self.assertEqual(strategy_team._read_queue(), ["created_a.pine", "created_b.pine", "created_waiting.pine"])
        self.assertEqual(strategy_team.recover_drafts(), [])


class OldScriptsTakeWhatIsLeft(unittest.TestCase):
    def turns(self, workers, new, queued):
        for target, value in (("futuresfund.engine_workers.at_once", lambda: workers),
                              ("futuresfund.engine_workers.first_count", lambda: new[0]),
                              ("futuresfund.strategy_team._read_queue", lambda: ["d"] * queued[0])):
            patch = mock.patch(target, value)
            patch.start()
            self.addCleanup(patch.stop)
        return learn.OldScriptTurns()

    def test_only_the_spare_workers_go_to_old_scripts(self):
        new, queued = [1], [1]
        turns = self.turns(4, new, queued)
        self.assertEqual([turns.take(engine) for engine in (1, 2, 3)], [True, True, False])
        new[0], queued[0] = 0, 0
        self.assertTrue(turns.take(3))
        self.assertTrue(turns.take(5))
        self.assertFalse(turns.take(6))
        turns.give(1)
        self.assertTrue(turns.take(6))

    def test_nothing_old_starts_while_new_scripts_fill_the_workers(self):
        turns = self.turns(3, [2], [4])
        self.assertFalse(turns.take(1))

    def test_the_engine_that_waited_longest_goes_next(self):
        turns = self.turns(1, [0], [0])
        self.assertTrue(turns.take(1))
        self.assertFalse(turns.take(2))
        turns.give(1)
        self.assertFalse(turns.take(1))
        self.assertTrue(turns.take(2))

    def test_held_drafts_do_not_block_the_old_scripts(self):
        self.turns(2, [0], [9])
        board = Board()
        board.set_hold_new(True)
        self.assertTrue(learn.OldScriptTurns(board).take(1))

    def test_a_chart_without_a_turn_takes_only_a_new_script(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            learning, notes = root / "learningStrategies", root / "researchNotes"
            learning.mkdir()
            notes.mkdir()
            (learning / "old.pine").write_text('strategy("Old")\n', encoding="utf-8")
            run = {"attempts": 2, "trials": [{"trades": 8, "net_profit": 400}], "best": {"trades": 8, "net_profit": 400}}
            (notes / "old.json").write_text(json.dumps({"instruments": {"NQ": {"charts": {"15m": run}}}}), encoding="utf-8")
            with mock.patch.object(learn, "LEARNING", learning), mock.patch.object(learn, "NOTES", notes), \
                    mock.patch.object(learn, "CREATED", root / "createdStrategies"), \
                    mock.patch("futuresfund.learn.research_instruments", lambda: ["ES", "NQ"]):
                claims = learn.JobClaims()
                self.assertIsNone(claims.take("ES", "15m", False))
                (learning / "brand new.pine").write_text('strategy("New")\n', encoding="utf-8")
                self.assertEqual(claims.take("ES", "15m", False).name, "brand new.pine")
                self.assertEqual(claims.take("ES", "15m", True).name, "old.pine")


class ANewScriptGetsTheNextWorker(unittest.TestCase):
    def test_a_waiting_new_script_goes_ahead_of_an_old_one_that_waited_longer(self):
        desk = engine_workers.EngineDesk()
        order = []
        with mock.patch.object(engine_workers, "at_once", lambda: 1), \
                mock.patch.object(engine_workers, "memory_low", lambda: False):
            busy = desk._take_worker(1, None, None)

            def wait(slot):
                worker = desk._take_worker(slot, None, None)
                order.append(slot)
                time.sleep(0.05)
                desk._give_back(worker)

            old = threading.Thread(target=wait, args=(2,), daemon=True)
            old.start()
            time.sleep(0.2)
            engine_workers.put_first(5)
            self.addCleanup(engine_workers.put_first, 5, False)
            new = threading.Thread(target=wait, args=(5,), daemon=True)
            new.start()
            time.sleep(0.2)
            desk._give_back(busy)
            old.join(5)
            new.join(5)
        self.assertEqual(order, [5, 2])
        self.assertEqual(desk._waiting_first, set())


if __name__ == "__main__":
    unittest.main()
