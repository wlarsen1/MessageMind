import unittest
from tests.evaluation.model_pilot import cost, PilotTransport, SOL


class ModelPilotTests(unittest.TestCase):
    def test_sol_cache_writes_and_reasoning_are_not_double_counted(self):
        usage=dict(input_tokens=12000,output_tokens=1000,
            input_tokens_details=dict(cached_tokens=4000,cache_write_tokens=7000,
                cache_write_tokens_details=dict(ttl_30m_tokens=3000,ttl_12h_tokens=4000)),
            output_tokens_details=dict(reasoning_tokens=800))
        self.assertAlmostEqual(cost(usage,SOL),.0399)
        self.assertIsNone(cost(dict(input_tokens=2,output_tokens=1,input_tokens_details={}),SOL))
        self.assertAlmostEqual(cost(dict(prompt_tokens=1000,completion_tokens=100,prompt_tokens_details=dict(cached_tokens=400)),'gpt-4.1'),.0022)

    def test_response_adapter_preserves_schema_tools_and_encrypted_tool_reasoning(self):
        sent=[]
        reasoning=dict(type='reasoning',id='r1',summary=[],encrypted_content='ciphertext')
        function=dict(type='function_call',id='fc1',call_id='c1',name='lookup',arguments='{}',status='completed')
        raw=dict(status='completed',output=[reasoning,function],usage={})
        def send(*args):sent.append(args);return raw
        transport=PilotTransport(SOL,send)
        payload=dict(model=SOL,messages=[dict(role='system',content='Rules'),dict(role='user',content='Question')],
            response_format=dict(type='json_schema',json_schema=dict(name='example',strict=True,schema={'type':'object'})),
            tools=[dict(type='function',function=dict(name='lookup',parameters={'type':'object'},strict=True))],tool_choice='required')
        result=transport('old',data=payload)
        self.assertEqual(result['choices'][0]['message']['tool_calls'][0]['id'],'c1')
        request=sent[0][2]
        self.assertFalse(request['store']);self.assertNotIn('temperature',request)
        self.assertEqual(request['input'][0]['role'],'developer')
        self.assertEqual(request['tools'][0]['name'],'lookup')
        payload['messages'] += [result['choices'][0]['message'],dict(role='tool',tool_call_id='c1',content='{}')]
        transport('old',data=payload)
        replay=sent[1][2]['input']
        self.assertEqual(replay[2:4],[reasoning,function])
        self.assertEqual(replay[4]['call_id'],'c1')

    def test_incomplete_response_cannot_execute_partial_tool_arguments(self):
        transport=PilotTransport(SOL,lambda *args:dict(status='incomplete',output=[dict(type='function_call',call_id='c1',name='lookup',arguments='{')],usage={}))
        result=transport('old',data=dict(messages=[],response_format={'json_schema':{}}))
        self.assertNotIn('tool_calls',result['choices'][0]['message'])


    def test_unrecognized_or_malformed_billing_data_is_never_treated_as_a_known_price(self):
        self.assertIsNone(cost({'prompt_tokens':1,'completion_tokens':1,'prompt_tokens_details':{'cached_tokens':0}},'unknown'))
        self.assertIsNone(cost({'input_tokens':1,'output_tokens':1,'input_tokens_details':['bad']},SOL))
        self.assertIsNone(cost({'input_tokens':1,'output_tokens':1,'input_tokens_details':{'cached_tokens':2,'cache_write_tokens':0}},SOL))
        self.assertIsNone(cost({'input_tokens':1,'output_tokens':1,'input_tokens_details':{'cached_tokens':0,'cache_write_tokens':1,'cache_write_tokens_details':[]}},SOL))
