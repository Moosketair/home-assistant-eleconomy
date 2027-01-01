var me=globalThis,fe=me.ShadowRoot&&(me.ShadyCSS===void 0||me.ShadyCSS.nativeShadow)&&"adoptedStyleSheets"in Document.prototype&&"replace"in CSSStyleSheet.prototype,ze=Symbol(),nt=new WeakMap,ie=class{constructor(e,t,s){if(this._$cssResult$=!0,s!==ze)throw Error("CSSResult is not constructable. Use `unsafeCSS` or `css` instead.");this.cssText=e,this.t=t}get styleSheet(){let e=this.o,t=this.t;if(fe&&e===void 0){let s=t!==void 0&&t.length===1;s&&(e=nt.get(t)),e===void 0&&((this.o=e=new CSSStyleSheet).replaceSync(this.cssText),s&&nt.set(t,e))}return e}toString(){return this.cssText}},at=i=>new ie(typeof i=="string"?i:i+"",void 0,ze),Le=(i,...e)=>{let t=i.length===1?i[0]:e.reduce((s,r,n)=>s+(a=>{if(a._$cssResult$===!0)return a.cssText;if(typeof a=="number")return a;throw Error("Value passed to 'css' function must be a 'css' function result: "+a+". Use 'unsafeCSS' to pass non-literal values, but take care to ensure page security.")})(r)+i[n+1],i[0]);return new ie(t,i,ze)},ot=(i,e)=>{if(fe)i.adoptedStyleSheets=e.map(t=>t instanceof CSSStyleSheet?t:t.styleSheet);else for(let t of e){let s=document.createElement("style"),r=me.litNonce;r!==void 0&&s.setAttribute("nonce",r),s.textContent=t.cssText,i.appendChild(s)}},He=fe?i=>i:i=>i instanceof CSSStyleSheet?(e=>{let t="";for(let s of e.cssRules)t+=s.cssText;return at(t)})(i):i;var{is:Xt,defineProperty:Kt,getOwnPropertyDescriptor:Qt,getOwnPropertyNames:Yt,getOwnPropertySymbols:es,getPrototypeOf:ts}=Object,ve=globalThis,lt=ve.trustedTypes,ss=lt?lt.emptyScript:"",is=ve.reactiveElementPolyfillSupport,re=(i,e)=>i,qe={toAttribute(i,e){switch(e){case Boolean:i=i?ss:null;break;case Object:case Array:i=i==null?i:JSON.stringify(i)}return i},fromAttribute(i,e){let t=i;switch(e){case Boolean:t=i!==null;break;case Number:t=i===null?null:Number(i);break;case Object:case Array:try{t=JSON.parse(i)}catch{t=null}}return t}},dt=(i,e)=>!Xt(i,e),ct={attribute:!0,type:String,converter:qe,reflect:!1,useDefault:!1,hasChanged:dt};Symbol.metadata??=Symbol("metadata"),ve.litPropertyMetadata??=new WeakMap;var z=class extends HTMLElement{static addInitializer(e){this._$Ei(),(this.l??=[]).push(e)}static get observedAttributes(){return this.finalize(),this._$Eh&&[...this._$Eh.keys()]}static createProperty(e,t=ct){if(t.state&&(t.attribute=!1),this._$Ei(),this.prototype.hasOwnProperty(e)&&((t=Object.create(t)).wrapped=!0),this.elementProperties.set(e,t),!t.noAccessor){let s=Symbol(),r=this.getPropertyDescriptor(e,s,t);r!==void 0&&Kt(this.prototype,e,r)}}static getPropertyDescriptor(e,t,s){let{get:r,set:n}=Qt(this.prototype,e)??{get(){return this[t]},set(a){this[t]=a}};return{get:r,set(a){let p=r?.call(this);n?.call(this,a),this.requestUpdate(e,p,s)},configurable:!0,enumerable:!0}}static getPropertyOptions(e){return this.elementProperties.get(e)??ct}static _$Ei(){if(this.hasOwnProperty(re("elementProperties")))return;let e=ts(this);e.finalize(),e.l!==void 0&&(this.l=[...e.l]),this.elementProperties=new Map(e.elementProperties)}static finalize(){if(this.hasOwnProperty(re("finalized")))return;if(this.finalized=!0,this._$Ei(),this.hasOwnProperty(re("properties"))){let t=this.properties,s=[...Yt(t),...es(t)];for(let r of s)this.createProperty(r,t[r])}let e=this[Symbol.metadata];if(e!==null){let t=litPropertyMetadata.get(e);if(t!==void 0)for(let[s,r]of t)this.elementProperties.set(s,r)}this._$Eh=new Map;for(let[t,s]of this.elementProperties){let r=this._$Eu(t,s);r!==void 0&&this._$Eh.set(r,t)}this.elementStyles=this.finalizeStyles(this.styles)}static finalizeStyles(e){let t=[];if(Array.isArray(e)){let s=new Set(e.flat(1/0).reverse());for(let r of s)t.unshift(He(r))}else e!==void 0&&t.push(He(e));return t}static _$Eu(e,t){let s=t.attribute;return s===!1?void 0:typeof s=="string"?s:typeof e=="string"?e.toLowerCase():void 0}constructor(){super(),this._$Ep=void 0,this.isUpdatePending=!1,this.hasUpdated=!1,this._$Em=null,this._$Ev()}_$Ev(){this._$ES=new Promise(e=>this.enableUpdating=e),this._$AL=new Map,this._$E_(),this.requestUpdate(),this.constructor.l?.forEach(e=>e(this))}addController(e){(this._$EO??=new Set).add(e),this.renderRoot!==void 0&&this.isConnected&&e.hostConnected?.()}removeController(e){this._$EO?.delete(e)}_$E_(){let e=new Map,t=this.constructor.elementProperties;for(let s of t.keys())this.hasOwnProperty(s)&&(e.set(s,this[s]),delete this[s]);e.size>0&&(this._$Ep=e)}createRenderRoot(){let e=this.shadowRoot??this.attachShadow(this.constructor.shadowRootOptions);return ot(e,this.constructor.elementStyles),e}connectedCallback(){this.renderRoot??=this.createRenderRoot(),this.enableUpdating(!0),this._$EO?.forEach(e=>e.hostConnected?.())}enableUpdating(e){}disconnectedCallback(){this._$EO?.forEach(e=>e.hostDisconnected?.())}attributeChangedCallback(e,t,s){this._$AK(e,s)}_$ET(e,t){let s=this.constructor.elementProperties.get(e),r=this.constructor._$Eu(e,s);if(r!==void 0&&s.reflect===!0){let n=(s.converter?.toAttribute!==void 0?s.converter:qe).toAttribute(t,s.type);this._$Em=e,n==null?this.removeAttribute(r):this.setAttribute(r,n),this._$Em=null}}_$AK(e,t){let s=this.constructor,r=s._$Eh.get(e);if(r!==void 0&&this._$Em!==r){let n=s.getPropertyOptions(r),a=typeof n.converter=="function"?{fromAttribute:n.converter}:n.converter?.fromAttribute!==void 0?n.converter:qe;this._$Em=r;let p=a.fromAttribute(t,n.type);this[r]=p??this._$Ej?.get(r)??p,this._$Em=null}}requestUpdate(e,t,s,r=!1,n){if(e!==void 0){let a=this.constructor;if(r===!1&&(n=this[e]),s??=a.getPropertyOptions(e),!((s.hasChanged??dt)(n,t)||s.useDefault&&s.reflect&&n===this._$Ej?.get(e)&&!this.hasAttribute(a._$Eu(e,s))))return;this.C(e,t,s)}this.isUpdatePending===!1&&(this._$ES=this._$EP())}C(e,t,{useDefault:s,reflect:r,wrapped:n},a){s&&!(this._$Ej??=new Map).has(e)&&(this._$Ej.set(e,a??t??this[e]),n!==!0||a!==void 0)||(this._$AL.has(e)||(this.hasUpdated||s||(t=void 0),this._$AL.set(e,t)),r===!0&&this._$Em!==e&&(this._$Eq??=new Set).add(e))}async _$EP(){this.isUpdatePending=!0;try{await this._$ES}catch(t){Promise.reject(t)}let e=this.scheduleUpdate();return e!=null&&await e,!this.isUpdatePending}scheduleUpdate(){return this.performUpdate()}performUpdate(){if(!this.isUpdatePending)return;if(!this.hasUpdated){if(this.renderRoot??=this.createRenderRoot(),this._$Ep){for(let[r,n]of this._$Ep)this[r]=n;this._$Ep=void 0}let s=this.constructor.elementProperties;if(s.size>0)for(let[r,n]of s){let{wrapped:a}=n,p=this[r];a!==!0||this._$AL.has(r)||p===void 0||this.C(r,void 0,n,p)}}let e=!1,t=this._$AL;try{e=this.shouldUpdate(t),e?(this.willUpdate(t),this._$EO?.forEach(s=>s.hostUpdate?.()),this.update(t)):this._$EM()}catch(s){throw e=!1,this._$EM(),s}e&&this._$AE(t)}willUpdate(e){}_$AE(e){this._$EO?.forEach(t=>t.hostUpdated?.()),this.hasUpdated||(this.hasUpdated=!0,this.firstUpdated(e)),this.updated(e)}_$EM(){this._$AL=new Map,this.isUpdatePending=!1}get updateComplete(){return this.getUpdateComplete()}getUpdateComplete(){return this._$ES}shouldUpdate(e){return!0}update(e){this._$Eq&&=this._$Eq.forEach(t=>this._$ET(t,this[t])),this._$EM()}updated(e){}firstUpdated(e){}};z.elementStyles=[],z.shadowRootOptions={mode:"open"},z[re("elementProperties")]=new Map,z[re("finalized")]=new Map,is?.({ReactiveElement:z}),(ve.reactiveElementVersions??=[]).push("2.1.2");var Ie=globalThis,pt=i=>i,ge=Ie.trustedTypes,ut=ge?ge.createPolicy("lit-html",{createHTML:i=>i}):void 0,Oe="$lit$",L=`lit$${Math.random().toFixed(9).slice(2)}$`,je="?"+L,rs=`<${je}>`,N=document,ae=()=>N.createComment(""),oe=i=>i===null||typeof i!="object"&&typeof i!="function",Be=Array.isArray,bt=i=>Be(i)||typeof i?.[Symbol.iterator]=="function",Ue=`[ 	
\f\r]`,ne=/<(?:(!--|\/[^a-zA-Z])|(\/?[a-zA-Z][^>\s]*)|(\/?$))/g,ht=/-->/g,mt=/>/g,j=RegExp(`>|${Ue}(?:([^\\s"'>=/]+)(${Ue}*=${Ue}*(?:[^ 	
\f\r"'\`<>=]|("|')|))|$)`,"g"),ft=/'/g,vt=/"/g,$t=/^(?:script|style|textarea|title)$/i,Ne=i=>(e,...t)=>({_$litType$:i,strings:e,values:t}),o=Ne(1),X=Ne(2),Is=Ne(3),H=Symbol.for("lit-noChange"),c=Symbol.for("lit-nothing"),gt=new WeakMap,B=N.createTreeWalker(N,129);function yt(i,e){if(!Be(i)||!i.hasOwnProperty("raw"))throw Error("invalid template strings array");return ut!==void 0?ut.createHTML(e):e}var xt=(i,e)=>{let t=i.length-1,s=[],r,n=e===2?"<svg>":e===3?"<math>":"",a=ne;for(let p=0;p<t;p++){let l=i[p],d,h,u=-1,v=0;for(;v<l.length&&(a.lastIndex=v,h=a.exec(l),h!==null);)v=a.lastIndex,a===ne?h[1]==="!--"?a=ht:h[1]!==void 0?a=mt:h[2]!==void 0?($t.test(h[2])&&(r=RegExp("</"+h[2],"g")),a=j):h[3]!==void 0&&(a=j):a===j?h[0]===">"?(a=r??ne,u=-1):h[1]===void 0?u=-2:(u=a.lastIndex-h[2].length,d=h[1],a=h[3]===void 0?j:h[3]==='"'?vt:ft):a===vt||a===ft?a=j:a===ht||a===mt?a=ne:(a=j,r=void 0);let f=a===j&&i[p+1].startsWith("/>")?" ":"";n+=a===ne?l+rs:u>=0?(s.push(d),l.slice(0,u)+Oe+l.slice(u)+L+f):l+L+(u===-2?p:f)}return[yt(i,n+(i[t]||"<?>")+(e===2?"</svg>":e===3?"</math>":"")),s]},le=class i{constructor({strings:e,_$litType$:t},s){let r;this.parts=[];let n=0,a=0,p=e.length-1,l=this.parts,[d,h]=xt(e,t);if(this.el=i.createElement(d,s),B.currentNode=this.el.content,t===2||t===3){let u=this.el.content.firstChild;u.replaceWith(...u.childNodes)}for(;(r=B.nextNode())!==null&&l.length<p;){if(r.nodeType===1){if(r.hasAttributes())for(let u of r.getAttributeNames())if(u.endsWith(Oe)){let v=h[a++],f=r.getAttribute(u).split(L),m=/([.?@])?(.*)/.exec(v);l.push({type:1,index:n,name:m[2],strings:f,ctor:m[1]==="."?$e:m[1]==="?"?ye:m[1]==="@"?xe:F}),r.removeAttribute(u)}else u.startsWith(L)&&(l.push({type:6,index:n}),r.removeAttribute(u));if($t.test(r.tagName)){let u=r.textContent.split(L),v=u.length-1;if(v>0){r.textContent=ge?ge.emptyScript:"";for(let f=0;f<v;f++)r.append(u[f],ae()),B.nextNode(),l.push({type:2,index:++n});r.append(u[v],ae())}}}else if(r.nodeType===8)if(r.data===je)l.push({type:2,index:n});else{let u=-1;for(;(u=r.data.indexOf(L,u+1))!==-1;)l.push({type:7,index:n}),u+=L.length-1}n++}}static createElement(e,t){let s=N.createElement("template");return s.innerHTML=e,s}};function V(i,e,t=i,s){if(e===H)return e;let r=s!==void 0?t._$Co?.[s]:t._$Cl,n=oe(e)?void 0:e._$litDirective$;return r?.constructor!==n&&(r?._$AO?.(!1),n===void 0?r=void 0:(r=new n(i),r._$AT(i,t,s)),s!==void 0?(t._$Co??=[])[s]=r:t._$Cl=r),r!==void 0&&(e=V(i,r._$AS(i,e.values),r,s)),e}var be=class{constructor(e,t){this._$AV=[],this._$AN=void 0,this._$AD=e,this._$AM=t}get parentNode(){return this._$AM.parentNode}get _$AU(){return this._$AM._$AU}u(e){let{el:{content:t},parts:s}=this._$AD,r=(e?.creationScope??N).importNode(t,!0);B.currentNode=r;let n=B.nextNode(),a=0,p=0,l=s[0];for(;l!==void 0;){if(a===l.index){let d;l.type===2?d=new G(n,n.nextSibling,this,e):l.type===1?d=new l.ctor(n,l.name,l.strings,this,e):l.type===6&&(d=new we(n,this,e)),this._$AV.push(d),l=s[++p]}a!==l?.index&&(n=B.nextNode(),a++)}return B.currentNode=N,r}p(e){let t=0;for(let s of this._$AV)s!==void 0&&(s.strings!==void 0?(s._$AI(e,s,t),t+=s.strings.length-2):s._$AI(e[t])),t++}},G=class i{get _$AU(){return this._$AM?._$AU??this._$Cv}constructor(e,t,s,r){this.type=2,this._$AH=c,this._$AN=void 0,this._$AA=e,this._$AB=t,this._$AM=s,this.options=r,this._$Cv=r?.isConnected??!0}get parentNode(){let e=this._$AA.parentNode,t=this._$AM;return t!==void 0&&e?.nodeType===11&&(e=t.parentNode),e}get startNode(){return this._$AA}get endNode(){return this._$AB}_$AI(e,t=this){e=V(this,e,t),oe(e)?e===c||e==null||e===""?(this._$AH!==c&&this._$AR(),this._$AH=c):e!==this._$AH&&e!==H&&this._(e):e._$litType$!==void 0?this.$(e):e.nodeType!==void 0?this.T(e):bt(e)?this.k(e):this._(e)}O(e){return this._$AA.parentNode.insertBefore(e,this._$AB)}T(e){this._$AH!==e&&(this._$AR(),this._$AH=this.O(e))}_(e){this._$AH!==c&&oe(this._$AH)?this._$AA.nextSibling.data=e:this.T(N.createTextNode(e)),this._$AH=e}$(e){let{values:t,_$litType$:s}=e,r=typeof s=="number"?this._$AC(e):(s.el===void 0&&(s.el=le.createElement(yt(s.h,s.h[0]),this.options)),s);if(this._$AH?._$AD===r)this._$AH.p(t);else{let n=new be(r,this),a=n.u(this.options);n.p(t),this.T(a),this._$AH=n}}_$AC(e){let t=gt.get(e.strings);return t===void 0&&gt.set(e.strings,t=new le(e)),t}k(e){Be(this._$AH)||(this._$AH=[],this._$AR());let t=this._$AH,s,r=0;for(let n of e)r===t.length?t.push(s=new i(this.O(ae()),this.O(ae()),this,this.options)):s=t[r],s._$AI(n),r++;r<t.length&&(this._$AR(s&&s._$AB.nextSibling,r),t.length=r)}_$AR(e=this._$AA.nextSibling,t){for(this._$AP?.(!1,!0,t);e!==this._$AB;){let s=pt(e).nextSibling;pt(e).remove(),e=s}}setConnected(e){this._$AM===void 0&&(this._$Cv=e,this._$AP?.(e))}},F=class{get tagName(){return this.element.tagName}get _$AU(){return this._$AM._$AU}constructor(e,t,s,r,n){this.type=1,this._$AH=c,this._$AN=void 0,this.element=e,this.name=t,this._$AM=r,this.options=n,s.length>2||s[0]!==""||s[1]!==""?(this._$AH=Array(s.length-1).fill(new String),this.strings=s):this._$AH=c}_$AI(e,t=this,s,r){let n=this.strings,a=!1;if(n===void 0)e=V(this,e,t,0),a=!oe(e)||e!==this._$AH&&e!==H,a&&(this._$AH=e);else{let p=e,l,d;for(e=n[0],l=0;l<n.length-1;l++)d=V(this,p[s+l],t,l),d===H&&(d=this._$AH[l]),a||=!oe(d)||d!==this._$AH[l],d===c?e=c:e!==c&&(e+=(d??"")+n[l+1]),this._$AH[l]=d}a&&!r&&this.j(e)}j(e){e===c?this.element.removeAttribute(this.name):this.element.setAttribute(this.name,e??"")}},$e=class extends F{constructor(){super(...arguments),this.type=3}j(e){this.element[this.name]=e===c?void 0:e}},ye=class extends F{constructor(){super(...arguments),this.type=4}j(e){this.element.toggleAttribute(this.name,!!e&&e!==c)}},xe=class extends F{constructor(e,t,s,r,n){super(e,t,s,r,n),this.type=5}_$AI(e,t=this){if((e=V(this,e,t,0)??c)===H)return;let s=this._$AH,r=e===c&&s!==c||e.capture!==s.capture||e.once!==s.once||e.passive!==s.passive,n=e!==c&&(s===c||r);r&&this.element.removeEventListener(this.name,this,s),n&&this.element.addEventListener(this.name,this,e),this._$AH=e}handleEvent(e){typeof this._$AH=="function"?this._$AH.call(this.options?.host??this.element,e):this._$AH.handleEvent(e)}},we=class{constructor(e,t,s){this.element=e,this.type=6,this._$AN=void 0,this._$AM=t,this.options=s}get _$AU(){return this._$AM._$AU}_$AI(e){V(this,e)}},wt={M:Oe,P:L,A:je,C:1,L:xt,R:be,D:bt,V,I:G,H:F,N:ye,U:xe,B:$e,F:we},ns=Ie.litHtmlPolyfillSupport;ns?.(le,G),(Ie.litHtmlVersions??=[]).push("3.3.3");var _t=(i,e,t)=>{let s=t?.renderBefore??e,r=s._$litPart$;if(r===void 0){let n=t?.renderBefore??null;s._$litPart$=r=new G(e.insertBefore(ae(),n),n,void 0,t??{})}return r._$AI(i),r};var Ve=globalThis,q=class extends z{constructor(){super(...arguments),this.renderOptions={host:this},this._$Do=void 0}createRenderRoot(){let e=super.createRenderRoot();return this.renderOptions.renderBefore??=e.firstChild,e}update(e){let t=this.render();this.hasUpdated||(this.renderOptions.isConnected=this.isConnected),super.update(e),this._$Do=_t(t,this.renderRoot,this.renderOptions)}connectedCallback(){super.connectedCallback(),this._$Do?.setConnected(!0)}disconnectedCallback(){super.disconnectedCallback(),this._$Do?.setConnected(!1)}render(){return H}};q._$litElement$=!0,q.finalized=!0,Ve.litElementHydrateSupport?.({LitElement:q});var as=Ve.litElementPolyfillSupport;as?.({LitElement:q});(Ve.litElementVersions??=[]).push("4.2.2");var At=["Jour","Semaine","Mois","Ann\xE9e"];var Fe=(i,e=0)=>new Intl.NumberFormat("fr-FR",{minimumFractionDigits:e,maximumFractionDigits:i}),os=Fe(2,2),ls=Fe(3),cs=Fe(2),k=i=>i==null?"\u2014":os.format(i/1e6)+" \u20AC",w=i=>i==null?"\u2014":ls.format(i/1e6)+" kWh",Et=i=>cs.format(i),ds={local:"Home Assistant",enedis:"Enedis via MyElectricalData",csv:"Enedis CSV",daily:"Enedis CSV journalier",xlsx:"Enedis XLSX",xlsx_daily:"Enedis XLSX journalier"},K=i=>ds[i]??i,kt=i=>i==="daily"||i==="xlsx_daily",I=i=>{let e=Math.floor(i%3600/60);return Math.floor(i/3600)+" h"+(e?" "+String(e).padStart(2,"0"):"")},ps=new Intl.DateTimeFormat("fr-FR",{timeZone:"Europe/Paris",hour:"2-digit",minute:"2-digit"}),D=i=>ps.format(i*1e3),y=(i,e={day:"numeric",month:"long",year:"numeric"})=>new Date(i+"T12:00Z").toLocaleDateString("fr-FR",{timeZone:"UTC",...e}),We=i=>i.toISOString().slice(0,10);function Ct(i,e){let t=new Date(i+"T12:00Z");return t.setUTCDate(t.getUTCDate()+e),We(t)}function _e(i,e,t){let s=new Date(i+"T12:00Z");s.setUTCMonth(s.getUTCMonth()+e,1);let r=new Date(s);return r.setUTCMonth(r.getUTCMonth()+1,0),s.setUTCDate(Math.min(t,r.getUTCDate())),We(s)}function W(i,e=1){let t=_e(i,0,e),s=i<t?-1:0;return{first:s===0?t:_e(i,s,e),last:Ct(_e(i,s+1,e),-1)}}function U(i,e,t="Jour",s=1){if(t==="Mois")return _e(W(i,s).first,e,s);if(t!=="Ann\xE9e")return Ct(i,e*(t==="Jour"?1:7));let r=new Date(i+"T12:00Z");return r.setUTCFullYear(r.getUTCFullYear()+e,0,1),We(r)}function St(i,e,t,s,r=1){let n=i;e==="Ann\xE9e"&&(n=i.slice(0,4)+"-01-01"),e==="Semaine"&&(n=U(i,-((new Date(i+"T12:00Z").getUTCDay()+6)%7)));let a=e==="Mois"?W(i,r):null;a&&(n=a.first);let p=a?.last??U(U(n,1,e),-1);return{first:n<s?s:n,last:p>t?t:p}}function Ze(i,e){if(i===e)return y(i);let t={day:"numeric",month:"short",...i.slice(0,4)!==e.slice(0,4)?{year:"numeric"}:{}};return y(i,t)+" \u2013 "+y(e,{day:"numeric",month:"short",year:"numeric"})}function Mt(i,e,t){return t==="Ann\xE9e"?i.slice(0,4):t==="Mois"||t==="Semaine"?Ze(i,e):y(i)}function Rt(i){let e=i.detail?.gaps??[],t=i.days[0]?.[7];if(!t)return e;let s=t.start+t.elapsed;return e.map(([r,n])=>[Math.max(r,t.start),Math.min(n,s)]).filter(([r,n])=>r<n)}var us=["hp","hc","base"];function Tt(i,e,t){return{label:i,long:e,seconds:0,duration:0,elapsed:0,kwh:null,energy:{hp:0,hc:0,base:0},rates:{hp:0,hc:0,base:0},cost:null,sub:null,unpriced:0,day:t,sources:new Set}}var hs=new Intl.DateTimeFormat("fr-FR",{timeZone:"Europe/Paris",hour:"2-digit",minute:"2-digit",timeZoneName:"shortOffset"});function ms(i,e,t){let[,,,s,,r,,n]=i,a=t+r,p=v=>Math.round(v*(s??0)/r),l=e.length&&e.every(([v,f])=>Math.floor((v-t)/1800)===Math.floor((f-1-t)/1800))?1800:3600,d=[t];for(let v=t+l;v<a;v+=l)e.some(([f,m])=>f<v&&v<m)||d.push(v);d.push(a);let h=v=>{let f=D(v);return v===a?"24:00":r===9e4&&f.startsWith("02:")?hs.format(v*1e3):f},u=0;return d.slice(0,-1).map((v,f)=>{let m=d[f+1],b=Tt(D(v),h(v)+" \u2013 "+h(m));for(b.duration=m-v,b.elapsed=Math.max(0,Math.min(b.duration,(n?.elapsed??r)-(v-t))),s!=null&&(b.sub=p(m-t)-p(v-t));u<e.length&&e[u][0]<m;u++){let[x,_,C,S,M,R]=e[u];b.kwh=(b.kwh??0)+C,b.seconds+=_-x,b.sources.add(K(S)),(M==="hp"||M==="hc"||M==="base")&&(b.energy[M]+=C,b.rates[M]+=R??0),R!=null?b.cost=(b.cost??0)+R:b.unpriced+=_-x}return b})}function Dt(i,e){let t=i.days[0];if(e==="Jour"&&t){let r=t[7],{graph:n=[],gaps:a=[]}=i.detail??{},p=r?.start??Math.min(n[0]?.[0]??1/0,a[0]?.[0]??1/0);if(Number.isFinite(p)&&(i.detail||t[1]==null)&&!r?.sources.some(kt)&&!n.some(l=>kt(l[3])))return ms(t,n,p)}let s=[];for(let[r,n,a,p,l,d,h,u]of i.days){let v=e==="Ann\xE9e",f=y(r,v?{month:"long",year:"numeric"}:void 0);(!v||s.at(-1)?.long!==f)&&s.push(Tt(y(r,v?{month:"short"}:e==="Semaine"?{weekday:"short"}:{day:"numeric"}),f,r));let m=s.at(-1);if(m.seconds+=l,m.duration+=d,m.elapsed+=u?.elapsed??d,m.unpriced+=h,n!=null&&(m.kwh=(m.kwh??0)+n),a!=null&&(m.cost=(m.cost??0)+a),p!=null&&(m.sub=(m.sub??0)+p),u){for(let b of us)m.energy[b]+=u[b],m.rates[b]+=u[`${b}_cost`];for(let b of u.sources)m.sources.add(K(b))}}return s}var Pt={ATTRIBUTE:1,CHILD:2,PROPERTY:3,BOOLEAN_ATTRIBUTE:4,EVENT:5,ELEMENT:6},ke=i=>(...e)=>({_$litDirective$:i,values:e}),Q=class{constructor(e){}get _$AU(){return this._$AM._$AU}_$AT(e,t,s){this._$Ct=e,this._$AM=t,this._$Ci=s}_$AS(e,t){return this.update(e,t)}update(e,t){return this.render(...t)}};var{I:fs}=wt,zt=i=>i;var Lt=()=>document.createComment(""),Y=(i,e,t)=>{let s=i._$AA.parentNode,r=e===void 0?i._$AB:e._$AA;if(t===void 0){let n=s.insertBefore(Lt(),r),a=s.insertBefore(Lt(),r);t=new fs(n,a,i,i.options)}else{let n=t._$AB.nextSibling,a=t._$AM,p=a!==i;if(p){let l;t._$AQ?.(i),t._$AM=i,t._$AP!==void 0&&(l=i._$AU)!==a._$AU&&t._$AP(l)}if(n!==r||p){let l=t._$AA;for(;l!==n;){let d=zt(l).nextSibling;zt(s).insertBefore(l,r),l=d}}}return t},O=(i,e,t=i)=>(i._$AI(e,t),i),vs={},Ae=(i,e=vs)=>i._$AH=e,Ht=i=>i._$AH,Ee=i=>{i._$AR(),i._$AA.remove()};var qt=ke(class extends Q{constructor(){super(...arguments),this.key=c}render(i,e){return this.key=i,e}update(i,[e,t]){return e!==this.key&&(Ae(i),this.key=e),t}});var ce=class{constructor(e,t,s){this.catalog=e;this.current=t;this.update=s;this.confirmed=!1;this.switching=!1;this.energy=t?.energy??e.suggested,this.power=t?.power??"",this.cycleDay=t?.cycle_day??1;let r=e.prices,n=!!r.base&&!r.hp&&!r.hc;this.rates=t?structuredClone(t.contracts):[{mode:n?"base":"hphc",hp:(n?r.base:r.hp)?.value??"",hc:r.hc?.value??"",monthly:r.monthly?.value??"",effective:"",confirmed:!1,slots:n?[]:[["",""]]}],this.index=this.rates.length-1}get changedMeter(){let e=this.catalog.energy.find(t=>t.id===this.energy);return!!this.current&&(e?e.identity!==this.current.site:this.energy!==this.current.energy)}get payload(){return{energy:this.energy,power:this.power,confirmed:this.confirmed,switch_confirmed:this.switching,cycle_day:this.cycleDay,contracts:this.rates.map(e=>({...e,confirmed:this.confirmed,slots:e.mode==="base"?[]:e.slots}))}}refresh(){this.confirmed=!1,this.update()}render(e,t,s,r){let n=this.catalog,a=this.rates[this.index],p=(d,h)=>o`<label>${h}
      <input name=${d} required inputmode="decimal" autocomplete="off" placeholder="0,00"
       pattern="[0-9]+([.,][0-9]{1,6})?" .value=${a[d]??""}
       @input=${u=>{a[d]=u.target.value,this.refresh()}}></label>`,l=d=>o`<select name=${d} ?required=${d==="energy"}
      @change=${h=>{this[d]=h.target.value,this.switching=!1,this.refresh()}}>
      <option value="" .selected=${!this[d]}>${d==="energy"?"Choisir un index cumul\xE9":"Sans puissance en direct"}</option>
      ${n[d].map(h=>o`<option value=${h.id} .selected=${h.id===this[d]}>${h.name} · ${h.unit}${h.grid?" \xB7 \xC9nergie":""}</option>`)}
      ${this[d]&&!n[d].some(h=>h.id===this[d])?o`<option selected disabled>Source indisponible</option>`:c}
    </select>`;return o`<form class="setup flow" @submit=${d=>{d.preventDefault(),t()}}>
      <div><h1>${this.current?"Param\xE8tres":"Bienvenue dans Eleconomy"}</h1>
        <p>${this.current?"Les tarifs s\u2019appliquent \xE0 partir de leur date d\u2019effet.":"Confirmez votre compteur et votre contrat pour ouvrir le tableau de bord."}</p></div>
      <section class="panel fields">
        <h2><span class="step">1</span> Compteur du foyer</h2>
        <div class="columns"><label>Énergie cumulée · obligatoire${l("energy")}</label>
          <label>Puissance en direct · facultative${l("power")}</label></div>
        ${n.energy.length?c:o`<p class="warn">Aucun index compatible. Vérifiez le capteur d’énergie cumulée en kWh ou Wh dans Home Assistant.</p>`}
        <small>${this.energy?this.energy+" \xB7 ":""}La puissance peut provenir d’un autre compteur.</small>
        ${this.changedMeter?o`<label class="check"><input type="checkbox" required .checked=${this.switching}
          @change=${d=>{this.switching=d.target.checked,this.refresh()}}>
          Utiliser un historique séparé pour ce compteur. Les relevés précédents restent associés à leur compteur.</label>`:c}
        <details><summary>${n.devices.filter(d=>d.id!==this.energy).length} appareils repris depuis Énergie</summary>
          <p class="quiet">Leurs kWh font partie de la consommation du foyer.</p>
          <ul class="list">${n.devices.filter(d=>d.id!==this.energy).map(d=>o`<li>${d.name}</li>`)}</ul>
        </details>
      </section>
      <section class="panel fields">
        <div class="between"><h2><span class="step">2</span> Contrat d’électricité</h2>
          <div class="tabs">${["hphc","base"].map(d=>o`<button type="button" aria-pressed=${d===a.mode}
            @click=${()=>{a.mode=d,this.current||(a.hp=(d==="base"?n.prices.base:n.prices.hp)?.value??""),this.refresh()}}>
            ${d==="base"?"Base":"HP / HC"}</button>`)}</div>
        </div>
        ${this.current?o`<div class="between"><div class="cluster">
          ${this.rates.map((d,h)=>o`<button type="button" class=${h===this.index?"primary":""}
            @click=${()=>{this.index=h,this.refresh()}}>${d.effective&&d.effective.length===10?y(d.effective):"Nouveau tarif"}</button>`)}</div>
          <button type="button" class="link" @click=${()=>{this.rates.push({...structuredClone(a),effective:""}),this.index=this.rates.length-1,this.refresh()}}>+ Nouveau tarif</button>
        </div>`:c}
        ${!this.current&&Object.keys(n.prices).length?o`<details><summary>Valeurs proposées par Home Assistant, à vérifier</summary>
          <ul class="list">${Object.values(n.prices).map(d=>o`<li>${d.id} <b>${d.value} ${d.unit||"\xB7 unit\xE9 non indiqu\xE9e"}</b></li>`)}</ul>
          </details>`:c}
        ${qt(this.index,o`<div class="columns">
          ${p("hp",a.mode==="base"?"Prix TTC \xB7 \u20AC/kWh":"Heures pleines TTC \xB7 \u20AC/kWh")}
          ${a.mode==="hphc"?p("hc","Heures creuses TTC \xB7 \u20AC/kWh"):c}
          ${p("monthly","Abonnement TTC \xB7 \u20AC/mois")}
          <label>Date d’effet<input type="date" name="effective" min="2000-01-01" max="2099-12-31" required
            .value=${a.effective} @input=${d=>{a.effective=d.target.value,this.refresh()}}></label>
        </div>`)}
        ${!this.current&&n.prices.monthly&&!n.prices.monthly.unit?o`<small class="warn">L’abonnement proposé n’a pas d’unité. Vérifiez le montant mensuel TTC.</small>`:c}
        ${a.mode==="hphc"?o`<div class="divider"></div>
          <div class="between"><h3>Plages d’heures creuses</h3>
            <button type="button" class="link" ?disabled=${a.slots.length>=8}
             @click=${()=>{a.slots.push(["",""]),this.refresh()}}>+ Ajouter une plage</button></div>
          ${a.slots.map((d,h)=>o`<div class="slot">
            <input type="time" aria-label="Début HC ${h+1}" required .value=${d[0]}
              @input=${u=>{d[0]=u.target.value,this.refresh()}}>
            <span>à</span><input type="time" aria-label="Fin HC ${h+1}" required .value=${d[1]}
              @input=${u=>{d[1]=u.target.value,this.refresh()}}>
            <button type="button" aria-label="Retirer la plage ${h+1}" @click=${()=>{a.slots.splice(h,1),this.refresh()}}>×</button></div>`)}
          ${a.slots.length?o`<small>Indiquez toutes les plages de votre contrat. Une plage peut traverser minuit.</small>`:o`<small class="warn">Sans horaires, seuls les kWh et l’abonnement seront connus pour ce tarif.</small>`}
        `:c}
        ${this.rates.length>1?o`<button type="button" class="link" @click=${()=>{this.rates.splice(this.index,1),this.index=this.rates.length-1,this.refresh()}}>Retirer ce tarif du formulaire</button>`:c}
        <label class="check"><input type="checkbox" name="confirm" required .checked=${this.confirmed}
          @change=${d=>{this.confirmed=d.target.checked,this.update()}}>
          Je confirme le compteur, les montants TTC, les dates et les horaires renseignés.</label>
      </section>
      <section class="panel fields">
        <h2>Cycle de facturation</h2>
        <label class="cycle-day">Jour de début du cycle
          <input type="number" name="cycle_day" aria-label="Jour de début du cycle" inputmode="numeric"
            min="1" max="31" step="1" required .value=${Number.isNaN(this.cycleDay)?"":String(this.cycleDay)}
            @input=${d=>{this.cycleDay=d.target.valueAsNumber,this.update()}}></label>
        <small>Si le jour choisi n’existe pas, le cycle commence le dernier jour de ce mois.</small>
      </section>
      ${r?o`<p role="alert" class="error">${r}</p>`:c}
      <div class="between">${this.current?o`<button type="button" @click=${s}>Annuler</button>`:o`<small>Vous pourrez autoriser Enedis depuis le tableau de bord.</small>`}
        <button class="primary" type="submit" ?disabled=${e||!this.energy}>${e?"Enregistrement\u2026":this.current?"Enregistrer":"Ouvrir le tableau de bord"}</button>
      </div>
    </form>`}};var Je={hp:"Heures pleines",hc:"Heures creuses",base:"Tarif Base",unallocated:"Non ventil\xE9",sub:"Abonnement"},gs=new Intl.NumberFormat("fr-FR",{maximumFractionDigits:4});function Ut(i,e){let t=e?k:w,s=e?1e4:1e3;return i!=null&&i>0&&i<s?"< "+t(s):t(i)}function bs(i,e){let t=e?i.rates:i.energy,r=((e?i.cost:i.kwh)??0)-t.hp-t.hc-t.base;return{...t,unallocated:r,sub:e?i.sub??0:0}}function It(i,e,t,s,r,n,a,p){let l=Dt(i,e),d=g=>t?(g.cost??0)+(g.sub??0):g.kwh??0,h=Math.max(...l.map(d),t?1e4:1e3),u=10**Math.floor(Math.log10(h/1e6)),v=Math.ceil(h/1e6/u*2)*u/2*1e6,f=l.map(g=>Ut(t?g.cost==null&&g.sub==null?null:d(g):g.kwh,t)),m=l.map(g=>bs(g,t)),b=Math.min(p,1370)-(p<590?80:110),x=p>=1050?19:p>=800?25:36,_=Math.max(x,b/Math.max(1,l.length)),C=Math.max(0,...f.map(g=>g.length))*7+14,S=Math.max(1,Math.ceil((C+Math.max(0,C-_)/2)/_)),M=-S,R=f.map((g,$)=>g==="\u2014"||$-M<S?!1:(M=$,!0)),ue=Math.max(1,Math.ceil(54/_)),se=l.reduce((g,$,P)=>$.seconds?P:g,-1),A=s>=0&&s<l.length?s:se>=0?se:l.reduce((g,$,P)=>$.elapsed>0&&t&&$.sub!=null?P:g,-1),E=l[A];E&&f[A]!=="\u2014"&&R.forEach((g,$)=>{Math.abs($-A)<S&&(R[$]=$===A)});let it=(g,$)=>{let P=g.currentTarget.closest(".chart").querySelectorAll(".bars button"),he=Math.max(0,Math.min(P.length-1,A+$)),T=P[he];T&&(r(he),T.focus({preventScroll:!0}),T.scrollIntoView({block:"nearest",inline:"center",behavior:"instant"}))},rt=g=>[!g.elapsed&&!g.seconds?"\xC0 venir":g.seconds?g.seconds<g.elapsed?"Relev\xE9s partiels":"":"Sans relev\xE9s",t&&g.unpriced?"Co\xFBt incomplet":"",g.sources.size?"Sources retenues \xB7 "+[...g.sources].join(", "):""].filter(Boolean),Jt=e==="Ann\xE9e"?"mois":e!=="Jour"||l[0]?.day?"jour":l.length&&l.every(g=>g.duration===1800)?"demi-heure":l.every(g=>g.duration===3600)?"heure":"cr\xE9neau",Pe=Object.keys(Je).filter(g=>m.some($=>$[g]>0)||g==="unallocated"&&l.some($=>$.unpriced)||g==="sub"&&t&&l.some($=>$.sub!=null));return o`<section class="panel chart" aria-label="Graphique">
    <div class="between"><h2>${t?"D\xE9penses":"Consommation"} par ${Jt}</h2>
      <div class="tabs" role="group" aria-label="Unité du graphique du foyer"><button aria-pressed=${t} @click=${()=>n(!0)}>€</button>
        <button aria-pressed=${!t} @click=${()=>n(!1)}>kWh</button></div></div>
    <div class="plot">
      <div class="axis" aria-hidden="true">${[4,3,2,1,0].map(g=>o`<span>${gs.format(v*g/4/1e6)}</span>`)}</div>
      <div class="plot-scroll"><div class="bars" style="min-width:${l.length*x}px">${l.map((g,$)=>{let P=Pe.filter(T=>m[$][T]>0),he=[g.long,f[$],...rt(g)].join(" \xB7 ");return o`<button class=${$===A?"selected":""} aria-pressed=${$===A} aria-label=${he}
          @focus=${()=>r($)} @pointerenter=${T=>{T.pointerType==="mouse"&&r($)}} @click=${()=>r($)}>
          ${P.map((T,Gt)=>o`<span aria-hidden="true" class="segment ${T} ${Gt===P.length-1?"top":""}"
            style="height:${m[$][T]/v*100}%"></span>`)}
          ${g.elapsed&&!g.seconds?o`<span aria-hidden="true" class="hole"></span>`:c}
          ${R[$]?o`<span aria-hidden="true" class="bar-value"
            style="bottom:calc(${d(g)/v*100}% + 4px)">${f[$]}</span>`:c}
          ${$%ue===0?o`<em aria-hidden="true">${g.label}</em>`:c}
        </button>`})}</div></div>
    </div>
    ${l.length*x>b?o`<div class="chart-navigation">
      <button class="square" aria-label="Barre précédente" ?disabled=${A<1}
        @click=${g=>it(g,-1)}>←</button>
      <span>Faire défiler les barres</span>
      <button class="square" aria-label="Barre suivante" ?disabled=${A===l.length-1}
        @click=${g=>it(g,1)}>→</button>
    </div>`:c}
    <div class="legend">${Pe.map(g=>o`<span><i class=${g}></i>${Je[g]}</span>`)}
      ${l.some(g=>g.elapsed&&!g.seconds)?o`<span><i class="void"></i>Sans relevés</span>`:c}
    </div>
    <div class="barinfo">${E?o`<p><b>${E.long} · ${f[A]}</b>
      ${rt(E).map(g=>" \xB7 "+g)}
      ${t&&E.unpriced&&E.kwh!=null?o` · ${w(E.kwh-E.energy.hp-E.energy.hc-E.energy.base)} sans tarif attribué`:c}
      ${E.day&&e!=="Jour"?o` · <button class="link" @click=${()=>a(E.day)}>Voir ${e==="Ann\xE9e"?"le cycle":"le jour"}</button>`:c}</p>
      <p>${Pe.filter(g=>m[A][g]>0||g==="sub"&&E.sub!=null).map(g=>o`<span>${Je[g]} ${Ut(m[A][g],t)}</span>`)}</p>`:"Aucun relev\xE9 sur cette p\xE9riode"}</div>
  </section>`}var Ot=(i,e,t)=>{let s=new Map;for(let r=e;r<=t;r++)s.set(i[r],r);return s},jt=ke(class extends Q{constructor(i){if(super(i),i.type!==Pt.CHILD)throw Error("repeat() can only be used in text expressions")}dt(i,e,t){let s;t===void 0?t=e:e!==void 0&&(s=e);let r=[],n=[],a=0;for(let p of i)r[a]=s?s(p,a):a,n[a]=t(p,a),a++;return{values:n,keys:r}}render(i,e,t){return this.dt(i,e,t).values}update(i,[e,t,s]){let r=Ht(i),{values:n,keys:a}=this.dt(e,t,s);if(!Array.isArray(r))return this.ut=a,n;let p=this.ut??=[],l=[],d,h,u=0,v=r.length-1,f=0,m=n.length-1;for(;u<=v&&f<=m;)if(r[u]===null)u++;else if(r[v]===null)v--;else if(p[u]===a[f])l[f]=O(r[u],n[f]),u++,f++;else if(p[v]===a[m])l[m]=O(r[v],n[m]),v--,m--;else if(p[u]===a[m])l[m]=O(r[u],n[m]),Y(i,l[m+1],r[u]),u++,m--;else if(p[v]===a[f])l[f]=O(r[v],n[f]),Y(i,r[u],r[v]),v--,f++;else if(d===void 0&&(d=Ot(a,f,m),h=Ot(p,u,v)),d.has(p[u]))if(d.has(p[v])){let b=h.get(a[f]),x=b!==void 0?r[b]:null;if(x===null){let _=Y(i,r[u]);O(_,n[f]),l[f]=_}else l[f]=O(x,n[f]),Y(i,r[u],x),r[b]=null;f++}else Ee(r[v]),v--;else Ee(r[u]),u++;for(;f<=m;){let b=Y(i,l[m+1]);O(b,n[f]),l[f++]=b}for(;u<=v;){let b=r[u++];b!==null&&Ee(b)}return this.ut=a,Ae(i,l),H}});var $s=X`<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.85"
  stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M4 3h16v18H4Zm0 5h16M8 5.5h.1M16 14a4 4 0 1 1-8 0 4 4 0 0 1 8 0Z" /></svg>`,ys=[0,0,null,0,0,0,0,0];function xs(i){let e=0;for(let t of i)e=Math.imul(e,31)+t.codePointAt(0);return Math.floor((Math.imul(e,2654435769)>>>0)*360/2**32)}function Bt(i,e,t,s,r){let n=i.config?.devices??[],a=e?i.totals.cost:i.totals.energy,p=i.totals.elapsed??i.totals.duration,l=e?k:w,d=n.map(h=>{let[u,v,f,m,b,x,_,C]=i.devices[h.id]??ys;return{m:h,kwh:u,seconds:v,cost:f,unpriced:m,value:e?f:v?u:null,hp:e?_:b,hc:e?C:x}}).sort((h,u)=>(u.value??-1)-(h.value??-1)||u.kwh-h.kwh);return o`<section class="panel devices">
    <div class="between"><div><h2 class="row title">${$s}Appareils</h2><small>Déjà inclus dans le foyer</small></div>
      ${d.length?o`<div class="tabs" role="group" aria-label="Unité des appareils">
        <button aria-pressed=${e} @click=${()=>t(!0)}>€</button>
        <button aria-pressed=${!e} @click=${()=>t(!1)}>kWh</button></div>`:c}</div>
    ${d.length?c:o`<p class="quiet">Aucun appareil suivi dans le tableau de bord Énergie.</p>`}
    <div class="deviceList">${jt(d.slice(0,s?void 0:5),({m:h})=>h.id,({m:h,kwh:u,seconds:v,cost:f,value:m,unpriced:b,hp:x,hc:_})=>{let C=v>0&&v<p,S=v>0&&(f==null||C||b>0),M=x>0&&_>0&&x+_===m,R=a>0&&m!=null?Math.min(100,m/a*100):0,ue=M?R*x/m:R,se=h.parent?n.find(E=>E.id===h.parent)?.name??h.parent:"",A=o`<b><i aria-hidden="true"></i>${h.name}</b>`;return o`<div class="device" style="--device-hue:${xs(h.id)}">
        <div class="device-name">${p||v?o`<details class="device-detail">
          <summary>${A}</summary>
          <p>Couverture des relevés · ${I(v)} sur ${I(p)}${e&&v?" \xB7 "+w(u):""}</p>
          ${C||S?o`<p class="warn">${C?"Relev\xE9s partiels":""}${C&&S?" \xB7 ":""}${S?"Co\xFBt incomplet":""}</p>`:c}
          ${M?o`<p class="device-split"><span><i aria-hidden="true"></i>HP ${l(x)}</span>
            <span><i class="device-hc" aria-hidden="true"></i>HC ${l(_)}</span></p>`:c}</details>`:A}
          ${se?o`<small>Inclus dans ${se}</small>`:c}
          ${p&&!v?o`<small>Sans relevés</small>`:c}</div>
        <div class="track" aria-hidden="true"><i style="width:${ue}%"></i>
          ${M?o`<i class="device-hc" style="width:${R-ue}%"></i>`:c}</div>
        <div class="device-value"><b>${l(m)}</b></div>
      </div>`})}</div>
    ${d.length>5?o`<button class="link" aria-expanded=${s} @click=${r}>
      ${s?"R\xE9duire":"Voir les "+d.length+" appareils"}</button>`:c}
  </section>`}var Z=i=>new Date(i*1e3).toLocaleString("fr-FR",{timeZone:"Europe/Paris",dateStyle:"short",timeStyle:"short"}),Ge=(i,e)=>i===e?y(i):"Du "+y(i)+" au "+y(e);function Nt(i){return!i.ranges||i.ranges.length<=1?o`<span>${Ge(i.first,i.last)}</span>`:o`<details><summary>${Ge(i.first,i.last)} · ${i.days} jours reçus</summary>
    <ul class="list">${i.ranges.map(([e,t])=>o`<li>${Ge(e,t)}</li>`)}</ul></details>`}async function ws(i){return new Promise((e,t)=>{let s=new FileReader;s.onload=()=>e(String(s.result).split(",")[1]),s.onerror=()=>t(new Error),s.readAsDataURL(i)})}var Se=class{constructor(e,t){this.hass=e;this.update=t;this.checked=!1;this.error="";this.done=!1;this.working=""}async run(e,t){if(!this.working){this.error="",this.working=e,this.done=!1,this.update();try{await t()}catch(s){let r=s,n=r?.body??r,a=n?.error;this.error=a==="file"&&n.message?n.message:a==="meter_mismatch"?"Ce fichier correspond \xE0 un autre compteur. Aucun relev\xE9 import\xE9.":a==="expired"?"Cet aper\xE7u a expir\xE9. S\xE9lectionnez \xE0 nouveau le fichier.":a==="size"?"Choisissez un fichier de 8 Mio maximum.":"Impossible de traiter le fichier. V\xE9rifiez le format et la connexion."}finally{this.working="",this.update()}}}read(e){return this.run("Lecture du fichier\u2026",async()=>{if(this.checked=!1,this.preview=void 0,!e.size||e.size>8*1024*1024){this.error="Choisissez un fichier non vide de 8 Mio maximum.";return}this.preview=await this.hass.callApi("POST","eleconomy/file",{action:"file_preview",content:await ws(e)})})}apply(e){return this.run("Import en cours\u2026",async()=>{let t=this.preview;if(!t||!this.checked)return;let{remote:s,...r}=await this.hass.callApi("POST","eleconomy/panel",{action:"file_apply",preview:t.preview,confirmed:!0});e.csv=r,s&&(e.remote=s),this.preview=void 0,this.done=!0})}discard(){let e=this.preview;this.preview=void 0,this.error="",this.checked=!1,e&&this.hass.callApi("POST","eleconomy/panel",{action:"file_cancel",preview:e.preview}).catch(()=>{}),this.update()}get busy(){return!!this.working}render(e,t){let s=this.preview,r=e.csv,n=this.busy||t;return o`<section class="file-import fields" aria-label="Fichier Enedis">
      <div class="between"><div><h3>Fichier Enedis</h3>
        <small>Export de consommation · 8 Mio maximum</small></div>
        <button type="button" class="file-picker" ?disabled=${n}
          @click=${a=>a.currentTarget.nextElementSibling.click()}>
          ${s?"Changer de fichier":"Importer un CSV Enedis ou un XLSX"}</button>
        <input hidden type="file" aria-label="Choisir le fichier Enedis" accept=".csv,.xlsx"
          @change=${a=>{let p=a.target,l=p.files?.[0];p.value="",l&&this.read(l)}}></div>
      ${this.working?o`<small role="status">${this.working}</small>`:c}
      ${this.error?o`<p class="error" role="alert">${this.error}</p>`:c}
      ${s?o`<div class="preview fields">
        <h3>Aperçu avant import · ${s.format.toUpperCase()}</h3>
        <div class="between">${Nt(s)}<b>${w(s.energy)} lus</b></div>
        <small>${s.rows} mesure(s) retenue(s) · ${s.rejected} ligne(s) écartée(s)</small>
        ${s.rejected?o`<ul class="list">${Object.entries(s.reasons).map(([a,p])=>o`<li>${a}<b>${p}</b></li>`)}</ul>`:c}
        ${s.daily?o`<p class="warn">Totaux journaliers uniquement. Sans courbe Enedis complète, ces totaux remplacent les relevés locaux du jour. Aucune répartition HP/HC ni courbe horaire ne sera inventée. Le coût HP/HC restera incomplet.</p>`:o`<p>La courbe Enedis prime. Les relevés locaux ne complètent que les créneaux libres, sans découper de cumul.</p>`}
        ${s.identified?c:o`<small>Ce fichier ne précise pas le numéro du compteur. Vérifiez son origine.</small>`}
        <label class="check"><input type="checkbox" name="confirm-file" .checked=${this.checked}
          @change=${a=>{this.checked=a.target.checked,this.update()}}>
          Je confirme qu’il s’agit de la consommation de ${e.config.name}, hors production et injection.</label>
        <div class="between"><button ?disabled=${n} @click=${()=>this.discard()}>Annuler l’import</button>
          <button class="primary" ?disabled=${n||!this.checked} @click=${()=>this.apply(e)}>Valider l’import</button></div>
      </div>`:c}
      ${r?o`<div class="fields last-file" role="status">
        <b>${this.done?"Import termin\xE9":"Dernier import"} · ${r.format.toUpperCase()} · ${Z(r.at)}</b>
        ${Nt(r)}<small>${w(r.energy)} lus · ${r.rows} mesure(s) · ${r.rejected} ligne(s) écartée(s)
        ${r.daily?" \xB7 Totaux journaliers sans d\xE9tail horaire":""}</small>
      </div>`:c}
    </section>`}};var _s={day:"M7 2h11l-5 8h6L9 22l1-9H6Z",cycle:"M4 5h16v16H4Zm0 6h16M8 3v4m8-4v4",estimate:"M20 6H5a2 2 0 0 1 0-4h13v4M3 4v15a2 2 0 0 0 2 2h15V6m0 5h-5a2 2 0 0 0 0 4h5Z",year:"M4 5h16v16H4Zm0 6h16M8 3v4m8-4v4m-7 11 2-3 3 2 2-4"},ks={day:"Hier \xE0 la m\xEAme heure",cycle:"Cycle pr\xE9c\xE9dent au m\xEAme stade",estimate:"Co\xFBt du cycle pr\xE9c\xE9dent termin\xE9",year:"Ann\xE9e pr\xE9c\xE9dente au m\xEAme stade"},As={insufficient_reference:"Relev\xE9s ou tarifs insuffisants sur la p\xE9riode de r\xE9f\xE9rence.",insufficient_current:"Relev\xE9s ou tarifs insuffisants sur la p\xE9riode en cours.",insufficient_common:"Trop peu de jours comparables entre les deux p\xE9riodes."};function Vt({first:i,last:e,at:t}){return Ze(i,e)+(t?" \xE0 "+t:"")}function Xe({first:i,last:e}){return i===e?y(i):y(i)+" \u2013 "+y(e)}function Es(i,e){let t=Math.round(Math.abs(i)/1e4),s=t===0?"equal":i>0?"up":"down",r=s==="up"?"\u2197":s==="down"?"\u2198":"",n=s==="up"?"En hausse de ":s==="down"?"En baisse de ":"\xC9cart nul. ";return o`<span class="variation ${s}">
    <span>${r?o`<span aria-hidden="true">${r} </span>`:c}<span class="sr-only">${n}</span>${k(t*1e4)}</span>
    ${e?o`<span class="stage">au même stade</span>`:c}
  </span>`}var Me=(i,e)=>({amount:null,cost:null,subscription:null,incomplete:!1,first:i,last:e,comparison:null});function Ft(i,e){let t=i.config?.cycle_day??1,s=W(i.today,t),r=W(U(s.first,-1),t),n=i.overview?.cycle.previous_amount,a=i.overview?.cycle.previous_missing,p={day:"Aujourd\u2019hui",cycle:"Cycle en cours",estimate:"Estimation fin de cycle",year:"D\xE9penses "+i.today.slice(0,4)},{day:l=Me(i.today,i.today),cycle:d=Me(s.first,s.last),estimate:h={...Me(s.first,s.last),amount:i.estimate.amount},year:u=Me(i.today.slice(0,4)+"-01-01",i.today)}=i.overview??{},v={day:l,cycle:d,estimate:h,year:u};return o`<section class="overview" aria-label="Dépenses du foyer" data-ready>
    ${["day","cycle","estimate","year"].map(f=>{let m=v[f],b=m.amount!=null?m.comparison:null,x=b?.comparable_days,_=!b&&m.comparison_status?f==="cycle"&&n!=null&&m.comparison_status==="insufficient_reference"?"Pas encore assez de relev\xE9s comparables au m\xEAme stade.":As[m.comparison_status]:null,C=m.cost!=null||m.subscription!=null,S=f==="day"&&i.spending_yesterday!=null?"Hier, journ\xE9e enti\xE8re \xB7 "+k(i.spending_yesterday):f==="cycle"&&n!=null?"Pr\xE9c\xE9dent cl\xF4tur\xE9 \xB7 "+k(n):f==="estimate"?"Cl\xF4ture le "+y(m.last,{day:"numeric",month:"short"}):null;return o`<article class="panel overview-card" data-card=${f}>
        <h2>${X`<svg viewBox="0 0 24 24" fill="none" stroke="currentColor"
          stroke-width="1.85" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d=${_s[f]} /></svg>`}
          ${p[f]}</h2>
        <div class="reading">
          ${f==="estimate"&&m.amount==null?o`<strong class="metric-unavailable">Données insuffisantes</strong>`:o`<strong class="amount">${k(m.amount)}</strong>`}
          ${b?Es(b.delta,f==="cycle"):c}
        </div>
        ${S?o`<p class="card-context">${S}</p>`:c}
        <details class="overview-detail">
          <summary aria-label=${"D\xE9tails \xB7 "+p[f]}>
            <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"
              stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="m6 9 6 6 6-6"/></svg>
          </summary>
          <p class="dates">${Xe(m)}</p>
          ${f==="cycle"?o`<p>Dépenses au ${y(i.today)}</p>`:c}
          ${C?o`<p>Énergie ${k(m.cost)} · Abonnement ${k(m.subscription)}</p>`:c}
          ${f!=="estimate"&&m.cost==null?o`<p>${m.subscription!=null?"Abonnement seul":"Montant indisponible"}</p>`:c}
          ${m.incomplete&&m.amount!=null?o`<p>Les relevés ou les tarifs sont incomplets.</p>`:c}
          ${b?o`<p class="reference">${ks[f]}${x!=null?" \xB7 sur "+x+(x===1?" jour comparable":" jours comparables"):c}
            <br>${Xe(b)}${b.at?" \xE0 "+b.at:c}</p>`:c}
          ${_?o`<p>${_}</p>`:c}
          ${f==="cycle"?o`<p>Cycle précédent · ${Xe(r)}<br>
            ${n!=null?"Total cl\xF4tur\xE9, abonnement inclus.":a==="readings"?"Total indisponible. Les relev\xE9s sont incomplets.":a==="price"?"Total indisponible. Les tarifs ne permettent pas de valoriser tout le cycle.":"Total en attente de la prochaine actualisation."}</p>`:c}
          ${f==="estimate"?o`<p>${i.estimate.days===1?"1 journ\xE9e compl\xE8te et valoris\xE9e":i.estimate.days+" journ\xE9es compl\xE8tes et valoris\xE9es"}.
            ${m.amount==null?"Il faut au moins deux journ\xE9es et un contrat couvrant tout le cycle.":"Le co\xFBt moyen de l\u2019\xE9nergie par jour est projet\xE9 sur le cycle. L\u2019abonnement est compt\xE9 une seule fois et le total couvre au moins les d\xE9penses d\xE9j\xE0 connues."}</p>`:c}
          ${f==="cycle"?e:c}
        </details>
      </article>`})}
  </section>`}var Wt=Le`
