"""The Confluence researcher (owner, 2026-12-14): checklists where several strategies' signals agree on a trade.

"combine the signals of strategies to try to get a confluence for an entry ... a new feature in the application as
well, so we can have ongoing research for strategies that have a confluence checklist where multiple signals agree
on a trade."
"""

from __future__ import annotations

import gzip
import json
import math
import shutil
import time
import unittest
from datetime import datetime
from pathlib import Path
from unittest import mock
from zoneinfo import ZoneInfo

import numpy as np

from futuresfund import confluence as cf
from futuresfund import confluence_search as cs
from futuresfund import weekly_blend as wb
from futuresfund.backtrader_engine import Bar
from tests.test_weekly_blend import NotesHome

ROOT = Path(__file__).resolve().parent.parent
NY = ZoneInfo("America/New_York")


def at(stamp: str) -> int:
    return int(datetime.strptime(stamp, "%Y-%m-%d %H:%M").replace(tzinfo=NY).timestamp())


def flat_bars(first: str, count: int, step: int = 300, price: float = 100.0) -> list[Bar]:
    start = at(first)
    return [Bar(start + index * step, price, price + 1, price - 1, price, 10.0) for index in range(count)]


def candidate(title: str, key: str, through: str = "2026-10-30 16:45", root: str = "GC", timeframe: str = "15m", profit: float = 1000.0) -> dict:
    return {"key": key, "title": title, "file": f"{title}.txt", "root": root, "timeframe": timeframe, "market": "Gold",
            "params": {}, "source_sha": key, "tested_from": "2025-11-01 18:00", "tested_through": through,
            "noted_profit": profit, "source": "One-year list"}


def trades(stamps_and_pnl) -> dict:
    return {"trades": [{"in": stamp, "out": stamp, "side": "long", "pnl": pnl} for stamp, pnl in stamps_and_pnl]}


WHEN = {"unseen_from": "2026-11-16 00:00", "find_from": "2026-08-18 00:00"}


class WindowTests(unittest.TestCase):
    def test_the_unseen_days_start_at_midnight_28_days_before_the_last_bars_day(self):
        self.assertEqual(cf.windows(at("2026-12-14 16:55")), WHEN)

    def test_a_session_still_trading_is_left_for_the_next_pass(self):
        # Monday's session ended at 17:00; the bars from 18:00 belong to a session that is not over.
        bars = flat_bars("2026-12-14 16:30", 6) + flat_bars("2026-12-14 18:00", 12)
        kept = cf.session_end(bars, 300)
        self.assertEqual(wb._stamp(kept[-1].epoch), "2026-12-14 16:55")
        # After the close the whole session is kept.
        self.assertEqual(len(cf.session_end(bars[:6], 300)), 6)
        self.assertEqual(cf.session_end([], 300), [])

    def test_a_hole_is_ninety_open_minutes_without_a_bar_and_a_closure_is_not(self):
        morning = flat_bars("2026-12-08 09:00", 3)              # Tuesday 09:00, 09:05, 09:10
        later = flat_bars("2026-12-08 11:30", 2)                # the next bar at 11:30: 135 open minutes missing
        evening = flat_bars("2026-12-08 16:55", 1) + flat_bars("2026-12-08 18:00", 2)   # the daily halt
        short = flat_bars("2026-12-08 19:00", 1) + flat_bars("2026-12-08 20:00", 1)     # 55 minutes: not a hole
        bars = morning + later + evening + short
        self.assertEqual(cf.hole_places(bars, 300, "GC"), [2, 4])
        # 11:35 to 16:55 is a hole too (place 4); the halt (place 5) and the 55 minutes (place 7) are not.


