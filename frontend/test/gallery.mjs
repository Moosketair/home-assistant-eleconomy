// Executed inside the disposable Core witness. No fixture responses or generated artwork.
import assert from "node:assert/strict";
import {mkdir,writeFile} from "node:fs/promises";
import {join} from "node:path";

export async function gallery(page,url,dir) {
  await mkdir(dir,{recursive:true});
  const panel=page.locator("eleconomy-panel");
  const requests=[];
  page.on("websocket",socket=>socket.on("framesent",frame=>{
    try{
      const {view,start,end,resolution}=JSON.parse(String(frame.payload));
      if(view==="equipment_report")requests.push({start,end,resolution});
    }catch{}
  }));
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
        if(tab==="configuration"){
          await settings.getByRole("button",{name:/Budget personnel.*110,00/}).waitFor();
          await settings.getByRole("button",{name:/Échéancier et cycle.*66,50/}).waitFor();
        }
        if(tab==="historique")await panel.locator(".comparison-result").waitFor();
        if(tab==="historique"||tab==="equipements"){
          const quick=panel.locator(".quick-period button:visible");
          assert.deepEqual(await quick.allTextContents(),["Jour","Semaine","Mois","Année"]);
          assert.ok(await quick.evaluateAll(els=>els.every(el=>{
            const r=el.getBoundingClientRect();
            return r.x>=0&&r.right<=innerWidth&&r.y>=0&&r.bottom<innerHeight;
          })));
        }
        await shot(`${device}-${theme}-${tab}`);
      }
    }
  }
  await page.setViewportSize({width:1366,height:900});
  await nav("configuration");
  await settings.getByRole("button",{name:/Sources tarifaires/}).click();
  await settings.getByText("Sources tarifaires facultatives",{exact:true}).waitFor();
  const tariffForm=settings.locator("dialog ha-form");
  await tariffForm.waitFor();
  const fields=await tariffForm.evaluate(el=>el.schema.map(f=>el.computeLabel(f)));
  assert.ok(fields.includes("Tarif actuellement actif")&&fields.some(s=>s.includes("Compteur d’énergie")));
  await shot("config-sources-tarifaires");
  await settings.getByRole("button",{name:"Annuler"}).click();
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
  await settings.getByRole("button",{name:"Vérifier sans envoyer"}).click();
  await settings.locator("dialog").getByText("66.50",{exact:true}).first().waitFor();
  await shot("revue-echeancier");
  await settings.getByRole("button",{name:"Annuler"}).click();
  await settings.getByRole("button",{name:/Groupes et sous-compteurs/}).click();
  const editor=settings.locator("dialog");
  await editor.locator(".page-choices [aria-pressed=true]").filter({hasText:"Groupes"}).waitFor();
  await editor.getByRole("button",{name:"Prix et abonnement"}).click();
  await editor.locator("ha-form").first().waitFor();
  const schema=await editor.locator("ha-form").first().evaluate(f=>f.schema.map(x=>x.name));
  assert.ok(schema.includes("eur_hp")&&!schema.includes("equipment_graph"));
  await shot("prix-abonnement");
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
    await settings.getByRole("button",{name:new RegExp(`Budget personnel.*${amount},00`)}).waitFor();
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
  const up=edit.locator("[data-block=history] button").first();
  for(let i=0;i<10&&await up.isEnabled();i++)await up.click();
  await edit.locator("[data-block=tariff] input").uncheck();
  await edit.locator("[data-block=history] select").selectOption("12");
  const firstThree=await panel.locator(".tiles .slot").evaluateAll(els=>els.slice(0,3).map(el=>{
    const {x,y}=el.getBoundingClientRect();return [el.classList[1],x,y];
  }));
  assert.deepEqual(firstThree.map(r=>r[0]),["history","today","power"]);
  assert.ok(firstThree[2][2]>=firstThree[1][2]);
  assert.ok(await panel.locator(".slot.history").evaluate(el=>el.clientWidth===el.parentElement.clientWidth));
  assert.equal(await edit.locator("[data-block=month] select").inputValue(),"6");
  await shot("edition-accueil");
  await edit.locator("summary").click();
  await page.reload();
  await panel.locator(".slot.month .amount").waitFor();
  assert.equal(await panel.locator(".slot.yesterday").count(),0);
  await shot("formats-accueil");
  await edit.locator("summary").click();
  await edit.getByText("Essayer l’accueil simplifié").click();
  assert.equal(await panel.locator(".slot.history").count(),0);
  await edit.getByText("Revenir à ma disposition").click();
  assert.equal(await edit.locator("[data-block=history] select").inputValue(),"12");
  assert.equal(await panel.locator(".slot.yesterday").count(),0);
  await edit.getByText("Restaurer la disposition").click();
  await edit.locator("summary").click();
  await panel.locator(".slot.yesterday .open-card").click({position:{x:16,y:24}});
  await panel.locator("eleconomy-bars .column").nth(47).waitFor();
  await shot("jour-dense");
  await page.goBack();
  await panel.locator(".slot.month .open-card").click({position:{x:16,y:24}});
  await panel.locator("eleconomy-bars .reference").waitFor();
  const change=panel.locator(".metric").first().locator(".variation");
  await change.focus();
  await change.getByRole("tooltip").waitFor();
  assert.equal(await change.count(),1);
  assert.doesNotMatch(await panel.locator(".comparison-result").innerText(),/[%↑↓→]/);
  await shot("comparaison-clavier");
  await page.keyboard.press("Escape");
  await change.getByRole("tooltip").waitFor({state:"hidden"});
  await panel.locator("eleconomy-bars .column").nth(1).hover();
  await shot("historique-euros");
  await panel.getByRole("button",{name:"kWh",exact:true}).click();
  await shot("historique-kwh");
  await panel.getByLabel("Comparer",{exact:true}).uncheck();
  assert.equal(await panel.locator("eleconomy-bars .reference").count(),0);
  await shot("sans-comparaison");
  await panel.getByLabel("Comparer",{exact:true}).check();
  for(const period of ["year","billing","week"]){
    const choice=panel.locator(`[data-period=${period}]`);
    await choice.press("Enter");
    await panel.locator(".comparison-result").waitFor();
    assert.equal(await choice.getAttribute("aria-pressed"),"true");
    assert.equal(await panel.locator(".periods [aria-pressed=true]").count(),1);
  }
  await panel.getByRole("button",{name:"Période précédente",exact:true}).click();
  await panel.locator("label").filter({hasText:/^Référence/}).locator("select").selectOption("custom");
  const start=panel.getByLabel("Début de référence");
  const chosen=new Date(Date.parse(await start.getAttribute("max"))-14*86400000).toISOString().slice(0,10);
  await start.fill(chosen);
  await start.blur();
  await panel.locator(".comparison-result").waitFor();
  const dates=await panel.locator(".date-nav b").innerText();
  await panel.locator("[data-period=week]").click();
  assert.equal(await panel.locator(".date-nav b").innerText(),dates);
  assert.equal(await start.inputValue(),chosen);
  await shot("semaine-reference-conservee");
  await nav("equipements");
  await panel.locator(".filters summary").click();
  const availability=panel.locator(".filters select").first();
  await availability.selectOption("missing");
  await panel.locator(".filters summary").click();
  assert.match(await panel.locator(".filters summary").innerText(),/Valeur inconnue/);
  await panel.locator(".filters summary").click();
  await availability.selectOption("all");
  await panel.locator(".filters summary").click();
  await panel.locator(".device-tools select").first().selectOption("list");
  await panel.locator(".device-list.list .device").nth(24).waitFor();
  await panel.locator(".device-tools select").first().selectOption("bars");
  await panel.locator(".periods [data-period=day]").click();
  await panel.getByRole("button",{name:"Période précédente",exact:true}).click();
  await panel.locator(".device").first().waitFor();
  const past=await panel.locator(".date-nav b").innerText();
  await panel.locator("[data-period=day]").press("Enter");
  assert.equal(await panel.locator(".date-nav b").innerText(),past);
  await shot("equipements-part");
  await panel.locator("label").filter({hasText:"Regrouper par"}).locator("select").selectOption("room");
  await panel.locator(".device button").first().click();
  await panel.locator(".device-sheet .amount").waitFor();
  await shot("fiche-groupe");
  await panel.getByRole("button",{name:"Fermer",exact:true}).click();
  await panel.locator("label").filter({hasText:"Regrouper par"}).locator("select").selectOption("device");
  await panel.locator(".periods [data-period=month]").click();
  await panel.locator(".device").nth(24).waitFor();
  await panel.locator("label").filter({hasText:"Présentation"}).locator("select").selectOption("cards");
  await shot("equipements-cartes");
  await panel.locator(".device-name").first().click();
  await panel.locator(".device-sheet .amount").waitFor();
  await shot("fiche-equipement");
  const presentation=panel.locator("label").filter({hasText:"Présentation"}).locator("select");
  await presentation.selectOption("ring");
  const last=panel.locator(".device-sheet eleconomy-bars .column").last();
  await panel.locator(".device-sheet .amount").waitFor();
  const today=(await page.evaluate(()=>document.querySelector("home-assistant").hass.callWS({type:"eleconomy/ui",view:"context"}))).today;
  const prior=new Date(Date.parse(today)-86400000).toISOString().slice(0,10);
  await panel.locator(`.device-sheet eleconomy-bars .column[data-label="${prior}"]:last-of-type`).waitFor();
  assert.equal(await last.getAttribute("data-label"),prior);
  await last.click();
  await panel.locator(".device-sheet").getByRole("button",{name:"Explorer"}).click();
  await panel.locator(`.device-sheet eleconomy-bars .column[data-label^="${prior}T"]`).first().waitFor();
  assert.deepEqual(requests.at(-1),{start:prior,end:today,resolution:"half"});
  const labels=panel.locator(".device-sheet eleconomy-bars .value");
  await labels.first().waitFor();
  assert.ok((await labels.allTextContents()).some(v=>/0,0[1-9]/.test(v)));
  await shot("anneau-jour-explore");
  await nav("contrat");
  const sim=panel.locator(".simulator");
  await sim.locator("summary").click();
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
  for(const count of [1,24]){
    const reference=await page.evaluate(({count,monthly})=>document.querySelector("home-assistant").hass.callWS({
      type:"eleconomy/ui",view:"annual_trial",monthly,count}),{count,monthly:previous.annual.current});
    await sim.locator("input[name=count]").fill(String(count));
    await sim.getByRole("button",{name:"Utiliser le conseil"}).click();
    await sim.getByText("Régularisation annuelle estimée").waitFor();
    for(const input of ["input[name=trial]","input[type=range]"]){
      assert.equal(Number(await sim.locator(input).inputValue()),Number(reference.recommended));
      assert.ok(await sim.locator(input).evaluate(el=>el.checkValidity()));
    }
    const applied=await page.evaluate(({count,monthly})=>document.querySelector("home-assistant").hass.callWS({
      type:"eleconomy/ui",view:"annual_trial",monthly,count}),{count,monthly:reference.recommended});
    const formatted=n=>Number(n).toLocaleString("fr-FR",{minimumFractionDigits:2}).replace(/\s/g,"");
    const due=await sim.locator("dd").last().innerText();
    if(Number(applied.settlement)===0)assert.match(due,/Équilibre/);
    else assert.ok(due.replace(/\s/g,"").includes(formatted(Math.abs(Number(applied.settlement)))));
    assert.ok((await panel.locator(".quartet .amount").last().innerText()).replace(/\s/g,"").includes(formatted(applied.recommended)));
    assert.equal((await sim.locator(".slider i").boundingBox()).x,marker.x);
    await shot(`conseil-${count}`,false);
  }
  const after=await dashboard();
  assert.deepEqual(after.plan,previous.plan);
  assert.deepEqual(after.cycle,previous.cycle);
  await nav("fiabilite");
  await panel.getByRole("button",{name:"Comparer les sources",exact:true}).click();
  assert.ok(await panel.locator(".source-check").evaluate(el=>el.matches(":focus")));
  assert.equal(await panel.locator(".origin-key [data-kind]").count(),6);
  await panel.locator(".origin-grid button").first().click();
  await panel.locator(".origin-grid + p + h3").waitFor();
  await shot("provenance-jour");
}
