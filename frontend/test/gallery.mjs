// Executed inside the disposable Core witness. No fixture responses or generated artwork.
import assert from "node:assert/strict";
import {mkdir,writeFile} from "node:fs/promises";
import {join} from "node:path";

export async function gallery(page,url,dir) {
  await mkdir(dir,{recursive:true});
  const panel=page.locator("eleconomy-panel");
  const nav=async tab=>{
    await panel.locator(`nav a[href="/eleconomy/${tab}"]`).click();
    await panel.locator(`nav a[aria-current=page][href="/eleconomy/${tab}"]`).waitFor();
    await panel.locator(({resume:".slot.year .amount",historique:"eleconomy-bars .stack",contrat:".simulator",
      equipements:".device",fiabilite:".origin-grid button",configuration:"eleconomy-options .settings"})[tab]).first().waitFor();
    await panel.evaluate(el=>el.scrollTop=0);
  };
  const results=[];
  const shot=async(name,reset=true)=>{
    if(reset)await panel.evaluate(el=>el.scrollTop=0);
    await page.evaluate(()=>new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve))));
    const report=await panel.evaluate(el=>{
      const root=el.shadowRoot,box=e=>e.getBoundingClientRect();
      const delta=[...root.querySelectorAll(".variation")].map(e=>{
        const a=box(e),b=box(e.previousElementSibling);
        return Math.abs(a.top+a.height/2-b.top-b.height/2);
      });
      const grid=[...root.querySelectorAll(".tiles .slot")].map(e=>[e.className,...["x","y","width","height"].map(k=>box(e)[k])]);
      return {overflow:el.scrollWidth-el.clientWidth,delta,grid};
    });
    results.push({name,...page.viewportSize(),...report});
    await page.screenshot({path:join(dir,name+".png"),animations:"disabled"});
    await writeFile(join(dir,"layout.json"),JSON.stringify(results,null,2));
    assert.ok(report.overflow<2,name+" horizontal overflow "+report.overflow);
    assert.ok(report.delta.every(v=>v<1),name+" uncentred indicator");
  };
  await page.goto(`${url}/eleconomy/configuration`);
  const settings=panel.locator("eleconomy-options");
  await settings.locator(".settings").waitFor();
  for(const [device,width,height] of [["pc",1920,1080],["mobile",390,844],["pc1366",1366,768],
    ["portrait",768,1024],["paysage",1024,768],["etroit",320,844]]){
    await page.setViewportSize({width,height});
    for(const theme of ["dark","light"]){
      await nav("configuration");
      await settings.locator("label").filter({hasText:"Thème"}).locator("select").selectOption(theme);
      for(const tab of ["configuration","resume","historique","equipements","contrat","fiabilite"]){
        await nav(tab);
        if(tab==="resume"){
          await panel.locator(".slot.history .stack").first().waitFor();
          await panel.locator(".slot.devices .device").first().waitFor();
        }
        if(tab==="historique")await panel.locator(".comparison-result").waitFor();
        await shot(`${device}-${theme}-${tab}`);
      }
    }
  }
  await page.setViewportSize({width:1366,height:900});
  await nav("configuration");
  await settings.getByRole("button",{name:"Compteur électrique"}).click();
  await settings.locator("dialog").waitFor();
  await shot("config-capteurs");
  await settings.locator("ha-form ha-entity-picker").first().waitFor();
  await settings.getByRole("button",{name:"Annuler"}).click();
  await settings.getByRole("button",{name:"Échéancier et cycle"}).click();
  await settings.locator("dialog ha-form").first().waitFor();
  await settings.getByText("Ma période de consommation facturée",{exact:true}).waitFor();
  await settings.locator("dialog ha-selector-text input").first().waitFor();
  assert.equal(await settings.locator("dialog ha-selector-text input").first().inputValue(),"66.50");
  await shot("config-echeancier");
  await settings.getByRole("button",{name:"Annuler"}).click();
  const dashboard=()=>page.evaluate(()=>document.querySelector("home-assistant").hass.callWS({type:"eleconomy/ui",view:"dashboard"}));
  const previous=await dashboard();
  for(const amount of ["112","110"]){
    await settings.getByRole("button",{name:"Budget personnel"}).click();
    const budget=settings.locator("dialog ha-selector-text input").first();
    await budget.fill(amount);
    await budget.blur();
    await settings.getByRole("button",{name:"Valider"}).click();
    await settings.getByText("Réglages enregistrés.",{exact:true}).waitFor();
    const saved=await dashboard();
    assert.equal(Number(saved.budget.goal),Number(amount));
    assert.deepEqual(saved.plan.payments,previous.plan.payments);
    assert.deepEqual(saved.cycle,previous.cycle);
  }
  await settings.getByRole("button",{name:"Disposition de l’accueil"}).click();
  const edit=panel.locator(".personalize");
  await edit.locator(".custom-list").waitFor();
  await edit.locator("[data-block=month] select").selectOption("6");
  await edit.locator("[data-block=yesterday] input").uncheck();
  await edit.locator("[data-block=year] button").first().click();
  await shot("edition-accueil");
  await edit.locator("summary").click();
  await page.reload();
  await panel.locator(".slot.month .amount").waitFor();
  assert.equal(await panel.locator(".slot.yesterday").count(),0);
  await shot("formats-accueil");
  await edit.locator("summary").click();
  await edit.getByText("Restaurer la disposition").click();
  await edit.locator("summary").click();
  await panel.locator(".slot.yesterday .open-card").click({position:{x:16,y:24}});
  await panel.locator("eleconomy-bars .column").nth(47).waitFor();
  await shot("jour-dense");
  await page.goBack();
  await panel.locator(".slot.month .open-card").click({position:{x:16,y:24}});
  await panel.locator("eleconomy-bars .reference").waitFor();
  await panel.locator("eleconomy-bars .column").nth(1).hover();
  await shot("historique-euros");
  await panel.getByRole("button",{name:"kWh",exact:true}).click();
  await shot("historique-kwh");
  await panel.getByLabel("Comparer",{exact:true}).uncheck();
  assert.equal(await panel.locator("eleconomy-bars .reference").count(),0);
  await shot("sans-comparaison");
  await panel.getByLabel("Comparer",{exact:true}).check();
  await nav("equipements");
  await panel.locator(".periods select").selectOption("day");
  await panel.getByRole("button",{name:"Période précédente",exact:true}).click();
  await panel.locator(".device").first().waitFor();
  await shot("equipements-part");
  await panel.locator("label").filter({hasText:"Regrouper par"}).locator("select").selectOption("room");
  await panel.locator(".device button").first().click();
  await panel.locator(".device-sheet .amount").waitFor();
  await shot("fiche-groupe");
  await panel.getByRole("button",{name:"Fermer",exact:true}).click();
  await panel.locator("label").filter({hasText:"Regrouper par"}).locator("select").selectOption("device");
  await panel.locator(".periods select").selectOption("month");
  await panel.locator(".device").nth(24).waitFor();
  await panel.locator("label").filter({hasText:"Présentation"}).locator("select").selectOption("cards");
  await shot("equipements-cartes");
  await panel.locator(".device-name").first().click();
  await panel.locator(".device-sheet .amount").waitFor();
  await shot("fiche-equipement");
  await nav("contrat");
  const sim=panel.locator(".simulator");
  await sim.locator("input[name=count]").fill("11");
  const marker=await sim.locator(".slider i").boundingBox();
  await sim.locator("input[type=range]").fill("96");
  await sim.getByText(/1\s*056,00/).waitFor();
  assert.equal((await sim.locator(".slider i").boundingBox()).x,marker.x);
  await sim.scrollIntoViewIfNeeded();
  await shot("simulateur-annuel",false);
  await sim.getByRole("button",{name:"Utiliser le conseil"}).click();
  await sim.getByText("Régularisation annuelle estimée").waitFor();
  assert.equal(Number(await sim.locator("input[name=trial]").inputValue()),Number(previous.annual.recommended));
  await sim.getByRole("button",{name:"Revenir au montant actuel"}).click();
  assert.equal(Number(await sim.locator("input[name=trial]").inputValue()),Number(previous.annual.current));
  assert.deepEqual((await dashboard()).plan.payments,previous.plan.payments);
  await nav("fiabilite");
  await panel.locator(".origin-grid button").first().click();
  await panel.locator(".origin-grid + p + h3").waitFor();
  await shot("provenance-jour");
}
