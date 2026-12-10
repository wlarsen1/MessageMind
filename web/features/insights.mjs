/** Statistics dashboard, advanced activity and contact comparisons. */
export function createInsights({$,api,node,isSignedIn}){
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
 if(insightsLoading||!isSignedIn())return;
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
 if(advancedLoading||!isSignedIn()||!insightsData)return;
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
 if(button.disabled||!isSignedIn()||!insightsData)return;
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


return {clear:clearInsights};
}
