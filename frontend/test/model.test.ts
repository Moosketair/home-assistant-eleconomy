import assert from "node:assert/strict";
import { test } from "node:test";
import { Polls, Reads, ui } from "../src/client.ts";
import { configOf, models, presets } from "../src/card-config.ts";
import { barLabel, labelPlan, monotoneSegments, niceMax, powerPick, powerRuns } from "../src/charts.ts";
import { chartStamp, civilDate, clock, closedRange, coverageLabel, fmt, labelOf, metricFor, metricStatus, observedRange, powerText, rangeFor, readTab, resolutionFor, validRange } from "../src/model.ts";
import type { Hass } from "../src/model.ts";
import { blocks, homeLayout, readPrefs, sanitizePrefs, writePrefs } from "../src/preferences.ts";
import { comparisonView } from "../src/analysis-view.ts";

test("calendar civil ranges, limits, and tabs",()=>{
  assert.deepEqual(rangeFor("2024-02-29","month"),{start:"2024-02-01",end:"2024-03-01"});
  assert.deepEqual(rangeFor("2026-03-29","week"),{start:"2026-03-23",end:"2026-03-30"});
  assert.deepEqual(rangeFor("2026-01-01","month",-1),{start:"2025-12-01",end:"2026-01-01"});
  const y=rangeFor("2024-07-01","year");
  assert.ok(validRange(y));
  assert.equal(observedRange(y,"2024-07-01").end,"2024-07-02");
  assert.equal(resolutionFor("custom",y),"month");
  assert.equal(resolutionFor("day",rangeFor("2026-11-03","day")),"half");
  assert.equal(validRange({start:"2026-02-29",end:"2026-03-06"}),false);
  assert.equal(readTab("/eleconomy/contrat"),"contrat");
  assert.equal(readTab("/eleconomy/foo"),"resume");
});

