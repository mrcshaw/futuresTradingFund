"""The alert light and the current address in the page (owner, 2026-12-10)."""

import unittest
from unittest import mock

from futuresfund import alert_watch


class AlertLightTests(unittest.TestCase):
    def test_green_then_red_after_three_minutes_while_open(self):
        with mock.patch.object(alert_watch, "last_alert", return_value=1_000_000.0), \
                mock.patch("futuresfund.research_bars._market_open", return_value=True):
            self.assertEqual(alert_watch.status(now=1_000_000.0 + 179, markets={})["state"], "green")
            red = alert_watch.status(now=1_000_000.0 + 181, markets={})
        self.assertEqual(red["state"], "red")
        self.assertEqual(red["age_seconds"], 181)

    def test_gray_while_the_market_is_closed_and_red_with_no_alert_ever(self):
        with mock.patch.object(alert_watch, "last_alert", return_value=1_000_000.0), \
                mock.patch("futuresfund.research_bars._market_open", return_value=False):
            self.assertEqual(alert_watch.status(now=1_000_000.0 + 3600, markets={})["state"], "closed")
        with mock.patch.object(alert_watch, "last_alert", return_value=0.0), \
                mock.patch("futuresfund.research_bars._market_open", return_value=True):
            never = alert_watch.status(now=1_000_000.0, markets={})
        self.assertEqual((never["state"], never["last_alert"]), ("red", None))

    def test_one_quiet_market_turns_the_light_red(self):
        # Owner, 2026-12-10: the ES alert stayed dead while NQ and GC came back.
        now = 2_000_000.0
        markets = {"NQ": now - 120, "GC": now - 120, "ES": now - 3 * 86400, "LE": now - 30 * 86400}
        with mock.patch.object(alert_watch, "last_alert", return_value=now - 60), \
                mock.patch("futuresfund.research_bars._market_open", return_value=True):
            shown = alert_watch.status(now=now, markets=markets)
        self.assertEqual(shown["state"], "red")
        self.assertEqual(shown["quiet_markets"], ["ES"])
        self.assertEqual([row["root"] for row in shown["markets"]], ["ES", "GC", "NQ"])   # LE stopped weeks ago

    def test_markets_off_the_desk_do_not_turn_the_light_red(self):
        # Owner, 2026-12-11: markets that left the desk (then natural gas and cattle; since 2026-12-18 they are back and
        # bonds and the euro stand in here) and QO, which is not traded: their old candles must not keep it red.
        now = 2_000_000.0
        markets = {"NQ": now - 120, "GC": now - 120, "SIL": now - 120, "ZB": now - 8 * 86400,
                   "6E": now - 8 * 86400, "6B": now - 8 * 86400, "QO": now - 4 * 86400}
        with mock.patch.object(alert_watch, "last_alert", return_value=now - 60), \
                mock.patch("futuresfund.research_bars._market_open", return_value=True):
            shown = alert_watch.status(now=now, markets=markets)
        self.assertEqual(shown["state"], "green")
        self.assertEqual(shown["quiet_markets"], [])
        self.assertEqual([row["root"] for row in shown["markets"]], ["GC", "NQ", "QO", "SIL"])

    def test_the_newest_candle_of_each_market_is_read_from_its_archive(self):
        import json
        import tempfile
        from pathlib import Path

        with tempfile.TemporaryDirectory() as folder:
            Path(folder, "ES_2026-11.jsonl").write_text(json.dumps({"epoch": 1_000_000_000}) + "\n", encoding="utf-8")
            Path(folder, "ES_2026-12.jsonl").write_text(json.dumps({"epoch": 1_000_000_000}) + "\n" + json.dumps({"epoch": 2_000_000_000}) + "\n", encoding="utf-8")
            self.assertEqual(alert_watch.market_candles(Path(folder)), {"ES": 2_000_000.0})

    def test_the_token_never_goes_through_the_public_tunnel(self):
        from fastapi.testclient import TestClient

        from futuresfund import server

        with mock.patch("futuresfund.tunnel.current_url", return_value="https://new-address.trycloudflare.com"), \
                mock.patch("futuresfund.tunnel.webhook_line", return_value="TradingView price alerts: https://new-address.trycloudflare.com/hooks/tradingview/SECRET"), \
                mock.patch("futuresfund.tunnel.trades_hook_line", return_value="TradingView trade tracking (sends no orders): https://new-address.trycloudflare.com/hooks/trades/SECRET"), \
                mock.patch.object(alert_watch, "last_alert", return_value=0.0):
            client = TestClient(server.app, base_url="http://127.0.0.1:8788")
            local = client.get("/api/alert-status").json()
            public = client.get("/api/alert-status", headers={"cf-ray": "abc"}).json()
            renamed = client.get("/api/alert-status", headers={"Host": "evil.example"}).json()
        self.assertNotIn("SECRET", str(renamed))
        self.assertEqual(local["address"], "https://new-address.trycloudflare.com")
        self.assertTrue(local["price_alert_url"].endswith("/hooks/tradingview/SECRET"))
        self.assertEqual(public["address"], "https://new-address.trycloudflare.com")
        self.assertNotIn("SECRET", str(public))

    def test_the_page_has_the_light(self):
        from pathlib import Path

        from futuresfund import server

        static = Path(server.__file__).resolve().parent / "static"
        self.assertIn('id="alert-light"', (static / "index.html").read_text(encoding="utf-8"))
        app = (static / "app.js").read_text(encoding="utf-8")
        self.assertIn('fetch("/api/alert-status"', app)


if __name__ == "__main__":
    unittest.main()
