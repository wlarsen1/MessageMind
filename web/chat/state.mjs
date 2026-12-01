// Submitted messages live only in this tab's memory. API context stays bounded.
export function validateQuestion(value){
 const question=String(value||'').trim();
 if(question.length<3)throw new Error('Enter a question of at least three characters.');
 if(question.length>500)throw new Error('Keep your question within 500 characters.');
 return question;
}
export function validateResponse(response){
 if(!response||typeof response.answer!=='string'||!response.answer.trim()||
    (response.sources!==undefined&&!Array.isArray(response.sources))){
  throw new Error('MessageMind returned an incomplete answer. You can retry this question.');
 }
 return response;
}
export function historyBefore(turns,id){
 const index=turns.findIndex(turn=>turn.id===id);
 const complete=turns.slice(0,index<0?turns.length:index).filter(turn=>turn.status==='complete'&&turn.response);
 const selected=complete.length<=3?complete:[complete[0],...complete.slice(-2)];
 return selected.map(({question,response})=>({question,answer:response.answer.slice(0,2600),
  ...(response.request_state?{request_state:response.request_state}:{}),
  source_guids:[...new Set((response.sources||[]).map(source=>source.guid).filter(Boolean))].slice(0,6)}));
}
export function createConversationStore(){
 let turns=[],sequence=0,epoch=0,attempt=0,active=null;
 const snapshot=()=>({turns:[...turns],busy:active!==null});
 function start(question,id=null){
  if(active!==null)return null;
  if(id===null){
   id=++sequence;
   turns.push({id,question:validateQuestion(question),status:'pending',response:null,error:''});
  }else{
   if(turns.at(-1)?.id!==id)return null;
   turns=turns.map(turn=>turn.id===id?{...turn,status:'pending',response:null,progress:null,error:'',search_trace:null}:turn);
  }
  const ticket={epoch,id,attempt:++attempt};active=ticket;
  return {...ticket,question:turns.at(-1).question,history:historyBefore(turns,id)};
 }
 const isCurrent=ticket=>active!==null&&ticket.epoch===epoch&&ticket.id===active.id&&ticket.attempt===active.attempt;
 function finish(ticket,patch){
  if(!isCurrent(ticket))return false;
  turns=turns.map(turn=>turn.id===ticket.id?{...turn,...patch}:turn);
  active=null;return true;
 }
 function update(ticket,patch){
  if(!isCurrent(ticket))return false;
  turns=turns.map(turn=>turn.id===ticket.id?{...turn,...patch}:turn);return true;
 }
 return {snapshot,start,isCurrent,
  progress:(ticket,stage)=>update(ticket,{progress:stage}),
  partial:(ticket,response)=>update(ticket,{response}),
  stop:ticket=>finish(ticket,{status:'stopped',error:'Response stopped. Any paragraphs shown are verified, but the answer is incomplete.'}),
  succeed:(ticket,response)=>finish(ticket,{status:'complete',response,error:''}),
  fail:(ticket,error)=>finish(ticket,{status:'error',error:String(error?.message||error),
   search_trace:error?.search_trace?.version===1?error.search_trace:null}),
  clear(){epoch++;turns=[];active=null;},
 };
}
