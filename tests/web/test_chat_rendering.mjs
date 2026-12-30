import assert from 'node:assert/strict';
import test from 'node:test';
import {renderAnswer} from '../../web/chat/answer.mjs';

function documentFixture(){
 const ids=new Map();
 class Element{
  constructor(tag){this.tag=tag;this.children=[];this.attrs={};this.events={};this.dataset={};this.open=false;this.namespaceURI='http://www.w3.org/2000/svg';}
  set id(value){this._id=value;ids.set(value,this);}get id(){return this._id;}
  set innerHTML(value){throw new Error('Untrusted HTML rendering is forbidden');}
  setAttribute(key,value){this.attrs[key]=value;}
  append(...children){this.children.push(...children);}
  addEventListener(key,callback){this.events[key]=callback;}
  scrollIntoView(){this.scrolled=true;}focus(){this.focused=true;}
 }
 const document={createElement:tag=>new Element(tag),createElementNS:(ns,tag)=>new Element(tag),
  createDocumentFragment:()=>new Element('fragment'),createTextNode:text=>({tag:'text',textContent:text}),getElementById:id=>ids.get(id)};
 globalThis.document=document;
 return {document,ids};
}
function all(root,tag){return [...(root.tag===tag?[root]:[]),...(root.children||[]).flatMap(child=>all(child,tag))];}
const base={answer:'Supported answer',retrieval_mode:'message_tools',sources:[{ref:'M1',guid:'verified-guid',body:'Original source',conversation:'Demo',timestamp:'2026-01-01T00:00:00Z',direction:'Received'}],insights:[{text:'An observation',source_ids:['M1']}]};
const deps={displayTime:value=>value,openConversation:async()=>{},onChoose:()=>{}};

test('daily coverage distinguishes conversation breadth from complete message content',()=>{
 documentFixture();
 const coverage={method:'conversation_balanced_day',sampled_count:24,sampled_conversations:4,
   conversation_count:4,summarized_conversations:4,first_date:'2026-12-28',scan_complete:true,complete:false};
 const root=renderAnswer({...base,sampling_coverage:[coverage]},1,deps);
 const text=all(root,'p').map(p=>p.textContent).join(' ');
 assert.match(text,/All messages in the day were checked to find conversations/);
 assert.match(text,/content summary uses a sample/);
 assert.doesNotMatch(text,/All eligible message contents were reviewed/);
 documentFixture();
 const partial=renderAnswer({...base,sampling_coverage:[{...coverage,scan_complete:false}]},2,deps);
 assert.match(all(partial,'p').map(p=>p.textContent).join(' '),/more conversations may remain/);
});

test('evidence stays collapsed and an inline citation opens its own source',()=>{
 const {ids}=documentFixture();const root=renderAnswer(base,1,deps);
 const details=all(root,'details')[0];assert.equal(details.open,false);
 const citation=all(root,'a')[0];citation.events.click({preventDefault(){}});
 assert.equal(details.open,true);assert.equal(ids.get('chat-source-1-1').focused,true);
 assert.equal(citation.attrs['aria-label'],'Open source 1');
});

test('source IDs stay unique across turns that reuse M1',()=>{
 const {ids}=documentFixture();renderAnswer(base,1,deps);renderAnswer(base,2,deps);
 assert.equal(ids.size,2);assert.notEqual(ids.get('chat-source-1-1'),ids.get('chat-source-2-1'));
});

test('source text is literal data and unknown citations never become links',()=>{
 documentFixture();const text='<img src=x onerror=alert(1)>';
 const root=renderAnswer({...base,insights:[{text,source_ids:['not-a-source']}],sources:[{...base.sources[0],body:text}]},1,deps);
 assert.equal(all(root,'img').length,0);assert.equal(all(root,'a').length,0);
 assert.equal(all(root,'li')[0].textContent,text);
});

test('contact choices remain visible and preserve the selected identity object',()=>{
 documentFixture();const choice={candidate_key:'person-A',label:'Alex'};let selected;
 const root=renderAnswer({...base,contact_choices:[choice]},2,{...deps,onChoose:(id,value)=>{selected={id,value};}});
 const button=all(root,'button').find(element=>element.dataset.chatChoice==='2');
 button.events.click();assert.deepEqual(selected,{id:2,value:choice});
});

test('coverage details remain available without adding them to the answer prose',()=>{
 documentFixture();const root=renderAnswer({...base,sampling_coverage:[{name:'Demo',sampled_count:24,population_count:1500,periods:[{sampled_count:6}],first_date:'2024-01-01',last_date:'2026-01-01',complete:false}]},1,deps);
 const details=all(root,'details')[0];assert.equal(details.open,false);
 assert.ok(all(details,'p').some(element=>element.textContent.includes('24 of 1500')));
 assert.equal(all(root,'li')[0].textContent,'An observation');
});

test('private trace is collapsed, renders metadata literally and omits unlisted fields',()=>{
 documentFixture();
 const payload='<img src=x onerror=alert(1)>';
 const root=renderAnswer({...base,search_trace:{version:1,status:'complete',dates:{message_dates:{start_date:'2026-11-01',end_date:'2026-11-10'}},
  subjects:[{name:payload,scope:'author',direction:'Received'}],
  evidence:[{ref:'M1',message_id:'message-one',chat_id:'family-one',conversation:'Family',cited:true,body:'PRIVATE_BODY'}],
  events:[],searches:[],resolutions:[],api_key:'PRIVATE_KEY'}},1,deps);
 const trace=all(root,'details').find(element=>element.className==='chat-search-trace');
 assert.equal(trace.open,false);assert.equal(all(root,'img').length,0);
 assert.ok(all(trace,'p').some(element=>element.textContent.includes(payload)));
 assert.ok(all(trace,'li').some(element=>element.textContent.includes('family-one')));
 const text=JSON.stringify(trace);
 assert.ok(!text.includes('PRIVATE_BODY'));assert.ok(!text.includes('PRIVATE_KEY'));
});
