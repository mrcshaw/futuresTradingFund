"""The account mix: 2 of every 4 weeks up and no week worse than the limit, judged on strategies run together."""

from __future__ import annotations

import unittest
from datetime import date, datetime, timedelta, timezone

from futuresfund import account_mix, objective

WEEKS = [(date(2025, 11, 3) + timedelta(weeks=i)).isoformat() for i in range(30)]


def series(values):
    return dict(zip(WEEKS, values))


def row(name, contract, values, profit=None):
    weeks = series(values)
    return {"id": name, "title": name, "contract": contract, "timeframe": "15m", "params": {"stop_dollars": 250},
            "net_profit": profit if profit is not None else sum(weeks.values()), "weekly": {"weeks": 30, "by_week": weeks}}


# Down in every other pair of weeks: two losing weeks in a row never happen together in the mix below.
A = [500, 500, -400, -400] * 7 + [500, 500]
B = [-400, -400, 500, 500] * 7 + [-400, -400]


class AccountMixTests(unittest.TestCase):
    def test_a_mix_covers_the_other_strategys_bad_weeks(self):
        alone = account_mix.judge([series(A)])
        self.assertTrue(alone["passes"])  # 2 of every 4 up on its own
        together = account_mix.judge([series(A), series(B)])
        self.assertEqual(together["worst_week"], 100.0)
        self.assertEqual(together["weeks_up"], 30)

    def test_three_down_weeks_in_four_fail(self):
        values = [600, -100, -100, -100] * 7 + [600, 600]
        found = account_mix.judge([series(values)])
        self.assertGreater(found["short_runs"], 0)
        self.assertFalse(found["passes"])

    def test_a_week_worse_than_the_limit_fails(self):
        values = list(A)
        values[6] = -1200  # a losing week made worse
        found = account_mix.judge([series(values)], -1000.0)
        self.assertEqual(found["weeks_over_limit"], 1)
        self.assertFalse(found["passes"])
        self.assertTrue(account_mix.judge([series(values)], -1500.0)["passes"])

    def test_only_weeks_all_strategies_were_tested_on_count(self):
        short = dict(list(series(B).items())[2:])
        found = account_mix.judge([series(A), short])
        self.assertEqual(found["weeks"], 28)
        self.assertEqual(found["from"], WEEKS[2])

    def test_find_keeps_one_strategy_per_market(self):
        rows = [row("nq", "NQ1!", A), row("mnq", "MNQ1!", B), row("ym", "YM1!", B)]
        found = account_mix.find(rows, store={}, top=10)
        for mix in found["passing"]:
            markets = [m["market"] for m in mix["members"]]
            self.assertEqual(len(markets), len(set(markets)))
        # nq, mnq, ym alone, then nq+ym and mnq+ym: nq+mnq share the Nasdaq.
        self.assertEqual(found["mixes_tried"], 5)
        self.assertEqual(found["passing"][0]["members"][0]["id"] in {"nq", "ym", "mnq"}, True)

    def test_rows_without_weeks_are_listed_not_mixed(self):
        bare = {"id": "old", "title": "old", "contract": "ES1!", "timeframe": "5m", "params": {}, "weekly": {"weeks": 52}}
        found = account_mix.find([row("nq", "NQ1!", A), bare], store={})
        self.assertEqual(found["with_weeks"], 1)
        self.assertEqual([m["id"] for m in found["without_weeks"]], ["old"])

    def test_a_rerun_fills_in_the_weeks(self):
        from futuresfund import micro_account

        bare = {"id": "old", "title": "old", "contract": "ES1!", "timeframe": "5m", "params": {}}
        # A rerun of an ES chart counts its weeks on MES and says so.
        store = {account_mix.row_key(bare): {"by_week": series(B), "trades_on": "MES"}}
        self.assertEqual(len(account_mix.weeks_of(bare, store, micro_account.DEFAULTS)), 30)
        # Weeks kept without that mark are in full-size dollars, so they wait for a new rerun.
        old = {account_mix.row_key(bare): {"by_week": series(B)}}
        self.assertEqual(account_mix.weeks_of(bare, old, micro_account.DEFAULTS), {})

    def test_the_sentences_and_the_hindsight_check(self):
        found = account_mix.find([row("nq", "NQ1!", A), row("ym", "YM1!", B)], store={})
        text = "\n".join(account_mix.lines(found))
        self.assertIn("at least 2 of every 4 weeks", text)
        self.assertIn("Picked on the first half", text)
        self.assertIn("after", found["hindsight"])


class CalendarWeekTests(unittest.TestCase):
    def test_weekly_results_keeps_profit_by_calendar_week(self):
        # Two full weeks of 15-minute session bars, Sunday 6pm to Friday 5pm New York.
        start = datetime(2026, 1, 4, 23, 0, tzinfo=timezone.utc)  # Sunday 6pm New York in UTC
        epochs = [int((start + timedelta(days=d, hours=h)).timestamp()) for w in (0, 7) for d in range(w, w + 5) for h in range(0, 20)]
        trades = [{"exit_time": "2026-01-06 10:00", "pnl": 300.0}, {"exit_time": "2026-01-13 10:00", "pnl": -120.0}]
        found = objective.weekly_results(trades, epochs)
        self.assertEqual(found["by_week"], {"2026-01-05": 300.0, "2026-01-12": -120.0})


if __name__ == "__main__":
    unittest.main()
