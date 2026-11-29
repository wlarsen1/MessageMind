let token=sessionStorage.getItem("mm_token")||"";const $=id=>document.getElementById(id);function status(s){$("status").textContent=s}function view(){$("loginPanel").hidden=!!token;$("appPanel").hidden=!token}view();async function api(path,options={}){
 const {timeoutMs=0,...requestOptions}=options;
 const headers={"Content-Type":"application/json",...(token?{"Authorization":"Bearer "+token}:{})};
 const controller=timeoutMs>0?new AbortController():null;
 const timer=controller?setTimeout(()=>controller.abort(),timeoutMs):null;
 try{
   let response;
   try{
     response=await fetch(path,{...requestOptions,
       headers:{...headers,...(requestOptions.headers||{})},
       ...(controller?{signal:controller.signal}:{})});
   }catch(err){
     if(err?.name==="AbortError"){
       throw new Error("MessageMind did not respond within "+Math.round(timeoutMs/1000)+
                       " seconds. The server may be busy. You can retry your question.");
     }
     throw new Error("Could not connect to MessageMind. Check your connection and Render service, then try again.");
   }
   let data;
   try{
     const body=await response.text();
     data=body?JSON.parse(body):{};
   }catch(err){
     throw new Error("MessageMind returned HTTP "+response.status+
                     " without a valid JSON response. Check Render logs and try again.");
   }
   if(!response.ok){
     if(typeof data.plan_error==="string"&&/^[a-z_]{1,40}$/.test(data.plan_error)){
       console.warn("MessageMind plan validation: "+data.plan_error);
     }
     if(response.status===401){
       if($("conversationDialog").open)$("conversationDialog").close();
       token="";sessionStorage.removeItem("mm_token");
       clearAIChat();clearInsights();resetFeatureTabs();view();
     }
     let reason=String(data.error||"Request failed");
     const stage=String(data.stage||"");
     if(data.upstream_status){
       const service=stage==="openai"?"OpenAI":stage.startsWith("supabase")?"Supabase":"upstream service";
       reason+=" ("+service+" HTTP "+data.upstream_status+")";
     }else if([502,503,504].includes(response.status)){
       reason+=" (MessageMind/Render HTTP "+response.status+")";
     }else if(response.status===429){
       reason+=" (request limit reached)";
     }else{
       reason+=" (HTTP "+response.status+")";
     }
     if(typeof data.upstream_code==="string" &&
        /^(?:[A-Z0-9]{5}|PGRST[A-Z0-9]{3,6})$/.test(data.upstream_code)){
       reason+=" [database code: "+data.upstream_code+"]";
     }
     throw new Error(reason);
   }
   return data;
 }finally{
   if(timer!==null)clearTimeout(timer);
 }
}
$("loginForm").onsubmit=async e=>{e.preventDefault();const button=$("loginButton");if(button.disabled)return;button.disabled=true;button.textContent="Signing in…";button.setAttribute("aria-busy","true");status("Signing in…");try{const r=await api("/api/login",{method:"POST",body:JSON.stringify({email:$("email").value,password:$("password").value})});token=r.access_token;sessionStorage.setItem("mm_token",token);$("password").value="";view();status("Signed in")}catch(err){status(err.message)}finally{button.disabled=false;button.textContent="Sign in";button.removeAttribute("aria-busy")}};$("logout").onclick=()=>{if($("conversationDialog").open)$("conversationDialog").close();clearAIChat();clearInsights();resetFeatureTabs();token="";sessionStorage.removeItem("mm_token");view();status("Signed out")};function displayTime(iso){const d=new Date(iso);if(Number.isNaN(d.getTime()))return iso||"Unknown date";return new Intl.DateTimeFormat(undefined,{year:"numeric",month:"short",day:"numeric",hour:"numeric",minute:"2-digit",hour12:true,timeZoneName:"short"}).format(d)};function node(tag,text,cls){const e=document.createElement(tag);e.textContent=text;if(cls)e.className=cls;return e}$("searchForm").onsubmit=async e=>{
 e.preventDefault();
 const button=$("keywordSearchButton");
 if(button.disabled)return;
 button.disabled=true;
 button.textContent="Searching…";
 button.setAttribute("aria-busy","true");
 const area=$("results");
 area.replaceChildren();
 status("Searching…");
 try{
   const params=new URLSearchParams({q:$("keyword").value,contact:$("contact").value,limit:"75"});
   const rows=await api("/api/messages?"+params);
   for(const m of rows){
     const card=node("article","","message");
     card.append(node("div",`${displayTime(m.timestamp)} · ${m.direction} · ${m.contact_name||m.sender||m.conversation||"Unknown"}`,"meta"),node("div",m.body));
     area.append(card);
   }
   status(`${rows.length} results`);
 }catch(err){
   status(err.message);
 }finally{
   button.disabled=false;
   button.textContent="Search";
   button.removeAttribute("aria-busy");
 }
};$("askForm").onsubmit=async e=>{e.preventDefault();$("answer").textContent="";status("Asking…");try{const r=await api("/api/ask",{method:"POST",body:JSON.stringify({question:$("question").value,keyword:$("askKeyword").value,consent:true})});$("answer").textContent=r.answer;status("Answer returned; verify against original texts.")}catch(err){status(err.message)}};$("retrieveForm").onsubmit=async e=>{e.preventDefault();const area=$("retrieveResults");area.replaceChildren();status("Finding relevant messages…");try{const params=new URLSearchParams({question:$("retrieveQuestion").value,contact:$("retrieveContact").value});const data=await api("/api/retrieve?"+params);area.append(node("p",data.matches.length+" potential matches · keyword matching (not AI analysis)","meta"));for(const m of data.matches){const card=node("article","","message");card.append(node("div",displayTime(m.timestamp)+" · "+m.direction+" · "+(m.contact_name||m.sender||m.conversation||"Unknown"),"meta"),node("div",m.body));area.append(card)}status(data.matches.length+" potential matches found")}catch(err){status(err.message)}};
async function updateSemanticStatus(){
 const dest=$("semanticStatus");
 try{
  const r=await api("/api/semantic/status");
  dest.textContent="Indexed "+r.indexed+" of "+r.total_messages+" messages. Indexing safety cap: "+r.indexing_cap+". Background indexing: "+(r.background_enabled?"enabled (use Mac pause/resume)":"disabled")+". OpenAI API key: "+(r.configured?"present":"not configured")+".";
  $("semanticProgress").max=Math.max(1,r.total_messages);
  $("semanticProgress").value=Math.min(r.indexed,r.total_messages);
  $("semanticPercent").textContent=(r.total_messages?(100*r.indexed/r.total_messages).toFixed(2):"0")+"% indexed";
  $("semanticIndexButton").disabled=!!r.background_enabled;
  $("batchIndexStart").disabled=!!r.background_enabled;
 }catch(err){dest.textContent=err.message}
}
$("semanticStatusButton").onclick=updateSemanticStatus;
$("semanticIndexButton").onclick=async()=>{
 const button=$("semanticIndexButton");button.disabled=true;status("Indexing a small batch…");
 try{
  const r=await api("/api/semantic/index",{method:"POST",
    body:JSON.stringify({consent:true,limit:10})});
  status(r.indexed_now+" messages indexed. "+(r.complete?"All available messages were already indexed.":"Only this batch was sent to OpenAI."));
  await updateSemanticStatus();
 }catch(err){$("semanticStatus").textContent="Indexing failed: "+err.message;status(err.message)}finally{button.disabled=false}
};
$("semanticSearchForm").onsubmit=async e=>{
 e.preventDefault();const area=$("semanticResults");area.replaceChildren();
 status("Searching indexed messages by meaning…");
 try{
  const r=await api("/api/semantic/search",{method:"POST",
   body:JSON.stringify({question:$("semanticQuestion").value,consent:true})});
  area.append(node("p",r.matches.length+" results among indexed messages.","meta"));
  for(const m of r.matches){
   const card=node("article","","message");
   const label=(m.conversation||m.contact_name||m.sender||"Unknown");
   const confidence=Number.isFinite(Number(m.similarity))?(" · similarity "+Math.round(Number(m.similarity)*100)+"%"):"";
   card.append(node("div",displayTime(m.timestamp)+" · "+m.direction+" · "+label+confidence,"meta"),node("div",m.body));
   const source=node("div","Source message ID: "+m.guid,"meta");
   source.title="Source reference within your MessageMind database";
   card.append(source);area.append(card)
  }
  status("Semantic search finished. Results are from the messages indexed so far.");
 }catch(err){area.append(node("p",err.message,"meta"));status(err.message)}
};

