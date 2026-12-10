"""Synthetic offline verification of whole-history most-texted rankings and follow-ups.

No user messages, API keys, network connections, or actual contacts.
"""
import unittest
from datetime import timezone
from flask import Flask, jsonify

from server.ai.ai_answers import register_answer
from server.retrieval.top_contacts_router import (route_top_contacts, top_contacts_answer,
                                 is_calculation_followup)

SAMPLE={
    "direction":"total",
    "total_qualifying_contacts":3,
    "total_qualifying_messages":129,
    "excluded_ambiguous_labels":1,
    "excluded_unverified_labels":2,
    "excluded_unclassified_messages":4,
    "top_tie_count":1,
    "ranked_contacts":[
        {"identity_key":"phone:18015550100","label":"Mom",
         "total":64,"sent":40,"received":24,"matching_messages":64,
         "thread_count":1,"last_at":"2026-11-07T11:00:00Z"},
        {"identity_key":"phone:18015550200","label":"Preston Adams",
         "total":43,"sent":22,"received":21,"matching_messages":43,
         "thread_count":2,"last_at":"2026-11-06T11:00:00Z"},
        {"identity_key":"phone:18015550300","label":"Treyden Hall",
         "total":22,"sent":8,"received":14,"matching_messages":22,
         "thread_count":1,"last_at":"2026-11-05T11:00:00Z"}
    ]
}

class MostTextedRouterTests(unittest.TestCase):
    def test_natural_language_ranking_routes(self):
        for q,expected in [
            ("Who do I talk to the most?","total"),
            ("Who do I talk to most?","total"),
            ("Who do I talk to most frequently?","total"),
            ("Who have I texted the most?","sent"),
            ("Who have I received the most messages from?","received"),
            ("Who do I exchange messages with the most?","total"),
            ("Top 10 contacts I text the most","sent")
        ]:
            with self.subTest(question=q):
                actual=route_top_contacts(q)
                self.assertIsNotNone(actual,q)
                self.assertEqual(actual["direction"],expected)
        for q in ("What did Preston say the most?","Who do I talk to yesterday?",
                  "Do I have a personal chat with Preston?",
                  "Which group chat do I talk in the most?"):
            with self.subTest(question=q):
                self.assertIsNone(route_top_contacts(q))

    def test_explanation_phrases(self):
        for q in ("How did I get these results?",
                  "How did you calculate these results?",
                  "How was that calculated?",
                  "How did you calculate that?"):
            with self.subTest(q=q):
                self.assertTrue(is_calculation_followup(q))
        self.assertFalse(is_calculation_followup("How did I get home?"))

    def test_exact_ranked_counts_and_exclusions(self):
        calls=[]
        def rest(path,method="GET",data=None):
            calls.append((path,method,data))
            self.assertEqual(path,"rpc/mm_top_direct_contacts")
            self.assertEqual(data["p_direction"],"total")
            self.assertEqual(data["p_start"],None)
            self.assertEqual(data["p_end"],None)
            return SAMPLE
        result=top_contacts_answer(rest,"Who do I talk to the most?",
                                   timezone.utc,route_top_contacts("Who do I talk to the most?"))
        self.assertIn("Mom ranks first with 64",result["answer"])
        self.assertIn("Preston Adams: 43",result["answer"])
        self.assertIn("64",result["answer"])
        self.assertIn("40 sent, 24 received",result["answer"])
        self.assertIn("Group chats are excluded",result["answer"])
        self.assertEqual(result["ranking"]["candidate_count"],3)
        self.assertEqual(result["ranking"]["counted_messages"],129)
        self.assertEqual(result["sources"],[])
        self.assertEqual(len(calls),1)

    def test_rejects_inconsistent_sql_data(self):
        broken=dict(SAMPLE,ranked_contacts=[
            dict(SAMPLE["ranked_contacts"][0],total=25)
        ])
        def rest(*_args):
            return broken
        with self.assertRaises(ValueError):
            top_contacts_answer(rest,"Who do I talk to the most?",
                                timezone.utc,{"direction":"total"})

    def test_tie_is_disclosed_not_guessed(self):
        result_data=dict(SAMPLE,top_tie_count=2,ranked_contacts=[
            SAMPLE["ranked_contacts"][0],
            dict(SAMPLE["ranked_contacts"][1],total=64,
                 matching_messages=64,sent=40,received=24),
            SAMPLE["ranked_contacts"][2]
        ],total_qualifying_messages=150)
        result=top_contacts_answer(lambda *args:result_data,
                                   "Who do I talk to the most?",
                                   timezone.utc,{"direction":"total"})
        self.assertIn("tie",result["answer"])

    def test_full_route_and_explanation_do_not_call_openai(self):
        calls=[]
        def rest(path,method="GET",data=None):
            calls.append((path,method,data))
            if path=="rpc/mm_top_direct_contacts":
                return SAMPLE
            raise AssertionError("No semantic retrieval or OpenAI allowed: "+path)
        def prohibited(*args,**kwargs):
            raise AssertionError("Exact ranking and explanation cannot use OpenAI")
        app=Flask("top-contacts")
        register_answer(app,lambda:True,rest,prohibited,prohibited,
                        lambda stage,e:(jsonify(stage=stage),503))
        client=app.test_client()
        first=client.post("/api/assistant/answer",json={
            "question":"Who do I talk to the most?","consent":True,
            "timezone":"America/Denver"})
        self.assertEqual(first.status_code,200,first.get_json())
        self.assertEqual(first.get_json()["retrieval_mode"],"top_contacts")
        self.assertIn("Mom",first.get_json()["answer"])
        self.assertEqual([x[0] for x in calls],["rpc/mm_top_direct_contacts"])

        second=client.post("/api/assistant/answer",json={
            "question":"How did I get these results?","consent":True,
            "timezone":"America/Denver",
            "history":[{
                "question":"Who do I talk to the most?",
                "answer":"Made-up earlier answer: Bob, not Mom",
                "source_guids":[]
            }]
        })
        self.assertEqual(second.status_code,200,second.get_json())
        self.assertEqual(second.get_json()["retrieval_mode"],"explanation")
        self.assertIn("I recalculated",second.get_json()["answer"])
        self.assertIn("Mom",second.get_json()["answer"])
        self.assertNotIn("Made-up earlier answer",second.get_json()["answer"])
        self.assertEqual([x[0] for x in calls],
                         ["rpc/mm_top_direct_contacts","rpc/mm_top_direct_contacts"])
        self.assertEqual(second.get_json()["ranking"]["candidate_count"],3)

    def test_explanation_without_a_prior_exact_ranking_is_cautious(self):
        app=Flask("no-ranking")
        def forbidden(*args,**kwargs):
            raise AssertionError("No database/AI request should be needed")
        register_answer(app,lambda:True,forbidden,forbidden,forbidden,forbidden)
        result=app.test_client().post("/api/assistant/answer",json={
            "question":"How did I get these results?",
            "consent":True,
            "history":[{"question":"Where were we meeting?",
                        "answer":"Near the school",
                        "source_guids":[]}]
        })
        self.assertEqual(result.status_code,200,result.get_json())
        self.assertTrue(result.get_json()["insufficient_evidence"])
        self.assertIn("limited",result.get_json()["answer"])

if __name__=="__main__":
    unittest.main()