for(const history of [false,true])test(`partial costs do not imply savings in ${history?"history":"the card"}`,()=>{
  const view = comparisonView({
    start:"2026-11-12",end:"2026-11-13",reference_start:"2026-11-11",reference_end:"2026-11-12",
    through:null,reference_through:null,method:"closed_days",estimated:false,eur_status:"partial",
    kwh:{difference:0,percent:0,direction:"equal"},eur:{current:"1.10",reference:"3.80",difference:"-2.70",percent:"-71.05",direction:"lower"},
  },"fr","Europe/Paris","arrows",history);
  const rendered = JSON.stringify(view);
  assert.match(rendered, /Écart de dépenses/);
  assert.match(rendered, /-2,70/);
  assert.match(rendered, /Partiel/);
  assert.doesNotMatch(rendered, /71,05|↓|"good"/);
});
test("precision is presentation only, unknown differs from zero",()=>{
  assert.equal(fmt(null,"€"),"—");
  assert.equal(fmt("0","kWh"),"0\u00a0kWh");
  assert.equal(fmt("2.12","€","fr",1),"2,1\u00a0€");
  assert.equal(powerText("1200","fr"),"1,2\u00a0kW");
  assert.equal(metricFor("€",false),"energy");
  assert.equal(metricFor("€",true),"total");
  assert.equal(metricFor("kWh",true),"kwh");
  assert.equal(labelOf("white_hc","fr"),"Blanc · Heures creuses");
  assert.equal(labelOf("red_hp","en"),"Red · Peak");
});
test("power-derived consumption does not claim measurement coverage",()=>{
  assert.equal(coverageLabel({quality:"estimated_power"},"fr"),"Couverture des relevés de puissance");
  assert.equal(coverageLabel({qualities:["estimated_power","measured"]},"en"),"Combined source coverage");
  assert.equal(coverageLabel({quality:"consolidated"},"en"),"Consolidated total coverage");
  assert.equal(coverageLabel({quality:"recorder_unverified"},"en"),"Measurement coverage");
});
test("localized civil dates and both occurrences of a Paris fall-back hour",()=>{
  assert.equal(civilDate("2026-12-05","fr"),"5 déc. 2026");
  assert.equal(civilDate("2026-12-05","en-US"),"Dec 5, 2026");
  const first=Date.parse("2026-10-25T00:30:00Z")*1000;
  assert.match(clock(first,"fr","Europe/Paris",false,true),/02\s+h\s+30.*UTC\+2/);
  assert.match(clock(first+3_600_000_000,"fr","Europe/Paris",false,true),/02\s+h\s+30.*UTC\+1/);
  assert.match(clock(first,"en-US","Europe/Paris",false,true),/02:30.*AM.*GMT\+2/);
  assert.match(chartStamp("2026-10-25T02:30:00+02:00","fr"),/02\s+h\s+30.*UTC\+02:00/);
  assert.match(chartStamp("2026-10-25T02:30:00+01:00","en-GB"),/02:30.*UTC\+01:00/);
});
test("chart quality follows its metric, and annular windows use closed days",()=>{
  const row={kwh:"10",kwh_status:"complete",status:"unavailable",energy_status:"unavailable"};
  assert.equal(metricStatus(row,"kwh"),"complete");
  assert.equal(metricStatus(row,"total"),"unavailable");
  assert.equal(metricStatus({kwh:"0",coverage_us:24,day_us:24,status:"unavailable"},"kwh"),"complete");
  assert.equal(metricStatus({kwh:"0",coverage_us:1,day_us:24,status:"unavailable"},"kwh"),"partial");
  assert.deepEqual(closedRange("2026-12-01","month"),{start:"2026-11-01",end:"2026-12-01"});
  assert.deepEqual(closedRange("2026-12-02","day",-1),{start:"2026-11-30",end:"2026-12-01"});
});
test("small bar labels distinguish measured fractions, zero and absence",()=>{
  assert.equal(barLabel(.012,"kWh","fr"),"0,012\u00a0kWh");
  assert.equal(barLabel(.00012,"kWh","en"),"< 0.001\u00a0kWh");
  assert.equal(barLabel(.00012,"kWh","en",true),"0.00012\u00a0kWh");
  assert.equal(barLabel(.004,"€","fr"),"< 0,01\u00a0€");
  assert.equal(barLabel(0,"€","fr"),"0\u00a0€");
  assert.equal(barLabel(null,"€","fr"),"—");
});
test("automatic home widths fit gaps without moving a card or overriding a pinned size",()=>{
  const p=sanitizePrefs({summary:["history","power","today","month"]});
  assert.deepEqual(homeLayout(p),{spans:[12,6,3,3],stacked:false});
  p.widths.history=8;
  assert.deepEqual(homeLayout(p).spans,[8,6,3,3]);
  assert.deepEqual(homeLayout(sanitizePrefs(null)),{spans:[6,6,3,3,3,3,8,4,4],stacked:true});
});
test("density adapts labels without silently hiding Always",()=>{
  const wide=labelPlan(7,750,"auto","auto",8);
  const slim=labelPlan(48,220,"auto","auto",7);
  const fixed=labelPlan(48,220,"always","auto",7);
  assert.equal(wide.step,1);
  assert.equal(wide.tilted,false);
  assert.ok(slim.step>1&&slim.tilted);
  assert.equal(fixed.step,1);
  assert.ok(fixed.scroll>220&&fixed.tilted);
  assert.equal(niceMax(584),1000);
});
test("Recorder gaps form independent power paths",()=>{
  const rows=[
    {at:1,watts:"20",break:true},{at:2,watts:"40",break:false},{at:6,watts:"33",break:true},
    {at:8,watts:"21",break:true},{at:9,watts:"35",break:false},
  ];
  assert.deepEqual(powerRuns(rows).map(r=>r.map(p=>p.at)),[[1,2],[6],[8,9]]);
});
test("smooth path preserves raw endpoints and has monotone control points",()=>{
  const raw:[[number,number],[number,number],[number,number],[number,number],[number,number]]=[[0,8],[1,1],[9,9],[10,9],[11,0]];
  const result=monotoneSegments(raw);
  for(const [i,[x1,y1,x2,y2,x,y]] of result.entries()) {
    assert.deepEqual([x,y],raw[i+1]);
    const [xa,ya]=raw[i];
    assert.ok(xa<=x1&&x1<=x2&&x2<=x);
    assert.ok(ya<=y ? ya<=y1&&y1<=y2&&y2<=y : ya>=y1&&y1>=y2&&y2>=y);
  }
  assert.deepEqual(monotoneSegments([[0,0],[4,0],[12,0]]).map(p=>[p[1],p[3],p[5]]),[[0,0,0],[0,0,0]]);
  assert.deepEqual(monotoneSegments([[4,0]]),[]);
});
test("power inspection skips the gap between multi-point runs even inside pixel tolerance",()=>{
  const rows=[700,720,750,770,900].map((at,i)=>({at,watts:String(i),break:[0,2,4].includes(i)}));
  assert.equal(powerPick(rows,735,19.2),undefined);
  assert.equal(powerPick(rows,719,19.2)?.at,720);
  assert.equal(powerPick(rows,909,19.2)?.at,900);
});
test("one card has six presets and bounded, sanitized appearance",()=>{
  assert.equal(new Set(models.map(m=>JSON.stringify(presets[m].blocks))).size,6);
  for(const name of models) assert.deepEqual(configOf({preset:name}).blocks,presets[name].blocks);
  const v=configOf({preset:"tariff",blocks:["today","power","today","unrecognized"],refresh:-1,
    palette:{base:"red; background: url(x)",hp:"#5288DB"},icon:"https://bad",decimals:11});
  assert.deepEqual(v.blocks,["today","power"]);
  assert.deepEqual(v.palette,{hp:"#5288DB"});
  assert.equal(v.icon,presets.tariff.icon);
  assert.equal(v.decimals,6);
  assert.equal(v.refresh,30);
});
test("preference sanitization retains order and acts only on display options",()=>{
  const rec=sanitizePrefs({summary:["year","power","year"],unit:"kWh",goal:"10000",power:60,appearance:{
    bad:{name:"ignore"},"equipment:0123456789abcdef01234567":{color:"#123456",hidden:true},
  }});
  assert.deepEqual(rec.summary,["year","power"]);
  assert.equal(rec.unit,"kWh");
  assert.equal("goal" in rec,false);
  assert.equal(Object.keys(rec.appearance).length,1);
  assert.deepEqual(sanitizePrefs({}).summary,blocks);
});
test("two accounts sharing a browser have independent layouts and no saved trial",()=>{
  const descriptor=Object.getOwnPropertyDescriptor(globalThis,"localStorage");
  const entries=new Map<string,string>();
  Object.defineProperty(globalThis,"localStorage",{configurable:true,value:{
    setItem:(key:string,v:string)=>entries.set(key,v),getItem:(key:string)=>entries.get(key),
  }});
  try{
    const prefs={...sanitizePrefs(null),trial:"99",widths:{month:6,history:1},animations:false};
    writePrefs("one",prefs);
    writePrefs("two",sanitizePrefs({theme:"dark",summary:["devices"]}));
    assert.deepEqual(readPrefs("one").widths,{month:6});
    assert.equal(readPrefs("one").animations,false);
    assert.equal(readPrefs("one").theme,"auto");
    assert.deepEqual(readPrefs("two").summary,["devices"]);
    assert.equal(readPrefs("two").animations,true);
    assert.ok([...entries.values()].every(s=>!s.includes("trial")));
  }finally{
    if(descriptor)Object.defineProperty(globalThis,"localStorage",descriptor);
    else Reflect.deleteProperty(globalThis,"localStorage");
  }
});
test("drop superseded queries and invalidate results on role/connection changes",async()=>{
  const pending:((obj:unknown)=>void)[]=[];
  const hass={connection:{},user:{id:"a",is_admin:true},
    callWS:()=>new Promise(resolve=>pending.push(resolve))} as Hass;
  const client=new Reads(()=>{});
  client.update(hass);
  const a=client.load("data",ui("timeline",{period:1}));
  const b=client.load("data",ui("timeline",{period:2}));
  pending[1]({value:2}); await b;
  pending[0]({value:1}); await a;
  assert.deepEqual(client.read("data").data,{value:2});
  client.update({...hass,user:{id:"b",is_admin:false}});
  assert.deepEqual(client.read("data"),{state:"denied"});
  await client.load("data",ui("live"));
  assert.equal(pending.length,2);
});
test("simultaneous work coalesces, but settled results are not shared across instances",async()=>{
  let count=0;
  const hass={connection:{},user:{id:"admin",is_admin:true},
    callWS:async()=>({count:++count})} as Hass;
  const a=new Reads(()=>{}),b=new Reads(()=>{});
  a.update(hass);b.update(hass);
  await Promise.all([a.load("x",ui("live")),b.load("y",ui("live"))]);
  assert.equal(count,1);
  await a.load("x",ui("live"),true);
  assert.equal(count,2);
});
test("overlapping card refreshes both receive the first context",async()=>{
  const pending:((obj:unknown)=>void)[]=[];
  const client=new Reads(()=>{});
  client.update({connection:{},user:{id:"a",is_admin:true},
    callWS:()=>new Promise(resolve=>pending.push(resolve))} as Hass);
  const first=client.load("context",ui("context"));
  const second=client.load("context",ui("context"));
  assert.equal(pending.length,1);
  const context={entry_id:"fixture"};
  pending[0](context);
  assert.deepEqual(await Promise.all([first,second]),[context,context]);
});

