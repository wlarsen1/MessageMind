"""Synthetic Flask-route tests for all contact-aware answer modes."""
import unittest
from flask import Flask
from server.ai.ai_answers import register_answer

DIRECTORY={
    "contacts":[
        {"key":"phone:18015550101","address":"phone:18015550101",
         "names":[["Treyden Hall"]],"labels":[["Treyden Hall"]],
         "latest":"2026-11-09T06:00:00Z"},
        {"key":"phone:18015550202","address":"phone:18015550202",
         "names":[["Robert Wilson"]],"labels":[["Robert Wilson"]],
         "latest":"2026-11-08T08:00:00Z"},
        {"key":"phone:18015550303","address":"phone:18015550303",
         "names":[["Alex Smith"]],"labels":[["Alex Smith"]],
         "latest":"2026-11-08T08:00:00Z"},
        {"key":"phone:18015550404","address":"phone:18015550404",
         "names":[["Alex Jones"]],"labels":[["Alex Jones"]],
         "latest":"2026-11-08T08:00:00Z"}
    ],"identity_count":4,"ambiguous_threads":0
}

class IntegrationTests(unittest.TestCase):
    def setUp(self):
        self.calls=[]
        def rest(path,method="GET",payload=None):
            self.calls.append((path,payload))
            if path=="rpc/mm_contact_directory":
                return DIRECTORY
            if path=="rpc/mm_message_extrema":
                self.assertIn(payload["p_contact"],("+18015550101","+18015550303"))
                trey=payload["p_contact"]=="+18015550101"
                name="Treyden Hall" if trey else "Alex Smith"
                return {
                    "candidates":[{"guid":"real-guid-treyden" if trey else "alex-example",
                        "timestamp":"2026-11-08T23:00:00+00:00",
                        "direction":"Received","sender":payload["p_contact"],
                        "contact_name":name,"conversation":name,
                        "display_name":name,
                        "body":"A long synthetic message", "characters":24,"words":4}],
                    "candidate_count":1,"ambiguous_threads":0,
                    "unclassified_matching":0}
            if path=="rpc/mm_direct_contact_statistics":
                self.assertEqual(payload["p_contact"],"+18015550202")
                return {"candidates":[{"label":"Robert Wilson",
                    "total":10,"sent":6,"received":4}],"candidate_count":1,
                    "ambiguous_threads":0,"unclassified_matching":0}
            if path=="rpc/mm_semantic_status":
                return {"indexed":10,"total_messages":10}
            raise AssertionError("Unexpected DB endpoint: "+path)
        def forbidden(*args,**kwargs):
            raise AssertionError("Exact contact query should not call OpenAI")
        app=Flask("contact-resolution-integration")
        register_answer(app,lambda:True,rest,forbidden,forbidden,forbidden)
        self.client=app.test_client()

    def ask(self,question,**extra):
        r=self.client.post("/api/assistant/answer",json={
            "question":question,"consent":True,
            "timezone":"America/Denver",**extra})
        self.assertEqual(r.status_code,200,r.get_json())
        return r.get_json()

    def test_trey_is_longest_received_for_treyden(self):
        result=self.ask("What's the longest message I have from Trey?")
        self.assertEqual(result["retrieval_mode"],"extrema")
        self.assertIn("Treyden Hall",result["answer"])
        self.assertEqual(result["sources"][0]["guid"],"real-guid-treyden")

    def test_bob_requires_confirmation_before_statistics(self):
        question="How many messages have I exchanged with Bob?"
        result=self.ask(question)
        self.assertEqual(result["retrieval_mode"],"contact_resolution")
        self.assertIn("possible nickname match",result["answer"])
        self.assertFalse(any(path=="rpc/mm_direct_contact_statistics" for path,_ in self.calls))
        result=self.ask(question,selected_contact_key="phone:18015550202")
        self.assertEqual(result["retrieval_mode"],"statistics")
        self.assertIn("Robert Wilson",result["answer"])
        self.assertIn("10",result["answer"])

    def test_number_identification_is_not_a_dated_ai_followup(self):
        result=self.ask("Who does this phone number belong to: 8015550101?")
        self.assertEqual(result["retrieval_mode"],"contact_resolution")
        self.assertIn("Treyden Hall",result["answer"])
        self.assertIsNone(result["date_scope"])

    def test_alex_needs_user_selection(self):
        result=self.ask("What's the longest message from Alex?")
        self.assertEqual(result["retrieval_mode"],"contact_resolution")
        self.assertEqual(len(result["contact_choices"]),2)
        self.assertFalse(any(path=="rpc/mm_message_extrema" for path,_ in self.calls))
        # Selection is always revalidated against fresh current identities.
        selected=self.ask("What's the longest message from Alex?",
                          selected_contact_key="phone:18015550303")
        self.assertEqual(selected["retrieval_mode"],"extrema")
        self.assertIn("Alex Smith",selected["answer"])
        self.assertTrue(any(path=="rpc/mm_message_extrema" and
                            payload["p_contact"]=="+18015550303"
                            for path,payload in self.calls))

if __name__=="__main__":
    unittest.main()
