import assert from 'node:assert/strict';
import test from 'node:test';
import {createChatController} from '../../web/chat/controller.mjs';
import {historyBefore} from '../../web/chat/state.mjs';

const response=(answer='A verified answer',extra={})=>({answer,sources:[],...extra});
function deferred(){let resolve,reject;const promise=new Promise((yes,no)=>{resolve=yes;reject=no;});return {promise,resolve,reject};}
function harness(request){const events=[];const controller=createChatController({request,onChange:(state,event)=>events.push({state,event}),timezone:()=> 'America/Denver'});return {controller,events};}

test('question appears immediately and one request runs at a time',async()=>{
 const pending=deferred();let calls=0;
 const {controller,events}=harness(()=>{calls++;return pending.promise;});
 assert.equal(controller.submit('First question'),true);
 assert.equal(events[0].state.turns[0].question,'First question');
 assert.equal(events[0].state.turns[0].status,'pending');
 assert.equal(controller.submit('Duplicate click'),false);assert.equal(calls,1);
 pending.resolve(response());await controller.whenIdle();
 assert.equal(controller.snapshot().turns[0].status,'complete');
});

test('visible conversation is retained while API context is bounded and signed',async()=>{
 const payloads=[];
 const {controller}=harness(async payload=>{payloads.push(payload);return response('Answer',{request_state:'signed-'+payload.question,sources:[{guid:'source-'+payload.question}]});});
 for(let i=0;i<9;i++){controller.submit('Question '+i);await controller.whenIdle();}
 assert.equal(controller.snapshot().turns.length,9);
 assert.deepEqual(payloads[8].history.map(turn=>turn.question),['Question 0','Question 6','Question 7']);
 assert.equal(payloads[8].history.at(-1).request_state,'signed-Question 7');
 assert.deepEqual(payloads[8].history.at(-1).source_guids,['source-Question 7']);
 assert.equal(payloads[8].consent,true);assert.equal(payloads[8].contact,'');
});

test('failed request retries in place without duplicating a question or dropping the prior answer',async()=>{
 let attempts=0;const payloads=[];
 const {controller}=harness(async payload=>{payloads.push(payload);if(++attempts===2)throw new Error('Temporary failure');return response();});
 controller.submit('Original question');await controller.whenIdle();
 controller.submit('Follow-up question');await controller.whenIdle();
 const failed=controller.snapshot().turns.at(-1);
 assert.equal(failed.question,'Follow-up question');assert.equal(failed.status,'error');
 assert.equal(controller.snapshot().turns[0].status,'complete');
 controller.retry(failed.id);await controller.whenIdle();
 assert.equal(controller.snapshot().turns.length,2);
 assert.deepEqual(payloads[1],payloads[2]);
});

test('new conversation discards an in-flight result and cannot unlock a newer request',async()=>{
 const old=deferred(),fresh=deferred();let calls=0;
 const {controller}=harness(()=>++calls===1?old.promise:fresh.promise);
 controller.submit('Old question');const oldOperation=controller.whenIdle();controller.clear();
 controller.submit('New question');old.resolve(response('Private old answer'));await oldOperation;
 assert.equal(controller.snapshot().busy,true);
 assert.equal(controller.snapshot().turns.length,1);
 assert.equal(controller.snapshot().turns[0].response,null);
 fresh.resolve(response('New answer'));await controller.whenIdle();
 assert.equal(controller.snapshot().turns[0].response.answer,'New answer');
});

test('contact selection replaces the right answer and excludes that unresolved turn from history',async()=>{
 const choice={candidate_key:'verified-contact',label:'Alex'};const payloads=[];
 const {controller}=harness(async payload=>{payloads.push(payload);return payload.selected_contact_key?response('Resolved'):response('Choose a contact',{contact_choices:[choice],retrieval_mode:'contact_resolution'});});
 controller.submit('Analyze Alex');await controller.whenIdle();const id=controller.snapshot().turns[0].id;
 assert.equal(controller.choose(id,choice),true);await controller.whenIdle();
 assert.equal(controller.snapshot().turns.length,1);
 assert.equal(payloads[1].selected_contact_key,'verified-contact');assert.deepEqual(payloads[1].history,[]);
 controller.submit('New topic');await controller.whenIdle();
 assert.equal(controller.choose(id,choice),false);
});

test('ranking and chronological selections preserve their separate backend contracts',async()=>{
 for(const [mode,choice,extra,expected] of [
  ['rank_contact_choice',{candidate_key:'rank-person'},{rank_selection_target:'second',rank_selected:{first:'first-person'}},{rank_selected:{first:'first-person',second:'rank-person'}}],
  ['chronological',{candidate_guid:'message-guid'},{},{selected_sender_guid:'message-guid'}],
 ]){
  const payloads=[];const {controller}=harness(async payload=>{payloads.push(payload);return response('Select',{contact_choices:[choice],retrieval_mode:mode,...extra});});
  controller.submit('Who texted me?');await controller.whenIdle();controller.choose(controller.snapshot().turns[0].id,choice);await controller.whenIdle();
  for(const [key,value] of Object.entries(expected))assert.deepEqual(payloads[1][key],value);
 }
});

test('invalid questions and incomplete responses fail without creating false successful history',async()=>{
 let count=0;const {controller}=harness(async()=>{count++;return {sources:[]};});
 assert.equal(controller.submit('  '),false);assert.equal(count,0);
 assert.equal(controller.submit('x'.repeat(501)),false);
 controller.submit('Valid question');await controller.whenIdle();
 assert.equal(controller.snapshot().turns[0].status,'error');
 assert.deepEqual(historyBefore(controller.snapshot().turns,-1),[]);
});
