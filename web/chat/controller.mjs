import {createConversationStore,validateResponse} from './state.mjs';

// Transport and rendering are adapters: neither owns the submitted conversation.
export function createChatController({request,onChange,timezone=()=>Intl.DateTimeFormat().resolvedOptions().timeZone||'UTC'}){
 const store=createConversationStore();
 let operation=Promise.resolve();
 const emit=(type,id=null)=>onChange(store.snapshot(),{type,id});
 function run(ticket,selection={}){
  emit('pending',ticket.id);
  operation=(async()=>{
   try{
    const response=validateResponse(await request({question:ticket.question,contact:'',
     timezone:timezone(),consent:true,history:ticket.history,...selection}));
    if(store.succeed(ticket,response))emit('complete',ticket.id);
   }catch(error){
    if(store.fail(ticket,error))emit('error',ticket.id);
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
  clear(){store.clear();emit('clear');},
 };
}
