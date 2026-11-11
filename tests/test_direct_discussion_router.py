"""Private-conversation scope tests using synthetic messages only."""
import unittest
from unittest.mock import patch
from flask import Flask,jsonify
from server.direct_discussion_router import route_direct_discussion,verified_direct_discussion_hits
from server.ai_answers import register_answer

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

    def _app(self,calls,rows=ROWS,directory=DIRECTORY):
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
            self.assertIn("Treyden Hall",messages)
            self.assertNotIn("Kevin Bunn",messages)
            return {"choices":[{"message":{"content":
                '{"answer":"We discussed shooting hoops. [M1]",'
                '"cited_ids":["M1"],"insufficient_evidence":false}'}}]}
        def safe(stage,error):
            return jsonify(error=str(error),stage=stage),503
        register_answer(app,lambda:True,rest,request_json,embed,safe)
        return app.test_client()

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
