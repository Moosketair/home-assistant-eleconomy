// Real WebSocket and real HA panel in two isolated Chromium windows.
import { createInterface } from "node:readline";
import { mkdir } from "node:fs/promises";
import { join } from "node:path";
import { chromium } from "playwright-core";

const reader=createInterface({input:process.stdin});
const { value }=await reader[Symbol.asyncIterator]().next();
reader.close();
const {url,tokens,captures}=JSON.parse(value);
await mkdir(captures,{recursive:true});
const browser=await chromium.launch({executablePath:process.env.CHROMIUM || undefined,args:["--no-sandbox"]});
try {
  let peer;
  let hold = false;
  let reconnected;
  const connect=async(monitor=false)=>{
    const context=await browser.newContext({locale:"fr-FR",viewport:{width:1200,height:950}});
    await context.addInitScript(credentials=>localStorage.setItem("hassTokens",JSON.stringify(credentials)),tokens);
    if(monitor) await context.routeWebSocket("**/api/websocket", socket=>{
      if(hold) {
        void socket.close({code:1012});
        return;
      }
      socket.connectToServer();
      if(peer) reconnected?.();
      peer=socket;
    });
    const page=await context.newPage();
    await page.goto(`${url}/eleconomy/resume`,{waitUntil:"domcontentloaded"});
    await page.locator("eleconomy-panel section[role=status] progress").first().waitFor({timeout:14_000});
    return page;
  };
  const [first,second]=await Promise.all([connect(),connect(true)]);
  await first.locator("eleconomy-panel").screenshot({path:join(captures,"import-en-cours.png")});
  console.log("IMPORTING");
  await Promise.all([first,second].map(p=>p.locator("eleconomy-panel section[role=status]").filter({hasText:/Terminé|Finished/})
    .waitFor({timeout:14_000})));
  await first.locator("eleconomy-panel").screenshot({path:join(captures,"import-termine.png")});
  const amount=page=>page.locator("eleconomy-panel .slot.yesterday .amount").filter({hasText:/4[,.]80/});
  await Promise.all([first,second].map(p=>amount(p).waitFor({timeout:9000})));
  // The import covers yesterday, which is outside the default week on Mondays.
  await first.locator("eleconomy-panel .slot.yesterday a.open-card").click();
  await first.locator("eleconomy-panel .history-totals .amount").filter({hasText:/4[,.]80/}).first().waitFor();
  await first.locator("eleconomy-panel").screenshot({path:join(captures,"historique.png")});
  await first.locator("eleconomy-panel a[href='/eleconomy/resume']").first().click();
  await amount(first).waitFor();
  // The second window must miss the cut notification entirely.
  hold=true;
  const replacement=new Promise(resolve=>{reconnected=resolve;});
  await peer.close({code:1012});
  console.log("AVAILABLE");
  await amount(first).waitFor({state:"detached",timeout:6000});
  hold=false;
  await Promise.race([replacement,second.waitForTimeout(10_000).then(()=>{throw new Error("No replacement WebSocket");})]);
  await second.waitForFunction(()=>document.querySelector("home-assistant")?.hass?.connected===true,{},{timeout:10_000});
  await second.locator("eleconomy-panel .slot.yesterday .amount").waitFor();
  if(await amount(second).count()) throw new Error("Old values resurfaced after reconnect");
  await first.locator("eleconomy-panel").screenshot({path:join(captures,"resume-apres-effacement.png")});
} finally {
  await browser.close();
}