let indexingActive=false;
let pauseIndexing=false;
const batchSleep=ms=>new Promise(resolve=>setTimeout(resolve,ms));
$("batchIndexStart").onclick=async()=>{
 if(indexingActive)return;
 if($("batchIndexStart").disabled){status("Background indexing is enabled. Use the Mac controls to pause it first.");return}
 const target=Number($("batchIndexTarget").value);
 if(![50,100,250,500,1000].includes(target))return;
 let limits;
 try { limits=await api("/api/semantic/status"); } catch(err) { status(err.message); return; }
 const available=Math.max(0,limits.indexing_cap-limits.indexed);
 if(target>available){$("batchIndexProgress").textContent="Safety cap allows "+available+" more messages. Adjust MESSAGEMIND_SEMANTIC_MAX_INDEXED in Render before choosing "+target+".";return;}
 const consent=confirm("Send up to "+target+" additional private message texts to OpenAI for embeddings? This is not reversible at the provider and may incur API charges.");
 if(!consent)return;
 indexingActive=true;pauseIndexing=false;
 $("batchIndexStart").disabled=true;
 $("semanticIndexButton").disabled=true;
 $("batchIndexPause").disabled=false;
 $("batchIndexTarget").disabled=true;
 let done=0,attempts=0;
 $("batchIndexProgress").textContent="Starting index run…";
 try{
   while(done<target&&!pauseIndexing){
     try{
       const r=await api("/api/semantic/index",{method:"POST",body:JSON.stringify({consent:true,limit:Math.min(10,target-done)})});
       done+=r.indexed_now;
       attempts=0;
       $("batchIndexProgress").textContent="Indexed "+done+" / "+target+" in this run. Total index status updates after completion.";
       if(r.complete||r.indexed_now===0)break;
       await batchSleep(300);
     }catch(err){
       if(err.message.includes("rate limit") && !err.message.includes("quota")){
         attempts++;
         if(attempts>3){throw Error("Indexing stopped after repeated quota/rate limit errors: "+err.message)}
         $("batchIndexProgress").textContent="Rate limited; retry "+attempts+" / 3. Pause is available.";
         await batchSleep(1000*Math.pow(2,attempts));
         continue;
       }
       throw err;
     }
   }
   $("batchIndexProgress").textContent=(pauseIndexing?"Paused. ":"Finished. ")+"Indexed "+done+" message(s) in this run.";
   await updateSemanticStatus();
 }catch(err){
   $("batchIndexProgress").textContent="Stopped after "+done+" newly indexed messages: "+err.message+"; completed batches remain saved.";
 }finally{
   indexingActive=false;pauseIndexing=false;
   $("batchIndexStart").disabled=false;
   $("semanticIndexButton").disabled=false;
   await updateSemanticStatus();
   $("batchIndexPause").disabled=true;
   $("batchIndexTarget").disabled=false;
 }
};
$("batchIndexPause").onclick=()=>{
 if(indexingActive){
   pauseIndexing=true;
   $("batchIndexProgress").textContent="Pausing after the current request finishes…";
 }
};

// Lightweight live progress refresh while the website is open. Background job does not depend on it.
setInterval(()=>{if(token){updateSemanticStatus()}},60000);

// A chat lives in the active browser tab only; no previous conversation
// transcripts are stored in localStorage, sessionStorage, or Supabase.
let aiChatTurns=[];
let aiTurnNumber=0;
let aiQuestionInFlight=false;
let aiChatEpoch=0;

function clearAIChat(){
 aiChatEpoch++;
 aiChatTurns=[];
 aiTurnNumber=0;
 $("aiChatHistory").replaceChildren();
 $("aiAnswerOutput").replaceChildren();
 $("aiAnswerStatus").textContent="";
 for(const id of ["aiAskInlineStatus","aiFollowupStatus"]){
   $(id).textContent="";
   $(id).classList.remove("ai-request-error");
 }
 $("aiAskRetryButton").hidden=true;
 $("aiFollowupRetryButton").hidden=true;
 $("aiAnswerForm").hidden=false;
 $("aiFollowupPanel").hidden=true;
 $("aiAnswerQuestion").value="";
 $("aiFollowupQuestion").value="";
}

