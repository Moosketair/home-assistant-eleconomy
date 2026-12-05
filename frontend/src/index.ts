import { Bars, Curve } from "./charts.ts";
import { Panel } from "./panel.ts";
import { Card, CardEditor } from "./card.ts";
import { LoadCurve } from "./remote-view.ts";
import { euro, bolt } from "../tools/brand.mjs";

declare global {
  interface Window {
    customCards?: {type:string;name:string;description:string;preview:boolean}[];
    customIcons?: Record<string,{getIcon:(name:string)=>Promise<{path:string;viewBox?:string}>;
      getIconList?:()=>Promise<{name:string;keywords?:string[]}[]>}>;
  }
}
window.customIcons ??= {};
window.customIcons.eleconomy ??= {
  getIcon: async name => ({path: name === "brand" ? `${euro} ${bolt}` : "", viewBox:"0 0 24 24"}),
  getIconList: async () => [{name:"brand",keywords:["electricity","euro"]}],
};

for (const [name, element] of [
  ["eleconomy-bars",Bars],["eleconomy-curve",Curve],["eleconomy-load-curve",LoadCurve],["eleconomy-panel",Panel],
  ["eleconomy-card-editor",CardEditor],["eleconomy-card",Card],
] as [string,CustomElementConstructor][]) {
  if (!customElements.get(name)) customElements.define(name,element);
}
window.customCards ??= [];
if (!window.customCards.some(card=>card.type==="eleconomy-card"))
  window.customCards.push({type:"eleconomy-card",name:"Eleconomy",
    description:"Consommation, dépenses et fiabilité · Electricity and budget",preview:true});
