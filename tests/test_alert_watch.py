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
        # An alert ends the spell; the next quiet spell gets its own email.
        alert_watch.note_alert(_at(2026, 11, 10, 10, 0))
        self.assertFalse(alert_watch.check(board, _at(2026, 11, 10, 10, 2)))
        self.assertTrue(alert_watch.check(board, _at(2026, 11, 10, 10, 10)))
        self.assertEqual(self.send.call_count, 2)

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
