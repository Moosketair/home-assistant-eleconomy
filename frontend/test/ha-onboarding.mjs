import assert from "node:assert/strict";
import { mkdir } from "node:fs/promises";
import { resolve } from "node:path";
import { chromium } from "playwright-core";

let input = "";
for await (const chunk of process.stdin) input += chunk;
const { url, admin, language, captures } = JSON.parse(input);
const fr = language === "fr";
const scheme = fr ? "light" : "dark";
await mkdir(captures, { recursive: true });
const browser = await chromium.launch({
  executablePath: process.env.CHROMIUM || "/usr/bin/chromium",
  args: ["--no-sandbox", "--disable-dev-shm-usage", "--disable-background-networking", "--disable-gpu"],
});
const c = await browser.newContext({
  viewport: fr ? {width: 1440, height: 1000} : {width: 390, height: 844},
  colorScheme: scheme, locale: fr ? "fr-FR" : "en-US", hasTouch: !fr,
  reducedMotion: "reduce", serviceWorkers: "block",
});
await c.route("**/*", route => new URL(route.request().url()).origin === url ? route.continue() : route.abort());
const p = await c.newPage();
p.setDefaultTimeout(7500);
await p.addInitScript(({ url, admin, language }) => {
  if (location.origin !== url) return;
  localStorage.setItem("hassTokens", JSON.stringify(admin));
  localStorage.setItem("selectedLanguage", language);
}, { url, admin, language });
const dialog = p.locator("dialog-data-entry-flow");
const next = () => dialog.locator('ha-button[slot="primaryAction"]').click();
const capture = file => p.screenshot({path: resolve(captures, `${file}.png`), animations: "disabled"});
const show = async (label, file) => {
  const header = dialog.locator('[slot="headerTitle"]');
  await header.getByText(label, { exact: false }).waitFor();
  await dialog.locator("ha-form").first().waitFor();
  if (file) await capture(file);
};
const typeField = async (field, val) => {
  const input = field.locator("input");
  await input.click();
  await input.fill("");
  await input.pressSequentially(val);
  assert.equal(await input.inputValue(), val);
  await input.press("Tab");
  assert.equal(await field.evaluate(async element => { await element.updateComplete; return element.value; }), val);
};
const choose = async (index, label) => {
  const widget = dialog.locator("ha-form ha-selector-select").nth(index);
  await widget.locator("ha-select").click();
  await widget.getByText(label, {exact: true}).last().click();
};
const entity = async (index, id) => {
  const field = dialog.locator("ha-entity-picker").nth(index);
  await field.locator("ha-picker-field").click();
  const chooser = field.locator("ha-picker-combo-box");
  await chooser.locator("ha-input-search input").fill(id);
  await chooser.locator("ha-list-item-option").first().click();
};
try {
  await p.goto(`${url}/config/integrations/dashboard`);
  const integrations = p.locator("ha-config-integrations-dashboard");
  await integrations.getByRole("button", {name: /Ajouter une intégration|Add integration/i}).last().click();
  const add = p.locator("dialog-add-integration");
  await add.locator("ha-input-search input").fill("Eleconomy");
  await add.getByText("Eleconomy", {exact: true}).last().click();
  await show(fr ? "Mode de collecte" : "Collection mode");
  await next();

  await show(fr ? "Consommation générale" : "Main consumption");
  await entity(0, "sensor.beta2_main");
  await dialog.locator("ha-selector-boolean ha-switch").first().click();
  await dialog.getByText(fr ? /Je confirme que ces capteurs mesurent/ : /I confirm these sensors measure/).waitFor();
  if (fr) await capture("01-confirmation-sources");
  await next();

  await show(fr ? "Équipements (facultatif)" : "Equipment (optional)");
  assert.equal(await dialog.locator("ha-form ha-selector-select").count(), fr ? 1 : 0);
  if (fr) await dialog.locator("ha-selector-boolean ha-switch").first().click();
  await next();
  await show(fr ? "Contrat électrique" : "Electricity contract");
  if (fr) await choose(0, "Heures pleines / heures creuses");
  await next();
  if (fr) {
    await show("Sources tarifaires facultatives");
    await entity(0, "sensor.beta2_tariff");
    await next();
    await show("Associer les états aux tarifs");
    const text = dialog.locator("ha-form textarea");
    await text.nth(0).fill("CUSTOM-PEAK");
    await text.nth(1).fill("CUSTOM-OFF");
    await next();
  }
  await show(fr ? "Tarifs et abonnement" : "Rates and subscription");
  await dialog.locator("ha-selector-date ha-date-input").click();
  const calendar = p.locator("ha-dialog-date-picker");
  await calendar.getByRole("button", {name: /Aujourd.hui|Today/i}).click();
  await calendar.locator('ha-button[slot="primaryAction"]').click();
  await calendar.waitFor({state: "detached"});
  const fields = dialog.locator("ha-selector-text");
  await typeField(fields.nth(1), fr ? "0.2400" : "0,2400");
  for (const [i, val] of (fr ? ["Fournisseur test", "0,2400", "0,16", "20,50"] :
    ["Synthetic supplier", "0.2400", "20.50"]).entries()) {
    await typeField(fields.nth(i), val);
  }
  await dialog.locator("ha-selector-boolean ha-switch").first().click();
  if (fr) {
    await capture("02-montants-virgule");
    const list = dialog.locator("ha-selector-object").first();
    const edit = p.locator("dialog-form");
    const add = list.getByRole("button", {name: /Ajouter/});
    async function setTime(widget, hours, mins) {
      for (const [part, digits] of [["hour", hours], ["min", mins], ["sec", "00"]]) {
        const field = widget.locator(`#${part} input`);
        await field.fill(String(Number(digits)));
        await field.press("Tab");
      }
    }
    async function submitHours(start, end, file) {
      const time = edit.locator("ha-selector-time");
      await setTime(time.nth(0), ...start.split(":"));
      await setTime(time.nth(1), ...end.split(":"));
      if (file) await capture(file);
      await edit.locator('ha-button[slot="primaryAction"]').click();
      await edit.waitFor({state: "hidden"});
    }
    await add.click();
    await submitHours("22:00", "06:00", "03-selecteurs-horaires");
    await add.click();
    await submitHours("13:00", "14:00");
    await list.getByRole("button", {name: /Modifier/}).last().click();
    await submitHours("13:00", "15:00");
    await add.click();
    await submitHours("16:00", "17:00");
    await list.getByRole("button", {name: /Supprimer/}).last().click();
    assert.equal(await list.locator(".item").count(), 2);
    await list.scrollIntoViewIfNeeded();
    await capture("04-plusieurs-plages");
  }
  await next();
  await show(fr ? "Informations complémentaires" : "Additional information");
  if (fr) await typeField(dialog.locator("ha-selector-text").first(), "75,50");
  const [review] = await Promise.all([
    p.waitForResponse(r => r.request().method() === "POST" && new URL(r.url()).pathname.includes("/config_entries/flow/")),
    next(),
  ]);
  const {description_placeholders: summary} = await review.json();
  assert.equal(summary[`energy_${language}`], "Synthetic main meter");
  await show(fr ? "Récapitulatif" : "Review setup");
  await capture(fr ? "05-recapitulatif-fr" : "06-recapitulatif-en-mobile");
  await dialog.getByText(/Synthetic main meter/).waitFor();
  await dialog.getByText(fr ? /0,2400 €\/kWh/ : /0\.2400 €\/kWh/).waitFor();
  await dialog.getByText(fr ? /20,50 €\/mois/ : /20\.50 €\/month/).waitFor();
  await dialog.getByText(fr ? /Date d’application.*\d{1,2} [a-zéû]+ \d{4}/i : /Effective date.*[a-z]+ \d{1,2}, \d{4}/i).waitFor();
  if (fr) await dialog.getByText(/22 h 00 – 06 h 00 ; 13 h 00 – 15 h 00/).waitFor();
  if (fr) await dialog.getByText(/Budget.*75,50 €\/mois/).waitFor();
  const [submitted] = await Promise.all([
    p.waitForResponse(r => r.request().method() === "POST" && new URL(r.url()).pathname.includes("/config_entries/flow/")),
    next(),
  ]);
  assert.ok(submitted.ok());
  assert.equal((await submitted.json()).type, "create_entry");
  await p.goto(`${url}/config/integrations/integration/eleconomy`);
  const installed = p.locator("ha-config-integration-page");
  assert.equal(await installed.getByText(/Échec de la configuration|Failed to set up/).count(), 0);
  await installed.locator('img[alt="Eleconomy"]').first().waitFor();
  await p.waitForFunction(dark => {
    function find(root, selector) {
      return root.querySelector(selector) ||
        [...root.querySelectorAll("*")].map(el => el.shadowRoot && find(el.shadowRoot, selector)).find(Boolean);
    }
    const image = find(document, "ha-config-integration-page")?.shadowRoot?.querySelector('img[alt="Eleconomy"]');
    const expected = dark ? "dark_icon@2x.png" : "icon@2x.png";
    return image?.naturalWidth === (dark ? 512 : 256) &&
      decodeURIComponent(new URL(image.src).pathname).endsWith(`/api/brands/integration/eleconomy/${expected}`);
  }, !fr);
  if (fr) {
    await installed.getByRole("button", {name: /^(Configurer|Configure)$/}).first().click();
    await dialog.getByText("Réglages avancés", {exact: true}).click();
    await show("Collecte : paramètres avancés");
  } else {
    await installed.getByRole("button", {name: "Configure", exact: true}).first().click();
    await dialog.getByText("Mode and electrical sources", {exact: true}).click();
    await show("Collection mode");
    await next();
    await show("Reconfigure data mode and sources");
    await dialog.getByText(/I confirm these sensors measure/).waitFor();
    await dialog.locator("ha-selector-boolean ha-switch").last().click();
    await next();
    await show("Optional tariff sources");
    await next();
    await show("Advanced collection settings");
    const [saved] = await Promise.all([
      p.waitForResponse(r => r.request().method() === "POST" && new URL(r.url()).pathname.includes("/options/flow/")),
      next(),
    ]);
    assert.equal((await saved.json()).type, "create_entry");
  }
} catch (error) {
  // Only test-local metadata; do not capture auth storage or signed URLs.
  console.error({ page: new URL(p.url()).pathname, name: error.name, message: error.message,
    description: await dialog.locator("ha-markdown").first().evaluate(el => el.content, {timeout: 1000}).catch(() => undefined),
    dialog: await dialog.locator("ha-dialog").count() });
  throw error;
} finally {
  await browser.close();
}
