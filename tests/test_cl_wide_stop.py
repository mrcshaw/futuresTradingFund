"""No contract has a wider stop cap any more: the owner's $1,000 holds on crude too (2026-12-18; until then CL had $10,000)."""
import unittest

from futuresfund import research_rules, risk_style
from futuresfund.objective import trade_loss_ok
from futuresfund.strategy import fit_stop_maxval, lift_stop_maxval


class EveryContractCapsAtOneThousandTest(unittest.TestCase):
    def test_the_ladder_ends_at_one_thousand_on_every_contract(self):
        self.assertEqual(research_rules.stop_ladder("CL"), (100.0, 250.0, 500.0, 750.0, 1000.0))
        self.assertEqual(research_rules.stop_ladder("CL"), research_rules.stop_ladder("ES"))
        self.assertEqual(research_rules.stop_ladder("MES")[-1], 100.0)
        self.assertEqual(research_rules.WIDE_STOP_CAPS, {})
        self.assertEqual(research_rules.WIDE_STOP_RUNGS, ())
        self.assertIsNone(research_rules.wide_stop_cap("CL"))

    def test_stop_cap_is_the_same_on_every_chart_and_a_tenth_on_a_micro(self):
        self.assertEqual(risk_style.stop_cap("CL"), 1000.0)
        self.assertEqual(risk_style.stop_cap("GC"), 1000.0)
        self.assertEqual(risk_style.stop_cap("MCL"), 100.0)
        with research_rules.chart_root("CL"):
            self.assertEqual(research_rules.exit_cap("stop_dollars"), 1000.0)
            self.assertEqual(research_rules._cap_dollars({"stop_dollars": 12000})["stop_dollars"], 1000)
        with research_rules.chart_root("NQ"):
            self.assertEqual(research_rules.exit_cap("stop_dollars"), 1000.0)
        with risk_style.live_copy():
            self.assertEqual(risk_style.stop_cap("CL"), risk_style.LIVE_STOP_CAP)

    def test_run_copy_maxval_is_held_at_the_cap_on_cl_too(self):
        line = 'stop_dollars = input.int(100, "Stop ($)", minval=10, maxval=5000)'
        self.assertIn("maxval=1000", fit_stop_maxval(line, "CL"))
        self.assertIn("maxval=1000", fit_stop_maxval(line, "ES"))
        wide = 'stop_dollars = input.int(100, "Stop ($)", minval=10, maxval=10000)'
        self.assertEqual(fit_stop_maxval(wide, "CL"), line.replace("maxval=5000", "maxval=1000"))
        # The earlier name still works for the callers that use it.
        self.assertEqual(lift_stop_maxval(wide, "CL"), fit_stop_maxval(wide, "CL"))

    def test_cl_risk_is_read_at_the_cap_like_every_contract(self):
        # The engine ran a setting above the cap at the cap (objective.stop_setting), so that is the stop a row had.
        limits = {"risk_cap": 1000.0}
        self.assertTrue(trade_loss_ok({"contract": "CL1!", "stop_dollars": 900}, limits=limits))
        self.assertTrue(trade_loss_ok({"contract": "GC1!", "stop_dollars": 900}, limits=limits))
        tight = {"risk_cap": 500.0}
        self.assertFalse(trade_loss_ok({"contract": "CL1!", "stop_dollars": 900}, limits=tight))
        self.assertFalse(trade_loss_ok({"contract": "GC1!", "stop_dollars": 900}, limits=tight))


if __name__ == "__main__":
    unittest.main()
