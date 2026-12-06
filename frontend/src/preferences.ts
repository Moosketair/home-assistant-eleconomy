import { arrange, periods, safeColor, safeIcon, validRange } from "./model.ts";
import type { Labels, Orientation, Period, Range, Unit } from "./model.ts";
import type { Appearance, Display, Group, Rank } from "./views.ts";
import type { IndicatorMode } from "./analysis-view.ts";

export const blocks = ["power","today","month","tariff","history","devices","monthForecast","yearForecast","budget","settlement","yesterday","year","sources","background"] as const;
export type Block = typeof blocks[number];
export const minuteOptions = [15,30,60,180,360,1440];
export interface Preferences {
  period: Period; unit: Unit; fixed: boolean; labels: Labels; orientation: Orientation;
  power: number; devices: Display; group: Group; rank: Rank; summary: Block[];
  appearance: Record<string, Appearance>; custom?: Range;
  equipmentPeriod: "day" | "week" | "month"; reliabilityPeriod: "week" | "month";
  indicators: IndicatorMode;
}
const defaults: Preferences = {period:"week", unit:"€", fixed:true, labels:"auto", orientation:"auto", power:60,
  devices:"bars", group:"device", rank:"auto", summary:[...blocks], appearance:{},
  equipmentPeriod:"month", reliabilityPeriod:"week", indicators:"arrows"};
function oneOf<T>(value: unknown, values: readonly T[], fallback: T): T {
  return values.includes(value as T) ? value as T : fallback;
}
export function sanitizePrefs(value: unknown): Preferences {
  const p = value && typeof value === "object" ? value as Partial<Preferences> : {};
  const appearance: Record<string,Appearance> = {};
  for (const [id,v] of Object.entries(p.appearance ?? {}).slice(0,128)) {
    if (/^equipment:[a-f0-9]{24}$/.test(id) && v && typeof v === "object") appearance[id] = {
      name: typeof v.name === "string" ? v.name.slice(0,80) : undefined, icon:safeIcon(v.icon),
      color:safeColor(v.color), hidden:v.hidden === true,
    };
  }
  return {
    period: oneOf(p.period,periods,defaults.period), unit: oneOf(p.unit,["€","kWh"],defaults.unit),
    fixed: typeof p.fixed === "boolean" ? p.fixed : defaults.fixed,
    labels: oneOf(p.labels,["auto","always","never"],defaults.labels),
    orientation: oneOf(p.orientation,["auto","horizontal","tilted"],defaults.orientation),
    power: oneOf(p.power,minuteOptions,defaults.power),
    devices: oneOf(p.devices,["bars","list","ring"],defaults.devices),
    equipmentPeriod: oneOf(p.equipmentPeriod,["day","week","month"],defaults.equipmentPeriod),
    reliabilityPeriod: oneOf(p.reliabilityPeriod,["week","month"],defaults.reliabilityPeriod),
    group: oneOf(p.group,["device","room","category"],defaults.group),
    rank: oneOf(p.rank,["auto","cost","energy","name"],defaults.rank),
    indicators: oneOf(p.indicators,["amounts","arrows","neutral"],defaults.indicators),
    summary: arrange(blocks,Array.isArray(p.summary) ? p.summary : undefined), appearance,
    custom: p.custom && validRange(p.custom) ? {start:p.custom.start,end:p.custom.end} : undefined,
  };
}
const key = (id: string) => `eleconomy.display.v1.${id}`;
export function readPrefs(id: string): Preferences {
  try { return sanitizePrefs(JSON.parse(localStorage.getItem(key(id)) ?? "null")); }
  catch { return sanitizePrefs(null); }
}
export function writePrefs(id: string, value: Preferences) {
  try { localStorage.setItem(key(id),JSON.stringify(sanitizePrefs(value))); }
  catch { /* Display still works with in-memory preferences. */ }
}
