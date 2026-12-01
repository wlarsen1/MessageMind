import {createChatController} from './chat/controller.mjs';
import {readAnswerStream} from './chat/transport.mjs';
import {createChatView} from './chat/view.mjs';
let chatController=null,chatView=null;
let token=sessionStorage.getItem("mm_token")||"";const $=id=>document.getElementById(id);function status(s){$("status").textContent=s}function view(){
 $("loginPanel").hidden=!!token;$("appPanel").hidden=!token;
 $("accountMenu").hidden=!token;$("signedInDot").hidden=!token;
 document.body.dataset.authenticated=String(!!token);
}view();async function api(path,options={}){
 const {timeoutMs=0,readResponse=null,signal:externalSignal,...requestOptions}=options;
 const headers={"Content-Type":"application/json",...(token?{"Authorization":"Bearer "+token}:{})};
 const controller=timeoutMs>0?new AbortController():null;
 const cancel=()=>controller?.abort();
 externalSignal?.addEventListener('abort',cancel,{once:true});
 if(externalSignal?.aborted)cancel();
 const timer=controller?setTimeout(()=>controller.abort(),timeoutMs):null;
 try{
   let response;
   try{
     response=await fetch(path,{...requestOptions,
       headers:{...headers,...(requestOptions.headers||{})},
       signal:controller?.signal||externalSignal});
   }catch(err){
     if(externalSignal?.aborted)throw new DOMException("Stopped","AbortError");
     if(err?.name==="AbortError"){
       throw new Error("MessageMind did not respond within "+Math.round(timeoutMs/1000)+
                       " seconds. The server may be busy. You can retry your question.");
     }
     throw new Error("Could not connect to MessageMind. Check your connection and Render service, then try again.");
   }
   if(response.ok&&readResponse){
     try{return await readResponse(response,controller?.signal||externalSignal);}
     catch(error){
       if(error?.name==='AbortError'&&!externalSignal?.aborted)throw new Error('The response timed out before it was complete. You can retry this question.');
       throw error;
     }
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
     const error=new Error(reason);
     if(data.search_trace?.version===1)error.search_trace=data.search_trace;
     throw error;
   }
   return data;
 }finally{
   if(timer!==null)clearTimeout(timer);
   externalSignal?.removeEventListener('abort',cancel);
 }
}
$("loginForm").onsubmit=async e=>{e.preventDefault();const button=$("loginButton");if(button.disabled)return;button.disabled=true;button.textContent="Signing in…";button.setAttribute("aria-busy","true");status("Signing in…");try{const r=await api("/api/login",{method:"POST",body:JSON.stringify({email:$("email").value,password:$("password").value})});token=r.access_token;sessionStorage.setItem("mm_token",token);$("password").value="";view();status("")}catch(err){status(err.message)}finally{button.disabled=false;button.textContent="Sign in";button.removeAttribute("aria-busy")}};$("logout").onclick=()=>{if($("conversationDialog").open)$("conversationDialog").close();clearAIChat();clearInsights();resetFeatureTabs();token="";sessionStorage.removeItem("mm_token");view();status("Signed out")};function displayTime(iso){const d=new Date(iso);if(Number.isNaN(d.getTime()))return iso||"Unknown date";return new Intl.DateTimeFormat(undefined,{year:"numeric",month:"short",day:"numeric",hour:"numeric",minute:"2-digit",hour12:true,timeZoneName:"short"}).format(d)};function node(tag,text,cls){const e=document.createElement(tag);e.textContent=text;if(cls)e.className=cls;return e}$("searchForm").onsubmit=async e=>{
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

// The chat modules own submitted turns, answer rendering and viewport scrolling.
function clearAIChat(){chatController?.clear();}
chatView=createChatView({
 submit:question=>chatController.submit(question),retry:id=>chatController.retry(id),
 choose:(id,choice)=>chatController.choose(id,choice),clear:()=>chatController.clear(),
 stop:()=>chatController.stop(),displayTime,openConversation,
});
chatController=createChatController({
 request:(payload,hooks)=>api("/api/assistant/answer",{method:"POST",timeoutMs:150000,
  headers:{Accept:'text/event-stream'},signal:hooks.signal,body:JSON.stringify(payload),
  readResponse:(response,signal)=>readAnswerStream(response,{...hooks,signal})}),
 onChange:(state,event)=>chatView.render(state,event),
});
chatView.render(chatController.snapshot(),{type:"init"});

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


// Native disclosure keeps account actions keyboard-accessible and out of the header.
const accountMenu=$("accountMenu");
document.addEventListener("pointerdown",event=>{if(!accountMenu.contains(event.target))accountMenu.open=false;});
document.addEventListener("keydown",event=>{
 if(event.key==="Escape"&&accountMenu.open){accountMenu.open=false;accountMenu.querySelector("summary").focus();}
});
$("logout").addEventListener("click",()=>{accountMenu.open=false;});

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
 document.body.dataset.feature=name;
 if(typeof chatView!=="undefined"&&chatView)requestAnimationFrame(()=>chatView.activate());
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
