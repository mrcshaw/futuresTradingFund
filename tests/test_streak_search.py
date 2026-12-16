import unittest
from datetime import datetime, timedelta
from unittest import mock

from futuresfund import streak_search as ss

THROUGH = "2026-12-11 16:00"


def trade(days_back: float, pnl: float) -> dict:
    moment = datetime.strptime(THROUGH, "%Y-%m-%d %H:%M") - timedelta(days=days_back)
    stamp = moment.strftime("%Y-%m-%d %H:%M")
    return {"in": stamp, "out": stamp, "pnl": pnl}


class Bar:
    def __init__(self, epoch):
        self.epoch = epoch


class MeasureTests(unittest.TestCase):
    def test_the_range_starts_at_midnight_seven_days_a_week_back(self):
        # TradingView's date range: the script starts cold on the first date.
        self.assertEqual(ss.range_start(THROUGH, 1), "2026-12-04 00:00")
        self.assertEqual(ss.range_start(THROUGH, 4), "2026-11-13 00:00")

    def test_a_range_holds_when_every_trade_won_and_every_week_traded(self):
        trades = [trade(1, 100), trade(3, 50), trade(8, 40), trade(10, 60), trade(15, 30), trade(16, 20),
                  trade(23, 10), trade(25, 10)]
        found = ss.measure(trades, THROUGH, 4)
        self.assertTrue(found["holds"])
        self.assertEqual((found["trades"], found["win"], found["profit"], found["busy_weeks"]), (8, 100.0, 320.0, 4))
        self.assertEqual(found["from"], "2026-11-13 00:00")

    def test_a_loss_or_a_thin_week_breaks_it(self):
        lost = ss.measure([trade(1, 100), trade(2, 50), trade(8, -5), trade(9, 40)], THROUGH, 2)
        self.assertFalse(lost["holds"])
        self.assertEqual(lost["run_weeks"], 1)
        self.assertIn("a loss in the week ending 2026-12-04", lost["ended_by"])
        thin = ss.measure([trade(1, 100), trade(2, 50), trade(9, 40)], THROUGH, 2)
        self.assertFalse(thin["holds"])
        self.assertIn("1 trade in the week", thin["ended_by"])

    def test_trades_before_the_range_are_not_counted(self):
        found = ss.measure([trade(1, 10), trade(2, 10), trade(9, -500)], THROUGH, 1)
        self.assertTrue(found["holds"])
        self.assertEqual(found["trades"], 2)


class ColdStreakTests(unittest.TestCase):
    # Owner, 2026-12-12: the table showed 7 winning trades from the year's run where TradingView, started on the row's
    # first date, took one. A streak is measured on a run started cold on its range, range by range.
    def run_cold(self, by_weeks):
        end = datetime.strptime(THROUGH, "%Y-%m-%d %H:%M")
        epoch = 1796853600

        def bars(_root, _timeframe, _frames, weeks):
            return [Bar(epoch - 7 * 86400 * (weeks or 60)), Bar(epoch)]

        def run(_candidate, _side, given, _setting):
            weeks = round((given[-1].epoch - given[0].epoch) / (7 * 86400))
            return {"trades": by_weeks(weeks)}

        with mock.patch.object(ss, "_bars", side_effect=bars), mock.patch.object(ss.wb, "_stamp", return_value=THROUGH):
            return ss.cold_streak({"root": "NQ", "timeframe": "5m"}, "both", {}, None, run)

    def test_the_streak_is_the_longest_range_that_held_started_cold(self):
        calls = []

        def by_weeks(weeks):
            calls.append(weeks)
            trades = [trade(7 * w + d, 10) for w in range(weeks) for d in (1, 2)]
            return trades + ([trade(7 * 5 + 3, -50)] if weeks >= 6 else [])   # the 6-week range holds a loss

        found = self.run_cold(by_weeks)
        self.assertEqual(calls, [1, 2, 3, 4, 5, 6])
        self.assertEqual((found["weeks"], found["trades"], found["per_week"]), (5, 10, 2.0))
        self.assertEqual((found["from"], found["through"]), ("2026-11-06 00:00", THROUGH))
        self.assertEqual((found["recent_win"], found["recent_trades"]), (100.0, 8))

    def test_a_cold_week_with_one_trade_is_no_streak_whatever_the_year_run_showed(self):
        found = self.run_cold(lambda weeks: [trade(0.2, 714)] if weeks == 1 else [trade(0.2, 714), trade(9, -701)])
        self.assertEqual((found["weeks"], found["trades"]), (0, 0))
        self.assertEqual((found["week_trades"], found["week_won"], found["week_from"]), (1, 1, "2026-12-04 00:00"))
        self.assertEqual((found["recent_trades"], found["recent_win"]), (2, 50.0))
        self.assertIn("1 trade in the week", found["ended_by"])


