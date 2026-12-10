"""Synthetic regression tests for exact newest message lookups; no user data or API calls."""
import unittest
from flask import Flask
from server.retrieval.chronological_router import route, explicit_recipient
from server.ai.ai_answers import register_answer

SENT={
    "guid":"newest-sent", "timestamp":"2026-11-08T05:00:00Z",
    "direction":"Sent", "sender":"Me", "contact_name":"Camden",
    "conversation":"Camden", "body":"Synthetic sent text", "chat_kind":"direct"
}
GROUP={
    "guid":"newest-group", "timestamp":"2026-11-08T06:00:00Z",
    "direction":"Received", "sender":"+15551112222", "contact_name":"Other",
    "conversation":"Group: Friends", "body":"Synthetic group text", "chat_kind":"group"
}

class RecentMessageTests(unittest.TestCase):
    def setUp(self):
        # These tests isolate the legacy route behavior; alias integration is
        # exercised separately in test_contact_resolution_integration.py.
        from unittest.mock import patch
        resolver=patch("server.ai.legacy_answers.resolve",return_value=(None,[]))
        resolver.start()
        self.addCleanup(resolver.stop)

    def test_natural_language_routing(self):
        samples={
            "What is my most recent message?":"latest_any",
            "What's the latest text?":"latest_any",
            "What's the last message I sent?":"latest_sent",
            "What was my last outgoing message?":"latest_sent",
            "What is the latest message I have sent?":"latest_sent",
            "What is the latest message I’ve sent?":"latest_sent",
            "What was the last message I received?":"latest_global_received",
            "What is my most recent personal message?":"latest_direct_any",
            "What is my last one-on-one text?":"latest_direct_any",
            "What was the last private message I received?":"latest_global_direct_received",
            "What is my most recent message to Camden?":"latest_sent",
            "What was the last personal text I sent to Camden?":"latest_direct_sent",
            "What was my last message with Camden?":"latest_direct_any",
            "What was my last message from Camden?":"latest_received",
            "What was my last message I received from her?":"latest_received",
        }
        for question, expected in samples.items():
            with self.subTest(question=question):
                self.assertEqual(route(question),expected)
        self.assertEqual(explicit_recipient("What is my most recent message to Camden?"),"Camden")
        self.assertEqual(explicit_recipient("What was the last text I sent Adrian?"),"Adrian")
        self.assertIsNone(route("What did Camden say about dinner?"))

    def _client(self,rest):
        app=Flask("newest-questions-"+str(id(rest)))
        def no_openai(*args,**kwargs):
            raise AssertionError("Newest lookup must never call OpenAI")
        register_answer(app,lambda:True,rest,no_openai,no_openai,no_openai)
        return app.test_client()

    def test_overall_newest_includes_groups(self):
        seen=[]
        def rest(path,method="GET",data=None):
            seen.append(path)
            if path.startswith("messages?"):
                self.assertIn("order=timestamp.desc%2Cguid.desc",path)
                self.assertNotIn("chat_kind=eq.direct",path)
                self.assertNotIn("direction=eq.",path)
                return [GROUP]
            if path=="rpc/mm_semantic_status":
                return {"indexed":10,"total_messages":10}
            raise AssertionError(path)
        r=self._client(rest).post("/api/assistant/answer",json={
            "question":"What is my most recent message?","consent":True})
        self.assertEqual(r.status_code,200,r.get_json())
        data=r.get_json()
        self.assertEqual(data["sources"][0]["guid"],"newest-group")
        self.assertIn("Synthetic group text",data["answer"])
        self.assertNotIn("unsupported",data["answer"].lower())
        self.assertIn("messages?",seen[0])

    def test_recent_sent_is_sorted_and_filtered(self):
        def rest(path,method="GET",data=None):
            if path.startswith("messages?"):
                self.assertIn("direction=eq.Sent",path)
                return [SENT]
            if path=="rpc/mm_semantic_status":
                return {"indexed":1,"total_messages":1}
            raise AssertionError(path)
        r=self._client(rest).post("/api/assistant/answer",json={
            "question":"What's the last message I sent?","consent":True})
        self.assertEqual(r.status_code,200,r.get_json())
        self.assertEqual(r.get_json()["sources"][0]["guid"],"newest-sent")

    def test_personal_newest_uses_verified_direct_only(self):
        def rest(path,method="GET",data=None):
            if path.startswith("messages?"):
                self.assertIn("chat_kind=eq.direct",path)
                return [SENT]
            if path=="rpc/mm_semantic_status":
                return {"indexed":1,"total_messages":1}
            raise AssertionError(path)
        r=self._client(rest).post("/api/assistant/answer",json={
            "question":"What is my most recent personal message?","consent":True})
        self.assertEqual(r.status_code,200,r.get_json())
        self.assertEqual(r.get_json()["sources"][0]["guid"],"newest-sent")

    def test_named_outgoing_queries_verified_contact_rpc(self):
        row={**SENT,"identity_key":"verified-direct:phone:15553334444"}
        def rest(path,method="GET",data=None):
            if path=="rpc/mm_latest_direct_candidates":
                self.assertEqual(data["p_contact"],"Camden")
                self.assertEqual(data["p_direction"],"Sent")
                return [row]
            if path=="rpc/mm_semantic_status":
                return {"indexed":100,"total_messages":100}
            raise AssertionError(path)
        r=self._client(rest).post("/api/assistant/answer",json={
            "question":"What is my most recent message to Camden?","consent":True})
        self.assertEqual(r.status_code,200,r.get_json())
        self.assertEqual(r.get_json()["sources"][0]["guid"],"newest-sent")

    def test_named_outgoing_rejects_unverified_group(self):
        row={**GROUP,"identity_key":"group:friends"}
        def rest(path,method="GET",data=None):
            if path=="rpc/mm_latest_direct_candidates":return [row]
            if path=="rpc/mm_semantic_status":return {"indexed":1,"total_messages":1}
            raise AssertionError(path)
        r=self._client(rest).post("/api/assistant/answer",json={
            "question":"What is my most recent message to Camden?","consent":True})
        self.assertEqual(r.status_code,200,r.get_json())
        self.assertTrue(r.get_json()["insufficient_evidence"])
        self.assertEqual(r.get_json()["sources"],[])

    def test_duplicate_names_require_user_selection(self):
        a={**SENT,"identity_key":"verified-direct:phone:15553334444"}
        b={**SENT,"guid":"another-camden","identity_key":"verified-direct:phone:15556667777"}
        def rest(path,method="GET",data=None):
            if path=="rpc/mm_latest_direct_candidates":return [a,b]
            if path=="rpc/mm_semantic_status":return {"indexed":2,"total_messages":2}
            raise AssertionError(path)
        client=self._client(rest)
        payload={"question":"What is my most recent message to Camden?","consent":True}
        ambiguous=client.post("/api/assistant/answer",json=payload)
        self.assertTrue(ambiguous.get_json()["insufficient_evidence"])
        self.assertEqual(len(ambiguous.get_json()["contact_choices"]),2)
        selected=client.post("/api/assistant/answer",json={
            **payload,"selected_sender_guid":"another-camden"})
        self.assertEqual(selected.get_json()["sources"][0]["guid"],"another-camden")
        forged=client.post("/api/assistant/answer",json={
            **payload,"selected_sender_guid":"not-a-current-candidate"})
        self.assertTrue(forged.get_json()["insufficient_evidence"])
        self.assertEqual(forged.get_json()["sources"],[])

if __name__=="__main__":
    unittest.main()
