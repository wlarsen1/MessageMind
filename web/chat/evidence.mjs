import {el as node} from './dom.mjs';
import {renderSearchTrace} from './trace.mjs';

export function sourceId(turnId,index){return 'chat-source-'+turnId+'-'+(index+1);}
export function renderEvidence(r,turnId,{displayTime,openConversation}){
 const disclosure=node('details','','chat-evidence');
 disclosure.append(node('summary',(r.sources?.length?'Sources ('+r.sources.length+') · ':'')+'Search details'));
 const output=node('div','','chat-evidence-body');
 if(r.date_scope){
   const scope=r.date_scope;
   const label=scope.event_start===scope.event_end?scope.event_start:
     scope.event_start+" through "+scope.event_end;
   const intro=r.inherited_date?"Continued earlier date context. ":"";
   const note=intro+"Interpreted \""+scope.label+"\" as "+label+
     " ("+scope.timezone+"). Searched messages sent from "+scope.recent_window_start+
     " through the current date / selected event period. Send dates do not prove event dates.";
   output.append(node("p",note,"ai-date-scope"));
 }
 const coverage=r.evidence_coverage;
 if(coverage){
   const count=coverage.message_count;
   const dates=coverage.first_date===coverage.last_date?coverage.first_date:
     coverage.first_date+" through "+coverage.last_date;
   const period=coverage.first_date&&coverage.last_date?" ("+dates+")":"";
   output.append(node("p","Reviewed "+count+(count===1?" message":" messages")+period+".","meta"));
 }
 if(Array.isArray(r.sampling_coverage)){
   for(const sample of r.sampling_coverage){
     if(sample.method==='conversation_balanced_day'){
       output.append(node('p','Daily summary: '+sample.sampled_count+' messages from '+sample.sampled_conversations+
         ' of '+sample.conversation_count+' conversations found for '+sample.first_date+'. '+
         (Number.isInteger(sample.summarized_conversations)?sample.summarized_conversations+' conversations cited in the answer. ':'')+
         (sample.scan_complete?'All messages in the day were checked to find conversations. ':'This busy day was only partially checked; more conversations may remain. ')+
         (sample.complete?'All eligible message contents were reviewed.':'The content summary uses a sample from those conversations.'),'meta'));
       continue;
     }
     const populated=(sample.periods||[]).filter(period=>period.sampled_count>0).length;
     const dates=sample.first_date&&sample.last_date?
       " ("+sample.first_date+" through "+sample.last_date+")":"";
     const description=sample.complete?"Complete synced population reviewed.":
       "A bounded chronological sample; other messages may change the picture.";
     output.append(node("p","History sample for "+sample.name+": "+sample.sampled_count+
       " of "+sample.population_count+" synced messages across "+populated+
       (populated===1?" period":" periods")+dates+". "+description,"meta"));
   }
 }

 if(typeof r.scope_notice==='string'&&r.scope_notice.trim())output.append(node('p',r.scope_notice.slice(0,300),'meta'));
 if(["rank_followup","rank_contact_choice"].includes(r.retrieval_mode)){
   output.append(node("p","Positions are calculated against the entire verified one-to-one ranking (not only the top 10). Names are resolved against stored contacts; ambiguous matches require your selection. No AI message search was used.","meta"));
 }else if(r.retrieval_mode==="top_contacts"||r.retrieval_mode==="explanation"){
   output.append(node("p",r.ranking
     ?"Verified from all synchronized one-to-one message metadata; ranked by exact "+(r.ranking.metric==="sent"?"sent":r.ranking.metric==="received"?"received":"sent + received")+" message counts for "+r.ranking.period+". Group chats and unverified direct threads are excluded. No additional message contents were sent to OpenAI."
     :"This answer could not be reconstructed as an exact database calculation from the prior question. No new AI message search was performed.","meta"));
 }else if(r.retrieval_mode==="chat_overview"){
   output.append(node("p","Checked synchronized conversation metadata directly in Supabase, without semantic search or an OpenAI call. Personal chats are counted only when a one-to-one thread has a verified received sender; group chats and unclassified messages are separate.","meta"));
 }else if(r.retrieval_mode==="word_mentions"){
   output.append(node("p","Exact whole-word message count calculated across stored conversation labels. Personal queries exclude group chats. No AI sampling or additional OpenAI call was used.","meta"));
 }else if(r.retrieval_mode==="contact_resolution"){
   output.append(node("p","Contact identities are resolved from verified one-to-one messages. Similar names are never merged without an unambiguous match.","meta"));
 }else if(r.retrieval_mode==="activity"){
   const checked=Number(r.activity?.messages_scanned||0);
   output.append(node("p","Checked "+checked+" stored messages in the requested date range using complete paginated database results. Only verified one-to-one conversations count toward individuals; groups are separate. Sources are examples, not the complete count. No message content was sent to OpenAI.","meta"));
 }else if(r.retrieval_mode==="extrema"){
   output.append(node("p","Found by comparing message lengths across stored, verified one-to-one texts; not estimated from retrieved search results. Unclassified chats are excluded.","meta"));
 }else if(r.retrieval_mode==="statistics"){
   output.append(node("p","Calculated directly from stored, membership-verified one-to-one messages. Group chats and unverified direct chats are excluded. No message content was sent to OpenAI.","meta"));
 }else if(r.retrieval_mode==="chronological"){
   output.append(node("p","Verified with a chronological database lookup, sorted newest first. This does not rely on AI similarity or require embeddings; no new message text was sent to OpenAI.","meta"));
   if(r.insufficient_evidence&&!r.contact_choices?.length){
     output.append(node("p","If the person is unclear, include their name in your next question.","meta"));
   }
 }else if(!["daily_summary","random_message","authored_messages","exact_messages","message_tools"].includes(r.retrieval_mode)){
   const coverage=r.total_messages?Math.round(100*r.indexed/r.total_messages):0;
   output.append(node("p","Based on "+r.context_count+" retrieved messages; "+
     r.indexed+" of "+r.total_messages+" messages indexed (~"+coverage+"%)."+
     (r.insufficient_evidence?" The evidence is incomplete.":""),"meta"));
 }
 if(r.context_warning){
   output.append(node("p","Note: The surrounding-conversation lookup failed; this answer uses individual matched messages only.","meta"));
 }
 if(r.retrieval_mode==="hybrid"){
   const keywordNote=Number(r.keyword_only_anchors)>0
     ?" "+r.keyword_only_anchors+" selected anchor(s) matched by keywords without an embedding.":"";
   output.append(node("p","Search combined semantic similarity + keyword matches and selected varied conversation windows from "+r.candidate_count+" candidates."+keywordNote,"meta"));
 }else if(r.retrieval_fallback){
   output.append(node("p","Note: Hybrid search isn't available yet. Used the earlier semantic search instead; apply hybrid_search_schema.sql in Supabase.","meta"));
 }
 if(r.reused_sources){
   output.append(node("p","Follow-up used "+r.reused_sources+
     " previously cited messages re-verified in Supabase, plus new retrieval.","meta"));
 }
 if(!r.sources?.length)output.append(node('p','No supporting message citations were available.','meta'));
 for(const [index,source] of (r.sources||[]).entries()){
  const card=node('article','','message ai-source');card.id=sourceId(turnId,index);card.tabIndex=-1;
  const name=source.contact_name&&/^\+?[\d\s().-]+$/.test(source.conversation||'')
    ?source.contact_name:(source.conversation||source.contact_name||source.sender||'Conversation');
  card.append(node('h4','Source '+(index+1)+' · '+name,'ai-source-head'),
    node('div',displayTime(source.timestamp)+' · '+(source.direction||'Message'),'meta'),node('div',source.body||''));
  if(source.link_preview_title)card.append(node('p','Link preview: '+source.link_preview_title,'meta'));
  const button=node('button','View surrounding conversation','secondary source-open');button.type='button';
  button.addEventListener('click',async()=>{
   if(button.disabled)return;button.disabled=true;button.textContent='Opening…';
   try{await openConversation(source.guid);}finally{button.disabled=false;button.textContent='View surrounding conversation';}
  });
  card.append(button);output.append(card);
 }
 const trace=renderSearchTrace(r.search_trace);
 if(trace)output.append(trace);
 disclosure.append(output);return disclosure;
}