class MemberChoiceTests(unittest.TestCase):
    def test_a_version_is_picked_on_its_own_trades_before_the_unseen_days_only(self):
        # Two versions of one strategy: the pool names both by the strategy's title.
        steady = candidate("Alpha", "steady")
        lucky = candidate("Alpha", "lucky")
        store = {
            # Ten trades on the find days, eight won.
            "steady": trades([(f"2026-09-{day:02d} 10:00", 100.0 if day % 5 else -100.0) for day in range(1, 11)]),
            # Ten on the find days, five won; then a perfect run on the unseen days, which must not be read.
            "lucky": trades([(f"2026-09-{day:02d} 10:00", 100.0 if day % 2 else -100.0) for day in range(1, 11)]
                            + [(f"2026-11-{day:02d} 10:00", 500.0) for day in range(17, 29)]),
        }
        chosen, left = cf.pick_versions([lucky, steady], "GC", "15m", store, WHEN, {})
        self.assertEqual(([row["key"] for row in chosen], left), (["steady"], []))
        # The version picked at the last search stays while it is still listed.
        chosen, _left = cf.pick_versions([lucky, steady], "GC", "15m", store, WHEN, {"alpha": "lucky"})
        self.assertEqual([row["key"] for row in chosen], ["lucky"])

    def test_a_version_tuned_on_the_unseen_days_is_not_used(self):
        late = candidate("Beta", "late", through="2026-12-01 16:45")
        unknown = candidate("Gamma", "unknown", through="")
        fine = candidate("Delta", "fine")
        chosen, left = cf.pick_versions([late, unknown, fine], "GC", "15m", {}, WHEN, {})
        self.assertEqual([row["key"] for row in chosen], ["fine"])
        self.assertEqual(sorted(row["name"] for row in left), ["Beta", "Gamma"])
        self.assertIn("tuned on the unseen days", left[0]["reason"])
        # Another chart's strategies are not this chart's.
        self.assertEqual(cf.pick_versions([fine], "NQ", "15m", {}, WHEN, {}), ([], []))

    def test_recall_is_the_share_of_its_own_entries_that_fall_on_its_signal(self):
        bars = flat_bars("2026-09-01 09:00", 40, 900)
        places = {bar.epoch: index for index, bar in enumerate(bars)}
        signal = np.zeros(40, dtype=np.int8)
        signal[[2, 4, 6, 8, 10, 12, 14, 16, 18]] = 1
        own = [{"in": wb._stamp(bars[index].epoch), "side": "long", "pnl": 1.0} for index in (2, 4, 6, 8, 10, 12, 14, 16, 18, 21, 23, 25)]
        self.assertEqual(cf.recall(signal, own, places, True), 75.0)
        # A strategy that fills on the next open entered one bar after its signal.
        late = [{"in": wb._stamp(bars[index + 1].epoch), "side": "long", "pnl": 1.0} for index in (2, 4, 6, 8, 10, 12, 14, 16, 18, 30)]
        self.assertEqual(cf.recall(signal, late, places, False), 90.0)
        # A short entry on a long signal is not carried, and under ten entries say nothing.
        self.assertEqual(cf.recall(signal, [{**trade, "side": "short"} for trade in own], places, True), 0.0)
        self.assertIsNone(cf.recall(signal, own[:9], places, True))

    def test_two_strategies_are_one_signal_only_when_each_falls_on_the_other(self):
        rare = np.zeros(200, dtype=np.int8)
        rare[[20, 60, 100, 140]] = 1
        standing = np.zeros(200, dtype=np.int8)
        standing[10:160] = 1
        near = np.zeros(200, dtype=np.int8)
        near[[21, 61, 99, 141]] = 1
        # Every rare signal sits inside the standing state, but the state is far more than those four bars.
        self.assertLess(cf.same_signal(rare, standing), 20.0)
        self.assertEqual(cf.same_signal(rare, near), 100.0)
        self.assertEqual(cf.same_signal(rare, -near), 0.0)

    def test_two_strategies_share_a_checklist_only_when_they_signal_the_same_way(self):
        count = 400
        breakout, follower, fader, lonely = (np.zeros(count, dtype=np.int8) for _ in range(4))
        for place in range(20, 380, 30):
            way = 1 if place % 60 == 20 else -1
            breakout[place] = way
            follower[place + 2] = way        # the same thing, two bars later
            fader[place + 1] = -way          # fades every breakout: the opposite thing
        lonely[50] = 1
        self.assertTrue(cf.lean(breakout, follower)["agrees"])
        faded = cf.lean(breakout, fader)
        self.assertFalse(faded["agrees"])
        self.assertGreater(faded["opposite"], faded["same"])
        self.assertFalse(cf.lean(breakout, lonely)["agrees"])     # they hardly meet
        members = [{"name": name, "key": name, "signal": values} for name, values in
                   (("Breakout", breakout), ("Follower", follower), ("Fader", fader))]
        found = {(pair["a"], pair["b"]): pair["agrees"] for pair in cf.pairings(members, 0, count - 1)}
        self.assertEqual(found, {("Breakout", "Follower"): True, ("Breakout", "Fader"): False, ("Follower", "Fader"): False})
        # Measured on the bars asked for only: none of those bars, no agreement.
        self.assertFalse(any(pair["agrees"] for pair in cf.pairings(members, 390, count - 1)))

    def test_the_search_tries_only_sets_whose_every_pair_agrees(self):
        from tests.test_confluence_search import made_bars, made_tape, shared_signals

        tape = made_tape(made_bars(11, 1500, 0.25, 20000.0))
        signals = shared_signals(5, tape.count, members=4)
        everything = cs.search(tape, signals, find=(0, tape.count - 1), exits=[(1000.0, 1500.0)], distinct=False)
        keys = list(signals)
        allowed = {frozenset((keys[0], keys[1])), frozenset((keys[1], keys[2])), frozenset((keys[0], keys[2]))}
        some = cs.search(tape, signals, find=(0, tape.count - 1), exits=[(1000.0, 1500.0)], distinct=False, allowed=allowed)
        self.assertLess(some["tried"], everything["tried"])
        self.assertGreater(some["tried"], 0)
        for row in some["rows"]:
            self.assertNotIn(keys[3], row["members"])
        self.assertEqual(cs.search(tape, signals, find=(0, tape.count - 1), exits=[(1000.0, 1500.0)], allowed=set())["tried"], 0)

    def test_one_script_under_two_titles_or_with_other_values_is_the_same_code(self):
        one = "m1_len = nz(34)\nm1_fast = ta.ema(close, m1_len)\nif close > m1_fast\n    cf1_sig := 1"
        two = "m2_len = nz(46)\nm2_fast = ta.ema(close, m2_len)\nif close > m2_fast\n    cf2_sig := 1\nm2_extra = 2.5"
        other = "m3_mid = ta.sma(close, 12)\nif ta.crossover(close, m3_mid)\n    cf3_sig := 1"
        self.assertEqual(cf.same_code(one, two), 100.0)
        self.assertLess(cf.same_code(one, other), 40.0)
        self.assertEqual(cf.same_code("", one), 0.0)


