import { addDays, dayCount, rangeFor } from "./model.ts";
import type { Context, Hass, Live } from "./model.ts";

type Status = "loading" | "ready" | "offline" | "denied" | "not_found" | "error";
export interface Result<T> { state: Status; data?: T; staleSince?: number; expires?: number }
type Lane = {key:string; result:Result<unknown>; at:number; powerUntil?:number;
  dirty?:boolean; busy?:boolean; again?:boolean; pending?:Promise<unknown>};
type Request = {promise:Promise<unknown>; consumers:Set<()=>boolean>};
type Queue = {active:number; pending:(()=>void)[]};

const heavy = new Set(["dashboard", "live", "timeline", "equipment", "equipment_report", "device", "reliability",
  "annual_trial", "simulate", "comparison", "compare_series", "calendar", "calendar_detail", "background", "csv",
  "home_observed", "home_forecast", "provenance"]);
const queues = new WeakMap<object,Queue>();
const readers = new WeakMap<object,Set<Reads>>();
const REUSE_MS = 60_000;
const STALE_MS = 180_000;
const volatile = new Set(["instant","live","power","device","context","remote_status"]);
const neverReuse = new Set(["csv","simulate","annual_trial","rate_edit","remote_sync","remote_index","remote_contract"]);

function staleDeadline(view:string|undefined, lane:Lane) {
  if(view!=="instant") return lane.at+STALE_MS;
  const live=lane.result.data as {power?:{valid_until?:number};tariff?:{next_at?:number}}|undefined;
  return Math.min(lane.at+15_000,(live?.power?.valid_until??Infinity)/1000,(live?.tariff?.next_at??Infinity)/1000);
}

function contextAuthority(context: Context) {
  const {entry_id,today,zone,scope,mode,billing,recorder_ok,sources}=context;
  return JSON.stringify([entry_id,today,zone,scope,mode,billing,recorder_ok,sources?.map(s=>
    [s.role,s.entity,s.scope,s.epoch,s.status==="suspended"||s.status==="reconfirm",s.issue==="incompatible"])]);
}

// Coalesce simultaneous identical requests on the same connection/identity.
// No settled results or financial data are retained in a shared cache.
const inflight = new WeakMap<object, Map<string,Request>>();
function call<T>(hass: Hass, user: string, key: string, message: object, current:()=>boolean): Promise<T> {
  const group = inflight.get(hass.connection) ?? new Map<string,Request>();
  inflight.set(hass.connection,group);
  const fingerprint=`${user}:${key}`;
  const existing=group.get(fingerprint);
  if(existing) {
    existing.consumers.add(current);
    return existing.promise as Promise<T>;
  }
  const consumers=new Set([current]);
  const m=message as {type?:string;view?:string};
  const limited=m.type==="eleconomy/ui"&&heavy.has(m.view??"");
  const queue=queues.get(hass.connection)??{active:0,pending:[]};
  if(limited) queues.set(hass.connection,queue);
  const next=()=>{ while(queue.active<2&&queue.pending.length) queue.pending.shift()!(); };
  const promise=new Promise<T>((resolve,reject)=>{
    const send=()=>{
      if(![...consumers].some(use=>use())){
        reject({code:"eleconomy_changed"});
        return;
      }
      if(limited) queue.active++;
      const release=()=>{if(limited){queue.active--;next();}};
      try {
        void hass.callWS<T>(message).then(resolve,reject).finally(release);
      } catch(error) {
        reject(error);
        release();
      }
    };
    if(!limited||queue.active<2) send();
    else if(queue.pending.length<24) queue.pending.push(send);
    else reject({code:"eleconomy_busy"});
  }).finally(()=>group.delete(fingerprint));
  group.set(fingerprint,{promise,consumers});
  return promise;
}

/** Separate live/slow lanes. New keys or identities invalidate unfinished reads. */
export class Reads {
  private lanes = new Map<string,Lane>();
  private saved = new Map<string,Lane>();
  private userKey = "";
  private connection?: object;
  private socket?: object;
  private denied = false;
  private contextKey = "";
  private expiry?: ReturnType<typeof setTimeout>;
  private hass?: Hass;
  private readonly redraw: () => void;

  constructor(redraw: () => void) { this.redraw = redraw; }

