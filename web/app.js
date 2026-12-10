import {createInsights} from './features/insights.mjs';
import {createConversationViewer} from './features/conversation.mjs';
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

const insights=createInsights({$,api,node,isSignedIn:()=>!!token});
const conversationViewer=createConversationViewer({$,api,node,displayTime});
function clearInsights(){insights.clear();}
function openConversation(guid){return conversationViewer.open(guid);}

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