class RowTests(unittest.TestCase):
    def row(self, **changes) -> dict:
        base = {"key": "abc", "root": "GC", "timeframe": "15m", "unseen_from": "2026-11-16 00:00", "status": "following"}
        return {**base, **changes}

    def proved(self, verdict: str, through: str = "2026-12-14 16:45", bars: int = 1780) -> dict:
        unseen = {"trades": 4, "wins": 3, "win": 75.0, "profit": 900.0, "guessed": 0}
        return {"unseen": unseen, "after": {"trades": 0, "wins": 0, "win": None, "profit": 0.0}, "line": 46.2,
                "break_even": 41.1, "every_bar": {"trades": 100, "win": 46.2, "per_trade": 5.0}, "verdict": verdict,
                "goal": False, "matches": True, "differs": "", "bars": bars, "through": through, "trades": [],
                "guessed_too_many": False}

    def test_the_key_does_not_depend_on_the_order_of_the_strategies(self):
        one = cf.row_key("GC", "15m", ["b", "a"], 2, 3, "both", 1000, 1500)
        self.assertEqual(one, cf.row_key("GC", "15m", ["a", "b"], 2, 3, "both", 1000.0, 1500.0))
        self.assertNotEqual(one, cf.row_key("GC", "15m", ["a", "b"], 2, 5, "both", 1000, 1500))
        self.assertEqual(len(one), 16)

    def test_too_early_keeps_following_until_the_term_runs_out(self):
        row = self.row()
        soon = cf._apply(row, self.proved("too early"))
        self.assertEqual((soon["status"], soon.get("closed_at")), ("following", None))
        # The stored row is not changed in place.
        self.assertNotIn("unseen", row)
        late = cf._apply(row, self.proved("too early", through="2027-02-08 16:45"))
        self.assertEqual(late["status"], "too few trades")
        self.assertTrue(late["closed_at"])

    def test_a_verdict_is_written_as_it_is_and_a_row_that_does_not_hold_is_closed(self):
        held = cf._apply(self.row(), self.proved("held"))
        self.assertEqual((held["status"], held.get("closed_at")), ("held", None))
        lost = cf._apply(self.row(status="held"), self.proved("not held"))
        self.assertEqual(lost["status"], "not held")
        self.assertTrue(lost["closed_at"])
        # A range longer than a TradingView chart holds is flagged.
        self.assertTrue(cf._apply(self.row(), self.proved("held", bars=cf.TV_BARS + 1))["too_long"])
        self.assertFalse(held["too_long"])

    def test_a_good_run_clears_an_earlier_failure(self):
        row = cf._apply(self.row(error="the engine stalled", failures=3), self.proved("too early"))
        self.assertNotIn("error", row)
        self.assertNotIn("failures", row)
        failed = cf._failed(self.row(failures=cf.FAILED_PASSES - 1), RuntimeError("the script file is gone"))
        self.assertEqual((failed["status"], failed["failures"], failed["error"]),
                         ("could not be run", cf.FAILED_PASSES, "the script file is gone"))
        self.assertTrue(failed["closed_at"])
        self.assertEqual(cf._failed(self.row(), RuntimeError("x"))["status"], "following")

    def test_a_weight_is_trusted_for_a_week_and_never_taken_from_a_second_attempt(self):
        now = time.time()
        state = {"weights": {"a": {"weight": 4.0, "at": now}, "old": {"weight": 4.0, "at": now - 8 * 86400}, "plain": 4.0}}
        self.assertEqual(cf._known_weight(state, "a"), 4.0)
        for key in ("old", "plain", "missing"):
            self.assertIsNone(cf._known_weight(state, key), key)
        series = flat_bars("2026-12-10 09:00", 3)
        for attempts, timed in ((1, True), (2, False)):
            reply = {"plots": {"Signal 1": [0, 1, -1]}, "attempts": attempts}
            with mock.patch("futuresfund.pinets_engine.run_pinets_plots", return_value=reply), \
                    mock.patch.object(cf.sg, "probe_script", return_value="// probe"), \
                    mock.patch.object(cf.sg, "_number_of", return_value=1):
                signal, seconds = cf._probe({}, series, "5m", "GC")
            self.assertEqual(signal.tolist(), [0, 1, -1])
            self.assertEqual(seconds is not None, timed)

    def test_what_is_kept_for_retired_versions_and_earlier_weeks_is_forgotten(self):
        state = {"probes": {"a": 1, "gone": 2}, "weights": {"a": {"weight": 1.0, "at": 5}, "gone": 3.0},
                 "cold": {"a|2026-11-16 00:00": 1, "a|2026-11-09 00:00": 2, "gone|2026-11-16 00:00": 3},
                 "picked": {"GC 15m": {"Alpha": "a"}}}
        cf._prune(state, [candidate("Alpha", "a")])
        self.assertEqual(state["probes"], {"a": 1})
        self.assertEqual(state["weights"], {"a": {"weight": 1.0, "at": 5}})
        self.assertEqual(state["cold"], {"a|2026-11-16 00:00": 1})
        self.assertEqual(state["picked"], {"GC 15m": {"Alpha": "a"}})

    def search_job(self) -> dict:
        from tests.test_confluence_search import made_bars, shared_signals

        rows = made_bars(11, 1500, 0.25, 20000.0)
        return {"epochs": [row[0] for row in rows], "o": [row[1] for row in rows], "h": [row[2] for row in rows],
                "l": [row[3] for row in rows], "c": [row[4] for row in rows], "point": 20.0, "tick": 0.25, "bar_seconds": 300,
                "holes": [], "signals": shared_signals(5, len(rows)), "find": (0, len(rows) - 1),
                "exits": [(1000.0, 1500.0)], "runs": 1, "seed": 3}

    def test_the_search_runs_in_a_process_of_its_own(self):
        job = self.search_job()
        here = cs.search_job(job)
        apart = cf._search_apart(job)
        self.assertGreater(apart["found"]["tried"], 0)
        self.assertEqual(json.dumps(cf._plain(apart), sort_keys=True), json.dumps(cf._plain(here), sort_keys=True))

    def test_a_search_that_does_not_finish_is_never_run_in_the_desks_own_process(self):
        import subprocess

        job = self.search_job()
        ended = subprocess.CompletedProcess(args=[], returncode=137, stdout="", stderr="Killed")
        for outcome, said in ((mock.Mock(return_value=ended), "ended with code 137 (Killed)"),
                              (mock.Mock(side_effect=subprocess.TimeoutExpired("python", 5)), "more than 3 hours"),
                              (mock.Mock(side_effect=OSError("no memory")), "could not be started (no memory)")):
            with mock.patch("subprocess.run", outcome), mock.patch.object(cs, "search_job") as here:
                with self.assertRaises(RuntimeError) as raised:
                    cf._search_apart(job)
            self.assertIn(said, str(raised.exception))
            here.assert_not_called()

    def test_a_chart_whose_search_could_not_be_run_stays_due(self):
        year = flat_bars("2026-09-01 09:00", 9000, 900)
        when = cf.windows(int(year[-1].epoch))
        signal = np.zeros(len(year), dtype=np.int8)
        members = [{"name": name, "key": key, "signal": signal, "signals": 20, "recall": 90.0, "weight": 0.1, "per_trade": 1.0,
                    "repeats": 0.0, "standing": False, "caught_up": when["unseen_from"], "tuned_through": ""}
                   for name, key in (("Alpha", "a"), ("Beta", "b"))]
        with mock.patch.object(cf, "members_of", return_value=(members, [])), \
                mock.patch.object(cf, "_search_apart", side_effect=RuntimeError("its process ended with code 137")), \
                mock.patch.object(cf, "pairings", return_value=[{"a": "Alpha", "b": "Beta", "a_key": "a", "b_key": "b",
                                                                 "same": 9, "opposite": 0, "agrees": True}]), \
                mock.patch("traceback.print_exc"):
            block, rows = cf.search_chart("GC", "15m", year, [], [], {}, when, {}, {})
        self.assertEqual(rows, [])
        self.assertEqual(block["searched_at"], "")
        self.assertIn("could not be run", block["note"])
        self.assertIn("code 137", block["note"])
        self.assertTrue(cf._due(block, 0, False))

    def test_a_chart_is_searched_when_it_has_room_and_is_due(self):
        today = time.strftime("%Y-%m-%d %H:%M:%S")
        old = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(time.time() - (cf.SEARCH_DAYS + 1) * 86400))
        yesterday = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(time.time() - 2 * 86400))
        self.assertTrue(cf._due(None, 0, False))
        self.assertFalse(cf._due({"searched_at": today}, 0, False))
        self.assertTrue(cf._due({"searched_at": old}, 1, False))
        # Full: no search however old; asked for: at most once a day.
        self.assertFalse(cf._due({"searched_at": old}, cf.LIST_PER_CHART, False))
        self.assertFalse(cf._due({"searched_at": today}, 0, True))
        self.assertTrue(cf._due({"searched_at": yesterday}, 0, True))
        self.assertFalse(cf._due({"searched_at": yesterday}, 0, False))

    def test_numpy_numbers_are_written_as_plain_ones(self):
        found = cf._plain({"a": np.int64(3), "b": [np.float64(1.5), np.bool_(True)], "c": (1, "x"), 4: None})
        self.assertEqual(json.loads(json.dumps(found)), {"a": 3, "b": [1.5, True], "c": [1, "x"], "4": None})