function cleanAnswerCitations(answer){
 return String(answer||"")
   .replace(/[ \t]*\[(?:M\d+)(?:\s*,\s*M\d+)*\]/gi,"")
   .replace(/[ \t]+([,.;!?])/g,"$1")
   .replace(/ {2,}/g," ")
   .trim();
}
function displayAIAnswer(r,question,turnNumber){
 const output=$("aiAnswerOutput");
 output.replaceChildren();
 output.append(node("h3","You asked: "+question));
 const heading=node("h3","MessageMind's answer");
 output.append(heading);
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
 const hasInsights=Array.isArray(r.insights)&&r.insights.length>0;
 const answer=hasInsights?node("div","","ai-answer-text"):
   node("div",cleanAnswerCitations(r.answer),"ai-answer-text");
 if(hasInsights){
   const list=node("ul","");
   const sourceNumbers=new Map((r.sources||[]).map((source,index)=>[source.ref,index+1]));
   for(const insight of r.insights){
     const item=node("li",insight.text);
     for(const ref of insight.source_ids){
       const number=sourceNumbers.get(ref);
       if(!number)continue;
       const link=node("a","Source "+number);
       const id="ai-source-"+turnNumber+"-"+ref;
       link.href="#"+id;
       link.addEventListener("click",()=>{
         const card=$(id);
         if(card)card.closest("details").open=true;
       });
       item.append(document.createTextNode(" "),link);
     }
     list.append(item);
   }
   answer.append(list);
 }
 output.append(answer);
 if(typeof r.scope_notice==="string"&&r.scope_notice.trim()){
   output.append(node("p",r.scope_notice.slice(0,300),"meta"));
 }
 if(r.sources&&r.sources.length){
   const details=document.createElement("details");details.open=true;
   details.append(node("summary","Sources ("+r.sources.length+")"));
   for(const [index,s] of r.sources.entries()){
     const card=node("article","","message ai-source");
     card.id="ai-source-"+turnNumber+"-"+s.ref;
     card.append(node("h4","Source "+(index+1)+" · "+(((s.contact_name&&/^\+?[\d\s().-]+$/.test(s.conversation||""))?s.contact_name:(s.conversation||s.contact_name||s.sender||"Conversation"))),"ai-source-head"),
       node("div",displayTime(s.timestamp)+" · "+(s.direction||"Message"),"meta"),
       node("div",s.body));
     if(s.link_preview_title)card.append(node("p","Link preview: "+s.link_preview_title,"meta"));
     const openButton=node("button","View surrounding conversation","secondary mm-action-button");
     openButton.type="button";
     openButton.addEventListener("click",async()=>{
       if(openButton.disabled)return;
       openButton.disabled=true;
       openButton.textContent="Opening…";
       openButton.setAttribute("aria-busy","true");
       try{
         await openConversation(s.guid);
       }finally{
         openButton.disabled=false;
         openButton.textContent="View surrounding conversation";
         openButton.removeAttribute("aria-busy");
       }
     });
     card.append(openButton);
     details.append(card);
   }
   output.append(details);
 }else if(!["authored_messages","random_message","statistics","activity","contact_resolution","word_mentions","chat_overview","top_contacts","explanation","rank_followup","rank_contact_choice","direct_discussion","person_mentions"].includes(r.retrieval_mode)){
   output.append(node("p","No supporting message citations were available.","meta"));
 }
 if(Array.isArray(r.contact_choices)&&r.contact_choices.length){
   const picker=node("section","","contact-choice-picker");
   picker.append(node("h4","Which contact did you mean?"));
   const choices=node("div","","contact-choice-list");
   const choiceStatus=node("p","","meta");
   choiceStatus.setAttribute("role","status");
   choiceStatus.setAttribute("aria-live","polite");
   for(const choice of r.contact_choices){
     const b=node("button","","secondary contact-choice-option");
     b.type="button";
     b.append(node("span",choice.label||"Unknown contact","contact-choice-name"));
     const details=[
       choice.sender||"",
       choice.latest_timestamp?"Latest message: "+displayTime(choice.latest_timestamp):""
     ].filter(Boolean).join(" · ");
     if(details)b.append(node("span",details,"contact-choice-details"));
     b.addEventListener("click",()=>{
       if(aiQuestionInFlight){
         choiceStatus.textContent="A contact lookup is already running.";
         return;
       }
       if(r.retrieval_mode==="rank_contact_choice" && choice.candidate_key){
         choiceStatus.textContent="Checking "+(choice.label||"selected contact")+" against the full ranking…";
         for(const other of choices.querySelectorAll("button"))other.disabled=true;
         chooseRankingContact(choice.candidate_key,r.rank_selection_target,r.rank_selected||{},choiceStatus,choices);
       }else if(choice.candidate_key){
         choiceStatus.textContent="Verifying selected contact…";
         chooseResolvedContact(choice.candidate_key);
       }else{
         choiceStatus.textContent="Opening selected conversation…";
         chooseChronologicalSender(choice.candidate_guid);
       }
     });
     choices.append(b);
   }
   picker.append(choices,choiceStatus);
   output.append(picker);
 }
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
}

