/** Test three primary tabs and tucked-away diagnostic tools in Node. */
import assert from "node:assert/strict";
import {readFileSync} from "node:fs";
import {runInNewContext} from "node:vm";
import test from "node:test";

const src=readFileSync(new URL("../../web/app.js",import.meta.url),"utf8");
const marker="/* Main feature tabs:";
const start=src.indexOf(marker);
if(start<0)throw new Error("Tab controller not found");
const tabSource=src.slice(start);
const names=["ask","insights","settings"];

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
    id,value:"unsent draft",checked:true,open:false,hidden:false,tabIndex:-1,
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
  document:{body:{dataset:{}}},
  sessionStorage:storage,
  $:element,
  status(text){lastStatus=text}
 };
 runInNewContext(tabSource,ctx);
 return {ctx,element,values,storage,status:()=>lastStatus};
}

test("exactly three main feature tabs are defined",()=>{
 assert.match(src,/const featureNames=\["ask","insights","settings"\]/);
});

test("restores Insights for an authenticated session",()=>{
 const h=harness();
 assert.equal(h.element("panel-insights").hidden,false);
 assert.equal(h.element("panel-ask").hidden,true);
 assert.equal(h.element("panel-settings").hidden,true);
 assert.equal(h.element("tab-insights").attrs["aria-selected"],"true");
 assert.equal(h.element("tab-ask").tabIndex,-1);
});

test("logged-out sessions always start on Ask AI",()=>{
 const h=harness({authenticated:false});
 assert.equal(h.element("panel-ask").hidden,false);
 assert.equal(h.element("panel-insights").hidden,true);
});

test("clicking main tabs keeps drafts and search results",()=>{
 const h=harness({savedTab:"ask"});
 const draft=h.element("keyword");
 const output=h.element("results");
 draft.value="golf plans";
 const before=output.clearCount;
 h.element("tab-settings").listeners.click();
 assert.equal(h.element("panel-settings").hidden,false);
 h.element("tab-ask").listeners.click();
 assert.equal(h.element("panel-ask").hidden,false);
 assert.equal(draft.value,"golf plans");
 assert.equal(output.clearCount,before);
 assert.equal(h.values.get("mm_active_tab"),"ask");
 assert.equal(h.status(),"");
});

test("left/right arrows, Home and End navigate among three tabs",()=>{
 const h=harness({savedTab:"ask"});
 const nav=h.element("featureTabs");
 let prevented=0;
 const key=(target,key)=>nav.listeners.keydown({
  target:h.element("tab-"+target),key,
  preventDefault(){prevented++}
 });
 key("ask","ArrowRight");
 assert.equal(h.element("panel-insights").hidden,false);
 assert.ok(h.element("tab-insights").focusCount>0);
 key("insights","End");
 assert.equal(h.element("panel-settings").hidden,false);
 key("settings","Home");
 assert.equal(h.element("panel-ask").hidden,false);
 key("ask","ArrowLeft");
 assert.equal(h.element("panel-settings").hidden,false);
 assert.equal(prevented,4);
});

test("old Keyword tab preference opens Advanced Search inside Older Tools",()=>{
 const h=harness({savedTab:"keyword"});
 assert.equal(h.element("panel-settings").hidden,false);
 assert.equal(h.element("legacyToolsDrawer").open,true);
 assert.equal(h.element("advancedSearchDrawer").open,true);
 assert.equal(h.values.get("mm_active_tab"),"settings");
});

test("old Semantic and Legacy tab preferences open the correct Settings drawers",()=>{
 const semantic=harness({savedTab:"semantic"});
 assert.equal(semantic.element("panel-settings").hidden,false);
 assert.equal(semantic.element("indexingToolsDrawer").open,true);
 assert.equal(semantic.values.get("mm_active_tab"),"settings");
 const legacy=harness({savedTab:"legacy"});
 assert.equal(legacy.element("panel-settings").hidden,false);
 assert.equal(legacy.element("legacyToolsDrawer").open,true);
 assert.equal(legacy.element("legacyAskDrawer").open,true);
 const smart=harness({savedTab:"smart"});
 assert.equal(smart.element("panel-settings").hidden,false);
 assert.equal(smart.element("legacyToolsDrawer").open,true);
 assert.equal(smart.element("smartSearchDrawer").open,true);
});

test("sign-out resets hidden tools and active preference without affecting tab switches",()=>{
 const h=harness({savedTab:"ask"});
 h.element("advancedSearchDrawer").open=true;
 h.element("legacyToolsDrawer").open=true;
 h.ctx.resetFeatureTabs();
 assert.equal(h.values.has("mm_active_tab"),false);
 assert.equal(h.element("panel-ask").hidden,false);
 assert.equal(h.element("advancedSearchDrawer").open,false);
 assert.equal(h.element("legacyToolsDrawer").open,false);
 assert.equal(h.element("indexingToolsDrawer").open,true);
 for(const id of ["searchForm","retrieveForm","semanticSearchForm","askForm"]){
  assert.equal(h.element(id).resetCount,1);
 }
 for(const id of ["results","retrieveResults","semanticResults","answer"]){
  assert.equal(h.element(id).clearCount,1);
 }
});
