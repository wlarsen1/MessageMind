"""Synthetic offline routing and exact-result tests; no private messages used."""
import unittest
from datetime import timezone
from server.retrieval.statistics_router import route_statistics, statistics_dates, statistics_answer


class StatisticsRouterTests(unittest.TestCase):
    def test_camden_question_routes_to_total(self):
        intent = route_statistics("How many messages have I sent back and forth with Camden?")
        self.assertEqual(intent["kind"], "count")
        self.assertEqual(intent["contact"], "Camden")
        self.assertEqual(intent["direction"], "total")

    def test_content_question_stays_ai(self):
        self.assertIsNone(route_statistics("What did Camden say about dinner?"))

    def test_sent_only(self):
        intent = route_statistics("How many messages have I sent to Camden?")
        self.assertEqual(intent["direction"], "sent")

    def test_received_only(self):
        intent = route_statistics("How many messages have I received from Camden?")
        self.assertEqual(intent["direction"], "received")

    def test_month_dates(self):
        a,b,period=statistics_dates("How many messages with Camden in October 2026?",timezone.utc)
        self.assertEqual((a[:10],b[:10],period),("2026-10-01","2026-11-01","October 2026"))

    def test_database_result_not_retrieval_sample(self):
        def rest(path, method, args):
            self.assertEqual(path,"rpc/mm_direct_contact_statistics")
            self.assertEqual(args["p_contact"],"Camden")
            return {"candidates":[{"label":"Camden Haroldsen","total":412,
                      "sent":210,"received":202,"threads":1}],
                    "candidate_count":1,"ambiguous_threads":0,"unclassified_matching":0}
        answer=statistics_answer(rest,"How many messages have I sent back and forth with Camden?",
                                 "",timezone.utc,route_statistics("How many messages have I sent back and forth with Camden?"))
        self.assertIn("412",answer["answer"])
        self.assertIn("210 sent and 202 received",answer["answer"])
        self.assertEqual(answer["sources"],[])
        self.assertEqual(answer["retrieval_mode"],"statistics")

    def test_ambiguous_names_not_summed(self):
        def rest(*_):
            return {"candidates":[{"label":"Camden A","total":8},
                                  {"label":"Camden B","total":30}],
                    "candidate_count":2,"ambiguous_threads":0,"unclassified_matching":0}
        intent=route_statistics("How many messages with Camden?")
        answer=statistics_answer(rest,"How many messages with Camden?","",timezone.utc,intent)
        self.assertTrue(answer["insufficient_evidence"])
        self.assertIn("Several distinct",answer["answer"])
        self.assertNotIn("38",answer["answer"])


if __name__=="__main__":
    unittest.main()
