let token=sessionStorage.getItem("mm_token")||"";const $=id=>document.getElementById(id);function status(s){$("status").textContent=s}function view(){$("loginPanel").hidden=!!token;$("appPanel").hidden=!token}view();async function api(path,options={}){const headers={"Content-Type":"application/json",...(token?{"Authorization":"Bearer "+token}:{})};const response=await fetch(path,{...options,headers:{...headers,...(options.headers||{})}});const data=await response.json();if(!response.ok){if(response.status===401){token="";sessionStorage.removeItem("mm_token");view()}throw Error((data.error||"Request failed")+(data.upstream_status?" ("+(data.stage==="openai"?"OpenAI":"Supabase")+" HTTP "+data.upstream_status+")":""))}return data}$("loginForm").onsubmit=async e=>{e.preventDefault();status("Signing in…");try{const r=await api("/api/login",{method:"POST",body:JSON.stringify({email:$("email").value,password:$("password").value})});token=r.access_token;sessionStorage.setItem("mm_token",token);$("password").value="";view();status("Signed in")}catch(err){status(err.message)}};$("logout").onclick=()=>{token="";sessionStorage.removeItem("mm_token");view();status("Signed out")};function displayTime(iso){const d=new Date(iso);if(Number.isNaN(d.getTime()))return iso||"Unknown date";return new Intl.DateTimeFormat(undefined,{year:"numeric",month:"short",day:"numeric",hour:"numeric",minute:"2-digit",hour12:true,timeZoneName:"short"}).format(d)};function node(tag,text,cls){const e=document.createElement(tag);e.textContent=text;if(cls)e.className=cls;return e}$("searchForm").onsubmit=async e=>{e.preventDefault();const area=$("results");area.replaceChildren();status("Searching…");try{const params=new URLSearchParams({q:$("keyword").value,contact:$("contact").value,limit:"75"});const rows=await api("/api/messages?"+params);for(const m of rows){const card=node("article","","message");card.append(node("div",`${displayTime(m.timestamp)} · ${m.direction} · ${m.contact_name||m.sender||m.conversation||"Unknown"}`,"meta"),node("div",m.body));area.append(card)}status(`${rows.length} results`)}catch(err){status(err.message)}};$("askForm").onsubmit=async e=>{e.preventDefault();$("answer").textContent="";if(!$("askConsent").checked){status("Check the AI excerpt consent box first.");return}status("Asking…");try{const r=await api("/api/ask",{method:"POST",body:JSON.stringify({question:$("question").value,keyword:$("askKeyword").value,consent:true})});$("answer").textContent=r.answer;status("Answer returned; verify against original texts.")}catch(err){status(err.message)}};$("retrieveForm").onsubmit=async e=>{e.preventDefault();const area=$("retrieveResults");area.replaceChildren();status("Finding relevant messages…");try{const params=new URLSearchParams({question:$("retrieveQuestion").value,contact:$("retrieveContact").value});const data=await api("/api/retrieve?"+params);area.append(node("p",data.matches.length+" potential matches · keyword matching (not AI analysis)","meta"));for(const m of data.matches){const card=node("article","","message");card.append(node("div",displayTime(m.timestamp)+" · "+m.direction+" · "+(m.contact_name||m.sender||m.conversation||"Unknown"),"meta"),node("div",m.body));area.append(card)}status(data.matches.length+" potential matches found")}catch(err){status(err.message)}};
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
 if(!$("indexConsent").checked){status("Check the indexing consent box first.");return}
 const button=$("semanticIndexButton");button.disabled=true;status("Indexing a small batch…");
 try{
  const r=await api("/api/semantic/index",{method:"POST",
    body:JSON.stringify({consent:true,limit:10})});
  status(r.indexed_now+" messages indexed. "+(r.complete?"All available messages were already indexed.":"Only this batch was sent to OpenAI."));
  $("indexConsent").checked=false;
  await updateSemanticStatus();
 }catch(err){$("semanticStatus").textContent="Indexing failed: "+err.message;status(err.message)}finally{button.disabled=false}
};
$("semanticSearchForm").onsubmit=async e=>{
 e.preventDefault();const area=$("semanticResults");area.replaceChildren();
 if(!$("semanticConsent").checked){status("Check the question consent box first.");return}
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
 if(!$("indexConsent").checked){status("Agree to indexing before starting.");return}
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
   $("indexConsent").checked=false;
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
