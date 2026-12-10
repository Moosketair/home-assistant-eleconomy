import { mkdir } from "node:fs/promises";
import { join } from "node:path";
import { chromium } from "playwright-core";

let input = "";
for await (const chunk of process.stdin) input += chunk;
const { url, tokens, captures, phase } = JSON.parse(input);
await mkdir(captures, { recursive: true });
const browser = await chromium.launch({ executablePath: process.env.CHROMIUM || undefined, args: ["--no-sandbox"] });
try {
  const context = await browser.newContext({ locale: "fr-FR", viewport: { width: 1300, height: 900 } });
  await context.addInitScript(credentials => localStorage.setItem("hassTokens", JSON.stringify(credentials)), tokens);
  const page = await context.newPage();
  page.setDefaultTimeout(13_000);
  const take = name => page.screenshot({path:join(captures,`${name}.png`),animations:"disabled"});
  const go = path => page.goto(`${url}/${path}`, {waitUntil:"domcontentloaded"});
  const panel = page.locator("eleconomy-panel");
  if (phase === "before") {
    await go("config/repairs");
    const issue = page.getByText(/Reconstruire l’historique Eleconomy après beta.4|Rebuild Eleconomy history after beta.4/).first();
    await issue.waitFor();
    await page.locator("#ha-launch-screen").waitFor({state:"hidden"});
    await take("01-stockage-beta4-detecte");
    await page.locator("ha-list-item-button").filter({hasText:/Reconstruire l’historique Eleconomy|Rebuild Eleconomy history/})
      .first().click();
    await page.getByText(/Recorder, les réglages Énergie|Home Assistant Recorder, its Energy/).first().waitFor();
    await take("02-information-et-confirmation");
  } else if (phase === "during") {
    await go("eleconomy/historique");
    const progress = panel.locator("section[role=status]").filter({hasText:/Reconstruction|Rebuilding history/});
    await progress.getByRole("progressbar").waitFor();
    await progress.screenshot({path:join(captures,"03-reconstruction-en-cours.png"),animations:"disabled"});
  } else {
    await go("eleconomy/historique");
    await panel.getByText(/Terminé avec des données partielles|Finished with partial data/).waitFor();
    await take("04-historique-reconstruit");
    await go("eleconomy/equipements");
    await panel.getByLabel(/Regrouper par|Group by/).selectOption("room");
    await panel.getByText(/Atelier de test/).first().waitFor();
    await take("05-equipements-et-groupes");
    await go("eleconomy/contrat");
    await panel.getByText(/Barème synthétique/).first().waitFor();
    await panel.getByText(/Présumé versé|Presumed paid/).first().scrollIntoViewIfNeeded();
    await take("06-contrat-et-paiements");
  }
} finally {
  await browser.close();
}
