"""Hybrid ranking and filter-preserving fallback tests, all synthetic/offline."""
import unittest
from datetime import datetime, timedelta, timezone
from server.retrieval.hybrid_retrieval import diverse_anchors, query_candidates

BASE = datetime(2026, 11, 6, 19, tzinfo=timezone.utc)

def msg(guid, conversation="A", minutes=0, keyword=False):
    return {
        "guid": guid, "conversation": conversation,
        "timestamp": (BASE + timedelta(minutes=minutes)).isoformat(),
        "body": "Basketball Saturday" if keyword else "We'll play soon.",
        "semantic_rank": None if keyword else 1,
        "keyword_rank": 1 if keyword else None,
    }

class HybridTests(unittest.TestCase):
    def test_diverse_anchors_limits_duplicate_burst(self):
        candidates = [msg("one", minutes=1), msg("two", minutes=2),
                      msg("three", minutes=3), msg("four","B",minutes=2),
                      msg("five","C",minutes=2)]
        selected=diverse_anchors(candidates)
        self.assertEqual([m["guid"] for m in selected], ["one","two","four","five"])

    def test_later_chat_windows_not_suppressed(self):
        candidates=[msg("A0",minutes=1),msg("A1",minutes=2),
                    msg("A2",minutes=3),msg("A3",minutes=410)]
        self.assertEqual([m["guid"] for m in diverse_anchors(candidates)],
                         ["A0","A1","A3"])

    def test_keyword_only_matches_can_be_selected(self):
        rows=[msg("keyword-only","Different chat",keyword=True)]
        def rest(path,method,body):
            self.assertEqual(path,"rpc/mm_hybrid_answer_search")
            self.assertEqual(body["search_text"],"basketball")
            return rows
        results,mode,count=query_candidates(rest,"[0.1]","basketball","",None)
        self.assertEqual(mode,"hybrid")
        self.assertEqual(count,1)
        self.assertEqual(results[0]["guid"],"keyword-only")

    def test_dated_fallback_preserves_both_date_bounds_and_contact(self):
        scope={"query_from":"2026-11-01T00:00:00+00:00",
               "query_to":"2026-11-07T00:00:00+00:00"}
        calls=[]
        def rest(path,method,body):
            calls.append((path,body))
            if path=="rpc/mm_hybrid_answer_search":
                self.assertEqual(body["contact_filter"],"Alex")
                raise ValueError("Upstream request failed: 404")
            self.assertEqual(path,"rpc/mm_answer_search_dated")
            self.assertEqual(body["contact_filter"],"Alex")
            self.assertEqual(body["sent_after"],scope["query_from"])
            self.assertEqual(body["sent_before"],scope["query_to"])
            return [msg("safely-filtered")]
        hits,mode,count=query_candidates(rest,"[0.1]","party","Alex",scope)
        self.assertEqual([p for p,_ in calls],
                         ["rpc/mm_hybrid_answer_search","rpc/mm_answer_search_dated"])
        self.assertEqual(mode,"semantic_fallback")
        self.assertEqual(hits[0]["guid"],"safely-filtered")

    def test_unfiltered_fallback_and_contact_refusal(self):
        calls=[]
        def rest(path,method,body):
            calls.append(path)
            if path in ("rpc/mm_hybrid_answer_search","rpc/mm_answer_search"):
                raise ValueError("Upstream request failed: 404")
            self.assertEqual(path,"rpc/mm_semantic_search")
            return [msg("old-search")]
        hits,mode,count=query_candidates(rest,"[0.1]","dinner","",None)
        self.assertEqual(mode,"semantic_fallback")
        self.assertEqual(len(hits),1)
        self.assertEqual(calls[-1],"rpc/mm_semantic_search")
        calls.clear()
        with self.assertRaises(ValueError):
            query_candidates(rest,"[0.1]","dinner","Alex",None)
        self.assertNotIn("rpc/mm_semantic_search",calls)

if __name__ == "__main__":
    unittest.main()
