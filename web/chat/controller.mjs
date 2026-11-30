import {createConversationStore,validateResponse} from './state.mjs';

// Transport and rendering are adapters: neither owns the submitted conversation.
export function createChatController({request,onChange,timezone=()=>Intl.DateTimeFormat().resolvedOptions().timeZone||'UTC',clock=()=>performance.now()}){
 const store=createConversationStore();
 let operation=Promise.resolve(),aborter=null,currentTicket=null;
 const emit=(type,id=null)=>onChange(store.snapshot(),{type,id});
 function run(ticket,selection={}){
  const started=clock();let firstInserted=null;
  const elapsed=()=>Math.round(Math.max(0,clock()-started));
  const cancellation=new AbortController();aborter=cancellation;currentTicket=ticket;
  emit('pending',ticket.id);
  operation=(async()=>{
   try{
    const response=validateResponse(await request({question:ticket.question,contact:'',
     timezone:timezone(),consent:true,history:ticket.history,...selection},{signal:cancellation.signal,
      onProgress:stage=>{if(store.progress(ticket,stage))emit('progress',ticket.id);},
      onPartial:response=>{if(store.partial(ticket,response)){emit('paragraph',ticket.id);if(firstInserted===null)firstInserted=elapsed();}}}));
    if(store.succeed(ticket,{...response,client_performance:{first_paragraph_inserted_ms:firstInserted,response_received_ms:elapsed()}}))emit('complete',ticket.id);
   }catch(error){
    if(error?.name==='AbortError'){if(store.stop(ticket))emit('stopped',ticket.id);}
    else if(store.fail(ticket,error))emit('error',ticket.id);
   }
  })();
 }
 return {
  snapshot:store.snapshot,
  whenIdle:()=>operation,
  submit(question){
   let ticket;
   try{ticket=store.start(question);}catch(error){onChange(store.snapshot(),{type:'validation',message:error.message});return false;}
   if(!ticket)return false;
   emit('submitted',ticket.id);run(ticket);return true;
  },
  retry(id){const ticket=store.start(null,id);if(!ticket)return false;run(ticket);return true;},
  choose(id,choice){
   const state=store.snapshot();
   if(state.busy||state.turns.at(-1)?.id!==id)return false;
   const response=state.turns.at(-1).response;
   if(!response?.contact_choices?.includes(choice))return false;
   let selection;
   if(response.retrieval_mode==='rank_contact_choice'&&choice.candidate_key){
    if(!response.rank_selection_target)return false;
    selection={rank_selected:{...(response.rank_selected||{}),[response.rank_selection_target]:choice.candidate_key}};
   }else if(choice.candidate_key)selection={selected_contact_key:choice.candidate_key};
   else if(choice.candidate_guid)selection={selected_sender_guid:choice.candidate_guid};
   else return false;
   const ticket=store.start(null,id);if(!ticket)return false;
   run(ticket,selection);return true;
  },
  stop(){if(currentTicket&&store.stop(currentTicket)){aborter?.abort();emit('stopped',currentTicket.id);}},
  clear(){store.clear();aborter?.abort();emit('clear');},
 };
}