async function chooseRankingContact(candidateKey,target,previousSelections,choiceStatus=null,choices=null){
 if(aiQuestionInFlight||!aiChatTurns.length){
   if(choiceStatus)choiceStatus.textContent="The ranking conversation is no longer active. Ask the ranking question again.";
   if(choices)for(const b of choices.querySelectorAll("button"))b.disabled=false;
   return;
 }
 if(!target||typeof target!=="string"||!candidateKey){
   if(choiceStatus)choiceStatus.textContent="This contact choice has expired. Refresh MessageMind and try again.";
   if(choices)for(const b of choices.querySelectorAll("button"))b.disabled=false;
   return;
 }
 const q=aiChatTurns[aiChatTurns.length-1].question;
 const history=aiChatTurns.slice(0,-1);
 const selections={...previousSelections,[target]:candidateKey};
 const version=aiChatEpoch;
 const feedback=$("aiAnswerStatus");
 const inlineStatus=$("aiFollowupStatus");
 aiQuestionInFlight=true;
 feedback.textContent="Checking selected contact's exact rank…";
 inlineStatus.textContent="Verifying contact identity and full ranking…";
 inlineStatus.classList.remove("ai-request-error");
 try{
   const r=await api("/api/assistant/answer",{
     method:"POST",timeoutMs:90000,
     body:JSON.stringify({question:q,contact:"",history,consent:true,
       rank_selected:selections,
       timezone:Intl.DateTimeFormat().resolvedOptions().timeZone||"UTC"})
   });
   if(version!==aiChatEpoch)return;
   if(!r||typeof r.answer!=="string"||!r.answer.trim()||
      (r.sources!==undefined&&!Array.isArray(r.sources))){
     throw new Error("MessageMind returned an incomplete ranking answer.");
   }
   displayAIAnswer(r,q,aiTurnNumber);
   aiChatTurns[aiChatTurns.length-1]={
     question:q,answer:String(r.answer).slice(0,2600),
     request_state:r.request_state,
     source_guids:[...new Set((r.sources||[]).map(s=>s.guid))].slice(0,6)
   };
   feedback.textContent=r.retrieval_mode==="rank_contact_choice"
     ?"Select the next matching contact.":"Ranking confirmed from Supabase.";
   inlineStatus.textContent="";
   if(choiceStatus)choiceStatus.textContent="Contact verified.";
 }catch(err){
   if(version===aiChatEpoch){
     const message="Could not verify selected contact: "+String(err?.message||"Unknown error");
     feedback.textContent=message;
     inlineStatus.textContent=message;
     inlineStatus.classList.add("ai-request-error");
     if(choiceStatus)choiceStatus.textContent=message;
   }
 }finally{
   aiQuestionInFlight=false;
   if(choices)for(const b of choices.querySelectorAll("button"))b.disabled=false;
 }
}

async function chooseResolvedContact(candidateKey){
 if(aiQuestionInFlight||!aiChatTurns.length)return;
 const q=aiChatTurns[aiChatTurns.length-1].question;
 const history=aiChatTurns.slice(0,-1);
 const version=aiChatEpoch;
 aiQuestionInFlight=true;
 const status=$("aiAnswerStatus");
 status.textContent="Verifying the selected contact and answering…";
 try{
   const r=await api("/api/assistant/answer",{
     method:"POST",
     body:JSON.stringify({
       question:q,contact:"",history,consent:true,
       selected_contact_key:candidateKey,
       timezone:Intl.DateTimeFormat().resolvedOptions().timeZone||"UTC"
     })
   });
   if(version!==aiChatEpoch)return;
   displayAIAnswer(r,q,aiTurnNumber);
   aiChatTurns[aiChatTurns.length-1]={
     question:q,answer:String(r.answer||"").slice(0,2600),
     request_state:r.request_state,
     source_guids:[...new Set((r.sources||[]).map(s=>s.guid))].slice(0,6)
   };
   status.textContent="Answer ready using the contact you selected.";
 }catch(err){
   if(version===aiChatEpoch)status.textContent="Could not verify selected contact: "+err.message;
 }finally{
   aiQuestionInFlight=false;
 }
}

async function chooseChronologicalSender(candidateGuid){
 if(aiQuestionInFlight||!aiChatTurns.length)return;
 const q=aiChatTurns[aiChatTurns.length-1].question;
 const history=aiChatTurns.slice(0,-1);
 const version=aiChatEpoch;
 aiQuestionInFlight=true;
 const status=$("aiAnswerStatus");
 status.textContent="Checking the newest message from the selected sender…";
 try{
   const r=await api("/api/assistant/answer",{
     method:"POST",
     body:JSON.stringify({
       question:q,contact:"",history,consent:true,
       selected_sender_guid:candidateGuid,
       timezone:Intl.DateTimeFormat().resolvedOptions().timeZone||"UTC"
     })
   });
   if(version!==aiChatEpoch)return;
   displayAIAnswer(r,q,aiTurnNumber);
   aiChatTurns[aiChatTurns.length-1]={
     question:q,answer:String(r.answer||"").slice(0,2600),
     request_state:r.request_state,
     source_guids:[...new Set((r.sources||[]).map(s=>s.guid))].slice(0,6)
   };
   status.textContent="Answer ready. The selected sender was verified in Supabase.";
 }catch(err){
   if(version===aiChatEpoch)status.textContent="Could not verify contact: "+err.message;
 }finally{
   aiQuestionInFlight=false;
 }
}
async function submitAIChatTurn(isFollowup){
 if(aiQuestionInFlight)return;
 const questionBox=$(isFollowup?"aiFollowupQuestion":"aiAnswerQuestion");
 const button=$(isFollowup?"aiFollowupButton":"aiAnswerButton");
 const inlineStatus=$(isFollowup?"aiFollowupStatus":"aiAskInlineStatus");
 const retry=$(isFollowup?"aiFollowupRetryButton":"aiAskRetryButton");
 const feedback=$("aiAnswerStatus");
 const q=questionBox.value.trim();
 if(!q||q.length<3){
   const message="Enter a question of at least three characters.";
   feedback.textContent=message;
   inlineStatus.textContent=message;
   inlineStatus.classList.add("ai-request-error");
   retry.hidden=true;
   return;
 }
 const requestEpoch=aiChatEpoch;
 aiQuestionInFlight=true;
 button.disabled=true;
 retry.hidden=true;
 inlineStatus.classList.remove("ai-request-error");
 inlineStatus.textContent=isFollowup?"Looking up your follow-up…":"Looking up your question…";
 const originalButtonText=button.textContent;
 button.textContent="Thinking…";
 button.setAttribute("aria-busy","true");
 feedback.textContent=isFollowup?"Retrieving evidence for your follow-up…":
   "Finding relevant messages and generating an answer…";
 try{
   const timezone=Intl.DateTimeFormat().resolvedOptions().timeZone||"UTC";
   const r=await api("/api/assistant/answer",{
     method:"POST",
     timeoutMs:150000,
     body:JSON.stringify({
       question:q,contact:"",timezone,consent:true,
       history:isFollowup?aiChatTurns.slice(-3):[]
     })
   });
   if(requestEpoch!==aiChatEpoch)return;
   if(!r || typeof r.answer!=="string" || !r.answer.trim() ||
      (r.sources!==undefined && !Array.isArray(r.sources))){
     throw new Error("MessageMind returned an incomplete answer. The question was preserved; try again.");
   }
   if(isFollowup){
     const previous=node("article","","ai-previous-turn");
     while($("aiAnswerOutput").firstChild){
       previous.append($("aiAnswerOutput").firstChild);
     }
     $("aiChatHistory").append(previous);
     while($("aiChatHistory").children.length>5){
       $("aiChatHistory").firstElementChild.remove();
     }
   }else{
     $("aiChatHistory").replaceChildren();
     aiChatTurns=[];
   }
   aiTurnNumber++;
   displayAIAnswer(r,q,aiTurnNumber);
   aiChatTurns.push({
     question:q,
     answer:String(r.answer||"").slice(0,2600),
     request_state:r.request_state,
     source_guids:[...new Set((r.sources||[]).map(s=>s.guid))].slice(0,6)
   });
   if(aiChatTurns.length>3){
     aiChatTurns=[aiChatTurns[0],...aiChatTurns.slice(-2)];
   }
   $("aiAnswerForm").hidden=true;
   $("aiFollowupPanel").hidden=false;
   feedback.textContent="";
   inlineStatus.textContent="";
   inlineStatus.classList.remove("ai-request-error");
   retry.hidden=true;
   if(isFollowup)questionBox.value="";
 }catch(err){
   if(requestEpoch===aiChatEpoch){
     const message="Could not answer this question: "+String(err?.message||"Unknown request error");
     feedback.textContent=message;
     inlineStatus.textContent=message;
     inlineStatus.classList.add("ai-request-error");
     retry.hidden=false;
     // Preserve both the existing answer and the user's unsent question.
   }
 }finally{
   aiQuestionInFlight=false;
   button.disabled=false;
   button.textContent=originalButtonText;
   button.removeAttribute("aria-busy");
 }
}
$("aiAnswerForm").onsubmit=async e=>{
 e.preventDefault();
 await submitAIChatTurn(false);
};
$("aiFollowupForm").onsubmit=async e=>{
 e.preventDefault();
 await submitAIChatTurn(true);
};
$("aiFollowupRetryButton").onclick=()=>submitAIChatTurn(true);
$("aiAskRetryButton").onclick=()=>submitAIChatTurn(false);
$("aiNewChatButton").onclick=clearAIChat;

