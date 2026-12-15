import assert from "node:assert/strict";
import { mkdir, writeFile } from "node:fs/promises";
import { resolve } from "node:path";
import { chromium } from "playwright-core";

let input = "";
for await (const chunk of process.stdin) input += chunk;
const {url,admin,viewer,entry,today} = JSON.parse(input);
const dateOffset = n => new Date(+new Date(`${today}T00:00:00Z`) + n*86400000).toISOString().slice(0,10);
const target = resolve(process.env.ELECONOMY_CAPTURE_DIR);
await mkdir(target,{recursive:true});
const browser = await chromium.launch({executablePath:process.env.CHROMIUM || "/usr/bin/chromium",
  args:["--no-sandbox","--disable-dev-shm-usage","--disable-background-networking","--disable-gpu"]});
const errors=[];
const unknownCommands=new Set();
const metrics={chromium:browser.version()};
let witness;
let withdrawing=false;
const contextFor = async (token, viewport, scheme,language="fr") => {
  const c=await browser.newContext({viewport,colorScheme:scheme,locale:language==="fr"?"fr-FR":"en-US",
    hasTouch:viewport.width<500,reducedMotion:"reduce",serviceWorkers:"block"});
  await c.route("**/*",route=>new URL(route.request().url()).origin===url?route.continue():route.abort());
  const page=await c.newPage();
  page.setDefaultTimeout(7500);
  page.on("pageerror", e=>errors.push({message:e.message||String(e),stack:e.stack||"",withdrawing}));
  page.on("websocket", socket=>{
    const kinds=new Map();
    socket.on("framesent", frame=>{
      try {const {id,type}=JSON.parse(String(frame.payload));if(id&&type)kinds.set(id,type);} catch {}
    });
    socket.on("framereceived", frame=>{
      try {for(const msg of [JSON.parse(String(frame.payload))].flat()) {
        if(msg.error?.code==="unknown_command")unknownCommands.add(kinds.get(msg.id)??"unknown");
        if(msg.type==="result")kinds.delete(msg.id);
      }}catch {}
    });
  });
  await page.addInitScript(({token,url,language})=>{
    if(location.origin!==url)return;
    if(!localStorage.getItem("hassTokens"))localStorage.setItem("hassTokens",JSON.stringify(token));
    if(!localStorage.getItem("selectedLanguage"))localStorage.setItem("selectedLanguage",language);
    addEventListener("unhandledrejection",e=>console.log("witness:"+JSON.stringify({code:e.reason?.code,message:e.reason?.message})));
  },{token,url,language});
  return {c,page};
};
const ws = (page,msg) => page.evaluate(async msg => {
  const {conn}=await window.hassConnection;
  try {return await conn.sendMessagePromise(msg);}
  catch(e){throw Error(`${msg.type}: ${e.code} ${e.message}`);}
},msg);
const screenshot = (page,name) => page.screenshot({path:resolve(target,`${name}.png`),animations:"disabled",timeout:10000});
const validated = async (page,name,focus) => {
  if(focus) await focus.scrollIntoViewIfNeeded();
  await page.evaluate(()=>{
    const marker=document.createElement("span");
    marker.id="eleconomy-05a-evidence";
    marker.textContent="05.A · DONNÉES SYNTHÉTIQUES";
    marker.style.cssText="position:fixed;inset:auto 10px 10px auto;pointer-events:none;z-index:9999;background:#152733;color:white;border:1px solid #fff;border-radius:4px;padding:4px 8px;font:12px sans-serif";
    document.body.append(marker);
  });
  try {await screenshot(page,`05a-${name}`);}
  finally {await page.evaluate(()=>document.getElementById("eleconomy-05a-evidence").remove());}
};
const panelReady = async (page,tab) => {
  const panel=page.locator("eleconomy-panel");
  await panel.locator(`nav a[href="/eleconomy/${tab}"][aria-current="page"]`).waitFor();
  await panel.locator(".tile").first().waitFor();
  return panel;
};
const clearErrors=()=>{
  metrics.fixtureUnknownCommands=[...unknownCommands].sort();
  metrics.haPanelRemovalRace=errors.filter(e=>e.withdrawing && e.message.includes("reading '_panel_custom'")).length;
  assert.ok(!metrics.fixtureUnknownCommands.some(v=>v.startsWith("eleconomy/")));
  assert.deepEqual(errors.filter(e=>e.message!=="Object" && !(e.withdrawing&&e.message.includes("reading '_panel_custom'"))),[]);
};

