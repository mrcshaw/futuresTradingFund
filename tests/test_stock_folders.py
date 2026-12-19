"""One folder an instrument for the equities download.

The owner's QQQ and TQQQ one-minute batch keeps both symbols in one file. The desk
stores one instrument a folder, as it does for futures, so each symbol's rows are
written to chartData/<symbol>/ and that folder's series is that symbol's minutes.
"""

import csv
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from futuresfund import historical_bars

HEADER = ["ts_event", "rtype", "publisher_id", "instrument_id", "open", "high", "low", "close", "volume", "symbol"]


def row(stamp: str, price: float, volume: int, symbol: str) -> list:
    return [stamp, "33", "2", "13340", f"{price:.2f}", f"{price + 0.5:.2f}", f"{price - 0.5:.2f}", f"{price + 0.2:.2f}", str(volume), symbol]


class StockFolders(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary = TemporaryDirectory()
        self.charts = Path(self.temporary.name) / "chartData"
        self.download = self.charts / "historicalData"
        self.download.mkdir(parents=True)
        self.kept_charts = historical_bars.CHARTS
        self.kept_history = historical_bars.HISTORY
        historical_bars.CHARTS = self.charts
        historical_bars.HISTORY = self.download
        historical_bars._CACHE.clear()
        source = self.download / "xnas-itch-20211218-20261217.ohlcv-1m.csv"
        with source.open("w", encoding="utf-8", newline="") as handle:
            writer = csv.writer(handle)
            writer.writerow(HEADER)
            writer.writerow(row("2026-12-17T14:30:00.000000000Z", 600.00, 100_000, "QQQ"))
            writer.writerow(row("2026-12-17T14:30:00.000000000Z", 90.00, 50_000, "TQQQ"))
            writer.writerow(row("2026-12-17T14:31:00.000000000Z", 601.00, 110_000, "QQQ"))
            writer.writerow(row("2026-12-17T14:31:00.000000000Z", 90.50, 55_000, "TQQQ"))
            writer.writerow(row("2026-12-17T14:32:00.000000000Z", 9.00, 10, "QQQ-TQQQ"))

    def tearDown(self) -> None:
        historical_bars.CHARTS = self.kept_charts
        historical_bars.HISTORY = self.kept_history
        historical_bars._CACHE.clear()
        self.temporary.cleanup()

    def test_each_instrument_gets_its_own_folder(self) -> None:
        counts = historical_bars.organize_stocks(self.download)
        self.assertEqual(counts, {"QQQ": 2, "TQQQ": 2})
        self.assertTrue((self.charts / "qqq" / "xnas-itch-20211218-20261217.ohlcv-1m.csv").is_file())
        self.assertTrue((self.charts / "tqqq" / "xnas-itch-20211218-20261217.ohlcv-1m.csv").is_file())

    def test_one_folder_holds_only_its_own_instrument(self) -> None:
        historical_bars.organize_stocks(self.download)
        with (self.charts / "qqq" / "xnas-itch-20211218-20261217.ohlcv-1m.csv").open(encoding="utf-8", newline="") as handle:
            symbols = {line["symbol"] for line in csv.DictReader(handle)}
        self.assertEqual(symbols, {"QQQ"})

    def test_a_spread_is_left_out(self) -> None:
        counts = historical_bars.organize_stocks(self.download)
        self.assertNotIn("QQQ-TQQQ", counts)

    def test_only_the_symbols_asked_for(self) -> None:
        counts = historical_bars.organize_stocks(self.download, ("QQQ",))
        self.assertEqual(counts, {"QQQ": 2})
        self.assertFalse((self.charts / "tqqq").exists())

    def test_the_folder_builds_its_own_minute_series(self) -> None:
        historical_bars.organize_stocks(self.download)
        minutes = historical_bars.load_minutes("QQQ")
        self.assertEqual(len(minutes), 2)
        first = min(minutes)
        self.assertAlmostEqual(minutes[first][0], 600.00)
        self.assertAlmostEqual(minutes[first][4], 100_000)
        other = historical_bars.load_minutes("TQQQ")
        self.assertAlmostEqual(other[min(other)][0], 90.00)

    def test_a_stock_belongs_to_itself_and_a_future_to_its_product(self) -> None:
        self.assertTrue(historical_bars.belongs_to("QQQ", "QQQ"))
        self.assertFalse(historical_bars.belongs_to("QQQ", "TQQQ"))
        self.assertTrue(historical_bars.belongs_to("NQH7", "NQ"))
        self.assertFalse(historical_bars.belongs_to("NQH7", "QQQ"))
        self.assertFalse(historical_bars.belongs_to("ESH7", "NQ"))

    def test_the_futures_download_is_untouched_by_the_stock_filing(self) -> None:
        historical_bars.organize_stocks(self.download)
        self.assertTrue((self.download / "xnas-itch-20211218-20261217.ohlcv-1m.csv").is_file())


if __name__ == "__main__":
    unittest.main()
