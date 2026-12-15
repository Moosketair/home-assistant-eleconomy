import assert from "node:assert/strict";
import { mkdir } from "node:fs/promises";
import { resolve } from "node:path";
import { chromium } from "playwright-core";

let input="";
for await (const chunk of process.stdin) input+=chunk;
const {url,admin,case:fixture,captures}=JSON.parse(input);
const paused=fixture==="suspendue";
await mkdir(captures,{recursive:true});
const browser=await chromium.launch({executablePath:process.env.CHROMIUM || "/usr/bin/chromium",
  args:["--no-sandbox","--disable-dev-shm-usage","--disable-background-networking","--disable-gpu"]});
try {
  const c=await browser.newContext({viewport:{width:1440,height:1000},locale:"fr-FR",serviceWorkers:"block"});
  await c.route("**/*",route=>new URL(route.request().url()).origin===url?route.continue():route.abort());
  const page=await c.newPage();
  page.setDefaultTimeout(7500);
  await page.addInitScript(({url,admin})=>{
    if(location.origin!==url)return;
    localStorage.setItem("hassTokens",JSON.stringify(admin));
    localStorage.setItem("selectedLanguage","fr");
  },{url,admin});
  await page.goto(`${url}/eleconomy/contrat`);
  const panel=page.locator("eleconomy-panel");
  await panel.getByText(paused?/Estimation suspendue/:/Équilibre estimé/).first().waitFor();
  const balance=panel.getByText(/Ajustement théorique des échéances restantes/);
  assert.equal((await balance.textContent()).includes("150"),!paused);
  if(paused){
    assert.equal(await panel.locator(".section-stack>.tile").first().getByText("Équilibre estimé").count(),0);
    assert.equal(await panel.locator(".cycle").count(),0);
  }
  await panel.getByText("Versements, hypothèses et couverture").click();
  await panel.getByText("Échéancier",{exact:true}).click();
  await panel.getByText(/1[\s\u202f]650,00/).filter({visible:true}).first().waitFor();
  await page.screenshot({path:resolve(captures,`finance-${fixture}.png`)});
  if(fixture!=="avant"){
    await page.goto(`${url}/electro-recette-r1/budget`);
    const card=page.locator("eleconomy-card");
    await card.getByText(paused?/Estimation suspendue/:/0,00\s*€/).first().waitFor();
    await page.screenshot({path:resolve(captures,`carte-finance-${fixture}.png`)});
  }
} finally {
  await browser.close();
}
