"""Offline tests for private, date-aware aggregate Insights.
No real messages, Supabase credentials or OpenAI requests are used.
"""
import unittest
from flask import Flask
from server.api.insights_api import register_insights, parse_filters

DEMO = {
    "total": 14, "sent": 8, "received": 6,
    "first_message": "2026-11-01T13:00:00+00:00",
    "last_message": "2026-11-05T19:00:00+00:00",
    "monthly": [{"month":"2026-11", "total":14,"sent":8,"received":6}],
    "top_chats":[{"label":"Test Group","total":10,"sent":5,"received":5}],
    "top_words_all":[{"word":"the","count":6}],
    "top_words_meaningful":[{"word":"basketball","count":4}],
}

class InsightsTests(unittest.TestCase):
    def test_requires_owner_login(self):
        app=Flask("insights_auth")
        def never(*args,**kwargs):
            raise AssertionError("Database queried without authentication")
        register_insights(app,lambda:False,never)
        r=app.test_client().post("/api/insights",json={})
        self.assertEqual(r.status_code,401)

    def test_validates_input_before_database(self):
        app=Flask("insights_validation")
        def never(*args,**kwargs):
            raise AssertionError("Invalid filter sent to database")
        register_insights(app,lambda:True,never)
        for body in [
            [],
            {"start_date":"not-a-date"},
            {"end_date":"2026-02-30"},
            {"start_date":"2026-11-10","end_date":"2026-11-08"},
            {"timezone":"Definitely/NotATimezone"},
            {"timezone":77},
            {"contact":12},
            {"contact":"a"*101},
            {"contact":"bad"+chr(10)+"contact"},
        ]:
            r=app.test_client().post("/api/insights",json=body)
            self.assertEqual(r.status_code,400,(body,r.get_json()))

    def test_local_dates_convert_to_dst_safe_utc_boundaries(self):
        p=parse_filters({
            "start_date":"2026-10-31","end_date":"2026-11-02",
            "contact":"  Lydia  ","timezone":"America/Denver"
        })
        self.assertEqual(p["p_start"],"2026-10-31T06:00:00+00:00")
        # Daylight saving time ends Nov 1, 2026, so closing Nov 2
        # uses standard time and the UTC offset is one hour later.
        self.assertEqual(p["p_end"],"2026-11-03T07:00:00+00:00")
        self.assertEqual(p["p_contact"],"Lydia")

    def test_auth_request_gets_only_aggregated_metrics(self):
        app=Flask("insights_metrics")
        calls=[]
        def rest(path,method,data):
            calls.append((path,method,data))
            return dict(DEMO,raw_messages=[{"body":"private secret"}],
                        extra_private_field="not for client")
        register_insights(app,lambda:True,rest)
        r=app.test_client().post("/api/insights",json={
            "start_date":"2026-11-01","end_date":"2026-11-05",
            "timezone":"America/Denver","contact":"Test"
        })
        self.assertEqual(r.status_code,200,r.get_json())
        d=r.get_json()
        self.assertEqual(d["total"],14)
        self.assertEqual(d["sent"],8)
        self.assertEqual(d["received"],6)
        self.assertEqual(d["top_words_meaningful"][0]["word"],"basketball")
        self.assertNotIn("raw_messages",d)
        self.assertNotIn("extra_private_field",d)
        self.assertEqual(calls[0][0],"rpc/mm_insights_dashboard")
        self.assertEqual(calls[0][1],"POST")
        self.assertEqual(calls[0][2]["p_contact"],"Test")
        self.assertEqual(d["filters"]["timezone"],"America/Denver")

    def test_empty_results(self):
        app=Flask("insights_empty")
        empty=dict(DEMO,total=0,sent=0,received=0,
                   monthly=[],top_chats=[],top_words_all=[],
                   top_words_meaningful=[],first_message=None,last_message=None)
        register_insights(app,lambda:True,lambda *a,**k:empty)
        r=app.test_client().post("/api/insights",json={"start_date":"2024-01-01"})
        self.assertEqual(r.status_code,200,r.get_json())
        self.assertEqual(r.get_json()["total"],0)
        self.assertEqual(r.get_json()["monthly"],[])

    def test_missing_migration_produces_safe_error(self):
        app=Flask("insights_missing_sql")
        def missing(*a,**k):
            raise ValueError("Upstream request failed: 404")
        register_insights(app,lambda:True,missing)
        r=app.test_client().post("/api/insights",json={})
        self.assertEqual(r.status_code,503,r.get_json())
        self.assertIn("insights_schema.sql",r.get_json()["error"])
        self.assertNotIn("404",r.get_json()["error"])

if __name__=="__main__":
    unittest.main()
