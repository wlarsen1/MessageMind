"""Offline follow-up regression tests. No private data or network calls."""
import unittest
from unittest.mock import patch
from zoneinfo import ZoneInfo
from flask import Flask, jsonify
from server.planning.followup_context import validated_history, resolve_followup_date, reused_guids, contextual_query
from server.ai.ai_answers import register_answer

SAMPLE = {
    "guid": "guid-A", "timestamp": "2026-11-05T19:00:00+00:00",
    "direction": "Received", "sender": "5551234",
    "contact_name": "Alex", "conversation": "Alex",
    "body": "Let's meet at the library at 5."
}

class FollowupTests(unittest.TestCase):
    def test_short_bounded_history(self):
        turns = validated_history([{
            "question": "Where did we decide to meet?",
            "answer": "At the library [M1].",
            "source_guids": ["guid-A", "guid-A"]
        }])
        self.assertEqual(reused_guids(turns), ["guid-A"])
        self.assertIn("Where did we decide", contextual_query("What time?", turns))
        self.assertNotIn("At the library", contextual_query("What time?", turns))

    def test_rejects_history_that_is_too_large_or_invalid(self):
        row = {"question": "Where was the place?", "answer": "", "source_guids": []}
        for history in (
            [row] * 4,
            [{"question":"Where?", "answer":"X", "source_guids":["bad\nGUID"]}],
            [{"question":"Where?", "answer":"X", "source_guids":["a"] * 7}],
        ):
            with self.assertRaises(ValueError):
                validated_history(history)

    def test_inherit_date_until_explicit_override(self):
        turns = validated_history([{
            "question": "Do I have plans this weekend?",
            "answer": "Nothing confirmed.", "source_guids": []
        }])
        scope, inherited = resolve_followup_date("What time was that?", turns, ZoneInfo("America/Denver"))
        self.assertTrue(inherited)
        self.assertEqual(scope["label"], "this weekend")
        replaced, inherit2 = resolve_followup_date("What about next weekend?", turns, ZoneInfo("America/Denver"))
        self.assertFalse(inherit2)
        self.assertEqual(replaced["label"], "next weekend")

    def test_server_reloads_previous_citation_source_not_client_answer(self):
        import os, json
        calls = []
        def rest(path, method="GET", data=None):
            calls.append((path,data))
            if path == "rpc/mm_semantic_status":
                return {"indexed":1500,"total_messages":45587}
            if path == "rpc/mm_hybrid_answer_search":
                return []  # A vague follow-up does not match on its own.
            if path == "rpc/mm_answer_context":
                if data["p_radius"] == 0:
                    return [dict(SAMPLE,anchor_guid="guid-A")]
                return [dict(SAMPLE,anchor_guid="guid-A")]
            raise AssertionError(path)
        def ask_openai(url, method, body, headers):
            content = body["messages"][-1]["content"]
            self.assertIn("at the library", content.lower())
            self.assertIn("RECENT QUESTIONS",content)
            return {"choices":[{"message":{"content":json.dumps({
                "answer":"At five [M1].", "cited_ids":["M1"],
                "insufficient_evidence":False
            })}}]}
        app=Flask("followup")
        register_answer(app,lambda:True,rest,ask_openai,
                        lambda qs:(["[0.1]"],1),
                        lambda stage,error:(jsonify(stage=stage),503))
        with patch.dict(os.environ, {"OPENAI_API_KEY": "dummy"}):
            response=app.test_client().post("/api/assistant/answer",json={
                "question":"What time was that?",
                "consent":True,
                "history":[{
                    "question":"Where did we decide to meet?",
                    "answer":"I might be mistaken about the location.",
                    "source_guids":["guid-A"]
                }]
            })
        self.assertEqual(response.status_code,200,response.get_json())
        self.assertEqual(response.get_json()["sources"][0]["guid"],"guid-A")
        self.assertEqual(response.get_json()["reused_sources"],1)
        self.assertIn("rpc/mm_answer_context",[p for p,d in calls])

    def test_explicit_new_date_does_not_reuse_old_source(self):
        import os
        calls=[]
        def rest(path,method="GET",data=None):
            calls.append(path)
            if path == "rpc/mm_semantic_status":
                return {"indexed":200,"total_messages":45587}
            if path == "rpc/mm_hybrid_answer_search":
                self.assertIsNotNone(data["sent_after"])
                self.assertIsNotNone(data["sent_before"])
                return []
            raise AssertionError("Old source should not be looked up: "+path)
        app=Flask("date_switch")
        register_answer(app,lambda:True,rest,
                        lambda *args:None,
                        lambda qs:(["[0.1]"],1),
                        lambda stage,error:(jsonify(stage=stage),503))
        with patch.dict(os.environ,{"OPENAI_API_KEY":"dummy"}):
            result=app.test_client().post("/api/assistant/answer",json={
                "consent":True,
                "question":"What about next weekend?",
                "history":[{
                    "question":"Do I have plans this weekend?",
                    "answer":"Plans on this weekend [M1].",
                    "source_guids":["guid-A"]
                }]
            })
        self.assertEqual(result.status_code,200,result.get_json())
        self.assertTrue(result.get_json()["insufficient_evidence"])
        self.assertNotIn("rpc/mm_answer_context",calls)

if __name__=="__main__":
    unittest.main()
