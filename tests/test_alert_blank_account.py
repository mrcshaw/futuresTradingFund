"""A price candle needs no account; an order alert still does (owner, 2026-11-17)."""

import json
import unittest

from futuresfund import alerts

CANDLE = {"id": "desk-bar", "account": "", "instrument": "GC!", "timeframe": "1", "time": "2026-11-17 04:39:00",
          "open": 3867, "high": 3867.4, "low": 3866.5, "close": 3866.8, "price": 3866.8, "volume": 33}


class BlankAccountTest(unittest.TestCase):
    def test_a_price_candle_with_a_blank_account_is_read(self):
        signal = alerts.parse_alert(json.dumps(CANDLE))
        self.assertEqual(signal["id"], "desk-bar")
        self.assertEqual(signal["price"], 3866.8)
        self.assertEqual(signal["account"], "Paper")

    def test_an_order_alert_still_needs_its_account(self):
        order = {key: value for key, value in CANDLE.items() if key != "id"}
        with self.assertRaises(ValueError):
            alerts.parse_alert(json.dumps(order))


if __name__ == "__main__":
    unittest.main()