  update(hass?: Hass) {
    this.hass = hass;
    const key = `${hass?.user?.id ?? ""}/${hass?.user?.is_admin ?? false}/${hass?.connected ?? true}`;
    if (this.userKey === key && this.connection === hass?.connection && this.socket === hass?.connection.socket) return false;
    const sameTransport=this.connection===hass?.connection&&this.socket===hass?.connection.socket;
    const revalidated=Boolean(this.connection&&(!sameTransport||this.userKey!==key));
    if (this.connection) readers.get(this.connection)?.delete(this);
    if (this.connection && this.connection === hass?.connection) inflight.delete(this.connection);
    this.userKey = key;
    this.connection = hass?.connection;
    this.socket = hass?.connection.socket;
    const peers=this.connection?readers.get(this.connection)??new Set<Reads>():undefined;
    this.denied=!revalidated&&[...(peers??[])].some(peer=>peer.userKey===key&&peer.socket===this.socket&&peer.denied);
    if(this.connection&&peers){peers.add(this);readers.set(this.connection,peers);}
    this.clear();
    return true;
  }
  clear() { this.contextKey=""; this.saved.clear(); this.retain([]); }
  drop(name: string) {
    if (this.lanes.delete(name)) {
      this.scheduleExpiry();
      this.redraw();
    }
  }
  retain(names: readonly string[]) {
    for (const name of this.lanes.keys()) if (!names.includes(name)) this.lanes.delete(name);
    this.scheduleExpiry();
    this.redraw();
  }
  private scheduleExpiry() {
    clearTimeout(this.expiry);
    const now=Date.now();
    let next=Infinity;
    for (const lane of this.lanes.values()) {
      for (const expiry of [lane.result.expires,lane.powerUntil]) {
        if(expiry!==undefined&&expiry>now) next=Math.min(next,expiry);
      }
    }
    if(Number.isFinite(next)) this.expiry=setTimeout(()=>{
      this.scheduleExpiry();
      this.redraw();
    },next-now);
  }
  invalidate(names: readonly string[] = [], shared = true) {
    if (shared && this.connection) inflight.delete(this.connection);
    this.saved.clear();
    this.retain(names);
  }
  invalidateDays(days: string[], today: string) {
    // Unknown dependencies (forecast training, maintenance, imports…) fail closed.
    // Detach affected lanes, including queued reads: their old promises can no
    // longer publish. Shared in-flight requests were fenced once by listen().
    const touches=(start:string,end:string)=>days.some(day=>start<=day&&day<end);
    // A close for the last known day can already belong to the next civil day.
    // Revalidate with the server, not the browser's clock or time zone.
    const checkDay=today&&days.some(day=>day>=today);
    type Reference={reference_start:string;reference_end:string};
    const filter=(lane:Lane): Lane|undefined=>{
      const {view,start,end,periods,compare}=JSON.parse(lane.key);
      if(view==="context"&&checkDay)
        return {key:lane.key,at:lane.at,dirty:true,result:lane.result};
      if(["context","instant","power","contracts","settings","assets","rate_edit"].includes(view)) return lane;
      if(["timeline","equipment","reliability"].includes(view)&&start&&end&&!touches(start,end)) return lane;
      if((view==="comparison"||view==="compare_series")&&start&&end&&!touches(start,end)){
        const ref=(lane.result.data as Reference|undefined)?.reference_start;
        if(ref&&!touches(ref,addDays(ref,dayCount({start,end})))) return lane;
      }
      if(view==="home_observed"&&today){
        const data=lane.result.data as Record<string,{row:{day?:string};comparison?:Reference}>;
        // Relative periods are resolved at request time. A newer signal can
        // overtake both the context and a response crossing midnight.
        const observedDay=data?.today?.row.day;
        if(observedDay&&observedDay!==today) return;
        if((lane.busy||!observedDay)&&days.some(day=>day>today)) return;
        const remaining={...data};
        let changed=false;
        for(const p of periods){
          const first=p==="yesterday"?addDays(today,-1):rangeFor(today,p==="today"?"day":p).start;
          if(touches(first,p==="yesterday"?today:addDays(today,1))){
            delete remaining[p];
            changed=true;
          } else if(compare!==false){
            const ref=data?.[p]?.comparison;
            if(!ref||touches(ref.reference_start,
              ref.reference_end>ref.reference_start?ref.reference_end:addDays(ref.reference_start,1))){
              if(data?.[p]) remaining[p]={row:data[p].row};
              changed=true;
            }
          }
        }
        if(!changed) return lane;
        if(periods.some((p:string)=>remaining[p]))
          return {key:lane.key,at:lane.at,dirty:true,result:{...lane.result,data:remaining}};
      }
      if(view==="equipment_report"&&start&&end&&!touches(start,end)&&lane.result.data){
        // All eligible branches and groups share the report's closed prefix.
        const report=lane.result.data as {comparisons:Record<string,Reference|null>;comparison?:Reference};
        const ref=report.comparison??Object.values(report.comparisons).find(Boolean);
        if(ref&&!touches(ref.reference_start,ref.reference_end)) return lane;
        const data={...lane.result.data,comparisons:{},comparison:null};
        return {key:lane.key,at:lane.at,dirty:true,result:{...lane.result,data}};
      }
    };
    for(const [key,lane] of this.saved) if(filter(lane)!==lane) this.saved.delete(key);
    let changed=false;
    for(const [name,lane] of this.lanes){
      const next=filter(lane);
      if(next===lane) continue;
      changed=true;
      if(next) this.lanes.set(name,next);
      else this.lanes.delete(name);
    }
    if(changed){this.scheduleExpiry();this.redraw();}
    return changed;
  }
  has(name: string) { return this.lanes.has(name); }
  get authority() { return this.contextKey; }
  needsRefresh(name: string) { return this.lanes.get(name)?.dirty; }
  read<T>(name: string): Result<T> {
    if (!this.hass?.user) return {state: "loading"};
    if (!this.hass.user.is_admin||this.denied) return {state: "denied"};
    if (this.hass.connected === false||this.socket!==this.hass.connection.socket) return {state: "offline"};
    const lane=this.lanes.get(name);
    const value = lane?.result as Result<T> | undefined;
    const now=Date.now();
    if(value?.expires!==undefined && now>=value.expires) return {state:"error"};
    if (value?.data&&lane?.powerUntil!==undefined&&now>=lane.powerUntil) {
      const live=value.data as unknown as Live;
      return {...value,data:{...live,power:null,tariff:{...live.tariff,eur_per_hour:null}} as unknown as T};
    }
    return value ?? {state: "loading"};
  }
  async load<T>(name: string, message: object, refresh = false): Promise<T | undefined> {
    const hass = this.hass;
    if (!hass?.user?.is_admin || hass.connected === false || this.denied || hass.connection.socket!==this.socket) return;
    const user=this.userKey, connection=hass.connection;
    const socket=this.socket;
    const terms=message as {type?:string;view?:string};
    const key = JSON.stringify(Object.fromEntries(Object.entries(message).sort(([a],[b])=>a.localeCompare(b))));
    const inert=terms.type!=="eleconomy/ui"||volatile.has(terms.view??"")||neverReuse.has(terms.view??"");
    const active=this.lanes.get(name);
    const cached=inert?undefined:this.saved.get(key);
    const old=active?.key===key?active:cached&&Date.now()-cached.at<REUSE_MS?cached:undefined;
    if(active!==old&&old) {
      this.lanes.set(name,old);
      this.redraw();
    }
    if (old?.key === key && (old.busy || !refresh&&!old.dirty)) {
      if (old.busy && refresh) old.again = true;
      return (old.pending??this.read(name).data) as Promise<T|undefined>|T|undefined;
    }
    // Navigation must join a pending civil-day check, even while the old
    // context remains visible. Only a published answer clears the marker.
    const lane:Lane = {key, result: old?.result.state === "ready" ? old.result : {state: "loading"},
         at:old?.at??0,powerUntil:old?.powerUntil,dirty:old?.dirty,busy: true, again: false};
    this.lanes.set(name, lane);
    const pending = async () => {
      try {
        const data = await call<T>(hass,user,key,message,()=>this.lanes.get(name)===lane&&connection.socket===socket);
        if (this.lanes.get(name) !== lane||connection.socket!==socket) return;
        if (terms.type==="eleconomy/ui"&&terms.view==="context"&&data) {
          const authority=contextAuthority(data as unknown as Context);
          if (this.contextKey&&authority!==this.contextKey) this.invalidate([name]);
          this.contextKey=authority;
        }
        lane.result = {state: "ready", data};
        lane.dirty=false;
        lane.at=Date.now();
        lane.powerUntil=undefined;
        if(terms.type==="eleconomy/ui"&&terms.view==="instant"){
          const end=(data as unknown as Live)?.power?.valid_until;
          if(end!=null) lane.powerUntil=end/1000;
        }
        if(!inert){
          this.saved.delete(key);
          this.saved.set(key,{key,at:lane.at,result:lane.result});
          if(this.saved.size>24) this.saved.delete(this.saved.keys().next().value!);
        }
        return data;
      } catch (error) {
        const code = (error as {code?: unknown})?.code;
        if(code==="unauthorized"&&this.userKey===user&&this.connection===connection&&connection.socket===socket){
          for(const peer of readers.get(connection)??[]){
            if(peer.userKey===user){peer.denied=true;peer.invalidate();}
          }
          return;
        }
        if (this.lanes.get(name) !== lane) return;
         const keep=terms.type==="eleconomy/ui"&&(!inert||terms.view==="instant"||terms.view==="context");
        const transient = code==="eleconomy_busy" || code==="eleconomy_storage" || code==="timeout" || code==="unknown_error";
        const expires=staleDeadline(terms.view,lane);
        this.saved.delete(key);
        lane.result = keep&&transient&&lane.result.state==="ready"&&Date.now()<expires
          ? {...lane.result,staleSince:lane.at,expires}
          : {state:code==="unauthorized"?"denied":code==="not_found"?"not_found":"error"};
        if (code==="not_found" || code==="eleconomy_changed" || code==="connection_lost") {
          this.invalidate();
          this.lanes.set(name, lane);
        }
      } finally {
        lane.busy = false;
        lane.pending = undefined;
        if (this.lanes.get(name) === lane) {
          this.scheduleExpiry();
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

export type Change = {entry_id:string; kind:"live"|"days"|"plan"|"cut"|"proof"|"import"; days?:string[]};
export const invalidates=(change:Change)=>change.kind==="cut"||change.kind==="proof"||change.kind==="plan"
  ||change.kind==="days"&&!change.days?.length;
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
      if (invalidates(event) || event.kind==="days") inflight.delete(c);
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
  private dispatch:Listener = change=>{
    if (invalidates(change) || change.kind==="days" || !document.hidden) this.listener(change);
  };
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
