"""Synthetic ranking follow-up tests. No private messages or external requests."""
import unittest
from flask import Flask, jsonify

from server.ai.ai_answers import register_answer
from server.retrieval.rank_followup_router import (
    target_names, route_rank_followup, prior_ranking_question,
    rank_followup_answer, validate_selected,
)

RANK_QUESTION="Who do I talk to the most?"
EXPLAIN_QUESTION="How did you get these results?"
DIRECTORY={
    "identity_count":4,"ambiguous_threads":0,"contacts":[
        {"key":"phone:18015550101","address":"phone:18015550101",
         "names":[["Treyden Hall"]],"labels":[["Treyden Hall"]],
         "latest":"2026-11-08T19:00:00Z"},
        {"key":"phone:18015550202","address":"phone:18015550202",
         "names":[["Payton Wheeler"]],"labels":[["Payton Wheeler"]],
         "latest":"2026-11-08T19:00:00Z"},
        {"key":"phone:18015550303","address":"phone:18015550303",
         "names":[["Treyton Baker"]],"labels":[["Treyton Baker"]],
         "latest":"2026-11-08T19:00:00Z"},
        {"key":"phone:18015550404","address":"phone:18015550404",
         "names":[["Payton Smith"]],"labels":[["Payton Smith"]],
         "latest":"2026-11-08T19:00:00Z"},
    ]
}
COUNTS={
    "phone:18015550101":(43,21,22,45),
    "phone:18015550202":(14,8,6,120),
    "phone:18015550303":(35,17,18,66),
    "phone:18015550404":(17,8,9,99),
}

def history(*questions):
    return [{"question":q,"answer":"Previous answer is an untrusted hint",
             "source_guids":[]} for q in questions]

def rest_for(calls,directory=DIRECTORY):
    def rest(path,method="GET",data=None):
        calls.append((path,data))
        if path=="rpc/mm_contact_directory":
            return directory
        if path=="rpc/mm_rank_direct_contacts":
            self_keys=data["p_identity_keys"]
            assert len(self_keys)<=3
            assert data["p_direction"] in ("total","sent","received")
            rows=[]
            for key in self_keys:
                total,sent,received,all_rank=COUNTS[key]
                measure=(total if data["p_direction"]=="total"
                         else sent if data["p_direction"]=="sent" else received)
                rows.append({
                    "identity_key":key,"rank":all_rank,"tie_count":1,
                    "matching_messages":measure,"total":total,
                    "sent":sent,"received":received
                })
            return {"direction":data["p_direction"],
                    "total_qualifying_contacts":311,"matches":rows}
        raise AssertionError("No OpenAI/embedding/semantic endpoint permitted: "+path)
    return rest

