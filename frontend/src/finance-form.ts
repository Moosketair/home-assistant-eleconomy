import {html, nothing} from "lit";
import {civilDate, tr, validCivilDay} from "./model.ts";

type Values=Record<string,unknown>;
type Field={name:string;schema?:Field[]};

// Partition HA's schema, never the submitted object. A future HA field stays
// accessible, and a field removed by a selector is removed only on that page.
export function financePages<T extends Field>(schema:T[],l:string){
  const t=(fr:string,en:string)=>tr(l,fr,en);
  const groups=[
    [t("Contrat et dates","Contract and dates"),["supplier","offer","effective","contract_end","remove_contract_end","correct_contract"]],
    [t("Prix et abonnement","Rates and subscription"),schema.map(f=>f.name).filter(k=>/^(eur_|price_)|_subscription$/.test(k))],
    [t("Horaires et couleurs","Times and colors"),["hc","seasons","colors","season_transition","load_hours","clear_hours"]],
    [t("Groupes et sous-compteurs","Groups and submeters"),["equipment_graph","confirm_graph"]],
    [t("Autres réglages","Other settings"),[]],
    [t("Confirmation","Confirmation"),["allow_unknown","confirm_ttc","save_sources_only"]],
  ] as const;
  const used=new Set<string>(groups.flatMap(([,keys])=>[...keys]));
  return groups.map(([title,keys])=>({title,fields:schema.filter(f=>keys.length?
    (keys as readonly string[]).includes(f.name):!used.has(f.name))})).filter(g=>g.fields.length);
}

export function replacePage(values:Values,fields:Field[],update:Values) {
  const next={...values};
  for(const {name} of fields){
    if(Object.hasOwn(update,name))next[name]=update[name];
    else delete next[name];
  }
  return next;
}

const dateFields = new Set(["effective","contract_end","billing_start","billing_last_day","first","balance_date","date"]);

export function invalidFinanceDate(schema:Field[],values:Values) {
  const find=(value:unknown,key:string,legacyPlan=false):string|undefined=>{
    if(value==null||value==="")return;
    if(dateFields.has(key)||legacyPlan&&(key==="start"||key==="end")){
      // The server also accepts time and UTC offsets for tariff revisions.
      // It remains responsible for ambiguous times and chronology.
      const day=typeof value==="string" ?
        key==="effective"||key==="contract_end"?value.split("T",1)[0]:value : "";
      return validCivilDay(day)?undefined:key;
    }
    if(Array.isArray(value)){
      for(const row of value){
        const invalid=find(row,key,legacyPlan);
        if(invalid)return invalid;
      }
    }else if(typeof value==="object"){
      for(const [name,item] of Object.entries(value)){
        const invalid=find(item,name,legacyPlan||key==="payment_plan");
        if(invalid)return invalid;
      }
    }
  };
  for(const {name} of schema){
    const invalid=find(values[name],name);
    if(invalid)return {pageField:name,field:invalid};
  }
}

export function financeReview(schema:Field[],labels:Record<string,string>,values:Values,l:string){
  const t=(fr:string,en:string)=>tr(l,fr,en);
  const display=(value:unknown,key:string):unknown=>{
    if(typeof value==="boolean")return value?t("Oui","Yes"):t("Non","No");
    if(/^(effective|contract_end|billing_start|billing_last_day|first|balance_date|date)$/.test(key)&&
      typeof value==="string"&&/^\d{4}-\d\d-\d\d$/.test(value))return civilDate(value,l);
    if(Array.isArray(value))return value.length?html`<ol>${value.map(v=>html`<li>${display(v,key)}</li>`)}</ol>`:t("Liste vide","Empty list");
    if(value&&typeof value==="object"){
      const nested:Record<string,string>={
        first:t("Premier prélèvement","First payment"),day:t("Jour","Day"),count:t("Nombre","Count"),
        amount:t("Montant","Amount"),balance_date:t("Régularisation","Settlement"),date:"Date",
        status:t("État","Status"),keep:t("Maintenu","Kept"),start:t("Début","Start"),end:t("Fin","End"),
        hours:t("Plages","Hours"),color:t("Couleur","Color"),room:t("Pièce","Room"),
        category:t("Catégorie","Category"),parent:t("Parent","Parent"),entity:t("Appareil","Device"),
        devices:t("Appareils","Devices"),disjoint:t("Sources disjointes","Disjoint sources"),
        include:t("Inclure","Include"),monthly:t("Mensualité","Instalment"),payments:t("Versements","Payments"),
        schedule:t("Échéancier","Schedule"),cycle_mode:t("Période","Period"),next_count:t("Prochain cycle","Next cycle"),
      };
      return html`<dl>${Object.entries(value).map(([k,v])=>html`<dt>${labels[k]??nested[k]??k}</dt><dd>${display(v,k)}</dd>`)}</dl>`;
    }
    const terms:Record<string,string>={
      paid:t("Déclaré payé","Declared paid"),planned:t("Programmé","Planned"),skipped:t("Annulé","Cancelled"),
      refused:t("Refusé","Rejected"),deferred:t("Reporté","Deferred"),automatic:t("Automatique","Automatic"),
      manual:t("Manuel","Manual"),none:t("Aucun","None"),
    };
    return value==null||value===""?"—":["status","cycle_mode"].includes(key)&&Object.hasOwn(terms,String(value))?terms[String(value)]:String(value);
  };
  return html`<h3>${t("Vérifiez avant d’enregistrer","Review before saving")}</h3>
    ${schema.map(f=>values[f.name]==null?nothing:html`<div><strong>${labels[f.name]??f.name}</strong> · ${display(values[f.name],f.name)}</div>`)}`;
}
