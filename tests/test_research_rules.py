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
        self.assertGreater(held["tp_dollars"], 100)
        higher = _clamp_plan({"stop_points": 10, "take_profit_points": 80}, {})
        self.assertEqual(higher["take_profit_points"], 80)

    def test_raising_the_stop_keeps_the_take_profit_larger(self):
        from futuresfund.research_rules import focus_keys, hold_reward

        before = {"stop_dollars": 100.0, "tp_dollars": 120.0}
        after = hold_reward({"stop_dollars": 150.0, "tp_dollars": 120.0})
        self.assertGreater(after["tp_dollars"], 150.0)
        self.assertEqual(focus_keys(before, after), ["stop_dollars"])

    def test_the_dollar_stop_stays_under_5000_and_the_target_has_no_maximum(self):
        from futuresfund.learn import _clamp_plan
        from futuresfund.research_rules import hold_reward

        # The cap is on the full-size chart (owner, 2026-11-12): $5,000 there is $500 on one micro.
        held = hold_reward({"stop_dollars": 6400, "tp_dollars": 7000})
        self.assertEqual(held["stop_dollars"], 5000)
        self.assertEqual(held["tp_dollars"], 7000)
        self.assertGreater(held["tp_dollars"], held["stop_dollars"])
        clamped = _clamp_plan({"stop_dollars": 5600.0, "tp_dollars": 6000.0, "length": 10}, {})
        self.assertEqual(clamped["stop_dollars"], 5000.0)
        self.assertEqual(clamped["tp_dollars"], 6000.0)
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
            capped = next_plan(origin, [
                {"params": dict(origin), "net_profit": -400, "max_drawdown": 200, "trades": 10},
                {"params": {"stop_pct": 10.4, "tp_pct": 1.0, "length": 10}, "net_profit": -300, "max_drawdown": 200, "trades": 10},
            ])
            best = next_plan(origin, [
                {"params": dict(origin), "net_profit": -400, "max_drawdown": 200, "trades": 10},
                {"params": {"stop_pct": 10.0, "tp_pct": 15.0, "length": 10}, "net_profit": -50, "max_drawdown": 200, "trades": 10},
                {"params": {"stop_pct": 10.0, "tp_pct": 20.0, "length": 10}, "net_profit": -300, "max_drawdown": 200, "trades": 10},
                # The take profit climbs on to $25,000, half the account (owner, 2026-11-13); every rung is worse here.
                *({"params": {"stop_pct": 10.0, "tp_pct": pct, "length": 10}, "net_profit": -300, "max_drawdown": 200, "trades": 10}
                  for pct in (25.0, 30.0, 40.0, 50.0)),
            ])
            dollars = next_plan(
                {"stop_dollars": 50.0, "tp_dollars": 500.0, "length": 10},
                [{"params": {"stop_dollars": 50.0, "tp_dollars": 500.0, "length": 10}, "net_profit": -250, "max_drawdown": 40, "trades": 8}],
            )
        self.assertEqual(kept["stop_pct"], 0.1)
        self.assertEqual(kept["tp_pct"], 1.0)
        self.assertNotEqual(kept["length"], 10)
        # The first rung is $100 of the $50,000 account: 0.2 percent. The take profit stays larger than the stop.
        self.assertEqual(short["stop_pct"], 0.2)
        self.assertEqual(short["tp_pct"], 1.0)
        self.assertEqual(losing["stop_pct"], 0.2)
        self.assertEqual(losing["tp_pct"], 1.0)
        self.assertEqual(losing["length"], 10)
        self.assertEqual(capped["stop_pct"], 10.0)
        self.assertEqual(capped["tp_pct"], 15.0)
        self.assertEqual(best["stop_pct"], 10.0)
        self.assertEqual(best["tp_pct"], 15.0)
        self.assertNotEqual(best["length"], 10)
        self.assertEqual(dollars["stop_dollars"], 100.0)
        self.assertEqual(dollars["tp_dollars"], 500.0)

    def test_a_full_size_stop_opens_at_500_and_the_script_target_stays(self):
        from futuresfund.learn import _raise_stop_hundred, _search, _start_on_the_ladder

        opened = _start_on_the_ladder({"stop_dollars": 4000.0, "tp_dollars": 5000.0, "length": 20})
        # A full-size chart opens at the $100 rung, whatever stop the script wrote (owner, 2026-11-18).
        self.assertEqual(opened["stop_dollars"], 100.0)
        self.assertEqual(opened["tp_dollars"], 5000.0)
        raised = _start_on_the_ladder({"stop_dollars": 300.0, "tp_dollars": 2200.0})
        self.assertEqual(raised, {"stop_dollars": 100.0, "tp_dollars": 2200.0})
        lowered = _start_on_the_ladder({"stop_dollars": 1000.0, "tp_dollars": 2200.0})
        self.assertEqual(lowered, {"stop_dollars": 100.0, "tp_dollars": 2200.0})
        # The desk's old template: the stop opens at $100 and its $500 take profit stays above it.
        self.assertEqual(_start_on_the_ladder({"stop_dollars": 250.0, "tp_dollars": 500.0}), {"stop_dollars": 100.0, "tp_dollars": 500.0})
        self.assertEqual(opened["length"], 20)
        first = _raise_stop_hundred({"stop_dollars": 500.0, "tp_dollars": 6000.0}, "stop_dollars", set(), 50000)
        self.assertEqual(first["stop_dollars"], 750.0)
        self.assertEqual(first["tp_dollars"], 6000.0)
        landed = _raise_stop_hundred({"stop_dollars": 1000.0, "tp_dollars": 6000.0}, "stop_dollars", set(), 50000)
        self.assertEqual(landed["stop_dollars"], 1500.0)
        self.assertEqual(landed["tp_dollars"], 6000.0)
        topped = _raise_stop_hundred({"stop_dollars": 4000.0, "tp_dollars": 6000.0}, "stop_dollars", set(), 50000)
        self.assertEqual(topped["stop_dollars"], 5000.0)
        self.assertEqual(topped["tp_dollars"], 6000.0)
        self.assertIsNone(_raise_stop_hundred({"stop_dollars": 5000.0, "tp_dollars": 6000.0}, "stop_dollars", set(), 50000))
        from futuresfund.learn import _raise_target_hundred

        target = _raise_target_hundred({"stop_dollars": 5000.0, "tp_dollars": 6000.0}, "tp_dollars", set(), 50000)
        self.assertEqual(target["stop_dollars"], 5000.0)
        self.assertEqual(target["tp_dollars"], 7500.0)
        seen = []

        def execute(params):
            seen.append((params.get("stop_dollars"), params.get("tp_dollars"), params.get("length")))
            return {"net_profit": -float(params["stop_dollars"]), "max_drawdown": 200.0, "trades": 8, "days": 20}

        _search({"stop_dollars": 250, "tp_dollars": 3000, "length": 20}, execute, 50000, 10, None, None, None, extras=False)
        self.assertEqual([stop for stop, _tp, _length in seen[:10]], [100, 250, 500, 750, 1000, 1500, 2000, 3000, 4000, 5000])
        # Here only the stop moves the result. The take profit and the length are each moved
        # at most once each way, then left alone while the search keeps working on the stop.
        tp_moves = [(before[1], after[1]) for before, after in zip(seen, seen[1:]) if before[1] != after[1] and before[0] == after[0] and before[2] == after[2]]
        length_moves = [(before[2], after[2]) for before, after in zip(seen, seen[1:]) if before[2] != after[2] and before[0] == after[0] and before[1] == after[1]]
        self.assertLessEqual(len([move for move in tp_moves if move[1] > move[0]]), 1)
        self.assertLessEqual(len(length_moves), 2)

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
