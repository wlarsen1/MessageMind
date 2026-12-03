import {el} from './dom.mjs';

const stages={setup:'Setup',planning:'Understanding the question',searching:'Retrieving messages',verifying:'Checking the answer'};
const scopes={author:'Messages written by',direct:'One-to-one messages with',group:'Group chat'};
const statuses={complete:'Completed',failed:'Could not complete',needs_clarification:'Needs clarification',insufficient_evidence:'Evidence was insufficient'};
const limit=(value,max=250)=>typeof value==='string'?value.slice(0,max):'';
export function renderSearchTrace(trace){
 if(trace?.version!==1)return null;
 const details=el('details','','chat-search-trace');
 details.append(el('summary','Private search trace'));
 const body=el('div','','chat-trace-body');
 body.append(el('p','Visible in this signed-in tab only. Not saved in application logs or sent with follow-ups. Message text is omitted.','meta'));
 body.append(el('p',statuses[trace.status]||'Search diagnostics'));
 if(trace.failure_stage)body.append(el('p','Failed during: '+(stages[trace.failure_stage]||'request processing')));
 if(trace.last_problem)body.append(el('p','Last recorded problem: '+limit(trace.last_problem.operation)+' · '+limit(trace.last_problem.status)));
 if(trace.upstream_failure)body.append(el('p','Service rejection: '+limit(trace.upstream_failure.service)+' · HTTP '+Number(trace.upstream_failure.http_status)+
  (trace.upstream_failure.database_code?' · database code '+limit(trace.upstream_failure.database_code):
   trace.upstream_failure.provider_code?' · '+limit(trace.upstream_failure.provider_code):' · cause not identified')));
 for(const [field,label] of [['message_dates','Messages sent'],['event_dates','Events happening']]){
  const window=trace.dates?.[field];
  const period=trace.date_status&&trace.date_status!=='planned'?'Not determined':
   window?limit(window.start_date,10)+' through '+limit(window.end_date,10):'No date restriction';
  body.append(el('p',label+': '+period+(trace.timezone?' ('+limit(trace.timezone,64)+')':'')));
 }
 if(trace.identity_resolved===false)body.append(el('p','Identity or date clarification was needed before message retrieval.'));
 if(trace.global_direction)body.append(el('p','All conversations · '+limit(trace.global_direction)));
 for(const subject of (trace.subjects||[]).slice(0,4)){
  body.append(el('p',(scopes[subject.scope]||'Subject')+' '+limit(subject.name)+' · '+limit(subject.direction)+
   (subject.chat_id?' · Chat ID: '+limit(subject.chat_id):'')));
 }
 if(trace.strategy)body.append(el('p','Evidence strategy: '+limit(trace.strategy)));
 if(trace.resolutions?.length){
  body.append(el('h4','Contact and group matching'));
  const list=el('ul');
  for(const match of trace.resolutions.slice(0,16))list.append(el('li',limit(match.reference,100)+' · '+limit(match.kind)+' · '+limit(match.status)+
   ((match.candidates||[]).length?' · '+match.candidates.slice(0,20).map(c=>limit(c.name)+(c.chat_id?' [Chat ID: '+limit(c.chat_id)+']':'')).join('; '):'')));
  body.append(list);
 }
 if(trace.searches?.length){
  body.append(el('h4','Search boundaries'));
  const list=el('ul');
  for(const search of trace.searches.slice(0,48))list.append(el('li',limit(search.kind)+' · '+limit(search.scope)+' '+limit(search.target)+
   ' · '+(search.start_date?limit(search.start_date,10):'no start date')+' through '+(search.end_date?limit(search.end_date,10):'no end date')+
   ' · '+limit(search.direction)+' · '+(search.query_present?'with topic words':'without topic words')+
   ' · '+Number(search.returned||0)+' returned / '+Number(search.total_count||0)+' matched'));
  body.append(list);
 }
 body.append(el('h4','Retrieved message references'));
 if(!trace.evidence?.length)body.append(el('p','No message references were retained. This does not prove no messages exist.'));
 const messages=el('ul');
 for(const row of (trace.evidence||[]).slice(0,36)){
  messages.append(el('li',[limit(row.ref),limit(row.conversation),limit(row.timestamp,40),limit(row.direction),
   row.context_only?'surrounding context':'primary evidence',row.cited?'cited in answer':'not cited',
   'Message ID: '+limit(row.message_id),'Chat ID: '+(limit(row.chat_id)||'unavailable')].join(' · ')));
 }
 body.append(messages);
 if(trace.events?.length){
  body.append(el('h4','Processing steps'));
  const list=el('ol');
  for(const event of trace.events.slice(0,64))list.append(el('li',(stages[event.stage]||'Setup')+' · '+limit(event.operation)+' · '+limit(event.status)+
   (Number.isFinite(event.new_evidence)?' · '+event.new_evidence+' new message references':'')+
   (Number.isFinite(event.rejected_claims)?' · '+event.accepted_claims+' claims retained, '+event.rejected_claims+' rejected':'')));
  body.append(list);
 }
 if(trace.truncated)body.append(el('p','Trace shortened to keep diagnostics bounded.'));
 details.append(body);return details;
}
