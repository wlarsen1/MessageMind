import {progressLabels} from './transport.mjs';
import {el} from './dom.mjs';
import {icon} from './icons.mjs';
import {renderAnswer} from './answer.mjs';
import {renderSearchTrace} from './trace.mjs';
import {createChatScroll} from './scroll.mjs';

export function createChatView({submit,retry,choose,clear,stop,displayTime,openConversation}){
 const get=id=>document.getElementById(id);
 const shell=get('aiAssistantCard'),viewport=get('chatViewport'),thread=get('chatMessages');
 const composer=get('aiAnswerQuestion'),send=get('aiAnswerButton'),notice=get('chatComposerStatus');
 const scroll=createChatScroll(viewport),rendered=new Map();
 function resizeComposer(){composer.style.height='auto';composer.style.height=Math.min(180,composer.scrollHeight)+'px';}
 function ask(){if(submit(composer.value)){composer.value='';resizeComposer();composer.focus({preventScroll:true});}}
 get('aiAnswerForm').addEventListener('submit',event=>{event.preventDefault();ask();});
 composer.addEventListener('input',()=>{resizeComposer();notice.textContent='';});
 composer.addEventListener('keydown',event=>{
  if(event.key==='Enter'&&!event.shiftKey&&!event.isComposing){event.preventDefault();ask();}
 });
 get('aiStopButton').addEventListener('click',()=>stop());
 get('aiNewChatButton').addEventListener('click',()=>{clear();composer.focus();});
 for(const button of get('chatSuggestions').querySelectorAll('button')){
  button.addEventListener('click',()=>{composer.value=button.dataset.question;resizeComposer();composer.focus();});
 }
 function createTurn(turn){
  const article=el('article','','chat-turn');article.dataset.turnId=String(turn.id);
  const user=el('div','','chat-user-row');
  const question=el('div',turn.question,'chat-question');user.append(question);
  const assistant=el('div','','chat-assistant');
  const label=el('div','','chat-assistant-label');label.append(icon('chat'),el('span','MessageMind'));
  const body=el('div','','chat-response');body.id='chat-response-'+turn.id;
  assistant.append(label,body);article.append(user,assistant);thread.append(article);
  return {article,body,turn:null};
 }
 function render(state,event){
  if(event.type==='validation'){notice.textContent=event.message;composer.focus();return;}
  if(!state.turns.length){
   rendered.clear();thread.replaceChildren();composer.value='';resizeComposer();scroll.reset();
  }
  const announcer=get('chatAnnouncer');
  if(event.type==='pending')announcer.textContent='Looking through your synced messages…';
  else if(event.type==='complete')announcer.textContent=state.turns.at(-1)?.response?.contact_choices?.length?'Choose a contact to continue.':'Answer ready.';
  else if(event.type==='clear')announcer.textContent='New conversation.';
  else if(event.type==='progress')announcer.textContent=progressLabels[state.turns.at(-1)?.progress]||'';
  else if(event.type==='stopped')announcer.textContent='Response stopped. The answer is incomplete.';
  else if(event.type==='error')announcer.textContent='The answer could not be completed.';
  const active=state.turns.length>0;
  shell.dataset.mode=active?'conversation':'welcome';
  get('chatWelcome').hidden=active;get('chatSuggestions').hidden=active;get('chatToolbar').hidden=!active;
  get('chatDisclaimer').hidden=!active;get('chatWelcomeDescription').hidden=active;
  composer.placeholder=active?'Ask a follow-up…':'Ask MessageMind…';
  send.hidden=state.busy;get('aiStopButton').hidden=!state.busy;
  send.disabled=state.busy;send.setAttribute('aria-label',state.busy?'Answer in progress':'Send question');
  thread.setAttribute('aria-busy',String(state.busy));
  notice.textContent='';
  for(const turn of state.turns){
   const entry=rendered.get(turn.id)||createTurn(turn);rendered.set(turn.id,entry);
   if(entry.turn===turn)continue;
   if(entry.turn?.response===turn.response&&entry.turn?.status===turn.status){
    const pending=entry.body.querySelector('.chat-pending');
    if(pending)pending.textContent=progressLabels[turn.progress]||'Looking through your synced messages…';
    entry.turn=turn;continue;
   }
   const disclosureOpen=entry.body.querySelector('details')?.open;
   entry.turn=turn;entry.body.replaceChildren();
   if(turn.response)entry.body.append(renderAnswer(turn.response,turn.id,{displayTime,openConversation,onChoose:choose}));
   if(disclosureOpen&&entry.body.querySelector('details'))entry.body.querySelector('details').open=true;
   if(turn.status==='pending'){
    const pending=el('p',progressLabels[turn.progress]||'Looking through your synced messages…','chat-pending');
    entry.body.append(pending);
   }else if(turn.status==='error'||turn.status==='stopped'){
    const error=el('div','','chat-request-error');error.setAttribute('role','alert');
    if(turn.response&&turn.status==='error')error.append(el('p','Response interrupted. The paragraphs shown passed checks, but the answer is incomplete.'));
    error.append(el('p',turn.error));
    const trace=renderSearchTrace(turn.search_trace);if(trace)error.append(trace);
    const button=el('button','Retry question','secondary');button.type='button';button.dataset.chatRetry=String(turn.id);
    button.addEventListener('click',()=>retry(turn.id));error.append(button);entry.body.append(error);
   }
  }
  const latest=state.turns.at(-1)?.id;
  for(const button of thread.querySelectorAll('[data-chat-choice],[data-chat-retry]')){
   button.disabled=state.busy||Number(button.dataset.chatChoice||button.dataset.chatRetry)!==latest;
  }
  scroll.refresh();
  if(event.type==='submitted')scroll.toTurn(rendered.get(event.id).article);
 }
 return {render,activate(){scroll.refresh();resizeComposer();}};
}
