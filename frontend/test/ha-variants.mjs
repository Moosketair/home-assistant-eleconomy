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
  if(fixture==="power-estimate") {
    await p.goto(`${url}/eleconomy-vide/equipements`);
    const cards=p.locator("eleconomy-card");
    for (const [i,label,file] of [
      [0,"Total TTC provisoire","26-historique-estime-ouvert.png"],
      [1,"Total TTC estimé","27-historique-estime-clos.png"],
    ]) {
      const card=cards.nth(i);
      await card.getByText(label,{exact:true}).waitFor();
      await card.getByText("Inclut des estimations par intégration de puissance",{exact:true}).waitFor();
      assert.equal(await card.locator("eleconomy-bars").count(),0);
      if(i===0) await card.getByText(/Cumul provisoire.*Relevés jusqu’à/).waitFor();
      else assert.equal(await card.getByText(/Cumul provisoire/).count(),0);
      await card.screenshot({path:resolve(captures,file),animations:"disabled"});
    }
  } else {
  await p.goto(`${url}/eleconomy/resume`);
  const panel=p.locator("eleconomy-panel");
  const tariff=panel.locator(".slot.tariff");
  await tariff.locator(".amount").waitFor();
  await panel.locator(".slot.monthForecast .amount").waitFor();
  await panel.locator(".slot.devices").getByText("Aucun équipement dans cette sélection.").waitFor();
  assert.match(await panel.locator(".slot.monthForecast").textContent(),/Données insuffisantes/);
  if(regime==="base") {
    assert.match(await tariff.textContent(),/Base/);
    assert.match(await tariff.locator(".amount").textContent(),/0,199\s*€\/kWh/);
    assert.match(await panel.locator(".slot.power").textContent(),/Aucune puissance active fraîche/);
    assert.equal(await panel.locator("eleconomy-curve .line").count(),0);
    await panel.locator(".slot.today .amount").waitFor();
    assert.match(await panel.locator(".slot.today .quiet").first().textContent(),/Énergie seule\s*·\s*Données partielles/);
    assert.match(await panel.locator(".slot.today .amount").textContent(),/0,60\s*€/);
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
    await history.getByText("Total TTC",{exact:true}).waitFor();
    assert.equal((await history.getByText("Total TTC",{exact:true}).locator("+ dd").textContent()).trim(),"—");
  }
  }
} finally {
  await browser.close();
}
