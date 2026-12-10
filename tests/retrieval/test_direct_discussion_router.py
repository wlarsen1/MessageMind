"""Private-conversation scope tests using synthetic messages only."""
import json
import unittest
from datetime import datetime, timezone
from urllib.parse import parse_qs, urlsplit
from unittest.mock import patch
from flask import Flask,jsonify
from server.retrieval.direct_discussion_router import route_direct_discussion,verified_direct_discussion_hits
from server.ai.ai_answers import register_answer
from server.retrieval.date_retrieval import resolve_dates

DIRECTORY={
    "identity_count":2,"ambiguous_threads":0,"contacts":[
        {"key":"phone:18015550101","address":"phone:18015550101",
         "names":[["Treyden Hall"]],"labels":[["Treyden Hall"]],
         "latest":"2026-11-08T19:00:00Z"},
        {"key":"phone:18015550202","address":"phone:18015550202",
         "names":[["Treyton Brickey"]],"labels":[["Treyton Brickey"]],
         "latest":"2026-11-07T19:00:00Z"},
    ]
}
ROWS=[
    {"guid":"trey-message","timestamp":"2026-11-07T10:00:00Z",
     "direction":"Received","sender":"+18015550101",
     "conversation":"Treyden Hall","contact_name":"Treyden Hall",
     "body":"Let's go shoot hoops.","chat_kind":"direct",
     "verified_identity":"phone:18015550101",
     "similarity":0.8},
]

class DiscussionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        # Synthetic key only; the OpenAI endpoint is mocked in these tests.
        cls._key_patch=patch.dict("os.environ",{"OPENAI_API_KEY":"fake-offline-test-key"})
        cls._key_patch.start()

    @classmethod
    def tearDownClass(cls):
        cls._key_patch.stop()

    def test_parses_subject_not_topic(self):
        self.assertEqual(
            route_direct_discussion("What have Trey and I discussed about basketball?"),
            {"contact":"Trey","topic":"basketball"})
        self.assertEqual(
            route_direct_discussion("What did Trey and I talk about basketball?"),
            {"contact":"Trey","topic":"basketball"})
        self.assertEqual(route_direct_discussion(
            "What have Kevin and I discussed about Trey?"),
            {"contact":"Kevin","topic":"Trey"})
        self.assertIsNone(route_direct_discussion(
            "What conversations mention Trey and basketball?"))
        self.assertIsNone(route_direct_discussion("Who mentioned Trey?"))

    def test_rejects_third_party_result(self):
        fake=lambda *_a,**_kw:[
            {**ROWS[0],"guid":"kevin-msg","conversation":"Kevin Bunn",
             "verified_identity":"phone:18015550999"}]
        with self.assertRaises(ValueError):
            verified_direct_discussion_hits(fake,[0.1]*512,
                {"contact":"Trey","topic":"basketball"},
                {"address":"phone:18015550101"})
        fake_group=lambda *_a,**_kw:[{**ROWS[0],"chat_kind":"group"}]
        with self.assertRaises(ValueError):
            verified_direct_discussion_hits(fake_group,[0.1]*512,
                {"contact":"Trey","topic":"basketball"},
                {"address":"phone:18015550101"})

    def _app(self,calls,rows=ROWS,directory=DIRECTORY,planner_response=None):
        app=Flask("direct-discussion")
        def rest(path,method="GET",data=None):
            calls.append((path,data))
            if path=="rpc/mm_contact_directory":return directory
            if path=="rpc/mm_semantic_status":
                return {"indexed":100,"total_messages":100}
            if path=="rpc/mm_direct_discussion_search":
                return rows
            raise AssertionError("Forbidden broad search or context expansion: "+path)
        def embed(_questions):
            return [[0.01]*512],12
        def request_json(url,method="GET",data=None,headers=None):
            if "chat/completions" not in url:raise AssertionError(url)
            messages=data["messages"][1]["content"]
            if planner_response is not None and data["max_completion_tokens"] == 160:
                calls.append(("planner", messages))
                return {"choices":[{"message":{"content":json.dumps(planner_response)}}]}

            self.assertIn("Treyden Hall",messages)
            self.assertNotIn("Kevin Bunn",messages)
            if "insights array" in data["messages"][0]["content"]:
                return {"choices":[{"message":{"content":
                    '{"insights":[{"text":"We discussed shooting hoops.",'
                    '"source_ids":["M1"]}]}'}}]}
            return {"choices":[{"message":{"content":
                '{"answer":"We discussed shooting hoops. [M1]",'
                '"cited_ids":["M1"],"insufficient_evidence":false}'}}]}
        def safe(stage,error):
            return jsonify(error=str(error),stage=stage),503
        register_answer(app,lambda:True,rest,request_json,embed,safe)
        return app.test_client()

    def test_my_mom_lately_searches_only_her_recent_direct_and_group_messages(self):
        app = Flask(__name__)
        mom = {**DIRECTORY["contacts"][0], "names": ["Mom"], "labels": []}
        group = {**ROWS[0], "guid": "mom-group", "timestamp": "2026-11-03T22:00:00Z",
                 "chat_kind": "group", "conversation": "Family",
                 "body": "Would you want to move to either of these places?"}
        direct = {**group, "guid": "mom-direct", "chat_kind": "direct", "body": "Hello"}
        sent = {**group, "guid": "sent", "direction": "Sent", "body": "This is my new place"}
        dad = {**group, "guid": "dad", "sender": "+18015550202", "body": "I might apply"}

        preview = {**group, "guid": "preview", "anchor_guid": group["guid"],
                   "timestamp": "2026-11-03T21:59:00Z", "body": "",
                   "link_preview_title": "Compare Saratoga and SLO"}
        context = [preview, {**dad, "anchor_guid": group["guid"]}]

        def rest(path, method="GET", data=None):
            if path == "rpc/mm_verified_chat_context":
                self.assertEqual(set(data["p_anchor_guids"]), {"mom-group", "mom-direct"})
                return context
            if path == "rpc/mm_contact_directory":
                return {"identity_count": 1, "contacts": [mom]}
            self.assertTrue(path.startswith("messages?"), path)
            params = parse_qs(urlsplit(path).query)
            start = "timestamp.gte.2026-10-17T06:00:00+00:00"
            if "guid" not in params:
                self.assertEqual(params["timestamp"][0], start.removeprefix("timestamp."))
                return [direct, group, sent, dad]
            self.assertIn(start, params["and"][0])
            self.assertEqual(params["guid"], ['in.("mom-direct","mom-group")'])
            return [direct, group, sent, dad]

        def answer(url, method, data, headers):
            evidence = json.loads(data["messages"][1]["content"].split("EVIDENCE DATA (JSON): ")[1])
            self.assertEqual([row["text"] for row in evidence if row["role"] == "verified author"],
                             [group["body"], direct["body"]])
            nearby = [row for row in evidence if row["role"] == "nearby context"]
            if context:
                self.assertEqual(nearby[0]["link_preview_title"], "Compare Saratoga and SLO")
                self.assertEqual(nearby[1]["sender"], dad["sender"])
                cited = [nearby[0]["source_id"], next(row["source_id"] for row in evidence
                                                       if row["text"] == group["body"])]
                answer_text = "She asked about Saratoga and SLO."
            else:
                self.assertEqual(nearby, [])
                cited = [evidence[0]["source_id"]]
                answer_text = "She asked about moving. I couldn't verify which places she meant."
            return {"choices": [{"message": {"content": json.dumps({
                "answer": answer_text + " " + " ".join(f"[{ref}]" for ref in cited),
                "cited_ids": cited, "insufficient_evidence": False,
            })}}]}

        def no_embedding(*args):
            self.fail("Author lookup should not depend on the message index")

        register_answer(app, lambda: True, rest, answer, no_embedding,
                        lambda stage, exc: (jsonify(error=str(exc)), 503))
        now = datetime(2026, 11, 16, 5, 49, tzinfo=timezone.utc)
        with patch("server.planning.followup_context.resolve_dates",
                   side_effect=lambda question, tz: resolve_dates(question, tz, now)):
            response = app.test_client().post("/api/assistant/answer", json={
                "question": "What has my mom said about moving lately?",
                "consent": True, "timezone": "America/Denver",
            })
        result = response.get_json()
        self.assertEqual(response.status_code, 200, result)
        self.assertEqual(result["retrieval_mode"], "authored_messages")
        self.assertEqual({source["guid"] for source in result["sources"]}, {"preview", "mom-group"})
        self.assertIn("Saratoga and SLO", result["answer"])
        context.clear()
        with patch("server.planning.followup_context.resolve_dates",
                   side_effect=lambda question, tz: resolve_dates(question, tz, now)):
            missing = app.test_client().post("/api/assistant/answer", json={
                "question": "What has my mom said about moving lately?",
                "consent": True, "timezone": "America/Denver",
            })
        self.assertEqual(missing.status_code, 200, missing.get_json())
        self.assertIn("couldn't verify which places", missing.get_json()["answer"])
        self.assertEqual(result["date_scope"]["event_end"], "2026-11-15")

    def test_ambiguous_trey_forces_selection(self):
        calls=[]
        client=self._app(calls)
        first=client.post("/api/assistant/answer",json={
            "question":"What have Trey and I discussed about basketball?",
            "consent":True,"timezone":"America/Denver"
        })
        self.assertEqual(first.status_code,200,first.get_json())
        self.assertEqual(first.get_json()["retrieval_mode"],"contact_resolution")
        self.assertGreaterEqual(len(first.get_json()["contact_choices"]),2)
        self.assertFalse(any(p=="rpc/mm_direct_discussion_search" for p,_ in calls))

    def test_selected_trey_only_evidence_no_context_leak(self):
        calls=[]
        client=self._app(calls)
        response=client.post("/api/assistant/answer",json={
            "question":"What have Trey and I discussed about basketball?",
            "selected_contact_key":"phone:18015550101",
            "consent":True,"timezone":"America/Denver"
        })
        self.assertEqual(response.status_code,200,response.get_json())
        output=response.get_json()
        self.assertEqual(output["retrieval_mode"],"direct_discussion")
        self.assertEqual(len(output["sources"]),1)
        self.assertEqual(output["sources"][0]["guid"],"trey-message")
        self.assertEqual([p for p,_ in calls],[
            "rpc/mm_contact_directory","rpc/mm_semantic_status",
            "rpc/mm_direct_discussion_search"
        ])
        params=calls[-1][1]
        self.assertEqual(params["p_identity"],"phone:18015550101")
        self.assertEqual(params["p_search_text"],"basketball")

    def test_unsafe_other_conversation_never_sent_to_openai(self):
        calls=[]
        client=self._app(calls,rows=[
            {**ROWS[0],"verified_identity":"phone:18015550999",
             "conversation":"Kevin Bunn","body":"Trey and basketball"}])
        resp=client.post("/api/assistant/answer",json={
            "question":"What have Trey and I discussed about basketball?",
            "selected_contact_key":"phone:18015550101",
            "consent":True,"timezone":"America/Denver"
        })
        self.assertEqual(resp.status_code,503)
        self.assertEqual(resp.get_json()["stage"],"supabase_direct_discussion")

    def test_relationship_analysis_uses_only_verified_direct_evidence(self):
        question = "Analyze my relationship with Trey based on the texts"
        for rows, expected_status in ((ROWS, 200), ([], 200), (
            [{**ROWS[0], "chat_kind": "group"}, *ROWS], 503
        )):
            with self.subTest(rows=len(rows)):
                calls = []
                client = self._app(calls, rows=rows)
                request = {"question": question, "consent": True}
                first = client.post("/api/assistant/answer", json=request)
                self.assertEqual(first.get_json()["retrieval_mode"], "contact_resolution")
                self.assertEqual([path for path, _ in calls], ["rpc/mm_contact_directory"])
                response = client.post("/api/assistant/answer", json={
                    **request, "selected_contact_key": "phone:18015550101",
                })
                result = response.get_json()
                self.assertEqual(response.status_code, expected_status, result)
                self.assertEqual(calls[-1][0], "rpc/mm_direct_discussion_search")
                if expected_status == 503:
                    self.assertEqual(result["stage"], "supabase_direct_discussion")
                else:
                    self.assertEqual(result["retrieval_mode"], "direct_discussion")
                    self.assertEqual([source["guid"] for source in result["sources"]],
                                     ["trey-message"] if rows else [])
                    if not rows:
                        self.assertTrue(result["insufficient_evidence"])
                        self.assertIn("one-to-one messages", result["answer"])

    def test_tone_questions_use_direct_conversation_scope(self):
        cases = (
            ("What is the vibe between me and Jordyn's messages?", "Jordyn"),
            ("What’s the vibe between me and Jordyn’s messages?", "Jordyn"),
            ("What's the vibe in my texts with Jordyn?", "Jordyn"),
            ("What is the tone of my conversations with Anne-Marie O'Neil?", "Anne-Marie O'Neil"),
            ("What is the vibe in my group texts with Jordyn?", None),
            ("What is the vibe of the messages about Jordyn?", None),
        )
        for question, contact in cases:
            with self.subTest(question=question):
                expected = {"contact": contact, "topic": ""} if contact else None
                self.assertEqual(route_direct_discussion(question), expected)

    def test_open_ended_question_about_my_texts_with_a_person(self):
        self.assertEqual(
            route_direct_discussion("What can you tell me from my texts with Trey?"),
            {"contact": "Trey", "topic": ""},
        )
        self.assertIsNone(route_direct_discussion(
            "Analyze my relationship with Trey based on the group texts"
        ))

    def test_planner_paraphrases_use_the_verified_thread(self):
        plan = {"scope": "direct", "person": "Treyden Hall", "topic": ""}
        for question in (
            "How do Treyden Hall and I come across when we text?",
            "Give me a feel for how Treyden Hall and I communicate.",
        ):
            with self.subTest(question=question):
                calls = []
                client = self._app(calls, planner_response=plan)
                with patch.dict("os.environ", {"MM_AI_RETRIEVAL_PLANNER": "1"}):
                    response = client.post("/api/assistant/answer", json={
                        "question": question, "consent": True,
                    })
                result = response.get_json()
                self.assertEqual(response.status_code, 200, result)
                self.assertEqual(result["retrieval_mode"], "direct_discussion")
                self.assertEqual([source["guid"] for source in result["sources"]],
                                 ["trey-message"])
                self.assertEqual(calls[0], ("planner", question))
                self.assertEqual(calls[-1][1]["p_identity"], "phone:18015550101")

    def test_planner_rejects_an_invented_contact_before_retrieval(self):
        calls = []
        client = self._app(calls, planner_response={
            "scope": "direct", "person": "Unknown", "topic": "",
        })
        question = "How do Treyden Hall and I come across when we text?"
        with patch.dict("os.environ", {"MM_AI_RETRIEVAL_PLANNER": "1"}):
            response = client.post("/api/assistant/answer", json={
                "question": question, "consent": True,
            })
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.get_json()["insufficient_evidence"])
        self.assertEqual(calls, [("planner", question)])

    def test_unknown_contact_does_not_search_mention(self):
        calls=[]
        client=self._app(calls)
        resp=client.post("/api/assistant/answer",json={
            "question":"What have Unknownname and I discussed about basketball?",
            "consent":True
        })
        self.assertEqual(resp.status_code,200)
        self.assertTrue(resp.get_json()["insufficient_evidence"])
        self.assertEqual(resp.get_json()["retrieval_mode"],"direct_discussion")
        self.assertEqual([p for p,_ in calls],["rpc/mm_contact_directory"])

if __name__=="__main__":
    unittest.main()
