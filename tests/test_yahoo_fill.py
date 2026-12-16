import json
import tempfile
import time
import unittest
from datetime import datetime
from pathlib import Path
from unittest import mock
from zoneinfo import ZoneInfo

from futuresfund import yahoo_fill

ET = ZoneInfo("America/New_York")


class FillTests(unittest.TestCase):
    # Owner, 2026-12-11: the alerts stopped Dec 7 to Dec 10; Yahoo's minutes fill only what is missing.
    def test_only_missing_minutes_are_added_and_the_fill_is_marked(self):
        start = datetime(2026, 12, 8, 10, 0, tzinfo=ET)
        epochs = [int(start.timestamp()) + 60 * i for i in range(5)]
        with tempfile.TemporaryDirectory() as folder:
            folder = Path(folder)
            (folder / "NQ_2026-12.jsonl").write_text(json.dumps({"root": "NQ", "epoch": epochs[0] * 1000}) + "\n", encoding="utf-8")
            rows = [{"root": "NQ", "epoch": e * 1000, "source": "yahoo"} for e in epochs]
            with mock.patch("futuresfund.chart_feed._archive_dir", return_value=folder), \
                    mock.patch.object(yahoo_fill, "_marks_path", return_value=folder / "marks.json"), \
                    mock.patch.object(yahoo_fill, "yahoo_minutes", return_value=("NQ=F", rows)):
                found = yahoo_fill.fill("NQ", start, datetime(2026, 12, 8, 11, 0, tzinfo=ET))
                self.assertEqual(found["added"], 4)
                lines = (folder / "NQ_2026-12.jsonl").read_text(encoding="utf-8").splitlines()
                self.assertEqual(len(lines), 5)
                self.assertGreater(yahoo_fill.filled_at("MNQ"), time.time() - 60)   # the micro shares the fill
                self.assertEqual(yahoo_fill.filled_at("ES"), 0.0)

    def test_a_run_made_before_the_fill_is_rerun(self):
        from futuresfund import trend_blend

        made = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(time.time() - 3600))
        entry = {"at": made, "trades": [{"pnl": 1}], "through_epoch": int(time.time())}
        with mock.patch.object(yahoo_fill, "filled_at", return_value=time.time() - 60):
            self.assertTrue(trend_blend.stale({"root": "NQ", "timeframe": "5m"}, entry, {}))
        with mock.patch.object(yahoo_fill, "filled_at", return_value=time.time() - 7200):
            self.assertFalse(trend_blend.stale({"root": "NQ", "timeframe": "5m"}, entry, {}))


class VolumeTests(unittest.TestCase):
    # 2026-12-12: Yahoo's NQ minute for Dec 9 16:59 held 733,359 (the day's volume); its own 5-minute bar held 1,227.
    def rows(self, volumes, start):
        return [{"root": "NQ", "timeframe": "1m", "epoch": (start + 60 * i) * 1000, "v": v, "source": "yahoo",
                 "t": f"m{i}", "yahoo_symbol": "NQ=F"} for i, v in enumerate(volumes)]

    def test_the_bad_minute_becomes_the_five_minute_volume_less_the_others(self):
        start = int(datetime(2026, 12, 9, 16, 55, tzinfo=ET).timestamp())
        rows = self.rows([298, 262, 196, 265, 733359], start)
        self.assertEqual(yahoo_fill.volume_fixes(rows, {start: 1227.0}), {start + 240: 206.0})

    def test_a_normal_bucket_and_a_zero_five_minute_bar_are_left_alone(self):
        start = int(datetime(2026, 12, 9, 18, 0, tzinfo=ET).timestamp())
        rows = self.rows([200, 250, 300, 180, 53], start)
        self.assertEqual(yahoo_fill.volume_fixes(rows, {start: 1000.0}), {})
        self.assertEqual(yahoo_fill.volume_fixes(rows, {start: 0.0}), {})     # Yahoo's own hole at 18:00
        self.assertEqual(yahoo_fill.volume_fixes(rows, {}), {})

    def test_a_repair_appends_the_corrected_minute_and_marks_the_root(self):
        start = int(datetime(2026, 12, 9, 16, 55, tzinfo=ET).timestamp())
        with tempfile.TemporaryDirectory() as folder:
            folder = Path(folder)
            rows = self.rows([298, 262, 196, 265, 733359], start)
            rows.append({"root": "NQ", "timeframe": "1m", "epoch": (start + 300) * 1000, "v": 900000, "t": "alert"})
            (folder / "NQ_2026-12.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")
            with mock.patch("futuresfund.chart_feed._archive_dir", return_value=folder), \
                    mock.patch.object(yahoo_fill, "_marks_path", return_value=folder / "marks.json"), \
                    mock.patch.object(yahoo_fill, "yahoo_buckets", return_value={start: 1227.0, start + 300: 100.0}):
                found = yahoo_fill.repair_volumes("NQ", datetime(2026, 12, 9, tzinfo=ET), datetime(2026, 12, 10, tzinfo=ET))
                self.assertEqual(found["fixed"], [{"t": "m4", "was": 733359, "now": 206.0}])
                lines = [json.loads(x) for x in (folder / "NQ_2026-12.jsonl").read_text(encoding="utf-8").splitlines()]
                self.assertEqual(len(lines), 7)                     # nothing deleted; an alert candle is never touched
                self.assertEqual((lines[-1]["v"], lines[-1]["yahoo_volume"]), (206.0, 733359))
                self.assertGreater(yahoo_fill.filled_at("NQ"), time.time() - 60)
                again = yahoo_fill.repair_volumes("NQ", datetime(2026, 12, 9, tzinfo=ET), datetime(2026, 12, 10, tzinfo=ET))
                self.assertEqual(again["fixed"], [])
