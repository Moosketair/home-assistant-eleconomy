import assert from "node:assert/strict";
import { mkdir } from "node:fs/promises";
import { resolve } from "node:path";
import { chromium } from "playwright-core";

let input = "";
for await (const chunk of process.stdin) input += chunk;
const { url, admin, language, captures, proof } = JSON.parse(input);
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
const flowResponse = (path) => p.waitForResponse(r => r.request().method() === "POST" && new URL(r.url()).pathname.includes(path));
const cancelFlow = async response => {
  const cancelled = await c.request.delete(response.url(), {
    headers: {Authorization: `Bearer ${admin.access_token}`},
  });
  assert.ok(cancelled.ok());
};
const checkGatewayLinks = async named => {
  for (const [label, href] of [
    ["MyElectricalData V2", "https://www.v2.myelectricaldata.fr/"],
    ["Conso API", "https://conso.boris.sh/"],
  ]) {
    const link = dialog.locator(`a[href="${href}"]`);
    await link.waitFor();
    if (named) assert.equal(await link.textContent(), label);
  }
};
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
const startSetup = async () => {
  await p.goto(`${url}/config/integrations/dashboard`);
  const integrations = p.locator("ha-config-integrations-dashboard");
  await integrations.getByRole("button", {name: /Ajouter une intégration|Add integration/i}).last().click();
  const add = p.locator("dialog-add-integration");
  await add.locator("ha-input-search input").fill("Eleconomy");
  await add.getByText("Eleconomy", {exact: true}).last().click();
  await show(fr ? "Mode de collecte" : "Collection mode");
};
try {
  if (proof) {
    const panel = p.locator("eleconomy-panel");
    const contract = proof === "payments";
    if(proof==="repair-form"){
      await p.goto(`${url}/config/integrations/integration/eleconomy`);
      await p.locator("ha-config-integration-page").getByRole("button",{name:"Configurer",exact:true}).first().click();
      await dialog.getByText("Récupération historique Home Assistant",{exact:true}).click();
      await show("Importer ou réparer l’historique Home Assistant");
      await dialog.getByText("Que savez-vous des appareils sélectionnés ?").first().waitFor();
      await capture("r1-continuite-formulaire");
    }else if(proof==="replacement-fence"){
      await p.goto(`${url}/eleconomy/fiabilite`);
      await panel.getByText("Bilan par source").click();
      await panel.getByText("Détail des lectures et des écritures",{exact:true}).first().click();
      await panel.getByText(/Remplacement déclaré/).first().waitFor();
      await capture("r1-remplacement-borne");
    }else if(proof.startsWith("tariff-")){
      const expected=proof==="tariff-reported"?"Rapport récent du capteur dans Home Assistant":
        "Selon les horaires saisis, sans confirmation du capteur";
      for(const tab of ["resume","contrat","fiabilite"]){
        await p.goto(`${url}/eleconomy/${tab}`);
        await panel.getByText(expected,{exact:true}).waitFor();
      }
      await capture(proof);
      await p.goto(`${url}/eleconomy-r1-preuve/preuve`);
      await p.locator("eleconomy-card").getByText(expected,{exact:true}).waitFor();
      if(proof==="tariff-calendar")await capture("r1-carte-tarif-calendrier");
    }else{
      await p.goto(`${url}/eleconomy/${contract ? "contrat" : "fiabilite"}`);
      if (contract) {
      await panel.getByText("Versements, hypothèses et couverture").click();
      await panel.getByText("Prélèvements fixes programmés").waitFor();
      await panel.getByText("Échéancier", {exact:true}).click();
      await capture("beta4-onze-echeances");
    } else if (proof === "persistent") {
      await panel.getByText("État persistant, pas de rapport récent").waitFor();
      await capture("beta4-tarif-persistant");
    } else {
      await panel.getByText(/Import Home Assistant.*Terminé/).waitFor();
      if (proof === "after") {
        await panel.getByText("Bilan par source").click();
        await panel.getByText(/jours avec données retenues/).first().waitFor();
        await capture("r1-bilan-simplifie");
        await panel.getByText("Détail des lectures et des écritures",{exact:true}).first().click();
        await panel.getByText(/Continuité déclarée/).first().waitFor();
        await capture("r1-historique-repare");
        await p.goto(`${url}/eleconomy/historique`);
        const cost=panel.getByText("Coût de l’énergie",{exact:true}).locator("+ dd").first();
        await cost.filter({hasText:/\d.*€/}).waitFor();
        await capture("r1-historique-couts");
        await p.goto(`${url}/eleconomy/resume`);
        await panel.locator(".slot.history eleconomy-bars").first().waitFor();
        await p.goto(`${url}/eleconomy/equipements`);
        await panel.locator(".device").first().waitFor();
        await p.goto(`${url}/eleconomy/contrat`);
        await panel.getByText("Mon contrat d’électricité",{exact:true}).waitFor();
        await p.goto(`${url}/eleconomy-r1-preuve/preuve`);
        const history=p.locator("eleconomy-card").filter({hasText:"Historique synthétique"});
        await history.locator(".amount").filter({hasText:/\d.*kWh/}).waitFor();
      }else{
        await capture("beta3-historique-bloque");
      }
    }
    }
  } else {
  await startSetup();
  await choose(0, fr ? "Enedis (expérimental)" : "Enedis (experimental)");
  const [connection] = await Promise.all([
    flowResponse("/config_entries/flow/"),
    next(),
  ]);
  assert.equal((await connection.json()).step_id, "connection");
  await checkGatewayLinks(true);
  const passwordFields = dialog.locator("ha-selector-text");
  await typeField(passwordFields.nth(0), "invalid");
  await typeField(passwordFields.nth(1), "fixture-rejected");
  const [rejected] = await Promise.all([flowResponse("/config_entries/flow/"), next()]);
  const rejectedForm = await rejected.json();
  assert.equal(rejectedForm.step_id, "connection");
  assert.equal(rejectedForm.errors.base, "invalid_remote");
  await dialog.getByText(fr ? /Aucun secret saisi n’est réaffiché/ : /Entered credentials are not shown again/).waitFor();
  await checkGatewayLinks(true);
  const maskedInputs = passwordFields.locator('input[type="password"]');
  assert.equal(await maskedInputs.count(), 2);
  for (const input of await maskedInputs.all()) {
    assert.equal(await input.inputValue(), "");
  }
  await cancelFlow(connection);
  await startSetup();
  await next();

  await show(fr ? "Sources de mesure · Compteur général" : "Measurement sources · Main meter");
  await entity(0, "sensor.beta2_main");
  await dialog.locator("ha-selector-boolean ha-switch").first().click();
  await dialog.getByText(fr ? /Je confirme que ces capteurs mesurent/ : /I confirm these sensors measure/).waitFor();
  if (fr) await capture("01-confirmation-sources");
  await next();

  await show(fr ? "Sources de mesure · Équipements (facultatif)" : "Measurement sources · Equipment (optional)");
  assert.equal(await dialog.locator("ha-form ha-selector-select").count(), fr ? 1 : 0);
  if (fr) {
    await capture("02-equipements");
    await dialog.getByText(/Sélectionner tous les équipements compatibles/).waitFor();
    await dialog.locator("ha-selector-boolean ha-switch").nth(1).click();
  }
  await next();
  await show(fr ? "Tarifs et contrat · Type de tarif" : "Rates and contract · Tariff type");
  await choose(0, fr ? "Heures pleines / heures creuses" : "Single rate — Base");
  await next();
  if (fr) {
    await show("Sources tarifaires facultatives");
    await entity(0, "sensor.beta2_tariff");
    await entity(1, "sensor.beta2_peak");
    await choose(0, "Capteur et horaires manuels");
    await next();
    await show("Associer les états aux tarifs");
    const text = dialog.locator("ha-form ha-selector-text input");
    await text.nth(0).fill("CUSTOM-PEAK");
    await text.nth(1).fill(" CUSTOM-OFF' [link](https://example.invalid)");
    await capture("03-correspondances");
    await next();
    await show("Calendrier des heures creuses");
    await choose(0, "Je ne connais pas mes plages — continuer sans horaires manuels");
    await next();
    await show("Tarifs et abonnement");
    await next();
    await show("Informations complémentaires");
    await next();
    await show("Récupérer l’historique Home Assistant");
    await next();
    await show("Récapitulatif");
    await dialog.getByText("Méthode : Capteur", {exact:true}).waitFor();
    await choose(0, "Calendrier heures creuses");
    await next();
    await show("Calendrier des heures creuses");
    await next();
    await show("Plages quotidiennes");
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
    await submitHours("22:00", "06:00", "04-selecteurs-horaires");
    await dialog.locator("ha-selector-boolean ha-switch").first().click();
    await next();
    await dialog.getByText(/Durée nominale par période : 8 h 00/).waitFor();
    await capture("04b-duree-huit-heures");
    await add.click();
    await submitHours("13:00", "14:00");
    await list.getByRole("button", {name: /Modifier/}).last().click();
    await submitHours("13:00", "15:00");
    await add.click();
    await submitHours("16:00", "17:00");
    await list.getByRole("button", {name: /Supprimer/}).last().click();
    assert.equal(await list.locator(".item").count(), 2);
    await list.scrollIntoViewIfNeeded();
    await capture("05-plusieurs-plages");
    await next();
    await dialog.getByText(/Une durée diffère de 8 h/).waitFor();
    await capture("05b-duree-inhabituelle");
    await dialog.locator("ha-selector-boolean ha-switch").last().click();
    await list.getByRole("button", {name: /Modifier/}).last().click();
    await submitHours("13:00", "17:00");
    await next();
    await dialog.getByText(/Durée nominale par période : 12 h 00/).waitFor();
    await dialog.getByText(/Une durée diffère de 8 h/).waitFor();
    await list.getByRole("button", {name: /Modifier/}).last().click();
    await submitHours("13:00", "15:00");
    await next();
    await dialog.getByText(/Durée nominale par période : 10 h 00/).waitFor();
    await dialog.locator("ha-selector-boolean ha-switch").last().click();
    await next();
  }
  await show(fr ? "Tarifs et abonnement" : "Rates and subscription");
  await dialog.locator("ha-selector-date ha-date-input").first().click();
  const calendar = p.locator("ha-dialog-date-picker");
  await calendar.getByRole("button", {name: /Aujourd.hui|Today/i}).click();
  await calendar.locator('ha-button[slot="primaryAction"]').click();
  await calendar.waitFor({state: "detached"});
  const fields = dialog.locator("ha-selector-text");
  await typeField(fields.nth(1), fr ? "0.2400" : "0,2400");
  if (!fr) await choose(0, "Annual");
  const supplier = "Fixture **supplier** [link](https://example.invalid) https://example.invalid";
  for (const [i, val] of (fr ? [supplier, "0,2400", "0,16", "20,50", "90"] :
    [supplier, "0.2400", "246"]).entries()) {
    await typeField(fields.nth(i), val);
  }
  await dialog.locator("ha-selector-boolean ha-switch").first().click();
  await capture(fr ? "06-montants-virgule" : "06-abonnement-annuel");
  await next();
  await show(fr ? "Informations complémentaires" : "Additional information");
  if (fr) await typeField(dialog.locator("ha-selector-text").first(), "75,50");
  await next();
  await show(fr ? "Récupérer l’historique Home Assistant" : "Recover Home Assistant history");
  if (fr) {
    await dialog.getByText(/Dernière statistique détectée.*Synthetic main meter/).waitFor();
    await choose(0, "Les trois derniers mois");
    await capture("07-recuperation-historique");
  }
  const [review] = await Promise.all([
    p.waitForResponse(r => r.request().method() === "POST" && new URL(r.url()).pathname.includes("/config_entries/flow/")),
    next(),
  ]);
  const {description_placeholders: summary} = await review.json();
  assert.equal(summary[`energy_${language}`], "Synthetic main meter");
  await show(fr ? "Récapitulatif" : "Review setup");
  await dialog.getByText(supplier, {exact:false}).waitFor();
  assert.equal(await dialog.locator('a[href*="example.invalid"]').count(), 0);
  if (fr) {
    const alias = JSON.stringify(" CUSTOM-OFF' [link](https://example.invalid)").replace('" ', '"\\u0020');
    await dialog.getByText(`${alias} → HC`, {exact:false}).waitFor();
  }
  await capture(fr ? "08-recapitulatif-fr" : "09-recapitulatif-en-mobile");
  await dialog.getByText(fr ? "Compteur général : Synthetic main meter" : "Main meter : Synthetic main meter",
    {exact:true}).waitFor();
  await dialog.getByText(fr ? /0,2400 €\/kWh/ : /0\.2400 €\/kWh/).waitFor();
  await dialog.getByText(fr ? /20,50 €\/mois/ : /20\.50 €\/month/).waitFor();
  await dialog.getByText(fr ? /Date d’application.*\d{1,2} [a-zéû]+ \d{4}/i : /Effective date.*[a-z]+ \d{1,2}, \d{4}/i).waitFor();
  if (fr) await dialog.getByText(/22:00-06:00,13:00-15:00.*10 h 00/).waitFor();
  if (fr) await dialog.getByText(/Budget.*75,50 €\/mois/).waitFor();
  await dialog.locator("ha-form ha-selector-select").last().scrollIntoViewIfNeeded();
  await capture(fr ? "08b-recapitulatif-fr-suite" : "09b-recapitulatif-en-suite");
  const [submitted] = await Promise.all([
    p.waitForResponse(r => r.request().method() === "POST" && new URL(r.url()).pathname.includes("/config_entries/flow/")),
    next(),
  ]);
  assert.ok(submitted.ok());
  assert.equal((await submitted.json()).type, "create_entry");
  if (fr) {
    await p.goto(`${url}/eleconomy/fiabilite`);
    const panel = p.locator("eleconomy-panel");
    // Let Recorder verify only after the open panel has rendered its earlier state.
    const verifying = panel.getByRole("progressbar", {name: "Vérification des bilans et coûts"});
    await verifying.waitFor();
    assert.equal(await verifying.getAttribute("value"), "99");
    await panel.getByText(/Import Home Assistant.*En cours/).waitFor();
    // Use the already-authenticated HA connection; no credentials in a test request.
    await panel.evaluate(el => el.hass.callWS({
      type: "fire_event", event_type: "eleconomy_test_onboarding_import_visible",
    })).catch(() => { throw new Error("Could not signal Recorder verification in the test fixture"); });
    await panel.getByText(/Import Home Assistant.*Terminé/).waitFor();
    const partial = panel.getByText(/Import Home Assistant:\s*Terminé avec des données partielles/);
    await partial.waitFor();
    await capture("10-resultat-import-recorder");
    await p.reload();
    await partial.waitFor();
  }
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
  await installed.getByRole("button", {name: /^(Configurer|Configure)$/}).first().click();
  await dialog.getByText(fr ? "Compteur électrique" : "Electricity meter", {exact:true}).waitFor();
  if(fr) await capture("11-menu-options");
  const [remote] = await Promise.all([
    flowResponse("/options/flow/"),
    dialog.getByText(fr ? "Ajouter Enedis à cette installation" : "Add Enedis to this installation", {exact: true}).click(),
  ]);
  assert.equal((await remote.json()).step_id, "remote");
  await checkGatewayLinks(false);
  await cancelFlow(remote);
  await p.goto(`${url}/config/integrations/integration/eleconomy`);
   if (fr) {
     await installed.getByRole("button", {name: /^(Configurer|Configure)$/}).first().click();
     await dialog.getByText("Budget personnel", {exact: true}).click();
     await show("Budget personnel","r1-options-budget");
  } else {
    await installed.getByRole("button", {name: "Configure", exact: true}).first().click();
     await dialog.getByText("Mode and Enedis connection (full setup)", {exact: true}).click();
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
  }
} catch (error) {
  // Only test-local metadata; do not capture auth storage or signed URLs.
  console.error({ page: new URL(p.url()).pathname, name: error.name, message: error.message,
    description: await dialog.locator("ha-markdown").first().evaluate(el => el.content, {timeout: 1000}).catch(() => undefined),
    dialog: await dialog.locator("ha-dialog").count(),
    recorder: await p.locator("eleconomy-panel [role=status]").filter({hasText: /Import Home Assistant/}).allTextContents(),
  });
  throw error;
} finally {
  await browser.close();
}
