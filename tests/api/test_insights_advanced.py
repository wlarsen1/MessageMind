"""Stage 2 aggregate analytics tests. Synthetic counts only; no network."""
import unittest
from flask import Flask
from server.api.insights_api import register_insights

def example():
    return {
        "method":"direction_switch_estimates_v1",
        "hourly":[{"hour":h,"total":2 if h==20 else 0} for h in range(24)],
        "weekdays":[{"day":d,"total":5 if d==6 else 0} for d in range(1,8)],
        "response_times":{
            "my_samples":4,"their_samples":3,
            "my_avg_minutes":12.5,"their_avg_minutes":20.0,
            "my_median_minutes":8.0,"their_median_minutes":17.5
        },
        "conversation_starts":{"by_me":3,"by_others":2},
        "top_initiated_chats":[
            {"label":"Alex","by_me":3,"by_others":2,"total":5}
        ],
        "comparisons":[
            {"slot":"A","label":"Alex","total":10,"sent":6,"received":4,
             "my_avg_minutes":7.0,"my_median_minutes":5.0,"my_samples":3},
            {"slot":"B","label":"Lydia","total":14,"sent":8,"received":6,
             "my_avg_minutes":15.0,"my_median_minutes":12.5,"my_samples":4}
        ]
    }

class AdvancedInsightsTests(unittest.TestCase):
    def test_owner_authorization(self):
        app=Flask("advanced_auth")
        def never(*args,**kwargs):
            raise AssertionError("Unauthenticated user invoked Supabase")
        register_insights(app,lambda:False,never)
        response=app.test_client().post("/api/insights/advanced",json={})
        self.assertEqual(response.status_code,401)

    def test_rejects_bad_contacts_dates_and_timezones(self):
        app=Flask("advanced_input")
        def never(*args,**kwargs):
            raise AssertionError("Invalid input invoked Supabase")
        register_insights(app,lambda:True,never)
        invalid=[
            None,[],{"start_date":"2026-13-01"},
            {"start_date":"2026-11-09","end_date":"2026-11-01"},
            {"timezone":"Not/ARealZone"},
            {"compare_a":"Alex"},
            {"compare_b":"Lydia"},
            {"compare_a":"Alex","compare_b":"alex"},
            {"compare_a":12,"compare_b":"Lydia"},
            {"compare_a":"Alex","compare_b":"x"*101},
            {"compare_a":"Alex"+chr(10),"compare_b":"Lydia"}
        ]
        for item in invalid:
            response=app.test_client().post("/api/insights/advanced",json=item)
            self.assertEqual(response.status_code,400,(item,response.get_json()))

    def test_returns_bounded_aggregate_payload_and_correct_filters(self):
        app=Flask("advanced_counts")
        calls=[]
        def rest(path,method,payload):
            calls.append((path,method,payload))
            return dict(example(),private_messages=[{"body":"secret"}],
                        unrelated_guids=["never-return"])
        register_insights(app,lambda:True,rest)
        payload={
            "start_date":"2026-10-31","end_date":"2026-11-02",
            "timezone":"America/Denver","contact":"family",
            "compare_a":" Alex ","compare_b":" Lydia "
        }
        response=app.test_client().post("/api/insights/advanced",json=payload)
        self.assertEqual(response.status_code,200,response.get_json())
        result=response.get_json()
        self.assertEqual(result["response_times"]["my_median_minutes"],8.0)
        self.assertEqual(result["hourly"][20]["total"],2)
        self.assertEqual(result["weekdays"][5]["total"],5)
        self.assertEqual(result["conversation_starts"]["by_me"],3)
        self.assertEqual(len(result["comparisons"]),2)
        self.assertEqual(result["comparisons"][0]["label"],"Alex")
        self.assertNotIn("private_messages",result)
        self.assertNotIn("unrelated_guids",result)
        self.assertNotIn("secret",str(result))
        self.assertEqual(calls[0][0],"rpc/mm_insights_advanced")
        self.assertEqual(calls[0][1],"POST")
        p=calls[0][2]
        self.assertEqual(p["p_contact"],"family")
        self.assertEqual(p["p_compare_a"],"Alex")
        self.assertEqual(p["p_compare_b"],"Lydia")
        self.assertEqual(p["p_start"],"2026-10-31T06:00:00+00:00")
        self.assertEqual(p["p_end"],"2026-11-03T07:00:00+00:00")

    def test_zero_response_samples_are_not_presented_as_zero_minutes(self):
        app=Flask("advanced_no_replies")
        row=example()
        row["response_times"]={
            "my_samples":0,"their_samples":0,
            "my_avg_minutes":None,"my_median_minutes":None,
            "their_avg_minutes":None,"their_median_minutes":None
        }
        row["top_initiated_chats"]=[]
        row["comparisons"]=[]
        register_insights(app,lambda:True,lambda *a,**k:row)
        response=app.test_client().post("/api/insights/advanced",json={})
        self.assertEqual(response.status_code,200,response.get_json())
        self.assertIsNone(response.get_json()["response_times"]["my_avg_minutes"])
        self.assertEqual(response.get_json()["conversation_starts"]["by_others"],2)

    def test_malformed_rpc_output_is_rejected(self):
        app=Flask("advanced_buckets")
        row=example()
        row["hourly"]=row["hourly"][:-1]
        register_insights(app,lambda:True,lambda *a,**k:row)
        response=app.test_client().post("/api/insights/advanced",json={})
        self.assertEqual(response.status_code,503)
        self.assertIn("Invalid",response.get_json()["error"])

    def test_uninstalled_rpc_returns_clear_safe_error(self):
        app=Flask("advanced_missing_sql")
        def fails(*args,**kwargs):
            raise ValueError("Upstream request failed: 404")
        register_insights(app,lambda:True,fails)
        response=app.test_client().post("/api/insights/advanced",json={})
        self.assertEqual(response.status_code,503,response.get_json())
        self.assertIn("insights_advanced_schema.sql",response.get_json()["error"])
        self.assertNotIn("404",response.get_json()["error"])

if __name__=="__main__":
    unittest.main()
