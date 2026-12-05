import type { Hass } from "./model.ts";

type Status = "loading" | "ready" | "offline" | "denied" | "not_found" | "error";
export interface Result<T> { state: Status; data?: T }

// Coalesce simultaneous identical requests on the same connection/identity.
// No settled results or financial data are retained in a shared cache.
const inflight = new WeakMap<object, Map<string,Promise<unknown>>>();
function call<T>(hass: Hass, user: string, key: string, message: object): Promise<T> {
  const group = inflight.get(hass.connection) ?? new Map<string,Promise<unknown>>();
  inflight.set(hass.connection,group);
  const fingerprint=`${user}:${key}`;
  const existing=group.get(fingerprint);
  if(existing) return existing as Promise<T>;
  const promise=hass.callWS<T>(message).finally(()=>group.delete(fingerprint));
  group.set(fingerprint,promise);
  return promise;
}

/** Separate live/slow lanes. New keys or identities invalidate unfinished reads. */
export class Reads {
  private lanes = new Map<string, {key: string; result: Result<unknown>; busy?: boolean}>();
  private userKey = "";
  private connection?: object;
  private hass?: Hass;
  private readonly redraw: () => void;

  constructor(redraw: () => void) { this.redraw = redraw; }

  update(hass?: Hass) {
    this.hass = hass;
    const key = `${hass?.user?.id ?? ""}/${hass?.user?.is_admin ?? false}/${hass?.connected ?? true}`;
    if (this.userKey === key && this.connection === hass?.connection) return false;
    this.userKey = key;
    this.connection = hass?.connection;
    this.clear();
    return true;
  }
  clear() { this.lanes.clear(); this.redraw(); }
  drop(name: string) { if (this.lanes.delete(name)) this.redraw(); }
  read<T>(name: string): Result<T> {
    if (!this.hass?.user) return {state: "loading"};
    if (!this.hass.user.is_admin) return {state: "denied"};
    if (this.hass.connected === false) return {state: "offline"};
    const value = this.lanes.get(name)?.result as Result<T> | undefined;
    return value ?? {state: "loading"};
  }
  async load<T>(name: string, message: object, refresh = false): Promise<T | undefined> {
    const hass = this.hass;
    if (!hass?.user?.is_admin || hass.connected === false) return;
    const key = JSON.stringify(message);
    const old = this.lanes.get(name);
    if (old?.key === key && (old.busy || !refresh)) return old.result.data as T | undefined;
    const lane = {key, result: old?.key === key && old.result.state === "ready" ? old.result : {state: "loading"} as Result<T>, busy: true};
    this.lanes.set(name, lane);
    this.redraw();
    try {
      const data = await call<T>(hass,this.userKey,key,message);
      if (this.lanes.get(name) !== lane) return;
      lane.result = {state: "ready", data};
      return data;
    } catch (error) {
      if (this.lanes.get(name) !== lane) return;
      const code = (error as {code?: unknown})?.code;
      lane.result = {state: code === "unauthorized" ? "denied" : code === "not_found" ? "not_found" : "error"};
      if (code === "unauthorized" || code === "not_found") {
        this.lanes.clear();
        this.lanes.set(name, lane);
      }
    } finally {
      lane.busy = false;
      if (this.lanes.get(name) === lane) this.redraw();
    }
  }
}

export const ui = (view: string, props: object = {}) => ({type: "eleconomy/ui", view, ...props});

export class Polls {
  private live?: number;
  private slow?: number;
  start(livePeriod: number, slowPeriod: number, onLive: () => void, onSlow: () => void) {
    this.stop();
    const visible = (run: () => void) => () => { if (!document.hidden) run(); };
    if (livePeriod) this.live = window.setInterval(visible(onLive), livePeriod * 1000);
    if (slowPeriod) this.slow = window.setInterval(visible(onSlow), slowPeriod * 1000);
  }
  stop() { window.clearInterval(this.live); window.clearInterval(this.slow); }
}