class StoreTests(NotesHome):
    def saved(self, **rows) -> dict:
        return {"computed_at": "2026-12-14 21:00:00", "rows": rows, "pools": {}, "record": {"listed": len(rows), "not held": 0, "too few trades": 0}}

    def row(self, key: str = "aaaabbbbccccdddd", **changes) -> dict:
        base = {"key": key, "root": "GC", "timeframe": "15m", "market": "Gold", "title": "2 of 2: Alpha + Beta",
                "unseen_from": "2026-11-16 00:00", "clean_from": "2026-11-17 04:45", "found_at": "2026-12-14 21:00:00",
                "script": f"{key}.pine", "status": "following", "side": "both",
                "unseen": {"trades": 4, "wins": 3, "win": 75.0, "profit": 900.0}}
        return {**base, **changes}

    def test_the_paths_are_in_the_notes_folder_and_the_scripts_in_a_folder_of_their_own(self):
        self.assertEqual(cf.result_path(), self.home / "confluence.json")
        self.assertEqual(cf.state_path(), self.home / "confluence_state.json")
        self.assertEqual(cf.scripts_dir(), self.home / "confluence")

    def test_the_view_lists_the_rows_in_the_order_they_were_listed_with_the_record(self):
        first = self.row("1111111111111111", found_at="2026-12-10 09:00:00", status="held")
        second = self.row("2222222222222222", found_at="2026-12-14 21:00:00")
        wb._write(cf.result_path(), self.saved(**{second["key"]: second, first["key"]: first}))
        found = cf.view()
        self.assertEqual([row["key"] for row in found["rows"]], [first["key"], second["key"]])
        self.assertEqual((found["record"]["listed"], found["record"]["held"], found["record"]["following"]), (2, 1, 1))
        self.assertEqual(found["rules"]["held_trades"], cs.HELD_TRADES)
        self.assertIn("running", found["status"])
        # Nothing saved yet reads as the first pass not being done.
        self.assertEqual(cf.lines({"computed_at": ""}), ["Confluence researcher: the first pass has not finished yet."])
        self.assertIn("1 held on unseen bars", cf.lines(found)[0])

    def test_a_script_is_served_only_for_a_listed_row(self):
        row = self.row()
        wb._write(cf.result_path(), self.saved(**{row["key"]: row}))
        cf.scripts_dir().mkdir(parents=True)
        (cf.scripts_dir() / row["script"]).write_text("//@version=5\n// the checklist\n", encoding="utf-8")
        (self.home / "secret.pine").write_text("not yours", encoding="utf-8")
        found = cf.script(row["key"])
        self.assertEqual(found["pine"], "//@version=5\n// the checklist\n")
        self.assertIn("Strategy Tester date range from 2026-11-16", found["note"])
        self.assertIn("GC1! on the 15m chart only", found["note"])
        self.assertIn("took 4 trades and won 3", found["note"])
        self.assertEqual(found["side"], "both")
        self.assertIsNone(cf.script("../secret"))
        self.assertIsNone(cf.script("nothing"))

    def test_a_table_that_cannot_be_read_stops_the_pass_and_is_left_alone(self):
        cf.result_path().write_text('{"rows": {"a": ', encoding="utf-8")
        with self.assertRaises(RuntimeError):
            cf._load()
        self.assertEqual(cf.result_path().read_text(encoding="utf-8"), '{"rows": {"a": ')
        cf.result_path().unlink()
        self.assertEqual(cf._load()["rows"], {})

    def test_closed_rows_go_to_the_archive_with_their_scripts_after_a_week(self):
        old = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(time.time() - (cf.CLOSED_DAYS + 1) * 86400))
        gone = self.row("1111111111111111", status="not held", closed_at=old)
        fresh = self.row("2222222222222222", status="not held", closed_at=time.strftime("%Y-%m-%d %H:%M:%S"))
        open_row = self.row("3333333333333333")
        saved = self.saved(**{row["key"]: row for row in (gone, fresh, open_row)})
        cf.scripts_dir().mkdir(parents=True)
        (cf.scripts_dir() / gone["script"]).write_text("// gone", encoding="utf-8")
        self.assertEqual(cf._archive(saved), 1)
        self.assertEqual(sorted(saved["rows"]), [fresh["key"], open_row["key"]])
        self.assertFalse((cf.scripts_dir() / gone["script"]).exists())
        packed = list(cf.archive_dir().glob("confluence_*.json.gz"))
        self.assertEqual(len(packed), 1)
        with gzip.open(packed[0], "rt", encoding="utf-8") as handle:
            kept = json.load(handle)
        self.assertEqual(kept[gone["key"]]["pine"], "// gone")
        self.assertEqual(kept[gone["key"]]["status"], "not held")


