"""Synthetic regression checks: full-window counts, date boundaries and group safety."""
import unittest
from datetime import datetime, timezone
from urllib.parse import parse_qs, urlsplit
from zoneinfo import ZoneInfo
from flask import Flask
from server.retrieval.activity_router import route_activity, bounds, activity_answer
from server.ai.ai_answers import register_answer

MST=ZoneInfo("America/Denver")
PETER={"guid":"peter-nov8","timestamp":"2026-11-09T06:56:00+00:00",
       "direction":"Sent","sender":"Me","contact_name":"Peter Fredenberg",
       "conversation":"Peter Fredenberg","chat_kind":"direct",
       "body":"Okay awesome thanks"}
MOM={"guid":"mom-nov8","timestamp":"2026-11-09T02:00:00+00:00",
     "direction":"Received","sender":"+12085550100","contact_name":"Mom",
     "conversation":"Mom","chat_kind":"direct","body":"How are you?"}
GROUP={"guid":"spotify-group","timestamp":"2026-11-09T03:00:00+00:00",
       "direction":"Received","sender":"+12085550200","contact_name":"Lydia",
       "conversation":"Spotify 🎧","chat_kind":"group","body":"Group activity"}
UNKNOWN={"guid":"unknown","timestamp":"2026-11-09T04:00:00+00:00",
         "direction":"Received","sender":"+12085550999","contact_name":"?",
         "conversation":"Maybe group","chat_kind":"unknown","body":"Unknown"}

def fake_rest(rows, calls):
    def rest(path,method="GET",data=None):
        calls.append((path,method))
        if not path.startswith("messages?"):
            raise AssertionError("No semantic/OpenAI calls: "+path)
        q=parse_qs(urlsplit("https://example.invalid/"+path).query)
        if "guid" in q:
            guid=q["guid"][0].removeprefix("eq.")
            return [r for r in rows if r["guid"]==guid]
        starts=[x[4:] for x in q["timestamp"] if x.startswith("gte.")]
        ends=[x[3:] for x in q["timestamp"] if x.startswith("lt.")]
        assert starts and ends, q
        start=datetime.fromisoformat(starts[0])
        end=datetime.fromisoformat(ends[0])
        filtered=[r for r in rows if start<=datetime.fromisoformat(r["timestamp"])<end]
        filtered.sort(key=lambda r:(r["timestamp"],r["guid"]))
        offset=int(q.get("offset",["0"])[0])
        limit=int(q.get("limit",["500"])[0])
        return [{k:v for k,v in r.items() if k!="body"} for r in filtered[offset:offset+limit]]
    return rest

