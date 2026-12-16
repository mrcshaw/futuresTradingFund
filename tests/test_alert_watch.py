"""Quiet TradingView alerts: the portfolio manager emails the current alert address (owner, 2026-11-10)."""

import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from unittest import mock
from zoneinfo import ZoneInfo

from futuresfund import alert_watch

NY = ZoneInfo("America/New_York")


def _at(*parts):
    return datetime(*parts, tzinfo=NY).timestamp()


class QuietTests(unittest.TestCase):
    def test_five_open_minutes_without_an_alert_is_quiet(self):
        last = _at(2026, 11, 10, 9, 30)
        self.assertFalse(alert_watch.quiet(last, _at(2026, 11, 10, 9, 34)))
        self.assertTrue(alert_watch.quiet(last, _at(2026, 11, 10, 9, 36)))

    def test_the_daily_halt_and_the_weekend_do_not_count(self):
        # 16:59 alert, then the 17:00 to 18:00 halt: quiet only five minutes after the 18:00 open.
        self.assertFalse(alert_watch.quiet(_at(2026, 11, 10, 16, 59), _at(2026, 11, 10, 17, 50)))
        self.assertFalse(alert_watch.quiet(_at(2026, 11, 10, 16, 59), _at(2026, 11, 10, 18, 3)))
        self.assertTrue(alert_watch.quiet(_at(2026, 11, 10, 16, 59), _at(2026, 11, 10, 18, 6)))
        # Friday's last alert, then the weekend until the Sunday 18:00 open.
        friday = _at(2026, 11, 6, 16, 59)
        self.assertFalse(alert_watch.quiet(friday, _at(2026, 11, 8, 12, 0)))
        self.assertFalse(alert_watch.quiet(friday, _at(2026, 11, 8, 18, 3)))
        self.assertTrue(alert_watch.quiet(friday, _at(2026, 11, 8, 18, 6)))


class CheckTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        patches = [
            mock.patch.object(alert_watch, "_STATE", Path(folder.name) / "alert_watch.json"),
            mock.patch.object(alert_watch, "_last", 0.0),
            mock.patch.object(alert_watch, "_saved", 0.0),
            mock.patch.object(alert_watch, "_newest_candle", return_value=0.0),
            mock.patch.object(alert_watch, "message", return_value=("subject", "body")),
            mock.patch.object(alert_watch, "quiet_markets", return_value=[]),
        ]
        for patch in patches:
            patch.start()
            self.addCleanup(patch.stop)
        sent = mock.patch("futuresfund.mailer.send_report")
        self.send = sent.start()
        self.addCleanup(sent.stop)

    def test_one_email_for_each_quiet_spell(self):
        board = mock.Mock()
        alert_watch.note_alert(_at(2026, 11, 10, 9, 30))
        self.assertFalse(alert_watch.check(board, _at(2026, 11, 10, 9, 33)))
        self.assertTrue(alert_watch.check(board, _at(2026, 11, 10, 9, 40)))
        self.assertFalse(alert_watch.check(board, _at(2026, 11, 10, 9, 50)))
        self.assertEqual(self.send.call_count, 1)
        board.post.assert_called_once()
        self.assertEqual(board.post.call_args.args[0], "Portfolio Manager")
        # An alert ends the spell with one "back" email; the next quiet spell gets its own email.
        alert_watch.note_alert(_at(2026, 11, 10, 10, 0))
        self.assertFalse(alert_watch.check(board, _at(2026, 11, 10, 10, 2)))
        self.assertEqual(self.send.call_count, 2)
        self.assertEqual(self.send.call_args.args[1], "TradingView alerts are back")
        self.assertFalse(alert_watch.check(board, _at(2026, 11, 10, 10, 3)))
        self.assertEqual(self.send.call_count, 2)
        self.assertTrue(alert_watch.check(board, _at(2026, 11, 10, 10, 10)))
        self.assertEqual(self.send.call_count, 3)

    def test_the_email_repeats_every_15_minutes_while_quiet(self):
        # Owner, 2026-12-11: "send an email every 15 min we don't get data".
        alert_watch.note_alert(_at(2026, 11, 10, 9, 30))
        self.assertTrue(alert_watch.check(None, _at(2026, 11, 10, 9, 40)))
        self.assertFalse(alert_watch.check(None, _at(2026, 11, 10, 9, 54)))
        self.assertTrue(alert_watch.check(None, _at(2026, 11, 10, 9, 55)))
        self.assertTrue(alert_watch.check(None, _at(2026, 11, 10, 10, 10)))
        self.assertEqual(self.send.call_count, 3)
        self.assertIn("repeats every 15 minutes", self.send.call_args.args[0])

    def test_one_market_going_quiet_is_emailed_too(self):
        alert_watch.note_alert(_at(2026, 11, 10, 9, 39))
        with mock.patch.object(alert_watch, "quiet_markets", return_value=["ES"]), \
                mock.patch.object(alert_watch, "market_message", return_value=("ES stopped", "body")):
            self.assertTrue(alert_watch.check(None, _at(2026, 11, 10, 9, 40)))
            alert_watch.note_alert(_at(2026, 11, 10, 9, 45))
            self.assertFalse(alert_watch.check(None, _at(2026, 11, 10, 9, 46)))
            alert_watch.note_alert(_at(2026, 11, 10, 9, 55))
            self.assertTrue(alert_watch.check(None, _at(2026, 11, 10, 9, 56)))
        self.assertEqual(self.send.call_args.args[1], "ES stopped")
        alert_watch.note_alert(_at(2026, 11, 10, 9, 58))
        self.assertFalse(alert_watch.check(None, _at(2026, 11, 10, 9, 59)))
        self.assertEqual(self.send.call_args.args[1], "TradingView alerts are back")

    def test_no_back_email_without_a_quiet_email(self):
        alert_watch.note_alert(_at(2026, 11, 10, 9, 30))
        self.assertFalse(alert_watch.check(None, _at(2026, 11, 10, 9, 33)))
        alert_watch.note_alert(_at(2026, 11, 10, 9, 34))
        self.assertFalse(alert_watch.check(None, _at(2026, 11, 10, 9, 35)))
        self.send.assert_not_called()

    def test_each_alert_saves_the_address_it_reached(self):
        with mock.patch("futuresfund.tunnel.current_url", return_value="https://a-b.trycloudflare.com"):
            alert_watch.note_alert(_at(2026, 11, 10, 9, 30))
        self.assertEqual(alert_watch._load()["alert_url"], "https://a-b.trycloudflare.com")

    def test_the_spell_is_remembered_across_a_restart(self):
        alert_watch.note_alert(_at(2026, 11, 10, 9, 30))
        self.assertTrue(alert_watch.check(None, _at(2026, 11, 10, 9, 40)))
        with mock.patch.object(alert_watch, "_last", 0.0):
            self.assertFalse(alert_watch.check(None, _at(2026, 11, 10, 9, 45)))
        self.assertEqual(self.send.call_count, 1)

    def test_the_newest_stored_candle_counts_as_an_alert(self):
        with mock.patch.object(alert_watch, "_newest_candle", return_value=_at(2026, 11, 10, 9, 38)):
            self.assertFalse(alert_watch.check(None, _at(2026, 11, 10, 9, 40)))
        self.send.assert_not_called()


class MessageTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        patch = mock.patch.object(alert_watch, "_STATE", Path(folder.name) / "alert_watch.json")
        patch.start()
        self.addCleanup(patch.stop)

    def _reached(self, url):
        alert_watch._save({"last_alert": _at(2026, 12, 3, 5, 58), "alert_url": url})

    def test_an_unchanged_address_with_the_tunnel_down_says_no_change_is_needed(self):
        # Owner, 2026-12-03: a 10-minute tunnel outage asked for a new address when it had not changed.
        self._reached("https://a-b.trycloudflare.com")
        with mock.patch("futuresfund.tunnel.service_lines", return_value=[]),              mock.patch("futuresfund.tunnel.current_url", return_value="https://a-b.trycloudflare.com"),              mock.patch("futuresfund.tunnel.alert_link_ok", return_value=False):
            subject, body = alert_watch.message(_at(2026, 12, 3, 5, 58), _at(2026, 12, 3, 6, 5))
        self.assertEqual(subject, "TradingView alerts stopped: tunnel down, address unchanged")
        self.assertIn("do not need a new address", body)
        self.assertIn("Cloudflare tunnel", body)
        self.assertNotIn("old desk address", body)

    def test_an_unchanged_address_that_answers_points_at_tradingview(self):
        self._reached("https://a-b.trycloudflare.com")
        with mock.patch("futuresfund.tunnel.service_lines", return_value=[]),              mock.patch("futuresfund.tunnel.current_url", return_value="https://a-b.trycloudflare.com"),              mock.patch("futuresfund.tunnel.alert_link_ok", return_value=True):
            subject, body = alert_watch.message(_at(2026, 12, 3, 5, 58), _at(2026, 12, 3, 6, 5))
        self.assertEqual(subject, "TradingView alerts stopped: address unchanged")
        self.assertIn("still active in TradingView", body)

    def test_a_new_address_still_asks_for_the_alerts_to_move(self):
        self._reached("https://old-one.trycloudflare.com")
        with mock.patch("futuresfund.tunnel.service_lines", return_value=[]),              mock.patch("futuresfund.tunnel.current_url", return_value="https://a-b.trycloudflare.com"),              mock.patch("futuresfund.tunnel.alert_link_ok", return_value=True):
            subject, body = alert_watch.message(_at(2026, 12, 3, 5, 58), _at(2026, 12, 3, 6, 5))
        self.assertEqual(subject, "TradingView alerts stopped: current alert address")
        self.assertIn("old desk address", body)

    def test_the_back_email_names_the_gap(self):
        subject, body = alert_watch.back_message(_at(2026, 12, 3, 5, 58), _at(2026, 12, 3, 6, 8))
        self.assertEqual(subject, "TradingView alerts are back")
        self.assertIn("Thursday 2026-12-03 06:08 AM ET after 10 minutes without one", body)
        self.assertIn("Nothing needs to change", body)

    def test_the_email_names_the_last_alert_and_carries_the_alert_address(self):
        lines = ["View the desk on your phone: https://a-b.trycloudflare.com", "TradingView price alerts: https://a-b.trycloudflare.com/hooks/tradingview/T"]
        with mock.patch("futuresfund.tunnel.service_lines", return_value=lines), \
             mock.patch("futuresfund.tunnel.current_url", return_value="https://a-b.trycloudflare.com"), \
             mock.patch("futuresfund.tunnel.alert_link_ok", return_value=True):
            subject, body = alert_watch.message(_at(2026, 11, 6, 16, 59), _at(2026, 11, 8, 18, 10))
        self.assertIn("TradingView alerts stopped", subject)
        self.assertIn("Friday 2026-11-06 04:59 PM ET", body)
        self.assertIn("/hooks/tradingview/T", body)
        self.assertNotIn("could not reach", body)

    def test_an_address_that_does_not_answer_is_said_plainly(self):
        with mock.patch("futuresfund.tunnel.service_lines", return_value=[]), \
             mock.patch("futuresfund.tunnel.current_url", return_value="https://a-b.trycloudflare.com"), \
             mock.patch("futuresfund.tunnel.alert_link_ok", return_value=False):
            _subject, body = alert_watch.message(0.0, _at(2026, 11, 10, 9, 40))
        self.assertIn("could not reach this address", body)
        self.assertIn("since never", body)


if __name__ == "__main__":
    unittest.main()


class QuietMarketTests(unittest.TestCase):
    # Owner, 2026-12-11: palladium's alerts pause 5 to 7 minutes on their own; one market is stopped only after 20.
    def test_one_market_counts_as_stopped_only_after_twenty_minutes(self):
        shown = {"market_open": True, "quiet_markets": ["PA", "ES"],
                 "markets": [{"root": "PA", "age_seconds": 7 * 60}, {"root": "ES", "age_seconds": 25 * 60}]}
        with mock.patch.object(alert_watch, "status", return_value=shown):
            self.assertEqual(alert_watch.quiet_markets(1_000_000.0), ["ES"])
        with mock.patch.object(alert_watch, "status", return_value={**shown, "market_open": False}):
            self.assertEqual(alert_watch.quiet_markets(1_000_000.0), [])