test("a transient failure retains a dated value, never across a new period or revocation",async()=>{
  const pending:{resolve:(value:unknown)=>void;reject:(error:object)=>void}[]=[];
  const hass={connection:{socket:{}},user:{id:"a",is_admin:true},
    callWS:()=>new Promise((resolve,reject)=>pending.push({resolve,reject}))} as Hass;
  const client=new Reads(()=>{}), peer=new Reads(()=>{});
  client.update(hass);peer.update(hass);
  const first=ui("timeline",{entry_id:"test",period:1});
  const initial=client.load("data",first);
  pending[0].resolve({value:4});
  await initial;
  client.retain([]);
  await client.load("data",first);
  assert.equal(pending.length,1);
  const failure=client.load("data",first,true);
  assert.deepEqual(client.read("data").data,{value:4});
  pending[1].reject({code:"eleconomy_storage"});
  await failure;
  assert.deepEqual(client.read("data").data,{value:4});
  assert.ok(client.read("data").staleSince);
  const other=client.load("data",ui("timeline",{entry_id:"test",period:2}));
  assert.deepEqual(client.read("data"),{state:"loading"});
  const forbidden=peer.load("settings",ui("settings",{entry_id:"test"}));
  pending[3].reject({code:"unauthorized"});
  await forbidden;
  pending[2].resolve({value:8});
  await other;
  assert.deepEqual(client.read("data"),{state:"denied"});
  const reconnected={...hass,connection:{socket:{}}};
  client.update(reconnected);
  assert.deepEqual(client.read("data"),{state:"loading"});
});

