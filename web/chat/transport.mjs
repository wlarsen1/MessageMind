// Authenticated POST streaming: only server-verified paragraphs become visible.
import {validateResponse} from './state.mjs';
export const progressLabels=Object.freeze({planning:'Understanding your question…',searching:'Looking through your synced messages…',verifying:'Checking the answer against its sources…'});
const incomplete=()=>new Error('The response ended before it was complete. You can retry this question.');
export async function readAnswerStream(response,{onProgress=()=>{},onPartial=()=>{},signal}={}){
 if(!response.headers.get('content-type')?.includes('text/event-stream'))return validateResponse(await response.json());
 if(!response.body)throw incomplete();
 const reader=response.body.getReader(),decoder=new TextDecoder();
 let buffer='',total=0,complete=null;
 const insights=[],sources=new Map();
 function frame(block){
  if(!block.trim()||block.startsWith(':'))return;
  const lines=block.split('\n');
  const event=lines.find(line=>line.startsWith('event:'))?.slice(6).trim();
  const raw=lines.filter(line=>line.startsWith('data:')).map(line=>line.slice(5).trimStart()).join('\n');
  const data=JSON.parse(raw);
  if(complete)throw incomplete();
  if(event==='error'){
   const messages={context_expired:'Conversation context expired or changed. Start a new conversation.',plan_invalid:'I could not interpret that request reliably. Specify the person, conversation type, or time period you want me to search.',
    openai_account_limit:'OpenAI blocked the request because of an API credit or account limit. Check the API account’s billing and limits before retrying. This does not mean your messages are missing.',
    openai_rate_limit:'OpenAI is limiting requests right now. Wait before retrying. This does not mean your messages are missing.',
    openai_limit:'OpenAI rejected the request (HTTP 429). The response did not identify whether this was a rate, credit, or account limit. This does not mean your messages are missing.',
    openai_access:'OpenAI did not authorize the request. Check MessageMind’s API key and permissions before retrying.',
    openai_unavailable:'The OpenAI request could not be completed. Please try again later. This does not mean your messages are missing.',
    database_cancelled:'The message database canceled the lookup, possibly because it took too long. Please retry your question.',
    database_unavailable:'The message database could not complete the lookup. Please retry later.'};
   const error=new Error(messages[data.code]||'The message investigation could not be completed. Please retry your question.');
   if(data.search_trace?.version===1)error.search_trace=data.search_trace;
   throw error;
  }
  if(event==='progress'){
   if(!Object.hasOwn(progressLabels,data.stage))throw incomplete();
   onProgress(data.stage);
  }else if(event==='paragraph'){
   if(data.id!==insights.length+1||data.id>5||typeof data.insight?.text!=='string'||!data.insight.text.trim()||!Array.isArray(data.insight.source_ids)||!Array.isArray(data.sources))throw incomplete();
   const refs=new Set(data.insight.source_ids);
   for(const source of data.sources){
    if(typeof source.ref!=='string'||!refs.has(source.ref)||!source.guid)throw incomplete();
    if(sources.has(source.ref)&&JSON.stringify(sources.get(source.ref))!==JSON.stringify(source))throw incomplete();
    sources.set(source.ref,source);
   }
   if([...refs].some(ref=>!sources.has(ref)))throw incomplete();
   insights.push({text:data.insight.text,source_ids:[...data.insight.source_ids]});
   onPartial({answer:insights.map(item=>item.text).join('\n'),insights:[...insights],sources:[...sources.values()]});
  }else if(event==='complete'){
   complete=validateResponse(data.response);
   // A final event may add metadata, but cannot rewrite anything already shown.
   if(insights.length&&(JSON.stringify(complete.insights)!==JSON.stringify(insights)||JSON.stringify(complete.sources)!==JSON.stringify([...sources.values()])))throw incomplete();
  }else throw incomplete();
 }
 const abort=()=>{void reader.cancel().catch(()=>{});};
 signal?.addEventListener('abort',abort,{once:true});
 try{
  while(true){
   if(signal?.aborted)throw new DOMException('Stopped','AbortError');
   const {value,done}=await reader.read();
   if(signal?.aborted)throw new DOMException('Stopped','AbortError');
   if(done)break;
   total+=value.byteLength;if(total>1000000)throw incomplete();
   buffer+=decoder.decode(value,{stream:true});buffer=buffer.replace(/\r\n/g,'\n');
   if(buffer.length>200000)throw incomplete();
   let boundary;
   while((boundary=buffer.indexOf('\n\n'))>=0){frame(buffer.slice(0,boundary));buffer=buffer.slice(boundary+2);}
   if(complete)return complete;
  }
  throw incomplete();
 }finally{
  signal?.removeEventListener('abort',abort);
  await reader.cancel().catch(()=>{});reader.releaseLock();
 }
}
