"""Offline unit tests for answer grounding. No API keys, network, or real messages."""
import json
import unittest
from flask import Flask, jsonify
from server.ai.evidence import build_evidence, validate_answer
from server.ai.ai_answers import register_answer

HIT = {
    "guid": "guid-A", "timestamp": "2026-11-05T19:00:00+00:00",
    "direction": "Received", "sender": "5551234", "contact_name": "Alex",
    "conversation": "Alex", "body": "Let's meet at the library at 5.",
    "similarity": 0.72
}
NEAR = {
    "anchor_guid": "guid-A", "guid": "guid-B",
    "timestamp": "2026-11-05T19:01:00+00:00",
    "direction": "Sent", "sender": "", "contact_name": "Alex",
    "conversation": "Alex", "body": "Sounds good!"
}

class AnswerTests(unittest.TestCase):
    def test_context_is_deduplicated(self):
        from zoneinfo import ZoneInfo
        evidence = build_evidence([HIT, HIT],
            [dict(HIT, anchor_guid="guid-A"), NEAR, NEAR], ZoneInfo("UTC"))
        self.assertEqual([x["guid"] for x in evidence], ["guid-A","guid-B"])
        self.assertEqual([x["ref"] for x in evidence], ["M1","M2"])

    def test_invalid_citations_are_not_shown(self):
        from zoneinfo import ZoneInfo
        evidence = build_evidence([HIT], [], ZoneInfo("UTC"))
        a, sources, insuff = validate_answer({
            "answer": "We met [M1] and [M999].", "cited_ids": ["M1","M999"],
            "insufficient_evidence": False
        }, evidence)
        self.assertIn("[M1]", a)
        self.assertNotIn("[M999]", a)
        self.assertEqual([r["guid"] for r in sources], ["guid-A"])
        self.assertFalse(insuff)

    def test_answer_requires_own_user_token_and_consent(self):
        app = Flask(__name__)
        def unexpected(*args, **kwargs): raise AssertionError("External call not expected")
        register_answer(app, lambda:False, unexpected, unexpected, unexpected, unexpected)
        client=app.test_client()
        self.assertEqual(client.post("/api/assistant/answer",json={"question":"What happened?","consent":True}).status_code,401)
        app2=Flask("with-owner")
        register_answer(app2, lambda:True, unexpected, unexpected, unexpected, unexpected)
        self.assertEqual(app2.test_client().post("/api/assistant/answer",json={"question":"What happened?"}).status_code,400)

    def test_search_and_context_fallbacks_work_without_exposing_data(self):
        app = Flask("fallback")
        def rest(path, method="GET", data=None):
            if path == "rpc/mm_contact_directory":
                return {"identity_count":1,"ambiguous_threads":0,
                        "contacts":[{"key":"phone:15551234000",
                         "address":"phone:15551234000",
                         "names":[["Alex"]],"labels":[["Alex"]],
                         "latest":"2026-11-05T19:00:00Z"}]}
            if path == "rpc/mm_semantic_status":
                return {"indexed": 500, "total_messages": 46000}
            if path in ("rpc/mm_answer_search", "rpc/mm_answer_context", "rpc/mm_hybrid_answer_search"):
                raise ValueError("Upstream request failed: 500")
            if path == "rpc/mm_semantic_search":
                return [HIT]
            raise AssertionError(path)
        def api_request(url, method, body, headers):
            return {"choices": [{"message": {"content": json.dumps({
                "answer": "The library at five [M1].",
                "cited_ids": ["M1"], "insufficient_evidence": False
            })}}]}
        register_answer(app, lambda: True, rest, api_request, lambda q: (["[0.1]"], 1),
                        lambda stage, err: (jsonify(error="mock " + stage), 503))
        import os
        old = os.environ.get("OPENAI_API_KEY")
        os.environ["OPENAI_API_KEY"] = "fake-key"
        try:
            r = app.test_client().post("/api/assistant/answer",
               json={"question": "Where?", "consent": True, "timezone": "UTC"})
            self.assertEqual(r.status_code, 200, r.get_json())
            obj = r.get_json()
            self.assertTrue(obj["retrieval_fallback"])
            self.assertTrue(obj["context_warning"])
            self.assertEqual(obj["sources"][0]["guid"], "guid-A")
            # A contact filter must never be bypassed by a fallback.
            r2 = app.test_client().post("/api/assistant/answer",
               json={"question": "Where?", "contact": "Alex",
                     "consent": True, "timezone": "UTC"})
            self.assertEqual(r2.status_code, 503)
        finally:
            if old is None: os.environ.pop("OPENAI_API_KEY", None)
            else: os.environ["OPENAI_API_KEY"] = old

    def test_date_scoped_search_never_falls_back_to_old_history(self):
        import os
        from unittest.mock import patch
        date_scope = {
            "label": "this weekend", "event_start": "2026-11-07",
            "event_end": "2026-11-08", "recent_window_start": "2026-10-16",
            "query_from": "2026-10-16T06:00:00+00:00",
            "query_to": "2026-11-06T16:00:00+00:00",
            "today": "2026-11-06", "timezone": "America/Denver",
            "planning_question": True
        }
        calls = []
        def rest(path, method="GET", data=None):
            calls.append(path)
            if path == "rpc/mm_semantic_status":
                return {"indexed": 1200, "total_messages": 46000}
            if path == "rpc/mm_hybrid_answer_search":
                self.assertEqual(data["sent_after"], date_scope["query_from"])
                self.assertEqual(data["sent_before"], date_scope["query_to"])
                return []
            raise AssertionError("Unbounded fallback must never be used: " + path)
        app = Flask("date-test")
        def unexpected(*args, **kwargs):
            raise AssertionError("No AI chat call without evidence")
        register_answer(app, lambda: True, rest, unexpected,
                        lambda q: (["[0.1]"], 1), unexpected)
        with (patch.dict(os.environ, {"OPENAI_API_KEY": "fake"}),
              patch("server.ai.legacy_answers.resolve_followup_date", return_value=(date_scope, False))):
            r = app.test_client().post("/api/assistant/answer", json={
                "consent": True, "question": "Do I have plans this weekend?",
                "timezone": "America/Denver"
            })
        self.assertEqual(r.status_code, 200, r.get_json())
        self.assertTrue(r.get_json()["insufficient_evidence"])
        self.assertEqual(r.get_json()["date_scope"]["event_start"], "2026-11-07")
        self.assertNotIn("rpc/mm_answer_search", calls)
        self.assertNotIn("rpc/mm_semantic_search", calls)

    def test_date_scoped_rpc_failure_is_not_ignored(self):
        import os
        from unittest.mock import patch
        app = Flask("dated-sql-error")
        def rest(path, method="GET", data=None):
            if path == "rpc/mm_semantic_status":
                return {"indexed": 200, "total_messages": 500}
            if path in ("rpc/mm_hybrid_answer_search","rpc/mm_answer_search_dated"):
                raise ValueError("Upstream request failed: 404")
            raise AssertionError("Unexpected fallback: " + path)
        register_answer(app, lambda: True, rest,
                        lambda *args: None,
                        lambda q: (["[0.1]"], 1),
                        lambda stage, error: (jsonify(stage=stage), 503))
        with patch.dict(os.environ, {"OPENAI_API_KEY": "fake"}):
            r = app.test_client().post("/api/assistant/answer", json={
                "consent": True, "question": "Do I have plans this weekend?"
            })
        self.assertEqual(r.status_code, 503, r.get_json())
        self.assertEqual(r.get_json()["stage"], "supabase_dated_search")

    def test_grounded_answer_and_actual_source(self):
        app=Flask("mock")
        def rest(path, method="GET", data=None):
            if path=="rpc/mm_semantic_status":return {"indexed":1200,"total_messages":46000}
            if path=="rpc/mm_hybrid_answer_search":return [HIT]
            if path=="rpc/mm_answer_context":return [dict(HIT,anchor_guid="guid-A"),NEAR]
            raise AssertionError(path)
        def api_request(url, method, body, headers):
            self.assertIn("EVIDENCE DATA",body["messages"][-1]["content"])
            return {"choices":[{"message":{"content":json.dumps({
                "answer":"They mentioned the library at 5 [M1].",
                "cited_ids":["M1"],"insufficient_evidence":False
            })}}]}
        register_answer(app, lambda:True, rest, api_request, lambda q:(["[0.1]"],1),
                        lambda stage,err:(jsonify(error="mock failure",stage=stage),503))
        import os
        prev=os.environ.get("OPENAI_API_KEY")
        os.environ["OPENAI_API_KEY"]="fake-for-offline-test"
        try:
            r=app.test_client().post("/api/assistant/answer",
                json={"consent":True,"question":"Where did we agree to meet?","timezone":"UTC"})
        finally:
            if prev is None:os.environ.pop("OPENAI_API_KEY",None)
            else:os.environ["OPENAI_API_KEY"]=prev
        self.assertEqual(r.status_code,200,r.get_json())
        obj=r.get_json()
        self.assertIn("[M1]",obj["answer"])
        self.assertEqual(obj["sources"][0]["guid"],"guid-A")
        self.assertEqual(obj["context_count"],2)

if __name__=="__main__":
    unittest.main()