class PassTests(NotesHome):
    """One pass with the engine and the search stood in for: what is followed, searched, saved and said."""

    def proof(self, verdict: str = "too early") -> dict:
        unseen = {"trades": 2, "wins": 2, "win": 100.0, "profit": 500.0, "guessed": 0}
        return {"unseen": unseen, "after": {"trades": 0, "wins": 0, "win": None, "profit": 0.0}, "line": 46.2,
                "break_even": 41.1, "every_bar": {"trades": 10, "win": 46.2, "per_trade": 1.0}, "verdict": verdict,
                "goal": False, "matches": True, "differs": "", "bars": 500, "through": "2026-12-14 16:45", "trades": [],
                "guessed_too_many": False}

    def run_pass(self, searches: list, proofs: list, verdict: str = "too early", pool=None, rows_found: int = 1,
                 prover=None, **settings):
        from futuresfund.board import Board

        board = Board()
        year = flat_bars("2026-12-10 09:00", 400, 900)

        def search(root, timeframe, _year, _versions, _left, _store, when, _state, rows, _ready=None, _keep=None):
            searches.append((root, timeframe))
            block = {"root": root, "timeframe": timeframe, "market": "Gold", "searched_at": time.strftime("%Y-%m-%d %H:%M:%S"),
                     "members": [], "left_out": [], "tried": 5, "passed": 2, "sets_passed": 1, "distinct": 1,
                     "chance": {"runs": 20, "as_good": 0, "beats": True}, "note": ""}
            new_rows = []
            for number in range(rows_found):
                key = cf.row_key(root, timeframe, ["a", "b"], 2, 3 + number, "both", 1000, 1500)
                if key in rows:
                    continue
                new_rows.append({
                    "key": key, "root": root, "timeframe": timeframe, "market": "Gold", "title": "2 of 2: Alpha + Beta",
                    "members": [], "need": 2, "of": 2, "window": 3 + number, "side": "both", "stop": 1000.0,
                    "target": 1500.0, "found": {"trades": 12, "win": 91.7}, "year": {}, "unseen_from": when["unseen_from"],
                    "clean_from": when["unseen_from"], "found_at": time.strftime("%Y-%m-%d %H:%M:%S"),
                    "found_through": "2026-12-14 16:45", "script": f"{key}.pine", "status": "following", "pine": "// frozen"})
            return block, new_rows

        def prove(pine, row, _year, _ready=None):
            proofs.append((row["key"], pine))
            return self.proof(verdict)

        prove = prover or prove

        pool = pool if pool is not None else [candidate("Alpha", "a"), candidate("Beta", "b")]
        with mock.patch.object(cf, "_BOARD", {"board": board}), \
                mock.patch.object(cf, "library_pool", lambda: pool), \
                mock.patch.object(wb, "fresh_trades", lambda: {}), \
                mock.patch.object(cf, "_year", lambda *_a: year), \
                mock.patch.object(cf, "search_chart", search), \
                mock.patch.object(cf, "prove", prove), \
                mock.patch("futuresfund.engine_workers.memory_low", lambda: False), \
                mock.patch("futuresfund.research_pause.is_paused", lambda root: False):
            result = cf.refresh(**settings)
        return result, board

    def test_a_pass_lists_what_the_search_found_freezes_its_script_and_reports(self):
        searches, proofs = [], []
        result, board = self.run_pass(searches, proofs)
        self.assertEqual((result["started"], result["listed"]), (True, 1))
        self.assertEqual(searches, [("GC", "15m")])
        saved = json.loads(cf.result_path().read_text(encoding="utf-8"))
        row = next(iter(saved["rows"].values()))
        self.assertEqual((row["status"], row["unseen"]["trades"], row["screen_matches"]), ("following", 2, True))
        self.assertNotIn("pine", row)
        self.assertEqual((cf.scripts_dir() / row["script"]).read_text(encoding="utf-8"), "// frozen")
        self.assertEqual(saved["record"]["listed"], 1)
        self.assertEqual(saved["pools"]["GC 15m"]["tried"], 5)
        # The store is not read as a research note: none of the keys the note readers look for.
        self.assertFalse({"instruments", "best", "trials", "profitable", "charts", "file"} & set(saved))
        said = [message["text"] for message in board.snapshot()["messages"] if message.get("author") == "Confluence researcher"]
        self.assertTrue(any("Confluence checklists as of" in text for text in said))
        self.assertEqual(board.snapshot()["agent_status"]["Confluence researcher"], "idle")
        self.assertFalse(cf.status()["running"])

    def test_the_next_pass_follows_the_row_and_does_not_search_the_chart_again_that_day(self):
        searches, proofs = [], []
        self.run_pass(searches, proofs)
        saved = json.loads(cf.result_path().read_text(encoding="utf-8"))
        key = next(iter(saved["rows"]))
        # New bars since: the row's last follow is older than the chart's newest bar.
        saved["rows"][key]["followed_through"] = "2026-12-11 16:45"
        wb._write(cf.result_path(), saved)
        searches.clear()
        proofs.clear()
        self.run_pass(searches, proofs, verdict="not held")
        self.assertEqual(searches, [])
        self.assertEqual(proofs, [(key, "// frozen")])
        saved = json.loads(cf.result_path().read_text(encoding="utf-8"))
        self.assertEqual(saved["rows"][key]["status"], "not held")
        self.assertEqual((saved["record"]["listed"], saved["record"]["not held"]), (1, 1))
        # It is closed, so a third pass neither follows nor counts it again.
        proofs.clear()
        self.run_pass(searches, proofs)
        self.assertEqual(proofs, [])
        self.assertEqual(json.loads(cf.result_path().read_text(encoding="utf-8"))["record"]["not held"], 1)

    def test_a_row_that_fails_the_day_it_is_listed_is_counted(self):
        # The unseen days are there before the search runs, so a row can have its ten trades, and fail, at once.
        self.run_pass([], [], verdict="not held")
        saved = json.loads(cf.result_path().read_text(encoding="utf-8"))
        row = next(iter(saved["rows"].values()))
        self.assertEqual(row["status"], "not held")
        self.assertTrue(row["closed_at"])
        self.assertEqual((saved["record"]["listed"], saved["record"]["not held"]), (1, 1))
        self.assertIn("1 listed in all, 1 did not hold", cf.lines()[0])

    def test_a_pass_that_is_stopped_keeps_what_the_chart_had_done(self):
        proved = []

        def prover(_pine, row, _year, _ready=None):
            if proved:
                raise cf._Stop("memory stayed low")
            proved.append(row["key"])
            return self.proof()

        result, _board = self.run_pass([], [], rows_found=2, prover=prover)
        self.assertEqual((result["listed"], result["stopped"]), (1, "memory stayed low"))
        saved = json.loads(cf.result_path().read_text(encoding="utf-8"))
        self.assertEqual(list(saved["rows"]), proved)
        self.assertEqual((cf.scripts_dir() / saved["rows"][proved[0]]["script"]).read_text(encoding="utf-8"), "// frozen")
        self.assertEqual(saved["record"]["listed"], 1)
        # No frozen script is left without its row.
        self.assertEqual([path.name for path in cf.scripts_dir().iterdir()], [f"{proved[0]}.pine"])
        # The chart's search is not marked as done, so the next pass looks again for the row it did not reach.
        self.assertNotIn("GC 15m", saved["pools"])
        self.assertFalse(cf.status()["running"])

    def test_a_row_whose_script_cannot_be_run_is_closed_after_five_passes(self):
        self.run_pass([], [])
        saved = json.loads(cf.result_path().read_text(encoding="utf-8"))
        key = next(iter(saved["rows"]))
        saved["rows"][key]["followed_through"] = "2026-12-11 16:45"
        wb._write(cf.result_path(), saved)

        def broken(_pine, _row, _year, _ready=None):
            raise RuntimeError("the engine stalled")

        for number in range(1, cf.FAILED_PASSES + 1):
            with mock.patch("traceback.print_exc"):
                self.run_pass([], [], prover=broken)
            row = json.loads(cf.result_path().read_text(encoding="utf-8"))["rows"][key]
            self.assertEqual((row["failures"], row["error"]), (number, "the engine stalled"))
            self.assertEqual(row["status"], "could not be run" if number == cf.FAILED_PASSES else "following")
        saved = json.loads(cf.result_path().read_text(encoding="utf-8"))
        self.assertTrue(saved["rows"][key]["closed_at"])
        self.assertEqual(saved["record"]["could not be run"], 1)
        self.assertIn("1 could not be run", cf.lines()[0])
        # Closed: the engine is not sent the script again.
        proofs = []
        self.run_pass([], proofs)
        self.assertEqual(proofs, [])

    def test_a_chart_with_kept_rows_and_no_library_strategy_is_followed_once(self):
        self.run_pass([], [], rows_found=2)
        saved = json.loads(cf.result_path().read_text(encoding="utf-8"))
        for row in saved["rows"].values():
            row["followed_through"] = "2026-12-11 16:45"
        wb._write(cf.result_path(), saved)
        proofs = []
        self.run_pass([], proofs, pool=[candidate("Alpha", "c", root="NQ", timeframe="5m"),
                                        candidate("Beta", "d", root="NQ", timeframe="5m")], markets=["GC"])
        self.assertEqual(sorted(key for key, _pine in proofs), sorted(saved["rows"]))

    def test_an_empty_library_changes_nothing(self):
        wb._write(cf.result_path(), {"rows": {}, "pools": {}, "record": {"listed": 7}})
        with self.assertRaises(RuntimeError):
            self.run_pass([], [], pool=[])
        self.assertEqual(json.loads(cf.result_path().read_text(encoding="utf-8"))["record"]["listed"], 7)

    def test_only_the_markets_asked_for_are_looked_at(self):
        searches = []
        pool = [candidate("Alpha", "a"), candidate("Beta", "b"), candidate("Alpha", "c", root="NQ", timeframe="5m"),
                candidate("Beta", "d", root="NQ", timeframe="5m"), candidate("Odd", "e", root="GC", timeframe="2m")]
        self.run_pass(searches, [], pool=pool, markets=["NQ"])
        self.assertEqual(searches, [("NQ", "5m")])
        # Without a market: every research chart that has strategies, and no 2-minute chart.
        searches.clear()
        self.run_pass(searches, [], pool=pool)
        self.assertEqual(searches, [("GC", "15m")])


