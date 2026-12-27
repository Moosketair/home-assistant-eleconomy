import assert from "node:assert/strict";
import {mkdir, writeFile} from "node:fs/promises";
import {resolve} from "node:path";
import {chromium} from "playwright-core";

let input="";
for await (const chunk of process.stdin) input+=chunk;
const {url,admin,viewer,entry,power,attrs}=JSON.parse(input);
const target=resolve(process.env.ELECONOMY_D_CAPTURES);
await mkdir(target,{recursive:true});
const browser=await chromium.launch({executablePath:process.env.CHROMIUM || "/usr/bin/chromium",
  args:["--no-sandbox","--disable-dev-shm-usage","--disable-background-networking","--disable-gpu"]});
const types=["live","spending","history","equipment","budget"];
const dashboard="/eleconomy-cartes";
const telemetry={chromium:browser.version(), layouts:[]};
const errors=[];
const readErrors=[];
let witness;
const contextFor=async (token,width,height,language,scheme)=>{
  const c=await browser.newContext({viewport:{width,height},locale:language==="fr"?"fr-FR":"en-US",
    colorScheme:scheme,reducedMotion:"reduce",serviceWorkers:"block",hasTouch:width<500});
  await c.route("**/*",route=>new URL(route.request().url()).origin===url?route.continue():route.abort());
  const page=await c.newPage();
  witness=page;
  page.setDefaultTimeout(9000);
  const log=[];
  page.on("pageerror",error=>errors.push(error.message));
  page.on("websocket",socket=>{
    const subscriptions=new Set();
    const reads=new Map();
    socket.on("framesent",({payload})=>{
      try {
        const {id,type,view,subscription}=JSON.parse(String(payload));
        if(type==="eleconomy/subscribe"){subscriptions.add(id);log.push("subscribe");}
        if(type==="unsubscribe_events" && subscriptions.delete(subscription))log.push("unsubscribe");
        if(type==="eleconomy/ui"){log.push(view);reads.set(id,view);}
      } catch {}
    });
    socket.on("framereceived",({payload})=>{
      try {
        const {id,type,success,error}=JSON.parse(String(payload));
        if(type==="result" && reads.has(id)){
          if(!success)readErrors.push([reads.get(id),error?.code]);
          reads.delete(id);
        }
      } catch {}
    });
  });
  await page.addInitScript(({token,url,language})=>{
    if(location.origin!==url)return;
    if(!localStorage.getItem("hassTokens"))localStorage.setItem("hassTokens",JSON.stringify(token));
    if(!localStorage.getItem("selectedLanguage"))localStorage.setItem("selectedLanguage",language);
    const Native=window.WebSocket;
    window.WebSocket=class extends Native{
      constructor(...args){super(...args);if(String(args[0]).endsWith("/api/websocket"))window.testSocket=this;}
    };
  },{token,url,language});
  return {c,page,log};
};
const ws=(page,msg)=>page.evaluate(async msg=>{
  const {conn}=await window.hassConnection;
  return conn.sendMessagePromise(msg);
},msg);
const go=(page,path)=>page.evaluate(path=>{
  history.pushState(null,"",path);
  window.dispatchEvent(new CustomEvent("location-changed",{detail:{replace:false}}));
},path);
const save=(node,name)=>node.screenshot({path:resolve(target,`${name}.png`),animations:"disabled",timeout:14000});
const card=(page,kind)=>page.locator(`hui-root eleconomy-${kind}-card`);
const assertVisible=async (node,selector)=>node.locator(selector).first().waitFor();
const clickNativeEditor=async (page,kind)=>{
  const edit=page.locator("hui-card-edit-mode").filter({has:page.locator(`eleconomy-${kind}-card`)}).first();
  await edit.waitFor({state:"attached"});
  await edit.scrollIntoViewIfNeeded();
  const button=edit.getByRole("button",{name:/^Modifier|^Edit/}).first();
  if(await button.count()){await edit.hover();await button.press("Enter");}
  else await edit.locator("[label],[title],[aria-label]").filter({hasText:/^$/}).first().press("Enter");
  return page.locator("hui-dialog-edit-card");
};
const ready=async page=>{
  for(const [kind,selector] of [["live",".reading"],["spending",".amount"],["history","eleconomy-bars .stack"],
      ["equipment",".amount"],["budget",".reading"]]) {
    const item=card(page,kind);
    // Lovelace rebuilds its view during reconnect. Re-find the card if the
    // scroller's first element was detached in that transition.
    for(let attempt=0;;attempt++){
      try {await item.scrollIntoViewIfNeeded();break;}
      catch(error){if(attempt>=2 || !String(error).includes("not attached to the DOM"))throw error;}
    }
    await assertVisible(item,selector);
  }
};
const bounds=async (locator,key)=>{
  const size=await locator.evaluate(el=>{
    const box=el.shadowRoot.querySelector("ha-card");
    const get=box.getBoundingClientRect();
    const over=Math.max(0,box.scrollWidth-box.clientWidth);
    const errors=[...box.querySelectorAll(".reading,.amount,h2,h3")].filter(x=>
      x.scrollWidth > x.clientWidth+1).map(x=>x.textContent);
    return {width:Math.round(get.width),height:Math.round(get.height),over,errors,
      color:getComputedStyle(el).getPropertyValue("--primary-text-color").trim()};
  });
  assert.ok(size.width>55 && size.height>=48,key);
  assert.ok(size.over<=1 && size.errors.length===0,`${key}: ${JSON.stringify(size)}`);
  telemetry.layouts.push({key,...size});
  return size;
};

