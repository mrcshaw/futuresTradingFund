"""Yahoo 5-minute bars fill the day sessions the desk's series lacks, and never replace a bar the desk has."""

import importlib.util
import io
import json
import tempfile
import threading
import unittest
from datetime import datetime
from pathlib import Path
from unittest import mock
from zoneinfo import ZoneInfo

from futuresfund import research_bars, yahoo_bars

NY = ZoneInfo("America/New_York")


def _epoch(text: str) -> int:
    return int(datetime.strptime(text, "%Y-%m-%d %H:%M").replace(tzinfo=NY).timestamp())


class YahooBarsTests(unittest.TestCase):
    def setUp(self):
        self.base = Path(tempfile.mkdtemp())

    def _store(self, bars: dict[int, tuple]) -> None:
        file = yahoo_bars.path("NQ", self.base)
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(json.dumps({"root": "NQ", "symbol": "NQ=F", "width": 300, "bars": {str(k): list(v) for k, v in bars.items()}}), encoding="utf-8")

    def test_update_keeps_what_yahoo_had_and_adds_only_new_bars(self):
        first = {_epoch("2026-11-04 09:30"): (1.0, 2.0, 0.5, 1.5, 10.0)}
        with mock.patch.object(yahoo_bars, "fetch", return_value=("NQ=F", first)):
            self.assertEqual(yahoo_bars.update("NQ", self.base)["added"], 1)
        second = {_epoch("2026-11-04 09:30"): (9.0, 9.0, 9.0, 9.0, 9.0), _epoch("2026-11-04 09:35"): (1.5, 2.5, 1.0, 2.0, 11.0)}
        with mock.patch.object(yahoo_bars, "fetch", return_value=("NQ=F", second)):
            result = yahoo_bars.update("NQ", self.base)
        self.assertEqual((result["added"], result["stored"]), (1, 2))
        kept = yahoo_bars.stored("NQ", self.base)
        self.assertEqual(kept[_epoch("2026-11-04 09:30")], (1.0, 2.0, 0.5, 1.5, 10.0))

    def test_the_bar_yahoo_is_still_building_is_not_taken(self):
        # Yahoo's prices run ten minutes late, and its list ends with the last price as a bar of its own.
        first = _epoch("2026-12-23 12:15")
        answer = {"chart": {"result": [{
            "timestamp": [first, first + 300, first + 600, first + 768],
            "indicators": {"quote": [{
                "open": [10.0, 11.0, 12.0, 12.5], "high": [12.0, 13.0, 14.0, 12.5], "low": [9.0, 10.0, 11.0, 12.5], "close": [11.0, 12.0, 13.0, 12.5],
                "volume": [5, 6, 2, 0],
            }]},
        }]}}
        with mock.patch.object(yahoo_bars.urllib.request, "urlopen", return_value=io.BytesIO(json.dumps(answer).encode())):
            _name, bars = yahoo_bars.fetch("NQ", "NQ=F")
        self.assertEqual(sorted(bars), [first, first + 300])

    def test_a_last_price_kept_as_a_bar_is_left_out_and_replaced_by_the_next_pull(self):
        when = _epoch("2026-12-23 12:25")
        self._store({when: (27953.25, 27953.25, 27953.25, 27953.25, 0.0), when - 300: (1.0, 1.0, 1.0, 1.0, 3.0)})
        self.assertEqual(sorted(yahoo_bars.stored("NQ", self.base)), [when - 300])
        whole = {when: (27950.0, 27960.0, 27940.0, 27955.0, 900.0)}
        with mock.patch.object(yahoo_bars, "fetch", return_value=("NQ=F", whole)):
            self.assertEqual(yahoo_bars.update("NQ", self.base)["added"], 1)
        self.assertEqual(yahoo_bars.stored("NQ", self.base)[when], whole[when])

    def test_a_hole_is_asked_for_once_every_five_minutes(self):
        self.assertFalse(yahoo_bars.fill_soon("NQ"), "a test run must not ask Yahoo")
        source = Path(yahoo_bars.__file__).read_text(encoding="utf-8")
        spec = importlib.util.spec_from_loader("yahoo_bars_again", loader=None)
        fresh = importlib.util.module_from_spec(spec)
        exec(compile(source, "yahoo_bars_again", "exec"), fresh.__dict__)
        pulled, clock = threading.Event(), [1000.0]
        fresh.update = lambda root: pulled.set()
        with mock.patch.object(fresh.time, "monotonic", lambda: clock[0]):
            self.assertTrue(fresh.fill_soon("nq"))
            self.assertFalse(fresh.fill_soon("NQ"))
            self.assertTrue(fresh.fill_soon("ES"))
            clock[0] += 301
            self.assertTrue(fresh.fill_soon("NQ"))
        self.assertTrue(pulled.wait(5))

    def test_a_filled_hole_is_on_the_chart_at_once(self):
        # The live tail is read again every 15 minutes. Yahoo's file fills it, so a new file must not wait for that.
        rows = [{"t": _epoch("2026-12-23 09:20"), "o": 1.0, "h": 1.0, "l": 1.0, "c": 1.0, "v": 1.0, "source": "databento"}]
        seen = []
        with mock.patch.object(research_bars, "_historical", return_value={1: (1, 1, 1, 1, 1)}), \
                mock.patch.object(research_bars, "_databento_series", return_value=rows), \
                mock.patch.object(research_bars, "_sources", side_effect=lambda root, frame: ("file", len(seen))), \
                mock.patch.object(research_bars, "_live", side_effect=lambda root: seen.append(1) or {}), \
                mock.patch.object(research_bars, "_with_yahoo", return_value=[]), \
                mock.patch.object(research_bars, "_yahoo_minutes", return_value=set()):
            research_bars._SERIES.pop(("NQ", "5m"), None)
            research_bars.full_series("NQ", "5m")
            self.assertEqual(len(seen), 1)
            research_bars.full_series("NQ", "5m")      # the file changed since (one more look)
            self.assertEqual(len(seen), 2)
        research_bars._SERIES.pop(("NQ", "5m"), None)

    def test_fifteen_minute_bars_need_three_whole_five_minute_bars(self):
        self._store({
            _epoch("2026-11-04 09:30"): (1.0, 2.0, 0.5, 1.5, 10.0),
            _epoch("2026-11-04 09:35"): (1.5, 3.0, 1.0, 2.5, 11.0),
            _epoch("2026-11-04 09:40"): (2.5, 2.75, 0.25, 0.5, 12.0),
            _epoch("2026-11-04 09:45"): (0.5, 1.0, 0.0, 0.75, 13.0),
        })
        folded = yahoo_bars.folded("NQ", 900, self.base)
        self.assertEqual(folded, {_epoch("2026-11-04 09:30"): (1.0, 3.0, 0.25, 0.5, 33.0)})
        self.assertEqual(yahoo_bars.folded("NQ", 3600, self.base), {})
        self.assertEqual(yahoo_bars.folded("NQ", 120, self.base), {})

    def test_an_hour_bar_needs_twelve_five_minute_bars_and_follows_the_charts_offset(self):
        bars = {_epoch("2026-11-04 10:00") + 300 * k: (10.0 + k, 11.0 + k, 9.0 + k, 10.5 + k, 1.0) for k in range(12)}
        self._store(bars)
        self.assertEqual(yahoo_bars.folded("NQ", 3600, self.base), {_epoch("2026-11-04 10:00"): (10.0, 22.0, 9.0, 21.5, 12.0)})
        # cattle hours run from 09:30 (offset 1800): these twelve bars straddle two of them, so none is whole
        self.assertEqual(yahoo_bars.folded("NQ", 3600, self.base, offset=1800), {})
        del bars[_epoch("2026-11-04 10:55")]
        self._store(bars)
        self.assertEqual(yahoo_bars.folded("NQ", 3600, self.base), {})

    def test_refresh_all_pulls_every_instrument_and_one_fault_does_not_stop_the_rest(self):
        calls = []

        def fake_update(root, base=None, symbol=None):
            calls.append(root)
            if root == "PA":
                raise OSError("no answer")
            return {"root": root, "symbol": f"{root}=F", "yahoo": 3, "added": 1, "stored": 3}

        with mock.patch.object(yahoo_bars, "update", side_effect=fake_update):
            rows = yahoo_bars.refresh_all(["NQ", "PA", "GC"], self.base)
        self.assertEqual(calls, ["NQ", "PA", "GC"])
        self.assertEqual([row["root"] for row in rows], ["NQ", "PA", "GC"])
        self.assertIn("no answer", rows[1]["error"])
        self.assertEqual(rows[2]["added"], 1)

    def test_the_series_takes_a_yahoo_bar_only_where_it_has_none_and_the_market_is_open(self):
        self._store({
            _epoch("2026-11-04 09:30"): (1.0, 2.0, 0.5, 1.5, 10.0),   # missing from the series: added
            _epoch("2026-11-04 09:35"): (9.0, 9.0, 9.0, 9.0, 9.0),   # the series has it: the desk's bar wins
            _epoch("2026-11-04 17:30"): (1.0, 1.0, 1.0, 1.0, 1.0),   # the market is shut 17:00 to 18:00: left out
        })
        rows = [{"t": _epoch("2026-11-04 09:35"), "o": 5.0, "h": 5.0, "l": 5.0, "c": 5.0, "v": 1.0, "source": "alert"}]
        original = yahoo_bars.path
        with mock.patch.object(yahoo_bars, "path", side_effect=lambda root, base=None: original(root, self.base)):
            filled = research_bars._with_yahoo("NQ", 300, rows)
        self.assertEqual([(row["t"], row["source"], row["c"]) for row in filled], [
            (_epoch("2026-11-04 09:30"), "yahoo", 1.5),
            (_epoch("2026-11-04 09:35"), "alert", 5.0),
        ])
        self.assertEqual(research_bars._with_yahoo("NQ", 60, rows), rows)


if __name__ == "__main__":
    unittest.main()
