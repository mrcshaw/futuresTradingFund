"""TradingView gives up on a webhook after about 3 seconds: price and tracked-trade alerts are answered at once
and processed after, in arrival order (owner, 2026-11-22: the minute price alerts timed out)."""

from __future__ import annotations

import threading
import time
import unittest
from unittest import mock

from fastapi.testclient import TestClient

from futuresfund import server

TOKEN = "test-token"
CANDLE = '{"id":"desk-bar","account":"","instrument":"CL!","timeframe":"1","time":"2026-11-22 18:56:00","open":1,"high":2,"low":0.5,"close":1.5,"price":1.5,"volume":10}'
TRADE = "account=PAAPEX4415870000007; instrument=MNQZ2026; action=sell; qty=1; market_position=short; prev_market_position=flat"


class AnswerTests(unittest.TestCase):
    def setUp(self):
        patches = [
            mock.patch.object(server, "webhook_token", return_value=TOKEN),
            mock.patch("futuresfund.alert_watch.note_alert"),
        ]
        for item in patches:
            item.start()
            self.addCleanup(item.stop)
        self.client = TestClient(server.app)

    def test_slow_candles_are_answered_at_once_and_recorded_in_order(self):
        seen, done = [], threading.Event()

        def slow(_board, signal):
            time.sleep(1.5)
            seen.append(signal["price"])
            if len(seen) == 3:
                done.set()

        with mock.patch.object(server, "handle_interval", side_effect=slow):
            started = time.monotonic()
            for close in (1.5, 2.5, 3.5):
                answer = self.client.post(f"/hooks/tradingview/{TOKEN}", content=CANDLE.replace('"close":1.5', f'"close":{close},"price":{close}').replace('"price":1.5,', '', 1))
                self.assertEqual(answer.status_code, 200)
                self.assertTrue(answer.json()["queued"])
            self.assertLess(time.monotonic() - started, 1.0)
            self.assertTrue(done.wait(10))
        self.assertEqual(seen, [1.5, 2.5, 3.5])

    def test_trade_alerts_are_answered_at_once_on_both_addresses(self):
        calls, done = [], threading.Event()

        def slow(raw):
            time.sleep(1.5)
            calls.append(raw)
            if len(calls) == 2:
                done.set()
            return {"ok": True}

        with mock.patch.object(server, "_track_script_trade", side_effect=slow):
            started = time.monotonic()
            for path in (f"/hooks/tradingview/{TOKEN}", f"/hooks/trades/{TOKEN}"):
                answer = self.client.post(path, content=TRADE)
                self.assertEqual(answer.status_code, 200)
                self.assertTrue(answer.json()["queued"])
            self.assertLess(time.monotonic() - started, 1.0)
            self.assertTrue(done.wait(10))
        self.assertEqual(calls, [TRADE, TRADE])

    def test_a_wrong_address_is_still_turned_away(self):
        self.assertEqual(self.client.post("/hooks/tradingview/wrong", content=CANDLE).status_code, 404)


if __name__ == "__main__":
    unittest.main()

    def test_a_candle_posted_to_the_trade_address_is_recorded_not_logged_as_an_untracked_trade(self):
        # Owner, 2026-12-11: price alerts on the trade address were logged as untracked trade alerts 5,000 times a day.
        seen, done = [], threading.Event()

        def record(_board, signal):
            seen.append(signal["price"])
            done.set()

        with mock.patch.object(server, "handle_interval", side_effect=record), \
                mock.patch.object(server, "_track_script_trade") as tracked:
            answer = self.client.post(f"/hooks/trades/{TOKEN}", content=CANDLE)
            self.assertEqual(answer.status_code, 200)
            self.assertTrue(done.wait(10))
        self.assertEqual(seen, [1.5])
        tracked.assert_not_called()
