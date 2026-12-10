"""Synthetic tests for distinction between person as participant and topic.

No real contacts, message contents, or network calls.
"""
import unittest
from unittest.mock import patch
from flask import Flask, jsonify

from server.ai.ai_answers import register_answer
from server.retrieval.direct_discussion_router import route_direct_discussion
from server.retrieval.person_mentions_router import (
    route_about_person, verified_person_mention_hits
)

DIRECTORY={
    "identity_count":2,"ambiguous_threads":0,
    "contacts":[
        {"key":"phone:18015550101","address":"phone:18015550101",
         "names":[["Treyden Hall"]],"labels":[["Treyden Hall"]],
         "latest":"2026-11-08T19:00:00Z"},
        {"key":"phone:18015550102","address":"phone:18015550102",
         "names":[["Treyton Brickey"]],"labels":[["Treyton Brickey"]],
         "latest":"2026-11-08T18:00:00Z"}
    ]
}
MENTION_ROWS=[
    {"guid":"kevin-message","timestamp":"2026-11-07T10:00:00Z",
     "direction":"Received","sender":"+18015550909","contact_name":"Kevin Bunn",
     "conversation":"Kevin Bunn","body":"Trey might play basketball with us.",
     "mention_scope":"body_mention","similarity":0.8},
    {"guid":"sara-message","timestamp":"2026-11-08T10:00:00Z",
     "direction":"Received","sender":"+18015550808","contact_name":"Sara Prete",
     "conversation":"Sara Prete","body":"Have you heard whether Trey will go?",
     "mention_scope":"body_mention","similarity":0.8}
]
DIRECT_ROWS=[
    {"guid":"trey-direct","timestamp":"2026-11-07T11:00:00Z",
     "direction":"Received","sender":"+18015550101",
     "contact_name":"Treyden Hall","conversation":"Treyden Hall",
     "body":"Let's practice basketball tonight.","chat_kind":"direct",
     "verified_identity":"phone:18015550101","similarity":0.9}
]

class PersonScopeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.patch_key=patch.dict("os.environ",{"OPENAI_API_KEY":"synthetic-test-key"})
        cls.patch_key.start()

    @classmethod
    def tearDownClass(cls):
        cls.patch_key.stop()

    def test_with_variations(self):
        questions=[
            "What have Trey and I discussed about basketball?",
            "What did Trey and I talk about basketball?",
            "What did I talk with Trey about basketball?",
            "What did I discuss with Trey about basketball?",
            "Show me messages with Trey about basketball.",
            "Find my texts with Trey about basketball",
            "Summarize my conversations with Trey about basketball",
            "Have I talked with Trey about basketball?",
            "What did Trey say about basketball?",
            "What did I say to Trey about basketball?",
            "What did Kevin say about Trey?",
            "Show my texts with Trey",
            "What conversations have I had with Trey about basketball?",
            "What did Trey and I talk about?",
            "Find texts between Trey and me about basketball",
            "What did we discuss with Trey about basketball?",
            "Show me my conversation with Trey about basketball",
            "What did Trey and I discuss about basketball yesterday?",
        ]
        for question in questions:
            with self.subTest(q=question):
                result=route_direct_discussion(question)
                self.assertIsNotNone(result)
                self.assertIsNotNone(result["contact"])
                self.assertIsNone(route_about_person(question))

    def test_about_variations(self):
        questions=[
            "What have people said about Trey?",
            "What did I say about Trey?",
            "What did others mention about Trey?",
            "What are people saying about Trey?",
            "What messages mention Trey?",
            "What conversations mention Trey and basketball?",
            "Show me messages about Trey",
            "Find my texts discussing Trey",
            "Summarize the conversations about Trey",
            "What do my messages say about Trey?",
            "Where was Trey mentioned in my messages?",
            "What was said about Trey?",
            "Show my texts mentioning Trey",
            "Find messages where Trey was mentioned",
            "What do people say about Trey?",
            "Have other people been talking about Trey?",
            "What is being said about Trey?",
            "What have people told me about Trey?",
            "Show me texts about Trey yesterday",
        ]
        for question in questions:
            with self.subTest(q=question):
                self.assertIsNone(route_direct_discussion(question))
                result=route_about_person(question)
                self.assertIsNotNone(result)
                self.assertEqual(result["person"],"Trey")

    def test_ambiguous_or_unrelated_speech_not_forced_into_scope(self):
        for question in [
            "What's up with Trey?", "What does Trey think of me?",
            "Are Trey and I friends?", "Who likes basketball?",
            "Where is Trey today?", "What happened yesterday?",
            "What did Trey say in group chat about basketball?"
        ]:
            with self.subTest(q=question):
                self.assertIsNone(route_direct_discussion(question))
                self.assertIsNone(route_about_person(question))

    def test_pronoun_about_inherits_only_from_immediate_named_question(self):
        history=[{"question":"What have Trey and I discussed about basketball?",
                  "answer":"a possibly wrong answer","source_guids":[]}]
        result=route_about_person("What have others said about him?",history)
        self.assertEqual(result,{"person":"Trey","topic":""})
        self.assertIsNone(route_about_person("What have others said about him?",[]))
        history.append({"question":"What is the weather?","answer":"a","source_guids":[]})
        self.assertIsNone(route_about_person("What have others said about him?",history))
        ambiguous=[{"question":"What did Trey and I discuss about Kevin?",
                    "answer":"a","source_guids":[]}]
        self.assertIsNone(route_about_person("What did others say about him?",ambiguous))

    def test_literal_only_matches_message_text_not_chat_label(self):
        wrong=[{"guid":"wrong",
                "body":"Great game, let's go",
                "contact_name":"Treyden Hall",
                "conversation":"Treyden Hall","mention_scope":"body_mention"}]
        with self.assertRaises(ValueError):
            verified_person_mention_hits(
                lambda *_a,**_k:wrong,[0.1]*512,
                {"person":"Trey","topic":"basketball"})
        wrong2=[{**MENTION_ROWS[0],"mention_scope":"unverified_label"}]
        with self.assertRaises(ValueError):
            verified_person_mention_hits(
                lambda *_a,**_k:wrong2,[0.1]*512,
                {"person":"Trey","topic":"basketball"})

    def _client(self,called,mention_rows=MENTION_ROWS,direct_rows=DIRECT_ROWS):
        app=Flask("person-scope-tests")
        def rest(path,method="GET",data=None):
            called.append((path,data))
            if path=="rpc/mm_semantic_status":
                return {"indexed":100,"total_messages":100}
            if path=="rpc/mm_contact_directory":
                return DIRECTORY
            if path=="rpc/mm_person_mention_search":
                return mention_rows
            if path=="rpc/mm_direct_discussion_search":
                return direct_rows
            raise AssertionError("Forbidden unscoped/context RPC "+path)
        def embed(_prompts):
            return [[0.01]*512],10
        def request_json(url,method="GET",data=None,headers=None):
            self.assertIn("/chat/completions",url)
            prompt=data["messages"][1]["content"]
            # Make sure any response must be grounded in the selected scope.
            if "EVIDENCE DATA" not in prompt:
                raise AssertionError("Missing evidence")
            if "an insights array" in data["messages"][0]["content"]:
                self.assertIn("Treyden Hall",prompt)
                self.assertNotIn("Kevin Bunn",prompt)
                answer='{"insights":[{"text":"You made plans to practice.","source_ids":["M1","M99"]},' \
                       '{"text":"Unsupported claim.","source_ids":["M99"]}]}'
            elif "Treyden Hall" in prompt:
                self.assertNotIn("Kevin Bunn",prompt)
                answer='{"answer":"We discussed basketball. [M1]",' \
                       '"cited_ids":["M1"],"insufficient_evidence":false}'
            else:
                self.assertIn("Kevin Bunn",prompt)
                self.assertIn("Trey might play basketball",prompt)
                answer='{"answer":"Kevin mentioned Trey playing basketball. [M1]",' \
                       '"cited_ids":["M1"],"insufficient_evidence":false}'
            return {"choices":[{"message":{"content":answer}}]}
        def safe_error(stage,error):
            return jsonify(error="Synthetic RPC error",stage=stage),503
        register_answer(app,lambda:True,rest,request_json,embed,safe_error)
        return app.test_client()

    def test_about_mode_only_mentions_not_direct_chat_by_label(self):
        calls=[]
        client=self._client(calls)
        response=client.post("/api/assistant/answer",json={
            "question":"What have people said about Trey?",
            "consent":True,"timezone":"America/Denver"})
        self.assertEqual(response.status_code,200,response.get_json())
        answer=response.get_json()
        self.assertEqual(answer["retrieval_mode"],"person_mentions")
        self.assertEqual({s["guid"] for s in answer["sources"]},
                         {"kevin-message"})
        self.assertIn("MENTIONING 'Trey'",answer["scope_notice"])
        self.assertEqual([p for p,_ in calls],
                         ["rpc/mm_semantic_status","rpc/mm_person_mention_search"])
        self.assertEqual(calls[-1][1]["p_mention"],"Trey")
        self.assertEqual(calls[-1][1]["p_search_text"],"")

    def test_direct_chat_does_not_mention_search_or_group_sources(self):
        for question,topic in (
            ("Show my texts with Trey about basketball","basketball"),
            ("What are insights from my texts with Trey?",""),
        ):
            with self.subTest(question=question):
                calls=[]
                client=self._client(calls)
                response=client.post("/api/assistant/answer",json={
                    "question":question,
                    "selected_contact_key":"phone:18015550101",
                    "consent":True,"timezone":"America/Denver"})
                self.assertEqual(response.status_code,200,response.get_json())
                out=response.get_json()
                self.assertEqual(out["retrieval_mode"],"direct_discussion")
                self.assertEqual({source["guid"] for source in out["sources"]},{"trey-direct"})
                self.assertIn("WITH Treyden Hall",out["scope_notice"])
                self.assertEqual([p for p,_ in calls],
                                 ["rpc/mm_contact_directory","rpc/mm_semantic_status",
                                  "rpc/mm_direct_discussion_search"])
                self.assertEqual(calls[-1][1]["p_search_text"],topic)
                if not topic:
                    self.assertEqual(out["insights"],[
                        {"text":"You made plans to practice.","source_ids":["M1"]},
                    ])
                    self.assertEqual(out["evidence_coverage"],{
                        "message_count":1,"first_date":"2026-11-07","last_date":"2026-11-07",
                    })

    def test_about_scope_rejects_unverified_rpc_row_and_does_not_fallback(self):
        calls=[]
        bad=[{**MENTION_ROWS[0],"body":"I went to basketball practice"}]
        client=self._client(calls,mention_rows=bad)
        response=client.post("/api/assistant/answer",json={
            "question":"What did others mention about Trey?",
            "consent":True})
        self.assertEqual(response.status_code,503,response.get_json())
        self.assertEqual(response.get_json()["stage"],"supabase_person_mentions")
        self.assertEqual([p for p,_ in calls],
                         ["rpc/mm_semantic_status","rpc/mm_person_mention_search"])

    def test_explicit_contact_filter_cannot_be_silently_ignored(self):
        calls=[]
        client=self._client(calls)
        response=client.post("/api/assistant/answer",json={
            "question":"What have people said about Trey?",
            "contact":"Kevin","consent":True
        })
        self.assertEqual(response.status_code,400,response.get_json())
        self.assertIn("Clear the contact filter",response.get_json()["error"])
        self.assertEqual(calls,[])

    def test_empty_about_results_do_not_search_something_else(self):
        calls=[]
        client=self._client(calls,mention_rows=[])
        response=client.post("/api/assistant/answer",json={
            "question":"What did people say about Trey?","consent":True})
        self.assertEqual(response.status_code,200,response.get_json())
        self.assertTrue(response.get_json()["insufficient_evidence"])
        self.assertIn("MENTIONING Trey",response.get_json()["answer"])
        self.assertEqual([p for p,_ in calls],
                         ["rpc/mm_semantic_status","rpc/mm_person_mention_search"])

if __name__=="__main__":
    unittest.main()
