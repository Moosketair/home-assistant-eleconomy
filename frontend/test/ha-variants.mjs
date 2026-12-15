import assert from "node:assert/strict";
import { mkdir } from "node:fs/promises";
import { resolve } from "node:path";
import { chromium } from "playwright-core";

let input="";
for await (const chunk of process.stdin) input+=chunk;
const {url,admin,regime,captures,case:fixture,now}=JSON.parse(input);
await mkdir(captures,{recursive:true});
const browser=await chromium.launch({executablePath:process.env.CHROMIUM || "/usr/bin/chromium",
  args:["--no-sandbox","--disable-dev-shm-usage","--disable-background-networking","--disable-gpu"]});
try {
  const c=await browser.newContext({viewport:{width:1440,height:1000},colorScheme:"light",
    locale:"fr-FR",timezoneId:"America/Montreal",reducedMotion:"reduce",serviceWorkers:"block"});
  await c.route("**/*",route=>new URL(route.request().url()).origin===url?route.continue():route.abort());
  const p=await c.newPage();
  if(now) await p.clock.setFixedTime(new Date(now));
  p.setDefaultTimeout(7500);
  await p.addInitScript(({url,admin})=>{
    if(location.origin!==url)return;
    localStorage.setItem("hassTokens",JSON.stringify(admin));
    localStorage.setItem("selectedLanguage","fr");
  },{url,admin});
  if(fixture==="reliability-r1") {
    await p.goto(`${url}/eleconomy/fiabilite`);
    const panel=p.locator("eleconomy-panel");
    const days=panel.locator("details").filter({has:p.getByText("État énergétique par jour",{exact:true})});
    await days.locator("summary").click();
    for (const label of ["Concordance sur le total journalier seulement","Donnée Enedis sans comparaison locale",
      "Écart avec Enedis sur le total journalier","Couverture partielle, non vérifiée","Sans vérification Enedis"]) {
      await days.getByText(label,{exact:false}).first().waitFor();
    }
    await days.screenshot({path:resolve(captures,"r1-fiabilite-jours.png"),animations:"disabled"});
    await panel.locator(".origins .origin-grid button").first().waitFor();
    assert.match(await panel.locator(".origins .tools b").innerText(),/décembre 2026/);
    await panel.locator(".source-check").getByRole("button",{name:"Période précédente",exact:true}).click();
    await panel.locator(".source-check dt").filter({hasText:/23 nov/}).first().waitFor({state:"attached"});
    await panel.getByRole("button",{name:"Voir les jours",exact:true}).click();
    const selected=panel.locator(".origin-grid button[aria-pressed=true]");
    await selected.waitFor();
    assert.match(await panel.locator(".origins .tools b").innerText(),/novembre 2026/);
    assert.match(await selected.getAttribute("aria-label"),/23 nov.*Sans donnée/);
    await panel.locator(".origin-grid + p + h3").waitFor();
    await p.screenshot({path:resolve(captures,"alerte-mois-precedent.png"),animations:"disabled"});
    const recover=panel.locator('.origins a[href*="task=history"]');
    await recover.click();
    const wizard=panel.locator("eleconomy-options dialog");
    await wizard.waitFor();
    assert.deepEqual(await wizard.locator('input[type=date]').evaluateAll(inputs=>inputs.map(i=>i.value)),["2026-11-23","2026-11-23"],await wizard.innerText());
    await p.screenshot({path:resolve(captures,"relecture-ciblee.png"),animations:"disabled"});
    await wizard.getByRole("button",{name:"Annuler"}).click();
    await p.goto(`${url}/eleconomy/historique`);
    await panel.locator("eleconomy-bars").first().waitFor();
    await p.screenshot({path:resolve(captures,"r1-historique-sans-tarifs.png"),animations:"disabled"});
    await panel.getByRole("button",{name:"kWh",exact:true}).click();
    await panel.locator(".periods [data-period=custom]").click();
    const range=async(start,end)=>{
      await panel.locator("input[name=start]").fill(start);
      await panel.locator("input[name=end]").fill(end);
      await panel.getByRole("button",{name:"Appliquer",exact:true}).click();
      await panel.locator(`eleconomy-bars [data-label="${start}"]:first-child`).waitFor();
    };
    await range("2026-12-02","2026-12-04");
    const checks=panel.locator(".metric h3 .tip.check");
    assert.equal(await checks.count(),2);
    await checks.first().focus();
    await checks.first().getByRole("tooltip").waitFor();
    await p.screenshot({path:resolve(captures,"provenance-enedis.png")});
    await range("2026-12-01","2026-12-04");
    assert.equal(await checks.count(),0);
    await p.screenshot({path:resolve(captures,"provenance-mixte.png")});
    // Isolate the installed chart at mobile width with a sub-milli-kWh series.
    await p.setViewportSize({width:320,height:844});
    const axis=await p.evaluate(async()=>{
      const graph=document.createElement("eleconomy-bars");
      graph.unit="kWh";
      graph.rows=[{day:"2026-12-01",kwh:"0.00012"},{day:"2026-12-02",kwh:"0.00004"}];
      graph.style.cssText="position:fixed;inset:0 auto auto 0;width:100%;background:white;color:black;z-index:9999";
      document.body.append(graph);
      await graph.updateComplete;
      await new Promise(r=>requestAnimationFrame(()=>requestAnimationFrame(r)));
      const labels=[...graph.shadowRoot.querySelectorAll(".axis span")].map(s=>s.innerText);
      return {labels,overflow:graph.scrollWidth-graph.clientWidth};
    });
    assert.deepEqual(axis,{labels:["0,0002 kWh","0,0001 kWh","0 kWh"],overflow:0});
    await p.locator("body > eleconomy-bars").screenshot({path:resolve(captures,"graduations-320.png")});
    // Let Core accept the write, then control response delivery across remounts.
    for(const mode of ["after","before","lost"]){
      await p.goto(`${url}/eleconomy/configuration?task=history&day=2026-11-23&last=2026-11-23`);
      await wizard.getByRole("button",{name:"Vérifier sans envoyer"}).click();
      let writes=0;
      const path="**/config/config_entries/options/flow/*";
      const intercept=async route=>{
        if(route.request().method()!=="POST")return route.continue();
        writes++;
        const response=await route.fetch();
        assert.equal((await response.json()).type,"create_entry");
        if(mode!=="after")await remount();
        if(mode==="lost")return route.abort();
        await route.fulfill({response});
      };
      const remount=()=>panel.locator("eleconomy-options").evaluate(old=>{
        const fresh=document.createElement("eleconomy-options");
        Object.assign(fresh,{hass:old.hass,context:old.context,task:"history",openHistory:true,historyRange:old.historyRange});
        old.replaceWith(fresh);
      });
      await p.route(path,intercept);
      await wizard.getByRole("button",{name:"Relire ces jours"}).click();
      const message=panel.getByText(mode==="lost"?/Accusé de réception indisponible/:/Demande de récupération acceptée/);
      await message.first().waitFor({state:"attached"});
      if(mode!=="before"){
        const time=await panel.locator("eleconomy-options").evaluate(old=>{
          const anchor=document.createComment("options suspended");
          const fresh=document.createElement("eleconomy-options");
          Object.assign(fresh,{hass:old.hass,context:old.context,task:"history",openHistory:true,historyRange:old.historyRange});
          old.replaceWith(anchor);
          window.restoreOptions=()=>anchor.replaceWith(fresh);
          return Date.now();
        });
        await p.clock.setFixedTime(new Date(time+90000));
        await p.evaluate(()=>window.restoreOptions());
      }
      await message.first().waitFor();
      await panel.getByRole("link",{name:"Voir l’avancement ou le bilan"}).first().waitFor();
      await panel.getByRole("button",{name:"Fermer l’avis"}).click();
      await message.first().waitFor({state:"detached"});
      assert.equal(await wizard.isVisible(),false);
      assert.equal(writes,1);
      await p.unroute(path,intercept);
    }
  } else if(fixture.startsWith("season-")) {
    await p.goto(`${url}/eleconomy/contrat`);
    const panel=p.locator("eleconomy-panel");
    const seasonal=panel.locator("[data-season-transition]");
    await seasonal.getByText("Jour de bascule saisonnière",{exact:true}).waitFor();
    assert.equal(await panel.getByText(/Heures creuses appliquées/).count(),0);
    const data=await p.evaluate(async()=>{
      const {conn}=await window.hassConnection;
      return conn.sendMessagePromise({type:"eleconomy/ui",view:"live"});
    });
    const expected=fixture==="season-unknown"?null:"hc";
    assert.equal(data.tariff.category,expected);
    assert.equal(data.tariff.season_day.find(x=>x.start<=data.tariff.as_of&&data.tariff.as_of<x.end).category,expected);
    if(expected===null) {
      const unknown=seasonal.getByText("Indéterminé selon le calendrier",{exact:true});
      await unknown.first().waitFor();
      assert.equal(await unknown.count(),2);
    } else if(fixture==="season-fall") {
      await seasonal.getByText(/02[\s\u00a0]*(h|:)[\s\u00a0]*30\s*(UTC|GMT)\+2.*02[\s\u00a0]*(h|:)[\s\u00a0]*00\s*(UTC|GMT)\+1/).waitFor();
      assert.equal(data.tariff.season_day.at(-1).end-data.tariff.season_day[0].start,25*3600e6);
    } else {
      assert.equal(await seasonal.getByText(/Indéterminé/).count(),0);
      assert.match(await seasonal.textContent(),/06[\s\u00a0]*(h|:)[\s\u00a0]*00/);
    }
    const journal=panel.getByRole("heading",{name:"Historique des barèmes et signaux",exact:true});
    const section=journal.locator("xpath=ancestor::section[1]");
    await section.locator("summary").first().click();
    await section.getByText("Abonnement annuel TTC",{exact:true}).waitFor();
    await section.getByText(/100,01\s*€/).waitFor();
    await p.screenshot({path:resolve(captures,`${fixture}.png`),animations:"disabled"});
  } else if(fixture==="partial-prefix") {
    await p.goto(`${url}/eleconomy/historique?period=day`);
    const panel=p.locator("eleconomy-panel");
    const details=panel.locator(".comparison-result");
    await details.waitFor();
    const text=await details.innerText();
    assert.match(text,/même heure/);
    assert.match(text,/Écart de dépenses\s+[-−]2,70\s*€\s*·\s*Partiel/);
    assert.doesNotMatch(text,/[%↑↓→]/);
    const cost=panel.locator(".metric").first();
    await cost.locator(".amount").waitFor();
    assert.match(await cost.innerText(),/Dépenses/);
    assert.equal(await cost.locator(".variation").count(),0);
    await details.scrollIntoViewIfNeeded();
    await p.screenshot({path:resolve(captures,"historique-ecart-partiel.png"),animations:"disabled"});
  } else if(fixture==="power-estimate") {
    await p.goto(`${url}/eleconomy-vide/equipements`);
    const cards=p.locator("eleconomy-card");
    for (const [i,file] of [
      [0,"26-historique-estime-ouvert.png"],
      [1,"27-historique-estime-clos.png"],
    ]) {
      const card=cards.nth(i);
      await card.getByText(/Dépenses calculables/).waitFor();
      await card.locator("p.quiet").filter({hasText:/Partiel/i}).first().waitFor();
      assert.match(await card.locator(".amount").innerText(),/2,26\s*€/);
      await card.getByText("Inclut des estimations par intégration de puissance",{exact:true}).waitFor();
      assert.equal(await card.locator("eleconomy-bars").count(),0);
      if(i===0) await card.getByText(/Partiel.*Relevés jusqu’à/is).waitFor();
      else assert.equal(await card.getByText(/Relevés jusqu’à/).count(),0);
      assert.equal(await card.getByText(/^Total TTC (provisoire|estimé)$/).count(),0);
      await card.screenshot({path:resolve(captures,file),animations:"disabled"});
    }
  } else {
  await p.goto(`${url}/eleconomy/resume`);
  const panel=p.locator("eleconomy-panel");
  const tariff=panel.locator(".slot.tariff");
  await tariff.locator(".amount").waitFor();
  await panel.locator(".personalize summary").click();
  await panel.locator("[data-block=monthForecast] input").check();
  await panel.locator(".personalize summary").click();
  await panel.locator(".slot.monthForecast .amount").waitFor();
  await panel.locator(".slot.devices").getByText("Aucun équipement dans cette sélection.").waitFor();
  assert.match(await panel.locator(".slot.monthForecast").textContent(),/Données insuffisantes/);
  if(regime==="base") {
    assert.match(await tariff.textContent(),/Base/);
    assert.match(await tariff.locator(".amount").textContent(),/0,199\s*€\/kWh/);
    assert.match(await panel.locator(".slot.power").textContent(),/Aucune puissance active fraîche/);
    assert.equal(await panel.locator("eleconomy-curve .line").count(),0);
    await panel.locator(".slot.today .amount").waitFor();
    assert.match(await panel.locator(".slot.today .quiet").first().textContent(),/Partiel/i);
    const n=new Date(Date.UTC(new Date().getUTCFullYear(),new Date().getUTCMonth()+1,0)).getUTCDate();
    assert.match(await panel.locator(".slot.today .amount").textContent(),
      new RegExp((.597+18.6/n).toFixed(2).replace(".",",")+"\\s*€"));
  } else {
    assert.match(await tariff.textContent(),/Tempo.*Blanc/s);
    assert.doesNotMatch(await tariff.textContent(),/Demain/);
    assert.match(await panel.locator(".slot.power .amount").textContent(),/732\s*W/);
    const data=await p.evaluate(async()=>{
      const {conn}=await window.hassConnection;
      return conn.sendMessagePromise({type:"eleconomy/ui",view:"live"});
    });
    assert.equal(data.tariff.tariff_zone,"Europe/Paris");
    assert.ok(data.tariff.next_at);
    assert.equal(new Date(data.tariff.next_at/1000).getUTCHours(),fixture==="tempo-winter"?21:20);
    assert.match(await tariff.textContent(),/22\s+h\s+00\s*Europe\/Paris/);
  }
  await p.screenshot({path:resolve(captures,fixture==="base"?"18-resume-base-sans-puissance.png":
    fixture==="tempo-winter"?"19-resume-tempo.png":"25-resume-tempo-ete.png"),animations:"disabled"});
  await panel.locator("nav a[href='/eleconomy/equipements']").click();
  await panel.getByText("Aucun équipement dans cette sélection.").waitFor();
  await p.goto(`${url}/eleconomy-vide/equipements`);
  await p.locator("eleconomy-card").getByText("Aucun équipement dans cette sélection.").waitFor();
  if(regime==="tempo") {
    const history=p.locator("eleconomy-card").filter({has:p.getByRole("heading",{name:"Historique kWh",exact:true})});
    await history.getByText(/Consommation provisoire.*Relevés jusqu’à/).waitFor();
    assert.match(await history.locator(".amount").textContent(),/8\s*kWh/);
    await history.locator("summary").click();
    const partial=history.getByText("Abonnement seul",{exact:true});
    await partial.waitFor();
    assert.match(await partial.locator("+ dd").textContent(),/0,60\s*€/);
  }
  }
} finally {
  await browser.close();
}
