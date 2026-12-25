"""The exchange's holidays, against the days on which five years of one-minute NQ candles stopped early or did not come."""

import unittest
from datetime import date, datetime, timedelta

from futuresfund import alert_watch, exchange_days
from futuresfund.research_bars import candle_due

# The last minute of each short day, and the weekdays without a session, as the candles have them.
AT_13_00 = """2021-11-25 2022-01-17 2022-02-21 2022-05-30 2022-06-20 2022-07-04 2022-09-05 2022-11-24 2023-01-16 2023-02-20 2023-05-29
2023-06-19 2023-07-04 2023-09-04 2023-11-23 2024-01-15 2024-02-19 2024-05-27 2024-06-19 2024-07-04 2024-09-02 2024-11-28 2025-01-20
2025-02-17 2025-05-26 2025-06-19 2025-07-04 2025-09-01 2025-11-27 2026-01-19 2026-02-16 2026-05-25 2026-06-19 2026-07-03 2026-09-07 2026-11-26"""
AT_13_15 = "2021-11-26 2022-11-25 2023-07-03 2023-11-24 2024-07-03 2024-11-29 2024-12-24 2025-07-03 2025-11-28 2025-12-24 2026-11-27 2026-12-24"
SHUT = """2021-12-24 2022-04-15 2022-12-26 2023-01-02 2023-12-25 2024-01-01 2024-03-29 2024-12-25 2025-01-01 2025-04-18 2025-12-25 2026-01-01
2026-12-25"""
# The index futures traded until 9:15 on the two Good Fridays that brought a jobs report. The calendar calls those days shut.
UNTIL_9_15 = "2023-04-07 2026-04-03"


def at(text: str) -> int:
    return int(datetime.strptime(text, "%Y-%m-%d %H:%M").replace(tzinfo=exchange_days.ET).timestamp())


class CalendarTests(unittest.TestCase):
    def test_every_day_of_five_years(self):
        day, short, shut = date(2021, 10, 4), {}, []
        while day <= date(2026, 12, 31):
            if day.weekday() < 5:
                if exchange_days.closed_day(day):
                    shut.append(day.isoformat())
                elif exchange_days.early_stop(day):
                    short.setdefault(exchange_days.early_stop(day), []).append(day.isoformat())
            day += timedelta(days=1)
        self.assertEqual(short, {780: AT_13_00.split(), 795: AT_13_15.split()})
        self.assertEqual(shut, sorted(SHUT.split() + UNTIL_9_15.split()))

    def test_the_next_years_holidays(self):
        """New Year 2028 is a Saturday, which is not made up for, and Christmas 2027 is taken on the Friday before."""
        self.assertEqual([exchange_days.closed_day(date(*day)) for day in ((2027, 1, 1), (2027, 3, 26), (2027, 12, 24), (2027, 12, 31), (2028, 1, 3))], [True, True, True, False, False])
        self.assertEqual([exchange_days.early_stop(date(*day)) for day in ((2027, 12, 23), (2027, 12, 24), (2027, 7, 5), (2027, 7, 2))], [None, None, 780, None])

    def test_when_a_candle_is_due(self):
        for moment, due in (
            ("2026-12-24 13:10", True), ("2026-12-24 13:15", False), ("2026-12-24 18:00", False), ("2026-12-25 10:00", False), ("2026-12-25 19:00", False),
            ("2026-12-27 17:55", False), ("2026-12-27 18:00", True), ("2026-12-31 16:55", True), ("2026-12-31 18:00", False), ("2027-01-03 18:00", True),
            ("2027-01-18 12:55", True), ("2027-01-18 13:00", False), ("2027-01-18 18:00", True), ("2026-12-22 17:30", False), ("2026-12-22 13:30", True),
        ):
            self.assertEqual(candle_due(at(moment)), due, moment)

    def test_quiet_alerts_are_no_alarm_on_a_holiday(self):
        """Otherwise the owner gets a mail every quarter of an hour from Christmas Eve until Friday evening."""
        for last, now, alarm in (
            ("2026-12-24 13:15", "2026-12-24 16:00", False), ("2026-12-24 13:15", "2026-12-25 12:00", False), ("2026-12-24 13:15", "2026-12-27 18:03", False),
            ("2026-12-24 13:15", "2026-12-27 18:07", True), ("2026-12-24 11:00", "2026-12-24 12:00", True),
        ):
            self.assertEqual(alert_watch.quiet(at(last), at(now)), alarm, (last, now))
        shown = alert_watch.status(now=at("2026-12-25 12:00"), markets={})
        self.assertEqual(shown["state"], "closed")


if __name__ == "__main__":
    unittest.main()