test("queued projections from a departed page are skipped and instant reads bypass the queue",async()=>{
  const sent:{view:string;resolve:(value:unknown)=>void}[]=[];
  const hass={connection:{},user:{id:"a",is_admin:true},
    callWS:(params:{view:string})=>new Promise(resolve=>sent.push({view:params.view,resolve}))} as Hass;
  const client=new Reads(()=>{});
  client.update(hass);
  const first=client.load("timeline",ui("timeline"));
  const second=client.load("equipment",ui("equipment"));
  const abandoned=client.load("forecast",ui("dashboard"));
  client.drop("forecast");
  const watts=client.load("power",ui("instant"));
  assert.deepEqual(sent.map(x=>x.view),["timeline","equipment","instant"]);
  for (const work of sent) work.resolve({});
  assert.equal((await Promise.all([first,second,abandoned,watts]))[2],undefined);
  assert.equal(sent.length,3);
});

test("a new civil day or source epoch clears active and saved reads before context resolves",async()=>{
  const pending:((value:unknown)=>void)[]=[];
  const reader=new Reads(()=>{});
  reader.update({connection:{},user:{id:"a",is_admin:true},
    callWS:()=>new Promise(resolve=>pending.push(resolve))} as Hass);
  const context=ui("context"), daily=ui("home_observed",{entry_id:"fixture",periods:["today"]});
  const scope={entry_id:"fixture",today:"2026-12-13",zone:"UTC",scope:"grid_import",
    sources:[{role:"energy",entity:"sensor.synthetic",epoch:4}],billing:{}};
  const first=reader.load("context",context);
  pending[0](scope);
  await first;
  const expense=reader.load("today",daily);
  pending[1]({today:"old"});
  await expense;
  const refreshed=reader.load("context",context,true);
  const following=reader.load("context",context);
  const old=reader.load("today",daily,true);
  pending[2]({...scope,today:"2026-12-14"});
  assert.deepEqual(await refreshed,await following);
  assert.deepEqual(reader.read("today"),{state:"loading"});
  pending[3]({today:"delayed"});
  assert.equal(await old,undefined);
  const current=reader.load("today",daily);
  pending[4]({today:"current"});
  await current;
  reader.retain(["context"]);
  const changed=reader.load("context",context,true);
  pending[5]({...scope,today:"2026-12-14",sources:[{...scope.sources[0],epoch:5}]});
  await changed;
  const fresh=reader.load("today",daily);
  assert.equal(pending.length,7);
  pending[6]({today:"new source"});
  await fresh;
  reader.update();
});

