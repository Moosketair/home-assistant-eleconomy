// Chromium witness driven by the disposable Core test; no credentials on disk.
import assert from "node:assert/strict";
import { mkdir } from "node:fs/promises";
import { join } from "node:path";
import { createInterface } from "node:readline";
import { chromium } from "playwright-core";

const reader=createInterface({input:process.stdin});
const { value }=await reader[Symbol.asyncIterator]().next();
reader.close();
const {url,tokens,captures}=JSON.parse(value);
await mkdir(captures,{recursive:true});
const browser=await chromium.launch({executablePath:process.env.CHROMIUM || undefined,args:["--no-sandbox"]});
try {
  const connect=async()=>{
    const context=await browser.newContext({locale:"fr-FR",viewport:{width:1200,height:950},bypassCSP:true});
    await context.addInitScript(credentials=>localStorage.setItem("hassTokens",JSON.stringify(credentials)),tokens);
    const page=await context.newPage();
    await page.goto(`${url}/eleconomy/resume`,{waitUntil:"domcontentloaded"});
    await page.locator("eleconomy-panel .amount").filter({hasText:/144/}).first().waitFor({timeout:14_000});
    await page.evaluate(()=>{
      if (document.hidden) throw new Error("The live witness must be visible");
    });
    return page;
  };
  const [page,second]=await Promise.all([connect(),connect()]);
  console.log("READY");
  await Promise.all([page,second].map(p=>p.locator("eleconomy-panel .amount").filter({hasText:/765/}).first()
    .waitFor({timeout:5000})));
  console.log("UPDATED");
  await page.screenshot({path:join(captures,"resume-actualisation.png")});
  await second.close();
  await page.locator("eleconomy-panel a[href='/eleconomy/fiabilite']").first().click();
  const maintenance=page.locator("eleconomy-maintenance");
  await maintenance.getByText(/Dernière consolidation|Last consolidation/).waitFor();
  await page.locator("eleconomy-panel").screenshot({path:join(captures,"fiabilite-maintenance.png")});
  for (const [label,file] of [
    [/Effacer et repartir|Erase and start/,"confirmation-effacement"],
    [/Effacer puis reconstruire|Erase then recover/,"confirmation-reconstruction"],
    [/Réinitialiser complètement|Fully reset/,"confirmation-reinitialisation"],
  ]) {
    const section=maintenance.getByText(/Effacement et réinitialisation|Erase and reset/);
    const open=await section.evaluate(el=>el.parentElement.open);
    if(!open)await section.click();
    await maintenance.getByRole("button",{name:label}).click();
    await maintenance.locator(".warning").screenshot({path:join(captures,`${file}.png`)});
    await maintenance.locator(".warning").getByRole("button",{name:/^Annuler$|^Cancel$/}).click();
  }

  const styles=["classic","premium","minimal","technical"];
  await page.evaluate(async styleNames=>{
    const ha=document.querySelector("home-assistant");
    await ha.hass.callWS({type:"lovelace/dashboards/create",url_path:"eleconomy-b5-proof",
      title:"Lovelace synthétique",show_in_sidebar:false,require_admin:true});
    await ha.hass.callWS({type:"lovelace/config/save",url_path:"eleconomy-b5-proof",config:{
      views:[{type:"sections",path:"proof",title:"Styles synthétiques",max_columns:2,
        sections: [0,1].map(n=>({type:"grid",cards:styleNames.slice(n*2,n*2+2).map(style=>({
          type:"custom:eleconomy-card",style,title:style,preset:"consumption",blocks:["power","today"],
          graph:false,grid_options:{columns:12,rows:4},
        }))}))}],
    }});
  },styles);
  await page.goto(`${url}/eleconomy-b5-proof/proof`,{waitUntil:"domcontentloaded"});
  await page.locator("eleconomy-card ha-card").first().waitFor();
  const dimensions=await page.locator("eleconomy-card ha-card").evaluateAll(cards=>cards.map(card=>{
    const {width,height}=card.getBoundingClientRect();
    return {style:card.querySelector("h2")?.textContent?.trim(),width,height,
      overflow:card.scrollWidth-card.clientWidth};
  }));
  assert.equal(dimensions.length,4);
  assert.equal(new Set(dimensions.map(x=>`${x.width}/${x.height}`)).size,1,JSON.stringify(dimensions));
  assert(dimensions.every(x=>x.overflow<=1),JSON.stringify(dimensions));
  console.log(JSON.stringify({dimensions}));
  await page.screenshot({path:join(captures,"dimensions-lovelace-quatre-styles.png")});

  // The actual published Tracearr editor is loaded only in this isolated
  // browser, never from Eleconomy's shipped bundle or from the running site.
  const reference=process.env.ELECONOMY_TRACEARR_EDITOR;
  if(reference)await page.addScriptTag({path:reference});
  const mount=async (tag,width)=>{
    await page.evaluate(({tag,width})=>{
      document.querySelector("#editor-proof")?.remove();
      const box=document.createElement("section");
      box.id="editor-proof";
      Object.assign(box.style,{position:"fixed",top:"12px",left:"12px",width:`${width}px`,maxHeight:"calc(100vh - 24px)",
        overflow:"auto",zIndex:"9999",background:"var(--card-background-color,#fff)",color:"var(--primary-text-color,#20262c)"});
      const editor=document.createElement(tag);
      editor.hass=document.querySelector("home-assistant").hass;
      editor.setConfig(tag.startsWith("tracearr")?{accent_color_mode:"custom",accent_custom_color:"#1AA895"}:
        {preset:"history",blocks:["history","power","today"],palette:{power:"#1AA895"},foreign_fixture:"preserve"});
      box.append(editor);
      document.body.append(box);
    },{tag,width});
    const editor=page.locator(`#editor-proof ${tag}`);
    await editor.locator("nav").waitFor();
    assert.equal(await editor.evaluate(el=>el.getBoundingClientRect().width),width);
    return editor;
  };
  for (const [mode,width] of [["bureau",430],["mobile",320]]) {
    if(mode==="mobile") await page.setViewportSize({width:360,height:820});
    for (const [name,tag] of [["eleconomy","eleconomy-card-editor"],...(reference?[["tracearr","tracearr-card-editor"]]:[])]) {
      const editor=await mount(tag,width);
      await editor.locator("nav").screenshot({path:join(captures,`editeur-${name}-${mode}-accueil.png`)});
      await editor.locator("nav [data-page='appearance']").click();
      const color=editor.locator(".color-field").filter({has:page.locator(
        name==="tracearr"?"input[type=text][data-hex]":"[aria-label='Puissance — HEX'],[aria-label='Power — HEX']")}).first();
      assert.equal((await color.locator("input[type=text]").inputValue()).toUpperCase(),"#1AA895",name);
      await color.screenshot({path:join(captures,`editeur-${name}-${mode}-couleur.png`)});
      await editor.locator("h2").screenshot({path:join(captures,`editeur-${name}-${mode}-apparence.png`)});
      await editor.getByRole("button",{name:/Accueil|Home/}).click();
      const category=name==="tracearr"?"header":"content";
      await editor.locator(`nav [data-page='${category}']`).click();
      await editor.locator(name==="tracearr"?".order-row":".editor-row").first()
        .screenshot({path:join(captures,`editeur-${name}-${mode}-ordre.png`)});
    }
  }
} finally {
  await browser.close();
}
