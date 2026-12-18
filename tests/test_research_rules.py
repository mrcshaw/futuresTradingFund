"""Research turns daily caps off, then can add them once, and keeps the take profit larger than the stop."""

import unittest


class ResearchRuleTests(unittest.TestCase):
    def test_research_starts_without_daily_limits_and_with_the_reward_floor(self):
        from futuresfund.research_rules import prepare_research

        prepared = prepare_research({
            "use_daily_limits": True,
            "daily_loss_limit": 600.0,
            "daily_profit_cap": 2500.0,
            "max_daily_trades": 4,
            "stop_dollars": 100.0,
            "tp_dollars": 100.0,
            "length": 10,
        })
        self.assertFalse(prepared["use_daily_limits"])
        self.assertEqual(prepared["daily_loss_limit"], 0.0)
        self.assertEqual(prepared["daily_profit_cap"], 0.0)
        self.assertEqual(prepared["max_daily_trades"], 4)
        self.assertEqual(prepared["stop_dollars"], 100.0)
        self.assertGreater(prepared["tp_dollars"], 100.0)

    def test_a_stop_of_100_keeps_the_take_profit_larger(self):
        from futuresfund.learn import _clamp_plan

        held = _clamp_plan({"stop_dollars": 100, "tp_dollars": 100, "length": 10}, {})
        self.assertEqual(held["tp_dollars"], 200)
        # A point pair follows the pair rule too: the take profit is at most 3.0 times the stop.
        higher = _clamp_plan({"stop_points": 10, "take_profit_points": 80}, {})
        self.assertEqual(higher["take_profit_points"], 30)

    def test_raising_the_stop_keeps_the_take_profit_larger(self):
        from futuresfund.research_rules import focus_keys, hold_reward

        before = {"stop_dollars": 100.0, "tp_dollars": 120.0}
        after = hold_reward({"stop_dollars": 150.0, "tp_dollars": 120.0})
        self.assertGreater(after["tp_dollars"], 150.0)
        self.assertEqual(focus_keys(before, after), ["stop_dollars"])

    def test_the_dollar_stop_stays_under_1000_and_the_target_follows_the_pair(self):
        from futuresfund.learn import _clamp_plan
        from futuresfund.research_rules import hold_reward

        # The cap is $1,000 on the full-size chart (owner, 2026-12-18), $100 on one micro; the take profit keeps the
        # bracket the plan asked for, snapped to 2.0, 2.5 or 3.0 times the stop.
        held = hold_reward({"stop_dollars": 6400, "tp_dollars": 7000})
        self.assertEqual(held["stop_dollars"], 1000)
        self.assertEqual(held["tp_dollars"], 2000)
        self.assertEqual(hold_reward({"stop_dollars": 2000, "tp_dollars": 6000}), {"stop_dollars": 1000, "tp_dollars": 3000})
        clamped = _clamp_plan({"stop_dollars": 5600.0, "tp_dollars": 6000.0, "length": 10}, {})
        self.assertEqual(clamped["stop_dollars"], 1000.0)
        self.assertEqual(clamped["tp_dollars"], 2000.0)
        self.assertEqual(clamped["length"], 10)

    def test_a_library_profit_keeps_the_opening_and_a_smaller_profit_walks_the_exits_up(self):
        from unittest.mock import patch

        from futuresfund.learn import next_plan

        origin = {"stop_pct": 0.1, "tp_pct": 1.0, "length": 10}
        limits = {"use_profit": True, "min_profit": 1000.0}
        with patch("futuresfund.book.strategy_acceptance", return_value=limits):
            kept = next_plan(origin, [{
                "params": dict(origin), "net_profit": 1500, "max_drawdown": 200, "trades": 10,
            }])
            short = next_plan(origin, [{
                "params": dict(origin), "net_profit": 500, "max_drawdown": 200, "trades": 10,
            }])
            losing = next_plan(origin, [{
                "params": dict(origin), "net_profit": -400, "max_drawdown": 200, "trades": 10,
            }])
            # A stop past the cap in an earlier run does not end the walk: the next pair of the ladder is measured.
            capped = next_plan(origin, [
                {"params": dict(origin), "net_profit": -400, "max_drawdown": 200, "trades": 10},
                {"params": {"stop_pct": 10.4, "tp_pct": 1.0, "length": 10}, "net_profit": -300, "max_drawdown": 200, "trades": 10},
            ])
            # Every pair of the ladder measured: the indicators start from the pair with the best profit / drawdown.
            from futuresfund.research_rules import TARGET_MULTIPLES, exit_ladder

            best = next_plan(origin, [
                {"params": dict(origin), "net_profit": -400, "max_drawdown": 200, "trades": 10},
                *({"params": {"stop_pct": stop, "tp_pct": round(stop * times, 4), "length": 10},
                   "net_profit": -50 if (stop, times) == (1.0, 2.5) else -300, "max_drawdown": 200, "trades": 10}
                  for stop in exit_ladder("stop_pct") for times in TARGET_MULTIPLES),
            ])
            dollars = next_plan(
                {"stop_dollars": 50.0, "tp_dollars": 500.0, "length": 10},
                [{"params": {"stop_dollars": 50.0, "tp_dollars": 500.0, "length": 10}, "net_profit": -250, "max_drawdown": 40, "trades": 8}],
            )
        self.assertEqual(kept["stop_pct"], 0.1)
        self.assertEqual(kept["tp_pct"], 1.0)
        self.assertNotEqual(kept["length"], 10)
        # The first pair is $100 of the $50,000 account, 0.2 percent, with the take profit at 2.0 times it.
        self.assertEqual(short["stop_pct"], 0.2)
        self.assertEqual(short["tp_pct"], 0.4)
        self.assertEqual(losing["stop_pct"], 0.2)
        self.assertEqual(losing["tp_pct"], 0.4)
        self.assertEqual(losing["length"], 10)
        self.assertEqual(capped["stop_pct"], 0.2)
        self.assertEqual(capped["tp_pct"], 0.4)
        self.assertEqual(best["stop_pct"], 1.0)
        self.assertEqual(best["tp_pct"], 2.5)
        self.assertNotEqual(best["length"], 10)
        self.assertEqual(dollars["stop_dollars"], 100.0)
        self.assertEqual(dollars["tp_dollars"], 200.0)

    def test_the_opening_pair_and_the_ladder_of_pairs(self):
        from unittest.mock import patch

        from futuresfund.learn import _raise_stop_hundred, _raise_target_hundred, _search, _start_on_the_ladder
        from futuresfund.research_rules import PAIR_LADDER

        # A pair off the rules (a stop above the $1,000 cap, or a take profit under 2.0 times the stop) opens at the
        # first pair, $100 with a $200 take profit (owner, 2026-12-18).
        opened = _start_on_the_ladder({"stop_dollars": 4000.0, "tp_dollars": 5000.0, "length": 20})
        self.assertEqual(opened, {"stop_dollars": 100.0, "tp_dollars": 200.0, "length": 20})
        self.assertEqual(_start_on_the_ladder({"stop_dollars": 300.0, "tp_dollars": 400.0}), {"stop_dollars": 100.0, "tp_dollars": 200.0})
        # A script's own pair inside the rules stands, its ratio snapped to the nearest multiple.
        self.assertEqual(_start_on_the_ladder({"stop_dollars": 300.0, "tp_dollars": 2200.0}), {"stop_dollars": 300.0, "tp_dollars": 900.0})
        self.assertEqual(_start_on_the_ladder({"stop_dollars": 1000.0, "tp_dollars": 2200.0}), {"stop_dollars": 1000.0, "tp_dollars": 2000.0})
        self.assertEqual(_start_on_the_ladder({"stop_dollars": 250.0, "tp_dollars": 500.0}), {"stop_dollars": 250.0, "tp_dollars": 500.0})
        # The stop rises a rung and its take profit follows at the pair's multiple; the top rung is the cap.
        first = _raise_stop_hundred({"stop_dollars": 500.0, "tp_dollars": 1500.0}, "stop_dollars", set(), 50000)
        self.assertEqual(first, {"stop_dollars": 750.0, "tp_dollars": 2250.0})
        self.assertIsNone(_raise_stop_hundred({"stop_dollars": 1000.0, "tp_dollars": 2000.0}, "stop_dollars", set(), 50000))
        # The take profit moves only to the next multiple: 2.0, 2.5, 3.0, then nothing.
        self.assertEqual(_raise_target_hundred({"stop_dollars": 500.0, "tp_dollars": 1000.0}, "tp_dollars", set(), 50000), {"stop_dollars": 500.0, "tp_dollars": 1250.0})
        self.assertIsNone(_raise_target_hundred({"stop_dollars": 500.0, "tp_dollars": 1500.0}, "tp_dollars", set(), 50000))
        seen = []

        def execute(params):
            seen.append((params.get("stop_dollars"), params.get("tp_dollars"), params.get("length")))
            # The result answers both the stop and the take profit, so no pair move is set aside as one that changes nothing.
            return {"net_profit": -float(params["stop_dollars"]) + float(params["tp_dollars"]) / 10.0, "max_drawdown": 200.0, "trades": 8, "days": 20}

        with patch("futuresfund.session_reach.session_reach", return_value=None):
            _search({"stop_dollars": 250, "tp_dollars": 3000, "length": 20}, execute, 50000, 16, None, None, None, extras=False)
        # The script's own pair opens the search (its take profit snapped to 3.0 times the stop), then every other
        # pair of the ladder is measured, in ladder order, before any other input moves.
        self.assertEqual(seen[0], (250, 750, 20))
        self.assertEqual([(stop, tp) for stop, tp, _length in seen[1:15]],
                         [(int(stop), int(stop * times)) for stop, times in PAIR_LADDER if (stop, times) != (250.0, 3.0)])
        self.assertTrue(all(length == 20 for _stop, _tp, length in seen[:15]))
        self.assertNotEqual(seen[15][2], 20)

    def test_a_daily_limit_is_a_normal_input_and_a_gain_keeps_it(self):
        import tempfile
        from pathlib import Path
        from unittest import mock

        from futuresfund import book as bookmod
        from futuresfund.learn import _search

        # An empty book holds the default acceptance boxes, so the desk's saved scale goal does not change the steps.
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        patcher = mock.patch.object(bookmod, "BOOK_PATH", Path(folder.name) / "book.json")
        patcher.start()
        self.addCleanup(patcher.stop)
        seen = []

        def execute(params):
            seen.append({
                "use_daily_limits": params.get("use_daily_limits"),
                "daily_loss_limit": params.get("daily_loss_limit"),
                "daily_profit_cap": params.get("daily_profit_cap"),
                "length": params.get("length"),
            })
            return {"net_profit": float(100 + len(seen)), "max_drawdown": 10.0, "trades": 20, "days": 20}

        _search(
            {"length": 10, "use_daily_limits": True, "daily_loss_limit": 600.0, "daily_profit_cap": 2500.0},
            execute,
            50000,
            3,
            None,
            None,
            None,
            extras=False,
        )
        self.assertFalse(seen[0]["use_daily_limits"])
        self.assertEqual(seen[0]["daily_loss_limit"], 0.0)
        self.assertEqual(seen[0]["daily_profit_cap"], 0.0)
        self.assertEqual(seen[1]["daily_loss_limit"], 600.0)
        self.assertEqual(seen[1]["length"], 10)
        self.assertEqual(seen[1]["daily_profit_cap"], 0.0)
        # The restored limit raised profit / drawdown, so the gain keeps it and the climb goes on in
        # the same direction (objective.scale_move on the ratio): the limit is not turned back off.
        self.assertEqual(seen[2]["daily_loss_limit"], 1200.0)
        self.assertEqual(seen[2]["daily_profit_cap"], 0.0)
        self.assertEqual(seen[2]["length"], 10)

    def test_the_guide_states_the_daily_limit_and_the_reward_floor(self):
        from futuresfund.learn import research_guidelines

        text = research_guidelines()
        self.assertIn("larger than the stop", text)
        self.assertIn("30 percent of the profit", text)
        self.assertIn("$750", text)
        self.assertIn("average session moves", text)
        self.assertIn("No ATR stop.", text)
        self.assertNotIn("300,000", text)
