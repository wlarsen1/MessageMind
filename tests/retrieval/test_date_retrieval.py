"""Regression tests for relative-date parsing (no network, real messages, or API calls)."""
import unittest
from datetime import datetime, timezone
from zoneinfo import ZoneInfo
from server.retrieval.date_retrieval import resolve_dates

DENVER = ZoneInfo("America/Denver")
# Friday November 6, 2026 at 9am MST
NOW = datetime(2026, 11, 6, 16, 0, tzinfo=timezone.utc)

class DateRetrievalTests(unittest.TestCase):
    def test_weekend_resolves_to_november_not_old_january(self):
        result = resolve_dates("Do I have any plans for this weekend?", DENVER, NOW)
        self.assertEqual(result["event_start"], "2026-11-07")
        self.assertEqual(result["event_end"], "2026-11-08")
        self.assertEqual(result["recent_window_start"], "2026-10-16")
        self.assertEqual(result["today"], "2026-11-06")
        self.assertEqual(result["timezone"], "America/Denver")
        self.assertTrue(result["planning_question"])
        self.assertTrue(result["query_from"].startswith("2026-10-16"))
        self.assertLessEqual(datetime.fromisoformat(result["query_to"]), NOW.replace(minute=1))

    def test_next_weekend_is_nov_14_to_15(self):
        result = resolve_dates("Any plans for next weekend?", DENVER, NOW)
        self.assertEqual((result["event_start"], result["event_end"]),
                         ("2026-11-14", "2026-11-15"))

    def test_today_and_tomorrow(self):
        self.assertEqual(resolve_dates("What did I say today?", DENVER, NOW)["event_start"],
                         "2026-11-06")
        self.assertEqual(resolve_dates("Do I have dinner plans tomorrow?", DENVER, NOW)["event_start"],
                         "2026-11-07")

    def test_next_friday(self):
        result = resolve_dates("What's happening next Friday?", DENVER, NOW)
        self.assertEqual(result["event_start"], "2026-11-13")

    def test_last_weekend(self):
        result = resolve_dates("Did we have plans last weekend?", DENVER, NOW)
        self.assertEqual((result["event_start"], result["event_end"]),
                         ("2026-10-31", "2026-11-01"))

    def test_previous_mention_without_plans_only_searches_event_day(self):
        result = resolve_dates("What did I text yesterday?", DENVER, NOW)
        self.assertEqual(result["recent_window_start"], "2026-11-05")

    def test_bare_saturday_means_upcoming_saturday(self):
        result = resolve_dates("Do I have plans Saturday?", DENVER, NOW)
        self.assertEqual(result["event_start"], "2026-11-07")
        self.assertTrue(result["planning_question"])

    def test_multiple_weekends_are_ambiguous(self):
        self.assertIsNone(resolve_dates("This weekend or next weekend?", DENVER, NOW))

    def test_no_date_no_new_filter(self):
        self.assertIsNone(resolve_dates("What did we decide about golf?", DENVER, NOW))

    def test_explicit_iso_date(self):
        self.assertEqual(resolve_dates("Do I have an appointment on 2026-11-20?", DENVER, NOW)["event_start"],
                         "2026-11-20")

    def test_conflicting_multiple_date_mentions_are_not_guessed(self):
        self.assertIsNone(resolve_dates("What happened yesterday and today?", DENVER, NOW))

if __name__ == "__main__":
    unittest.main()