test("retained instant data stops rendering at its validity deadline",async()=>{
  const original=Date.now;
  let now=Date.now();
  Date.now=()=>now;
  const reader=new Reads(()=>{});
  try {
    let available=true;
    const snapshot={power:{value:"42",valid_until:(now+2500)*1000},
      tariff:{next_at:(now+5000)*1000,eur_per_hour:"0.02",category:"hp"}};
    reader.update({connection:{},user:{id:"a",is_admin:true},callWS:async()=>{
      if(!available)throw {code:"eleconomy_storage"};
      return snapshot;
    }} as Hass);
    await reader.load("instant",ui("instant"));
    now+=2500;
    assert.deepEqual(reader.read("instant").data,
      {power:null,tariff:{...snapshot.tariff,eur_per_hour:null}});
    assert.equal(snapshot.power.value,"42");
    now-=2500;
    available=false;
    await reader.load("instant",ui("instant"),true);
    assert.equal(reader.read("instant").expires,now+2500);
    now+=2500;
    assert.deepEqual(reader.read("instant"),{state:"error"});
  } finally {
    reader.update();
    Date.now=original;
  }
});
test("editing a trial clears the in-flight answer before the debounced request",async()=>{
  const pending:((obj:unknown)=>void)[]=[];
  const client=new Reads(()=>{});
  client.update({connection:{},user:{id:"a",is_admin:true},
    callWS:()=>new Promise(resolve=>pending.push(resolve))} as Hass);
  const old=client.load("trial",ui("simulate",{monthly:"62.50"}),true);
  client.drop("trial");
  pending[0]({trial:"old"});
  await old;
  assert.equal(client.read("trial").data,undefined);
  const latest=client.load("trial",ui("simulate",{monthly:"75"}),true);
  pending[1]({trial:"latest"});
  await latest;
  assert.deepEqual(client.read("trial").data,{trial:"latest"});
});

test("the last component detaches a shared subscription even during its handshake",async()=>{
  let attached=0, detached=0;
  let acknowledge:(stop:()=>void)=>void;
  const pending=new Promise<()=>void>(resolve=>{acknowledge=resolve;});
  const hass={
    user:{id:"fixture",is_admin:true},
    connection:{subscribeMessage:()=>{attached++;return pending;}},
    callWS:async()=>{throw new Error("not used");},
  };
  const a=new Polls(), b=new Polls();
  a.sync(hass); b.sync(hass);
  assert.equal(attached,1);
  a.sync(); b.sync();
  acknowledge!(()=>{detached++;});
  await pending;
  assert.equal(detached,1);
});

test("cut rejects old reads in every mounted view and does not coalesce new work with them",async()=>{
  const pending:((obj:unknown)=>void)[]=[];
  let event:(change:{kind:string; entry_id:string})=>void=()=>{};
  const hass={connection:{subscribeMessage:async (on:typeof event)=>{event=on;return ()=>{};}},
    user:{id:"a",is_admin:true},callWS:()=>new Promise(resolve=>pending.push(resolve))} as Hass;
  const a=new Reads(()=>{}), b=new Reads(()=>{}), pa=new Polls(), pb=new Polls();
  const root=globalThis as unknown as Record<string,unknown>;
  root.document={hidden:true,addEventListener:()=>{},removeEventListener:()=>{}};
  root.window={setInterval:()=>1,clearInterval:()=>{}};
  const params=ui("dashboard",{entry_id:"synthetic"});
  try {
    for (const [view,poll] of [[a,pa],[b,pb]] as const) {
      view.update(hass);
      poll.start(0,0,()=>{},()=>{},change=>{
        assert.equal(change.kind,"cut");
        view.invalidate([],false);
        void view.load("day",params);
      },()=>{});
      poll.sync(hass);
    }
    const old=a.load("day",params);
    void b.load("day",params);
    assert.equal(pending.length,1);
    event({kind:"cut",entry_id:"synthetic"});
    assert.equal(pending.length,2);
    pending[0]({kwh:5});
    assert.equal(await old,undefined);
    assert.deepEqual([a.read("day"),b.read("day")],[{state:"loading"},{state:"loading"}]);
    pending[1]({kwh:null});
    await a.load("day",params);
    assert.deepEqual([a.read("day").data,b.read("day").data],[{kwh:null},{kwh:null}]);
  } finally {
    pa.stop(); pb.stop();
    delete root.document;
    delete root.window;
  }
});