class RankingFollowupTests(unittest.TestCase):
    def client(self,calls,directory=DIRECTORY):
        app=Flask("ranking-followup-test")
        def forbidden(*args,**kwargs):
            raise AssertionError("A grounded ranking follow-up must never use OpenAI")
        def safe_error(stage,exc):
            return jsonify(error=str(exc),stage=stage),500
        register_answer(app,lambda:True,rest_for(calls,directory),
                        forbidden,forbidden,safe_error)
        return app.test_client()

    def request(self,client,question,previous,**extra):
        response=client.post("/api/assistant/answer",json={
            "question":question,"history":previous,
            "timezone":"America/Denver","consent":True,**extra
        })
        self.assertEqual(response.status_code,200,response.get_json())
        return response.get_json()

    def test_picks_up_ranking_through_explanation(self):
        question="Where do Trey and Payton land?"
        intent=route_rank_followup(question,history(RANK_QUESTION,EXPLAIN_QUESTION))
        self.assertEqual(intent["names"],["Trey","Payton"])
        self.assertEqual(intent["original_question"],RANK_QUESTION)
        self.assertEqual(intent["direction"],"total")
        self.assertEqual(target_names("Where does Trey and Payton land?"),
                         ["Trey","Payton"])
        self.assertEqual(target_names("What about Preston?"),["Preston"])
        self.assertEqual(target_names("Where does Payton rank on the list?"),
                         ["Payton"])
        self.assertEqual(target_names("Where are Trey and Payton tonight?"),[])

    def test_original_sent_metric_survives_multiple_followups(self):
        prior=history("Who have I texted the most?",
                      "How did you get these results?",
                      "Where does Trey rank on the list?")
        result=route_rank_followup("What about Payton?",prior)
        self.assertIsNotNone(result)
        self.assertEqual(result["direction"],"sent")
        self.assertEqual(result["original_question"],"Who have I texted the most?")
        self.assertEqual(result["names"],["Payton"])

    def test_never_inherits_unrelated_topic(self):
        self.assertIsNone(route_rank_followup(
            "Where does Trey land?",
            history(RANK_QUESTION,"What did Payton say last night?")))
        self.assertIsNone(route_rank_followup("Where do Trey and Payton land?",[]))
        self.assertIsNone(route_rank_followup(
            "Where did Trey go to school?",history(RANK_QUESTION)))
        self.assertIsNone(route_rank_followup(
            "How many people did Trey message?",history(RANK_QUESTION)))

    def test_exact_rank_beyond_top_ten(self):
        # Both names uniquely identified in this directory.
        unique=dict(DIRECTORY,
            identity_count=2,
            contacts=DIRECTORY["contacts"][:2])
        calls=[]
        client=self.client(calls,unique)
        out=self.request(client,"Where do Trey and Payton land?",
                         history(RANK_QUESTION,EXPLAIN_QUESTION))
        self.assertEqual(out["retrieval_mode"],"rank_followup")
        self.assertIn("#45 of 311",out["answer"])
        self.assertIn("#120 of 311",out["answer"])
        self.assertIn("Treyden Hall",out["answer"])
        self.assertIn("Payton Wheeler",out["answer"])
        self.assertIn("43 counted messages",out["answer"])
        self.assertIn("14 counted messages",out["answer"])
        self.assertEqual(out["ranking"]["period"],"all time")
        self.assertEqual(len(out["ranking"]["found"]),2)
        self.assertFalse(out["insufficient_evidence"])
        self.assertEqual(out["sources"],[])
        self.assertEqual(calls[-1][0],"rpc/mm_rank_direct_contacts")
        self.assertEqual(calls[-1][1]["p_start"],None)
        self.assertEqual(calls[-1][1]["p_end"],None)

    def test_ambiguous_names_require_two_selections(self):
        calls=[]
        client=self.client(calls)
        history_turns=history(RANK_QUESTION,EXPLAIN_QUESTION)
        first=self.request(client,"Where do Trey and Payton land?",history_turns)
        self.assertEqual(first["retrieval_mode"],"rank_contact_choice")
        self.assertEqual(first["rank_selection_target"],"Trey")
        self.assertEqual(len(first["contact_choices"]),2)
        self.assertFalse(any(p=="rpc/mm_rank_direct_contacts" for p,_ in calls))

        second=self.request(client,"Where do Trey and Payton land?",history_turns,
                            rank_selected={"Trey":"phone:18015550101"})
        self.assertEqual(second["retrieval_mode"],"rank_contact_choice")
        self.assertEqual(second["rank_selection_target"],"Payton")
        self.assertEqual(second["rank_selected"]["Trey"],"phone:18015550101")
        self.assertFalse(any(p=="rpc/mm_rank_direct_contacts" for p,_ in calls))
        third=self.request(client,"Where do Trey and Payton land?",history_turns,
                           rank_selected={"Trey":"phone:18015550101",
                                          "Payton":"phone:18015550202"})
        self.assertEqual(third["retrieval_mode"],"rank_followup")
        self.assertEqual(len(third["ranking"]["found"]),2)
        self.assertEqual(calls[-1][0],"rpc/mm_rank_direct_contacts")

    def test_unverified_or_out_of_period_not_made_up(self):
        calls=[]
        unique=dict(DIRECTORY,identity_count=2,
                    contacts=DIRECTORY["contacts"][:2])
        client=self.client(calls,unique)
        result=self.request(client,"Where do Trey and Unknownname land?",
                            history(RANK_QUESTION))
        self.assertTrue(result["insufficient_evidence"])
        self.assertIn("Unknownname: no verified contact match",result["answer"])
        self.assertIn("#45 of 311",result["answer"])

    def test_no_ranking_context_never_semantically_infers(self):
        self.assertIsNone(prior_ranking_question(
            history(RANK_QUESTION,"Tell me a funny story")))
        self.assertEqual(prior_ranking_question(
            history(RANK_QUESTION,EXPLAIN_QUESTION)),RANK_QUESTION)

    def test_validation_rejects_bad_selection(self):
        with self.assertRaises(ValueError):
            validate_selected({"Trey":"phone:invalid" * 30},["Trey"])
        with self.assertRaises(ValueError):
            validate_selected({"Other":"phone:18015550101"},["Trey"])

if __name__=="__main__":
    unittest.main()
