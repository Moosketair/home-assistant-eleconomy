import assert from "node:assert/strict";
import { mkdir } from "node:fs/promises";
import { resolve } from "node:path";
import { chromium } from "playwright-core";

let input="";
for await (const chunk of process.stdin) input+=chunk;
const {url,token,day}=JSON.parse(input);
const target=resolve(process.env.ELECONOMY_CAPTURE_DIR);
await mkdir(target,{recursive:true});
const browser=await chromium.launch({executablePath:process.env.CHROMIUM || "/usr/bin/chromium",
  args:["--no-sandbox","--disable-dev-shm-usage","--disable-background-networking","--disable-gpu"]});
try {
  const context=await browser.newContext({viewport:{width:1280,height:940},locale:"fr-FR",serviceWorkers:"block"});
  await context.route("**/*",route=>new URL(route.request().url()).origin===url?route.continue():route.abort());
  const page=await context.newPage();
  page.setDefaultTimeout(7500);
  await page.addInitScript(({token,url})=>{
    if(location.origin!==url)return;
    localStorage.setItem("hassTokens",JSON.stringify(token));
    localStorage.setItem("selectedLanguage","fr");
  },{token,url});
  await page.goto(`${url}/eleconomy/fiabilite`);
  const panel=page.locator("eleconomy-panel");
  const card=panel.locator(".tile").filter({hasText:"MyElectricalData V2"}).filter({hasText:/Expérimental|Experimental/});
  await card.waitFor({timeout:7500});
  assert.match(await card.textContent(),new RegExp(new Intl.DateTimeFormat("fr",{timeZone:"UTC",dateStyle:"medium"})
    .format(new Date(`${day}T00:00:00Z`)).replaceAll(".","\\.")));
  assert.match(await card.textContent(),/Expérimental/);
  const sync=card.getByRole("button",{name:/^Synchroniser$|^Synchronize$/});
  await sync.waitFor();
  await sync.click();
  await page.screenshot({path:resolve(target,"04-passerelle-simulee.png"),animations:"disabled",timeout:10000});
} finally {
  await browser.close();
}
