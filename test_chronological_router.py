"""Offline tests for exact latest-received-message routing.
Uses synthetic messages. Never calls a live database or AI provider.
"""
import unittest
from flask import Flask
from chronological_router import route, explicit_name, last_verified_sender_source
from ai_answers import register_answer

OLD = {
    "guid":"may-old","timestamp":"2025-05-31T22:11:00+00:00",
    "direction":"Received","sender":"+15550001001","contact_name":"Adrian",
    "conversation":"Adrian","body":"Work was decent",
    "identity_key":"+15550001001"
}
NEW = {
    "guid":"june-new","timestamp":"2025-06-19T19:27:00+00:00",
    "direction":"Received","sender":"+15550001001","contact_name":"Adrian",
    "conversation":"Adrian","body":"See you later",
    "identity_key":"+15550001001"
}

class ChronologicalTests(unittest.TestCase):
    def test_detects_latest_received_and_pronouns(self):
        self.assertEqual(route("What was the last message I received from her?"),
                         "latest_received")
        self.assertEqual(route("What's the most recent text from Adrian?"),
                         "latest_received")
        self.assertEqual(route("What was the last message Adrian sent me?"),
                         "latest_received")
        self.assertEqual(route("What's the last text I sent Adrian?"),
                         "unsupported_latest")
        self.assertIsNone(route("What did we say about dinner?"))

    def test_explicit_contact_parsing(self):
        self.assertEqual(explicit_name("What was the last message I received from Adrian?"),"Adrian")
        self.assertEqual(explicit_name("What was the last message I received from her?"),None)
        # Regression: user copied/typewrapped their entire question in quotes.
        self.assertEqual(explicit_name('"What was the last message I received from Adrian?"'),"Adrian")
        self.assertEqual(explicit_name('“What was the last message I received from Adrian?”'),"Adrian")
        self.assertEqual(explicit_name("'What was the last message I received from Adrian?'"),"Adrian")
        self.assertEqual(explicit_name("What's the last message John Doe sent me?"),"John Doe")

    def test_followup_source_verified_not_ai_answer_text(self):
        calls=[]
        def rest(path,method,data):
            calls.append(path)
            self.assertEqual(path,"rpc/mm_answer_context")
            self.assertEqual(data["p_radius"],0)
            return [dict(NEW,anchor_guid="june-new")]
        history=[{"source_guids":["june-new"],
                  "question":"What did Adrian say?","answer":"It was May [M1]."}]
        guid,warning=last_verified_sender_source(history,rest)
        self.assertEqual(guid,"june-new")
        self.assertIsNone(warning)
        self.assertEqual(calls,["rpc/mm_answer_context"])

    def test_mixed_senders_are_not_assumed_same_person(self):
        def rest(path,method,data):
            return [dict(OLD,anchor_guid="may-old"),
                    dict(NEW,guid="another",sender="+15550001002",anchor_guid="another")]
        history=[{"source_guids":["may-old","another"]}]
        guid,warning=last_verified_sender_source(history,rest)
        self.assertIsNone(guid)
        self.assertIn("different senders",warning)

    def test_chat_endpoint_uses_real_june19_newest_without_openai(self):
        app=Flask("chronological-test")
        calls=[]
        def rest(path,method="GET",data=None):
            calls.append(path)
            if path=="rpc/mm_last_received_candidates":
                self.assertEqual(data["p_contact"],"Adrian")
                return [NEW]
            if path=="rpc/mm_semantic_status":
                return {"indexed":45595,"total_messages":45595}
            raise AssertionError("No embeddings or AI calls are allowed here: "+path)
        def forbidden(*args,**kwargs):
            raise AssertionError("Chronological results must not invoke OpenAI")
        register_answer(app,lambda:True,rest,forbidden,forbidden,forbidden)
        response=app.test_client().post("/api/assistant/answer",json={
            "question":'"What was the last message I received from Adrian?"',
            "contact":"","consent":True,"timezone":"America/Denver"
        })
        self.assertEqual(response.status_code,200,response.get_json())
        result=response.get_json()
        self.assertEqual(result["retrieval_mode"],"chronological")
        self.assertIn("Jun 19, 2025",result["answer"])
        self.assertNotIn("May 31",result["answer"])
        self.assertEqual(result["sources"][0]["guid"],"june-new")
        self.assertIn("[M1]",result["answer"])
        self.assertNotIn("rpc/mm_hybrid_answer_search",calls)

    def test_pronoun_followup_looks_up_anchor_before_database_ordering(self):
        app=Flask("pronoun-test")
        def rest(path,method="GET",data=None):
            if path=="rpc/mm_answer_context":
                return [dict(OLD,anchor_guid="may-old")]
            if path=="rpc/mm_last_received_candidates":
                self.assertIsNone(data["p_contact"])
                self.assertEqual(data["p_reference_guid"],"may-old")
                return [NEW]  # Newer match than the previous source.
            if path=="rpc/mm_semantic_status":
                return {"indexed":0,"total_messages":45595}
            raise AssertionError("Unexpected call "+path)
        def forbidden(*args,**kwargs):
            raise AssertionError("No AI requests")
        register_answer(app,lambda:True,rest,forbidden,forbidden,forbidden)
        response=app.test_client().post("/api/assistant/answer",json={
            "question":"What was the last message I received from her?",
            "consent":True,"history":[{
                "question":"What did Adrian say?","answer":"A May message [M5]",
                "source_guids":["may-old"]
            }]
        })
        self.assertEqual(response.status_code,200,response.get_json())
        self.assertEqual(response.get_json()["sources"][0]["guid"],"june-new")

    def test_selected_sender_only_from_verified_choices(self):
        app=Flask("contact-selection")
        def rest(path,method="GET",data=None):
            if path=="rpc/mm_last_received_candidates":
                return [NEW,dict(NEW,guid="other",sender="+15550009999",
                                 identity_key="+15550009999")]
            if path=="rpc/mm_last_received_by_candidate":
                self.assertEqual(data["p_candidate_guid"],"june-new")
                return [NEW]
            if path=="rpc/mm_semantic_status":
                return {"indexed":5,"total_messages":5}
            raise AssertionError(path)
        def forbidden(*args,**kwargs):
            raise AssertionError("Selection must not call OpenAI")
        register_answer(app,lambda:True,rest,forbidden,forbidden,forbidden)
        client=app.test_client()
        payload={"question":"What was the last message from Adrian?",
                 "consent":True,"selected_sender_guid":"june-new"}
        yes=client.post("/api/assistant/answer",json=payload)
        self.assertEqual(yes.status_code,200,yes.get_json())
        self.assertEqual(yes.get_json()["sources"][0]["guid"],"june-new")
        no=client.post("/api/assistant/answer",json=dict(payload,selected_sender_guid="wrong-guid"))
        self.assertEqual(no.status_code,200,no.get_json())
        self.assertTrue(no.get_json()["insufficient_evidence"])
        self.assertEqual(no.get_json()["sources"],[])

    def test_no_contact_is_clarification_not_guess(self):
        app=Flask("need-contact")
        def rest(path,method,data):
            self.assertEqual(path,"rpc/mm_semantic_status")
            return {"indexed":2,"total_messages":5}
        def forbidden(*args,**kwargs):
            raise AssertionError("AI called")
        register_answer(app,lambda:True,rest,forbidden,forbidden,forbidden)
        r=app.test_client().post("/api/assistant/answer",json={
            "question":"What was the last message I received from her?", "consent":True
        })
        self.assertEqual(r.status_code,200,r.get_json())
        self.assertTrue(r.get_json()["insufficient_evidence"])
        self.assertEqual(r.get_json()["sources"],[])
        self.assertIn("person\'s name",r.get_json()["answer"])

    def test_ambiguous_contact_is_clarification_not_random_match(self):
        app=Flask("two-adrians")
        def rest(path,method,data):
            if path=="rpc/mm_semantic_status":
                return {"indexed":2,"total_messages":5}
            return [NEW,dict(NEW,guid="different",sender="+15550009999",
                             identity_key="+15550009999")]
        def forbidden(*args,**kwargs):
            raise AssertionError("AI called")
        register_answer(app,lambda:True,rest,forbidden,forbidden,forbidden)
        r=app.test_client().post("/api/assistant/answer",json={
            "question":"What was the last message from Adrian?", "consent":True
        })
        self.assertEqual(r.status_code,200,r.get_json())
        self.assertTrue(r.get_json()["insufficient_evidence"])
        self.assertEqual(r.get_json()["sources"],[])
        self.assertIn("several matching sender",r.get_json()["answer"])
        self.assertEqual(len(r.get_json()["contact_choices"]),2)

if __name__=="__main__":
    unittest.main()