class WiringTests(unittest.TestCase):
    def test_the_page_its_sortable_tables_and_its_routes_are_there(self):
        from futuresfund import server

        static = Path(server.__file__).resolve().parent / "static"
        html = (static / "index.html").read_text(encoding="utf-8")
        app = (static / "app.js").read_text(encoding="utf-8")
        styles = (static / "styles.css").read_text(encoding="utf-8")
        self.assertIn('<section class="book blends-page" id="confluence" hidden>', html)
        self.assertIn('{ name: "Confluence", id: "confluence"', app)
        # Listed with the other pages, ahead of the tail other tests pin.
        self.assertEqual(app.count('"workflow", "confluence", "chart", "live", "blends"'), 3)
        self.assertIn('document.querySelector("#confluence").hidden = state.channel !== "confluence";', app)
        self.assertEqual(app.count('if (state.channel === "confluence") ensureConfluence();'), 2)
        # Every table sorts by every heading (owner, 2026-11-30).
        for table, holder in (("confluence-table", "sort"), ("confluence-charts", "chartSort"), ("confluence-members", "memberSort")):
            start = html.index(f'<table id="{table}">')
            head = html[start:html.index("</thead>", start)]
            self.assertGreater(head.count("<th data-sort="), 6, table)
            self.assertEqual(head.count("<th>") + head.count("<th "), head.count("<th data-sort="), table)
            self.assertIn(f'markSorted("#{table}", confluenceState.{holder})', app)
            self.assertIn(f"#{table} th[data-sort]", styles)
        # The default order is the verdict, and inside it the win rate first, then more trades (owner, 2026-12-12).
        self.assertIn('sort: { key: "status", dir: "asc" }', app)
        self.assertIn("/api/confluence/script?key=", app)
        paths = {route.path for route in server.app.routes}
        self.assertTrue({"/api/confluence", "/api/confluence/refresh", "/api/confluence/script"} <= paths)

    def test_the_researcher_has_a_seat_on_the_desk(self):
        from futuresfund.roster import ROSTER, TASKS

        seat = next(agent for agent in ROSTER if agent["name"] == cf.RESEARCHER)
        self.assertEqual((seat["team"], seat["votes"], seat["report"]), ("Research", False, "confluence_report"))
        self.assertGreaterEqual(len(seat["responsibilities"]), 2)
        self.assertIn(cf.RESEARCHER, TASKS)