/* Conversation viewer: authenticated, read-only, no AI-provider calls. */
const conversationState={anchor:null,rows:new Map(),busy:false,olderDone:false,newerDone:false,version:0};
const conversationDialog=$("conversationDialog");
const conversationList=$("conversationMessages");
function conversationSorted(){
 return [...conversationState.rows.values()].sort((a,b)=>{
   const at=Date.parse(a.timestamp)||0,bt=Date.parse(b.timestamp)||0;
   return at-bt||String(a.guid).localeCompare(String(b.guid));
 });
}
function setConversationControls(){
 $("conversationEarlier").disabled=conversationState.busy||conversationState.olderDone;
 $("conversationLater").disabled=conversationState.busy||conversationState.newerDone;
 $("conversationJump").disabled=conversationState.busy||!conversationState.rows.has(conversationState.anchor);
}
function jumpToCitedMessage(){
 const target=document.getElementById("conversation-anchor-message");
 if(target)target.scrollIntoView({block:"center",behavior:"smooth"});
}
function renderConversation(){
 conversationList.replaceChildren();
 const rows=conversationSorted();
 for(const m of rows){
   const card=node("article","","conversation-message "+(m.direction==="Sent"?"conversation-sent":"conversation-received"));
   if(m.guid===conversationState.anchor){
     card.id="conversation-anchor-message";
     card.classList.add("conversation-cited");
   }
   const who=m.direction==="Sent"?"You":(m.contact_name||m.sender||m.conversation||"Unknown");
   card.append(node("div",displayTime(m.timestamp)+" · "+who+
     (m.guid===conversationState.anchor?" · Cited message":""),"meta"),
     node("div",m.body||""));
   conversationList.append(card);
 }
}
async function loadConversationPage(mode){
 if(conversationState.busy||!conversationState.anchor)return;
 const rows=conversationSorted();
 const cursor=mode==="older"?rows[0]?.guid:mode==="newer"?rows[rows.length-1]?.guid:null;
 if(mode!=="around"&&!cursor)return;
 const currentVersion=conversationState.version;
 const oldHeight=conversationList.scrollHeight,oldScroll=conversationList.scrollTop;
 conversationState.busy=true;
 $("conversationStatus").textContent="Loading "+(mode==="around"?"conversation":"more "+mode+" messages")+"…";
 setConversationControls();
 try{
   const r=await api("/api/conversation/page",{
     method:"POST",
     body:JSON.stringify({anchor_guid:conversationState.anchor,mode,cursor_guid:cursor})
   });
   if(currentVersion!==conversationState.version)return;
   const msgs=Array.isArray(r.messages)?r.messages:[];
   for(const m of msgs)conversationState.rows.set(m.guid,m);
   if(mode==="around"){
     const anchorIndex=msgs.findIndex(m=>m.guid===conversationState.anchor);
     if(anchorIndex<0)throw Error("The cited message was not returned.");
     conversationState.olderDone=anchorIndex<r.page_size;
     conversationState.newerDone=msgs.length-anchorIndex-1<r.page_size;
     const item=msgs[anchorIndex];
     $("conversationTitle").textContent=item.conversation||item.contact_name||item.sender||"Conversation";
     $("conversationSubtitle").textContent="Centered on "+displayTime(item.timestamp);
     if(!item.conversation||!item.conversation.trim()){
       $("conversationNotice").hidden=false;
       $("conversationNotice").textContent="Conversation history can't be verified for this message.";
       conversationState.olderDone=true;conversationState.newerDone=true;
     }else{
       $("conversationNotice").textContent="";
     $("conversationNotice").hidden=true;
     }
   }else{
     if(msgs.length<r.page_size){
       if(mode==="older")conversationState.olderDone=true;
       else conversationState.newerDone=true;
     }
   }
   renderConversation();
   if(mode==="around"){
     jumpToCitedMessage();
   }else if(mode==="older"){
     conversationList.scrollTop=oldScroll+conversationList.scrollHeight-oldHeight;
   }
   $("conversationStatus").textContent=msgs.length?conversationState.rows.size+" messages displayed.":
      "No more "+mode+" messages available.";
 }catch(err){
   if(currentVersion===conversationState.version){
     $("conversationStatus").textContent="Could not load conversation: "+err.message;
   }
 }finally{
   if(currentVersion===conversationState.version){
     conversationState.busy=false;setConversationControls();
   }
 }
}
async function openConversation(guid){
 if(typeof guid!=="string"||!guid)return;
 conversationState.version++;
 conversationState.anchor=guid;
 conversationState.rows.clear();
 conversationState.busy=false;
 conversationState.olderDone=false;
 conversationState.newerDone=false;
 conversationList.replaceChildren();
 $("conversationTitle").textContent="Conversation";
 $("conversationSubtitle").textContent="Read-only message history";
 $("conversationNotice").textContent="";
 $("conversationNotice").hidden=true;
 $("conversationStatus").textContent="Opening cited message…";
 if(!conversationDialog.open)conversationDialog.showModal();
 await loadConversationPage("around");
}
$("conversationClose").onclick=()=>conversationDialog.close();
$("conversationEarlier").onclick=()=>loadConversationPage("older");
$("conversationLater").onclick=()=>loadConversationPage("newer");
$("conversationJump").onclick=jumpToCitedMessage;
conversationDialog.addEventListener("close",()=>{
 conversationState.version++;
 conversationState.anchor=null;
 conversationState.busy=false;
 conversationState.rows.clear();
 conversationList.replaceChildren();
});


