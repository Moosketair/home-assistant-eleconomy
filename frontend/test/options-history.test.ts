import test from "node:test";
import assert from "node:assert/strict";
import {historyCandidates,historyDays,historyDraft,historyPrefill,prepareHistory} from "../src/options-history.ts";
import type {Context,Source} from "../src/model.ts";

const source=(entity:string,role:string,kind="energy"):Source=>({
  role,kind,entity,name:entity,epoch:1,scope:"grid_import",status:"available",last_report:null,
});
const main=source("sensor.main","energy"), device=source("sensor.fridge","equipment:fridge");
const context={sources:[device,main,source("sensor.power","power","power")]} as Context;
const today="2026-03-30", range={start:"2026-03-28",last:"2026-03-29"};

test("the gap prefills dates and only an eligible, unambiguous main meter",()=>{
  assert.deepEqual(historyCandidates(["sensor.fridge","sensor.main","sensor.power"],context),[main,device]);
  assert.deepEqual(historyPrefill(range,[main,device],today),{
    ...historyDraft(),...range,period:"custom",target:"selected",entities:["sensor.main"],
  });
  assert.deepEqual(historyPrefill(range,[device],today),{...historyDraft(),...range,period:"custom"});
  assert.equal(historyPrefill(range,[main,source("sensor.second","energy")],today).target,"");
  assert.deepEqual(historyPrefill({...range,last:today},[main],today),historyDraft());
  assert.deepEqual(historyPrefill({...range,start:"2026-02-29"},[main],today),historyDraft());
  assert.deepEqual(historyPrefill({...range,start:"2026-03-31"},[main],today),historyDraft());
});

test("Recorder presets clamp on calendar dates, and closed days stay inclusive",()=>{
  assert.deepEqual(historyDays({...historyDraft(),period:"quarter"},"2026-05-31"),{
    first:"2026-02-28",last:"2026-05-30",
  });
  assert.deepEqual(historyDays({...historyDraft(),period:"year"},"2024-02-29"),{
    first:"2023-02-28",last:"2024-02-28",
  });
  assert.deepEqual(prepareHistory(historyPrefill(range,[main],today),[main],today)?.payload,{
    history_range:"custom",history_start:range.start,history_last_day:range.last,
    history_sources:["sensor.main"],history_identity:"unknown",
  });
});

test("no selection never means all; explicit all pins every eligible ID and the end date",()=>{
  const all={...historyDraft(),period:"all" as const};
  assert.equal(prepareHistory(all,[main,device],today),undefined);
  assert.equal(prepareHistory({...all,target:"selected"},[main,device],today),undefined);
  assert.equal(prepareHistory({...all,target:"selected",entities:["sensor.removed"]},[main],today),undefined);
  assert.equal(prepareHistory({...all,target:"all"},[],today),undefined);
  assert.deepEqual(prepareHistory({...all,target:"all"},[main,device],today)?.payload,{
    history_range:"all",history_last_day:range.last,
    history_sources:["sensor.main","sensor.fridge"],history_identity:"unknown",
  });
});

test("identity dates only apply to one individually selected source",()=>{
  const selected=historyPrefill(range,[main,device],today);
  const same={...selected,identity:"same" as const,since:range.start};
  assert.equal(prepareHistory(same,[main,device],today)?.payload.history_identity_start,range.start);
  assert.equal(prepareHistory({...same,target:"all"},[main],today),undefined);
  assert.equal(prepareHistory({...same,entities:[main.entity,device.entity]},[main,device],today),undefined);
  assert.equal(prepareHistory({...same,since:today},[main],today),undefined);
  assert.equal(prepareHistory({...same,identity:"replaced",since:range.last},[main],today),undefined);
  assert.equal(prepareHistory({...same,identity:"replaced"},[main],today)?.payload.history_identity,"replaced");
  assert.equal(prepareHistory({...same,identity:"unknown"},[main],today)?.payload.history_identity_start,undefined);
});
