import assert from "node:assert/strict";
import { mkdir } from "node:fs/promises";
import { resolve } from "node:path";
import { chromium } from "playwright-core";

let input="";
for await (const chunk of process.stdin) input+=chunk;
const {url,token,meter}=JSON.parse(input);
const target=resolve(process.env.ELECONOMY_CAPTURE_DIR,"05a-enedis");
await mkdir(target,{recursive:true});
const browser=await chromium.launch({executablePath:process.env.CHROMIUM || "/usr/bin/chromium",
  args:["--no-sandbox","--disable-dev-shm-usage","--disable-background-networking","--disable-gpu"]});
try {
  const context=await browser.newContext({viewport:{width:1366,height:1050},locale:"fr-FR",hasTouch:true,serviceWorkers:"block"});
  await context.route("**/*",route=>new URL(route.request().url()).origin===url?route.continue():route.abort());
  const page=await context.newPage();
  page.setDefaultTimeout(7500);
  await page.addInitScript(({token,url})=>{
    if(location.origin!==url)return;
    localStorage.setItem("hassTokens",JSON.stringify(token));
    localStorage.setItem("selectedLanguage","fr");
  },{token,url});
  const capture=async (name, focus)=>{
    if(focus) await focus.evaluate(el=>el.scrollIntoView({block:"center",behavior:"instant"}));
    await page.evaluate(()=>{
      if(document.getElementById("evidence-synthetic"))return;
      const marker=document.createElement("span");
      marker.id="evidence-synthetic";
       marker.textContent="05.A · DONNÉES SYNTHÉTIQUES";
      marker.style.cssText="position:fixed;inset:auto 10px 10px auto;pointer-events:none;z-index:9999;background:#152733;color:white;border:1px solid #fff;border-radius:4px;padding:4px 8px;font:12px sans-serif";
      document.body.append(marker);
    });
    await page.screenshot({path:resolve(target,`${name}.png`),animations:"disabled",timeout:10000});
  };
  await page.goto(`${url}/eleconomy/historique`);
  const panel=page.locator("eleconomy-panel");
  await panel.getByRole("button",{name:"Calendrier",exact:true}).click();
  for(const [civil,name,witness] of [
    [6,"01-historique-hp-hc",/HP|Heures pleines/i],
    [7,"02-historique-tempo",/Rouge|Red/i],
    [8,"03-courbe-partielle",/Partiel/i],
    [9,"04-divergence",/Écart : journalier Enedis moins courbe/i],
  ]){
    await panel.locator(".energy-calendar button").filter({has:page.getByText(String(civil),{exact:true})}).click();
    const expectedCount=civil===8?40:civil===7?47:48;
    const start=Date.UTC(2026,11,civil-1,23)*1000;
    const curve=panel.locator(`.remote-curve[data-start="${start}"]`);
    await curve.waitFor();
    const chart=curve.locator("eleconomy-load-curve");
    await chart.locator("rect").first().waitFor({state:"attached"});
    assert.equal(await curve.locator("rect").count(),expectedCount);
    const metadata=curve.locator("details");
    assert.equal(await metadata.getAttribute("open"),null);
    const visible=await curve.textContent();
    assert.match(visible,witness);
    if(civil===7){await page.setViewportSize({width:960,height:1024});await page.emulateMedia({colorScheme:"dark"});}
    const plot=chart.locator("svg");
    assert.ok(new Set(await chart.locator("rect").evaluateAll(bars=>bars.map(r=>r.getAttribute("height")))).size>5);
    if(civil===6) {
      await chart.locator("rect.proven").first().hover();
      await chart.locator(".detail").getByText(/0,0825\s*kWh/).waitFor();
      assert.match(await chart.locator(".detail").textContent(),/165\s*W.*Heures creuses.*€\/kWh/s);
      assert.equal(new Set(await chart.locator("rect").evaluateAll(bars=>bars.map(r=>r.getAttribute("fill")))).size,2);
    } else if (civil===7) {
      assert.equal(await chart.locator("rect.unknown").count(),1);
      await chart.locator("rect.unknown").tap();
      await chart.locator(".detail").getByText(/Tarif non établi/).waitFor();
      assert.doesNotMatch(await chart.locator(".detail").textContent(),/€/);
    } else if(civil===8) {
      await plot.scrollIntoViewIfNeeded();
      const {x,y,width,height}=await plot.boundingBox();
      await page.touchscreen.tap(x+width*.34,y+height*.55);
      await chart.locator(".detail").getByText("Aucune mesure à cette heure.").waitFor();
      await page.setViewportSize({width:430,height:940});
      assert.ok(await chart.evaluate(e=>e.scrollWidth<=e.clientWidth+1));
    }
    await capture(name,curve.locator("h3"));
  }
  await page.emulateMedia({colorScheme:"light"});
  await page.setViewportSize({width:420,height:1000});
  await panel.locator(".recovery summary").first().click();
  await panel.getByRole("button",{name:"Importer un historique Enedis",exact:true}).click();
  const upload=panel.locator(".import-tile");
  await upload.locator('input[type="file"]').setInputFiles({
    name:"fixture-synthetique.csv",mimeType:"text/csv",
    buffer:Buffer.from("Date;Valeur (en kWh)\n04/12/2026;8,25\n09/12/2026;99\n"),
  });
  await upload.locator('input[name="meter"]').fill(meter);
  await upload.locator('input[name="attested"]').check();
  await upload.locator('input[name="correct"]').check();
  await upload.getByRole("button",{name:"Analyser sans écrire"}).click();
  await upload.getByRole("button",{name:"Importer avec corrections"}).waitFor();
  await upload.getByRole("alert").filter({hasText:"Correction autorisée"}).waitFor();
  await capture("05-apercu-correction",upload);
  await upload.locator('input[name="correct"]').uncheck();
  assert.equal(await upload.locator("[data-import-confirm]").count(),0);
  await upload.getByRole("button",{name:"Analyser sans écrire"}).click();
  await upload.getByRole("heading",{name:"Aperçu de l’import"}).waitFor();
  await upload.getByText("fixture-synthetique.csv",{exact:true}).waitFor();
  assert.match(await upload.locator(".import-result").textContent(),/107,25\s*kWh.*8,25\s*kWh/s);
  assert.equal(await upload.locator(".import-result details").getAttribute("open"),null);
  await capture("05-apercu-conflit",upload);
  await upload.getByRole("button",{name:"Importer uniquement les nouvelles données"}).click();
  await upload.getByRole("heading",{name:"Résultat de l’import"}).waitFor();
  assert.match(await upload.locator(".import-result").textContent(),/Données importées\s*1 jour.*Jours en conflit \(ignorés\)\s*1/s);
  await capture("06-resultat-import",upload);
  await page.setViewportSize({width:1280,height:940});
  await panel.locator("nav").getByRole("link",{name:"État des données",exact:true}).click();
  const gateway=panel.locator(".tile").filter({hasText:"MyElectricalData V2"}).filter({hasText:"Expérimental"});
  await gateway.waitFor();
  assert.equal(await gateway.locator("details").getAttribute("open"),null);
  await gateway.getByText("Dernière lecture réussie",{exact:true}).waitFor();
  await capture("07-fiabilite",gateway.getByRole("heading").first());
  await panel.locator("nav").getByRole("link",{name:"Budget",exact:true}).click();
  const tech=panel.locator(".tile").filter({hasText:"Informations techniques Enedis"});
  await tech.getByText(/22\s+h\s+00.*06\s+h\s+00/).waitFor();
  assert.match(await tech.textContent(),/à confirmer/);
  assert.equal(await tech.locator("details").getAttribute("open"),null);
  await panel.locator("summary").filter({hasText:/Recette synthétique.*Tempo.*r1/s}).waitFor();
  assert.equal(await panel.locator("summary").filter({hasText:/· Programmé/}).count(),0);
  await capture("08-contrat-technique",tech.getByRole("heading").first());
  await page.goto(`${url}/eleconomy-recette/enedis`);
  const card=page.locator("hui-root eleconomy-card");
  await card.getByText("Historique Enedis synthétique",{exact:true}).waitFor();
  await card.locator("eleconomy-bars").waitFor();
  await capture("09-lovelace-historique",card);
} finally {
  await browser.close();
}
