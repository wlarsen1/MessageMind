"""Synthetic regression tests for verified personal chat existence queries."""
import unittest
from flask import Flask

from server.ai.ai_answers import register_answer
from server.retrieval.chat_overview_router import route_chat_overview, chat_overview_answer
from zoneinfo import ZoneInfo

PERSON={
    "identity_key":"phone:18015550101",
    "label":"Preston Adams",
    "thread_count":2,
    "total":17,
    "sent":9,
    "received":8,
    "first_at":"2026-08-10T10:00:00+00:00",
    "last_at":"2026-11-09T06:56:00+00:00",
    "last_sent_at":"2026-11-09T06:56:00+00:00",
    "last_received_at":"2026-11-08T23:00:00+00:00",
}
OTHER=dict(PERSON, identity_key="phone:18015550202",
           label="Treyden Hall",total=4,sent=0,received=4,thread_count=1)
CONTACT_DIRECTORY={
    "identity_count":2,"ambiguous_threads":1,
    "contacts":[
        {"key":"phone:18015550101","address":"phone:18015550101",
         "names":[["Preston Adams"]],"labels":[["+18015550101","Preston Adams"]],
         "latest":"2026-11-09T06:56:00+00:00"},
        {"key":"phone:18015550202","address":"phone:18015550202",
         "names":[["Treyden Hall"]],"labels":[["Treyden Hall"]],
         "latest":"2026-11-09T06:56:00+00:00"},
    ],
}
OVERVIEW={
    "identity_count":2,"sent_identity_count":1,"received_identity_count":2,
    "direct_conversation_count":3,
    "group_conversation_count":5,"ambiguous_direct_labels":1,
    "unverified_direct_labels":2,"unclassified_message_count":3,
    "contacts":[PERSON,OTHER]
}

def fake_rest(calls):
    def rest(path,method="GET",data=None):
        calls.append((path,method,data))
        if path=="rpc/mm_contact_directory":
            return CONTACT_DIRECTORY
        if path=="rpc/mm_direct_chat_overview":
            assert method=="POST"
            identity=data["p_identity"]
            rows=[r for r in OVERVIEW["contacts"] if identity is None or
                  r["identity_key"]==identity]
            direction=data["p_direction"]
            if direction=="sent":rows=[r for r in rows if r["sent"]>0]
            elif direction=="received":rows=[r for r in rows if r["received"]>0]
            return {**OVERVIEW,"contacts":rows[:data["p_limit"]]}
        raise AssertionError("Unrecognized query, AI or semantic retrieval: "+path)
    return rest

