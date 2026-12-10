"""Offline tests for exact latest-received-message routing.
Uses synthetic messages. Never calls a live database or AI provider.
"""
import unittest
from flask import Flask
from server.retrieval.chronological_router import (route, explicit_name, last_verified_sender_source,
                                  is_direct_row, canonical_sender, unique_contact_candidates)
from server.ai.ai_answers import register_answer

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
    def setUp(self):
        # These tests isolate the legacy route behavior; alias integration is
        # exercised separately in test_contact_resolution_integration.py.
        from unittest.mock import patch
        resolver=patch("server.ai.legacy_answers.resolve",return_value=(None,[]))
        resolver.start()
        self.addCleanup(resolver.stop)

    def test_detects_latest_received_and_pronouns(self):
        self.assertEqual(route("What was the last message I received from her?"),
                         "latest_received")
        self.assertEqual(route("What's the most recent text from Adrian?"),
                         "latest_received")
        self.assertEqual(route("What was the last message Adrian sent me?"),
                         "latest_received")
        self.assertEqual(route("What's the last text I sent Adrian?"),
                         "latest_sent")
        self.assertIsNone(route("What did we say about dinner?"))

    def test_last_direct_and_last_talked_route_chronologically(self):
        self.assertEqual(route("When was the last time I talked to Analee?"),
                         "latest_direct_activity")
        self.assertEqual(route("When was the last time I received a personal message from her?"),
                         "latest_direct_received")
        self.assertEqual(route("What was the most recent private text from Analee?"),
                         "latest_direct_received")
        # Content/aboutness questions should continue using regular AI retrieval.
        self.assertIsNone(route("What did Analee say about the last game?"))

    def test_group_labels_are_rejected_even_if_rpc_returns_them(self):
        self.assertFalse(is_direct_row({"conversation":"Group: Chad the Dad, Analee"}))
        self.assertFalse(is_direct_row({"conversation":"Group:Family"}))
        self.assertFalse(is_direct_row({"conversation":"Group Chat"}))
        self.assertFalse(is_direct_row({"conversation":"Dad, Mom, Analee"}))
        self.assertFalse(is_direct_row({"conversation":""}))
        self.assertTrue(is_direct_row({"conversation":"Analee","identity_key":"verified-direct:analee"}))
        self.assertFalse(is_direct_row({"conversation":"Spotify 🎧","identity_key":"spotify 🎧"}))

    def test_group_chat_newer_than_dm_never_wins_direct_lookup(self):
        from unittest.mock import Mock
        group={
            "guid":"oct-group","timestamp":"2025-10-07T18:34:00+00:00",
            "direction":"Received","sender":"+15550004444",
            "contact_name":"Analee","conversation":"Group: Chad the Dad, Analee",
            "body":"Ig*","identity_key":"verified-direct:group: chad the dad, analee"
        }
        direct={
            "guid":"aug-direct","timestamp":"2025-08-11T20:00:00+00:00",
            "direction":"Received","sender":"+15550004444",
            "contact_name":"Analee","conversation":"Analee",
            "body":"Hi in our private thread","identity_key":"verified-direct:analee"
        }
        app=Flask("direct-only")
        calls=[]
        def rest(path,method="GET",data=None):
            calls.append(path)
            if path=="rpc/mm_last_direct_candidates":
                self.assertEqual(data["p_contact"],"Analee")
                self.assertEqual(data["p_mode"],"received")
                return [group,direct]  # Even a broken RPC cannot leak a group.
            if path=="rpc/mm_semantic_status":
                return {"indexed":45659,"total_messages":45659}
            raise AssertionError("Unexpected semantic/AI call "+path)
        def forbidden(*args,**kwargs):
            raise AssertionError("Latest direct messages must not call AI")
        register_answer(app,lambda:True,rest,forbidden,forbidden,forbidden)
        response=app.test_client().post("/api/assistant/answer",json={
            "question":"When was the last time I received a personal message from Analee?",
            "consent":True
        })
        self.assertEqual(response.status_code,200,response.get_json())
        result=response.get_json()
        self.assertEqual(result["retrieval_mode"],"chronological")
        self.assertIn("Aug 11, 2025",result["answer"])
        self.assertNotIn("Oct 07",result["answer"])
        self.assertEqual([s["guid"] for s in result["sources"]],["aug-direct"])
        self.assertNotIn("rpc/mm_hybrid_answer_search",calls)

    def test_last_talked_checks_both_sent_and_received_instead_of_semantics(self):
        direct={
            "guid":"newest-sent","timestamp":"2025-11-03T20:00:00+00:00",
            "direction":"Sent","sender":"Me",
            "contact_name":"Analee","conversation":"Analee",
            "body":"Talk later","identity_key":"verified-direct:analee"
        }
        app=Flask("talked-direct")
        def rest(path,method="GET",data=None):
            if path=="rpc/mm_last_direct_candidates":
                self.assertEqual(data["p_mode"],"either")
                self.assertEqual(data["p_contact"],"Analee")
                return [direct]
            if path=="rpc/mm_semantic_status":
                return {"indexed":45659,"total_messages":45659}
            raise AssertionError("Semantic lookup should not determine a newest date: "+path)
        def forbidden(*args,**kwargs):
            raise AssertionError("No OpenAI calls for exact latest")
        register_answer(app,lambda:True,rest,forbidden,forbidden,forbidden)
        response=app.test_client().post("/api/assistant/answer",json={
            "question":"When was the last time I talked to Analee?",
            "consent":True
        })
        self.assertEqual(response.status_code,200,response.get_json())
        result=response.get_json()
        self.assertEqual(result["sources"][0]["guid"],"newest-sent")
        self.assertIn("you sent",result["answer"])
        self.assertIn("not establish when you last spoke",result["answer"])

    def test_pronoun_personal_followup_uses_prior_user_question_not_group_answer(self):
        direct={
            "guid":"new-private","timestamp":"2025-09-18T20:00:00+00:00",
            "direction":"Received","sender":"+15550004444",
            "contact_name":"Analee","conversation":"Analee",
            "body":"Private","identity_key":"verified-direct:analee"
        }
        app=Flask("direct-followup")
        def rest(path,method="GET",data=None):
            if path=="rpc/mm_last_direct_candidates":
                self.assertEqual(data["p_contact"],"Analee")
                self.assertIsNone(data["p_reference_guid"])
                return [direct]
            if path=="rpc/mm_semantic_status":
                return {"indexed":10,"total_messages":10}
            raise AssertionError(path)
        def forbidden(*args,**kwargs):raise AssertionError("No OpenAI")
        register_answer(app,lambda:True,rest,forbidden,forbidden,forbidden)
        response=app.test_client().post("/api/assistant/answer",json={
            "question":"When was the last time I received a personal message from her?",
            "consent":True,
            "history":[{"question":"When was the last time I talked to Analee?",
                        "answer":"Incorrect old group claim [M1]",
                        "source_guids":["old-group"]}]
        })
        self.assertEqual(response.status_code,200,response.get_json())
        self.assertEqual(response.get_json()["sources"][0]["guid"],"new-private")

    def test_phone_number_formatting_and_email_normalization(self):
        self.assertEqual(canonical_sender("+12087577337"),"phone:12087577337")
        self.assertEqual(canonical_sender("(208) 757-7337"),"phone:12087577337")
        self.assertEqual(canonical_sender("208-757-7337"),"phone:12087577337")
        self.assertEqual(canonical_sender("Person@Example.COM"),"email:person@example.com")
        self.assertIsNone(canonical_sender("Me"))
        self.assertIsNone(canonical_sender("Analee"))

    def test_duplicate_analee_threads_auto_resolve_to_september_newest(self):
        recent={
            "guid":"september","timestamp":"2025-09-02T16:34:00+00:00",
            "direction":"Received","sender":"+12087577337",
            "contact_name":"Analee","conversation":"Analee",
            "body":"Recent direct text","identity_key":"verified-direct:analee"
        }
        older={
            "guid":"august","timestamp":"2025-08-30T19:16:00+00:00",
            "direction":"Received","sender":"(208) 757-7337",
            "contact_name":"Analee","conversation":"Analee (old thread)",
            "body":"Older direct text","identity_key":"verified-direct:analee (old thread)"
        }
        app=Flask("duplicate-contact")
        calls=[]
        def rest(path,method="GET",data=None):
            calls.append(path)
            if path=="rpc/mm_last_direct_candidates":
                self.assertEqual(data["p_mode"],"received")
                return [older,recent]  # Deliberately out of chronological order
            if path=="rpc/mm_semantic_status":
                return {"indexed":45659,"total_messages":45659}
            raise AssertionError(path)
        def forbidden(*args,**kwargs):
            raise AssertionError("No AI or embedding calls")
        register_answer(app,lambda:True,rest,forbidden,forbidden,forbidden)
        result=app.test_client().post("/api/assistant/answer",json={
            "question":"When was the last time I received a personal message from Analee?",
            "consent":True
        })
        self.assertEqual(result.status_code,200,result.get_json())
        response=result.get_json()
        self.assertFalse(response["insufficient_evidence"])
        self.assertEqual(response["sources"][0]["guid"],"september")
        self.assertIn("Sep 02, 2025",response["answer"])
        self.assertNotIn("contact_choices",response)
        self.assertEqual(response["candidate_count"],1)
        # A stale browser choice cannot force the older duplicate to win.
        stale=app.test_client().post("/api/assistant/answer",json={
            "question":"When was the last time I received a personal message from Analee?",
            "selected_sender_guid":"august","consent":True
        })
        self.assertTrue(stale.get_json()["insufficient_evidence"])
        self.assertEqual(stale.get_json()["sources"],[])

    def test_distinct_numbers_with_same_name_remain_separate(self):
        base={
            "guid":"a","timestamp":"2025-09-02T16:34:00+00:00",
            "direction":"Received","sender":"+12087577337",
            "contact_name":"Analee","conversation":"Analee",
            "body":"A","identity_key":"verified-direct:analee"
        }
        different=dict(base,guid="b",sender="+12087570000",
                       conversation="Analee (other)",identity_key="verified-direct:analee other")
        choices=unique_contact_candidates([base,different],direct=True)
        self.assertEqual(len(choices),2)
        app=Flask("different-phones")
        def rest(path,method="GET",data=None):
            if path=="rpc/mm_last_direct_candidates":
                return [base,different]
            if path=="rpc/mm_semantic_status":
                return {"indexed":2,"total_messages":2}
            raise AssertionError(path)
        def no_ai(*args,**kwargs):
            raise AssertionError("no AI")
        register_answer(app,lambda:True,rest,no_ai,no_ai,no_ai)
        r=app.test_client().post("/api/assistant/answer",json={
            "question":"When was the last time I received a personal message from Analee?",
            "consent":True
        })
        self.assertEqual(r.status_code,200,r.get_json())
        self.assertTrue(r.get_json()["insufficient_evidence"])
        self.assertEqual(len(r.get_json()["contact_choices"]),2)

    def test_sent_and_received_threads_same_number_use_verified_contact(self):
        latest_sent={
            "guid":"sent-sep","timestamp":"2025-09-03T12:00:00+00:00",
            "direction":"Sent","sender":"Me","contact_name":"Analee",
            "conversation":"Analee updated","body":"Newer sent text",
            "identity_key":"verified-direct:analee updated"
        }
        old_received={
            "guid":"received-aug","timestamp":"2025-08-30T12:00:00+00:00",
            "direction":"Received","sender":"+12087577337",
            "contact_name":"Analee","conversation":"Analee original",
            "body":"Older received","identity_key":"verified-direct:analee original"
        }
        same_thread_received=dict(latest_sent,
            guid="received-sep",timestamp="2025-08-28T12:00:00+00:00",
            direction="Received",sender="+12087577337")
        app=Flask("sent-thread")
        def rest(path,method="GET",data=None):
            if path=="rpc/mm_last_direct_candidates":
                if data["p_mode"]=="either":
                    return [latest_sent,old_received]
                if data["p_mode"]=="received":
                    return [same_thread_received,old_received]
            if path=="rpc/mm_semantic_status":
                return {"indexed":10,"total_messages":10}
            raise AssertionError(path)
        def no_ai(*args,**kwargs):raise AssertionError("no AI call")
        register_answer(app,lambda:True,rest,no_ai,no_ai,no_ai)
        result=app.test_client().post("/api/assistant/answer",json={
            "question":"When was the last time I talked to Analee?",
            "consent":True
        })
        self.assertEqual(result.status_code,200,result.get_json())
        self.assertEqual(result.get_json()["sources"][0]["guid"],"sent-sep")
        self.assertNotIn("contact_choices",result.get_json())
        self.assertEqual(result.get_json()["candidate_count"],1)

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
