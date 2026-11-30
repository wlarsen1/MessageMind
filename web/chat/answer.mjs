import {el} from './dom.mjs';
import {icon} from './icons.mjs';
import {renderEvidence,sourceId} from './evidence.mjs';

export function cleanAnswerCitations(answer){
 return String(answer||'').replace(/[ \t]*\[(?:M\d+)(?:\s*,\s*M\d+)*\]/gi,'')
  .replace(/[ \t]+([,.;!?])/g,'$1').replace(/ {2,}/g,' ').trim();
}
export function renderAnswer(response,turnId,{displayTime,openConversation,onChoose}){
 const fragment=document.createDocumentFragment();
 const answer=el('div','','chat-answer');
 const evidence=renderEvidence(response,turnId,{displayTime,openConversation});
 const insights=Array.isArray(response.insights)?response.insights.filter(item=>item&&typeof item.text==='string'):[];
 if(insights.length){
  const list=el('ul','','chat-insights');
  const indices=new Map((response.sources||[]).map((source,index)=>[source.ref,index]));
  for(const insight of insights){
   const item=el('li',insight.text);
   for(const ref of insight.source_ids||[]){
    const index=indices.get(ref);if(index===undefined)continue;
    const citation=el('a',String(index+1),'chat-citation');citation.href='#'+sourceId(turnId,index);
    citation.setAttribute('aria-label','Open source '+(index+1));
    citation.addEventListener('click',event=>{
     event.preventDefault();evidence.open=true;
     const target=document.getElementById(sourceId(turnId,index));
     target?.scrollIntoView({block:'center',behavior:'instant'});target?.focus({preventScroll:true});
    });
    item.append(document.createTextNode(' '),citation);
   }
   list.append(item);
  }
  answer.append(list);
 }else{
  for(const paragraph of cleanAnswerCitations(response.answer).split(/\n\s*\n/))answer.append(el('p',paragraph));
 }
 fragment.append(answer);
 if(response.insufficient_evidence&&!response.contact_choices?.length){
  fragment.append(el('p','The available evidence is limited.','chat-limitation'));
 }
 if(response.contact_choices?.length){
  const picker=el('section','','contact-choice-picker');
  picker.append(el('h3','Which contact did you mean?'));
  const choices=el('div','','contact-choice-list');
  for(const choice of response.contact_choices){
   const button=el('button','','secondary contact-choice-option');button.type='button';button.dataset.chatChoice=String(turnId);
   button.append(el('span',choice.label||'Unknown contact','contact-choice-name'));
   const info=[choice.sender||'',choice.latest_timestamp?'Latest message: '+displayTime(choice.latest_timestamp):''].filter(Boolean).join(' · ');
   if(info)button.append(el('span',info,'contact-choice-details'));
   button.addEventListener('click',()=>onChoose(turnId,choice));choices.append(button);
  }
  picker.append(choices);fragment.append(picker);
 }
 const actions=el('div','','chat-answer-actions');
 const copy=el('button','','chat-icon-button');copy.type='button';copy.append(icon('copy'));
 copy.setAttribute('aria-label','Copy answer');copy.title='Copy answer';
 const copyStatus=el('span','','chat-copy-status');copyStatus.setAttribute('role','status');
 copy.addEventListener('click',async()=>{
  try{await navigator.clipboard.writeText(response.answer);copyStatus.textContent='Copied';}
  catch{copyStatus.textContent='Could not copy. Select the answer text to copy it.';}
 });
 actions.append(evidence,copy,copyStatus);fragment.append(actions);return fragment;
}
