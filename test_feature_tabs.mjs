/** Exercise the isolated tab controller in Node without a browser or external packages. */
import assert from "node:assert/strict";
import {readFileSync} from "node:fs";
import {runInNewContext} from "node:vm";
import test from "node:test";

const appSource=readFileSync("app.js","utf8");
const marker="/* Main feature tabs:";
const start=appSource.indexOf(marker);
if(start<0)throw new Error("Tab controller not found");
const tabSource=appSource.slice(start);
const names=["ask","keyword","smart","semantic","legacy","insights"];

function harness({savedTab="insights",authenticated=true}={}){
 const elements=new Map();
 let lastStatus="not cleared";
 const values=new Map([["mm_active_tab",savedTab]]);
 const storage={
  getItem(key){return values.get(key)||null},
  setItem(key,value){values.set(key,value)},
  removeItem(key){values.delete(key)}
 };
 function element(id){
  if(!elements.has(id)){
   elements.set(id,{
    id,value:"unsent draft",checked:true,hidden:false,tabIndex:-1,
    attrs:{},listeners:{},resetCount:0,clearCount:0,focusCount:0,
    setAttribute(k,v){this.attrs[k]=v},
    addEventListener(k,fn){this.listeners[k]=fn},
    focus(){this.focusCount++},
    scrollIntoView(){this.scrolled=true},
    reset(){this.resetCount++},
    replaceChildren(){this.clearCount++}
   });
  }
  return elements.get(id);
 }
 const ctx={
  token:authenticated?"valid-token":"",
  sessionStorage:storage,
  $:element,
  status(text){lastStatus=text}
 };
 runInNewContext(tabSource,ctx);
 return {ctx,element,values,storage,status:()=>lastStatus};
}

test("restores only the active tab for an already signed-in session",()=>{
 const h=harness();
 assert.equal(h.element("panel-insights").hidden,false);
 assert.equal(h.element("panel-ask").hidden,true);
 assert.equal(h.element("tab-insights").attrs["aria-selected"],"true");
 assert.equal(h.element("tab-ask").tabIndex,-1);
 assert.equal(h.values.get("mm_active_tab"),"insights");
});

test("logged-out sessions always start on Ask AI",()=>{
 const h=harness({authenticated:false});
 assert.equal(h.element("panel-ask").hidden,false);
 assert.equal(h.element("panel-insights").hidden,true);
});

test("clicking a tab preserves drafts and existing result cards",()=>{
 const h=harness({savedTab:"ask"});
 const draft=h.element("keyword");
 const output=h.element("results");
 draft.value="golf plans";
 const clearedBefore=output.clearCount;
 h.element("tab-keyword").listeners.click();
 assert.equal(h.element("panel-keyword").hidden,false);
 assert.equal(h.element("panel-ask").hidden,true);
 assert.equal(draft.value,"golf plans");
 assert.equal(output.clearCount,clearedBefore);
 assert.equal(h.values.get("mm_active_tab"),"keyword");
 assert.equal(h.status(),"");
});

test("keyboard arrow, Home and End switch focus and selected panels",()=>{
 const h=harness({savedTab:"ask"});
 const nav=h.element("featureTabs");
 let prevented=0;
 const key=(target,key)=>nav.listeners.keydown({
  target:h.element("tab-"+target),key,
  preventDefault(){prevented++}
 });
 key("ask","ArrowRight");
 assert.equal(h.element("panel-keyword").hidden,false);
 assert.ok(h.element("tab-keyword").focusCount>0);
 key("keyword","End");
 assert.equal(h.element("panel-insights").hidden,false);
 key("insights","Home");
 assert.equal(h.element("panel-ask").hidden,false);
 key("ask","ArrowLeft");
 assert.equal(h.element("panel-insights").hidden,false);
 assert.equal(prevented,4);
});

test("sign-out reset clears private search and saved tab, not on normal switches",()=>{
 const h=harness({savedTab:"keyword"});
 h.ctx.resetFeatureTabs();
 assert.equal(h.values.has("mm_active_tab"),false);
 assert.equal(h.element("panel-ask").hidden,false);
 assert.equal(h.element("searchForm").resetCount,1);
 assert.equal(h.element("retrieveForm").resetCount,1);
 assert.equal(h.element("results").clearCount,1);
 assert.equal(h.element("semanticResults").clearCount,1);
});
