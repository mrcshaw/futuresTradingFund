"""Micro S&P is its own contract at five dollars a point. The desk counts ES trades on it and does not study its chart."""

from __future__ import annotations

import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class MesTests(unittest.TestCase):
    def test_mes_is_five_dollars_a_point_and_not_es(self):
        from futuresfund.contracts import POINT_VALUE
        from futuresfund.learn import _with_contract_point
        from futuresfund.library import _RESEARCH_ROOT, contract_of, for_contract
        from futuresfund.risk_style import point_value

        self.assertEqual(POINT_VALUE["MES"], 5)
        self.assertEqual(point_value("MES"), 5.0)
        self.assertEqual(_with_contract_point({"point_value": 50, "length": 10}, "MES")["point_value"], 5.0)
        self.assertEqual(contract_of("Night breakout", "mes_breakout.pine"), ("MES1!", "Micro S&P"))
        self.assertEqual(contract_of("Night breakout", "es_breakout.pine"), ("ES1!", "ES"))
        self.assertEqual(contract_of("Desk", "desk.pine", "MES1!"), ("MES1!", "Micro S&P"))
        self.assertEqual(contract_of("Desk", "desk.pine", "ES1!"), ("ES1!", "ES"))
        # A library row filed on MES is measured again on MES, not on ES.
        self.assertEqual(_RESEARCH_ROOT["MES1!"], "MES")
        self.assertIn('pv = input.float(5,', for_contract('pv = input.float(50, "Point Value ($)")', "MES1!"))

    def test_the_mes_chart_is_not_studied_and_es_is_counted_on_mes(self):
        from unittest import mock

        from futuresfund.contract_size import contract_limit
        from futuresfund.learn import research_instruments
        from futuresfund.micro_account import MICRO_OF, micro_of

        # The desk studies the four full-size charts (owner, 2026-11-12), whatever chart folders exist.
        # Since 2026-11-14 the MNQ, MES and M2K charts are studied again, after the four full-size ones.
        with mock.patch("futuresfund.charts.chart_roots", return_value=["ES", "GC", "M2K", "MES", "MNQ", "NQ", "QO", "YM"]), mock.patch("futuresfund.research_pause.paused", return_value=set()):
            self.assertEqual(research_instruments(), ["ES", "GC", "NQ", "YM", "MNQ", "MES", "M2K"])
        # A script runs on the ES chart and its trades are counted on MES, at a size the desk solves.
        self.assertEqual(MICRO_OF["ES"], "MES")
        self.assertEqual(micro_of("ES1!"), "MES")
        self.assertEqual(contract_limit("ES"), 1)

    def test_the_library_shelves_are_the_four_studied_charts(self):
        from unittest import mock

        from futuresfund.library import _shelves

        # No filed rows, so the stored lists are not read: only the fixed shelves are left.
        with mock.patch("futuresfund.library._rows", return_value=[]), mock.patch("futuresfund.library._untested_rows", return_value=[]):
            contracts = [shelf["contract"] for shelf in _shelves()]
        self.assertEqual(contracts, ["ES1!", "GC1!", "NQ1!", "YM1!"])

    def test_tradingview_names_and_downloads_know_mes(self):
        from futuresfund.pine_runtime import _TICKER
        from futuresfund.tv_checks import _ROOTS

        self.assertEqual(_TICKER["MES"], "CME_MINI:MES1!")
        self.assertIn(("MES1!", "MES"), _ROOTS)
        source = ROOT.joinpath("futuresfund", "historical_bars.py").read_text(encoding="utf-8")
        self.assertIn('"MES", "M2K", "YM", "SI", "CL", "HG", "MBT", "PA", "PL"}', source)

    def test_the_prompts_name_the_four_studied_roots_and_not_the_micro_charts(self):
        from futuresfund.attempt_reason import _roots_line

        # A script is written for the full-size chart with its point value; MES is where its trades are counted.
        line = _roots_line()
        self.assertIn("The instrument roots are ES, GC, NQ, YM, MNQ, MES, M2K, SI, CL, HG, MBT, PA, PL, NG, LE, and GF.", line)
        self.assertIn("ES is $50 a point.", line)
        self.assertIn("YM is $5 a point.", line)
        self.assertIn("MES is $5 a point.", line)
        team = ROOT.joinpath("futuresfund", "strategy_team.py").read_text(encoding="utf-8")
        self.assertIn("The script always uses the full-size point value.", team)
        self.assertNotIn("On MES it is 5.", team)
        reason = ROOT.joinpath("futuresfund", "attempt_reason.py").read_text(encoding="utf-8")
        self.assertNotIn("MES, M2K, and YM are $5 a point.", reason)

    @unittest.skipUnless(ROOT.joinpath("chartData", "mes").is_dir(), "the MES download is not on disk")
    def test_the_mes_download_is_one_front_month_series(self):
        from futuresfund.historical_bars import load_minutes, outright_files

        self.assertTrue(outright_files("MES"))
        minutes = load_minutes("MES")
        self.assertGreater(len(minutes), 300_000)


if __name__ == "__main__":
    unittest.main()