try {
  const {c,page,log}=await contextFor(admin,1366,1000,"fr","light");
  const start=performance.now();
  await page.goto(`${url}${dashboard}/collection`);
  await assertVisible(card(page,"live"),".reading");
  telemetry.coldCollectionMs=Math.round(performance.now()-start);
  await ready(page);
  const cat=await ws(page,{type:"eleconomy/entities",entry_id:entry,action:"catalogue",language:"fr"});
  assert.deepEqual(cat.selected,{});
  const estimate=await ws(page,{type:"eleconomy/entities",entry_id:entry,action:"preview",keys:["cost_yesterday","kwh_yesterday"]});
  assert.equal(estimate.cost_yesterday.evidence,"estimated");
  assert.equal(estimate.cost_yesterday.quality,"partial");
  assert.equal(estimate.kwh_yesterday.evidence,undefined);
  const yesterday=card(page,"spending").locator(".period-block").filter({has:page.getByRole("heading",{name:"Hier",exact:true})});
  await card(page,"spending").scrollIntoViewIfNeeded();
  await yesterday.locator(".qualification").first().waitFor();
  assert.match(await yesterday.locator(".qualification").first().innerText(),/partiel · estimé/i);
  assert.equal(log.filter(x=>x==="subscribe").length,1);
  assert.equal(await page.evaluate(()=>window.customCards.filter(c=>c.type.startsWith("eleconomy-")).length),6);
  assert.doesNotMatch(await card(page,"live").locator("ha-card").innerText(),/\bVA\b/);
  await card(page,"history").scrollIntoViewIfNeeded();
  await assertVisible(card(page,"history"),"eleconomy-bars .reference path");
  await card(page,"spending").scrollIntoViewIfNeeded();
  await card(page,"spending").locator(".period-block").nth(4).waitFor();
  await card(page,"equipment").scrollIntoViewIfNeeded();
  await card(page,"equipment").getByText(/hors abonnement/).first().waitFor();
  const light=await bounds(card(page,"live"),"live-light");
  for(const kind of types) {
    const item=card(page,kind);
    await bounds(item,`${kind}-FR`);
    await save(item.locator("ha-card"),`fr-clair-${kind}`);
  }
  await card(page,"history").locator("eleconomy-bars button.column").first().click();
  await assertVisible(card(page,"history"),"eleconomy-bars .detail b");
  await save(page,"fr-clair-tableau");
  telemetry.initialRequests=Object.fromEntries([...new Set(log)].map(x=>[x,log.filter(v=>v===x).length]));

  await go(page,"/eleconomy/configuration");
  const settings=page.locator("eleconomy-entity-settings");
  await settings.locator("summary").click();
  await settings.getByRole("button",{name:"Voir les valeurs"}).click();
  await settings.locator("li").filter({hasText:"Puissance active actuelle"}).getByText(/985/).waitFor();
  await settings.getByLabel("Puissance active actuelle",{exact:false}).check();
  await settings.locator("select").first().selectOption("tariff");
  await settings.getByLabel("Prix actuel du kWh",{exact:false}).check();
  await settings.locator("select").first().selectOption("expenses");
  await settings.getByLabel("Dépenses hier",{exact:false}).check();
  const apply=settings.getByRole("button",{name:/Appliquer la sélection/});
  assert.ok(await apply.isDisabled());
  await settings.getByLabel(/J’autorise/).check();
  await apply.click();
  await settings.getByText("Sélection enregistrée.").waitFor();
  const exposed=await ws(page,{type:"eleconomy/entities",entry_id:entry,action:"catalogue",language:"fr"});
  assert.equal(exposed.selected.active_power.enabled,true);
  assert.equal(exposed.selected.current_price.enabled,true);
  await page.waitForFunction(id=>document.querySelector("home-assistant")?.hass?.states?.[id]?.attributes?.evidence==="estimated",
    exposed.selected.cost_yesterday.id);
  await save(settings,"fr-configuration-activation");
  await go(page,`${dashboard}/collection`);
  await ready(page);
  await card(page,"live").scrollIntoViewIfNeeded();
  await page.waitForFunction(()=>document.querySelector("home-assistant")?.hass?.connected);
  const previous=log.filter(x=>x==="instant").length;
  const perfStart=performance.now();
  await page.evaluate(async ({power,attrs,token,url})=>{
    const response=await fetch(`${url}/api/states/${power}`,{
      method:"POST",headers:{Authorization:`Bearer ${token}`,"Content-Type":"application/json"},
      body:JSON.stringify({state:"765",attributes:attrs}),
    });
    if(!response.ok)throw new Error(`Synthetic state: ${response.status}`);
  },{power,attrs,token:admin.access_token,url});
  await card(page,"live").locator(".reading").filter({hasText:/765\s*W/}).waitFor();
  telemetry.stateToCardMs=Math.round(performance.now()-perfStart);
  telemetry.liveQueriesForObservation=log.filter(x=>x==="instant").length-previous;
  await page.waitForFunction(id=>Number(document.querySelector("home-assistant")?.hass?.states?.[id]?.state)===765,
    exposed.selected.active_power.id);
  const tags=card(page,"live").locator("ha-card header");
  await tags.dblclick();
  await page.waitForURL(/\/eleconomy\/fiabilite/);
  await go(page,`${dashboard}/collection`);
  await assertVisible(card(page,"live"),".reading");
  const rect=await tags.boundingBox();
  await page.mouse.move(rect.x+5,rect.y+5);await page.mouse.down();
  await page.waitForURL(/\/eleconomy\/contrat/);
  await page.mouse.up();
  await go(page,`${dashboard}/collection`);
  await assertVisible(card(page,"live"),".reading");
  await tags.click();
  await page.waitForURL(/\/eleconomy\/resume/);

  await go(page,`${dashboard}/charge`);
  const batchStart=performance.now(), equipmentBefore=log.filter(x=>x==="equipment_report").length;
  for(let i=0;i<4;i++){
    const equipment=card(page,"equipment").nth(i);
    await equipment.scrollIntoViewIfNeeded();
    await assertVisible(equipment,".amount");
  }
  telemetry.annualEquipment={count:4,ms:Math.round(performance.now()-batchStart),
    queries:log.filter(x=>x==="equipment_report").length-equipmentBefore};
  assert.ok(telemetry.annualEquipment.queries<=5);
  await save(page,"fr-charge-quatre-equipements-annuels");

  await page.goto(`${url}${dashboard}/collection?edit=1`);
  for(const kind of types) {
    const dialog=await clickNativeEditor(page,kind);
    const editor=dialog.locator("eleconomy-lovelace-editor");
    await editor.waitFor();
    await assertVisible(editor,"ha-form");
    assert.equal(await editor.evaluate(el=>el.kind),kind);
    await editor.locator("details summary").click();
    await save(page,`fr-editeur-${kind}`);
    const title=editor.getByRole("textbox",{name:/Titre|Title/}).first();
    await title.fill(`Aperçu ${kind}`);
    await dialog.locator(`eleconomy-${kind}-card`).getByRole("heading",{name:`Aperçu ${kind}`}).waitFor();
    await dialog.getByRole("button",{name:/^Annuler$|^Cancel$/}).click();
    await editor.waitFor({state:"detached"});
  }

  await page.goto(`${url}${dashboard}/formats`);
  await page.locator("hui-root eleconomy-card").scrollIntoViewIfNeeded();
  await assertVisible(page.locator("hui-root"),"eleconomy-card .card-body");
  await card(page,"history").last().scrollIntoViewIfNeeded();
  await assertVisible(card(page,"history").last(),"eleconomy-bars .stack");
  assert.match(await card(page,"budget").locator("ha-card").innerText(),/Aucune information sélectionnée/);
  for(const [width,height] of [[1366,1000],[760,920],[360,900]]) {
    await page.setViewportSize({width,height});
    for (const [kind,index] of [["live",0],["live",1],["history",0],["history",1]])
      await bounds(card(page,kind).nth(index),`${width}-${kind}-${index}`);
    await card(page,"live").first().scrollIntoViewIfNeeded();
    await save(page,`fr-formats-${width}`);
  }
  const lastUnsubscribe=log.filter(x=>x==="unsubscribe").length;
  await go(page,`${dashboard}/vide`);
  await card(page,"history").first().waitFor({state:"detached"});
  await page.waitForFunction(()=>document.querySelector("home-assistant")?.hass?.connected);
  assert.equal(log.filter(x=>x==="unsubscribe").length,lastUnsubscribe+1);
  await go(page,`${dashboard}/collection`);
  await ready(page);
  const priorSubscribe=log.filter(x=>x==="subscribe").length;
  await page.evaluate(()=>window.testSocket.close(4001,"Synthetic reconnect"));
  await page.waitForFunction(()=>window.testSocket?.readyState===WebSocket.OPEN &&
    document.querySelector("home-assistant")?.hass?.connected);
  await ready(page);
  assert.ok(log.filter(x=>x==="subscribe").length>priorSubscribe);
  telemetry.subscriptionsAfterNavigation={subscribe:log.filter(x=>x==="subscribe").length,
    unsubscribe:log.filter(x=>x==="unsubscribe").length,reconnect:true};
  await c.close();

  const dark=await contextFor(admin,960,1100,"en","dark");
  await dark.page.goto(`${url}${dashboard}/collection`);
  await ready(dark.page);
  const theme=await bounds(card(dark.page,"live"),"live-dark");
  assert.notEqual(light.color,theme.color);
  assert.match(await card(dark.page,"live").locator("h2").innerText(),/Live consumption/);
  for(const kind of types)await save(card(dark.page,kind).locator("ha-card"),`en-sombre-${kind}`);
  await save(dark.page,"en-sombre-tableau");
  await dark.c.close();

  const nonAdmin=await contextFor(viewer,1080,960,"en","light");
  await nonAdmin.page.goto(`${url}${dashboard}/collection`);
  await card(nonAdmin.page,"live").getByText(/Access denied/).waitFor();
  await card(nonAdmin.page,"budget").getByText(/Access denied/).waitFor();
  assert.deepEqual(nonAdmin.log,[]);
  const refusal=await nonAdmin.page.evaluate(async ()=>{
    const {conn}=await window.hassConnection;
    try {await conn.sendMessagePromise({type:"eleconomy/ui",view:"dashboard"});}
    catch(error) {return error.code;}
  });
  assert.equal(refusal,"unauthorized");
  await save(nonAdmin.page,"en-lecteur-refus");
  await nonAdmin.c.close();
  assert.deepEqual(errors.filter(x=>x!=="Object"),[]);
  await writeFile(resolve(target,"mesures.json"),JSON.stringify(telemetry,null,2));
  console.log(JSON.stringify(telemetry));
} catch (error) {
  if(witness) {
    const root=witness.locator("hui-root");
    const cards=witness.locator("eleconomy-live-card");
    console.log("Diagnostic",witness.url(),await root.count(),await cards.count(),errors,readErrors,
      await cards.evaluateAll(els=>els.map(el=>({visible:el.visible,
        context:el.reads?.read("context")?.state,instant:el.reads?.read("instant")?.state,
        card:el.shadowRoot?.textContent?.trim().slice(0,350)}))));
    await save(witness,"echec");
  }
  throw error;
} finally {
  await browser.close();
}
