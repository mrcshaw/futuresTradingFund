"""The consistency ledger: one line a counted attempt, grouped by stop band, stage and instrument."""

from __future__ import annotations

import tempfile
import unittest
from unittest import mock
from pathlib import Path

from futuresfund import consistency_track as track


LIMITS = {"risk_cap": 500.0, "max_fall": 1000.0, "max_micros": 10, "micro_commission": 1.0}


def row(stop, weeks_up, worst_week, net=5000.0, trades=40, exits=None):
    return {
        "params": {"stop_dollars": stop, "trade_contracts": 1},
        "net_profit": net, "max_drawdown": 1500.0, "trades": trades, "win_rate": 45.0, "profit_factor": 1.4,
        "biggest_loser": -stop, "exits": exits,
        "weekly": {"weeks": 10, "weeks_up": weeks_up, "up_share": 10.0 * weeks_up, "worst_week": worst_week, "median_week": 300.0, "top_share": 60.0},
    }


def micro_row(net, drawdown, weeks_up=6, worst_week=-40.0):
    """A run on the ES chart counted on one MES: a $1,000 stop is $102 at risk on one micro."""
    return {
        "params": {"stop_dollars": 1000.0}, "stop_dollars": 1000.0,
        "signals_on": "ES", "trades_on": "MES", "unit_contracts": 1, "unit_risk": 102.0, "micro_commission": 1.0,
        "full_size": {"net_profit": net * 10 + 360.0, "max_drawdown": drawdown * 10},
        "net_profit": net, "max_drawdown": drawdown, "trades": 40, "win_rate": 45.0, "profit_factor": 1.4, "biggest_loser": -102.0,
        "weekly": {"weeks": 10, "weeks_up": weeks_up, "up_share": 10.0 * weeks_up, "worst_week": worst_week, "median_week": 30.0, "top_share": 60.0},
    }