:host{display:block;height:100%;overflow:auto;font:15px/1.45 var(--ha-font-family-body,system-ui,sans-serif);font-variant-numeric:tabular-nums;container-type:inline-size}
*{box-sizing:border-box}main{--bg:#f4f7fa;--card:#fff;--line:#dce4ec;--text:#142639;--muted:#51687b;--accent:#007c75;--tint:#d9f4f1;--blue:#497fd4;--fee:#98a6ba;--amber:#9b5200;--shadow:0 2px 6px #24364e05;min-height:100%;background:var(--bg);color:var(--text);padding:0 max(22px,calc((100% - 1370px)/2)) 45px;color-scheme:light}
main.dark{--bg:#090f15;--card:#111c27;--line:#293846;--text:#e5edf5;--muted:#abc0d2;--accent:#4cd7c9;--tint:#123c40;--blue:#5789d7;--fee:#a0a9b8;--amber:#f6bf66;color-scheme:dark}
h1,h2,h3,p{margin:0}h1{font-size:clamp(23px,3cqi,31px);letter-spacing:-.7px}h2{font-size:17px;letter-spacing:-.2px}h3{font-size:15px}p{line-height:1.55}small,.quiet{color:var(--muted);font-size:13px}
button,input,select,a.cta{font:inherit;color:inherit;min-width:0;max-width:100%;padding:9px 13px;border:1px solid var(--line);border-radius:10px;background:var(--card);line-height:1.25;min-height:41px}
button,a.cta,summary,select{cursor:pointer}button,a.cta{display:inline-flex;align-items:center;justify-content:center;gap:7px;font-size:14px;font-weight:580;text-decoration:none}
button:hover,a.cta:hover,summary:hover{color:var(--accent);border-color:var(--accent)}button:disabled{opacity:.42;cursor:default}
button.primary,a.primary{background:#007c75;color:#fff;border-color:#007c75;font-weight:680}
.dark button.primary,.dark a.primary{background:var(--accent);color:#082925;border-color:transparent}
button.plain{background:none;border-color:transparent;padding-inline:5px}
button.link{color:var(--accent);background:none;border:none;padding:0;min-height:24px;text-decoration:underline;text-underline-offset:3px}
:focus-visible{outline:2px solid var(--accent);outline-offset:3px}
svg{width:20px;height:20px;flex-shrink:0;display:block}button.square{padding:9px}
header,.row,.between,.cluster,.notice,.live,.fieldline{display:flex;align-items:center;gap:10px}
header,.between{justify-content:space-between}header{padding:21px 0 23px;flex-wrap:wrap}
.brand{width:161px;display:block}.cluster,.between,.notice{flex-wrap:wrap}.cluster{gap:7px}.live{font-size:14px;font-weight:620}.live i,.dot{display:inline-block;width:8px;height:8px;border-radius:50%;background:var(--accent)}
.tag{font-size:12px;padding:4px 9px;border-radius:8px;color:var(--accent);background:var(--tint);font-weight:620}
.panel{padding:21px 23px;background:var(--card);border-radius:17px;border:1px solid var(--line);box-shadow:var(--shadow);min-width:0}
.flow{display:grid;gap:18px}.setup{max-width:825px;margin:4px auto;gap:14px}.setup .fields{gap:12px}.setup .panel{padding-block:17px}.setup h1+p,.setup h2+p{margin-top:5px;color:var(--muted)}
.setup h2,.overview-card h2,.row.title{display:flex;align-items:center;gap:9px}.step{display:grid;place-items:center;width:25px;height:25px;background:var(--tint);color:var(--accent);font-size:14px;border-radius:50%}
.columns{display:grid;gap:16px;grid-template-columns:repeat(2,minmax(0,1fr))}
.fields{display:grid;gap:14px}.fields label{display:grid;min-width:0;gap:6px;align-content:start;color:var(--muted);font-size:13px;font-weight:550;overflow-wrap:anywhere}
.fields input,.fields select{width:100%;color:var(--text);font-size:15px;font-weight:450}
.cycle-day input{max-width:92px}
.fields label.check{display:flex;align-items:flex-start;gap:9px;font-size:14px;color:var(--text);cursor:pointer}
.fields input[type=checkbox]{width:17px;min-height:17px;margin:2px 0 0;accent-color:var(--accent);flex-shrink:0}
.slot{display:flex;align-items:center;gap:9px}.slot input{max-width:140px}.slot span{font-size:13px;color:var(--muted)}
.divider{height:1px;background:var(--line);margin:2px 0}.notice{font-size:14px;min-width:0;color:var(--muted)}
.notice .progressLabel+.progressLabel:before{content:'·';padding-right:7px}.warn,.error{color:var(--amber)}.error{padding:12px;background:color-mix(in srgb,var(--amber) 9%,var(--card));border-radius:8px}
.tabs{display:inline-flex;padding:4px;border-radius:12px;background:var(--card);border:1px solid var(--line);gap:2px}
.tabs button{background:transparent;min-height:35px;padding:7px 14px;border:0;border-radius:8px}
.tabs button[aria-pressed=true]{background:var(--tint);color:var(--accent)}
.period{margin-bottom:8px}.calendar{position:relative;display:grid;place-items:center;min-height:40px;padding:5px;font-weight:650;font-size:15px;text-align:center;min-width:160px}
.calendar input{opacity:0;cursor:pointer;position:absolute;inset:0;width:100%;height:100%}.calendar input::-webkit-calendar-picker-indicator{position:absolute;inset:0;width:100%;height:100%;cursor:pointer}.calendar:focus-within{outline:2px solid var(--accent)}
.overview{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:12px}
.overview:has(.overview-detail[open]){align-items:start}
.overview-card{position:relative;padding:15px 16px;overflow-wrap:anywhere}
.overview-card h2{padding-right:38px;font-size:16px;line-height:1.25}
.overview-card svg,.title svg{color:var(--accent)}
.reading{container-type:inline-size;display:flex;flex-wrap:wrap;align-items:center;gap:3px 8px;margin-top:8px}
.amount{font-size:clamp(23px,var(--amount-size,12cqi),36px);letter-spacing:-.04em;font-weight:720;line-height:1.2}
.metric-unavailable{font-size:16px;color:var(--muted);padding-block:3px}
.variation{display:inline-flex;flex-direction:column;align-items:center;padding:3px 6px;border-radius:6px;font-size:12px;line-height:1.25;font-weight:650;white-space:nowrap}
.stage{font-size:11px;font-weight:500}
.variation.up{color:#94372d;background:#fbe8e2}.variation.down{color:#086641;background:#dff3ea}
.dark .variation.up{color:#ffd2c6;background:#4b282b}.dark .variation.down{color:#a7e8cd;background:#183c37}
.variation.equal{color:var(--muted);background:var(--bg)}
.sr-only{position:absolute;width:1px;height:1px;overflow:hidden;clip-path:inset(50%);white-space:nowrap}
.card-context,.overview-detail p{color:var(--muted);font-size:13px;margin-top:4px}
.overview-detail summary{position:absolute;top:5px;right:5px;display:grid;place-items:center;list-style:none;width:40px;height:40px;padding:0;border-radius:12px}
.overview-detail summary::-webkit-details-marker{display:none}
.overview-detail summary:hover,.overview-detail summary:focus-visible,.overview-detail[open] summary{background:var(--tint)}
.overview-detail[open] summary svg{transform:rotate(180deg)}
.overview-detail .dates{margin-top:12px;border-top:1px solid var(--line);padding-top:10px;font-weight:600;color:var(--text)}
.overview-detail .reference{margin-top:8px}
.period-comparison{margin-top:6px}.period-comparison button{font-size:12px}
.history-title{margin:17px 0 7px}.history-totals{display:flex;flex-wrap:wrap;align-items:center;gap:3px 7px;color:var(--muted);font-size:13px}
.history-totals b{color:var(--text)}.history-totals span{margin-inline-start:.5em}
.status{margin:8px 0 12px;font-size:14px;color:var(--muted)}.status .notice{gap:7px}
summary{font-weight:600;min-height:27px;color:var(--accent);padding-block:3px}.details{margin-top:12px;font-size:14px}.details>div+div{margin-top:12px}.details li{margin:4px 0}
.list{margin:0;padding:0;list-style:none;overflow-wrap:anywhere}.list li,.line{display:flex;align-items:center;justify-content:space-between;gap:9px;padding:8px 0;border-bottom:1px solid var(--line);flex-wrap:wrap}.list li:last-child{border:0}
.chart{margin-bottom:18px;--hc:#17a999;--base:#8869b2;--unallocated:repeating-linear-gradient(135deg,var(--muted) 0 1px,var(--line) 1px 3px)}
.legend{display:flex;align-items:center;justify-content:center;gap:5px 15px;color:var(--muted);font-size:13px;flex-wrap:wrap}
.legend i{display:inline-block;width:10px;height:10px;border-radius:3px;background:var(--blue);margin-right:5px}
.chart .hc{background:var(--hc)}.chart .base{background:var(--base)}.chart .sub{background:var(--fee)}
.chart .unallocated{background:var(--unallocated)}.legend .void{border:1px dashed var(--muted);background:none}
.plot{--plot-height:171px;--plot-label:22px;--plot-tick:24px;margin:14px 0 10px;display:grid;
  grid-template-columns:auto minmax(0,1fr);gap:12px;font-size:12px;color:var(--muted)}
.axis{display:flex;flex-direction:column;justify-content:space-between;text-align:right;line-height:1;
  margin-top:calc(var(--plot-label) - .5em);height:calc(var(--plot-height) + 1em)}
.plot-scroll{min-width:0;overflow-x:auto;scrollbar-width:thin;padding-block:var(--plot-label) var(--plot-tick)}
.chart-navigation{display:flex;align-items:center;justify-content:space-between;font-size:12px;color:var(--muted);gap:10px;margin-bottom:12px}
.chart-navigation button{min-width:42px}
.bars{height:var(--plot-height);display:flex;gap:clamp(2px,.4cqi,7px);align-items:stretch;
  background:repeating-linear-gradient(to top,var(--line) 0 1px,transparent 1px 25%);border-top:1px solid var(--line)}
.bars button{position:relative;flex:1;min-height:0;margin:0;padding:0;border:0;border-radius:4px;display:flex;
  flex-direction:column-reverse;justify-content:flex-start;align-items:center;gap:0;background:none;color:var(--muted);font-size:12px}
.bars button:hover,.bars button.selected{background:color-mix(in srgb,var(--accent) 11%,transparent)}
.bars button:focus-visible{outline-offset:-2px}
.bars .segment,.bars .hole{width:100%;max-width:66px;display:block;flex-shrink:0}
.bars .hp{background:var(--blue)}.bars .top{border-radius:4px 4px 0 0}
.bars .hole{position:absolute;bottom:0;height:4px;border:1px dashed var(--muted);border-radius:2px}
.bars em,.bar-value{position:absolute;white-space:nowrap;font-style:normal;pointer-events:none}
.bars em{top:calc(100% + 7px)}.bar-value{color:var(--text);font-size:11px;line-height:1;font-weight:630;z-index:1}
.bars button:first-child:not(:last-child) :is(em,.bar-value){left:0}.bars button:last-child:not(:first-child) :is(em,.bar-value){right:0}
.barinfo{color:var(--muted);font-size:13px;min-height:23px;text-align:center;margin-top:9px}.barinfo b{color:var(--text)}
.barinfo span+span,.device-split span+span{margin-inline-start:10px}
.deviceList{margin-top:12px}.devices .quiet{margin-top:8px}
.device{--device-color:hsl(var(--device-hue) 58% 47%);--device-light:hsl(var(--device-hue) 61% 68%);
  display:grid;grid-template-columns:minmax(0,1fr) minmax(70px,1.1fr) minmax(90px,auto);
  align-items:center;gap:4px 14px;padding:9px 0}.device+.device{border-top:1px solid var(--line)}
.device-name{overflow-wrap:anywhere}.device-name b,.device-value b{font-weight:620}.device-name i,.device-split i{
  display:inline-block;width:9px;height:9px;border-radius:50%;margin-right:6px;background:var(--device-color)}
.device-value{text-align:right}.device small{display:block}
.device .track{display:flex;background:var(--line);height:8px;border-radius:8px;overflow:hidden}
.device .track i{display:block;height:100%;background:var(--device-color)}.device i.device-hc{background:var(--device-light)}
.device-detail p{color:var(--muted);font-size:12px}.device-detail p.warn{color:var(--amber)}
.device-detail summary{min-height:24px;color:var(--text);padding:0}
.device-detail summary::marker{font-size:.77em;color:var(--muted)}
.device-detail summary:hover,.device-detail summary:focus-visible{color:var(--accent)}
.setup.back button{color:var(--accent)}.setup.back{margin-bottom:10px}
.file-import .preview{padding:16px;border:1px solid var(--line);background:var(--bg);border-radius:12px}
.file-import .last-file{gap:4px;padding-left:12px;border-left:3px solid var(--accent);font-size:14px}
.file-import input[hidden]{display:none}
.file-picker{color:var(--accent);border-color:var(--accent)}
.connect{max-width:670px;margin:18px auto}.connect a{color:var(--accent)}progress{width:100%;accent-color:var(--accent);height:12px}.spin{margin:16vh auto;text-align:center}
@container(max-width:980px){.overview{grid-template-columns:repeat(2,minmax(0,1fr))}}
@container(980px < width <= 1180px){.overview-card{padding-inline:10px}.overview-card h2{font-size:14px;gap:4px}.overview-card h2 svg{width:16px;height:16px}}
@container(max-width:790px){.period{gap:12px}.period>.cluster{width:100%;justify-content:space-between}.panel{padding:17px}.overview-card{padding:14px 12px}.chart .between{gap:7px}.brand{width:143px}.tabs button{padding-inline:11px}}
@container(max-width:590px){main{padding:0 12px 30px}.columns{grid-template-columns:1fr}.overview{gap:9px}.overview-card h2{font-size:14px;gap:5px}.overview-card h2 svg{width:16px;height:16px}.file-picker{width:100%}
.notice .progressLabel+.progressLabel:before{display:none}.notice [data-enedis-compact]{flex-basis:100%}
header{padding:15px 0;gap:9px}.brand{width:123px}.hideSmall{display:none}.live{font-size:12px;gap:5px}.tag{font-size:11px}.tabs.periods{display:grid;width:100%;grid-template-columns:repeat(4,1fr)}.periods button{padding-inline:5px}
.calendar{min-width:0;flex:1;font-size:13px}.period .cluster{gap:4px}.period button.square{padding:7px}.chart h2{font-size:15px}.chart{padding-inline:12px}.plot{--plot-height:146px;gap:7px}.bars button,.axis{font-size:10px}.device{grid-template-columns:minmax(0,1fr) auto;gap:5px}.device .track{grid-row:2;grid-column:1/-1}.flow{gap:13px}.setup{margin-top:6px}.setup .primary{width:100%}.fields input,.fields select{font-size:16px}.panel{border-radius:14px}.barinfo{min-height:42px}}
@container(max-width:510px){.overview{grid-template-columns:1fr}.overview-card{padding:10px 12px;--amount-size:min(9cqi,30px)}.reading{margin-top:5px}.overview-detail summary{top:0;right:2px}}
@container(max-width:355px){.tabs button{padding-inline:5px}.periods button{font-size:12px}.chart h2{font-size:14px}}
`;var Cs={settings:"M4 6h7m4 0h5M4 12h1m4 0h11M4 18h10m4 0h2M11 4v4m-6 2v4m9 2v4",left:"M15 5l-7 7 7 7",right:"M9 5l7 7-7 7",menu:"M3 5h18M3 12h18M3 19h18",calendar:"M4 5h16v16H4Zm4-3v6m8-6v6M4 11h16m-11 5h6"},de=i=>X`<svg viewBox="0 0 24 24" fill="none" stroke="currentColor"
  stroke-width="1.85" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d=${Cs[i]} /></svg>`,Ke={meter:"Choisissez des capteurs compatibles et disponibles.",contracts:"V\xE9rifiez les tarifs et les dates d\u2019effet. Une seule version par date est possible.",date:"Renseignez la date d\u2019effet de chaque tarif.",price:"V\xE9rifiez les prix et l\u2019abonnement TTC.",slots:"V\xE9rifiez les plages d\u2019heures creuses.",time:"Renseignez une heure de d\xE9but et de fin.",overlap:"Deux plages d\u2019heures creuses se chevauchent.",consent:"Confirmez votre autorisation.",disconnect:"D\xE9connectez Enedis avant de changer de compteur.",switch:"Confirmez le changement de compteur.",meter_mismatch:"Ce PRM ne correspond pas au compteur d\xE9j\xE0 associ\xE9.",admin:"Un compte administrateur Home Assistant est n\xE9cessaire.",invalid:"V\xE9rifiez les informations saisies.",range:"Cette p\xE9riode n\u2019est pas disponible.",cycle_day:"Choisissez un jour de d\xE9but du cycle entre 1 et 31.",client_required:"Saisissez le Client ID depuis les param\xE8tres API de MyElectricalData.",secret_required:"Saisissez votre secret client MyElectricalData.",identity:"MyElectricalData refuse les identifiants. V\xE9rifiez le Client ID et saisissez le secret client actuel.",enedis_consent:"Renouvelez le consentement Enedis dans MyElectricalData, puis relancez la lecture ici.",forbidden:"V\xE9rifiez que le PRM est actif et associ\xE9 \xE0 ce compte dans le portail MyElectricalData.",temporary:"La passerelle est temporairement injoignable. R\xE9essayez plus tard.",limited:"La passerelle reporte la demande \xE0 cause d\u2019une limite de lecture.",unavailable:"Les relev\xE9s Enedis ne sont pas encore disponibles."},Re={done:"Termin\xE9",reading:"Lecture en cours",running:"Import en cours",reauth:"Connexion \xE0 v\xE9rifier",forbidden:"Acc\xE8s au PRM refus\xE9",client_required:"Client ID requis",secret_required:"Secret client requis",identity:"Identifiants refus\xE9s",enedis_consent:"Consentement \xE0 renouveler",unavailable:"Relev\xE9s indisponibles",partial:"Relev\xE9s partiels",waiting:"En attente du prochain cr\xE9neau",error:"Lecture interrompue \xB7 reprise automatique",interrupted:"Lecture interrompue \xB7 reprise pr\xE9vue",invalid_payload:"R\xE9ponse non reconnue",limited:"Quota atteint",temporary:"Service indisponible",unexpected_status:"R\xE9ponse inattendue",off:"D\xE9connect\xE9"},Ss={catchup:"Le rattrapage reprend sur les jours encore incomplets.",partial:"Une partie des relev\xE9s demand\xE9s a \xE9t\xE9 re\xE7ue.",empty:"Aucun relev\xE9 exploitable re\xE7u pour ce lot.",unavailable:"La passerelle n\u2019a pas encore les relev\xE9s demand\xE9s.",limited:"La passerelle a demand\xE9 d\u2019attendre avant la prochaine lecture.",temporary:"La passerelle est temporairement injoignable.",interrupted:"La derni\xE8re lecture a \xE9t\xE9 interrompue."},Zt={reauth:"V\xE9rifier la connexion MyElectricalData",client_required:"Compl\xE9ter la connexion MyElectricalData",secret_required:"Compl\xE9ter la connexion MyElectricalData",identity:"V\xE9rifier les identifiants MyElectricalData",forbidden:"V\xE9rifier le compteur MyElectricalData",enedis_consent:"Reprendre apr\xE8s consentement"},Ms={reading:"Une lecture Enedis est d\xE9j\xE0 en cours.",complete:"Les relev\xE9s Enedis de la veille ont \xE9t\xE9 re\xE7us.",partial:"Une partie des relev\xE9s Enedis de la veille a \xE9t\xE9 re\xE7ue.",wait:"La prochaine tentative de lecture est d\xE9j\xE0 pr\xE9vue.",already_complete:"Les relev\xE9s Enedis de la veille sont d\xE9j\xE0 complets.",not_connected:"Autorisez Enedis pour r\xE9cup\xE9rer les relev\xE9s.",invalid_payload:"La passerelle a transmis une r\xE9ponse non reconnue."},Rs=new Set(["limited","wait","partial","unavailable","temporary","invalid_payload"]);function ee(i){return Zt[i.state??""]??Zt[i.reason??""]}function Ts(i,e){if(ee(i)||i.state==="reading"||i.state==="error")return Re[i.state??""]??Re[i.reason??""];if(!i.recent)return"V\xE9rification des 7 derniers jours";let t=i.recent.total-i.recent.complete,s=t?(t===1?"1 jour":t+" jours")+" \xE0 compl\xE9ter":i.recent.total+" jours complets";if(!i.next||i.reason==="morning")return s;let r=Z(i.next);return s+" \xB7 reprise "+(r.startsWith(y(e,{dateStyle:"short"}))?"\xE0 "+D(i.next):"le "+r)}function Qe(i){let e=i;return e?.body?.error??e?.error??""}var Ds={reset:"Rupture d\u2019index",gap:"Cr\xE9neaux de 5 min sans relev\xE9s",missing_statistics:"Statistiques absentes",unsupported_statistics:"Unit\xE9 ou statistique incompatible",invalid_statistics:"Statistiques invalides",index_jump:"\xC9cart entre index et somme",absent:"Aucun relev\xE9 re\xE7u",estimated:"Estimations \xE9cart\xE9es",unqualified:"Qualit\xE9 de mesure non pr\xE9cis\xE9e"},Te=class extends q{constructor(){super(...arguments);this.narrow=!1;this.error="";this.busy=!1;this.connecting=!1;this.remoteBack=!1;this.manualReadStatus="";this.editClient=!1;this.editSecret=!1;this.period="Jour";this.anchor="";this.euro=!0;this.selected=-1;this.details=!1;this.more=!1;this.devicesEuro=!0;this.timer=0;this.seq=0;this.size=900;this.observer=new ResizeObserver(([t])=>{this.size=t.contentRect.width,this.requestUpdate()});this.opening=!1;this.follow=!0;this.chartView=""}static{this.styles=Wt}static{this.properties={narrow:{type:Boolean}}}updated(){let t=this.renderRoot.querySelector(".plot-scroll");if(!t){this.chartView="";return}let s=t.querySelector("button.selected"),r=[this.period,this.report?.days[0]?.[0],t.clientWidth,t.scrollWidth].join("/");if(r!==this.chartView)if(this.chartView=r,s&&t.scrollWidth>t.clientWidth){let n=s.getBoundingClientRect();t.scrollLeft+=n.left-t.getBoundingClientRect().left+(n.width-t.clientWidth)/2}else t.scrollLeft=0}set hass(t){let s=!this.hostApi,r=this.report?.config?.power,n=this.hostApi;this.hostApi=t,s&&this.isConnected&&this.load(),(s||n?.themes?.darkMode!==t.themes?.darkMode||r&&n?.states[r]!==t.states[r])&&this.requestUpdate()}get hass(){return this.hostApi}connectedCallback(){super.connectedCallback(),this.observer.observe(this),this.hostApi&&this.load()}disconnectedCallback(){super.disconnectedCallback(),this.file?.discard(),this.file=void 0,this.seq++,window.clearTimeout(this.timer),this.observer.disconnect(),this.opening=!1}api(t,s={}){return this.hass.callApi("POST","eleconomy/panel",{action:t,...s})}fail(t){this.error=Ke[Qe(t)]??"Lecture impossible. V\xE9rifiez la connexion puis r\xE9essayez.";let s=t,r=s?.body?.retry_after??s?.retry_after;typeof r=="number"&&Number.isFinite(r)&&r>0&&(this.error+=" Nouvel essai possible le "+Z(Math.floor(Date.now()/1e3)+r)+".")}top(){this.scrollTop=0,this.requestUpdate()}async load(){if(this.draft||this.connecting||!this.isConnected)return;let t=++this.seq;this.opening=!0,window.clearTimeout(this.timer);try{let s=this.report,r=s&&this.anchor?St(this.anchor,this.period,s.today,s.earliest,s.config?.cycle_day??1):{},n=await this.api("open",r);if(t!==this.seq)return;if(this.error="",(s?.revision!==n.revision||s?.today!==n.today)&&(this.periodCheck=void 0),this.report=n,!n.config)this.draft=new ce(n.catalog,null,()=>this.requestUpdate());else if((!this.anchor||this.follow&&s?.today!==n.today)&&(this.anchor=n.today,n.days.at(-1)?.[0]!==this.anchor)){this.load();return}}catch(s){t===this.seq&&this.fail(s)}finally{if(t===this.seq){this.opening=!1,this.requestUpdate();let s=["running","reading"].some(r=>r===this.report?.local.state||r===this.report?.remote.state);!this.draft&&!this.connecting&&this.isConnected&&(this.timer=window.setTimeout(()=>{this.load()},s?1800:3e4))}}}async change(t){if(!this.busy){this.busy=!0,this.error="",this.seq++,window.clearTimeout(this.timer),this.requestUpdate();try{await t()}catch(s){this.fail(s)}finally{this.busy=!1,this.requestUpdate()}}}home(){if(!this.file?.busy)return this.file?.discard(),this.file=void 0,this.manualReadStatus="",this.connecting=!1,this.gateway=void 0,this.draft=void 0,this.error="",this.top(),this.load()}settings(){return this.change(async()=>{let t=await this.api("settings");this.report={...this.report,...t},this.draft=new ce(t.catalog,t.config,()=>this.requestUpdate()),this.file=new Se(this.hass,()=>this.requestUpdate()),this.top()})}save(){if(!this.file?.busy)return this.change(async()=>{let t=this.draft.payload;await this.api("save",{form:t}),this.report?.config&&(this.report.config={...this.report.config,cycle_day:t.cycle_day}),this.details=!1,this.periodCheck=void 0,await this.home()})}remote(){if(!(this.busy||this.file?.busy))return this.remoteBack=!!this.draft,this.connecting=!0,this.gateway=void 0,this.editClient=!1,this.editSecret=this.report?.remote.state==="identity",this.top(),this.loadGateway()}loadGateway(){return this.change(async()=>{this.gateway=this.report?.demo?{meter_saved:!1,client_saved:!1,secret_saved:!1}:await this.api("gateway_settings")})}readEnedisNow(){let t=this.report;if(!(!t?.remote.enabled||ee(t.remote)||this.file?.busy||this.draft?.changedMeter))return this.change(async()=>{this.manualReadStatus="Lecture Enedis de la veille en cours\u2026";try{let{outcome:s,next:r,remote:n}=await this.api("enedis_now");this.report={...t,remote:n},this.manualReadStatus=Ms[s]??Ke[s]??"Lecture Enedis impossible. R\xE9essayez plus tard.",Rs.has(s)&&r&&Number.isFinite(r)&&(this.manualReadStatus+=" Nouvel essai possible le "+Z(r)+".")}catch(s){this.manualReadStatus=Ke[Qe(s)]??"Lecture Enedis impossible. R\xE9essayez plus tard."}})}leaveGateway(){this.remoteBack?(this.connecting=!1,this.gateway=void 0,this.error="",this.top()):this.home()}authorize(t){if(t.preventDefault(),this.busy||!this.gateway)return;let s=t.currentTarget,r=new FormData(s),n={consent:r.get("consent")==="on"};for(let p of["meter","client_id","client_secret"]){let l=r.get(p);typeof l=="string"&&l.trim()&&(n[p]=l.trim())}this.report?.demo&&Object.assign(n,{meter:"00000000000000",client_id:"demo-client",client_secret:"demo"});let a=s.elements.namedItem("client_secret");return a&&(a.value=""),this.change(async()=>{try{await this.api("connect",n)}catch(p){let l=Qe(p);throw(l==="identity"||l==="secret_required")&&(this.editSecret=!0),l==="client_required"&&(this.editClient=!0),p}await this.home()})}go(t,s=this.period){let r=this.report;this.anchor=t>r.today?r.today:t<r.earliest?r.earliest:t,this.period=s,this.selected=-1,this.details=!1,this.follow=this.anchor===r.today,this.periodCheck=void 0,this.load(),this.requestUpdate()}async comparePeriod(){if(this.period!=="Semaine"&&this.period!=="Ann\xE9e"||this.periodCheck?.pending||this.opening)return;let t={pending:!0,failed:!1,comparison:null};this.periodCheck=t,this.requestUpdate();try{let s=await this.api("comparison",{period:this.period,anchor:this.anchor});t.comparison=s.comparison}catch{t.failed=!0}finally{t.pending=!1,this.periodCheck===t&&this.requestUpdate()}}comparisonDetail(){let t=this.period;if(t!=="Semaine"&&t!=="Ann\xE9e")return c;let s=this.periodCheck,r=s?.comparison,n=t==="Semaine"?"la semaine affich\xE9e":"l\u2019ann\xE9e affich\xE9e",a=t==="Semaine"?"la semaine pr\xE9c\xE9dente":"l\u2019ann\xE9e pr\xE9c\xE9dente";return o`<div class="period-comparison">
      <button class="link" ?disabled=${s?.pending||this.opening}
        @click=${this.comparePeriod}>Comparer ${n}</button>
      ${s?o`<p aria-live="polite">${s.pending?"Comparaison en cours\u2026":s.failed?"Comparaison indisponible. R\xE9essayez.":r?o`${Math.abs(r.delta)<5e3?"\xC9cart nul":k(Math.abs(r.delta))+(r.delta>0?" de plus":" de moins")}
          par rapport à ${a}. Référence · ${Vt(r)}`:"Couverture insuffisante pour comparer ces p\xE9riodes."}</p>`:c}
    </div>`}live(){let t=this.report?.config?.power;if(!t)return c;let s=this.hass.states[t],r=s?.attributes.unit_of_measurement,n=Number(s?.state)*(r==="kW"?1e3:1),a=Number.isFinite(n)&&["kW","W"].includes(r);return o`<span class="live" title="Puissance en direct">${a?o`<i></i> ${Et(n)} W`:"Direct indisponible"}</span>`}remoteForm(){let t=this.report.demo,s=this.gateway;if(!s)return o`<section class="connect flow" aria-label="Connexion MyElectricalData">
      <h1>Connexion MyElectricalData</h1>
      ${this.error?o`<p class="error" role="alert">${this.error}</p>`:o`<p class="quiet" role="status">Vérification des identifiants enregistrés…</p>`}
      <div class="between"><button type="button" ?disabled=${this.busy} @click=${this.leaveGateway}>Retour</button>
        ${this.error?o`<button class="primary" type="button" ?disabled=${this.busy} @click=${this.loadGateway}>Réessayer</button>`:c}</div>
    </section>`;let r=!s.client_saved||this.editClient,n=!s.secret_saved||this.editSecret,a=s.meter_saved&&!r&&!n;return o`<form class="connect flow" @submit=${this.authorize}>
      <h1>Connexion MyElectricalData</h1>
      <section class="panel fields">
        ${t?o`<p>Simulation locale sur une courbe fictive. Aucune connexion externe et aucun identifiant à saisir.</p>`:o`<p>Vérifiez que le consentement Enedis est actif sur le portail MyElectricalData V2. Le Client ID et le secret client se trouvent dans ses paramètres API.</p>
         <a href="https://www.v2.myelectricaldata.fr/" target="_blank" rel="noopener noreferrer" referrerpolicy="no-referrer">Autoriser sur MyElectricalData ↗</a>
         ${s.meter_saved?o`<p class="quiet">PRM du compteur déjà enregistré.</p>`:o`<label>PRM du compteur · 14 chiffres<input type="password" name="meter" autocomplete="off" inputmode="numeric" pattern="[0-9]{14}" maxlength="14" required ?disabled=${this.busy}></label>`}
         ${s.client_saved?o`<div class="between"><small>Client ID enregistré.</small>
           <button class="link" type="button" aria-expanded=${r} ?disabled=${this.busy}
             @click=${()=>{this.editClient=!this.editClient,this.requestUpdate()}}>${r?"Garder le Client ID enregistr\xE9":"Modifier le Client ID"}</button></div>`:c}
         ${r?o`<label>Client ID MyElectricalData<input type="text" name="client_id" autocomplete="off" autocapitalize="off" spellcheck="false" maxlength="256" required ?disabled=${this.busy}></label>`:c}
         ${s.secret_saved?o`<div class="between"><small>Secret client conservé dans Home Assistant.</small>
           <button class="link" type="button" aria-expanded=${n} ?disabled=${this.busy}
             @click=${()=>{this.editSecret=!this.editSecret,this.requestUpdate()}}>${n?"Garder le secret enregistr\xE9":"Remplacer le secret"}</button></div>`:c}
         ${n?o`<label>${s.secret_saved?"Secret client de remplacement":"Secret client MyElectricalData"}<input type="password" name="client_secret" autocomplete="new-password" maxlength="4096" required ?disabled=${this.busy}></label>`:c}`}
        <p class="quiet">Les relevés de la veille sont prioritaires le matin. L’historique ancien reprend en arrière-plan selon les disponibilités de la passerelle.</p>
        <label class="check"><input type="checkbox" name="consent" required>
          ${t?"J\u2019autorise la simulation sur le compteur fictif.":a?"Je confirme que le consentement Enedis est actif et j\u2019autorise la reprise de la lecture.":"J\u2019autorise la lecture Enedis via MyElectricalData pour le compteur du foyer."}</label>
      </section>
      ${this.error?o`<p class="error" role="alert">${this.error}</p>`:c}
      <div class="between"><button type="button" ?disabled=${this.busy} @click=${this.leaveGateway}>Retour</button>
       <button class="primary" ?disabled=${this.busy}>${this.busy?"V\xE9rification\u2026":t?"Simuler l\u2019import":a?"Reprendre la lecture":"Connecter Enedis"}</button></div>
    </form>`}job(t,s){let r=s.last?o`<small>${s.received?.length===0?"Derni\xE8re r\xE9ponse":"Derni\xE8re lecture r\xE9ussie"} le ${Z(s.last)}
      ${s.received?o`<br>Dates reçues · ${s.received.length?s.received.map(n=>y(n,{dateStyle:"short"})).join(", "):"Aucun relev\xE9 exploitable"}`:o`<br>Dates du lot non enregistrées par la version précédente`}</small>`:c;if(s.enabled){let n=Ss[s.reason??s.state??""],a=s.recent;return o`<div class="fields" data-enedis-recent>
        <div class="between"><b>${t}</b>
          <span>${s.state==="waiting"?"":Re[s.state??""]}</span></div>
        ${a?o`<div>Du ${y(a.first,{day:"numeric",month:"short"})} au ${y(a.last)}
          <br><b>${a.complete} / ${a.total} jours complets</b>${a.partial?" \xB7 "+a.partial+(a.partial===1?" partiel":" partiels"):""}</div>`:o`<small>Vérification des 7 derniers jours</small>`}
        ${s.next&&!ee(s)?o`<small>${n?o`${n}<br>`:c}Prochaine lecture prévue le ${Z(s.next)}</small>`:c}
        ${r}
      </div>`}return s.total?o`<div class="fields">
      <div class="between"><b>${t} · ${Re[s.state??""]??"En attente"}</b><span>${s.done} / ${s.total} jours traités</span></div>
      <progress aria-label=${t} value=${s.done} max=${s.total}></progress>
      <small>${s.covered} complets · ${s.partial} partiels · ${s.empty} sans relevés · ${w(s.energy??null)} lus à la source</small>
      ${r}
    </div>`:c}imports(t){let s=ee(t.remote),r=this.busy||!!this.file?.busy;return o`<section class="panel fields">
      <h2>Historique</h2>${this.job("Home Assistant",t.local)}
      <div><button ?disabled=${this.busy||t.local.state==="running"} @click=${()=>this.change(async()=>{await this.api("restart"),await this.home()})}>Relire l’historique local</button></div>
      <div class="divider"></div>
      ${this.draft?.changedMeter?o`<small>Enregistrez le changement de compteur avant d’importer des relevés.</small>`:this.file?.render(t,this.busy)}
      <div class="divider"></div>
      ${t.remote.enabled?this.job("Enedis via MyElectricalData",t.remote):c}
      <div>
        ${t.remote.enabled?o`<div class="cluster">
            ${s?c:o`<button data-enedis-now ?disabled=${r||this.draft?.changedMeter}
              @click=${this.readEnedisNow}>Récupérer les relevés Enedis maintenant</button>`}
            <button ?disabled=${r} @click=${this.remote}>${s??"G\xE9rer la connexion Enedis"}</button>
            <button ?disabled=${r} @click=${()=>this.change(async()=>{await this.api("disconnect"),await this.home()})}>Déconnecter Enedis</button>
          </div>`:o`<div class="between"><b>Enedis · non connecté</b><button ?disabled=${r} @click=${this.remote}>Autoriser Enedis</button></div>`}
        <small data-enedis-now-status role="status">${this.manualReadStatus}</small>
      </div>
      ${t.remote.enabled?o`<small>La déconnexion retire les identifiants locaux et conserve les relevés. Révoquez aussi l’accès chez le fournisseur.</small>`:c}
      <small>Enedis fait foi pour le foyer. Un créneau n’est compté qu’une fois. Les imports de fichiers ne sollicitent pas MyElectricalData.</small>
    </section>`}provenance(t){let s=t.totals,r=this.period==="Jour"?t.detail:null,n=r?Rt(t):[],a=new Set(t.days.flatMap(p=>p[7].sources));return o`<section class="panel details">
      <div class="between"><h2>Détail des relevés</h2><button class="plain" @click=${()=>{this.details=!1,this.requestUpdate()}}>Fermer ×</button></div>
      <div class="columns"><div>
        <div class="line"><b>Couverture des relevés</b><span>${I(s.seconds)} sur ${I(s.elapsed)}</span></div>
        ${s.seconds<s.elapsed?o`<p class="warn">${s.seconds?"Relev\xE9s partiels":"Aucun relev\xE9 sur la p\xE9riode \xE9coul\xE9e"}.</p>`:c}
        ${r?.graph.length?o`<div class="line"><span>Dernier relevé</span><b>${D(r.graph.at(-1)[1])==="00:00"?"24:00":D(r.graph.at(-1)[1])}</b></div>`:c}
        <div class="line"><span>Home Assistant</span><b>${w(!a.has("local")&&!s.local?null:s.local)}</b></div>
        <div class="line"><span>Enedis</span><b>${w(![...a].some(p=>p!=="local")&&!s.enedis?null:s.enedis)}</b></div>
        ${a.size?o`<small>Sources retenues · ${[...a].map(K).join(", ")}</small>`:c}
      </div><div>
        <div class="line"><b>Dépenses connues</b><span>${k(s.known)}</span></div>
        <p>Énergie ${k(s.seconds>s.unpriced?s.cost:null)} ·
          Abonnement ${k(s.unknown===t.days.length?null:s.subscription)}</p>
        <div class="line"><b>Énergie valorisée</b><span>${w(s.priced)} sur ${w(s.energy)}</span></div>
        ${["hp","hc","base"].map(p=>s[p]?o`<div class="line"><span>${p.toUpperCase()} · ${w(s[p])}</span><b>${k(s[p+"_cost"])}</b></div>`:c)}
        ${s.unpriced?o`<p class="warn">${w(s.energy-s.priced)} sans prix certain. Vérifiez la date d’effet, les horaires et les relevés à cheval sur deux tarifs.</p>`:c}
        ${s.unknown?o`<p class="warn">${s.unknown} jour(s) sans contrat applicable.</p>`:c}
      </div></div>
      ${r?o`<div>
        ${n.length?o`<h3>Sans relevés</h3><p>${n.map(([p,l])=>D(p)+" \u2013 "+(D(l)==="00:00"?"24:00":D(l))).join(" \xB7 ")}</p>`:c}
        ${Object.entries(r.issues).map(([p,l])=>Object.keys(l).length?o`<p class="quiet">${K(p)} · ${Object.entries(l).map(([d,h])=>(Ds[d]??d)+" \xD7 "+h).join(" \xB7 ")}</p>`:c)}
      </div>
      ${r.overlaps.length?o`<div><h3>Chevauchements</h3>
        <p class="quiet">Enedis prime sur Home Assistant lors des nouvelles lectures. Entre deux courbes Enedis, le pas le plus fin prime à couverture égale, puis le fichier. L’écart compare Home Assistant à Enedis sur les mêmes créneaux.</p>
        <ul class="list">${r.overlaps.map(([p,l,d])=>o`<li><span>${D(p)} · ${l.map(K).join(" + ")} retenu</span>
          <b>${d==null?"\xC9cart non comparable":d===0?"Concordance":w(d)}</b></li>`)}</ul></div>`:c}`:o`<div><p>${s.full} jours complets · ${s.partial} partiels · ${s.empty} sans relevés</p>
        <details><summary>Examiner les jours</summary><ul class="list">${t.days.map(([p,l,,,d,,,h])=>o`<li>
          <button class="link" @click=${()=>this.go(p,"Jour")}>${y(p)}</button>
          <span>${I(d)} / ${I(h.elapsed)} · ${w(l)}</span></li>`)}</ul></details></div>`}
      <details><summary>Avancement des imports</summary><div class="flow">${this.job("Home Assistant",t.local)}
        ${t.remote.enabled?this.job("Enedis",t.remote):"Enedis non connect\xE9"}</div></details>
    </section>`}dashboard(t){let s=t.totals,r=t.days[0][0],n=t.days.at(-1)[0],a=this.period,p=s.seconds===s.unpriced&&s.known!=null,l=t.config?.cycle_day??1,d=a==="Mois"?W(n,l):{first:r,last:n},h=t.remote;return o`${Ft(t,this.comparisonDetail())}
    <section class="history" aria-label="Historique">
    <h2 class="history-title">Historique</h2>
    <div class="between period">
      <div class="tabs periods">${At.map(u=>o`<button aria-pressed=${a===u} @click=${()=>this.go(this.anchor,u)}>${u}</button>`)}</div>
      <div class="cluster">
        <button class="square" aria-label="Période précédente" ?disabled=${r<=t.earliest} @click=${()=>this.go(U(d.first,-1,a,l))}>${de("left")}</button>
        <label class="calendar">${Mt(d.first,d.last,a)}
          <input type="date" aria-label="Choisir la date" .value=${this.anchor} min=${t.earliest} max=${t.today}
            @change=${u=>{let v=u.target.value;v&&this.go(v)}}></label>
        <button class="square" aria-label="Période suivante" ?disabled=${n>=t.today} @click=${()=>this.go(U(d.first,1,a,l))}>${de("right")}</button>
        <button aria-label="Période actuelle" ?disabled=${n>=t.today} @click=${()=>this.go(t.today)}>${de("calendar")}<span class="hideSmall">Aujourd’hui</span></button>
      </div>
    </div>
    <p class="history-totals">Dépenses connues <b>${k(s.known)}</b>
      ${p?o`<small>Abonnement seul</small>`:c}
      <span>Consommation <b>${w(s.seconds?s.energy:null)}</b></span></p>
    ${d.first<r?o`<small>Historique disponible à partir du ${y(r)}.</small>`:c}
    <div class="status">
      <div class="between"><div class="notice">
        ${s.seconds?s.known==null?o`<span class="warn">Dépenses indisponibles</span>`:c:o`<span class=${s.elapsed?"warn":""}>${s.elapsed?"Sans relev\xE9s":"En attente des premiers relev\xE9s"}</span>`}
        <button class="link" aria-expanded=${this.details} @click=${()=>{this.details=!this.details,this.requestUpdate()}}>${this.details?"Masquer le d\xE9tail":"Voir les relev\xE9s"}</button></div>
        <div class="notice">${t.local.state!=="done"?o`<span class="progressLabel">${t.local.state==="error"?"Import local interrompu":"Import local "+t.local.done+"/"+t.local.total}</span>`:c}
          ${h.enabled?o`<span class="progressLabel" data-enedis-compact>Enedis · ${Ts(h,t.today)}</span>
            ${ee(h)?o`<button class="link" ?disabled=${this.busy} @click=${this.remote}>${ee(h)}</button>`:c}`:o`<button class="link" @click=${this.remote}>Autoriser Enedis</button>`}</div>
      </div>
      ${this.details?this.provenance(t):c}
    </div>
    ${It(t,a,this.euro,this.selected,u=>{u!==this.selected&&(this.selected=u,this.requestUpdate())},u=>{this.euro=u,this.requestUpdate()},u=>this.go(u,a==="Ann\xE9e"?"Mois":"Jour"),this.size)}
    </section>
    ${Bt(t,this.devicesEuro,u=>{this.devicesEuro=u,this.requestUpdate()},this.more,()=>{this.more=!this.more,this.requestUpdate()})}`}render(){let t=this.hostApi?.themes?.darkMode??matchMedia("(prefers-color-scheme: dark)").matches,s=this.report;return o`<main class=${t?"dark":""}>
      <header><div class="row">
        ${this.narrow?o`<button class="square plain" aria-label="Home Assistant" @click=${()=>this.dispatchEvent(new CustomEvent("hass-toggle-menu",{bubbles:!0,composed:!0}))}>${de("menu")}</button>`:c}
        <img class="brand" alt="Eleconomy" src="/eleconomy-assets/eleconomy-${t?"dark":"light"}.svg">
        ${s?.demo?o`<span class="tag">Démo</span>`:c}
      </div>
      ${s?.config&&!this.draft&&!this.connecting?o`<div class="cluster">${this.live()}
        <button aria-label="Paramètres" @click=${this.settings}>${de("settings")}<span class="hideSmall">Paramètres</span></button>
      </div>`:c}</header>
      ${this.connecting?this.remoteForm():this.draft?o`
        ${s?.config?o`<div class="setup back"><button class="plain" ?disabled=${this.busy||this.file?.busy} @click=${()=>this.home()}>← Retour à Eleconomy</button></div>`:c}
        ${this.draft.render(this.busy||!!this.file?.busy,()=>{this.save()},()=>{this.home()},this.error)}
        ${s?.config?o`<div class="setup">${this.imports(s)}</div>`:c}`:o`${this.error?o`<div role="alert" class="error between">${this.error}<button @click=${this.load}>Réessayer</button></div>`:c}
          ${s?.config&&s.days?this.dashboard(s):this.error?c:o`<p class="spin">Ouverture d’Eleconomy…</p>`}`}
    </main>`}};var tt="M18 5.2A9.9 9.9 0 0 0 3.2 9.2H2a1.05 1.05 0 0 0 0 2.1h.65a9.9 9.9 0 0 0-.06 1.55H1.95a1.05 1.05 0 1 0 0 2.1h1.03a9.8 9.8 0 0 0 10.83 7.01l1.37-3.1a7.1 7.1 0 0 1-9.17-3.91h4.95a1.05 1.05 0 0 0 0-2.1h-5.4a7 7 0 0 1 .09-1.55h6.89a1.05 1.05 0 0 0 0-2.1H6.35a7.12 7.12 0 0 1 9.86-2.02Z",st="M21.05 2.1 12.6 13.95a.4.4 0 0 0 .32.64h4.1l-2.88 8.06c-.15.4.31.63.57.3l9.1-11.65a.4.4 0 0 0-.31-.65h-4.45l2.63-8.3c.14-.42-.36-.6-.63-.25Z",Ps="M0 0h19v5H6v6h11v5H6v7h13v5H0Z M23 0h6v28h-6Z M50 20H36a5.6 5.6 0 0 0 9.6 2l3.6 3.3a11 11 0 1 1 1.1-6.5ZM36 16h9a4.5 4.5 0 0 0-9 0Z M72 12l-4 3.1a5.5 5.5 0 1 0 0 6.7l4 3.2a10.7 10.7 0 1 1 0-13Z",zs="M94 18a10.7 10.7 0 1 1-21.4 0 10.7 10.7 0 0 1 21.4 0Zm-5.8 0a4.9 4.9 0 1 0-9.8 0 4.9 4.9 0 0 0 9.8 0Z M97 8h5.6v2.3a8 8 0 0 1 14 5.5V28h-6V17c0-5.4-7.6-5.4-7.6.1V28h-6Z M141 18a10.7 10.7 0 1 1-21.4 0 10.7 10.7 0 0 1 21.4 0Zm-5.8 0a4.9 4.9 0 1 0-9.8 0 4.9 4.9 0 0 0 9.8 0Z M144 8h5.7v2.4a7.5 7.5 0 0 1 12 .5c5.4-6.8 14.6-3.9 14.6 5.5V28h-6V17c0-5.1-6.9-5.1-6.9 0v11h-6V17c0-5.1-7.4-5.1-7.4 0v11h-6Z M178 8h6.6l5.2 12.6L195 8h6.2l-9.8 22.8c-2.4 5.6-6 7.9-12.4 6.9-38.4-6-64.4-5.8-105.4-4.1 38.8-5.8 76.2-5.5 104.1-1.6 4.6.7 7.1.1 8.5-3.4Z",J=(i,e,t)=>`<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 ${i} ${e}" role="img" aria-labelledby="title"><title id="title">Eleconomy</title>${t}</svg>
`,De=(i,e)=>`<path fill="${i}" d="${tt}"/><path fill="${e}" d="${st}"/>`,pe='<defs><linearGradient id="frame" x2="1" y2="1"><stop stop-color="#01434A"/><stop offset="1" stop-color="#061D24"/></linearGradient><linearGradient id="euro" x2="0" y2="1"><stop stop-color="#26DED1"/><stop offset=".65" stop-color="#14B8A6"/><stop offset="1" stop-color="#0B9C91"/></linearGradient><linearGradient id="bolt" x2="0" y2="1"><stop stop-color="#FFEC77"/><stop offset=".62" stop-color="#FACC15"/><stop offset="1" stop-color="#F3B605"/></linearGradient></defs>',te=De("url(#euro)","url(#bolt)"),Ye=(i,e)=>J(64,64,`${pe}<rect width="64" height="64" rx="16" fill="${i}"/><g transform="translate(9 9) scale(1.92)">${e}</g>`),et=i=>`<g transform="translate(91 13) skewX(-11)" fill-rule="evenodd"><path fill="${i}" d="${Ps}"/><path fill="url(#euro)" d="${zs}"/></g>`,Vi={"eleconomy.svg":J(308,80,`${pe}<rect width="308" height="80" rx="14" fill="url(#frame)"/><g transform="translate(8 6) scale(2.8)">${te}</g><path stroke="#72949A" opacity=".65" d="M81 13v54"/>${et("#fff")}<text x="89" y="66" fill="#B7C7CA" font-family="system-ui,sans-serif" font-size="12">Suivi \xB7 Analyse \xB7 Co\xFBt \xB7 \xC9conomies</text>`),"eleconomy-light.svg":J(293,48,`${pe}<g transform="scale(2)">${te}</g><g transform="translate(-28 -10)">${et("#132B33")}</g>`),"eleconomy-dark.svg":J(293,48,`${pe}<g transform="scale(2)">${te}</g><g transform="translate(-28 -10)">${et("#F5FAFC")}</g>`),"icon.svg":Ye("url(#frame)",te),"icon-light.svg":Ye("#F8FBFB",te),"icon-oled.svg":Ye("#000",De("#fff","#fff")),"icon-transparent.svg":J(24,24,`${pe}${te}`),"icon-mono.svg":J(24,24,De("currentColor","currentColor")),"icon-24.svg":J(24,24,De("#14B8A6","#FACC15"))};window.customIcons??={};window.customIcons.eleconomy??={getIcon:async i=>({path:i==="brand"?tt+" "+st:"",viewBox:"0 0 24 24"}),getIconList:async()=>[{name:"brand",keywords:["electricity","euro"]}]};customElements.get("eleconomy-panel")||customElements.define("eleconomy-panel",Te);
/*! Bundled license information:

@lit/reactive-element/css-tag.js:
  (**
   * @license
   * Copyright 2019 Google LLC
   * SPDX-License-Identifier: BSD-3-Clause
   *)

@lit/reactive-element/reactive-element.js:
lit-html/lit-html.js:
lit-element/lit-element.js:
lit-html/directive.js:
lit-html/directives/repeat.js:
  (**
   * @license
   * Copyright 2017 Google LLC
   * SPDX-License-Identifier: BSD-3-Clause
   *)

lit-html/is-server.js:
  (**
   * @license
   * Copyright 2022 Google LLC
   * SPDX-License-Identifier: BSD-3-Clause
   *)

lit-html/directive-helpers.js:
  (**
   * @license
   * Copyright 2020 Google LLC
   * SPDX-License-Identifier: BSD-3-Clause
   *)

lit-html/directives/keyed.js:
  (**
   * @license
   * Copyright 2021 Google LLC
   * SPDX-License-Identifier: BSD-3-Clause
   *)
*/
