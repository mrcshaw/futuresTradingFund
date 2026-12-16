"""Market news: scoring, merging, the move after a story, big moves and the alerts (owner, 2026-12-10)."""

import tempfile
import unittest
from pathlib import Path
from unittest import mock

from futuresfund import news_feed as nf

RSS = """<?xml version="1.0"?><rss><channel>
<item><title>Fed hikes rates by 25 bps in surprise move, Powell says more possible - Reuters</title><link>https://news.google.com/a</link>
<pubDate>Wed, 09 Dec 2026 19:00:30 GMT</pubDate><source url="https://reuters.com">Reuters</source></item>
<item><title>Ten stocks to buy for the holidays</title><link>https://x/b</link><pubDate>Wed, 09 Dec 2026 18:00:00 GMT</pubDate></item>
</channel></rss>"""

CALENDAR = """<weeklyevents><event><title>Federal Funds Rate</title><country>USD</country><date><![CDATA[12-09-2026]]></date>
<time><![CDATA[7:00pm]]></time><impact><![CDATA[High]]></impact><forecast><![CDATA[4.25%]]></forecast><previous><![CDATA[4.00%]]></previous></event>
<event><title>German ZEW</title><country>EUR</country><date>12-09-2026</date><time>10:00am</time><impact>High</impact></event></weeklyevents>"""

FOMC = 1796842800.0          # 2026-12-09 14:00 ET (19:00 GMT)


def candle_rows(start: float, count: int, jump_at: float | None = None, jump: float = 0.0):
    """Quiet 1-minute candles 0.25 points apart, with one jump of `jump` points from `jump_at` on."""
    rows = []
    price = 25000.0
    for i in range(count):
        stamp = start + 60 * i
        price += 0.25 if i % 2 else -0.25
        if jump_at is not None and stamp >= jump_at and stamp < jump_at + 300:
            price += jump / 5
        rows.append((stamp, price + 0.5, price - 0.5, price))
    return rows


class NewsFeedTests(unittest.TestCase):
    def test_a_feed_is_read_and_the_google_news_publisher_comes_off_the_title(self):
        items = nf.parse_feed(RSS, "Reuters")
        self.assertEqual(items[0]["title"], "Fed hikes rates by 25 bps in surprise move, Powell says more possible")
        self.assertEqual(items[0]["source"], "Reuters")
        self.assertAlmostEqual(items[0]["published"], FOMC + 30)
        self.assertEqual(nf.parse_feed("not xml", "X"), [])

    def test_the_calendar_keeps_us_events_and_reads_gmt(self):
        events = nf.parse_calendar(CALENDAR)
        self.assertEqual([e["title"] for e in events], ["Federal Funds Rate"])
        self.assertEqual(events[0]["time"], FOMC)
        self.assertEqual((events[0]["forecast"], events[0]["previous"]), ("4.25%", "4.00%"))

    def test_a_fed_surprise_scores_high_and_a_stock_tip_low(self):
        fed = nf.score("Fed hikes rates by 25 bps in surprise move, Powell says more possible", sources=3, squawk=True)
        self.assertEqual(fed["topics"][0], "Fed")
        self.assertGreaterEqual(fed["score"], 8)
        self.assertEqual(fed["markets"], ["NQ", "ES", "GC"])
        tip = nf.score("Ten stocks to buy for the holidays")
        self.assertLess(tip["score"], 3)
        gold = nf.score("Gold jumps to record as safe-haven demand surges")
        self.assertEqual(gold["markets"], ["GC"])
        self.assertFalse(nf.score("Federal holiday hours")["topics"] == ["Fed"])   # "fed" is matched as a word only

    def test_the_same_story_from_several_sources_is_one_story(self):
        items = [
            {"title": "Fed raises rates by 25 basis points", "source": "FinancialJuice", "published": FOMC + 5, "squawk": True},
            {"title": "Fed raises rates by 25 basis points, signals more", "source": "Reuters", "published": FOMC + 60},
            {"title": "Oil steady ahead of inventory data", "source": "CNBC", "published": FOMC + 90},
        ]
        stories = nf.merge([], items, now=FOMC + 120)
        fed = next(s for s in stories if "Fed" in s["title"])
        self.assertEqual(fed["sources"], ["FinancialJuice", "Reuters"])
        self.assertEqual(fed["first"], FOMC + 5)
        self.assertTrue(fed["squawk"])
        self.assertEqual(len(stories), 2)
        self.assertEqual(nf.merge(stories, [], now=FOMC + 4 * 86400), [])        # older than three days goes

    def test_the_move_after_a_story_and_the_big_move(self):
        rows = candle_rows(FOMC - 4 * 86400, 4 * 1440 + 60, jump_at=FOMC + 60, jump=-120.0)
        after = nf.reaction(FOMC, rows)
        self.assertLess(after["15"]["points"], -100)
        self.assertGreater(after["15"]["x"], 10)
        moves = nf.big_moves("NQ", rows, FOMC - 3600)
        self.assertEqual(len(moves), 1)
        self.assertLess(moves[0]["points"], -100)
        self.assertIsNone(nf.reaction(FOMC + 10 * 86400, rows))                 # no candle then

    def test_alerts_go_once_for_a_story_a_move_and_a_coming_event(self):
        sent = []
        state = {
            "stories": [{"id": "a", "title": "Fed hikes rates", "first": FOMC, "sources": ["Reuters"], "topics": ["Fed"],
                         "markets": ["NQ", "ES", "GC"], "score": 8.5}],
            "moves": [{"root": "NQ", "start": FOMC + 60, "end": FOMC + 360, "points": -150.0, "x": 9.0, "stories": []}],
            "calendar": [{"title": "CPI m/m", "impact": "High", "time": FOMC + 600}],
        }
        with mock.patch.object(nf, "_email", lambda subject, body: sent.append(subject)):
            first = nf.alerts(state, FOMC + 400)
            again = nf.alerts(state, FOMC + 450)
        self.assertEqual(len(first), 3)
        self.assertEqual(again, [])
        self.assertTrue(any(s.startswith("Market news 8.5/10") for s in sent))
        self.assertTrue(any(s.startswith("Big move: NQ -150.00") for s in sent))
        self.assertTrue(any(s.startswith("In 3 minutes: CPI m/m") for s in sent))

    def test_a_poll_reads_due_feeds_backs_off_a_refusal_and_saves(self):
        calls = []

        def get(url):
            calls.append(url)
            if "financialjuice" in url:
                raise OSError("HTTP Error 429: Too Many Requests")
            return CALENDAR if "faireconomy" in url else RSS

        with tempfile.TemporaryDirectory() as home, \
                mock.patch.object(nf, "state_path", return_value=Path(home) / "news.json"), \
                mock.patch.object(nf, "candles", return_value=[]), \
                mock.patch.object(nf, "_email", lambda *a: None):
            state = nf.poll(get=get, now=FOMC + 120)
            self.assertIn("financialjuice", " ".join(state["errors"]))
            self.assertTrue(any(s["title"].startswith("Fed hikes rates") for s in state["stories"]))
            count = len(calls)
            nf.poll(get=get, now=FOMC + 150)                   # nothing is due 30 seconds later
            self.assertEqual(len(calls), count)
            shown = nf.view()
        self.assertIn("FinancialJuice", shown["sources"])
        self.assertEqual(shown["errors"][0]["name"], "FinancialJuice")


if __name__ == "__main__":
    unittest.main()
