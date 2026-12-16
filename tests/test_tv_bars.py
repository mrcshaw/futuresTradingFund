import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from futuresfund import tv_bars


class ParseTests(unittest.TestCase):
    def test_unix_and_iso_times_and_the_volume_column(self):
        unix = "time,open,high,low,close,Volume\n1796942700,26590.75,26592,26588,26590,120\n1796942760,26590,26595,26589.5,26594,80\n"
        from datetime import datetime, timezone
        stamps = [datetime.fromtimestamp(e, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ") for e in (1796942700, 1796942760)]
        iso = f"time,open,high,low,close\n{stamps[0]},26590.75,26592,26588,26590\n{stamps[1]},26590,26595,26589.5,26594\n"
        for text in (unix, iso):
            rows = tv_bars.parse_export(text)
            self.assertEqual([r["epoch"] for r in rows], [1796942700, 1796942760])
            self.assertEqual(rows[1]["h"], 26595.0)
        self.assertEqual(tv_bars.parse_export(unix)[0]["v"], 120.0)
        self.assertEqual(tv_bars.parse_export(iso)[0]["v"], 0.0)

    def test_a_15_minute_export_and_a_stray_file_are_refused(self):
        fifteen = "time,open,high,low,close\n1796942700,1,1,1,1\n1796943600,1,1,1,1\n1796944500,1,1,1,1\n"
        with self.assertRaises(ValueError) as refused:
            tv_bars.parse_export(fifteen)
        self.assertIn("15 minutes apart", str(refused.exception))
        with self.assertRaises(ValueError):
            tv_bars.parse_export("Trade number,Type,Date and time\n1,Exit short,2026-12-04 11:00\n")


class ImportTests(unittest.TestCase):
    # Owner, 2026-12-11: TradingView's bars replace Yahoo's for the same minutes; alert candles are TradingView's already.
    def test_tradingview_rows_replace_yahoo_and_keep_alerts(self):
        base = 1796942700
        archive = [json.dumps({"root": "NQ", "epoch": base * 1000, "source": "yahoo", "c": 1}),
                   json.dumps({"root": "NQ", "epoch": (base + 60) * 1000, "c": 2})]   # an alert candle
        text = "time,open,high,low,close,Volume\n" + "\n".join(
            f"{base + 60 * i},10,11,9,10.5,{i + 1}" for i in range(3)) + "\n"
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "NQ_2026-12.jsonl"
            path.write_text("\n".join(archive) + "\n", encoding="utf-8")
            with mock.patch("futuresfund.chart_feed._archive_dir", return_value=Path(folder)), \
                    mock.patch("futuresfund.yahoo_fill._marks_path", return_value=Path(folder) / "marks.json"):
                found = tv_bars.import_bars("nq", text)
                self.assertEqual((found["replaced"], found["added"], found["alerts_kept"]), (1, 1, 1))
                rows = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]
                self.assertEqual([r.get("source", "alert") for r in rows], ["yahoo", "alert", "tradingview", "tradingview"])
                # Read back, the TradingView row wins the minute it shares with Yahoo and the alert candle stays.
                from futuresfund.chart_feed import archived_bars
                by_epoch = {r["epoch"]: r for r in archived_bars("NQ")}
                self.assertEqual(by_epoch[base * 1000]["source"], "tradingview")
                self.assertEqual(by_epoch[(base + 60) * 1000]["c"], 2)
                # Importing the same file again adds nothing.
                again = tv_bars.import_bars("NQ", text)
                self.assertEqual((again["replaced"], again["added"]), (0, 0))
                from futuresfund import yahoo_fill
                self.assertGreater(yahoo_fill.filled_at("MNQ"), 0)