/* Insights dashboard: all server-side aggregates, no raw texts or AI calls. */
let insightsData=null;
let insightsEpoch=0;
let insightsLoading=false;
const insightNum=n=>new Intl.NumberFormat().format(Math.max(0,Number(n)||0));
const insightMonthLabel=month=>{
 const parts=String(month).split("-").map(Number);
 if(parts.length!==2||!parts.every(Number.isFinite))return String(month);
 return new Intl.DateTimeFormat(undefined,{month:"short",year:"2-digit"}).format(new Date(parts[0],parts[1]-1,1));
};
function clearInsights(){
 clearAdvancedInsights();
 insightsEpoch++;
 insightsData=null;
 insightsLoading=false;
 $("insightsDashboard").hidden=true;
 $("insightsKpis").replaceChildren();
 $("insightsMonthly").replaceChildren();
 $("insightsTopChats").replaceChildren();
 $("insightsWords").replaceChildren();
 $("insightsStatus").textContent="Choose filters and click Load statistics.";
 $("insightsLoad").disabled=false;
 $("insightsLoad").textContent="Load statistics";
 $("insightsLoad").removeAttribute("aria-busy");
}
function insightMetric(label,value,note=""){
 const card=node("article","","insights-kpi");
 card.append(node("div",label,"meta"),node("strong",value));
 if(note)card.append(node("small",note));
 return card;
}
function insightRankedList(target,items,labelKey,countKey){
 target.replaceChildren();
 if(!items.length){
  target.append(node("p","No matching data for this filter.","meta"));
  return;
 }
 const max=Math.max(1,...items.map(row=>Number(row[countKey])||0));
 for(const row of items){
  const wrap=node("div","","insights-rank-row");
  const head=node("div","","insights-rank-head");
  const label=node("span",String(row[labelKey]||"Unknown"),"insights-rank-label");
  label.title=String(row[labelKey]||"Unknown");
  head.append(label,node("strong",insightNum(row[countKey])));
  const track=node("div","","insights-track");
  const fill=node("div","","insights-fill");
  fill.style.width=(100*(Number(row[countKey])||0)/max).toFixed(1)+"%";
  track.append(fill);
  wrap.append(head,track);
  target.append(wrap);
 }
}
function renderInsightsMonths(){
 const dest=$("insightsMonthly");
 dest.replaceChildren();
 if(!insightsData)return;
 const rows=Array.isArray(insightsData.monthly)?insightsData.monthly:[];
 if(!rows.length){
  dest.append(node("p","No activity in this date range.","meta"));
  return;
 }
 const series=$("insightsSeries").value;
 const max=Math.max(1,...rows.map(m=>Number(m[series])||0));
 const chart=node("div","","insights-chart");
 for(const m of rows){
  const count=Number(m[series])||0;
  const col=node("button","","insights-month-button");
  col.type="button";
  col.title=String(m.month)+": "+insightNum(count)+" "+series+" messages. Filter to month.";
  col.setAttribute("aria-label",col.title);
  const countLabel=node("span",insightNum(count),"insights-month-value");
  const column=node("span","","insights-month-column");
  const bar=node("span","","insights-month-bar");
  bar.style.height=Math.max(2,Math.round(124*count/max))+"px";
  column.append(bar);
  col.append(countLabel,column,node("span",insightMonthLabel(m.month),"insights-month-label"));
  col.addEventListener("click",()=>{
   const [year,month]=String(m.month).split("-").map(Number);
   if(!year||!month||month<1||month>12)return;
   $("insightsRange").value="custom";   updateInsightsDateFields();
   $("insightsStart").value=m.month+"-01";
   $("insightsEnd").value=m.month+"-"+String(new Date(year,month,0).getDate()).padStart(2,"0");
   loadInsights();
  });
  chart.append(col);
 }
 dest.append(chart);
}
function renderInsightsWords(){
 if(!insightsData)return;
 const key=$("insightsMeaningful").checked?"top_words_meaningful":"top_words_all";
 const words=Array.isArray(insightsData[key])?insightsData[key]:[];
 insightRankedList($("insightsWords"),words,"word","count");
}
function renderInsights(){
 if(!insightsData)return;
 const data=insightsData;
 $("insightsDashboard").hidden=false;
 const scope=data.filters||{};
 const selectedDates=[scope.start_date||"beginning",scope.end_date||"latest"].join(" to ");
 $("insightsScope").textContent="Range: "+selectedDates+
   " · "+(scope.conversation_type==="direct"?"One-to-one only":"All chats")+
   (scope.contact?" · Contact: "+scope.contact:"")+
   " · Timezone: "+(scope.timezone||"UTC");
 const total=Number(data.total)||0,sent=Number(data.sent)||0,received=Number(data.received)||0;
 const percent=(total?100*sent/total:0).toFixed(1)+"%";
 $("insightsKpis").replaceChildren(
   insightMetric("Total messages",insightNum(total)),
   insightMetric("Sent",insightNum(sent)),
   insightMetric("Received",insightNum(received)),
   insightMetric("Sent share",percent),
   insightMetric("Most-used sent word",data.top_words_all?.[0]?.word||"—")
 );
 insightRankedList($("insightsTopChats"),Array.isArray(data.top_chats)?data.top_chats:[],"label","total");
 renderInsightsMonths();
 renderInsightsWords();
}
async function loadInsights(){
 if(insightsLoading||!token)return;
 clearAdvancedInsights();
 const current=++insightsEpoch;
 const button=$("insightsLoad");
 const where=$("insightsStatus");
 insightsLoading=true;
 button.disabled=true;
 button.textContent="Loading…";
 button.setAttribute("aria-busy","true");
 where.textContent="Calculating statistics from your synchronized messages…";
 $("insightsDashboard").hidden=true;
 const payload={
   ...insightsDateParams(),
   contact:$("insightsContact").value.trim(),
   conversation_type:$("insightsConversationType").value,
   timezone:Intl.DateTimeFormat().resolvedOptions().timeZone||"UTC"
 };
 try{
   const response=await api("/api/insights",{
     method:"POST",body:JSON.stringify(payload)
   });
   if(current!==insightsEpoch)return;
   insightsData=response;
   renderInsights();
   where.textContent="Statistics loaded. Use the filters or click a month to explore.";
 }catch(err){
   if(current===insightsEpoch){
     insightsData=null;
     where.textContent="Couldn't load insights: "+err.message;
   }
 }finally{
   if(current===insightsEpoch){
     insightsLoading=false;
     button.disabled=false;
     button.textContent="Load statistics";
     button.removeAttribute("aria-busy");
   }
 }
}
$("insightsForm").onsubmit=e=>{e.preventDefault();loadInsights();};
$("insightsSeries").onchange=renderInsightsMonths;
$("insightsMeaningful").onchange=renderInsightsWords;
const insightsRange=$("insightsRange");
const currentInsightsYear=new Date().getFullYear();
for(let year=currentInsightsYear;year>=currentInsightsYear-12;year--){
 const option=node("option",String(year));
 option.value=String(year);
 insightsRange.append(option);
}
function updateInsightsDateFields(){
 const custom=insightsRange.value==="custom";
 for(const id of ["insightsStart","insightsEnd"]){
   $(id+"Field").hidden=!custom;
   $(id).disabled=!custom;
 }
}
function insightsDateParams(){
 const range=insightsRange.value;
 if(range==="custom")return {start_date:$("insightsStart").value,end_date:$("insightsEnd").value};
 if(range==="all")return {start_date:"",end_date:""};
 return {start_date:range+"-01-01",end_date:range+"-12-31"};
}
insightsRange.onchange=updateInsightsDateFields;
updateInsightsDateFields();

