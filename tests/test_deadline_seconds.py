import datetime as dt
import unittest
import collector
import deadline_recheck

BASE = dt.datetime(1899, 12, 30)

def shown(serial):
    """What the sheet displays: the serial rounded to the nearest second."""
    return (BASE + dt.timedelta(seconds=round(serial * 86400))).strftime("%Y-%m-%d %H:%M")

class DeadlineSecondsTest(unittest.TestCase):
    CASES = {"2026-12-27T14:59:59.999Z": "2026-12-27 23:59", "2026-12-28T00:00:59.999Z": "2026-12-28 09:00",
             "2026-12-27T23:59:59+09:00": "2026-12-27 23:59", "2026-12-27T15:00:00Z": "2026-12-28 00:00"}
    def test_collectors_store_the_stated_minute(self):
        for raw, expected in self.CASES.items():
            with self.subTest(raw=raw):
                self.assertEqual(shown(collector.deadline_serial(raw)[0]), expected)
                self.assertEqual(shown(deadline_recheck.parse_deadline(raw)[0]), expected)
    def test_a_date_alone_is_unchanged(self):
        self.assertTrue(float(collector.deadline_serial("2026-12-27")[0]).is_integer())
        self.assertEqual(shown(deadline_recheck.parse_deadline("2026-12-27")[0]), "2026-12-27 00:00")
    def test_closing_uses_the_exact_instant(self):
        self.assertEqual(deadline_recheck.parse_deadline("2026-12-27T14:59:59.999Z")[1].second, 59)

if __name__ == "__main__":
    unittest.main()
