import assert from 'node:assert/strict';
import test from 'node:test';
import {readAnswerStream} from '../../web/chat/transport.mjs';
import {createChatController} from '../../web/chat/controller.mjs';
const source={ref:'M1',guid:'g1',body:'Café'};
const insight={text:'Verified café',source_ids:['M1']};
const response={answer:insight.text,insights:[insight],sources:[source],request_state:'signed'};
const event=(name,data)=>`event: ${name}\r\ndata: ${JSON.stringify(data)}\r\n\r\n`;
function wire(text,size=1){const bytes=new TextEncoder().encode(text);let index=0;return new Response(new ReadableStream({pull(c){if(index>=bytes.length)return c.close();c.enqueue(bytes.slice(index,index+=size));}}),{headers:{'Content-Type':'text/event-stream'}});}
const block=event('paragraph',{id:1,insight,sources:[source]});
test('fragmented UTF8 and CRLF publish one verified block before final signed context',async()=>{
 const partials=[],stages=[];
 const result=await readAnswerStream(wire(': keepalive\r\n\r\n'+event('progress',{stage:'verifying'})+block+event('complete',{response})),{onPartial:p=>partials.push(p),onProgress:s=>stages.push(s)});
 assert.deepEqual(stages,['verifying']);assert.equal(partials.length,1);
 assert.equal(partials[0].sources[0].body,'Café');assert.equal(partials[0].request_state,undefined);
 assert.equal(result.request_state,'signed');
});
test('JSON calculations and contact choices remain compatible',async()=>{
 assert.deepEqual(await readAnswerStream(new Response(JSON.stringify(response),{headers:{'Content-Type':'application/json'}})),response);
});
test('truncated stream retains only approved blocks and never invents completion',async()=>{
 const partials=[];await assert.rejects(readAnswerStream(wire(block),{onPartial:p=>partials.push(p)}),/ended/);
 assert.equal(partials.length,1);
});
test('unknown stages, missing source proofs, duplicate blocks and rewritten finals fail',async()=>{
 for(const text of [event('progress',{stage:'raw_tokens'}),event('paragraph',{id:1,insight,sources:[]}),block+block,
  block+event('complete',{response:{...response,insights:[{...insight,text:'Changed'}]}})]){
  await assert.rejects(readAnswerStream(wire(text)),/complete/);
 }
});
test('provider details from an error frame never become UI text',async()=>{
 await assert.rejects(readAnswerStream(wire(event('error',{message:'SECRET_SENTINEL'}))),error=>!error.message.includes('SECRET_SENTINEL'));
});
test('stop immediately permits retry and stale callbacks cannot overwrite the new attempt',async()=>{
 const operations=[],hooks=[],payloads=[];
 const controller=createChatController({onChange:()=>{},request:(payload,h)=>{payloads.push(payload);hooks.push(h);return new Promise(resolve=>operations.push(resolve));}});
 controller.submit('Analyze messages');const old=controller.whenIdle();
 hooks[0].onPartial({...response,request_state:undefined});controller.stop();
 assert.equal(hooks[0].signal.aborted,true);assert.equal(controller.snapshot().turns[0].status,'stopped');
 controller.retry(1);hooks[0].onPartial({...response,answer:'Stale'});
 operations[0](response);await old;
 assert.equal(controller.snapshot().busy,true);assert.equal(controller.snapshot().turns[0].response,null);
 operations[1](response);await controller.whenIdle();
 assert.equal(controller.snapshot().turns.length,1);
});
test('stopped partials are excluded from future history and clearing aborts retrieval',async()=>{
 const payloads=[],hooks=[];
 const controller=createChatController({onChange:()=>{},request:(payload,h)=>{payloads.push(payload);hooks.push(h);return new Promise(()=>{});}});
 controller.submit('First question');hooks[0].onPartial(response);controller.stop();
 controller.submit('Next question');assert.deepEqual(payloads[1].history,[]);
 controller.clear();assert.equal(hooks[1].signal.aborted,true);hooks[1].onPartial(response);
 assert.equal(controller.snapshot().turns.length,0);
});

test('browser timing measures first DOM insertion separately from complete response receipt',async()=>{
 let now=100,release,hooks;
 const controller=createChatController({clock:()=>now,onChange:(_state,event)=>{if(event.type==='paragraph')now=170;},
  request:(_payload,h)=>{hooks=h;return new Promise(resolve=>release=resolve);}});
 controller.submit('Timed question');now=150;hooks.onPartial(response);
 now=190;hooks.onPartial(response);now=220;release(response);await controller.whenIdle();
 assert.deepEqual(controller.snapshot().turns[0].response.client_performance,{first_paragraph_inserted_ms:70,response_received_ms:120});
});

test('failed stream trace survives in the failed turn and is cleared before retry',async()=>{
 const trace={version:1,status:'failed',failure_stage:'searching',events:[],dates:{},evidence:[]};
 let error;
 try{await readAnswerStream(wire(block+event('error',{message:'PRIVATE_PROVIDER_ERROR',search_trace:trace})));}catch(value){error=value;}
 assert.deepEqual(error.search_trace,trace);assert.ok(!error.message.includes('PRIVATE_PROVIDER_ERROR'));
 let fail=true,payloads=[];
 const controller=createChatController({onChange:()=>{},request:async payload=>{payloads.push(payload);if(fail)throw error;return {...response,search_trace:trace};}});
 controller.submit('Show the messages');await controller.whenIdle();
 assert.deepEqual(controller.snapshot().turns[0].search_trace,trace);
 fail=false;controller.retry(1);assert.equal(controller.snapshot().turns[0].search_trace,null);await controller.whenIdle();
 controller.submit('What happened next?');await controller.whenIdle();
 assert.ok(!JSON.stringify(payloads.at(-1).history).includes('search_trace'));
 controller.clear();assert.deepEqual(controller.snapshot().turns,[]);
});

test('known provider rejection codes use fixed helpful text and never raw error messages',async()=>{
 for(const code of ['openai_account_limit','openai_rate_limit','openai_limit','openai_access','openai_unavailable']){
  await assert.rejects(readAnswerStream(wire(event('error',{code,message:'PRIVATE_PROVIDER_BODY'}))),error=>
   error.message.includes('OpenAI')&&!error.message.includes('PRIVATE_PROVIDER_BODY'));
 }
});

test('database cancellation is a retryable error rather than an insufficient answer',async()=>{
 for(const code of ['database_cancelled','database_unavailable']){
  await assert.rejects(readAnswerStream(wire(event('error',{code,message:'PRIVATE_DATABASE_BODY'}))),error=>
   error.message.includes('database')&&!error.message.includes('PRIVATE_DATABASE_BODY'));
 }
});

test('request plan error applies to a new question without claiming a scope change',async()=>{
 await assert.rejects(readAnswerStream(wire(event('error',{code:'plan_invalid',message:'PRIVATE_PLAN'}))),error=>
  error.message.includes('request')&&!error.message.includes('that change')&&!error.message.includes('PRIVATE_PLAN'));
});