test("a dated correction fences the old in-flight result even while the card is hidden",async()=>{
  const changes:{kind:string; entry_id:string; days?:string[]}[]=[];
  let event:(change:typeof changes[number])=>void=()=>{};
  const root=globalThis as unknown as Record<string,unknown>;
  root.document={hidden:true,addEventListener:()=>{},removeEventListener:()=>{}};
  root.window={setInterval:()=>1,clearInterval:()=>{}};
  const poll=new Polls(), reader=new Reads(()=>{});
  const pending:((value:unknown)=>void)[]=[];
  const hass={user:{id:"fixture",is_admin:true},
    connection:{subscribeMessage:async (on:typeof event)=>{event=on;return ()=>{};}},
    callWS:()=>new Promise(resolve=>pending.push(resolve))} as Hass;
  const request=ui("timeline",{entry_id:"fixture",start:"2026-12-13",end:"2026-12-14"});
  try {
    reader.update(hass);
    poll.start(0,0,()=>{},()=>{},change=>{
      changes.push(change);
      reader.invalidateDays(change.days!,"2026-12-13");
    },()=>{});
    poll.sync(hass);
    const obsolete=reader.load("day",request);
    reader.retain(["context"]);
    event({entry_id:"fixture",kind:"live"});
    event({entry_id:"fixture",kind:"days",days:["2026-12-13"]});
    assert.deepEqual(changes,[{entry_id:"fixture",kind:"days",days:["2026-12-13"]}]);
    assert.equal(pending.length,1);
    const afterReturn=reader.load("day",request);
    assert.equal(pending.length,2);
    pending[1]({total:"14"});
    assert.deepEqual(await afterReturn,{total:"14"});
    pending[0]({total:"13"});
    assert.equal(await obsolete,undefined);
    assert.deepEqual(reader.read("day").data,{total:"14"});
  } finally {
    poll.stop();
    reader.update();
    delete root.document;
    delete root.window;
  }
});

test("dated corrections separate the actual, reference, hidden days and forecast training",async()=>{
  const reader=new Reads(()=>{});
  const today="2026-12-13", yesterday="2026-12-12";
  const comparison={reference_start:yesterday,reference_end:today};
  const row={total:"1.20"};
  const calls:string[]=[];
  reader.update({user:{id:"fixture",is_admin:true},connection:{},
    callWS:async(m:{view:string})=>{
      calls.push(m.view);
      return m.view==="comparison"?comparison:{today:{row,comparison}};
    }} as Hass);
  const span={start:today,end:"2026-12-14"};
  const message=ui("timeline",span);
  await reader.load("actual",message);
  await reader.load("reference",ui("comparison",{...span,lag:"day"}));
  await reader.load("observed",ui("home_observed",{periods:["today"]}));
  await reader.load("forecast",ui("home_forecast",{forecasts:["month"]}));
  reader.invalidateDays(["2024-01-01"],today);
  assert.equal(reader.read("forecast").state,"loading");
  assert.equal(reader.read("reference").state,"ready");
  reader.invalidateDays([yesterday],today);
  assert.equal(reader.read("reference").state,"loading");
  assert.deepEqual(reader.read("observed").data,{today:{row}});
  reader.retain([]);
  await reader.load("actual",message);
  assert.equal(calls.length,4);
  reader.retain([]);
  reader.invalidateDays([today],today);
  await reader.load("actual",message);
  assert.equal(calls.length,5);
  reader.update();
});