/* Advanced Insights: read-only statistics calculated in Supabase. */
let advancedEpoch=0;
let advancedLoading=false;
let advancedData=null;
function clearAdvancedInsights(){
 advancedEpoch++;
 advancedLoading=false;
 advancedData=null;
 $("advancedInsightsOutput").hidden=true;
 $("advancedInsightsKpis").replaceChildren();
 $("advancedHourly").replaceChildren();
 $("advancedWeekdays").replaceChildren();
 $("advancedStarts").replaceChildren();
 $("advancedStartChats").replaceChildren();
 $("advancedComparisons").replaceChildren();
 $("advancedComparisons").hidden=true;
 $("insightsCompareLoad").disabled=false;
 $("insightsCompareStatus").textContent="";
 $("advancedInsightsLoad").disabled=false;
 $("advancedInsightsStatus").textContent="";
}
function insightHourLabel(hour){
 return new Intl.DateTimeFormat(undefined,{hour:"numeric",hour12:true}).format(
   new Date(2026,0,1,hour,0,0));
}
function insightDuration(minutes,samples){
 if(!Number(samples))return "Not enough data";
 if(minutes===null||minutes===undefined)return "—";
 const n=Number(minutes);
 if(!Number.isFinite(n))return "—";
 return n<60?n.toFixed(1)+" min":(n/60).toFixed(1)+" hr";
}
function renderAdvancedInsights(){
 if(!advancedData)return;
 const data=advancedData;
 const {contact, conversation_type}=data.filters||{};
 const chatType=conversation_type==="direct"?"One-to-one chats":"All chats";
 const overview=contact?chatType+" matching "+contact:chatType+" across all contacts";
 $("advancedInsightsScope").textContent=overview;
 $("advancedInsightsOutput").hidden=false;
 const r=data.response_times||{};
 const s=data.conversation_starts||{};
 const myStarts=Number(s.by_me)||0,otherStarts=Number(s.by_others)||0;
 $("advancedInsightsKpis").replaceChildren(
  insightMetric("Your median reply delay",
     insightDuration(r.my_median_minutes,r.my_samples),
     insightNum(r.my_samples)+" direction switches sampled"),
  insightMetric("Their median reply delay",
     insightDuration(r.their_median_minutes,r.their_samples),
     insightNum(r.their_samples)+" direction switches sampled"),
  insightMetric("Your average reply delay",
     insightDuration(r.my_avg_minutes,r.my_samples)),
  insightMetric("Their average reply delay",
     insightDuration(r.their_avg_minutes,r.their_samples)),
  insightMetric("Sessions you started",insightNum(myStarts)),
  insightMetric("Sessions others started",insightNum(otherStarts))
 );
 const hours=(data.hourly||[]).map(x=>({
   label:insightHourLabel(x.hour),total:x.total
 }));
 insightRankedList($("advancedHourly"),hours,"label","total");
 const weekdays=["Monday","Tuesday","Wednesday","Thursday","Friday","Saturday","Sunday"];
 insightRankedList($("advancedWeekdays"),(data.weekdays||[]).map(x=>({
   label:weekdays[x.day-1]||"Unknown",total:x.total
 })),"label","total");
 const totalSessions=myStarts+otherStarts;
 const startSummary=node("p","","meta");
 startSummary.textContent=totalSessions
  ? ("You started "+(100*myStarts/totalSessions).toFixed(1)+
     "% of identifiable sessions; others started "+
     (100*otherStarts/totalSessions).toFixed(1)+"%.")
  : "No session starts could be identified for these filters.";
 $("advancedStarts").replaceChildren(startSummary);
 insightRankedList($("advancedStartChats"),(data.top_initiated_chats||[]).map(c=>({
   label:c.label+" (you "+insightNum(c.by_me)+
    " / others "+insightNum(c.by_others)+")",total:c.total
 })),"label","total");
}

function renderContactComparison(rows){
 const cards=node("div","","insights-compare-grid");
 for(const row of rows){
   const card=node("article","","insights-compare-card");
   card.append(node("h4",row.label));
   card.append(node("p","Total: "+insightNum(row.total)));
   card.append(node("p","Sent: "+insightNum(row.sent)+
     " · Received: "+insightNum(row.received)));
   card.append(node("p","Your estimated median reply: "+
     insightDuration(row.my_median_minutes,row.my_samples)));
   card.append(node("p","Your estimated average reply: "+
     insightDuration(row.my_avg_minutes,row.my_samples)));
   card.append(node("p","Reply samples: "+insightNum(row.my_samples),"meta"));
   cards.append(card);
 }
 const output=$("advancedComparisons");
 output.replaceChildren(cards);
 output.hidden=false;
}

