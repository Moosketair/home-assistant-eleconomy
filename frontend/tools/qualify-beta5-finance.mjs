import assert from "node:assert/strict";
import { mkdir } from "node:fs/promises";
import { join } from "node:path";
import { chromium } from "playwright-core";

let input="";
for await (const chunk of process.stdin) input+=chunk;
const {url,tokens,captures}=JSON.parse(input);
await mkdir(captures,{recursive:true});
const browser=await chromium.launch({executablePath:process.env.CHROMIUM || undefined,args:["--no-sandbox"]});
try {
  const context=await browser.newContext({locale:"fr-FR",viewport:{width:1250,height:950}});
  await context.addInitScript(credentials=>localStorage.setItem("hassTokens",JSON.stringify(credentials)),tokens);
  const page=await context.newPage();
  await page.goto(`${url}/eleconomy/contrat`,{waitUntil:"domcontentloaded"});
  const panel=page.locator("eleconomy-panel");
  await panel.locator(".settlement-body").getByText(/Présumé versé|Presumed paid/).waitFor({timeout:14_000});
  assert.equal(await panel.getByText(/Présumé versé|Presumed paid/).filter({visible:true}).count(),1);
  const progress=panel.getByRole("progressbar");
  assert.deepEqual(await progress.evaluate(el=>[el.value,el.max]),[1500,1650]);
  assert.match(await panel.locator(".payment-summary").innerText(),/1[\s ]650[,.]00/);
  await panel.screenshot({path:join(captures,"onze-echeances-presumees.png")});
  await page.goto(`${url}/config/integrations/integration/eleconomy`);
  await page.locator("ha-config-integration-page").getByRole("button",{name:/^Configurer$|^Configure$/}).first().click();
  const dialog=page.locator("dialog-data-entry-flow");
  await dialog.getByText(/^(Mes paiements|My payments)$/).click();
  for(const name of [/Ma période de consommation facturée|My billed consumption period/,/Exceptions et corrections|Exceptions and corrections/]){
    await dialog.getByText(name,{exact:true}).click();
  }
  await dialog.getByText(/Dernier jour inclus|Last day included/).waitFor();
  await dialog.getByText(/Versements confirmés et exceptions|Confirmed payments and exceptions/).waitFor();
  await page.screenshot({path:join(captures,"paiements-formulaire-natif.png"),animations:"disabled"});
  await page.goto(`${url}/eleconomy/resume`);
  const today=panel.locator(".slot.today");
  await today.locator(".amount").waitFor({timeout:12_000});
  await today.screenshot({path:join(captures,"jour-provisoire.png")});
  assert.match(await today.innerText(),/19[,.]49/);
  assert.match(await today.locator(".amount").innerText(),/3[,.]58/);
  assert.match(await today.innerText(),/Dépenses connues · partiel|Known spending · partial/);
  assert.doesNotMatch(await today.innerText(),/Couverture des relevés partielle|Partial reading coverage/);
  await today.locator(".open-card").click();
  const detail=panel.locator(".section-stack");
  await detail.getByText(/Relevés jusqu’à|Readings through/).first().waitFor({timeout:12_000});
  const spending=detail.getByText(/Dépenses calculables \(partielles\)|Calculable expenses \(partial\)/);
  await spending.waitFor();
  assert.match(await spending.locator("+ dd").innerText(),/3[,.]58/);
  await detail.screenshot({path:join(captures,"depenses-partielles-aujourdhui.png")});

  await page.evaluate(async ()=>{
    const ha=document.querySelector("home-assistant");
    const path="eleconomy-b5-finance";
    await ha.hass.callWS({type:"lovelace/dashboards/create",url_path:path,title:"Finance synthétique",
      show_in_sidebar:false,require_admin:true});
    const card=(preset,title,extra)=>({type:"custom:eleconomy-card",style:"classic",preset,title,...extra});
    await ha.hass.callWS({type:"lovelace/config/save",url_path:path,config:{
      views:[{title:"Finance synthétique",path:"proof",cards:[
        card("history","Consommation synthétique",{unit:"kWh",period:"week"}),
        card("history","Sous-total des index",{unit:"€",period:"week",subscription:false}),
        card("devices","Valorisation partielle",{period:"week",unit:"€",graph:false}),
      ]}],
    }});
  });
  await page.goto(`${url}/eleconomy-b5-finance/proof`,{waitUntil:"domcontentloaded"});
  for (const [title,file] of [
    [/Consommation synthétique/,"05-decembre-index-et-ecart"],
    [/Sous-total des index/,"05-decembre-cout-justifiable"],
  ]) {
    const card=page.locator("eleconomy-card").filter({hasText:title});
    const bar=card.locator("[data-label='2026-12-05']");
    await bar.click();
    const tip = await card.locator(".detail").innerText();
    if(file.endsWith("cout-justifiable")) {
      assert.match(tip,/4[,.]79/);
      assert.match(tip,/Partiel|Partial/);
      assert.match(tip,/Abonnement|Subscription/);
    } else assert.match(tip,/25[,.]612|25[,.]61/);
    assert.match(tip,/Intervalles statistiques\s*:\s*100\s*%\s*·\s*non vérifiés/);
    assert.match(tip,/Couverture mesurée\s*:\s*0\s*%/);
    await card.screenshot({path:join(captures,`${file}.png`)});
  }
  const estimated=page.locator("eleconomy-card").filter({hasText:"Consommation synthétique"});
  await estimated.locator("[data-label='2026-12-04']").click();
  const powerTip=await estimated.locator(".detail").innerText();
  assert.match(powerTip,/Couverture des relevés de puissance\s*:\s*8[,.]3/);
  assert.doesNotMatch(powerTip,/Couverture mesurée/);
  await estimated.screenshot({path:join(captures,"energie-estimee-releves-puissance.png")});
  const device=page.locator("eleconomy-card").filter({hasText:"Valorisation partielle"});
  await device.getByText(/Coût partiel|Partial cost/).first().waitFor();
  assert.match(await device.locator(".device").first().innerText(),/22[,.]35/);
  await device.screenshot({path:join(captures,"equipement-cout-partiel.png")});
} finally {
  await browser.close();
}
