"""Loopback-only visual test server. All API data is fictional; no provider calls.

Run: python3 -m tests.preview_chat
The real Flask asset routes/security headers serve the candidate frontend.
"""
from collections import Counter
from time import sleep
from flask import request, jsonify
from server.api.cloud_server import app
from server.ai.answer_stream import stream_answer
from server.ai.answer_events import publish, progress

attempts=Counter()
sources=[dict(ref='M1',guid='preview-1',conversation='Alex',contact_name='Alex',timestamp='2026-11-27T18:00:00Z',direction='Received',body='Let us meet at 7 on Saturday. I can book the table.'),
         dict(ref='M2',guid='preview-2',conversation='Alex',contact_name='Alex',timestamp='2026-11-27T18:02:00Z',direction='Sent',body='Sounds good. I will arrange the ride.')]

@app.before_request
def synthetic_api():
    if not request.path.startswith('/api/'):
        return None
    if request.path=='/api/login':
        return jsonify(access_token='synthetic-preview-only')
    if request.path=='/api/semantic/status':
        return jsonify(indexed=2,total_messages=2,indexing_cap=2,background_enabled=False,configured=False)
    if request.path=='/api/conversation/page':
        return jsonify(messages=sources,page_size=20)
    if request.path!='/api/assistant/answer':
        return jsonify(error='This loopback preview has no live data.'),400
    data=request.get_json() or {}
    question=data.get('question','')
    attempts[question]+=1
    if 'slow' in question.lower():sleep(4)
    else:sleep(.6)
    if 'retry' in question.lower() and attempts[question]==1:
        return jsonify(error='Synthetic temporary failure. Please retry.'),503
    if 'contact' in question.lower() and not data.get('selected_contact_key'):
        return jsonify(answer='Which Alex did you mean?',retrieval_mode='contact_resolution',sources=[],insufficient_evidence=True,
                       contact_choices=[dict(candidate_key='preview-alex',label='Alex Morgan'),dict(candidate_key='preview-other',label='Alex Jordan')])
    answer='You agreed to meet at 7:00 PM on Saturday. Alex will book a table, and you will arrange the ride.'
    insights=[dict(text='You agreed to meet at 7:00 PM on Saturday.',source_ids=['M1']),
              dict(text='Alex will book a table, and you will arrange the ride.',source_ids=['M1','M2'])]
    if 'long' in question.lower():
        paragraph='This fictional example checks a long answer. It stays inside the message viewport while the composer remains available. '
        insights=[dict(text=paragraph*8,source_ids=['M1']) for _ in range(5)]
        answer='\n'.join(item['text'] for item in insights)
    result=dict(answer=answer,retrieval_mode='message_tools',request_state='synthetic-state',sources=sources,
        insights=insights,
        evidence_coverage=dict(message_count=12,first_date='2026-11-25',last_date='2026-11-27'),
        scope_notice='One-to-one messages with Alex. Preview data only.')
    result['search_trace']=dict(version=1,status='complete',stage='verifying',timezone='America/Denver',
        dates=dict(message_dates=None,event_dates=None),date_status='planned',identity_resolved=True,
        subjects=[dict(target='C1',name='Alex',scope='direct',direction='either')],
        strategy='investigate',resolutions=[dict(kind='person',reference='Alex',status='resolved',
            candidates=[dict(name='Alex',target='C1')])],
        evidence=[dict(ref=source['ref'],message_id=source['guid'],chat_id='synthetic-alex-thread',
            conversation='Alex',timestamp=source['timestamp'],direction=source['direction'],cited=True,context_only=False) for source in sources],
        searches=[dict(kind='read',scope='direct',target='C1',direction='either',returned=2,total_count=2,query_present=False)],
        events=[dict(stage='searching',operation='read_messages',status='complete',new_evidence=2)],truncated=False)
    if request.accept_mimetypes.best=='text/event-stream':
        def fixture_stream():
            progress('searching')
            # Delays are test-fixture latency only; production emits on real work.
            for index,item in enumerate(insights):
                sleep(2 if 'slow' not in question.lower() else 8)
                progress('verifying')
                publish('paragraph',dict(id=index+1,insight=item,
                    sources=[source for source in sources if source['ref'] in item['source_ids']]))
            return result
        return stream_answer(fixture_stream,app.logger)
    return jsonify(**result)

if __name__=='__main__':
    app.run(host='127.0.0.1',port=8765,debug=False)
