"""The volume clock: busiest windows, the evening and day shares, the hours the search may use."""

import json
import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from unittest import mock
from zoneinfo import ZoneInfo

from futuresfund import volume_clock

NY = ZoneInfo("America/New_York")
_REAL_MEASURE = volume_clock.measure   # the tests patch volume_clock.measure; the stand-in must call the real one


def _bars(days=20, start="2026-11-02"):
    """Twenty weekdays of 5-minute bars, volume 10 everywhere the market is open, 100 from 09:30 to 10:25 and 40 from
    18:00 to 18:55; nothing from 17:00 to 18:00 or at the weekend."""
    first = datetime.strptime(start, "%Y-%m-%d").replace(tzinfo=NY)
    out = []
    day = first
    made = 0
    while made < days:
        if day.weekday() < 5:
            for minute in range(0, 24 * 60, 5):
                if 17 * 60 <= minute < 18 * 60:
                    continue
                when = day + timedelta(minutes=minute)
                volume = 100.0 if 9 * 60 + 30 <= minute < 10 * 60 + 30 else 40.0 if 18 * 60 <= minute < 19 * 60 else 10.0
                out.append({"t": int(when.timestamp()), "v": volume, "c": 1.0})
            made += 1
        day += timedelta(days=1)
    return out, int((day + timedelta(days=1)).timestamp())


class VolumeClockTests(unittest.TestCase):
    def test_measure_finds_the_busiest_hour_and_the_shares(self):
        bars, now = _bars()
        clock = volume_clock.measure("NQ", bars=bars, now=now)
        self.assertEqual(clock["sessions"], 20)
        hour = clock["busiest"]["60"][0]
        self.assertEqual((hour["start"], hour["end"]), (9 * 60 + 30, 10 * 60 + 30))
        half = clock["busiest"]["30"][0]
        self.assertEqual(half["end"] - half["start"], 30)
        self.assertTrue(9 * 60 + 30 <= half["start"] <= 10 * 60)
        # the day: 10 a slot x 12 slots x 23 open hours minus the halt = 12 x 23 x 10 = 2,760, plus 90 x 12 at the open and 30 x 12 in the evening
        total = 23 * 12 * 10 + 12 * 90 + 12 * 30
        self.assertAlmostEqual(clock["evening_share"], round((7 * 12 * 10 + 12 * 30) / total * 100, 1), places=1)
        self.assertAlmostEqual(clock["day_share"], round((6.5 * 12 * 10 + 12 * 90) / total * 100, 1), places=1)
        # the second busiest hour does not overlap the first
        second = clock["busiest"]["60"][1]
        self.assertGreaterEqual(abs(second["start"] - hour["start"]), 60)

    def test_bars_older_than_the_research_window_and_weekends_are_left_out(self):
        bars, now = _bars(days=5)
        old = [{"t": bar["t"] - 400 * 86400, "v": 10_000.0} for bar in bars]
        clock = volume_clock.measure("NQ", bars=bars + old, now=now)
        self.assertEqual(clock["sessions"], 5)
        self.assertEqual(clock["busiest"]["60"][0]["start"], 9 * 60 + 30)

    def test_the_store_the_hours_and_the_text(self):
        bars, now = _bars()
        file = Path(tempfile.mkdtemp()) / "volume_clock.json"
        with mock.patch.object(volume_clock, "path", return_value=file):
            with mock.patch.object(volume_clock, "measure", side_effect=lambda root, bars=None, now=None, timeframe="5m": _measured(root)):
                clock = volume_clock.refresh_all(["GC", "NQ"])
            self.assertEqual(sorted(clock), ["GC", "NQ"])
            self.assertEqual(json.loads(file.read_text(encoding="utf-8"))["GC"]["busiest"]["60"][0]["start"], 9 * 60 + 30)
            spans = volume_clock.hours("GC")
            self.assertEqual(spans[0], (9 * 60 + 30, 10 * 60 + 30))
            self.assertIn((18 * 60, 19 * 60), spans)
            self.assertTrue(volume_clock.inside("GC", 9 * 60 + 45))
            self.assertFalse(volume_clock.inside("GC", 3 * 60))
            self.assertTrue(volume_clock.inside("CL", 3 * 60), "an unmeasured instrument leaves the windows where the script put them")
            self.assertIn("busiest hours 09:30-10:30", volume_clock.text("GC"))
            self.assertIn("not been measured", volume_clock.text("CL"))
            rows = volume_clock.table()
            self.assertEqual([row["root"] for row in rows], ["GC", "NQ"])
            self.assertEqual(rows[0]["busiest_hour"], "09:30-10:30")

    def test_a_fault_on_one_instrument_keeps_the_others(self):
        file = Path(tempfile.mkdtemp()) / "volume_clock.json"

        def flaky(root, bars=None, now=None, timeframe="5m"):
            if root == "PA":
                raise OSError("no bars")
            return _measured(root)

        with mock.patch.object(volume_clock, "path", return_value=file):
            with mock.patch.object(volume_clock, "measure", side_effect=flaky):
                clock = volume_clock.refresh_all(["NQ", "PA"])
        self.assertEqual(clock["NQ"]["busiest"]["60"][0]["start"], 9 * 60 + 30)
        self.assertIn("no bars", clock["PA"]["error"])


def _measured(root):
    bars, now = _bars()
    return _REAL_MEASURE(root, bars=bars, now=now)


if __name__ == "__main__":
    unittest.main()
