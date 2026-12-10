/** Read-only cited-thread viewer; request and formatting dependencies come from the shell. */
export function createConversationViewer({$,api,node,displayTime}){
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


return {open:openConversation,close:()=>conversationDialog.close()};
}
