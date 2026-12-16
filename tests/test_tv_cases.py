"""TradingView cases: a script, the bars of a TradingView date range and the trades TradingView showed for it.

Owner, 2026-12-12: "TradingView is the validation ... come up with a test to prevent this issue going forward."
Each JSON file in tests/tv_cases is one Strategy Tester result the owner checked. The desk engine, started cold on
the range's first bar as TradingView's date range does, must give the same trades to the tick and the dollar. To add
a case: save the range's bars as [epoch, o, h, l, c, v], the script beside it, and TradingView's list of trades.
"""

import ast
import json
import unittest
from pathlib import Path

from futuresfund.backtrader_engine import Bar
from futuresfund.pinets_engine import run_pinets

CASES = Path(__file__).parent / "tv_cases"
ROOT = Path(__file__).parent.parent


def _stamp(epoch: int) -> str:
    from datetime import datetime
    from zoneinfo import ZoneInfo

    return datetime.fromtimestamp(int(epoch), ZoneInfo("America/New_York")).strftime("%Y-%m-%d %H:%M")


def _run(case: dict, bars: list) -> list[dict]:
    text = (CASES / case["script"]).read_text(encoding="utf-8")
    raw = run_pinets(text, [Bar(*row) for row in bars], case["timeframe"], case["root"])
    return [{"side": t["side"], "entry_time": str(t["entry_time"])[:16], "entry_price": float(t["entry_price"]),
             "exit_time": str(t["exit_time"])[:16], "exit_price": float(t["exit_price"]), "pnl": round(float(t["pnl"]), 2)}
            for t in raw]


class TradingViewCaseTests(unittest.TestCase):
    def test_every_case_gives_tradingviews_trades(self):
        files = sorted(CASES.glob("*.json"))
        self.assertTrue(files, "no TradingView case on file")
        for path in files:
            case = json.loads(path.read_text(encoding="utf-8"))
            with self.subTest(case=case["name"]):
                self.assertEqual(_run(case, case["bars"]), case["tradingview"])

    def test_the_bad_yahoo_volume_hid_the_trade(self):
        # The same bars with the one bad minute as Yahoo sent it: the trade is gone. This is why the fill checks volume.
        case = json.loads((CASES / "nq_mdvp_2026-12-06.json").read_text(encoding="utf-8"))
        bad = case["bad_volume"]
        bars = [row[:5] + [bad["volume"]] if _stamp(row[0]) == bad["bar"] else row for row in case["bars"]]
        self.assertEqual(len(_run(case, bars)), bad["trades"])


class StartupTests(unittest.TestCase):
    # 2026-12-12: the startup decorator had moved onto a helper, so the desk came up serving pages with no researcher,
    # no alert watch and no engine running, and nothing said so.
    def test_the_desks_startup_function_is_the_one_registered(self):
        tree = ast.parse((ROOT / "futuresfund" / "server.py").read_text(encoding="utf-8"))
        registered = []
        for node in tree.body:
            if isinstance(node, ast.FunctionDef):
                for deco in node.decorator_list:
                    if (isinstance(deco, ast.Call) and getattr(deco.func, "attr", "") == "on_event"
                            and deco.args and getattr(deco.args[0], "value", "") == "startup"):
                        registered.append(node.name)
        self.assertEqual(registered, ["_startup"])
        source = (ROOT / "futuresfund" / "server.py").read_text(encoding="utf-8")
        body = source[source.index("def _startup():"):]
        for module in ("weekly_blend", "trend_blend", "eval_blend", "streak_search", "confluence", "alert_watch"):
            self.assertIn(f"{module}.supervise(", body, f"{module} is not started with the desk")


if __name__ == "__main__":
    unittest.main()
