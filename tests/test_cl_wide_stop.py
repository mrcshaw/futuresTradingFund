"""CL alone may set and risk a stop up to $10,000: crude is $1,000 a point (owner, 2026-11-18)."""
import unittest

from futuresfund import research_rules, risk_style
from futuresfund.objective import trade_loss_ok
from futuresfund.strategy import lift_stop_maxval


class ClWideStopTest(unittest.TestCase):
    def test_ladder_goes_to_ten_thousand_on_cl_only(self):
        self.assertEqual(research_rules.stop_ladder("CL")[-6:], (5000.0, 6000.0, 7000.0, 8000.0, 9000.0, 10000.0))
        self.assertEqual(research_rules.stop_ladder("CL")[0], 100.0)
        self.assertEqual(research_rules.stop_ladder("ES")[-1], 5000.0)
        self.assertEqual(research_rules.stop_ladder("MES")[-1], 500.0)

    def test_stop_cap_follows_the_chart(self):
        self.assertEqual(risk_style.stop_cap("CL"), 10000.0)
        self.assertEqual(risk_style.stop_cap("GC"), 5000.0)
        with research_rules.chart_root("CL"):
            self.assertEqual(research_rules.exit_cap("stop_dollars"), 10000.0)
            self.assertEqual(research_rules._cap_dollars({"stop_dollars": 12000})["stop_dollars"], 10000)
        with research_rules.chart_root("NQ"):
            self.assertEqual(research_rules.exit_cap("stop_dollars"), 5000.0)
        with risk_style.live_copy():
            self.assertEqual(risk_style.stop_cap("CL"), risk_style.LIVE_STOP_CAP)

    def test_run_copy_maxval_lifted_to_cl_cap(self):
        line = 'stop_dollars = input.int(100, "Stop ($)", minval=10, maxval=5000)'
        self.assertIn("maxval=10000", lift_stop_maxval(line, "CL"))
        self.assertIn("maxval=5000", lift_stop_maxval(line, "ES"))

    def test_cl_risk_passes_up_to_ten_thousand(self):
        limits = {"risk_cap": 5000.0}
        self.assertTrue(trade_loss_ok({"contract": "CL1!", "stop_dollars": 9000}, limits=limits))
        self.assertFalse(trade_loss_ok({"contract": "CL1!", "stop_dollars": 11000}, limits=limits))
        self.assertFalse(trade_loss_ok({"contract": "GC1!", "stop_dollars": 9000}, limits=limits))


if __name__ == "__main__":
    unittest.main()