function requestAdvancedInsights(filters){
 return api("/api/insights/advanced",{
   method:"POST",
   body:JSON.stringify({
     ...insightsDateParams(),
     conversation_type:$("insightsConversationType").value,
     timezone:Intl.DateTimeFormat().resolvedOptions().timeZone||"UTC",
     ...filters
   })
 });
}

async function loadAdvancedInsights(){
 if(advancedLoading||!token||!insightsData)return;
 const epoch=advancedEpoch;
 advancedLoading=true;
 $("advancedInsightsLoad").disabled=true;
 $("advancedInsightsOutput").hidden=true;
 $("advancedInsightsStatus").textContent="Analyzing activity and estimated response times…";
 try{
   const response=await requestAdvancedInsights({contact:$("insightsContact").value.trim()});
   if(epoch!==advancedEpoch)return;
   advancedData=response;
   renderAdvancedInsights();
   $("advancedInsightsStatus").textContent="Advanced insights loaded. Estimates are based on message ordering, not verified replies.";
 }catch(err){
   if(epoch===advancedEpoch){
     advancedData=null;
     $("advancedInsightsStatus").textContent="Couldn't load advanced insights: "+err.message;
   }
 }finally{
   if(epoch===advancedEpoch){
     advancedLoading=false;
     $("advancedInsightsLoad").disabled=false;
   }
 }
}
async function loadContactComparison(){
 const button=$("insightsCompareLoad");
 if(button.disabled||!token||!insightsData)return;
 const status=$("insightsCompareStatus");
 const a=$("advancedCompareA").value.trim();
 const b=$("advancedCompareB").value.trim();
 if(!a||!b){
   status.textContent="Enter both contact names.";
   return;
 }
 if(a.toLowerCase()===b.toLowerCase()){
   status.textContent="Choose two different contacts.";
   return;
 }
 const epoch=advancedEpoch;
 button.disabled=true;
 $("advancedComparisons").hidden=true;
 status.textContent="Comparing contacts…";
 try{
   const response=await requestAdvancedInsights({compare_a:a,compare_b:b});
   if(epoch!==advancedEpoch)return;
   if(response.comparisons?.length!==2)throw new Error("Comparison data was unavailable.");
   renderContactComparison(response.comparisons);
   status.textContent="";
 }catch(err){
   if(epoch===advancedEpoch)status.textContent="Couldn't compare contacts: "+err.message;
 }finally{
   if(epoch===advancedEpoch)button.disabled=false;
 }
}

$("insightsCompareForm").onsubmit=e=>{
 e.preventDefault();
 loadContactComparison();
};
$("advancedInsightsForm").onsubmit=e=>{
 e.preventDefault();
 loadAdvancedInsights();
};


/* Main feature tabs: retain in-tab form drafts while switching tools.
 * Only the selected TAB NAME is stored in sessionStorage, never message
 * content, question text, results or statistics.
 */
const featureNames=["ask","insights","settings"];
const featureTabNav=$("featureTabs");
function showFeatureTab(name,{remember=true,focus=false,scroll=false}={}){
 // Migrate saved tabs from the older six-tab layout to the closest
 // discoverable tool without carrying over search text or private content.
 if(name==="keyword"){
  $("advancedSearchDrawer").open=true;
  $("legacyToolsDrawer").open=true;
  name="settings";
 }else if(name==="semantic"){
  $("indexingToolsDrawer").open=true;
  name="settings";
 }else if(name==="smart"||name==="legacy"){
  $("legacyToolsDrawer").open=true;
  $(name==="smart"?"smartSearchDrawer":"legacyAskDrawer").open=true;
  name="settings";
 }
 if(!featureNames.includes(name))name="ask";
 for(const key of featureNames){
  const selected=key===name;
  const tab=$("tab-"+key);
  const panel=$("panel-"+key);
  tab.setAttribute("aria-selected",String(selected));
  tab.tabIndex=selected?0:-1;
  panel.hidden=!selected;
 }
 if(remember)sessionStorage.setItem("mm_active_tab",name);
 if(focus)$("tab-"+name).focus();
 if(scroll){
  // Bring the start of the selected feature into view, even if the
  // previous feature contained a very long Insights chart.
  featureTabNav.scrollIntoView({block:"start",behavior:"auto"});
  $("tab-"+name).scrollIntoView({block:"nearest",inline:"nearest"});
 }
}
featureNames.forEach(name=>{
 const tab=$("tab-"+name);
 tab.addEventListener("click",()=>{
  showFeatureTab(name,{scroll:true});
  status("");
 });
});
featureTabNav.addEventListener("keydown",event=>{
 const name=event.target?.id?.replace(/^tab-/,"");
 if(!featureNames.includes(name))return;
 const current=featureNames.indexOf(name);
 let next;
 switch(event.key){
  case "ArrowRight":next=(current+1)%featureNames.length;break;
  case "ArrowLeft":next=(current-1+featureNames.length)%featureNames.length;break;
  case "Home":next=0;break;
  case "End":next=featureNames.length-1;break;
  default:return;
 }
 event.preventDefault();
 showFeatureTab(featureNames[next],{focus:true,scroll:true});
 status("");
});
function resetFeatureTabs(){
 sessionStorage.removeItem("mm_active_tab");
 // Private search results and text inputs are never carried across
 // sign-outs or an expired login. Switches between tabs do NOT clear them.
 for(const formId of ["searchForm","retrieveForm","semanticSearchForm","askForm"]){
  $(formId).reset();
 }
 for(const outId of ["results","retrieveResults","semanticResults","answer","semanticStatus"]){
  $(outId).replaceChildren();
 }
 $("semanticProgress").value=0;
 $("semanticPercent").textContent="Progress will appear after checking status.";
 $("advancedSearchDrawer").open=false;
 $("legacyToolsDrawer").open=false;
 $("smartSearchDrawer").open=false;
 $("legacyAskDrawer").open=false;
 $("indexingToolsDrawer").open=true;
 showFeatureTab("ask",{remember:false});
}
showFeatureTab(token?sessionStorage.getItem("mm_active_tab"):"ask",{remember:!!token});
