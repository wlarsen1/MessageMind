import json
import unittest
from datetime import datetime, timezone
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit
from zoneinfo import ZoneInfo

from flask import Flask, jsonify

from server.ai.ai_answers import register_answer
from server.retrieval.daily_summary import InvalidSummaryDate, parse_daily_summary, select_daily_messages


class DailySummaryTests(unittest.TestCase):
    def test_filters_received_messages_by_local_midnight_across_dst(self):
        tz = ZoneInfo("America/Denver")
        from server.retrieval.activity_router import bounds

        def rest(path):
            params = parse_qs(urlsplit(path).query)
            self.assertEqual(params["direction"], ["eq.Received"])
            self.assertEqual(params["and"], [
                "(timestamp.gte.2026-11-01T06:00:00+00:00,"
                "timestamp.lt.2026-11-02T07:00:00+00:00)"
            ])
            return []

        with patch("server.retrieval.daily_summary.bounds", side_effect=lambda day, zone: bounds(
            day, zone, datetime(2026, 11, 1, 18, tzinfo=timezone.utc)
        )):
            self.assertEqual(select_daily_messages(rest, "today", tz, incoming_only=True)[0], [])

    def test_explicit_dates_select_the_same_local_day(self):
        for date_text in ("November 4, 2026", "2026-11-04"):
            with self.subTest(date=date_text):
                day, incoming_only = parse_daily_summary(f"Summarize the messages I received on {date_text}.")

                def rest(path):
                    filters = parse_qs(urlsplit(path).query)
                    self.assertEqual(filters["direction"], ["eq.Received"])
                    self.assertEqual(filters["and"], [
                        "(timestamp.gte.2026-11-04T07:00:00+00:00,"
                        "timestamp.lt.2026-11-05T07:00:00+00:00)"
                    ])
                    return []

                self.assertEqual(select_daily_messages(
                    rest, day, ZoneInfo("America/Denver"), incoming_only=incoming_only
                ), ([], "November 4, 2026"))

    def test_invalid_calendar_date_stops_before_database_lookup(self):
        day, incoming_only = parse_daily_summary("Summarize my incoming texts on February 30, 2026.")
        with self.assertRaises(InvalidSummaryDate):
            select_daily_messages(
                lambda _: self.fail("Invalid dates must not query the database"),
                day, ZoneInfo("America/Denver"), incoming_only=incoming_only,
            )

    def test_daily_summary_uses_database_rows_without_embeddings(self):
        row = {
            "guid": "incoming", "timestamp": "2026-11-11T19:00:00Z",
            "direction": "Received", "body": "Practice starts at six.",
        }
        for rows in ([], [row]):
            with self.subTest(rows=len(rows)):
                app = Flask(__name__)
                def rest(path):
                    self.assertTrue(path.startswith("messages?"))
                    return rows

                def embed(_):
                    self.fail("Daily summaries should not request embeddings")

                def answer(*args):
                    self.assertTrue(rows)
                    content = json.dumps({"insights": [
                        {"text": "Practice starts at six.", "source_ids": ["M1"]},
                    ]})
                    return {"choices": [{"message": {"content": content}}]}

                register_answer(app, lambda: True, rest, answer, embed,
                                lambda stage, exc: (jsonify(error=stage), 503))
                with patch.dict("os.environ", {"OPENAI_API_KEY": "synthetic"}):
                    response = app.test_client().post("/api/assistant/answer", json={
                        "question": "Give me a summary of the messages sent to me today.",
                        "timezone": "America/Denver", "consent": True,
                    })
                self.assertEqual(response.status_code, 200, response.get_json())
                result = response.get_json()
                self.assertEqual(result["retrieval_mode"], "daily_summary")
                self.assertEqual([source["guid"] for source in result["sources"]],
                                 ["incoming"] if rows else [])
                if not rows:
                    self.assertIn("No incoming messages", result["answer"])

    def test_my_messages_routes_to_a_recap_with_both_directions(self):
        rows = [
            {"guid": direction, "timestamp": "2026-11-12T07:01:00Z",
             "direction": direction, "body": "Practice starts at six."}
            for direction in ("Sent", "Received")
        ]
        app = Flask(__name__)

        def rest(path):
            self.assertTrue(path.startswith("messages?"))
            self.assertNotIn("direction", parse_qs(urlsplit(path).query))
            return rows

        def answer(*args):
            content = json.dumps({"insights": [
                {"text": "Practice starts at six.", "source_ids": ["M1", "M2"]},
            ]})
            return {"choices": [{"message": {"content": content}}]}

        def embed(_):
            self.fail("Daily recaps should not request embeddings")

        register_answer(app, lambda: True, rest, answer, embed,
                        lambda stage, exc: (jsonify(error=stage), 503))
        for question in (
            "Give me a summary of my messages today",
            "Give me a summary of my messages from yesterday",
            "Give me a summary of my messages from November 12, 2026",
        ):
            with self.subTest(question=question):
                with patch.dict("os.environ", {"OPENAI_API_KEY": "synthetic"}):
                    response = app.test_client().post("/api/assistant/answer", json={
                        "question": question,
                        "timezone": "America/Denver", "consent": True,
                    })
                result = response.get_json()
                self.assertEqual(response.status_code, 200, result)
                self.assertEqual(result["retrieval_mode"], "daily_summary")
                self.assertIn("Reviewed sent and received messages", result["scope_notice"])
                self.assertEqual({source["guid"] for source in result["sources"]},
                                 {"Sent", "Received"})

    def test_random_message_uses_synced_data_and_returns_one_source(self):
        row = {"guid": "picked", "timestamp": "2026-11-12T20:00:00Z",
               "direction": "Received", "conversation": "Test chat", "body": "Hello"}
        for rows in ([], [row]):
            with self.subTest(rows=len(rows)):
                app = Flask(__name__)
                queries = []

                def rest(path):
                    self.assertTrue(path.startswith("messages?"))
                    filters = parse_qs(urlsplit(path).query)
                    queries.append(filters)
                    if "guid" in filters:
                        self.assertEqual(filters["guid"], ["eq.picked"])
                    else:
                        self.assertEqual(filters["timestamp"], [
                            "gte.2026-11-12T07:00:00+00:00",
                            "lt.2026-11-13T07:00:00+00:00",
                        ])
                    return rows

                def no_ai(*args):
                    self.fail("Random message lookups should not call OpenAI")

                register_answer(app, lambda: True, rest, no_ai, no_ai,
                                lambda stage, exc: (jsonify(error=stage), 503))
                with patch("server.retrieval.daily_summary.bounds",
                           return_value=("2026-11-12T07:00:00+00:00",
                                         "2026-11-13T07:00:00+00:00",
                                         "November 12, 2026")) as day_bounds:
                    response = app.test_client().post("/api/assistant/answer", json={
                        "question": "send me a random text from today",
                        "timezone": "America/Denver", "consent": True,
                    })
                day_bounds.assert_called_once_with("today", ZoneInfo("America/Denver"))
                result = response.get_json()
                self.assertEqual(response.status_code, 200, result)
                self.assertEqual(result["retrieval_mode"], "random_message")
                self.assertEqual(len(queries), 2 if rows else 1)
                if rows:
                    self.assertEqual(result["sources"][0]["body"], "Hello")
                    self.assertEqual(result["sources"][0]["guid"], "picked")
                else:
                    self.assertEqual(result["sources"], [])
                    self.assertIn("No messages were found in your synced data", result["answer"])
