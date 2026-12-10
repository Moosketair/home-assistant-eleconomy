import type { Hass } from "./model.ts";

type Status = "loading" | "ready" | "offline" | "denied" | "not_found" | "error";
export interface Result<T> { state: Status; data?: T }
type Lane = {key:string; result:Result<unknown>; busy?:boolean; again?:boolean; pending?:Promise<unknown>};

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
  private lanes = new Map<string,Lane>();
  private userKey = "";
  private connection?: object;
  private hass?: Hass;
  private readonly redraw: () => void;

  constructor(redraw: () => void) { this.redraw = redraw; }

  update(hass?: Hass) {
    this.hass = hass;
    const key = `${hass?.user?.id ?? ""}/${hass?.user?.is_admin ?? false}/${hass?.connected ?? true}`;
    if (this.userKey === key && this.connection === hass?.connection) return false;
    if (this.connection && this.connection === hass?.connection) inflight.delete(this.connection);
    this.userKey = key;
    this.connection = hass?.connection;
    this.clear();
    return true;
  }
  clear() { this.lanes.clear(); this.redraw(); }
  drop(name: string) { if (this.lanes.delete(name)) this.redraw(); }
  has(name: string) { return this.lanes.has(name); }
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
    if (old?.key === key && (old.busy || !refresh)) {
      if (old.busy && refresh) old.again = true;
      return (old.result.state==="ready" ? old.result.data : old.pending) as Promise<T | undefined>|T|undefined;
    }
    const lane:Lane = {key, result: old?.key === key && old.result.state === "ready" ? old.result : {state: "loading"},
       busy: true, again: false};
    this.lanes.set(name, lane);
    const pending = async () => {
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
        if (this.lanes.get(name) === lane) {
          this.redraw();
          if (lane.again && lane.result.state !== "denied" && lane.result.state !== "not_found")
            void this.load(name,message,true);
        }
      }
    };
    const started = pending();
    lane.pending = started;
    this.redraw();
    return started;
  }
}

export const ui = (view: string, props: object = {}) => ({type: "eleconomy/ui", view, ...props});

export type Change = {entry_id:string; kind:"live"|"days"|"plan"|"cut"|"import"; days?:string[]};
type Listener = (change: Change)=>void;
type Subscription = {listeners:Set<Listener>; stop?:()=>void};
const signals = new WeakMap<object, Map<string,Subscription>>();

function listen(hass: Hass, user: string, listener: Listener) {
  const c = hass.connection;
  if (!c.subscribeMessage) return ()=>{};
  const list = signals.get(c) ?? new Map<string,Subscription>();
  signals.set(c,list);
  let state = list.get(user);
  if (!state) {
    const group:Subscription = {listeners:new Set()};
    list.set(user,group);
    state = group;
    void c.subscribeMessage<Change>(event=>{
      if (event.kind === "cut") inflight.delete(c);
      for (const f of group.listeners) f(event);
    }, {type:"eleconomy/subscribe"}).then(stop=>{
      if (!group.listeners.size) stop();
      else group.stop=stop;
    }).catch(()=>{ /* polling remains available with older HA/integration */ });
  }
  state.listeners.add(listener);
  return ()=>{
    state.listeners.delete(listener);
    if (state.listeners.size) return;
    list.delete(user);
    state.stop?.();
  };
}

export class Polls {
  private live?: number;
  private slow?: number;
  private render?: number;
  private onVisible = ()=>{};
  private unlisten?:()=>void;
  private key?:string;
  private connection?:object;
  private listener:Listener=()=>{};
  private dispatch:Listener = change=>{ if (change.kind === "cut" || !document.hidden) this.listener(change); };
  sync(hass?:Hass) {
    const key=hass?.user?.is_admin && hass.connected!==false ? hass.user.id : undefined;
    if (this.key===key && this.connection===hass?.connection) return;
    this.unlisten?.();
    this.key=key;
    this.connection=hass?.connection;
    this.unlisten=key && hass ? listen(hass,key,this.dispatch) : undefined;
  }
  start(livePeriod: number, slowPeriod: number, onLive: () => void, onSlow: () => void,
        listener:Listener, redraw:()=>void) {
    this.clearTimers();
    this.listener=listener;
    const visible = (run: () => void) => () => { if (!document.hidden) run(); };
    this.onVisible=visible(onSlow);
    document.addEventListener("visibilitychange",this.onVisible);
    if (livePeriod) this.live = window.setInterval(visible(onLive), livePeriod * 1000);
    if (slowPeriod) this.slow = window.setInterval(visible(onSlow), slowPeriod * 1000);
    this.render=window.setInterval(visible(redraw),15_000);
  }
  private clearTimers() {
    window.clearInterval(this.live);
    window.clearInterval(this.slow);
    window.clearInterval(this.render);
    document.removeEventListener("visibilitychange",this.onVisible);
  }
  stop() {
    this.clearTimers();
    this.sync();
  }
}