test("an unrelated correction leaves visible comparisons intact during refresh",async()=>{
  const today="2026-12-13", span={start:today,end:"2026-12-14"};
  const comparison={reference_start:"2026-12-12",reference_end:today};
  const pending:((value:unknown)=>void)[]=[];
  const reader=new Reads(()=>{});
  reader.update({user:{id:"fixture",is_admin:true},connection:{},
    callWS:()=>new Promise(resolve=>pending.push(resolve))} as Hass);
  for(const [message,value] of [
    [ui("comparison",{...span,lag:"day"}),comparison],
    [ui("compare_series",{...span,lag:"day",resolution:"half"}),{...comparison,points:[]}],
    [ui("home_observed",{periods:["today"]}),{today:{row:{day:today},comparison}}],
  ] as const){
    const first=reader.load("ref",message);
    pending.shift()!(value);
    await first;
    const old=reader.load("ref",message,true);
    reader.invalidateDays(["2024-01-01"],today);
    assert.deepEqual(reader.read("ref").data,value);
    reader.invalidateDays([comparison.reference_start],today);
    pending.shift()!(value);
    assert.equal(await old,undefined);
    assert.notDeepEqual(reader.read("ref").data,value);
    reader.drop("ref");
  }
  reader.update();
});

test("annual equipment comparisons depend on the paired year, not every prior year",async()=>{
  const reader=new Reads(()=>{});
  const ref={reference_start:"2025-01-01",reference_end:"2025-12-13"};
  const report={comparison:ref,comparisons:{meter:ref},assets:["meter"]};
  let calls=0;
  reader.update({user:{id:"fixture",is_admin:true},connection:{},callWS:async()=>{calls++;return report;}} as Hass);
  const message=ui("equipment_report",{start:"2026-01-01",end:"2026-12-14",lag:"year"});
  await reader.load("annual",message);
  reader.invalidateDays(["2024-01-01"],"2026-12-13");
  assert.deepEqual(reader.read("annual").data,report);
  reader.retain([]);
  await reader.load("annual",message);
  assert.equal(calls,1);
  reader.invalidateDays(["2025-02-01"],"2026-12-13");
  assert.deepEqual(reader.read("annual").data,{...report,comparison:null,comparisons:{}});
  await reader.load("annual",message);
  assert.equal(calls,2);
  reader.update();
});

test("a closing signal rechecks the civil day and a newer correction fences a stale context",async()=>{
  const reader=new Reads(()=>{});
  const before="2026-12-31",after="2027-01-01";
  let today=before;
  const context=ui("context"),day=ui("home_observed",{periods:["today"],compare:false});
  reader.update({user:{id:"fixture",is_admin:true},connection:{},callWS:async(m:{view:string})=>
    m.view==="context"?{today}:{today:{row:{day:today}}}} as Hass);
  await reader.load("context",context);
  await reader.load("actual",day);
  today=after;
  reader.invalidateDays([before],before);
  await reader.load("actual",day);
  reader.invalidateDays([after],before);
  assert.equal(reader.read("actual").data,undefined);
  assert.deepEqual(await reader.load("context",context),{today:after});
  assert.deepEqual(await reader.load("actual",day),{today:{row:{day:after}}});
  reader.update();
});

test("navigation joins civil day revalidation until the new context is published",async()=>{
  const pending:((value:unknown)=>void)[]=[];
  const reader=new Reads(()=>{});
  reader.update({user:{id:"fixture",is_admin:true},connection:{},
    callWS:()=>new Promise(resolve=>pending.push(resolve))} as Hass);
  const context=ui("context"), before={today:"2026-12-13"}, after={today:"2026-12-14"};
  const first=reader.load("context",context);
  pending[0](before);
  await first;
  reader.invalidateDays([before.today],before.today);
  const closing=reader.load("context",context);
  reader.retain(["context"]);
  assert.ok(reader.needsRefresh("context"));
  const navigation=reader.load("context",context);
  assert.equal(pending.length,2);
  pending[1](after);
  assert.deepEqual(await navigation,after);
  assert.deepEqual(await closing,after);
  assert.ok(!reader.needsRefresh("context"));
  reader.update();
});
