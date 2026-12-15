import test from "node:test";
import assert from "node:assert/strict";
import {financePages,financeReview,invalidFinanceDate,replacePage} from "../src/finance-form.ts";

test("A tariff edit preserves unrelated HA selections and only clears fields in the current group",()=>{
  const values={supplier:"A",equipment_graph:{devices:[{entity:"sensor.lamp"}]},price_hp:"sensor.high",
    eur_hc:"0,13",seasons:[{day:"2026-03-01"}],unknown_option:"preserved",confirm_ttc:false};
  const schema=Object.keys(values).map(name=>({name}));
  const pages=financePages(schema,"fr");
  assert.deepEqual(pages.flatMap(p=>p.fields.map(f=>f.name)).sort(),Object.keys(values).sort());
  const prices=pages.find(p=>p.fields.some(f=>f.name==="eur_hc"))!;
  const updated=replacePage(values,prices.fields,{eur_hc:"0,15",supplier:"B"});
  const {price_hp,...others}=values;
  assert.deepEqual(updated,{...others,eur_hc:"0,15"});
  assert.equal(values.price_hp,price_hp);
});

test("Financial review rejects impossible days without rejecting timestamp or seasonal formats",()=>{
  const schema=["effective","contract_end","seasons","payment_exceptions"].map(name=>({name}));
  const values={effective:"2026-13-01",contract_end:"2028-02-29",seasons:[{start:"03-01"}],
    payment_exceptions:{payments:[{date:"2026-02-29"}]}};
  assert.deepEqual(invalidFinanceDate(schema,values),{pageField:"effective",field:"effective"});
  assert.doesNotThrow(()=>JSON.stringify(financeReview(schema,{},values,"fr")));
  const corrected={...values,effective:"2026-10-25T02:30:00+02:00"};
  assert.deepEqual(invalidFinanceDate(schema,corrected),{pageField:"payment_exceptions",field:"date"});
  assert.equal(invalidFinanceDate(schema,{...corrected,payment_exceptions:{payments:[{date:"2026-02-28"}]}}),undefined);
});