class RankTests(unittest.TestCase):
    def streak(self, weeks, per_week, win=100.0):
        trades = weeks * per_week
        run = [trade(7 * w + d + 1, 10) for w in range(weeks) for d in range(per_week)]
        held = ss.measure(run, THROUGH, weeks)
        recent = ss.measure(run, THROUGH, ss.MIN_WEEKS)
        self.assertEqual(held["trades"], trades)
        return ss.as_streak(held, {**recent, "win": win})

    def test_more_trades_in_less_time_beats_fewer_over_longer(self):
        # Owner, 2026-12-12: 12 trades in 4 weeks ranks above 10 trades over 5 weeks, both all won.
        self.assertGreater(ss.score(self.streak(4, 3)), ss.score(self.streak(5, 2)))

    def test_the_win_rate_comes_before_the_weeks(self):
        better = ss.search_streak(ss.measure([trade(1, 10), trade(2, 10), trade(8, 10), trade(9, -1), trade(10, 10)], THROUGH, 4))
        worse = ss.search_streak(ss.measure([trade(1, 10), trade(2, 10), trade(3, 10), trade(8, -1), trade(9, -1)], THROUGH, 4))
        self.assertGreater(better["recent_win"], worse["recent_win"])
        self.assertGreater(ss.score(better), ss.score(worse))


class VersionTests(unittest.TestCase):
    # 2026-12-12: a shorts-only copy's own run was listed as "Both sides".
    def test_a_one_side_copy_is_named_by_its_own_side(self):
        copy = {"params": {"desk_trade_side": "short"}}
        self.assertEqual(ss.own_side(copy), "short")
        self.assertEqual(ss.version_label(copy, "both"), "Shorts only")
        self.assertEqual(ss.version_label({"params": {}}, "both"), "Both sides")
        self.assertEqual(ss.version_label({"params": {}}, "long"), "Longs only")


class TableTests(unittest.TestCase):
    def row(self, market, title, weeks, trades=8):
        streak = {"weeks": weeks, "trades": trades, "profit": 100.0, "losses_recent": 0,
                  "per_week": trades / weeks, "recent_win": 100.0, "recent_trades": 8, "busy_weeks": 4}
        return {"market": market, "title": title, "streak": streak, "qualifies": weeks >= ss.MIN_WEEKS}

    def test_top_two_distinct_strategies_from_four_weeks(self):
        rows = [self.row("Nasdaq", "A", 6), self.row("Nasdaq", "A", 5), self.row("Nasdaq", "B", 4),
                self.row("Nasdaq", "C", 4, trades=6), self.row("Gold", "D", 3), self.row("Gold", "E", 2)]
        found = ss.table(rows)
        self.assertEqual([r["title"] for r in found["Nasdaq"]["top"]], ["B", "A"])
        self.assertIsNone(found["Nasdaq"]["best_short"])
        self.assertEqual(found["Gold"]["top"], [])
        self.assertEqual(found["Gold"]["best_short"]["title"], "D")
        self.assertEqual(sorted(r["order"] for m in found.values() for r in m["top"] + [m["best_short"]] if r), [1, 2, 3])


class SearchTests(unittest.TestCase):
    def test_keeps_a_value_that_scores_better_on_the_cold_four_weeks(self):
        base = {"key": "k", "title": "T", "root": "NQ", "timeframe": "5m", "market": "Nasdaq", "params": {"len": 10},
                "file": "f", "source_sha": "s"}
        inputs = [{"name": "len", "kind": "int", "default": 10, "min": 1, "max": 100, "options": []}]
        asked = []

        def bars(_root, _timeframe, _frames, weeks):
            asked.append(weeks)
            return [Bar(1796000000), Bar(1796853600)]

        def run(candidate, _side, _bars, _setting):
            good = int(candidate["params"]["len"]) // 5        # longer lengths win more of the newest weeks
            return {"trades": [trade(7 * back + day, 10.0 if back < good else -10.0) for back in range(4) for day in (1, 2)]}

        with mock.patch.object(ss.wb, "_script_for", return_value="//"), \
                mock.patch.object(ss, "_inputs", return_value=inputs), \
                mock.patch.object(ss, "_bars", side_effect=bars), \
                mock.patch.object(ss.wb, "_stamp", return_value=THROUGH), \
                mock.patch.object(ss.wb, "stop_over_cap", return_value=None):
            state = {}
            found = ss.search({"candidate": base, "side": "both"}, state, {}, tries=20, run=run)
        self.assertEqual(asked, [ss.MIN_WEEKS])                # the search runs cold on the last four weeks
        self.assertGreaterEqual(found["changed"]["len"], 20)
        self.assertEqual(found["search_streak"]["weeks"], 4)
        self.assertNotEqual(found["candidate"]["key"], "k")
        self.assertEqual(state["k:both"]["params"], found["changed"])

    def test_the_owners_script_is_not_moved(self):
        found = ss.search({"candidate": {"key": "k", "as_written": True, "root": "NQ", "timeframe": "5m"}, "side": "both"}, {}, {})
        self.assertEqual(found["tries"], 0)

    def test_desk_inputs_and_one_hour_exits_stay(self):
        inputs = [{"name": n, "kind": "int", "default": 1, "min": None, "max": None} for n in
                  ("trade_contracts", "pv", "stop_dollars", "tp_dollars", "ema_len", "desk_trade_side")]
        self.assertEqual([i["name"] for i in ss.tunable(inputs, "1h")], ["ema_len"])
        self.assertEqual([i["name"] for i in ss.tunable(inputs, "5m")], ["stop_dollars", "tp_dollars", "ema_len"])


if __name__ == "__main__":
    unittest.main()
