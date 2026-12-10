"""Synthetic tests: no access to real messages or the live Supabase database."""
import unittest
from datetime import timezone
from server.retrieval.message_extrema_router import route_extrema, extrema_answer

class MessageExtremaTests(unittest.TestCase):
    def test_camden_received_longest(self):
        intent=route_extrema("What's the longest message I've received from Camden?")
        self.assertEqual(intent,{"mode":"longest","direction":"Received",
                                  "metric":"characters","contact":"Camden"})

    def test_sent_longest(self):
        intent=route_extrema("What is the longest text I sent to Camden?")
        self.assertEqual(intent["direction"],"Sent")
        self.assertEqual(intent["contact"],"Camden")

    def test_shortest_by_words(self):
        intent=route_extrema("What's the shortest message from Camden in words?")
        self.assertEqual(intent["mode"],"shortest")
        self.assertEqual(intent["metric"],"words")

    def test_semantic_question_not_hijacked(self):
        self.assertIsNone(route_extrema("What was Camden's message about?"))

    def test_database_winner_has_citation(self):
        q="What's the longest message I've received from Camden?"
        def rest(path,method,args):
            self.assertEqual(path,"rpc/mm_message_extrema")
            self.assertEqual(args["p_direction"],"Received")
            return {"candidates":[{
                "guid":"synthetic-1","timestamp":"2026-09-05T22:12:00Z",
                "direction":"Received","sender":"+18015551234",
                "contact_name":"Camden Haroldsen","conversation":"Camden Haroldsen",
                "body":"An example of a long message.",
                "display_name":"Camden Haroldsen","characters":29,"words":7
            }],"candidate_count":1,"ambiguous_threads":0,"unclassified_matching":0}
        response=extrema_answer(rest,q,"",timezone.utc,route_extrema(q))
        self.assertEqual(response["retrieval_mode"],"extrema")
        self.assertEqual(response["sources"][0]["guid"],"synthetic-1")
        self.assertIn("[M1]",response["answer"])
        self.assertIn("29 characters",response["answer"])

    def test_duplicate_names_not_merged(self):
        q="What's the longest message I've received from Camden?"
        def rest(*args):
            return {"candidates":[{"display_name":"Camden A"},{"display_name":"Camden B"}],
                    "candidate_count":2,"ambiguous_threads":0,"unclassified_matching":0}
        response=extrema_answer(rest,q,"",timezone.utc,route_extrema(q))
        self.assertTrue(response["insufficient_evidence"])
        self.assertEqual(response["sources"],[])
        self.assertIn("Several separately identified",response["answer"])

if __name__=="__main__":
    unittest.main()