class ActivityRouterTests(unittest.TestCase):
    def setUp(self):
        # These tests isolate the legacy route behavior; alias integration is
        # exercised separately in test_contact_resolution_integration.py.
        from unittest.mock import patch
        resolver=patch("server.ai.legacy_answers.resolve",return_value=(None,[]))
        resolver.start()
        self.addCleanup(resolver.stop)

    def test_route_specific_phrasings(self):
        questions={
            "Did I not talk to Peter yesterday?":"presence",
            "Did I text Peter yesterday?":"presence",
            "Did Peter text me yesterday?":"presence",
            "Did I message Peter on November 8, 2026?":"presence",
            "How many people did I talk to yesterday?":"count_people",
            "I only talked to two people yesterday?":"count_people",
            "Who did I text yesterday?":"list_people",
            "What group chats did I text in yesterday?":"groups",
        }
        for q,kind in questions.items():
            with self.subTest(q=q):
                intent=route_activity(q)
                self.assertIsNotNone(intent,q)
                self.assertEqual(intent["kind"],kind)
        self.assertEqual(route_activity("Did I text Peter yesterday?")["direction"],"sent")
        self.assertEqual(route_activity("Did Peter text me yesterday?")["direction"],"received")
        self.assertEqual(route_activity("Did I not talk to Peter yesterday?")["direction"],"total")
        self.assertEqual(route_activity("How many messages did Peter send yesterday?")["direction"],"received")
        self.assertIsNone(route_activity("Why did I text Peter yesterday?"))
        self.assertIsNone(route_activity("What did Peter say yesterday?"))
        self.assertIsNone(route_activity("Did I text Peter?"))  # no date

    def test_mountain_time_includes_late_night_november_8(self):
        now=datetime(2026,11,9,16,tzinfo=timezone.utc)
        start,end,label=bounds("Did I talk to Peter yesterday?",MST,now)
        self.assertEqual(start,"2026-11-08T07:00:00+00:00")
        self.assertEqual(end,"2026-11-09T07:00:00+00:00")
        self.assertEqual(label,"November 8, 2026")
        self.assertTrue(start<=PETER["timestamp"]<end)

    def test_peter_is_detected_with_source_not_silent_no(self):
        calls=[]
        rest=fake_rest([PETER,MOM,GROUP,UNKNOWN],calls)
        question="Did I not talk to Peter on November 8, 2026?"
        answer=activity_answer(rest,question,"",MST,route_activity(question))
        self.assertIn("Yes.",answer["answer"])
        self.assertIn("Peter Fredenberg",answer["answer"])
        self.assertIn("1 sent",answer["answer"])
        self.assertEqual(answer["sources"][0]["guid"],"peter-nov8")
        self.assertEqual(answer["activity"]["groups"],1)
        self.assertEqual(answer["activity"]["unclassified"],1)
        self.assertTrue(all(x[0].startswith("messages?") for x in calls))

    def test_sent_is_not_mistaken_for_received(self):
        calls=[]
        rest=fake_rest([PETER],calls)
        q="Did Peter text me on November 8, 2026?"
        result=activity_answer(rest,q,"",MST,route_activity(q))
        self.assertIn("no received",result["answer"])
        self.assertEqual(result["sources"],[])

    def test_group_does_not_count_as_individual(self):
        calls=[]
        rest=fake_rest([PETER,MOM,GROUP,UNKNOWN],calls)
        question="How many people did I talk to on November 8, 2026?"
        answer=activity_answer(rest,question,"",MST,route_activity(question))
        self.assertEqual(answer["activity"]["direct_identities"],2)
        self.assertEqual(answer["activity"]["groups"],1)
        self.assertIn("2 distinct verified chat identities",answer["answer"])
        self.assertIn("1 group chat(s)",answer["answer"])

    def test_pagination_counts_entire_day(self):
        rows=[dict(PETER,guid="peter-"+str(i)) for i in range(502)]
        calls=[]
        rest=fake_rest(rows,calls)
        q="Did I talk to Peter on November 8, 2026?"
        answer=activity_answer(rest,q,"",MST,route_activity(q))
        self.assertIn("502 verified one-to-one message",answer["answer"])
        scans=[path for path,_ in calls if "offset=" in path]
        self.assertGreaterEqual(len(scans),2)

    def test_end_to_end_answer_skips_ai_embedding(self):
        app=Flask("activity")
        calls=[]
        rest=fake_rest([PETER,MOM,GROUP],calls)
        def forbidden(*args,**kwargs):
            raise AssertionError("Dated activity answer must never use OpenAI")
        register_answer(app,lambda:True,rest,forbidden,forbidden,forbidden)
        result=app.test_client().post("/api/assistant/answer",json={
            "question":"Did I talk to Peter on November 8, 2026?",
            "timezone":"America/Denver","consent":True})
        self.assertEqual(result.status_code,200,result.get_json())
        answer=result.get_json()
        self.assertEqual(answer["retrieval_mode"],"activity")
        self.assertIn("Peter",answer["answer"])
        self.assertEqual(answer["sources"][0]["guid"],"peter-nov8")

if __name__=="__main__":
    unittest.main()