MEMBER_HEAD = '''//@version=5
strategy("{title}", overlay=true, initial_capital=50000, default_qty_type=strategy.fixed, default_qty_value=1, pyramiding=0, process_orders_on_close=true, calc_on_every_tick=false, commission_type=strategy.commission.cash_per_contract, commission_value=5.50, slippage=1)
'''
CROSS = MEMBER_HEAD.format(title="EMA cross") + '''fast = ta.ema(close, 5)
slow = ta.ema(close, 20)
if ta.crossover(fast, slow) and strategy.position_size <= 0
    strategy.entry("Long", strategy.long)
if ta.crossunder(fast, slow) and strategy.position_size >= 0
    strategy.entry("Short", strategy.short)
'''
MIDDLE = MEMBER_HEAD.format(title="Middle line") + '''mid = ta.sma(close, 12)
bool up = ta.crossover(close, mid)
bool dn = ta.crossunder(close, mid)
if up
    strategy.entry("Long", strategy.long)
else if dn
    strategy.entry("Short", strategy.short)
'''


def wave_bars(days: int) -> list[Bar]:
    """Five-minute ES bars on a wave over whole sessions, 18:00 to 16:55 New York, from Sunday 2026-11-01."""
    out, price, number = [], 6000.0, 0
    for day in range(days):
        start = at("2026-11-01 18:00") + day * 86400
        moment = datetime.fromtimestamp(start, NY)
        if moment.weekday() in (4, 5):               # no session opens on Friday or Saturday evening
            continue
        for index in range(276):
            close = price + math.sin(number / 7.0) * 6.0 + (2.0 if number % 5 == 0 else -0.5) + math.sin(number / 90.0) * 3.0
            out.append(Bar(start + index * 300, price, max(price, close) + 1.5, min(price, close) - 1.5, close, 100.0 + number % 9))
            price = close
            number += 1
    return out


