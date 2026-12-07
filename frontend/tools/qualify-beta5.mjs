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
  let reconnected;
  let peer;
  const connect=async(monitor=false)=>{
    const context=await browser.newContext({locale:"fr-FR",viewport:{width:1200,height:950},bypassCSP:true});
    await context.addInitScript(credentials=>localStorage.setItem("hassTokens",JSON.stringify(credentials)),tokens);
    if(monitor) await context.routeWebSocket("**/api/websocket", socket=>{
      socket.connectToServer();
      if(peer) reconnected?.();
      peer=socket;
    });
    const page=await context.newPage();
    await page.goto(`${url}/eleconomy/resume`,{waitUntil:"domcontentloaded"});
    await page.locator("eleconomy-panel .amount").filter({hasText:/144/}).first().waitFor({timeout:14_000});
    await page.evaluate(()=>{
      if (document.hidden) throw new Error("The live witness must be visible");
    });
    return page;
  };
  const [page,second]=await Promise.all([connect(),connect(true)]);
  console.log("READY");
  await Promise.all([page,second].map(p=>p.locator("eleconomy-panel .amount").filter({hasText:/765/}).first()
    .waitFor({timeout:5000})));
  await Promise.all([page,second].map(p=>p.locator(".slot.power .secondary-value").filter({hasText:/0[,.]15\s*€\/h/})
    .waitFor({timeout:5000})));
  console.log("UPDATED");
  await page.screenshot({path:join(captures,"resume-actualisation.png")});
  const replaced=new Promise(resolve=>{reconnected=resolve;});
  await peer.close({code:1012});
  await replaced;
  await second.waitForFunction(()=>document.querySelector("home-assistant")?.hass?.connected===true,{},{timeout:8000});
  console.log("RECONNECTED");
  await Promise.all([page,second].map(p=>p.locator(".slot.power .amount").filter({hasText:/642/}).waitFor({timeout:8000})));
  console.log("FOLLOWED");
  await second.context().close();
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
  const layouts=[
    {key:"standard",columns:12,rows:4,viewport:1200},
    {key:"etroite",columns:3,rows:5,viewport:1200},
    {key:"large",columns:"full",rows:5,viewport:1440},
    {key:"auto",columns:6,rows:"auto",viewport:1200},
    {key:"mobile",columns:12,rows:"auto",viewport:370},
  ];
  await page.evaluate(async ({styleNames,layouts})=>{
    const ha=document.querySelector("home-assistant");
    await ha.hass.callWS({type:"lovelace/dashboards/create",url_path:"eleconomy-b5-proof",
      title:"Lovelace synthétique",show_in_sidebar:false,require_admin:true});
    await ha.hass.callWS({type:"lovelace/config/save",url_path:"eleconomy-b5-proof",config:{
      views:layouts.map(({key,columns,rows})=>({type:"sections",path:key,title:key,max_columns:2,
        sections: [0,1].map(n=>({type:"grid",cards:styleNames.slice(n*2,n*2+2).map(style=>({
          type:"custom:eleconomy-card",style,title:style,preset:"consumption",blocks:["power","today"],
          graph:false,grid_options:{columns,rows},
         }))})),
      })),
    }});
  },{styleNames:styles,layouts});
  const dimensions={};
  for(const {key,rows,viewport} of layouts){
    await page.setViewportSize({width:viewport,height:950});
    await page.goto(`${url}/eleconomy-b5-proof/${key}`,{waitUntil:"domcontentloaded"});
    const cards=page.locator("eleconomy-card");
    for(let i=0;i<4;i++){
      const card=cards.nth(i);
      await card.scrollIntoViewIfNeeded();
      try{
        await card.locator(".card-body").waitFor({timeout:6000});
        await card.locator(".amount").filter({hasText:/642/}).waitFor({timeout:6000});
        await card.locator(".amount").nth(1).waitFor({timeout:6000});
      }catch(error){
        throw new Error(`${key} ${i}: ${await card.locator("ha-card").innerText()}`,{cause:error});
      }
    }
    dimensions[key]=await cards.locator("ha-card").evaluateAll(nodes=>nodes.map(card=>{
      const {width,height}=card.getBoundingClientRect();
      const host=card.getRootNode().host;
      const grid=host.closest("hui-card") ?? host.getRootNode().host;
      const allocated=grid.getBoundingClientRect();
      return {style:card.querySelector("h2")?.textContent?.trim(),width,height,allocated:allocated.height,
        overflow:card.scrollWidth-card.clientWidth,vertical:card.scrollHeight-card.clientHeight,
        yScroll:getComputedStyle(card).overflowY};
    }));
    const measured=dimensions[key];
    assert.equal(measured.length,4);
    if(rows!=="auto"){
      assert.equal(new Set(measured.map(x=>`${x.width}/${x.height}`)).size,1,JSON.stringify(measured));
      assert(measured.every(x=>Math.abs(x.height-x.allocated)<=1),JSON.stringify(measured));
    }
    assert(measured.every(x=>x.overflow<=1 && (x.vertical<=1 || x.yScroll==="auto" && rows!=="auto")),JSON.stringify(measured));
    if(key!=="large"){
      await cards.first().scrollIntoViewIfNeeded();
      await page.screenshot({path:join(captures,`dimensions-lovelace-${key}.png`)});
    }
  }
  assert(dimensions.etroite[0].width<dimensions.standard[0].width);
  console.log(JSON.stringify({dimensions}));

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
    await page.setViewportSize(mode==="mobile"?{width:360,height:900}:{width:1200,height:950});
    for (const [name,tag] of [["eleconomy","eleconomy-card-editor"],...(reference?[["tracearr","tracearr-card-editor"]]:[])]) {
      const editor=await mount(tag,width);
      const full=scene=>page.locator("#editor-proof").screenshot({path:join(captures,`editeur-${name}-${mode}-${scene}.png`)});
      await full("accueil");
      await editor.locator("nav [data-page='appearance']").click();
      const color=editor.locator(".color-field").filter({has:page.locator(
        name==="tracearr"?"input[type=text][data-hex]":"[aria-label='Puissance — HEX'],[aria-label='Power — HEX']")}).first();
      assert.equal((await color.locator("input[type=text]").inputValue()).toUpperCase(),"#1AA895",name);
      await full("apparence");
      await color.scrollIntoViewIfNeeded();
      await full("couleur");
      if(name==="tracearr"){
        const palette=editor.locator('select[data-field="accent_color_mode"]');
        await palette.selectOption("theme");
        await color.waitFor({state:"detached"});
      }else{
        await color.getByRole("button",{name:/Réinitialiser|Reset/}).click();
        assert.equal(await color.locator("select").inputValue(),"default");
      }
      await full("palette-par-defaut");
      await editor.getByRole("button",{name:/Accueil|Home/}).click();
      const category=name==="tracearr"?"header":"content";
      await editor.locator(`nav [data-page='${category}']`).click();
      await editor.locator(name==="tracearr"?".order-row":".editor-row").first().scrollIntoViewIfNeeded();
      await full("ordre");
    }
  }
} finally {
  await browser.close();
}
