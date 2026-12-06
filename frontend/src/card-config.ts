import { arrange, safeColor, safeIcon, tabs } from "./model.ts";
import type { Labels, Orientation, Tab, Unit } from "./model.ts";
import { minuteOptions } from "./preferences.ts";
import type { Display } from "./views.ts";
import type { IndicatorMode } from "./analysis-view.ts";

export const models = ["consumption","budget","tariff","devices","history","reliability"] as const;
export type Model = typeof models[number];
export const cardBlocks = ["power","today","month","budget","forecast","settlement","tariff","devices","history","sources","comparison","historical_delta","background"] as const;
export type CardBlock = typeof cardBlocks[number];
export const presets: Record<Model,{blocks:CardBlock[];tab:Tab;icon:string}> = {
  consumption:{blocks:["power","today"],tab:"resume",icon:"mdi:flash-outline"},
  budget:{blocks:["month","budget","forecast","settlement"],tab:"contrat",icon:"mdi:wallet-outline"},
  tariff:{blocks:["tariff"],tab:"contrat",icon:"mdi:cash-multiple"},
  devices:{blocks:["devices"],tab:"equipements",icon:"mdi:layers-triple-outline"},
  history:{blocks:["history"],tab:"historique",icon:"mdi:chart-bar"},
  reliability:{blocks:["sources","comparison"],tab:"fiabilite",icon:"mdi:shield-check-outline"},
};
export type CardPeriod = "day" | "week" | "month" | "year";
export const cardStyles = ["legacy","classic","premium","minimal","technical"] as const;
export interface CardConfig {
  preset: Model; blocks: CardBlock[]; title: string; icon: string; period: CardPeriod; period_offset: number; summary_period: number;
  devices: string[]; device_view: Display; unit: Unit; subscription: boolean; graph: boolean;
  palette: Record<string,string>; columns: "grid"|"list"; labels: Labels; orientation: Orientation;
  decimals: number | undefined; text_size: number; padding: number; gap: number; transparent: boolean;
  action: "none"|"navigate"; tab: Tab; refresh: number;
  indicators: IndicatorMode;
  style: typeof cardStyles[number];
  show_header: boolean; show_titles: boolean; show_secondary: boolean; compact: boolean;
  show_power_picker: boolean; font_size?:number; palette_theme:string[];
}
const allowed = <T>(v: unknown, values: readonly T[], fallback: T): T => values.includes(v as T) ? v as T : fallback;
const number = (v:unknown,min:number,max:number,fallback:number) =>
  typeof v === "number" && Number.isFinite(v) ? Math.min(max,Math.max(min,Math.round(v))) : fallback;
export const paletteKeys = ["base","hp","hc","blue_hp","blue_hc","white_hp","white_hc","red_hp","red_hc","subscription","energy","kwh","power"];
export function configOf(raw:Record<string,unknown>):CardConfig {
  const preset = allowed(raw.preset,models,"consumption");
  const t = presets[preset];
  const palette:Record<string,string> = {};
  for (const key of paletteKeys) {
    const color=safeColor((raw.palette as Record<string,unknown>|undefined)?.[key]);
    if (color) palette[key]=color;
  }
  return {
    preset, blocks:arrange(cardBlocks,Array.isArray(raw.blocks)?raw.blocks as CardBlock[]:t.blocks),
    title:typeof raw.title==="string"?raw.title.slice(0,100):"",icon:safeIcon(raw.icon) ?? t.icon,
    period:allowed(raw.period,["day","week","month","year"],"week"), period_offset:number(raw.period_offset,0,24,0),
    summary_period:allowed(raw.summary_period,minuteOptions,60),
    devices:Array.isArray(raw.devices)?[...new Set(raw.devices.filter((x):x is string=>typeof x==="string"&&x.length<=255))].slice(0,64):[],
    device_view:allowed(raw.device_view,["bars","list","ring"],"bars"),
    unit:allowed(raw.unit,["€","kWh"],"€"), subscription:raw.subscription!==false,graph:raw.graph!==false,palette,
    columns:allowed(raw.columns,["grid","list"],"list"),
    labels:allowed(raw.labels,["auto","always","never"],"auto"), orientation:allowed(raw.orientation,["auto","horizontal","tilted"],"auto"),
    decimals:typeof raw.decimals==="number"?number(raw.decimals,0,6,2):undefined,
    text_size:number(raw.text_size,75,150,100),padding:number(raw.padding,0,32,14),gap:number(raw.gap,0,24,10),
    transparent:raw.transparent===true,action:allowed(raw.action,["none","navigate"],"none"),tab:allowed(raw.tab,tabs,t.tab),
    refresh:allowed(raw.refresh,[0,15,30,60,120,300],30),
    indicators:allowed(raw.indicators,["arrows","amounts","neutral"],"arrows"),
    style:allowed(raw.style,cardStyles,"legacy"),
    show_header:raw.show_header!==false,show_titles:raw.show_titles!==false,
    show_secondary:raw.show_secondary!==false,compact:raw.compact===true,
    show_power_picker:raw.show_power_picker!==false,
    font_size:typeof raw.font_size==="number"?number(raw.font_size,10,28,14):undefined,
    palette_theme:paletteKeys.filter(key=>Array.isArray(raw.palette_theme)&&raw.palette_theme.includes(key)),
  };
}