class ChatOverviewRouterTests(unittest.TestCase):
    def test_supported_questions(self):
        cases={
            "Do I have a personal chat with Preston?":("presence","Preston","total"),
            "Do I have a chat with Preston Adams?":("presence","Preston Adams","total"),
            "Have I ever texted Trey?":("presence","Trey","sent"),
            "Have I messaged Trey?":("presence","Trey","sent"),
            "Has Preston texted me?":("presence","Preston","received"),
            "Have I ever received a message from Preston?":("presence","Preston","received"),
            "Who have I exchanged messages with?":("list_people",None,None),
            "Who have I texted?":("list_people",None,None),
            "How many conversations do I have?":("count_chats",None,None),
            "How many personal chats do I have?":("count_chats",None,None),
            "How many group chats do I have?":("count_chats",None,None),
            "How many people have I texted?":("count_people",None,None),
        }
        for question,(kind,person,direction) in cases.items():
            with self.subTest(question=question):
                actual=route_chat_overview(question)
                self.assertIsNotNone(actual,question)
                self.assertEqual(actual["kind"],kind)
                if person is not None:self.assertEqual(actual["contact"],person)
                if direction is not None:self.assertEqual(actual["direction"],direction)

    def test_never_intercept_dated_or_content_queries(self):
        for question in (
            "Did I text Preston yesterday?",
            "Have I texted Trey this month?",
            "What did Preston say?",
            "What is my latest message with Preston?",
            "Who have I texted the most?",
            "What's the longest message I received from Preston?",
            "Do I have a group chat with Preston?",
        ):
            with self.subTest(question=question):
                self.assertIsNone(route_chat_overview(question))

    def client(self,calls, directory=CONTACT_DIRECTORY):
        app=Flask("chat-overview-regression")
        rest=fake_rest(calls)
        def with_directory(path,method="GET",data=None):
            if path=="rpc/mm_contact_directory":
                calls.append((path,method,data))
                return directory
            return rest(path,method,data)
        def no_ai(*args,**kwargs):
            raise AssertionError("Personal chat existence must never invoke OpenAI")
        register_answer(app,lambda:True,with_directory,no_ai,no_ai,no_ai)
        return app.test_client()

    def ask(self,client,question,**more):
        response=client.post("/api/assistant/answer",json={
            "consent":True,"question":question,"timezone":"America/Denver",
            "history":[{"question":"What did Peter say yesterday?",
                        "answer":"Old date context", "source_guids":[]}],
            **more,
        })
        self.assertEqual(response.status_code,200,response.get_json())
        return response.get_json()

    def test_preston_chat_yes_counts_and_latest_message(self):
        calls=[]
        client=self.client(calls)
        outcome=self.ask(client,"Do I have a personal chat with Preston?")
        self.assertEqual(outcome["retrieval_mode"],"chat_overview")
        self.assertTrue(outcome["answer"].startswith("Yes."))
        self.assertIn("Preston Adams",outcome["answer"])
        self.assertIn("17",outcome["answer"])
        self.assertIn("Nov 08, 2026",outcome["answer"]) # timezone: UTC+0 -> MST
        self.assertEqual(outcome["sources"],[])
        self.assertFalse(outcome["inherited_date"])
        self.assertEqual([c[0] for c in calls],
            ["rpc/mm_contact_directory","rpc/mm_direct_chat_overview"])
        self.assertEqual(calls[1][2]["p_identity"],"phone:18015550101")
        self.assertFalse(outcome["insufficient_evidence"])

    def test_trey_alias_resolves_but_only_received_messages(self):
        calls=[]
        client=self.client(calls)
        outcome=self.ask(client,"Have I ever texted Trey?")
        self.assertIn("Treyden Hall",outcome["answer"])
        self.assertIn("no sent message",outcome["answer"])
        self.assertTrue(outcome["insufficient_evidence"])
        self.assertEqual(calls[1][2]["p_identity"],"phone:18015550202")

    def test_unknown_name_never_claims_no_conversation(self):
        calls=[]
        outcome=self.ask(self.client(calls),"Do I have a personal chat with Unknownperson?")
        self.assertIn("couldn't verify",outcome["answer"])
        self.assertIn("isn't proof",outcome["answer"])
        self.assertTrue(outcome["insufficient_evidence"])
        self.assertEqual([x[0] for x in calls],["rpc/mm_contact_directory"])

    def test_counts_and_groups_without_ai(self):
        for q,expected in (
            ("How many personal chats do I have?","3 verified personal-chat"),
            ("How many group chats do I have?","5 stored group-chat"),
            ("How many conversations do I have?","8 verified/labeled conversations"),
            ("How many people have I texted?","1 verified one-to-one chat identity"),
            ("Who have I exchanged messages with?","Preston Adams"),
        ):
            with self.subTest(q=q):
                calls=[]
                outcome=self.ask(self.client(calls),q)
                self.assertIn(expected,outcome["answer"])
                self.assertEqual([x[0] for x in calls],
                                 ["rpc/mm_direct_chat_overview"])

    def test_outgoing_list_excludes_received_only(self):
        calls=[]
        result=self.ask(self.client(calls),"Who have I texted?")
        self.assertIn("Preston Adams",result["answer"])
        self.assertNotIn("Treyden Hall",result["answer"])
        self.assertEqual(calls[0][2]["p_direction"],"sent")
        exchanged=self.ask(self.client([]),"Who have I exchanged messages with?")
        self.assertIn("Treyden Hall",exchanged["answer"])

    def test_ambiguous_first_name_prompts_selection(self):
        directory={
            "identity_count":3,"ambiguous_threads":0,
            "contacts":CONTACT_DIRECTORY["contacts"]+[{
                "key":"phone:18015550303","address":"phone:18015550303",
                "names":[["Preston Jones"]],"labels":[["Preston Jones"]],
                "latest":"2026-11-08T10:00:00Z"
            }]
        }
        calls=[]
        client=self.client(calls,directory)
        outcome=self.ask(client,"Do I have a personal chat with Preston?")
        self.assertEqual(outcome["retrieval_mode"],"contact_resolution")
        self.assertEqual(len(outcome["contact_choices"]),2)
        self.assertEqual([x[0] for x in calls],["rpc/mm_contact_directory"])
        selection=self.ask(client,"Do I have a personal chat with Preston?",
                           selected_contact_key="phone:18015550101")
        self.assertTrue(selection["answer"].startswith("Yes."))
        self.assertEqual(calls[-1][2]["p_identity"],"phone:18015550101")

if __name__=="__main__":
    unittest.main()