try {
  const {c,page}=await contextFor(admin,{width:1520,height:1080},"dark");
  witness=page;
  if(process.env.ELECONOMY_51C_GALLERY){
    const {gallery}=await import("./gallery.mjs");
    const demo=await contextFor(admin,{width:1366,height:768},"light");
    witness=demo.page;
    await gallery(demo.page,url,process.env.ELECONOMY_51C_GALLERY);
    await demo.c.close();
    witness=page;
  }
  let started=performance.now();
  await page.goto(`${url}/eleconomy-recette/recette`);
  const dashboard=page.locator("hui-root");
  const overviewCard=dashboard.locator("eleconomy-card").first();
  await overviewCard.locator(".card-body").waitFor();
  assert.equal(await dashboard.locator("eleconomy-card").count(),4);
  assert.equal(await page.evaluate(()=>window.customCards.filter(c=>c.type==="eleconomy-card").length),1);
  metrics.coldLovelaceMs=Math.round(performance.now()-started);
  await screenshot(page,"07-lovelace-sections");
  await overviewCard.locator(`a[href="/eleconomy/resume"]`).click();
  const panel=await panelReady(page,"resume");
  assert.deepEqual(await panel.locator("nav.primary a").allInnerTexts(),["Accueil","Historique","Appareils","Budget"]);
  await panel.locator("eleconomy-curve .line").first().waitFor();
  await panel.locator("eleconomy-bars .stack").first().waitFor();
  await panel.locator(".slot.today .amount").waitFor();
  assert.ok(await panel.locator("eleconomy-curve .line").count()>=2,"The Recorder gap must break the line");
  assert.match(await panel.locator("eleconomy-curve .line").first().getAttribute("d"),/C/);
  assert.match(await panel.locator("eleconomy-curve select option").last().textContent(),/914\s*W/);
  assert.ok((await panel.locator(".slot.power .amount").textContent()).includes("W"));
  const iconPath=page.locator("ha-sidebar #sidebar-panel-eleconomy ha-icon ha-svg-icon path");
  await iconPath.waitFor({state:"attached"});
  const d=await iconPath.getAttribute("d");
  assert.ok(d?.startsWith("M18 5.2"),"HA sidebar did not render the custom icon path");
  await screenshot(page,"01-resume");
  await panel.locator(".slot.power").screenshot({path:resolve(target,"20-puissance-lissee.png")});
  await panel.locator(".slot.month").filter({hasText:/Provisoire|Provisional/}).waitFor();
  await panel.locator(".personalize summary").click();
  for(const name of ["budget","background"])await panel.locator(`[data-block=${name}] input`).check();
  await panel.locator(".personalize summary").click();
  const budgetTile=panel.locator(".slot.budget");
  await budgetTile.getByText("Budget à ce jour (aujourd’hui inclus)",{exact:true}).waitFor();
  await budgetTile.locator("p.quiet").filter({hasText:/Provisoire/i}).waitFor();
  const actual = await panel.locator(".slot.month .amount").innerText();
  const budgetActual = (root) => root.locator("dt").filter({hasText:/^Dépenses du mois$/}).locator("+ dd");
  assert.ok((await budgetActual(budgetTile).innerText()).startsWith(actual));
  const currentMonth=await ws(page,{type:"eleconomy/ui",view:"dashboard"});
  const monthStart=today.slice(0,7)+"-01";
  const uiHistory=await ws(page,{type:"eleconomy/ui",view:"timeline",start:monthStart,end:dateOffset(1),resolution:"day"});
  const monthlyReport=await ws(page,{type:"eleconomy/ui",view:"calendar",day:monthStart});
  const legacy=await ws(page,{type:"eleconomy/finance",entry_id:entry,view:"overview"});
  assert.equal(currentMonth.budget.actual,currentMonth.observed.month.total);
  assert.equal(currentMonth.budget.actual,uiHistory.summary.total);
  assert.equal(currentMonth.budget.actual,monthlyReport.budget_actual);
  assert.equal(currentMonth.budget.actual,legacy.budget.actual);
  assert.notEqual(currentMonth.budget.actual,currentMonth.month.actual.total);
  const colors=panel.locator(".personalize summary");
  await colors.click();
  const indicator=panel.locator(".personalize select").last();
  for(const [mode,tag] of [["amounts","span"],["arrows","b"],["neutral",null]]) {
    await indicator.selectOption(mode);
    if(tag) assert.ok(await budgetTile.locator(`${tag}.bad,${tag}.good,${tag}.near`).count()>=1);
    else assert.equal(await budgetTile.locator(".good,.near,.bad").count(),0);
  }
  await indicator.selectOption("arrows");
  await colors.click();
  await page.setViewportSize({width:1520,height:1460});
  await validated(page,"01-resume");
  await page.setViewportSize({width:1520,height:1080});
  await screenshot(page,"21-depenses-provisoires");
  await panel.locator(".slot.background .amount").waitFor();
  await panel.locator(".slot.background").screenshot({path:resolve(target,"04-consommation-fond.png")});
  assert.ok(await ws(page,{type:"eleconomy/ui",view:"comparison",start:today,end:dateOffset(1),lag:"day"}));
  assert.ok(await panel.locator(".slot.today .variation").count()<=1);
  await screenshot(page,"04-resume-comparaisons");
  await panel.locator("nav a[href='/eleconomy/historique']").click();
  const period=key=>panel.locator(`.periods [data-period="${key}"]`);
  await period("day").click();
  await panel.getByText("Total TTC provisoire",{exact:true}).waitFor();

  started=performance.now();
  await panel.locator("nav a[href='/eleconomy/historique']").click();
  await panelReady(page,"historique");
  await period("month").click();
  await panel.getByRole("button",{name:/^Période précédente$|^Previous period$/}).click();
  await panel.locator("eleconomy-bars .stack").first().waitFor();
  await panel.getByText("Présentation du graphique",{exact:true}).click();
  await panel.locator("label").filter({hasText:/^(Valeurs|Values)/}).locator("select").selectOption("always");
  await panel.locator("label").filter({hasText:/^(Orientation)/}).locator("select").selectOption("tilted");
  await panel.getByRole("button",{name:"kWh",exact:true}).click();
  await panel.locator("eleconomy-bars .value.tilted").first().waitFor();
  await panel.locator("eleconomy-bars .column").first().focus();
  await page.keyboard.press("ArrowRight");
  assert.match(await panel.locator("eleconomy-bars .detail").textContent(),/kWh/);
  metrics.historyNavigationAndInteractionsMs=Math.round(performance.now()-started);
  await screenshot(page,"02-historique");
  await period("day").click();
  await panel.locator("eleconomy-bars .column").nth(47).waitFor();
  let halfWidth=await panel.locator("eleconomy-bars .scroll").evaluate(el=>({width:el.clientWidth,scroll:el.scrollWidth}));
  assert.ok(halfWidth.scroll>halfWidth.width);
  const boxes=await panel.locator("eleconomy-bars .tilted").evaluateAll(els=>els.map(e=>{
    const r=e.getBoundingClientRect();
    return [r.left,r.right,r.top,r.bottom];
  }));
  for(let i=1;i<boxes.length;i++){
    const a=boxes[i-1],b=boxes[i];
    assert.ok(a[1]<=b[0]+1 || a[3]<=b[2] || b[3]<=a[2],"Adjacent displayed labels overlap");
  }
  await period("month").click();
  await page.reload();
  await panelReady(page,"historique");
  assert.equal(await period("month").getAttribute("aria-pressed"),"true");
  assert.equal(await panel.getByRole("button",{name:"kWh",exact:true}).getAttribute("aria-pressed"),"true");
  const bare = await ws(page,{type:"eleconomy/ui",view:"timeline",start:dateOffset(-400),end:dateOffset(-399),resolution:"day"});
  assert.equal(bare.bars[0].kwh_status,"complete");
  assert.equal(bare.bars[0].total,null);
  await period("custom").click();
  await panel.locator("input[name=start]").fill(dateOffset(-400));
  await panel.locator("input[name=end]").fill(dateOffset(-400));
  await panel.getByRole("button",{name:/^Appliquer$|^Apply$/}).click();
  const bareBar=panel.locator(`eleconomy-bars .column[data-label="${dateOffset(-400)}"]`);
  await bareBar.focus();
  assert.match(await bareBar.getAttribute("aria-label"),/kWh · (Complet|Complete)/);
  await screenshot(page,"16-historique-kwh-sans-bareme");
  await panel.getByRole("button",{name:"Calendrier",exact:true}).click();
  await panel.locator("button.energy-day").first().waitFor();
  await panel.getByRole("button",{name:/^Période précédente$|^Previous period$/}).click();
  await panel.getByText(/\bBilan mensuel\b/).waitFor();
  await panel.locator("button.energy-day").first().click();
  await panel.locator("button.energy-day[aria-pressed=true]").waitFor();
  await panel.getByText(/Ventilation tarifaire connue/).first().waitFor();
  await screenshot(page,"04-calendrier");
  await panel.getByText(/\bBilan mensuel\b/).click();
  await panel.getByText(/Principaux équipements, jours clos/).scrollIntoViewIfNeeded();
  await screenshot(page,"04-bilan-mensuel");
  await panel.getByText(/^Température extérieure$/).click();
  await panel.locator("svg.climate circle").first().waitFor();
  await panel.locator("svg.climate").scrollIntoViewIfNeeded();
  await screenshot(page,"04-temperature");
  const download=page.waitForEvent("download");
  await panel.getByRole("button",{name:"Exporter en CSV"}).click();
  assert.match((await download).suggestedFilename(),/^eleconomy-.*\.csv$/);
  await panel.getByRole("button",{name:"Graphiques",exact:true}).click();

  await panel.locator("nav a[href='/eleconomy/equipements']").click();
  await panelReady(page,"equipements");
  started=performance.now();
  await panel.locator(".device").nth(24).waitFor();
  metrics.devices25Ms=Math.round(performance.now()-started);
  assert.ok(await panel.locator(".device .meter").count()>=10);
  await screenshot(page,"03-equipements");
  await panel.locator(".device button").first().click();
  await panel.getByText(/Part du site|Site share/).waitFor();
  await panel.getByText(/Apparence sur ce navigateur|Appearance in this browser/).click();
  const appearance=panel.getByLabel(/Nom affiché|Display name/);
  await appearance.fill("Étiquette démo");
  await appearance.blur();
  await panel.getByRole("button",{name:"Étiquette démo",exact:true}).waitFor();
  const search=panel.getByRole("searchbox",{name:"Rechercher par nom"});
  await search.fill("Etiquette demo");
  assert.equal(await panel.locator(".device").count(),1);
  assert.match(await panel.locator(".device").innerText(),/Étiquette démo/);
  await screenshot(page,"r1-recherche-equipements");
  await panel.getByRole("button",{name:"Effacer les filtres"}).click();
  assert.equal(await search.inputValue(),"");
  await panel.locator("input[type=color]").fill("#ba7622");
  const colored=panel.locator(".device").filter({hasText:"Étiquette démo"}).locator(".meter i");
  assert.equal(await colored.evaluate(el=>getComputedStyle(el).backgroundColor),"rgb(186, 118, 34)");
  await period("day").click();
  const previous=panel.getByRole("button",{name:/Période précédente|Previous period/});
  await previous.click();
  await previous.click();
  const warning=panel.getByText(/Les équipements dépassent le compteur général|Device use exceeds the main meter/);
  await warning.waitFor();
  const conflict=await ws(page,{type:"eleconomy/ui",view:"equipment",start:dateOffset(-2),end:dateOffset(-1)});
  assert.equal(conflict.unidentified[dateOffset(-2)].kwh,null);
  assert.ok(Number(conflict.unidentified[dateOffset(-2)].overlap_kwh)>0);
  assert.match(await warning.locator("..").textContent(),/kWh/);
  await warning.scrollIntoViewIfNeeded();
  await screenshot(page,"17-equipements-depassement");

  await panel.locator("nav a[href='/eleconomy/contrat']").click();
  await panelReady(page,"contrat");
  await panel.getByText("Fournisseur synthétique",{exact:true}).waitFor();
  await panel.getByText(/Simulateur annuel|Annual simulator/).waitFor();
  const contractBudget=panel.locator(".tile").filter({has:page.getByRole("heading",{name:"Budget mensuel",exact:true})});
  assert.ok((await budgetActual(contractBudget).innerText()).startsWith(actual));
  await validated(page,"02-contrat-budget",contractBudget);
  await screenshot(page,"04-contrat-budget");
  const recovered=panel.locator("details").filter({hasText:"Fin d’application"})
    .locator("summary").filter({hasText:/r1 · Programmé/});
  const excluded=panel.getByText(/r2 · Hors contrat/);
  await recovered.click();
  await excluded.click();
  const scheduledEdit={name:"Modifier le tarif programmé",exact:true};
  await recovered.locator("..").getByRole("button",scheduledEdit).waitFor();
  assert.equal(await excluded.locator("..").getByRole("button",scheduledEdit).count(),0);
  await recovered.click();
  await excluded.click();
  await panel.getByRole("button",{name:"Modifier mes tarifs"}).click();
  await panel.locator("input[name=at]").fill(dateOffset(12));
  await panel.locator("input[name=hp]").fill(".29");
  await panel.getByRole("button",{name:"Vérifier le changement"}).click();
  await screenshot(page,"04-changement-manuel");
  await panel.getByRole("button",{name:"Confirmer",exact:true}).click();
  await panel.getByText(/Enregistré\. Les périodes concernées sont recalculées/).waitFor();
  await screenshot(page,"04-tarif-programme");
  const before=await ws(page,{type:"eleconomy/ui",view:"dashboard"});
  await panel.locator(".simulator summary").click();
  await panel.locator(".simulator input[name=count]").fill("11");
  await panel.locator(".simulator input[type=range]").fill("70");
  await panel.locator(".simulator input[type=range]").fill("75");
  await panel.locator("input[name=trial]").fill("77.50");
  await panel.getByRole("button",{name:/Simuler sans enregistrer|Simulate without saving/}).click();
  await panel.getByText(/Régularisation annuelle estimée|Estimated annual settlement/).waitFor();
  assert.match(await panel.locator(".simulator").innerText(),/852,50/);
  const after=await ws(page,{type:"eleconomy/ui",view:"dashboard"});
  assert.deepEqual(before.plan,after.plan);
  assert.deepEqual(before.settlement,after.settlement);
  await screenshot(page,"22-simulateur");
  // Hold a real response from the old basis. Replace the refreshed cycle DTO
  // with the synthetic opposite-sign case, as a deterministic UI race witness.
  await page.evaluate(async () => {
    const {conn}=await window.hassConnection;
    const send=conn.sendMessagePromise.bind(conn);
    const state=window.r1Trial={held:false,delivered:false};
    conn.sendMessagePromise=async msg=>{
      const response=await send(msg);
      if(msg.type==="eleconomy/ui"&&msg.view==="annual_trial") {
        await new Promise(resolve=>{state.release=resolve;state.held=true;});
        state.delivered=true;
        return {...response,settlement:"-10.00"};
      }
      if(msg.type==="eleconomy/ui"&&msg.view==="dashboard")return {...response,annual:{...response.annual,basis:"corrected-fixture"},
        settlement:{...response.settlement,settlement:"10.00",status:"due"}};
      return response;
    };
    state.restore=()=>conn.sendMessagePromise=send;
  });
  await panel.locator("input[name=trial]").fill("80");
  await panel.getByRole("button",{name:/Simuler sans enregistrer|Simulate without saving/}).click();
  await page.waitForFunction(()=>window.r1Trial.held);
  await panel.getByRole("button",{name:/^Actualiser$|^Refresh$/}).click();
  await panel.getByText(/10,00\s*€ à payer/).waitFor();
  await page.evaluate(()=>window.r1Trial.release());
  await page.waitForFunction(()=>window.r1Trial.delivered);
  assert.equal(await panel.getByText(/10,00\s*€ à récupérer/).count(),0);
  await page.evaluate(()=>window.r1Trial.restore());

  await panel.locator("nav a[href='/eleconomy/fiabilite']").click();
  await panelReady(page,"fiabilite");
  await panel.locator("tbody tr").first().waitFor();
  await panel.getByText(/Enedis non connecté|Enedis not connected/).waitFor();
  await screenshot(page,"05-fiabilite");
  await panel.locator("a[href='/config/integrations/integration/eleconomy']").click();
  await page.locator("ha-config-integration-page").waitFor();
  const integration=page.locator("ha-config-integration-page");
  const configure=integration.getByRole("button",{name:/^(Configurer|Configure)$/}).first();
  await configure.click();
  await page.locator("dialog-data-entry-flow").getByText(/Réglages avancés|Advanced settings/).waitFor();
  const optionsLink=page.locator('dialog-data-entry-flow a[href$="/eleconomy/configuration"]');
  await optionsLink.waitFor();
  metrics.nativeOptionsLink=await optionsLink.count();
  await screenshot(page,"configuration-native-secours");
  await page.locator("dialog-data-entry-flow").getByText(/Réglages avancés|Advanced settings/).click();
  await page.locator("dialog-data-entry-flow ha-form").first().waitFor();
  await screenshot(page,"12-options-ha");
  await screenshot(page,"04-options-modes");
  const mobile=await contextFor(admin,{width:390,height:844},"light");
  await mobile.page.goto(`${url}/eleconomy/resume`);
  const mobilePanel=await panelReady(mobile.page,"resume");
  await mobilePanel.locator("eleconomy-curve .line").first().waitFor();
  await mobilePanel.locator(".slot.today .amount").waitFor();
  assert.equal(await mobilePanel.evaluate(el=>el.scrollWidth),await mobilePanel.evaluate(el=>el.clientWidth));
  const mobilePlot=mobilePanel.locator("eleconomy-curve svg");
  await mobilePlot.scrollIntoViewIfNeeded();
  const powerBox=await mobilePlot.boundingBox();
  const firstPoint=Number((await mobilePlot.locator(".line").first().getAttribute("d")).match(/^M([\d.]+),/)[1]);
  const firstReading=await mobilePanel.locator("eleconomy-curve select option:not([disabled])").first().getAttribute("value");
  await mobile.page.touchscreen.tap(powerBox.x+powerBox.width*firstPoint/480+1,powerBox.y+powerBox.height*.5);
  assert.equal(await mobilePanel.locator("eleconomy-curve select").inputValue(),firstReading);
  await screenshot(mobile.page,"06-resume-mobile");
  await validated(mobile.page,"12-mobile",mobilePanel.locator(".slot.power"));
  await mobile.page.goto(`${url}/eleconomy-recette/recette`);
  const narrowCard=mobile.page.locator("eleconomy-card").first();
  await narrowCard.locator(".card-body").waitFor();
  assert.equal(await narrowCard.evaluate(el=>el.scrollWidth),await narrowCard.evaluate(el=>el.clientWidth));
  await screenshot(mobile.page,"23-lovelace-mobile");
  await mobile.c.close();

  const tablet=await contextFor(admin,{width:900,height:1120},"dark");
  await tablet.page.addInitScript(()=>localStorage.setItem("selectedTheme",JSON.stringify({theme:"Eleconomy OLED fixture",dark:true})));
  await tablet.page.goto(`${url}/eleconomy/resume`);
  await panelReady(tablet.page,"resume");
  let oled=await tablet.page.locator("eleconomy-panel").evaluate(el=>getComputedStyle(el).backgroundColor);
  if(oled!=="rgb(0, 0, 0)") {
    await ws(tablet.page,{type:"call_service",domain:"frontend",service:"set_theme",service_data:{name:"Eleconomy OLED fixture",mode:"dark"}});
    await tablet.page.reload();
    await panelReady(tablet.page,"resume");
    oled=await tablet.page.locator("eleconomy-panel").evaluate(el=>getComputedStyle(el).backgroundColor);
  }
  assert.equal(oled,"rgb(0, 0, 0)");
  await screenshot(tablet.page,"11-resume-tablette-oled");
   await validated(tablet.page,"13-oled",tablet.page.locator(".slot.power"));
   await tablet.page.setViewportSize({width:350,height:840});
   await tablet.page.goto(`${url}/eleconomy/equipements`);
   const oledDevices=await panelReady(tablet.page,"equipements");
   await oledDevices.locator(".device button").first().click();
   await oledDevices.getByText(/Apparence sur ce navigateur|Appearance in this browser/).click();
   const longName="Équipement synthétique avec un nom long pour un écran étroit";
   const oledAlias=oledDevices.getByLabel(/Nom affiché|Display name/);
   await oledAlias.fill(longName);
   await oledAlias.blur();
   const oledDevice=oledDevices.locator(".device").filter({hasText:longName});
   const nameArea=oledDevice.locator(".device-name span");
   await nameArea.waitFor();
   assert(await nameArea.evaluate(el=>el.clientWidth>=100 && el.scrollWidth<=el.clientWidth+1));
   await oledDevice.scrollIntoViewIfNeeded();
   await screenshot(tablet.page,"24-equipement-mobile-oled");
   await tablet.c.close();

  const english=await contextFor(admin,{width:980,height:940},"light","en");
  await english.page.goto(`${url}/eleconomy/contrat`);
  const enPanel=await panelReady(english.page,"contrat");
  await enPanel.getByText("Estimated billing cycle total",{exact:true}).waitFor();
  await enPanel.getByText("Month-to-date costs",{exact:true}).waitFor();
  assert.match(await enPanel.getByText(/Readings through/).first().textContent(),/\b(?:AM|PM)\b/);
  assert.doesNotMatch(await enPanel.locator(".section-stack").innerText(),/\b20\d{2}-\d{2}-\d{2}\b/);
  await english.c.close();

  await page.goto(`${url}/eleconomy-recette/complements`);
  const extra=page.locator("hui-root eleconomy-card");
  await extra.locator(".comparison-result").waitFor();
  await extra.getByText(/Consommation de fond|Background consumption/).waitFor();
  await screenshot(page,"04-lovelace-complements");
  await page.goto(`${url}/eleconomy-recette/masonry`);
  await page.locator("hui-masonry-view eleconomy-card").nth(5).waitFor();
  const deviceCard=page.locator("hui-masonry-view eleconomy-card").filter({has:page.getByRole("heading",{name:"Équipements",exact:true,level:2})});
  const otherDevices=deviceCard.getByText(/^Autres équipements \(21\)$/);
  await otherDevices.waitFor();
  assert.equal(await deviceCard.locator(".device:visible").count(),4);
  await otherDevices.click();
  assert.equal(await deviceCard.locator(".device:visible").count(),25);
  await otherDevices.click();
  await screenshot(page,"08-lovelace-masonry");
  const budgetCard=page.locator("eleconomy-card").filter({has:page.getByRole("heading",{name:"Dépenses et budget",exact:true})});
  assert.ok((await budgetActual(budgetCard).innerText()).startsWith(actual));
  await validated(page,"10-lovelace-compact",budgetCard.locator(".card-title"));
  const cardDetails=budgetCard.locator("summary").filter({hasText:"Détails du budget"});
  assert.equal(await cardDetails.locator("..").getAttribute("open"),null);
  await cardDetails.click();
  await budgetCard.getByText("Dépenses des jours clos",{exact:true}).waitFor();
  await validated(page,"11-lovelace-details",cardDetails);
  assert.equal(await budgetCard.locator("ha-card").evaluate(el=>el.scrollWidth),await budgetCard.locator("ha-card").evaluate(el=>el.clientWidth));
  await page.goto(`${url}/eleconomy-recette/anneaux`);
  const ring=page.locator("eleconomy-card").filter({has:page.getByRole("heading",{name:"Anneau jours clos"})});
  await ring.locator(".donut").waitFor();
  for (const name of ["Anneau mesures incompatibles","Anneau couverture insuffisante"]) {
    const noRing=page.locator("eleconomy-card").filter({has:page.getByRole("heading",{name})});
    await noRing.getByText(/Anneau indisponible|Ring unavailable/).waitFor();
    assert.equal(await noRing.locator(".donut").count(),0);
  }
  assert.match(await ring.locator(".device-meta").first().textContent(),/%/);
  await screenshot(page,"15-lovelace-anneaux");
  await page.goto(`${url}/eleconomy-recette/sans-graphique`);
  const noGraph=page.locator("eleconomy-card").first();
  await noGraph.getByText("Total TTC provisoire",{exact:true}).waitFor();
  await noGraph.getByText(/Cumul provisoire.*Relevés jusqu’à/).waitFor();
  assert.equal(await noGraph.locator("eleconomy-bars").count(),0);
  await screenshot(page,"24-historique-sans-graphique");
  await page.goto(`${url}/eleconomy-recette/styles`);
  for(const style of ["classic","premium","minimal","technical"]){
     const styled=page.locator(`eleconomy-card ha-card.${style}`);
     await styled.getByRole("heading",{name:`Style ${style}`}).waitFor();
     await styled.locator(".amount").nth(1).waitFor();
     if(style==="technical")await styled.getByText(/\d+ points tracés/).waitFor();
  }
  await screenshot(page,"25-lovelace-quatre-styles");
  await page.goto(`${url}/eleconomy-recette/densite`);
  const sizes=[];
  for(const name of ["Version standard","Version compacte"]){
    const example=page.locator("eleconomy-card").filter({has:page.getByRole("heading",{name,exact:true})});
    await example.locator(".amount").nth(1).waitFor();
    sizes.push(await example.locator("ha-card").boundingBox());
  }
  assert.ok(Math.abs(sizes[0].width-sizes[1].width)<1);
  assert.ok(sizes[0].height-sizes[1].height>=24,"Compact materially reduces height");
  metrics.r1StandardHeight=sizes[0].height;
  metrics.r1CompactHeight=sizes[1].height;
  await screenshot(page,"r1-lovelace-densite");
  await page.goto(`${url}/eleconomy-recette/recette?edit=1`);
  await page.locator("hui-root").waitFor();
  let edit=page.locator("hui-card-edit-mode").first();
  if(!await edit.count()){
    const menu=page.getByRole("button",{name:/Modifier le tableau de bord|Edit dashboard/}).first();
    if(await menu.count())await menu.click();
  }
  await edit.waitFor({state:"attached"});
  const editButton=edit.locator("[label],[title],[aria-label]").filter({hasText:/^$/});
  const nativeEdit=edit.getByRole("button",{name:/Modifier|Edit/}).first();
  if(await nativeEdit.count()){await edit.hover();await nativeEdit.press("Enter");}
  else {
    const item=editButton.first();
    if(!await item.count())throw new Error(`Unknown HA edit control: ${await edit.evaluate(x=>x.shadowRoot?.innerHTML.slice(0,1500))}`);
    await item.click();
  }
  const dialog=page.locator("hui-dialog-edit-card");
  await dialog.locator("eleconomy-card-editor").waitFor();
  const preview=dialog.locator(".element-preview eleconomy-card");
  await preview.locator(".card-body").waitFor();
  assert.equal(await dialog.locator(".element-preview eleconomy-card").count(),1);
  assert.equal(await dialog.locator("eleconomy-card-editor eleconomy-card").count(),0);
  const editor=dialog.locator("eleconomy-card-editor");
  await editor.evaluate(el=>el.addEventListener("config-changed",e=>el._lastEditedConfig=e.detail.config));
  assert.equal(await editor.evaluate(el=>el.raw.third_party_extension.marker),"keep this setting");
   await editor.getByRole("button",{name:/^Apparence et couleurs|^Appearance and colors/}).click();
   await editor.locator('input[type="color"]').waitFor();
   assert.equal(await editor.evaluate(el=>el._lastEditedConfig),undefined);
   await screenshot(page,"r1-editeur-couleurs");
  await editor.getByRole("button",{name:/Accueil|Home/}).click();
  const title=dialog.locator("eleconomy-card-editor ha-form").getByRole("textbox",{name:/Titre|Title/});
  await title.fill("Recette : puissance");
  await title.blur();
  await preview.getByRole("heading",{name:"Recette : puissance"}).waitFor();
  assert.equal(await editor.evaluate(el=>el._lastEditedConfig.third_party_extension.marker),"keep this setting");
  assert.equal(await editor.evaluate(el=>el._lastEditedConfig.style),undefined);
  await preview.locator(".amount").nth(1).waitFor();
  await screenshot(page,"09-lovelace-editeur");
  const layout=dialog.locator('ha-tab-group-tab[panel="layout"]');
  await layout.click();
  const widthBefore=(await preview.boundingBox()).width;
   const nativeLayout=dialog.locator("hui-card-layout-editor");
   await nativeLayout.waitFor();
   const localLabel=key=>nativeLayout.evaluate((el,k)=>el.hass.localize(
     `ui.panel.lovelace.editor.edit_card.layout.${k}`),key);
   const control=async key=>{
     const legacy=nativeLayout.locator(`ha-switch[name="${key.replaceAll("_","-")}"]`);
     if(await legacy.count())return legacy;
     const caption=await localLabel(key);
     assert.ok(caption && !caption.startsWith("ui."), `Missing HA layout label for ${key}`);
     return nativeLayout.locator("ha-list-item-switch").filter({
       has:page.getByText(caption,{exact:true}),
     });
   };
   const recommended=await control("recommended_size");
   await recommended.click();
   await nativeLayout.locator("ha-grid-size-picker").waitFor();
   await (await control("full_width")).click();
   assert.equal(await nativeLayout.evaluate(el=>el.config.grid_options.columns),"full");
  await preview.evaluate(async el=>{await el.updateComplete;await new Promise(r=>requestAnimationFrame(()=>requestAnimationFrame(r)));});
  const widthAfter=(await preview.boundingBox()).width;
  assert.ok(widthAfter>widthBefore,`Native layout did not increase width (${widthBefore} -> ${widthAfter})`);
  metrics.nativeResizePixels=[Math.round(widthBefore),Math.round(widthAfter)];
  await preview.locator(".amount").nth(1).waitFor();
  await screenshot(page,"10-lovelace-redimensionnement");
  await dialog.getByRole("button",{name:/^Enregistrer$|^Save$/}).click();
  await dialog.waitFor({state:"hidden"});
  const historyEdit=page.locator("hui-card-edit-mode").filter({has:page.locator("eleconomy-card").filter({has:page.getByRole("heading",{name:/^(Historique|History)$/})})}).first();
  await historyEdit.hover();
  await historyEdit.locator(".control").press("Enter");
  await dialog.locator(".element-preview eleconomy-bars .stack").first().waitFor();
  await dialog.locator(".element-preview").getByText("Total TTC provisoire",{exact:true}).waitFor();
  await screenshot(page,"14-lovelace-editeur-historique");
  await dialog.getByRole("button",{name:/^Annuler$|^Cancel$/}).click();
  await dialog.waitFor({state:"hidden"});

  const restricted=await contextFor(viewer,{width:1120,height:800},"light");
  await restricted.page.goto(`${url}/eleconomy-recette/recette`);
  const blocked=restricted.page.locator("eleconomy-card").first();
  await blocked.getByText(/Accès non autorisé|Access denied/).waitFor();
  assert.equal(await blocked.locator(".amount").count(),0);
  assert.equal(await restricted.page.locator("ha-sidebar #sidebar-panel-eleconomy").count(),0);
  await screenshot(restricted.page,"13-lovelace-lecteur");
  await restricted.page.goto(`${url}/eleconomy/contrat`);
  assert.equal(await restricted.page.locator("eleconomy-panel").count(),0);
  await restricted.c.close();

  await page.goto(`${url}/eleconomy/resume`);
  await panelReady(page,"resume");
  const api=`${url}/api/config/config_entries/entry/${entry}`;
  const headers={Authorization:`Bearer ${admin.access_token}`};
  const reload=await c.request.post(`${api}/reload`,{headers});
  assert.ok(reload.ok(),`reload returned HTTP ${reload.status()}`);
  await page.reload();
  await panelReady(page,"resume");
  withdrawing=true;
  const removed=await c.request.delete(api,{headers});
  assert.ok(removed.ok(),`remove returned HTTP ${removed.status()}`);
  const asset=await c.request.get(`${url}/eleconomy-assets/eleconomy.js`);
  assert.equal(asset.status(),404);
  await page.goto(`${url}/eleconomy-recette/recette`);
  await page.locator("hui-root").waitFor();
  assert.equal(await page.evaluate(()=>customElements.get("eleconomy-card")!==undefined),false);
  withdrawing=false;
  clearErrors();
  console.log(JSON.stringify(metrics));
  await writeFile(resolve(target,"mesures.json"),JSON.stringify(metrics,null,2)+"\n");
  await c.close();
} catch (error) {
  if(witness) {
    console.error(await witness.evaluate(()=>{
      const tags=["home-assistant","hui-root","hui-sections-view","eleconomy-card","eleconomy-panel","ha-auth-flow"];
      const inventory={};
      const crawl=node=>{for(const child of node.children){if(tags.includes(child.localName))inventory[child.localName]=(inventory[child.localName]??0)+1;
        if(child.shadowRoot)crawl(child.shadowRoot); crawl(child);}};
      crawl(document.documentElement);
      return {path:location.pathname,defined:!!customElements.get("eleconomy-card"),inventory,text:document.body.innerText.slice(0,200)};
    }).catch(()=>({})),errors);
    await screenshot(witness,"diagnostic").catch(()=>{});
  }
  throw error;
} finally {
  await browser.close();
}
