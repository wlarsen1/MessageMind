"""Synthetic regression checks for exact conversation-word counts. No personal data."""
import unittest
from flask import Flask
from server.ai.ai_answers import register_answer
from server.retrieval.word_mentions_router import route_word_mentions, word_mentions_answer

FAKE={
    "matching_messages":16,
    "conversation_count":3,
    "ranked_conversations":[
        {"label":"Mom","chat_kind":"direct","matching_messages":9,
         "latest_at":"2026-11-08T22:00:00Z"},
        {"label":"Seth Pearce","chat_kind":"direct","matching_messages":5,
         "latest_at":"2026-11-07T22:00:00Z"},
        {"label":"Treyden Hall","chat_kind":"direct","matching_messages":2,
         "latest_at":"2026-11-05T22:00:00Z"}
    ]
}

class WordMentionTests(unittest.TestCase):
    def test_natural_language_phrasings(self):
        cases={
            "What personal conversations include the name Preston the most?":("Preston",True,False),
            "Which direct conversations mention Preston most?":("Preston",True,False),
            "Which chats mentioned Preston the most?":("Preston",False,False),
            "Which group chats mention Preston the most?":("Preston",False,True)
        }
        for question,(word,direct_only,group_only) in cases.items():
            with self.subTest(question=question):
                intent=route_word_mentions(question)
                self.assertIsNotNone(intent)
                self.assertEqual(intent,{"word":word,"direct_only":direct_only,"group_only":group_only})

    def test_not_mistaken_for_contact_lookup(self):
        for q in (
            "Did I text Preston yesterday?",
            "What did Preston say yesterday?",
            "What's my last message to Preston?",
            "How many messages did I exchange with Preston?",
            "Who is Preston?"
        ):
            with self.subTest(question=q):
                self.assertIsNone(route_word_mentions(q))

    def test_ranked_counts_not_ai_estimates(self):
        calls=[]
        def rest(path,method="GET",data=None):
            calls.append((path,method,data))
            self.assertEqual(path,"rpc/mm_conversation_word_mentions")
            self.assertEqual(data["p_word"],"Preston")
            self.assertTrue(data["p_direct_only"])
            self.assertFalse(data["p_group_only"])
            self.assertEqual(data["p_limit"],10)
            return FAKE
        intent=route_word_mentions("What personal conversations include the name Preston the most?")
        result=word_mentions_answer(rest,intent)
        self.assertEqual(len(calls),1)
        self.assertIn("Mom (9 matching messages)",result["answer"])
        self.assertIn("Seth Pearce (5 matching messages)",result["answer"])
        self.assertIn("16 messages contain the word",result["answer"])
        self.assertEqual(result["sources"],[])
        self.assertEqual(result["retrieval_mode"],"word_mentions")

    def test_end_to_end_succeeds_without_contacts_or_openai(self):
        app=Flask("word_mention_test")
        calls=[]
        def rest(path,method="GET",data=None):
            calls.append(path)
            if path=="rpc/mm_conversation_word_mentions":
                return FAKE
            raise AssertionError("Unexpected request: "+path)
        def forbidden(*args,**kwargs):
            raise AssertionError("Exact word-mention ranking must not use AI")
        register_answer(app,lambda:True,rest,forbidden,forbidden,forbidden)
        response=app.test_client().post("/api/assistant/answer",json={
            "question":"What personal conversations include the name Preston the most?",
            "consent":True,"timezone":"America/Denver",
            "history":[{"question":"Did I talk to Peter yesterday?",
                        "answer":"Older question for context only",
                        "source_guids":[]}]
        })
        self.assertEqual(response.status_code,200,response.get_json())
        result=response.get_json()
        self.assertEqual(result["retrieval_mode"],"word_mentions")
        self.assertEqual(result["mention_stats"]["matching_messages"],16)
        self.assertEqual(result["sources"],[])
        self.assertEqual(calls,["rpc/mm_conversation_word_mentions"])
        self.assertFalse(result["inherited_date"])

    def test_zero_matches_is_explicit(self):
        def rest(*_args):
            return {"matching_messages":0,"conversation_count":0,
                    "ranked_conversations":[]}
        result=word_mentions_answer(rest,{"word":"Preston","direct_only":True,"group_only":False})
        self.assertIn("no stored messages",result["answer"])
        self.assertIn("unsynchronized",result["answer"])

if __name__=="__main__":
    unittest.main()
