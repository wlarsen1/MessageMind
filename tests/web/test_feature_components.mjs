import assert from 'node:assert/strict';
import test from 'node:test';
import {createInsights} from '../../web/features/insights.mjs';
import {createConversationViewer} from '../../web/features/conversation.mjs';

function fixture(){
 const elements=new Map();
 const node=(tag,text='',cls='')=>({tag,textContent:text,className:cls,children:[],events:{},value:'',hidden:false,disabled:false,open:false,style:{},
  classList:{add(){}},append(...items){this.children.push(...items)},replaceChildren(...items){this.children=items},
  setAttribute(){},removeAttribute(){},addEventListener(name,fn){this.events[name]=fn},
  showModal(){this.open=true},close(){this.open=false;this.events.close?.()},scrollIntoView(){}});
 const $=id=>{if(!elements.has(id))elements.set(id,node('div'));return elements.get(id)};
 $('insightsRange').value='all';$('insightsConversationType').value='direct';
 return {$,node,elements};
}
const deferred=()=>{let resolve;const promise=new Promise(r=>resolve=r);return {promise,resolve}};

test('extracted Insights honors custom dates and clears a pending response on sign-out',async()=>{
 const h=fixture(),pending=deferred(),calls=[];
 const feature=createInsights({...h,isSignedIn:()=>true,api:async(path,options)=>{calls.push({path,payload:JSON.parse(options.body)});return pending.promise}});
 h.$('insightsRange').value='custom';h.$('insightsRange').onchange();
 assert.equal(h.$('insightsStart').disabled,false);
 h.$('insightsStart').value='2026-01-01';h.$('insightsEnd').value='2026-02-01';h.$('insightsContact').value=' Alex ';
 h.$('insightsForm').onsubmit({preventDefault(){}});
 assert.equal(calls[0].payload.start_date,'2026-01-01');assert.equal(calls[0].payload.end_date,'2026-02-01');
 assert.equal(calls[0].payload.contact,'Alex');assert.equal(calls[0].payload.conversation_type,'direct');
 feature.clear();pending.resolve({total:99});await new Promise(setImmediate);
 assert.equal(h.$('insightsDashboard').hidden,true);assert.equal(h.$('insightsKpis').children.length,0);
 assert.equal(h.$('insightsLoad').disabled,false);
});

test('extracted Insights makes no request when signed out',()=>{
 const h=fixture();let requests=0;
 createInsights({...h,isSignedIn:()=>false,api:()=>{requests++}});
 h.$('insightsForm').onsubmit({preventDefault(){}});assert.equal(requests,0);
});

test('extracted source viewer discards pending private messages when closed',async()=>{
 const h=fixture(),pending=deferred();let payload;
 const viewer=createConversationViewer({...h,displayTime:x=>x,api:async(path,options)=>{
  assert.equal(path,'/api/conversation/page');payload=JSON.parse(options.body);return pending.promise;
 }});
 const opening=viewer.open('cited-message');assert.equal(h.$('conversationDialog').open,true);
 assert.deepEqual(payload,{anchor_guid:'cited-message',mode:'around',cursor_guid:null});
 viewer.close();pending.resolve({page_size:1,messages:[{guid:'cited-message',body:'Private fixture body'}]});await opening;
 assert.equal(h.$('conversationDialog').open,false);assert.equal(h.$('conversationMessages').children.length,0);
});
