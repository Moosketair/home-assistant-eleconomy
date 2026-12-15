// Test the panel assistant on source modules, without building a bundle.
import assert from "node:assert/strict";
import {readFile} from "node:fs/promises";
import ts from "typescript";
import {chromium} from "playwright-core";

const root=new URL("../../",import.meta.url), modules="/frontend/node_modules/";
const importMap={imports:{
  lit:modules+"lit/index.js","lit/":modules+"lit/",
  "@lit/reactive-element":modules+"@lit/reactive-element/reactive-element.js",
  "lit-html":modules+"lit-html/lit-html.js","lit-html/":modules+"lit-html/",
  "lit-element/":modules+"lit-element/",
}};
const entry=`<!doctype html><meta charset="utf-8"><style>:root{--card-background-color:white}</style>
  <script type="importmap">${JSON.stringify(importMap)}</script>
  <script type="module" src="/frontend/src/options.ts"></script>`;
const base="https://eleconomy.invalid";
const endpoint="config/config_entries/options/flow";
const browser=await chromium.launch({executablePath:process.env.CHROMIUM??"/usr/bin/chromium",args:["--no-sandbox"]});
try{
  const page=await browser.newPage({viewport:{width:320,height:680}});
  const browserErrors=[];
  page.on("pageerror",error=>browserErrors.push(error.message));
  await page.route("**/*",async route=>{
    const url=new URL(route.request().url());
    if(url.origin!==base)return route.abort();
    if(url.pathname==="/")return route.fulfill({contentType:"text/html",body:entry});
    if(!/^\/(?:frontend\/(?:src|node_modules)\/|custom_components\/eleconomy\/translations\/)/.test(url.pathname))
      return route.abort();
    const source=await readFile(new URL(`.${url.pathname}`,root),"utf8");
    const body=url.pathname.endsWith(".json")?`export default ${source}`:
      url.pathname.endsWith(".ts")?ts.transpileModule(source,{compilerOptions:{
        target:ts.ScriptTarget.ES2022,module:ts.ModuleKind.ESNext,useDefineForClassFields:false,
      }}).outputText:source;
    await route.fulfill({contentType:"text/javascript",body});
  });
  await page.goto(base);
  const mount=({language,admin=true,fail=false,range=null,status=null,task="history"})=>{
    document.querySelector("eleconomy-options")?.remove();
    const el=document.createElement("eleconomy-options");
    window.calls=[];window.refreshes=0;
    const source=(entity,name,role)=>({entity,name,role,kind:"energy",scope:"grid_import",epoch:1,status:"available"});
    const main=source("sensor.main","Compteur","energy"),device=source("sensor.fridge","Réfrigérateur","equipment:fridge");
    el.context={entry_id:"one",today:"2026-03-30",zone:"Europe/Paris",scope:"grid_import",mode:"local",
      sources:[device,main],history_status:status,retention_days:90};
    el.hass={connection:{},language,connected:true,user:{id:"user",is_admin:admin},async callApi(method,path,data){
      window.calls.push({method,path,data});
      if(method==="DELETE")return {};
      if(data.handler)return {type:"menu",flow_id:"fixture",menu_options:["history_only","payments_only","finance_only"]};
      if(data.next_step_id&&task!=="history")return {type:"form",flow_id:"fixture",
        step_id:task==="payments"?"payments_only":"finance_base",data_schema:[{name:"supplier"}]};
      if(data.next_step_id)return {type:"form",flow_id:"fixture",step_id:"history_only",
        data_schema:[{name:"history_sources",selector:{entity:{include_entities:[device.entity,main.entity]}}}]};
      if(fail)throw Error("Lost acknowledgement");
      return {type:"create_entry",flow_id:"fixture",step_id:"history_only"};
    }};
    el.task=task;el.openHistory=task==="history";el.historyRange=range;
    el.addEventListener("refresh",()=>window.refreshes++);
    document.body.append(el);
    return el.updateComplete;
  };
  const dialog=page.locator("eleconomy-options dialog");
  const calls=()=>page.evaluate(()=>window.calls);
  const wait=async()=>{
    await dialog.waitFor();
    assert.equal(await dialog.evaluate(el=>el.scrollWidth>el.clientWidth),false);
  };

  await page.evaluate(mount,{language:"fr",range:{start:"2026-03-28",last:"2026-03-29"}});
  await wait();
  assert.equal(await dialog.getByRole("checkbox",{name:/Compteur principal/}).isChecked(),true);
  assert.equal(await dialog.getByLabel("Premier jour inclus").inputValue(),"2026-03-28");
  assert.deepEqual((await calls()).map(call=>call.data),[{handler:"one"},{next_step_id:"history_only"}]);
  await dialog.getByRole("button",{name:"Vérifier sans envoyer"}).click();
  assert.match(await dialog.innerText(),/28 mars 2026 au 29 mars 2026 inclus/);
  assert.equal((await calls()).length,2);
  await dialog.getByRole("button",{name:"Modifier"}).click();
  await dialog.getByLabel("Savez-vous si le compteur a changé ?").selectOption("replaced");
  await dialog.getByLabel("Date du remplacement").fill("2026-03-28");
  await dialog.getByRole("button",{name:"Vérifier sans envoyer"}).click();
  assert.match(await dialog.innerText(),/jour exclu, reprise au plus tôt le 29 mars 2026/);
  await page.evaluate(()=>{
    const options=document.querySelector("eleconomy-options");
    options.context={...options.context,today:"2026-03-31"};
  });
  await dialog.getByRole("button",{name:"Relire ces jours"}).click();
  await page.getByText("Demande de récupération acceptée.").waitFor();
  assert.deepEqual((await calls()).slice(2),[{
    method:"POST",path:`${endpoint}/fixture`,data:{
      history_range:"custom",history_start:"2026-03-28",history_last_day:"2026-03-29",
      history_sources:["sensor.main"],history_identity:"replaced",history_identity_start:"2026-03-28",
    },
  }]);

  await page.evaluate(mount,{language:"en",status:"active",fail:true});
  await wait();
  await dialog.getByRole("link",{name:"View progress or report"}).waitFor();
  await dialog.getByRole("button",{name:"Prepare another request"}).click();
  const review=dialog.getByRole("button",{name:"Review without sending"});
  assert.equal(await review.isDisabled(),true);
  await dialog.getByLabel("Period").selectOption("all");
  assert.equal(await review.isDisabled(),true);
  await dialog.getByRole("checkbox",{name:/All eligible sources/}).check();
  assert.equal(await dialog.getByText("Meter identity (optional)").count(),0);
  await review.click();
  assert.equal((await calls()).length,2);
  await dialog.getByRole("button",{name:"Replace and reread"}).click();
  await page.getByText(/Acknowledgement unavailable/).waitFor();
  assert.equal((await calls()).filter(c=>c.method==="POST").length,3);
  assert.equal(await page.evaluate(()=>window.refreshes),1);

  await page.evaluate(mount,{language:"en",range:{start:"2026-03-28",last:"2026-03-29"}});
  await dialog.getByRole("button",{name:"Review without sending"}).click();
  await page.evaluate(()=>{
    const options=document.querySelector("eleconomy-options");
    options.context={...options.context,sources:options.context.sources.map(
      source=>source.role==="energy"?{...source,epoch:2}:source)};
  });
  await dialog.getByRole("button",{name:"Reread these days"}).click();
  await page.getByText("Sources changed. Reopen the assistant.").waitFor();
  assert.equal((await calls()).filter(c=>c.method==="POST").length,2);
  await page.getByRole("button",{name:"Groups and submeters"}).waitFor();

  await page.evaluate(mount,{language:"en",range:{start:"2026-03-28",last:"2026-03-29"}});
  await review.click();
  await page.evaluate(()=>{
    const options=document.querySelector("eleconomy-options");
    options.context={...options.context,history_status:"active"};
  });
  await dialog.getByRole("button",{name:"Replace and reread"}).click();
  await review.waitFor();
  await dialog.getByText(/Recovery status changed/).waitFor();
  assert.equal((await calls()).filter(c=>c.method==="POST").length,2);
  for(const task of ["payments","groups"]){
    await page.evaluate(mount,{language:"en",task,fail:true});
    await review.click();
    await dialog.getByRole("button",{name:"Submit"}).click();
    await page.getByText(task==="payments"?/Check “Schedule and billing cycle”/:/Check the contract and groups/).waitFor();
    assert.equal((await calls()).filter(c=>c.method==="POST").length,3);
  }
  await page.evaluate(mount,{language:"en",admin:false});
  assert.equal((await calls()).length,0);
  assert.equal(await dialog.count(),0);
  assert.deepEqual(browserErrors,[]);
  console.log("Recovery assistant: French/English, review without submit, fixed dates, explicit targeting, replacement, lost receipt, changed source, non-admin.");
}finally{
  await browser.close();
}
