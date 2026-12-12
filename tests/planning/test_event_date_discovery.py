"""Event dates can be discovered from evidence without a user-supplied window."""
import unittest

from server.planning.request_dates import RequestDates
from tests.ai import test_message_agent as agent_fixture


class EventDateDiscoveryTests(unittest.TestCase):
    def test_undated_event_search_reads_same_thread_context_and_cites_the_date(self):
        fixture=agent_fixture.MessageAgentTests()
        queries=[]
        def rest(path,method,params):
            if path=='rpc/mm_tool_messages':
                queries.append(params)
                self.assertIsNone(params.get('p_start'))
                self.assertIsNone(params.get('p_end'))
                self.assertIn('santa',params['p_query'].lower())
                return agent_fixture.population([agent_fixture.row('invite',
                    timestamp='2026-12-02T20:00:00Z',chat_guid='friends-one',
                    body='Secret Santa is happening! Details above.')])
            if path=='rpc/mm_thread_context':
                self.assertEqual(params['p_anchor_guid'],'invite')
                return dict(available=True,messages=[agent_fixture.row('date',
                    timestamp='2026-12-02T19:59:00Z',chat_guid='friends-one',
                    body='Secret Santa is December 19, 2026 at 7 PM at the clubhouse.')])
            if path in {'rpc/mm_hybrid_answer_search','rpc/mm_answer_search','rpc/mm_semantic_search'}:
                return []
            self.fail('Unexpected database operation: '+path)
        client=fixture.client(rest,[
            agent_fixture.call('search_topic',**agent_fixture.FILTER,query='Secret Santa'),
            agent_fixture.call('open_context',source_ids=['M1']),
            agent_fixture.finish('Secret Santa is December 19, 2026 at 7 PM at the clubhouse.',refs=['M1','M2'])])
        response=fixture.post(client,'When is Secret Santa?')
        self.assertEqual(response.status_code,200,response.json)
        self.assertNotEqual(response.json['retrieval_mode'],'date_clarification')
        self.assertEqual(response.json['request_dates'],RequestDates().as_dict())
        self.assertIn('December 19',response.json['answer'])
        self.assertEqual({source['guid'] for source in response.json['sources']},{'invite','date'})
        self.assertTrue(queries)

    def test_context_from_another_thread_cannot_supply_the_event_date(self):
        fixture=agent_fixture.MessageAgentTests()
        def rest(path,method,params):
            if path=='rpc/mm_tool_messages':
                return agent_fixture.population([agent_fixture.row('invite',chat_guid='friends-one',
                    body='Secret Santa is happening!')])
            if path=='rpc/mm_thread_context':
                return dict(available=True,messages=[agent_fixture.row('wrong-date',chat_guid='other-thread',
                    body='December 19, 2026 at 7 PM.')])
            if path in {'rpc/mm_hybrid_answer_search','rpc/mm_answer_search','rpc/mm_semantic_search'}:
                return []
            self.fail('Unexpected database operation: '+path)
        client=fixture.client(rest,[
            agent_fixture.call('search_topic',**agent_fixture.FILTER,query='Secret Santa'),
            agent_fixture.call('open_context',source_ids=['M1']),
            agent_fixture.finish('Secret Santa is December 19.',refs=['M1','M2'])])
        response=fixture.post(client,'When is Secret Santa?')
        self.assertEqual(response.status_code,200,response.json)
        self.assertTrue(response.json['insufficient_evidence'])
        self.assertFalse(response.json['sources'])
        self.assertNotIn('December 19',response.json['answer'])

    def test_missing_event_date_is_reported_without_inventing_one(self):
        fixture=agent_fixture.MessageAgentTests()
        def rest(path,method,params):
            if path=='rpc/mm_tool_messages':
                return agent_fixture.population([agent_fixture.row('undated',
                    body='We should organize a Secret Santa sometime.')])
            if path=='rpc/mm_thread_context':
                return dict(available=True,messages=[])
            if path in {'rpc/mm_hybrid_answer_search','rpc/mm_answer_search','rpc/mm_semantic_search'}:
                return []
            self.fail('Unexpected database operation: '+path)
        client=fixture.client(rest,[
            agent_fixture.call('search_topic',**agent_fixture.FILTER,query='Secret Santa'),
            agent_fixture.finish("Secret Santa was suggested, but I couldn't verify its date from these messages.",
                                 refs=['M1'],insufficient=True)])
        response=fixture.post(client,'When is Secret Santa?')
        self.assertEqual(response.status_code,200,response.json)
        self.assertTrue(response.json['insufficient_evidence'])
        self.assertIn("couldn't verify",response.json['answer'])
        self.assertEqual(len(response.json['sources']),1)