@unittest.skipUnless(shutil.which("node") and (ROOT / ".tools" / "pinets" / "node_modules").is_dir(), "PineTS is not installed here")
class EngineTests(NotesHome):
    """The whole path on the real engine: signals read, a checklist found, its script run cold and checked."""

    def test_a_checklist_is_found_built_and_run_and_the_engine_agrees_with_the_desks_replay(self):
        year = wave_bars(16)
        scripts = {"cross": CROSS, "middle": MIDDLE}
        versions = [candidate("EMA cross", "cross", through="2026-11-02 16:00", root="ES", timeframe="5m"),
                    candidate("Middle line", "middle", through="2026-11-02 16:00", root="ES", timeframe="5m")]
        when = {"unseen_from": "2026-11-12 00:00", "find_from": "2026-11-03 00:00"}
        state: dict = {}
        with mock.patch.object(wb, "run_text", lambda row, pine=None: scripts[row["key"]]), \
                mock.patch("futuresfund.pinets_engine._lead_for", lambda *_a, **_k: []), \
                mock.patch("futuresfund.session_reach.session_reach", lambda root: 4000.0), \
                mock.patch.object(cf, "NULL_RUNS", 3), \
                mock.patch.dict(cs.RULES, {"min_trades": 4, "min_half_trades": 1, "min_factor": 0.0, "max_guessed": 100.0}):
            block, rows = cf.search_chart("ES", "5m", year, versions, [], {}, when, state, {})
            self.assertEqual([member["name"] for member in block["members"]], ["EMA cross", "Middle line"])
            self.assertEqual(block["left_out"], [])
            self.assertGreater(block["tried"], 0)
            self.assertTrue(rows, block)
            row = rows[0]
            pine = row.pop("pine")
            proved = cf.prove(pine, row, year)
        self.assertIn("// TradingView check: Strategy Tester date range from 2026-11-12", pine)
        self.assertIn('strategy("Confluence ES 5m 2 of 2 EMA cross + Middle line"', pine)
        # The probes were kept, so the next pass on the same bars reads no signal twice.
        self.assertEqual(sorted(state["probes"]), ["cross", "middle"])
        self.assertEqual(sorted(state["cold"]), ["cross|2026-11-12 00:00", "middle|2026-11-12 00:00"])
        # The engine's cold run is the desk's own replay of the same signals, trade for trade.
        self.assertEqual((proved["matches"], proved["differs"]), (True, ""))
        self.assertGreater(proved["unseen"]["trades"], 0)
        self.assertEqual(proved["verdict"], cs.verdict(proved["unseen"], proved["line"]))
        self.assertEqual(json.loads(json.dumps(cf._plain({**row, **proved})))["key"], row["key"])


if __name__ == "__main__":
    unittest.main()
