"""The evaluator must detect incorrect grounding, not merely produce green reports."""
import json
from pathlib import Path
import unittest

from tests.evaluation.run import grade
from tests.evaluation.backend import literal
from tests.evaluation.backend import FixtureBackend


class EvaluationContractTests(unittest.TestCase):
    def test_declared_empty_semantic_adapter_accepts_direct_search_path(self):
        backend=object.__new__(FixtureBackend)
        self.assertEqual(backend.rest('rpc/mm_direct_discussion_search','POST',{}),[])
    def test_corpus_covers_regression_categories_and_followup_transition(self):
        corpus=json.loads((Path(__file__).parent/'evaluation/cases.json').read_text())
        self.assertTrue({'dates','contacts','groups','plans','missing_evidence','paraphrases','followups'} <=
                        {case['category'] for case in corpus['answer_cases']})
        turns=next(c['turns'] for c in corpus['answer_cases'] if c['id']=='moving_followups')
        self.assertEqual(turns[0]['expect']['message_dates'],turns[1]['expect']['message_dates'])
        self.assertNotEqual(turns[1]['expect']['message_dates'],turns[2]['expect']['message_dates'])

    def test_grader_rejects_wrong_window_thread_and_unsupported_location(self):
        result=dict(answer='Seattle',sources=[dict(guid='wrong',ref='M1',chat_guid='family-two',
                    timestamp='2026-11-18T20:00:00Z')],request_dates={},insufficient_evidence=False)
        failures=grade(result,dict(message_dates=dict(start_date='2026-11-01',end_date='2026-11-10'),
                     required_sources=['link'],allowed_threads=['family-one'],excludes=['Seattle'],insufficient=True))
        self.assertEqual(len(failures),6)

    def test_grader_rejects_invalid_refs_and_premature_contact_retrieval(self):
        result=dict(answer='Hello',sources=[dict(guid='x',ref='M1')],
                    insights=[dict(source_ids=['M99'])])
        failures=grade(result,dict(no_sources=True,contact_choices=True))
        self.assertEqual(len(failures),3)

    def test_sql_arguments_remain_literals(self):
        self.assertEqual(literal("don't"),"E'don''t'")
        self.assertEqual(literal(['m1','m2']),"array[E'm1',E'm2']::text[]")
        with self.assertRaises(ValueError):literal({'query':'untrusted'})


if __name__=='__main__':unittest.main()
