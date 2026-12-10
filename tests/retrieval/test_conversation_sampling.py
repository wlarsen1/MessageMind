"""Server-owned sampling covers history without relaxing scope or date bounds."""
from datetime import date, datetime, timezone
import unittest
import json
from zoneinfo import ZoneInfo

from server.retrieval.conversation_sampling import sample_conversations
from server.ai.message_tools import MessageTools
from server.planning.request_dates import DateWindow, RequestDates
from server.planning.request_plan import SubjectPlan

IDENTITY = 'phone:18015550020'


def message(index, year=2023, day=1):
    return dict(guid='overview-'+str(index),timestamp=f'{year}-01-{day:02}T18:00:00Z',
        direction='Received' if index%2 else 'Sent',sender='+18015550020',contact_name='Rowan',
        conversation='Rowan',body='Synthetic exchange '+str(index),chat_guid='rowan-direct',
        chat_kind='direct',verified_identity=IDENTITY)


class ConversationSamplingTests(unittest.TestCase):
    def setUp(self):
        self.rows=[message(year*12+day,2023+year,day+1) for year in range(4) for day in range(12)]
        self.queries=[]
        self.identities={IDENTITY:"Rowan"}

    def rest(self,path,method='POST',params=None):
        if path.endswith('groups'):return dict(groups=[])
        if path.endswith('directory'):
            return dict(identity_count=len(self.identities),contacts=[dict(key=key,address=key,
                names=[name],labels=[name],latest=None) for key,name in self.identities.items()])
        self.assertEqual(path,'rpc/mm_tool_messages')
        self.queries.append(params)
        self.assertEqual(params['p_scope'],'direct')
        self.assertIn(params['p_identity'],self.identities)
        self.assertEqual(params['p_query'],'')
        self.assertLessEqual(params['p_limit'],12)
        rows=[r for r in self.rows if r['chat_kind']=='direct' and r['verified_identity']==params['p_identity']]
        def stamp(row):return datetime.fromisoformat(row['timestamp'].replace('Z','+00:00'))
        rows=[r for r in rows if (not params.get('p_start') or stamp(r)>=datetime.fromisoformat(params['p_start']))
              and (not params.get('p_end') or stamp(r)<datetime.fromisoformat(params['p_end']))
              and (params['p_direction']=='either' or r['direction']==params['p_direction'])]
        rows.sort(key=lambda row:row['guid'])
        rows.sort(key=stamp,reverse=params['p_order']=='newest')
        return dict(total_count=len(rows),sent=sum(r['direction']=='Sent' for r in rows),
                    received=sum(r['direction']=='Received' for r in rows),
                    messages=rows[params['p_offset']:params['p_offset']+params['p_limit']])

    def tools(self,dates=None,direction='either'):
        tools=MessageTools(self.rest,None,ZoneInfo('UTC'),request_dates=dates)
        self.assertTrue(tools.bind_subjects([SubjectPlan('direct','Rowan',direction)]))
        return tools

    def test_samples_early_middle_and_recent_periods_with_bounded_queries(self):
        tools=self.tools()
        result=sample_conversations(tools)[0]
        summary=result['coverage']
        self.assertEqual((summary['population_count'],summary['sampled_count']),(48,24))
        self.assertFalse(summary['complete'])
        self.assertEqual({row['timestamp'][:4] for row in result['messages']},{'2023','2024','2025','2026'})
        self.assertEqual({row['direction'] for row in result['messages']},{'Sent','Received'})
        self.assertEqual((summary['first_date'],summary['last_date']),('2023-01-01','2026-01-12'))
        self.assertEqual(len(self.queries),6)
        self.assertEqual(result['population_fact']['total_count'],48)

    def test_small_requested_date_population_is_complete_and_never_widened(self):
        tools=self.tools(RequestDates(messages=DateWindow(date(2024,1,1),date(2024,12,31))))
        result=sample_conversations(tools)[0]
        self.assertTrue(result['coverage']['complete'])
        self.assertEqual(len(result['messages']),12)
        self.assertTrue(all(row['timestamp'].startswith('2024') for row in result['messages']))
        self.assertEqual(result['population_fact']['start_date'],'2024-01-01')

    def test_complete_population_larger_than_one_sql_page(self):
        self.rows=self.rows[:20]
        result=sample_conversations(self.tools())[0]
        self.assertTrue(result['coverage']['complete'])
        self.assertEqual(len({r['ref'] for r in result['messages']}),20)
        self.assertIn(12,[query['p_offset'] for query in self.queries])

    def test_dense_identical_timestamp_still_respects_page_limits_and_deduplicates(self):
        self.rows=[message(i) for i in range(40)]
        result=sample_conversations(self.tools())[0]
        self.assertEqual(result['coverage']['sampled_count'],24)
        self.assertEqual(len({row['ref'] for row in result['messages']}),24)

    def test_evidence_byte_limit_preserves_period_breadth_and_reports_actual_count(self):
        self.rows=[{**row,'body':'x'*900,'link_preview_title':'y'*500} for row in self.rows]
        tools=self.tools()
        result=sample_conversations(tools)[0]
        summary=result['coverage']
        self.assertLess(summary['sampled_count'],24)
        self.assertFalse(summary['complete'])
        self.assertEqual(sum(period['sampled_count']>0 for period in summary['periods']),4)
        self.assertEqual(summary['sampled_count'],len(result['messages']))
        self.assertLessEqual(tools.evidence_chars,32000)

    def test_empty_population_is_explicit(self):
        self.rows=[]
        result=sample_conversations(self.tools())[0]
        self.assertEqual(result['coverage']['sampled_count'],0)
        self.assertTrue(result['coverage']['complete'])
        self.assertIsNone(result['coverage']['first_date'])

    def test_direction_and_direct_scope_exclude_other_populations(self):
        self.rows.append({**message(100,2022), 'chat_kind':'group','chat_guid':'decoy'})
        tools=self.tools(direction='Received')
        result=sample_conversations(tools)[0]
        self.assertEqual(result['coverage']['population_count'],24)
        self.assertTrue(all(row['direction']=='Received' for row in result['messages']))
        self.assertTrue(all(tools.evidence[row['ref']]['chat_guid']=='rowan-direct' for row in result['messages']))

    def test_overview_is_sampled_before_model_can_choose_only_recent_messages(self):
        from server.ai.message_agent import answer_with_tools
        seen=[]
        answer=dict(insights=[dict(claim_type='message',text='The sampled exchanges cover older and recent periods.',
                                  source_ids=['M1','M24'],fact_ids=[])],insufficient_evidence=False,clarification='')
        def send(url,method,payload,headers):
            name=payload['response_format']['json_schema']['name']
            if name=='request_dates':value=dict(message_dates=None,event_dates=None,clarification='')
            elif name=='research_references':value=dict(names=['Rowan'])
            elif name=='research_population':value=dict(population='subjects',subject_ids=['I0'])
            elif name=='research_subject_scopes':
                value=dict(S0=dict(scope='one_to_one_exchange',direction='both_sides'))
            elif name=='research_evidence_strategy':value=dict(mode='conversation_overview')
            else:
                data=json.loads(payload['messages'][-1]['content'])
                seen.append(data)
                self.assertGreater(len(self.queries),0)
                self.assertNotEqual(payload.get('tool_choice'),'required')
                value=answer
            return {'choices':[{'message':{'content':json.dumps(value)}}]}
        result=answer_with_tools('Analyze my conversation with Rowan',[],ZoneInfo('UTC'),self.rest,send,
                                None,'synthetic-secret','synthetic-model')
        self.assertEqual(len(result['sampling_coverage']),1)
        self.assertEqual(result['sampling_coverage'][0]['sampled_count'],24)
        self.assertEqual(len(seen[0]['history_overview_samples'][0]['messages']),24)
        self.assertEqual(seen[1]['sampling_coverage'][0]['population_count'],48)

    def test_multiple_subjects_share_one_bounded_sample_budget(self):
        other='phone:18015550021'
        self.identities[other]='Avery'
        self.rows.extend([{**row,'guid':'other-'+row['guid'],'verified_identity':other,
                           'sender':'+18015550021','contact_name':'Avery','conversation':'Avery',
                           'chat_guid':'avery-direct'} for row in list(self.rows)])
        tools=MessageTools(self.rest,None,ZoneInfo('UTC'))
        tools.bind_subjects([SubjectPlan('direct',name,'either') for name in ('Rowan','Avery')])
        samples=sample_conversations(tools)
        self.assertEqual([sample['coverage']['sampled_count'] for sample in samples],[12,12])
        self.assertEqual(len(tools.evidence),24)
        self.assertEqual({sample['coverage']['name'] for sample in samples},{'Rowan','Avery'})

    def test_sampling_requires_a_bound_subject(self):
        with self.assertRaises(ValueError):sample_conversations(MessageTools(self.rest,None,ZoneInfo('UTC')))