class LedgerTests(unittest.TestCase):
    def test_bands(self):
        self.assertEqual(track.stop_band(250), "under $500")
        self.assertEqual(track.stop_band(499.99), "under $500")
        self.assertEqual(track.stop_band(500), "$500 to $699")
        self.assertEqual(track.stop_band(700), "$700 and up")
        self.assertEqual(track.stop_band(None), "no stop")
        # The risk on one trade is the stop times the contracts.
        self.assertEqual(track.stop_band(150, 4), "$500 to $699")
        self.assertEqual(track.risk_of(150, 4), 600.0)

    def test_a_line_keeps_the_settings_script_and_window_so_it_can_be_run_again(self):
        attempt = row(700, 6, -900.0)
        attempt["params"].update({"ema_len": 21, "use_session": True})
        attempt.update({"source_sha": "abc123", "tested_from": "2025-11-03 18:00", "tested_through": "2026-11-03 16:58"})
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "attempts.jsonl"
            track.record(attempt, file="s.txt", root="YM", timeframe="5m", stage_days=365, passed=False, path=path, limits=LIMITS)
            line = track.load(path)[0]
        self.assertEqual(line["params"]["ema_len"], 21)
        again = track.as_row(line)
        self.assertEqual(again["params"]["ema_len"], 21)
        self.assertEqual(again["params"]["stop_dollars"], 700)
        self.assertEqual(again["source_sha"], "abc123")
        self.assertEqual(again["tested_through"], "2026-11-03 16:58")

    def test_a_run_with_no_trades_or_an_error_is_not_kept(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "a.jsonl"
            self.assertIsNone(track.record({"error": "x", "trades": 5}, file="s", root="ES", timeframe="5m", stage_days=7, passed=False, path=path))
            self.assertIsNone(track.record(row(250, 5, -100, trades=0), file="s", root="ES", timeframe="5m", stage_days=7, passed=False, path=path))
            self.assertEqual(track.load(path), [])

    def test_a_run_counted_on_a_micro_keeps_its_size_and_is_not_put_in_a_stop_band(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "a.jsonl"
            # One MES: $900 profit, $300 drawdown, $102 at risk. Three fit the $1,000 drawdown; four fit the $500 risk.
            track.record(micro_row(900.0, 300.0), file="m.txt", root="ES", timeframe="5m", stage_days=None, passed=True, path=path, limits=LIMITS)
            line = track.load(path)[0]
        self.assertEqual(line["band"], track.MICRO_BAND)
        self.assertEqual((line["trades_on"], line["micros"], line["risk"]), ("MES", 3, 306.0))
        self.assertEqual(line["sized"], {"net_profit": 2700.0, "max_drawdown": 900.0})
        self.assertEqual(line["ratio"], 3.0)
        # The line's own dollars stay for one micro, and the stop stays the script's stop on the ES chart.
        self.assertEqual((line["net_profit"], line["max_drawdown"], line["stop"]), (900.0, 300.0, 1000.0))
        again = track.as_row(line)
        self.assertEqual((again["trades_on"], again["unit_risk"], again["net_profit"]), ("MES", 102.0, 900.0))

    def test_the_report_groups_by_band_stage_and_instrument(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "a.jsonl"
            track.record(row(250, 7, -400), file="a.txt", root="ES", timeframe="5m", stage_days=7, passed=True, path=path, limits=LIMITS)
            track.record(row(250, 4, -900), file="a.txt", root="ES", timeframe="5m", stage_days=7, passed=False, path=path, limits=LIMITS)
            track.record(row(700, 6, -2000), file="b.txt", root="NQ", timeframe="15m", stage_days=None, passed=True, path=path, limits=LIMITS)
            track.record(row(400, 8, -300, net=9000), file="c.txt", root="NQ", timeframe="15m", stage_days=None, passed=False, path=path, limits=LIMITS)
            found = track.report(path, roots=("ES", "NQ", "GC"))
            small = found["bands"]["under $500"]
            self.assertEqual(small["7"]["attempts"], 2)
            self.assertEqual(small["7"]["passed"], 1)
            self.assertEqual(small["7"]["pass_rate"], 50.0)
            self.assertEqual(small["7"]["weeks_up_share"], 55.0)
            self.assertEqual(small["7"]["worst_week"], -650.0)
            self.assertEqual(found["bands"]["$700 and up"]["365"]["passed"], 1)
            self.assertEqual(found["instruments"]["NQ"]["under $500"]["best_profit"], 9000.0)
            missing = {(item["root"], item["timeframe"]): item for item in found["no_small_stop_year_pass"]}
            self.assertIn(("ES", "5m"), missing)
            self.assertEqual(missing[("NQ", "15m")]["best_small_stop_profit"], 9000.0)
            self.assertIn(("GC", "all"), missing)
            text = "\n".join(track.lines(path, roots=("ES", "NQ", "GC")))
            self.assertIn("4 counted attempts", text)
            self.assertIn("GC all: no year pass sized on micros or with a stop under $500 yet", text)

    def test_micro_lines_are_their_own_group_and_count_as_small_risk(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "a.jsonl"
            # An old line in full-size dollars beside two new lines counted on a micro, all on YM 5m.
            track.record(row(700, 6, -2000, net=20000), file="old.txt", root="YM", timeframe="5m", stage_days=None, passed=True, path=path, limits=LIMITS)
            track.record(micro_row(900.0, 300.0), file="m.txt", root="YM", timeframe="5m", stage_days=None, passed=False, path=path, limits=LIMITS)
            track.record(micro_row(400.0, 500.0), file="n.txt", root="GC", timeframe="15m", stage_days=None, passed=True, path=path, limits=LIMITS)
            found = track.report(path)
            text = "\n".join(track.lines(path))
        micros = found["bands"][track.MICRO_BAND]["365"]
        self.assertEqual((micros["attempts"], micros["passed"]), (2, 1))
        # The best profit of the group is at the solved size: three MES of $900, not the old line's $20,000.
        self.assertEqual(micros["best_profit"], 2700.0)
        self.assertEqual(found["bands"]["$700 and up"]["365"]["best_profit"], 20000.0)
        missing = {(item["root"], item["timeframe"]): item for item in found["no_small_stop_year_pass"]}
        # YM 5m has a micro attempt that did not pass; GC 15m has a micro pass, so it is not listed.
        self.assertEqual(missing[("YM", "5m")]["small_stop_attempts"], 1)
        self.assertNotIn(("GC", "15m"), missing)
        self.assertIn("Sized on micros", text)


class RotationTests(unittest.TestCase):
    def test_a_full_ledger_is_rotated_aside_and_gzipped(self):
        """Owner, 2026-12-02: the one attempts file reached 1.9 GB and slowed the desk; it now rotates at 256 MB."""
        import gzip
        import time

        row = {"trades": 3, "net_profit": 900.0, "stop_dollars": 400}
        with tempfile.TemporaryDirectory() as home:
            target = Path(home) / "attempts.jsonl"
            with mock.patch.object(track, "ROTATE_BYTES", 200):
                for _n in range(3):
                    track.record(row, file="a.txt", root="ES", timeframe="5m", stage_days=7, passed=True, path=target)
            # One line is bigger than the limit, so the second and third append each rotated the file first:
            # the live ledger keeps only the newest line, and the rest gzip in the background.
            self.assertEqual(len(track.load(target)), 1)
            for _wait in range(200):
                packed = sorted(Path(home).glob("attempts_*.jsonl.gz"))
                if len(packed) == 2 and not [p for p in Path(home).glob("attempts_*.jsonl") if p != target]:
                    break
                time.sleep(0.05)
            self.assertEqual(len(packed), 2)
            lines = 0
            for part in packed:
                with gzip.open(part, "rt", encoding="utf-8") as handle:
                    lines += sum(1 for _line in handle)
            self.assertEqual(lines, 2)


if __name__ == "__main__":
    unittest.main()
