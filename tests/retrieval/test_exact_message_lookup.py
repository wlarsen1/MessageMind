import json
import unittest
from urllib.parse import parse_qs, urlsplit
from unittest.mock import patch
from zoneinfo import ZoneInfo

from flask import Flask, jsonify

from server.ai.ai_answers import register_answer
from server.retrieval.exact_message_lookup import (
    dated_messages_answer, group_endpoint_answer, parse_exact_lookup,
)
from server.planning.retrieval_planner import RetrievalPlan, parse_plan


class ExactLookupTests(unittest.TestCase):
    def row(self, guid="first", **overrides):
        return dict(guid=guid, timestamp="2025-08-15T06:01:00Z",
                    direction="Received", conversation="Bird Mansion",
                    body="Original message", **overrides)

    def client(self, rest, request_json=None):
        app = Flask(__name__)
        def fail(*args):
            self.fail("Exact lookups must bypass semantic search and answer generation")
        register_answer(app, lambda: True, rest, request_json or fail, fail,
                        lambda stage, exc: (jsonify(error=stage), 503))
        return app.test_client()

    def test_date_request_both_years_through_http(self):
        for year in (2025, 2026):
            paths = []
            def rest(path):
                params = parse_qs(urlsplit(path).query)
                paths.append(params)
                if "guid" in params:
                    return [self.row()]
                self.assertEqual(params["timestamp"], [
                    f"gte.{year}-08-15T06:00:00+00:00",
                    f"lt.{year}-08-16T06:00:00+00:00",
                ])
                return [self.row(), dict(self.row("sent"), direction="Sent")]
            response = self.client(rest).post("/api/assistant/answer", json={
                "question": f"What messages did I get on August 15, {year}?",
                "timezone": "America/Denver", "consent": True,
            })
            self.assertEqual(response.status_code, 200, response.json)
            self.assertEqual(response.json["matched_count"], 1)
            self.assertEqual(response.json["sources"][0]["guid"], "first")
            self.assertIn(str(year), response.json["answer"])
            self.assertEqual(response.json["insights"][1]["source_ids"], ["M1"])

    def test_dates_paginate_and_label_partial_display(self):
        def rest(path):
            p = parse_qs(urlsplit(path).query)
            if "guid" in p:
                return [self.row(p["guid"][0][3:])]
            if p["offset"] == ["0"]:
                return [self.row(str(i)) for i in range(500)]
            self.assertEqual(p["offset"], ["500"])
            return [self.row("last")]
        result = dated_messages_answer(rest, RetrievalPlan("day_received", "", "today"),
                                       ZoneInfo("America/Denver"))
        self.assertEqual(result["matched_count"], 501)
        self.assertEqual(len(result["sources"]), 5)
        self.assertIn("first 5", result["answer"])

    def test_invalid_date_empty_day_and_filter_conflict(self):
        plan = parse_exact_lookup("What messages did I get on February 30, 2025?")
        with self.assertRaises(ValueError):
            dated_messages_answer(lambda _: self.fail("Invalid date queried"), plan, ZoneInfo("UTC"))
        result = dated_messages_answer(lambda _: [], RetrievalPlan("day_all", "", "today"), ZoneInfo("UTC"))
        self.assertIn("synced data", result["answer"])
        response = self.client(lambda _: self.fail("Filter ignored")).post("/api/assistant/answer", json={
            "question": "What messages did I get today?", "contact": "Mom", "consent": True,
        })
        self.assertEqual(response.status_code, 400)

    def test_bird_mansion_uses_thread_id_and_timestamp_order(self):
        def rest(path):
            p = parse_qs(urlsplit(path).query)
            if p["select"] == ["guid,chat_guid,conversation"]:
                self.assertEqual(p["conversation"], ["ilike.Bird Mansion"])
                return [dict(guid="anchor", chat_guid="thread-one")]
            self.assertEqual(p["chat_guid"], ["eq.thread-one"])
            self.assertEqual(p["order"], ["timestamp.asc,guid.asc"])
            return [self.row()]
        result = self.client(rest).post("/api/assistant/answer", json={
            "question": "What is the first message from the group chat Bird Mansion?",
            "timezone": "America/Denver", "consent": True,
        })
        self.assertEqual(result.status_code, 200, result.json)
        self.assertIn("earliest synced message", result.json["answer"])
        self.assertEqual(result.json["insights"][0]["source_ids"], ["M1"])
        self.assertEqual(result.json["sources"][0]["guid"], "first")

    def test_duplicate_names_do_not_choose_a_thread(self):
        result = group_endpoint_answer(
            lambda _: [dict(chat_guid="one"), dict(chat_guid="two")],
            RetrievalPlan("group_first", "Bird Mansion"), ZoneInfo("UTC"),
        )
        self.assertEqual(result["sources"], [])
        self.assertEqual(result["matching_threads"], 2)

    def test_legacy_group_has_explicit_identity_limitation(self):
        calls = []
        def rest(path):
            calls.append(path)
            if len(calls) == 1:
                return [dict(chat_guid=None)]
            p = parse_qs(urlsplit(path).query)
            self.assertEqual(p["conversation"], ["ilike.Bird Mansion"])
            self.assertEqual(p["order"], ["timestamp.desc,guid.desc"])
            return [self.row()]
        result = group_endpoint_answer(rest, RetrievalPlan("group_last", "Bird Mansion"), ZoneInfo("UTC"))
        self.assertTrue(result["insufficient_evidence"])
        self.assertIn("lack stable chat IDs", result["answer"])

    def test_group_identity_scan_reads_later_pages(self):
        def rest(path):
            p = parse_qs(urlsplit(path).query)
            if p["offset"] == ["0"]:
                return [dict(chat_guid="one")] * 500
            return [dict(chat_guid="two")]
        result = group_endpoint_answer(rest, RetrievalPlan("group_first", "Bird Mansion"), ZoneInfo("UTC"))
        self.assertEqual(result["matching_threads"], 2)

    def test_model_plan_validates_user_supplied_group_and_date(self):
        for plan, question in [
            (RetrievalPlan("day_received", "", "on August 15, 2025"), "Which texts reached me on August 15, 2025?"),
            (RetrievalPlan("group_first", "Bird Mansion"), "Find the beginning of Bird Mansion"),
        ]:
            content = json.dumps(dict(scope=plan.scope, person=plan.person, topic=plan.topic))
            self.assertEqual(parse_plan(content, question), plan)
            with self.assertRaises(ValueError):
                parse_plan(content, "A different question")

    def test_model_can_request_exact_operation_for_other_wording(self):
        def planner(*args):
            return {"choices": [{"message": {"content": json.dumps(dict(
                scope="group_first", person="Bird Mansion", topic="",
            ))}}]}
        def rest(path):
            if "offset" in path:
                return [dict(chat_guid="thread")]
            return [self.row()]
        with patch.dict("os.environ", {"MM_AI_RETRIEVAL_PLANNER": "1", "OPENAI_API_KEY": "synthetic"}):
            response = self.client(rest, planner).post("/api/assistant/answer", json={
                "question": "Show the beginning of Bird Mansion",
                "consent": True, "timezone": "America/Denver",
            })
        self.assertEqual(response.status_code, 200, response.json)
        self.assertEqual(response.json["retrieval_mode"], "exact_messages")


if __name__ == "__main__":
    unittest.main()
