var de=globalThis,pe=de.ShadowRoot&&(de.ShadyCSS===void 0||de.ShadyCSS.nativeShadow)&&"adoptedStyleSheets"in Document.prototype&&"replace"in CSSStyleSheet.prototype,Me=Symbol(),Ge=new WeakMap,ee=class{constructor(e,t,s){if(this._$cssResult$=!0,s!==Me)throw Error("CSSResult is not constructable. Use `unsafeCSS` or `css` instead.");this.cssText=e,this.t=t}get styleSheet(){let e=this.o,t=this.t;if(pe&&e===void 0){let s=t!==void 0&&t.length===1;s&&(e=Ge.get(t)),e===void 0&&((this.o=e=new CSSStyleSheet).replaceSync(this.cssText),s&&Ge.set(t,e))}return e}toString(){return this.cssText}},Xe=r=>new ee(typeof r=="string"?r:r+"",void 0,Me),Te=(r,...e)=>{let t=r.length===1?r[0]:e.reduce((s,i,n)=>s+(a=>{if(a._$cssResult$===!0)return a.cssText;if(typeof a=="number")return a;throw Error("Value passed to 'css' function must be a 'css' function result: "+a+". Use 'unsafeCSS' to pass non-literal values, but take care to ensure page security.")})(i)+r[n+1],r[0]);return new ee(t,r,Me)},Ke=(r,e)=>{if(pe)r.adoptedStyleSheets=e.map(t=>t instanceof CSSStyleSheet?t:t.styleSheet);else for(let t of e){let s=document.createElement("style"),i=de.litNonce;i!==void 0&&s.setAttribute("nonce",i),s.textContent=t.cssText,r.appendChild(s)}},Re=pe?r=>r:r=>r instanceof CSSStyleSheet?(e=>{let t="";for(let s of e.cssRules)t+=s.cssText;return Xe(t)})(r):r;var{is:Ut,defineProperty:Lt,getOwnPropertyDescriptor:It,getOwnPropertyNames:jt,getOwnPropertySymbols:Bt,getPrototypeOf:Ot}=Object,ue=globalThis,Qe=ue.trustedTypes,Nt=Qe?Qe.emptyScript:"",Vt=ue.reactiveElementPolyfillSupport,te=(r,e)=>r,Pe={toAttribute(r,e){switch(e){case Boolean:r=r?Nt:null;break;case Object:case Array:r=r==null?r:JSON.stringify(r)}return r},fromAttribute(r,e){let t=r;switch(e){case Boolean:t=r!==null;break;case Number:t=r===null?null:Number(r);break;case Object:case Array:try{t=JSON.parse(r)}catch{t=null}}return t}},et=(r,e)=>!Ut(r,e),Ye={attribute:!0,type:String,converter:Pe,reflect:!1,useDefault:!1,hasChanged:et};Symbol.metadata??=Symbol("metadata"),ue.litPropertyMetadata??=new WeakMap;var z=class extends HTMLElement{static addInitializer(e){this._$Ei(),(this.l??=[]).push(e)}static get observedAttributes(){return this.finalize(),this._$Eh&&[...this._$Eh.keys()]}static createProperty(e,t=Ye){if(t.state&&(t.attribute=!1),this._$Ei(),this.prototype.hasOwnProperty(e)&&((t=Object.create(t)).wrapped=!0),this.elementProperties.set(e,t),!t.noAccessor){let s=Symbol(),i=this.getPropertyDescriptor(e,s,t);i!==void 0&&Lt(this.prototype,e,i)}}static getPropertyDescriptor(e,t,s){let{get:i,set:n}=It(this.prototype,e)??{get(){return this[t]},set(a){this[t]=a}};return{get:i,set(a){let d=i?.call(this);n?.call(this,a),this.requestUpdate(e,d,s)},configurable:!0,enumerable:!0}}static getPropertyOptions(e){return this.elementProperties.get(e)??Ye}static _$Ei(){if(this.hasOwnProperty(te("elementProperties")))return;let e=Ot(this);e.finalize(),e.l!==void 0&&(this.l=[...e.l]),this.elementProperties=new Map(e.elementProperties)}static finalize(){if(this.hasOwnProperty(te("finalized")))return;if(this.finalized=!0,this._$Ei(),this.hasOwnProperty(te("properties"))){let t=this.properties,s=[...jt(t),...Bt(t)];for(let i of s)this.createProperty(i,t[i])}let e=this[Symbol.metadata];if(e!==null){let t=litPropertyMetadata.get(e);if(t!==void 0)for(let[s,i]of t)this.elementProperties.set(s,i)}this._$Eh=new Map;for(let[t,s]of this.elementProperties){let i=this._$Eu(t,s);i!==void 0&&this._$Eh.set(i,t)}this.elementStyles=this.finalizeStyles(this.styles)}static finalizeStyles(e){let t=[];if(Array.isArray(e)){let s=new Set(e.flat(1/0).reverse());for(let i of s)t.unshift(Re(i))}else e!==void 0&&t.push(Re(e));return t}static _$Eu(e,t){let s=t.attribute;return s===!1?void 0:typeof s=="string"?s:typeof e=="string"?e.toLowerCase():void 0}constructor(){super(),this._$Ep=void 0,this.isUpdatePending=!1,this.hasUpdated=!1,this._$Em=null,this._$Ev()}_$Ev(){this._$ES=new Promise(e=>this.enableUpdating=e),this._$AL=new Map,this._$E_(),this.requestUpdate(),this.constructor.l?.forEach(e=>e(this))}addController(e){(this._$EO??=new Set).add(e),this.renderRoot!==void 0&&this.isConnected&&e.hostConnected?.()}removeController(e){this._$EO?.delete(e)}_$E_(){let e=new Map,t=this.constructor.elementProperties;for(let s of t.keys())this.hasOwnProperty(s)&&(e.set(s,this[s]),delete this[s]);e.size>0&&(this._$Ep=e)}createRenderRoot(){let e=this.shadowRoot??this.attachShadow(this.constructor.shadowRootOptions);return Ke(e,this.constructor.elementStyles),e}connectedCallback(){this.renderRoot??=this.createRenderRoot(),this.enableUpdating(!0),this._$EO?.forEach(e=>e.hostConnected?.())}enableUpdating(e){}disconnectedCallback(){this._$EO?.forEach(e=>e.hostDisconnected?.())}attributeChangedCallback(e,t,s){this._$AK(e,s)}_$ET(e,t){let s=this.constructor.elementProperties.get(e),i=this.constructor._$Eu(e,s);if(i!==void 0&&s.reflect===!0){let n=(s.converter?.toAttribute!==void 0?s.converter:Pe).toAttribute(t,s.type);this._$Em=e,n==null?this.removeAttribute(i):this.setAttribute(i,n),this._$Em=null}}_$AK(e,t){let s=this.constructor,i=s._$Eh.get(e);if(i!==void 0&&this._$Em!==i){let n=s.getPropertyOptions(i),a=typeof n.converter=="function"?{fromAttribute:n.converter}:n.converter?.fromAttribute!==void 0?n.converter:Pe;this._$Em=i;let d=a.fromAttribute(t,n.type);this[i]=d??this._$Ej?.get(i)??d,this._$Em=null}}requestUpdate(e,t,s,i=!1,n){if(e!==void 0){let a=this.constructor;if(i===!1&&(n=this[e]),s??=a.getPropertyOptions(e),!((s.hasChanged??et)(n,t)||s.useDefault&&s.reflect&&n===this._$Ej?.get(e)&&!this.hasAttribute(a._$Eu(e,s))))return;this.C(e,t,s)}this.isUpdatePending===!1&&(this._$ES=this._$EP())}C(e,t,{useDefault:s,reflect:i,wrapped:n},a){s&&!(this._$Ej??=new Map).has(e)&&(this._$Ej.set(e,a??t??this[e]),n!==!0||a!==void 0)||(this._$AL.has(e)||(this.hasUpdated||s||(t=void 0),this._$AL.set(e,t)),i===!0&&this._$Em!==e&&(this._$Eq??=new Set).add(e))}async _$EP(){this.isUpdatePending=!0;try{await this._$ES}catch(t){Promise.reject(t)}let e=this.scheduleUpdate();return e!=null&&await e,!this.isUpdatePending}scheduleUpdate(){return this.performUpdate()}performUpdate(){if(!this.isUpdatePending)return;if(!this.hasUpdated){if(this.renderRoot??=this.createRenderRoot(),this._$Ep){for(let[i,n]of this._$Ep)this[i]=n;this._$Ep=void 0}let s=this.constructor.elementProperties;if(s.size>0)for(let[i,n]of s){let{wrapped:a}=n,d=this[i];a!==!0||this._$AL.has(i)||d===void 0||this.C(i,void 0,n,d)}}let e=!1,t=this._$AL;try{e=this.shouldUpdate(t),e?(this.willUpdate(t),this._$EO?.forEach(s=>s.hostUpdate?.()),this.update(t)):this._$EM()}catch(s){throw e=!1,this._$EM(),s}e&&this._$AE(t)}willUpdate(e){}_$AE(e){this._$EO?.forEach(t=>t.hostUpdated?.()),this.hasUpdated||(this.hasUpdated=!0,this.firstUpdated(e)),this.updated(e)}_$EM(){this._$AL=new Map,this.isUpdatePending=!1}get updateComplete(){return this.getUpdateComplete()}getUpdateComplete(){return this._$ES}shouldUpdate(e){return!0}update(e){this._$Eq&&=this._$Eq.forEach(t=>this._$ET(t,this[t])),this._$EM()}updated(e){}firstUpdated(e){}};z.elementStyles=[],z.shadowRootOptions={mode:"open"},z[te("elementProperties")]=new Map,z[te("finalized")]=new Map,Vt?.({ReactiveElement:z}),(ue.reactiveElementVersions??=[]).push("2.1.2");var He=globalThis,tt=r=>r,he=He.trustedTypes,st=he?he.createPolicy("lit-html",{createHTML:r=>r}):void 0,De="$lit$",H=`lit$${Math.random().toFixed(9).slice(2)}$`,qe="?"+H,Ft=`<${qe}>`,O=document,ie=()=>O.createComment(""),re=r=>r===null||typeof r!="object"&&typeof r!="function",Ue=Array.isArray,lt=r=>Ue(r)||typeof r?.[Symbol.iterator]=="function",ze=`[ 	
\f\r]`,se=/<(?:(!--|\/[^a-zA-Z])|(\/?[a-zA-Z][^>\s]*)|(\/?$))/g,it=/-->/g,rt=/>/g,j=RegExp(`>|${ze}(?:([^\\s"'>=/]+)(${ze}*=${ze}*(?:[^ 	
\f\r"'\`<>=]|("|')|))|$)`,"g"),nt=/'/g,at=/"/g,ct=/^(?:script|style|textarea|title)$/i,Le=r=>(e,...t)=>({_$litType$:r,strings:e,values:t}),o=Le(1),$e=Le(2),xs=Le(3),D=Symbol.for("lit-noChange"),p=Symbol.for("lit-nothing"),ot=new WeakMap,B=O.createTreeWalker(O,129);function dt(r,e){if(!Ue(r)||!r.hasOwnProperty("raw"))throw Error("invalid template strings array");return st!==void 0?st.createHTML(e):e}var pt=(r,e)=>{let t=r.length-1,s=[],i,n=e===2?"<svg>":e===3?"<math>":"",a=se;for(let d=0;d<t;d++){let l=r[d],c,f,h=-1,m=0;for(;m<l.length&&(a.lastIndex=m,f=a.exec(l),f!==null);)m=a.lastIndex,a===se?f[1]==="!--"?a=it:f[1]!==void 0?a=rt:f[2]!==void 0?(ct.test(f[2])&&(i=RegExp("</"+f[2],"g")),a=j):f[3]!==void 0&&(a=j):a===j?f[0]===">"?(a=i??se,h=-1):f[1]===void 0?h=-2:(h=a.lastIndex-f[2].length,c=f[1],a=f[3]===void 0?j:f[3]==='"'?at:nt):a===at||a===nt?a=j:a===it||a===rt?a=se:(a=j,i=void 0);let u=a===j&&r[d+1].startsWith("/>")?" ":"";n+=a===se?l+Ft:h>=0?(s.push(c),l.slice(0,h)+De+l.slice(h)+H+u):l+H+(h===-2?d:u)}return[dt(r,n+(r[t]||"<?>")+(e===2?"</svg>":e===3?"</math>":"")),s]},ne=class r{constructor({strings:e,_$litType$:t},s){let i;this.parts=[];let n=0,a=0,d=e.length-1,l=this.parts,[c,f]=pt(e,t);if(this.el=r.createElement(c,s),B.currentNode=this.el.content,t===2||t===3){let h=this.el.content.firstChild;h.replaceWith(...h.childNodes)}for(;(i=B.nextNode())!==null&&l.length<d;){if(i.nodeType===1){if(i.hasAttributes())for(let h of i.getAttributeNames())if(h.endsWith(De)){let m=f[a++],u=i.getAttribute(h).split(H),v=/([.?@])?(.*)/.exec(m);l.push({type:1,index:n,name:v[2],strings:u,ctor:v[1]==="."?fe:v[1]==="?"?ge:v[1]==="@"?ve:V}),i.removeAttribute(h)}else h.startsWith(H)&&(l.push({type:6,index:n}),i.removeAttribute(h));if(ct.test(i.tagName)){let h=i.textContent.split(H),m=h.length-1;if(m>0){i.textContent=he?he.emptyScript:"";for(let u=0;u<m;u++)i.append(h[u],ie()),B.nextNode(),l.push({type:2,index:++n});i.append(h[m],ie())}}}else if(i.nodeType===8)if(i.data===qe)l.push({type:2,index:n});else{let h=-1;for(;(h=i.data.indexOf(H,h+1))!==-1;)l.push({type:7,index:n}),h+=H.length-1}n++}}static createElement(e,t){let s=O.createElement("template");return s.innerHTML=e,s}};function N(r,e,t=r,s){if(e===D)return e;let i=s!==void 0?t._$Co?.[s]:t._$Cl,n=re(e)?void 0:e._$litDirective$;return i?.constructor!==n&&(i?._$AO?.(!1),n===void 0?i=void 0:(i=new n(r),i._$AT(r,t,s)),s!==void 0?(t._$Co??=[])[s]=i:t._$Cl=i),i!==void 0&&(e=N(r,i._$AS(r,e.values),i,s)),e}var me=class{constructor(e,t){this._$AV=[],this._$AN=void 0,this._$AD=e,this._$AM=t}get parentNode(){return this._$AM.parentNode}get _$AU(){return this._$AM._$AU}u(e){let{el:{content:t},parts:s}=this._$AD,i=(e?.creationScope??O).importNode(t,!0);B.currentNode=i;let n=B.nextNode(),a=0,d=0,l=s[0];for(;l!==void 0;){if(a===l.index){let c;l.type===2?c=new Z(n,n.nextSibling,this,e):l.type===1?c=new l.ctor(n,l.name,l.strings,this,e):l.type===6&&(c=new be(n,this,e)),this._$AV.push(c),l=s[++d]}a!==l?.index&&(n=B.nextNode(),a++)}return B.currentNode=O,i}p(e){let t=0;for(let s of this._$AV)s!==void 0&&(s.strings!==void 0?(s._$AI(e,s,t),t+=s.strings.length-2):s._$AI(e[t])),t++}},Z=class r{get _$AU(){return this._$AM?._$AU??this._$Cv}constructor(e,t,s,i){this.type=2,this._$AH=p,this._$AN=void 0,this._$AA=e,this._$AB=t,this._$AM=s,this.options=i,this._$Cv=i?.isConnected??!0}get parentNode(){let e=this._$AA.parentNode,t=this._$AM;return t!==void 0&&e?.nodeType===11&&(e=t.parentNode),e}get startNode(){return this._$AA}get endNode(){return this._$AB}_$AI(e,t=this){e=N(this,e,t),re(e)?e===p||e==null||e===""?(this._$AH!==p&&this._$AR(),this._$AH=p):e!==this._$AH&&e!==D&&this._(e):e._$litType$!==void 0?this.$(e):e.nodeType!==void 0?this.T(e):lt(e)?this.k(e):this._(e)}O(e){return this._$AA.parentNode.insertBefore(e,this._$AB)}T(e){this._$AH!==e&&(this._$AR(),this._$AH=this.O(e))}_(e){this._$AH!==p&&re(this._$AH)?this._$AA.nextSibling.data=e:this.T(O.createTextNode(e)),this._$AH=e}$(e){let{values:t,_$litType$:s}=e,i=typeof s=="number"?this._$AC(e):(s.el===void 0&&(s.el=ne.createElement(dt(s.h,s.h[0]),this.options)),s);if(this._$AH?._$AD===i)this._$AH.p(t);else{let n=new me(i,this),a=n.u(this.options);n.p(t),this.T(a),this._$AH=n}}_$AC(e){let t=ot.get(e.strings);return t===void 0&&ot.set(e.strings,t=new ne(e)),t}k(e){Ue(this._$AH)||(this._$AH=[],this._$AR());let t=this._$AH,s,i=0;for(let n of e)i===t.length?t.push(s=new r(this.O(ie()),this.O(ie()),this,this.options)):s=t[i],s._$AI(n),i++;i<t.length&&(this._$AR(s&&s._$AB.nextSibling,i),t.length=i)}_$AR(e=this._$AA.nextSibling,t){for(this._$AP?.(!1,!0,t);e!==this._$AB;){let s=tt(e).nextSibling;tt(e).remove(),e=s}}setConnected(e){this._$AM===void 0&&(this._$Cv=e,this._$AP?.(e))}},V=class{get tagName(){return this.element.tagName}get _$AU(){return this._$AM._$AU}constructor(e,t,s,i,n){this.type=1,this._$AH=p,this._$AN=void 0,this.element=e,this.name=t,this._$AM=i,this.options=n,s.length>2||s[0]!==""||s[1]!==""?(this._$AH=Array(s.length-1).fill(new String),this.strings=s):this._$AH=p}_$AI(e,t=this,s,i){let n=this.strings,a=!1;if(n===void 0)e=N(this,e,t,0),a=!re(e)||e!==this._$AH&&e!==D,a&&(this._$AH=e);else{let d=e,l,c;for(e=n[0],l=0;l<n.length-1;l++)c=N(this,d[s+l],t,l),c===D&&(c=this._$AH[l]),a||=!re(c)||c!==this._$AH[l],c===p?e=p:e!==p&&(e+=(c??"")+n[l+1]),this._$AH[l]=c}a&&!i&&this.j(e)}j(e){e===p?this.element.removeAttribute(this.name):this.element.setAttribute(this.name,e??"")}},fe=class extends V{constructor(){super(...arguments),this.type=3}j(e){this.element[this.name]=e===p?void 0:e}},ge=class extends V{constructor(){super(...arguments),this.type=4}j(e){this.element.toggleAttribute(this.name,!!e&&e!==p)}},ve=class extends V{constructor(e,t,s,i,n){super(e,t,s,i,n),this.type=5}_$AI(e,t=this){if((e=N(this,e,t,0)??p)===D)return;let s=this._$AH,i=e===p&&s!==p||e.capture!==s.capture||e.once!==s.once||e.passive!==s.passive,n=e!==p&&(s===p||i);i&&this.element.removeEventListener(this.name,this,s),n&&this.element.addEventListener(this.name,this,e),this._$AH=e}handleEvent(e){typeof this._$AH=="function"?this._$AH.call(this.options?.host??this.element,e):this._$AH.handleEvent(e)}},be=class{constructor(e,t,s){this.element=e,this.type=6,this._$AN=void 0,this._$AM=t,this.options=s}get _$AU(){return this._$AM._$AU}_$AI(e){N(this,e)}},ut={M:De,P:H,A:qe,C:1,L:pt,R:me,D:lt,V:N,I:Z,H:V,N:ge,U:ve,B:fe,F:be},Wt=He.litHtmlPolyfillSupport;Wt?.(ne,Z),(He.litHtmlVersions??=[]).push("3.3.3");var ht=(r,e,t)=>{let s=t?.renderBefore??e,i=s._$litPart$;if(i===void 0){let n=t?.renderBefore??null;s._$litPart$=i=new Z(e.insertBefore(ie(),n),n,void 0,t??{})}return i._$AI(r),i};var Ie=globalThis,U=class extends z{constructor(){super(...arguments),this.renderOptions={host:this},this._$Do=void 0}createRenderRoot(){let e=super.createRenderRoot();return this.renderOptions.renderBefore??=e.firstChild,e}update(e){let t=this.render();this.hasUpdated||(this.renderOptions.isConnected=this.isConnected),super.update(e),this._$Do=ht(t,this.renderRoot,this.renderOptions)}connectedCallback(){super.connectedCallback(),this._$Do?.setConnected(!0)}disconnectedCallback(){super.disconnectedCallback(),this._$Do?.setConnected(!1)}render(){return D}};U._$litElement$=!0,U.finalized=!0,Ie.litElementHydrateSupport?.({LitElement:U});var Zt=Ie.litElementPolyfillSupport;Zt?.({LitElement:U});(Ie.litElementVersions??=[]).push("4.2.2");var ft=["Jour","Semaine","Mois","Ann\xE9e"];var je=(r,e=0)=>new Intl.NumberFormat("fr-FR",{minimumFractionDigits:e,maximumFractionDigits:r}),Jt=je(2,2),Gt=je(3),Xt=je(2),T=r=>r==null?"\u2014":Jt.format(r/1e6)+" \u20AC",x=r=>r==null?"\u2014":Gt.format(r/1e6)+" kWh",gt=r=>Xt.format(r),Kt={local:"Home Assistant",enedis:"Enedis via MyElectricalData",csv:"Enedis CSV",daily:"Enedis CSV journalier",xlsx:"Enedis XLSX",xlsx_daily:"Enedis XLSX journalier"},G=r=>Kt[r]??r,mt=r=>r==="daily"||r==="xlsx_daily",L=r=>{let e=Math.floor(r%3600/60);return Math.floor(r/3600)+" h"+(e?" "+String(e).padStart(2,"0"):"")},Qt=new Intl.DateTimeFormat("fr-FR",{timeZone:"Europe/Paris",hour:"2-digit",minute:"2-digit"}),q=r=>Qt.format(r*1e3),w=(r,e={day:"numeric",month:"long",year:"numeric"})=>new Date(r+"T12:00Z").toLocaleDateString("fr-FR",{timeZone:"UTC",...e}),Yt=r=>r.toISOString().slice(0,10);function J(r,e,t="Jour"){let s=new Date(r+"T12:00Z");return t==="Ann\xE9e"?s.setUTCFullYear(s.getUTCFullYear()+e,0,1):t==="Mois"?s.setUTCMonth(s.getUTCMonth()+e,1):s.setUTCDate(s.getUTCDate()+e*(t==="Jour"?1:7)),Yt(s)}function vt(r,e,t,s){let i=r;e==="Ann\xE9e"&&(i=r.slice(0,4)+"-01-01"),e==="Mois"&&(i=r.slice(0,7)+"-01"),e==="Semaine"&&(i=J(r,-((new Date(r+"T12:00Z").getUTCDay()+6)%7)));let n=J(J(i,1,e),-1);return{first:i<s?s:i,last:n>t?t:n}}function bt(r,e,t){return t==="Ann\xE9e"?r.slice(0,4):t==="Mois"?w(r,{month:"long",year:"numeric"}):t==="Semaine"?w(r,{day:"numeric",month:"short"})+" \u2013 "+w(e,{day:"numeric",month:"short",year:"numeric"}):w(r)}function $t(r){let e=r.detail?.gaps??[],t=r.days[0]?.[7];if(!t)return e;let s=t.start+t.elapsed;return e.map(([i,n])=>[Math.max(i,t.start),Math.min(n,s)]).filter(([i,n])=>i<n)}var es=["hp","hc","base"];function xt(r,e,t){return{label:r,long:e,seconds:0,duration:0,elapsed:0,kwh:null,energy:{hp:0,hc:0,base:0},rates:{hp:0,hc:0,base:0},cost:null,sub:null,unpriced:0,day:t,sources:new Set}}var ts=new Intl.DateTimeFormat("fr-FR",{timeZone:"Europe/Paris",hour:"2-digit",minute:"2-digit",timeZoneName:"shortOffset"});function ss(r,e,t){let[,,,s,,i,,n]=r,a=t+i,d=m=>Math.round(m*(s??0)/i),l=e.length&&e.every(([m,u])=>Math.floor((m-t)/1800)===Math.floor((u-1-t)/1800))?1800:3600,c=[t];for(let m=t+l;m<a;m+=l)e.some(([u,v])=>u<m&&m<v)||c.push(m);c.push(a);let f=m=>{let u=q(m);return m===a?"24:00":i===9e4&&u.startsWith("02:")?ts.format(m*1e3):u},h=0;return c.slice(0,-1).map((m,u)=>{let v=c[u+1],b=xt(q(m),f(m)+" \u2013 "+f(v));for(b.duration=v-m,b.elapsed=Math.max(0,Math.min(b.duration,(n?.elapsed??i)-(m-t))),s!=null&&(b.sub=d(v-t)-d(m-t));h<e.length&&e[h][0]<v;h++){let[y,A,R,C,E,S]=e[h];b.kwh=(b.kwh??0)+R,b.seconds+=A-y,b.sources.add(G(C)),(E==="hp"||E==="hc"||E==="base")&&(b.energy[E]+=R,b.rates[E]+=S??0),S!=null?b.cost=(b.cost??0)+S:b.unpriced+=A-y}return b})}function yt(r,e){let t=r.days[0];if(e==="Jour"&&t){let i=t[7],{graph:n=[],gaps:a=[]}=r.detail??{},d=i?.start??Math.min(n[0]?.[0]??1/0,a[0]?.[0]??1/0);if(Number.isFinite(d)&&(r.detail||t[1]==null)&&!i?.sources.some(mt)&&!n.some(l=>mt(l[3])))return ss(t,n,d)}let s=[];for(let[i,n,a,d,l,c,f,h]of r.days){let m=e==="Ann\xE9e",u=w(i,m?{month:"long",year:"numeric"}:void 0);(!m||s.at(-1)?.long!==u)&&s.push(xt(w(i,m?{month:"short"}:e==="Semaine"?{weekday:"short"}:{day:"numeric"}),u,i));let v=s.at(-1);if(v.seconds+=l,v.duration+=c,v.elapsed+=h?.elapsed??c,v.unpriced+=f,n!=null&&(v.kwh=(v.kwh??0)+n),a!=null&&(v.cost=(v.cost??0)+a),d!=null&&(v.sub=(v.sub??0)+d),h){for(let b of es)v.energy[b]+=h[b],v.rates[b]+=h[`${b}_cost`];for(let b of h.sources)v.sources.add(G(b))}}return s}var wt={ATTRIBUTE:1,CHILD:2,PROPERTY:3,BOOLEAN_ATTRIBUTE:4,EVENT:5,ELEMENT:6},xe=r=>(...e)=>({_$litDirective$:r,values:e}),X=class{constructor(e){}get _$AU(){return this._$AM._$AU}_$AT(e,t,s){this._$Ct=e,this._$AM=t,this._$Ci=s}_$AS(e,t){return this.update(e,t)}update(e,t){return this.render(...t)}};var{I:is}=ut,At=r=>r;var kt=()=>document.createComment(""),K=(r,e,t)=>{let s=r._$AA.parentNode,i=e===void 0?r._$AB:e._$AA;if(t===void 0){let n=s.insertBefore(kt(),i),a=s.insertBefore(kt(),i);t=new is(n,a,r,r.options)}else{let n=t._$AB.nextSibling,a=t._$AM,d=a!==r;if(d){let l;t._$AQ?.(r),t._$AM=r,t._$AP!==void 0&&(l=r._$AU)!==a._$AU&&t._$AP(l)}if(n!==i||d){let l=t._$AA;for(;l!==n;){let c=At(l).nextSibling;At(s).insertBefore(l,i),l=c}}}return t},I=(r,e,t=r)=>(r._$AI(e,t),r),rs={},ye=(r,e=rs)=>r._$AH=e,_t=r=>r._$AH,we=r=>{r._$AR(),r._$AA.remove()};var Et=xe(class extends X{constructor(){super(...arguments),this.key=p}render(r,e){return this.key=r,e}update(r,[e,t]){return e!==this.key&&(ye(r),this.key=e),t}});var ae=class{constructor(e,t,s){this.catalog=e;this.current=t;this.update=s;this.confirmed=!1;this.switching=!1;this.energy=t?.energy??e.suggested,this.power=t?.power??"";let i=e.prices,n=!!i.base&&!i.hp&&!i.hc;this.rates=t?structuredClone(t.contracts):[{mode:n?"base":"hphc",hp:(n?i.base:i.hp)?.value??"",hc:i.hc?.value??"",monthly:i.monthly?.value??"",effective:"",confirmed:!1,slots:n?[]:[["",""]]}],this.index=this.rates.length-1}get changedMeter(){let e=this.catalog.energy.find(t=>t.id===this.energy);return!!this.current&&(e?e.identity!==this.current.site:this.energy!==this.current.energy)}get payload(){return{energy:this.energy,power:this.power,confirmed:this.confirmed,switch_confirmed:this.switching,contracts:this.rates.map(e=>({...e,confirmed:this.confirmed,slots:e.mode==="base"?[]:e.slots}))}}refresh(){this.confirmed=!1,this.update()}render(e,t,s,i){let n=this.catalog,a=this.rates[this.index],d=(c,f)=>o`<label>${f}
      <input name=${c} required inputmode="decimal" autocomplete="off" placeholder="0,00"
       pattern="[0-9]+([.,][0-9]{1,6})?" .value=${a[c]??""}
       @input=${h=>{a[c]=h.target.value,this.refresh()}}></label>`,l=c=>o`<select name=${c} ?required=${c==="energy"}
      @change=${f=>{this[c]=f.target.value,this.switching=!1,this.refresh()}}>
      <option value="" .selected=${!this[c]}>${c==="energy"?"Choisir un index cumul\xE9":"Sans puissance en direct"}</option>
      ${n[c].map(f=>o`<option value=${f.id} .selected=${f.id===this[c]}>${f.name} · ${f.unit}${f.grid?" \xB7 \xC9nergie":""}</option>`)}
      ${this[c]&&!n[c].some(f=>f.id===this[c])?o`<option selected disabled>Source indisponible</option>`:p}
    </select>`;return o`<form class="setup flow" @submit=${c=>{c.preventDefault(),t()}}>
      <div><h1>${this.current?"Param\xE8tres":"Bienvenue dans Eleconomy"}</h1>
        <p>${this.current?"Les tarifs s\u2019appliquent \xE0 partir de leur date d\u2019effet.":"Confirmez votre compteur et votre contrat pour ouvrir le tableau de bord."}</p></div>
      <section class="panel fields">
        <h2><span class="step">1</span> Compteur du foyer</h2>
        <div class="columns"><label>Énergie cumulée · obligatoire${l("energy")}</label>
          <label>Puissance en direct · facultative${l("power")}</label></div>
        ${n.energy.length?p:o`<p class="warn">Aucun index compatible. Vérifiez le capteur d’énergie cumulée en kWh ou Wh dans Home Assistant.</p>`}
        <small>${this.energy?this.energy+" \xB7 ":""}La puissance peut provenir d’un autre compteur.</small>
        ${this.changedMeter?o`<label class="check"><input type="checkbox" required .checked=${this.switching}
          @change=${c=>{this.switching=c.target.checked,this.refresh()}}>
          Utiliser un historique séparé pour ce compteur. Les relevés précédents restent associés à leur compteur.</label>`:p}
        <details><summary>${n.devices.filter(c=>c.id!==this.energy).length} appareils repris depuis Énergie</summary>
          <p class="quiet">Leurs kWh font partie de la consommation du foyer.</p>
          <ul class="list">${n.devices.filter(c=>c.id!==this.energy).map(c=>o`<li>${c.name}</li>`)}</ul>
        </details>
      </section>
      <section class="panel fields">
        <div class="between"><h2><span class="step">2</span> Contrat d’électricité</h2>
          <div class="tabs">${["hphc","base"].map(c=>o`<button type="button" aria-pressed=${c===a.mode}
            @click=${()=>{a.mode=c,this.current||(a.hp=(c==="base"?n.prices.base:n.prices.hp)?.value??""),this.refresh()}}>
            ${c==="base"?"Base":"HP / HC"}</button>`)}</div>
        </div>
        ${this.current?o`<div class="between"><div class="cluster">
          ${this.rates.map((c,f)=>o`<button type="button" class=${f===this.index?"primary":""}
            @click=${()=>{this.index=f,this.refresh()}}>${c.effective&&c.effective.length===10?w(c.effective):"Nouveau tarif"}</button>`)}</div>
          <button type="button" class="link" @click=${()=>{this.rates.push({...structuredClone(a),effective:""}),this.index=this.rates.length-1,this.refresh()}}>+ Nouveau tarif</button>
        </div>`:p}
        ${!this.current&&Object.keys(n.prices).length?o`<details><summary>Valeurs proposées par Home Assistant, à vérifier</summary>
          <ul class="list">${Object.values(n.prices).map(c=>o`<li>${c.id} <b>${c.value} ${c.unit||"\xB7 unit\xE9 non indiqu\xE9e"}</b></li>`)}</ul>
          </details>`:p}
        ${Et(this.index,o`<div class="columns">
          ${d("hp",a.mode==="base"?"Prix TTC \xB7 \u20AC/kWh":"Heures pleines TTC \xB7 \u20AC/kWh")}
          ${a.mode==="hphc"?d("hc","Heures creuses TTC \xB7 \u20AC/kWh"):p}
          ${d("monthly","Abonnement TTC \xB7 \u20AC/mois")}
          <label>Date d’effet<input type="date" name="effective" min="2000-01-01" max="2099-12-31" required
            .value=${a.effective} @input=${c=>{a.effective=c.target.value,this.refresh()}}></label>
        </div>`)}
        ${!this.current&&n.prices.monthly&&!n.prices.monthly.unit?o`<small class="warn">L’abonnement proposé n’a pas d’unité. Vérifiez le montant mensuel TTC.</small>`:p}
        ${a.mode==="hphc"?o`<div class="divider"></div>
          <div class="between"><h3>Plages d’heures creuses</h3>
            <button type="button" class="link" ?disabled=${a.slots.length>=8}
             @click=${()=>{a.slots.push(["",""]),this.refresh()}}>+ Ajouter une plage</button></div>
          ${a.slots.map((c,f)=>o`<div class="slot">
            <input type="time" aria-label="Début HC ${f+1}" required .value=${c[0]}
              @input=${h=>{c[0]=h.target.value,this.refresh()}}>
            <span>à</span><input type="time" aria-label="Fin HC ${f+1}" required .value=${c[1]}
              @input=${h=>{c[1]=h.target.value,this.refresh()}}>
            <button type="button" aria-label="Retirer la plage ${f+1}" @click=${()=>{a.slots.splice(f,1),this.refresh()}}>×</button></div>`)}
          ${a.slots.length?o`<small>Indiquez toutes les plages de votre contrat. Une plage peut traverser minuit.</small>`:o`<small class="warn">Sans horaires, seuls les kWh et l’abonnement seront connus pour ce tarif.</small>`}
        `:p}
        ${this.rates.length>1?o`<button type="button" class="link" @click=${()=>{this.rates.splice(this.index,1),this.index=this.rates.length-1,this.refresh()}}>Retirer ce tarif du formulaire</button>`:p}
        <label class="check"><input type="checkbox" name="confirm" required .checked=${this.confirmed}
          @change=${c=>{this.confirmed=c.target.checked,this.update()}}>
          Je confirme le compteur, les montants TTC, les dates et les horaires renseignés.</label>
      </section>
      ${i?o`<p role="alert" class="error">${i}</p>`:p}
      <div class="between">${this.current?o`<button type="button" @click=${s}>Annuler</button>`:o`<small>Vous pourrez autoriser Enedis depuis le tableau de bord.</small>`}
        <button class="primary" type="submit" ?disabled=${e||!this.energy}>${e?"Enregistrement\u2026":this.current?"Enregistrer":"Ouvrir le tableau de bord"}</button>
      </div>
    </form>`}};var Be={hp:"Heures pleines",hc:"Heures creuses",base:"Tarif Base",unallocated:"Non ventil\xE9",sub:"Abonnement"},ns=new Intl.NumberFormat("fr-FR",{maximumFractionDigits:4});function Ct(r,e){let t=e?T:x,s=e?1e4:1e3;return r!=null&&r>0&&r<s?"< "+t(s):t(r)}function as(r,e){let t=e?r.rates:r.energy,i=((e?r.cost:r.kwh)??0)-t.hp-t.hc-t.base;return{...t,unallocated:i,sub:e?r.sub??0:0}}function St(r,e,t,s,i,n,a,d){let l=yt(r,e),c=g=>t?(g.cost??0)+(g.sub??0):g.kwh??0,f=Math.max(...l.map(c),t?1e4:1e3),h=10**Math.floor(Math.log10(f/1e6)),m=Math.ceil(f/1e6/h*2)*h/2*1e6,u=l.map(g=>Ct(t?g.cost==null&&g.sub==null?null:c(g):g.kwh,t)),v=l.map(g=>as(g,t)),b=Math.min(d,1370)-(d<590?80:110),y=d>=1050?19:d>=800?25:36,A=Math.max(y,b/Math.max(1,l.length)),R=Math.max(0,...u.map(g=>g.length))*7+14,C=Math.max(1,Math.ceil((R+Math.max(0,R-A)/2)/A)),E=-C,S=u.map((g,$)=>g==="\u2014"||$-E<C?!1:(E=$,!0)),le=Math.max(1,Math.ceil(54/A)),Y=l.reduce((g,$,P)=>$.seconds?P:g,-1),k=s>=0&&s<l.length?s:Y>=0?Y:l.reduce((g,$,P)=>$.elapsed>0&&t&&$.sub!=null?P:g,-1),_=l[k];_&&u[k]!=="\u2014"&&S.forEach((g,$)=>{Math.abs($-k)<C&&(S[$]=$===k)});let Ze=(g,$)=>{let P=g.currentTarget.closest(".chart").querySelectorAll(".bars button"),ce=Math.max(0,Math.min(P.length-1,k+$)),M=P[ce];M&&(i(ce),M.focus({preventScroll:!0}),M.scrollIntoView({block:"nearest",inline:"center",behavior:"instant"}))},Je=g=>[!g.elapsed&&!g.seconds?"\xC0 venir":g.seconds?g.seconds<g.elapsed?"Relev\xE9s partiels":"":"Sans relev\xE9s",t&&g.unpriced?"Co\xFBt incomplet":"",g.sources.size?"Sources retenues \xB7 "+[...g.sources].join(", "):""].filter(Boolean),Dt=e==="Ann\xE9e"?"mois":e!=="Jour"||l[0]?.day?"jour":l.length&&l.every(g=>g.duration===1800)?"demi-heure":l.every(g=>g.duration===3600)?"heure":"cr\xE9neau",Se=Object.keys(Be).filter(g=>v.some($=>$[g]>0)||g==="unallocated"&&l.some($=>$.unpriced)||g==="sub"&&t&&l.some($=>$.sub!=null));return o`<section class="panel chart" aria-label="Graphique">
    <div class="between"><h2>${t?"D\xE9penses":"Consommation"} par ${Dt}</h2>
      <div class="tabs" role="group" aria-label="Unité du graphique du foyer"><button aria-pressed=${t} @click=${()=>n(!0)}>€</button>
        <button aria-pressed=${!t} @click=${()=>n(!1)}>kWh</button></div></div>
    <div class="plot">
      <div class="axis" aria-hidden="true">${[4,3,2,1,0].map(g=>o`<span>${ns.format(m*g/4/1e6)}</span>`)}</div>
      <div class="plot-scroll"><div class="bars" style="min-width:${l.length*y}px">${l.map((g,$)=>{let P=Se.filter(M=>v[$][M]>0),ce=[g.long,u[$],...Je(g)].join(" \xB7 ");return o`<button class=${$===k?"selected":""} aria-pressed=${$===k} aria-label=${ce}
          @focus=${()=>i($)} @pointerenter=${M=>{M.pointerType==="mouse"&&i($)}} @click=${()=>i($)}>
          ${P.map((M,qt)=>o`<span aria-hidden="true" class="segment ${M} ${qt===P.length-1?"top":""}"
            style="height:${v[$][M]/m*100}%"></span>`)}
          ${g.elapsed&&!g.seconds?o`<span aria-hidden="true" class="hole"></span>`:p}
          ${S[$]?o`<span aria-hidden="true" class="bar-value"
            style="bottom:calc(${c(g)/m*100}% + 4px)">${u[$]}</span>`:p}
          ${$%le===0?o`<em aria-hidden="true">${g.label}</em>`:p}
        </button>`})}</div></div>
    </div>
    ${l.length*y>b?o`<div class="chart-navigation">
      <button class="square" aria-label="Barre précédente" ?disabled=${k<1}
        @click=${g=>Ze(g,-1)}>←</button>
      <span>Faire défiler les barres</span>
      <button class="square" aria-label="Barre suivante" ?disabled=${k===l.length-1}
        @click=${g=>Ze(g,1)}>→</button>
    </div>`:p}
    <div class="legend">${Se.map(g=>o`<span><i class=${g}></i>${Be[g]}</span>`)}
      ${l.some(g=>g.elapsed&&!g.seconds)?o`<span><i class="void"></i>Sans relevés</span>`:p}
    </div>
    <div class="barinfo">${_?o`<p><b>${_.long} · ${u[k]}</b>
      ${Je(_).map(g=>" \xB7 "+g)}
      ${t&&_.unpriced&&_.kwh!=null?o` · ${x(_.kwh-_.energy.hp-_.energy.hc-_.energy.base)} sans tarif attribué`:p}
      ${_.day&&e!=="Jour"?o` · <button class="link" @click=${()=>a(_.day)}>Voir ${e==="Ann\xE9e"?"le mois":"le jour"}</button>`:p}</p>
      <p>${Se.filter(g=>v[k][g]>0||g==="sub"&&_.sub!=null).map(g=>o`<span>${Be[g]} ${Ct(v[k][g],t)}</span>`)}</p>`:"Aucun relev\xE9 sur cette p\xE9riode"}</div>
  </section>`}var Mt=(r,e,t)=>{let s=new Map;for(let i=e;i<=t;i++)s.set(r[i],i);return s},Tt=xe(class extends X{constructor(r){if(super(r),r.type!==wt.CHILD)throw Error("repeat() can only be used in text expressions")}dt(r,e,t){let s;t===void 0?t=e:e!==void 0&&(s=e);let i=[],n=[],a=0;for(let d of r)i[a]=s?s(d,a):a,n[a]=t(d,a),a++;return{values:n,keys:i}}render(r,e,t){return this.dt(r,e,t).values}update(r,[e,t,s]){let i=_t(r),{values:n,keys:a}=this.dt(e,t,s);if(!Array.isArray(i))return this.ut=a,n;let d=this.ut??=[],l=[],c,f,h=0,m=i.length-1,u=0,v=n.length-1;for(;h<=m&&u<=v;)if(i[h]===null)h++;else if(i[m]===null)m--;else if(d[h]===a[u])l[u]=I(i[h],n[u]),h++,u++;else if(d[m]===a[v])l[v]=I(i[m],n[v]),m--,v--;else if(d[h]===a[v])l[v]=I(i[h],n[v]),K(r,l[v+1],i[h]),h++,v--;else if(d[m]===a[u])l[u]=I(i[m],n[u]),K(r,i[h],i[m]),m--,u++;else if(c===void 0&&(c=Mt(a,u,v),f=Mt(d,h,m)),c.has(d[h]))if(c.has(d[m])){let b=f.get(a[u]),y=b!==void 0?i[b]:null;if(y===null){let A=K(r,i[h]);I(A,n[u]),l[u]=A}else l[u]=I(y,n[u]),K(r,i[h],y),i[b]=null;u++}else we(i[m]),m--;else we(i[h]),h++;for(;u<=v;){let b=K(r,l[v+1]);I(b,n[u]),l[u++]=b}for(;h<=m;){let b=i[h++];b!==null&&we(b)}return this.ut=a,ye(r,l),D}});var os=$e`<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.85"
  stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M4 3h16v18H4Zm0 5h16M8 5.5h.1M16 14a4 4 0 1 1-8 0 4 4 0 0 1 8 0Z" /></svg>`,ls=[0,0,null,0,0,0,0,0];function cs(r){let e=0;for(let t of r)e=Math.imul(e,31)+t.codePointAt(0);return Math.floor((Math.imul(e,2654435769)>>>0)*360/2**32)}function Rt(r,e,t,s,i){let n=r.config?.devices??[],a=e?r.totals.cost:r.totals.energy,d=r.totals.elapsed??r.totals.duration,l=e?T:x,c=n.map(f=>{let[h,m,u,v,b,y,A,R]=r.devices[f.id]??ls;return{m:f,kwh:h,seconds:m,unpriced:v,value:e?u:m?h:null,hp:e?A:b,hc:e?R:y}}).sort((f,h)=>(h.value??-1)-(f.value??-1)||h.kwh-f.kwh);return o`<section class="panel devices">
    <div class="between"><div><h2 class="row title">${os}Appareils</h2><small>Déjà inclus dans le foyer</small></div>
      ${c.length?o`<div class="tabs" role="group" aria-label="Unité des appareils">
        <button aria-pressed=${e} @click=${()=>t(!0)}>€</button>
        <button aria-pressed=${!e} @click=${()=>t(!1)}>kWh</button></div>`:p}</div>
    ${c.length?p:o`<p class="quiet">Aucun appareil suivi dans le tableau de bord Énergie.</p>`}
    <div class="deviceList">${Tt(c.slice(0,s?void 0:5),({m:f})=>f.id,({m:f,kwh:h,seconds:m,value:u,unpriced:v,hp:b,hc:y})=>{let A=m>0&&m<d,R=e&&m>0&&(u==null||A||v>0),C=b>0&&y>0&&b+y===u,E=a>0&&u!=null?Math.min(100,u/a*100):0,S=C?E*b/u:E,le=f.parent?n.find(k=>k.id===f.parent)?.name??f.parent:"",Y=o`<b><i aria-hidden="true"></i>${f.name}</b>`;return o`<div class="device" style="--device-hue:${cs(f.id)}">
        <div class="device-name">${d||m?o`<details class="device-detail">
          <summary>${Y}</summary>
          <p>Couverture des relevés · ${L(m)} sur ${L(d)}${e&&m?" \xB7 "+x(h):""}</p>
          ${C?o`<p class="device-split"><span><i aria-hidden="true"></i>HP ${l(b)}</span>
            <span><i class="device-hc" aria-hidden="true"></i>HC ${l(y)}</span></p>`:p}</details>`:Y}
          ${le?o`<small>Inclus dans ${le}</small>`:p}
          ${A?o`<small>Relevés partiels</small>`:d&&!m?o`<small>Sans relevés</small>`:p}</div>
        <div class="track" aria-hidden="true"><i style="width:${S}%"></i>
          ${C?o`<i class="device-hc" style="width:${E-S}%"></i>`:p}</div>
        <div class="device-value"><b>${l(u)}</b>
          ${R?o`<small class="warn">Coût incomplet</small>`:p}</div>
      </div>`})}</div>
    ${c.length>5?o`<button class="link" aria-expanded=${s} @click=${i}>
      ${s?"R\xE9duire":"Voir les "+c.length+" appareils"}</button>`:p}
  </section>`}var _e=r=>new Date(r*1e3).toLocaleString("fr-FR",{timeZone:"Europe/Paris",dateStyle:"short",timeStyle:"short"}),Oe=(r,e)=>r===e?w(r):"Du "+w(r)+" au "+w(e);function Pt(r){return!r.ranges||r.ranges.length<=1?o`<span>${Oe(r.first,r.last)}</span>`:o`<details><summary>${Oe(r.first,r.last)} · ${r.days} jours reçus</summary>
    <ul class="list">${r.ranges.map(([e,t])=>o`<li>${Oe(e,t)}</li>`)}</ul></details>`}async function ds(r){return new Promise((e,t)=>{let s=new FileReader;s.onload=()=>e(String(s.result).split(",")[1]),s.onerror=()=>t(new Error),s.readAsDataURL(r)})}var ke=class{constructor(e,t){this.hass=e;this.update=t;this.checked=!1;this.error="";this.done=!1;this.working=""}async run(e,t){if(!this.working){this.error="",this.working=e,this.done=!1,this.update();try{await t()}catch(s){let i=s,n=i?.body??i,a=n?.error;this.error=a==="file"&&n.message?n.message:a==="meter_mismatch"?"Ce fichier correspond \xE0 un autre compteur. Aucun relev\xE9 import\xE9.":a==="expired"?"Cet aper\xE7u a expir\xE9. S\xE9lectionnez \xE0 nouveau le fichier.":a==="size"?"Choisissez un fichier de 8 Mio maximum.":"Impossible de traiter le fichier. V\xE9rifiez le format et la connexion."}finally{this.working="",this.update()}}}read(e){return this.run("Lecture du fichier\u2026",async()=>{if(this.checked=!1,this.preview=void 0,!e.size||e.size>8*1024*1024){this.error="Choisissez un fichier non vide de 8 Mio maximum.";return}this.preview=await this.hass.callApi("POST","eleconomy/file",{action:"file_preview",content:await ds(e)})})}apply(e){return this.run("Import en cours\u2026",async()=>{let t=this.preview;!t||!this.checked||(e.csv=await this.hass.callApi("POST","eleconomy/panel",{action:"file_apply",preview:t.preview,confirmed:!0}),this.preview=void 0,this.done=!0)})}discard(){let e=this.preview;this.preview=void 0,this.error="",this.checked=!1,e&&this.hass.callApi("POST","eleconomy/panel",{action:"file_cancel",preview:e.preview}).catch(()=>{}),this.update()}get busy(){return!!this.working}render(e,t){let s=this.preview,i=e.csv,n=this.busy||t;return o`<section class="file-import fields" aria-label="Fichier Enedis">
      <div class="between"><div><h3>Fichier Enedis</h3>
        <small>Export de consommation · 8 Mio maximum</small></div>
        <button type="button" class="file-picker" ?disabled=${n}
          @click=${a=>a.currentTarget.nextElementSibling.click()}>
          ${s?"Changer de fichier":"Importer un CSV Enedis ou un XLSX"}</button>
        <input hidden type="file" aria-label="Choisir le fichier Enedis" accept=".csv,.xlsx"
          @change=${a=>{let d=a.target,l=d.files?.[0];d.value="",l&&this.read(l)}}></div>
      ${this.working?o`<small role="status">${this.working}</small>`:p}
      ${this.error?o`<p class="error" role="alert">${this.error}</p>`:p}
      ${s?o`<div class="preview fields">
        <h3>Aperçu avant import · ${s.format.toUpperCase()}</h3>
        <div class="between">${Pt(s)}<b>${x(s.energy)} lus</b></div>
        <small>${s.rows} mesure(s) retenue(s) · ${s.rejected} ligne(s) écartée(s)</small>
        ${s.rejected?o`<ul class="list">${Object.entries(s.reasons).map(([a,d])=>o`<li>${a}<b>${d}</b></li>`)}</ul>`:p}
        ${s.daily?o`<p class="warn">Totaux journaliers uniquement. Sans courbe Enedis complète, ces totaux remplacent les relevés locaux du jour. Aucune répartition HP/HC ni courbe horaire ne sera inventée. Le coût HP/HC restera incomplet.</p>`:o`<p>La courbe Enedis prime. Les relevés locaux ne complètent que les créneaux libres, sans découper de cumul.</p>`}
        ${s.identified?p:o`<small>Ce fichier ne précise pas le numéro du compteur. Vérifiez son origine.</small>`}
        <label class="check"><input type="checkbox" name="confirm-file" .checked=${this.checked}
          @change=${a=>{this.checked=a.target.checked,this.update()}}>
          Je confirme qu’il s’agit de la consommation de ${e.config.name}, hors production et injection.</label>
        <div class="between"><button ?disabled=${n} @click=${()=>this.discard()}>Annuler l’import</button>
          <button class="primary" ?disabled=${n||!this.checked} @click=${()=>this.apply(e)}>Valider l’import</button></div>
      </div>`:p}
      ${i?o`<div class="fields last-file" role="status">
        <b>${this.done?"Import termin\xE9":"Dernier import"} · ${i.format.toUpperCase()} · ${_e(i.at)}</b>
        ${Pt(i)}<small>${x(i.energy)} lus · ${i.rows} mesure(s) · ${i.rejected} ligne(s) écartée(s)
        ${i.daily?" \xB7 Totaux journaliers sans d\xE9tail horaire":""}</small>
      </div>`:p}
    </section>`}};var zt=Te`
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
.setup h2,.metric h2,.row.title{display:flex;align-items:center;gap:9px}.step{display:grid;place-items:center;width:25px;height:25px;background:var(--tint);color:var(--accent);font-size:14px;border-radius:50%}
.columns,.metrics{display:grid;gap:16px;grid-template-columns:repeat(2,minmax(0,1fr))}
.fields{display:grid;gap:14px}.fields label{display:grid;min-width:0;gap:6px;align-content:start;color:var(--muted);font-size:13px;font-weight:550;overflow-wrap:anywhere}
.fields input,.fields select{width:100%;color:var(--text);font-size:15px;font-weight:450}
.fields label.check{display:flex;align-items:flex-start;gap:9px;font-size:14px;color:var(--text);cursor:pointer}
.fields input[type=checkbox]{width:17px;min-height:17px;margin:2px 0 0;accent-color:var(--accent);flex-shrink:0}
.slot{display:flex;align-items:center;gap:9px}.slot input{max-width:140px}.slot span{font-size:13px;color:var(--muted)}
.divider{height:1px;background:var(--line);margin:2px 0}.notice{font-size:14px;min-width:0;color:var(--muted)}
.notice .progressLabel+.progressLabel:before{content:'·';padding-right:7px}.warn,.error{color:var(--amber)}.error{padding:12px;background:color-mix(in srgb,var(--amber) 9%,var(--card));border-radius:8px}
.tabs{display:inline-flex;padding:4px;border-radius:12px;background:var(--card);border:1px solid var(--line);gap:2px}
.tabs button{background:transparent;min-height:35px;padding:7px 14px;border:0;border-radius:8px}
.tabs button[aria-pressed=true]{background:var(--tint);color:var(--accent)}
.period{margin-bottom:18px}.calendar{position:relative;display:grid;place-items:center;min-height:40px;padding:5px;font-weight:650;font-size:15px;text-align:center;min-width:160px}
.calendar input{opacity:0;cursor:pointer;position:absolute;inset:0;width:100%;height:100%}.calendar input::-webkit-calendar-picker-indicator{position:absolute;inset:0;width:100%;height:100%;cursor:pointer}.calendar:focus-within{outline:2px solid var(--accent)}
.metric{padding:23px 26px}.metric svg,.title svg{color:var(--accent)}.metric h2{font-size:16px}.amount{font-size:clamp(28px,3.8cqi,42px);display:block;letter-spacing:-1.3px;font-weight:720;line-height:1.3;margin:10px 0 5px;overflow-wrap:anywhere}
.metric p{color:var(--muted);font-size:14px}.status{margin:14px 0 18px;font-size:14px;color:var(--muted)}.status .notice{gap:7px}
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
.device-value{text-align:right}.device small{display:block}.device-value .warn{white-space:nowrap}
.device .track{display:flex;background:var(--line);height:8px;border-radius:8px;overflow:hidden}
.device .track i{display:block;height:100%;background:var(--device-color)}.device i.device-hc{background:var(--device-light)}
.device-detail p{color:var(--muted);font-size:12px}.device-detail summary{min-height:24px;color:var(--text);padding:0}
.device-detail summary::marker{font-size:.77em;color:var(--muted)}
.device-detail summary:hover,.device-detail summary:focus-visible{color:var(--accent)}
.estimate{padding:10px 15px;margin-top:12px;border:1px solid var(--line);border-radius:13px;background:var(--card)}
.estimate summary{display:flex;align-items:center;gap:6px 12px;flex-wrap:wrap;font-size:14px;color:var(--muted)}
.estimate summary b{margin-left:auto;color:var(--text);font-size:16px}
.estimate summary::after{content:"⌄";color:var(--accent);font-size:17px}
.estimate[open] summary::after{transform:rotate(180deg)}.estimate small{display:block;margin-top:6px}
.setup.back button{color:var(--accent)}.setup.back{margin-bottom:10px}
.file-import .preview{padding:16px;border:1px solid var(--line);background:var(--bg);border-radius:12px}
.file-import .last-file{gap:4px;padding-left:12px;border-left:3px solid var(--accent);font-size:14px}
.file-import input[hidden]{display:none}
.file-picker{color:var(--accent);border-color:var(--accent)}
.connect{max-width:670px;margin:18px auto}.connect a{color:var(--accent)}progress{width:100%;accent-color:var(--accent);height:12px}.spin{margin:16vh auto;text-align:center}
@container(max-width:590px){.estimate{padding:9px 12px;margin-top:9px}.estimate summary{display:grid;grid-template-columns:1fr auto auto;font-size:12px;gap:7px}.estimate summary b{font-size:13px;max-width:125px;text-align:right}.file-picker{width:100%}}
@container(max-width:790px){.period{gap:12px}.period>.cluster{width:100%;justify-content:space-between}.panel{padding:17px}.metric{padding:17px 19px}.chart .between{gap:7px}.brand{width:143px}.tabs button{padding-inline:11px}}
@container(max-width:590px){main{padding:0 12px 30px}.columns{grid-template-columns:1fr}.metrics{gap:9px}.metric{padding:14px 12px}.metric h2{font-size:13px;gap:4px}.metric h2 svg{width:16px;height:16px}.metric p{font-size:12px}.amount{font-size:clamp(21px,5.6cqi,31px);letter-spacing:-.7px}
header{padding:15px 0;gap:9px}.brand{width:123px}.hideSmall{display:none}.live{font-size:12px;gap:5px}.tag{font-size:11px}.tabs.periods{display:grid;width:100%;grid-template-columns:repeat(4,1fr)}.periods button{padding-inline:5px}
.calendar{min-width:0;flex:1;font-size:13px}.period .cluster{gap:4px}.period button.square{padding:7px}.chart h2{font-size:15px}.chart{padding-inline:12px}.plot{--plot-height:146px;gap:7px}.bars button,.axis{font-size:10px}.device{grid-template-columns:minmax(0,1fr) auto;gap:5px}.device .track{grid-row:2;grid-column:1/-1}.flow{gap:13px}.setup{margin-top:6px}.setup .primary{width:100%}.fields input,.fields select{font-size:16px}.panel{border-radius:14px}.metric .unit{font-size:.77em}.barinfo{min-height:42px}}
@container(max-width:355px){.metrics{grid-template-columns:1fr}.metric h2{font-size:15px}.amount{font-size:27px}.tabs button{padding-inline:5px}.periods button{font-size:12px}.chart h2{font-size:14px}}
`;var ps={settings:"M4 6h7m4 0h5M4 12h1m4 0h11M4 18h10m4 0h2M11 4v4m-6 2v4m9 2v4",left:"M15 5l-7 7 7 7",right:"M9 5l7 7-7 7",menu:"M3 5h18M3 12h18M3 19h18",wallet:"M20 6H5a2 2 0 0 1 0-4h13v4M3 4v15a2 2 0 0 0 2 2h15V6m0 5h-5v5h5m-3-2.5h.2",energy:"M7 2h11l-5 8h6L9 22l1-9H5Z",calendar:"M4 5h16v16H4Zm4-3v6m8-6v6M4 11h16m-11 5h6"},F=r=>$e`<svg viewBox="0 0 24 24" fill="none" stroke="currentColor"
  stroke-width="1.85" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d=${ps[r]} /></svg>`,us={meter:"Choisissez des capteurs compatibles et disponibles.",contracts:"V\xE9rifiez les tarifs et les dates d\u2019effet. Une seule version par date est possible.",date:"Renseignez la date d\u2019effet de chaque tarif.",price:"V\xE9rifiez les prix et l\u2019abonnement TTC.",slots:"V\xE9rifiez les plages d\u2019heures creuses.",time:"Renseignez une heure de d\xE9but et de fin.",overlap:"Deux plages d\u2019heures creuses se chevauchent.",consent:"Confirmez votre autorisation.",disconnect:"D\xE9connectez Enedis avant de changer de compteur.",switch:"Confirmez le changement de compteur.",meter_mismatch:"Ce PRM ne correspond pas au compteur d\xE9j\xE0 associ\xE9.",admin:"Un compte administrateur Home Assistant est n\xE9cessaire.",invalid:"V\xE9rifiez les informations saisies.",range:"Cette p\xE9riode n\u2019est pas disponible."},Ht={done:"Termin\xE9",reading:"Lecture en cours",running:"Import en cours",reauth:"Autorisation \xE0 renouveler",forbidden:"Acc\xE8s refus\xE9 \xB7 v\xE9rifiez votre autorisation",waiting:"En attente du prochain cr\xE9neau",error:"Lecture interrompue \xB7 reprise automatique",interrupted:"Lecture interrompue \xB7 reprise pr\xE9vue",invalid_payload:"R\xE9ponse non reconnue",limited:"Quota atteint",temporary:"Service indisponible",unexpected_status:"R\xE9ponse inattendue",off:"D\xE9connect\xE9"},hs={reset:"Rupture d\u2019index",gap:"Cr\xE9neaux de 5 min sans relev\xE9s",missing_statistics:"Statistiques absentes",unsupported_statistics:"Unit\xE9 ou statistique incompatible",invalid_statistics:"Statistiques invalides",index_jump:"\xC9cart entre index et somme",absent:"Aucun relev\xE9 re\xE7u",estimated:"Estimations \xE9cart\xE9es",unqualified:"Qualit\xE9 de mesure non pr\xE9cis\xE9e"},Ee=class extends U{constructor(){super(...arguments);this.narrow=!1;this.error="";this.busy=!1;this.connecting=!1;this.remoteBack=!1;this.period="Jour";this.anchor="";this.euro=!0;this.selected=-1;this.details=!1;this.more=!1;this.devicesEuro=!0;this.timer=0;this.seq=0;this.size=900;this.observer=new ResizeObserver(([t])=>{this.size=t.contentRect.width,this.requestUpdate()});this.opening=!1;this.follow=!0;this.chartView=""}static{this.styles=zt}static{this.properties={narrow:{type:Boolean}}}updated(){let t=this.renderRoot.querySelector(".plot-scroll");if(!t){this.chartView="";return}let s=t.querySelector("button.selected"),i=[this.period,this.report?.days[0]?.[0],t.clientWidth,t.scrollWidth].join("/");if(i!==this.chartView)if(this.chartView=i,s&&t.scrollWidth>t.clientWidth){let n=s.getBoundingClientRect();t.scrollLeft+=n.left-t.getBoundingClientRect().left+(n.width-t.clientWidth)/2}else t.scrollLeft=0}set hass(t){let s=!this.hostApi,i=this.report?.config?.power,n=this.hostApi;this.hostApi=t,s&&this.isConnected&&this.load(),(s||n?.themes?.darkMode!==t.themes?.darkMode||i&&n?.states[i]!==t.states[i])&&this.requestUpdate()}get hass(){return this.hostApi}connectedCallback(){super.connectedCallback(),this.observer.observe(this),this.hostApi&&this.load()}disconnectedCallback(){super.disconnectedCallback(),this.file?.discard(),this.file=void 0,this.seq++,window.clearTimeout(this.timer),this.observer.disconnect(),this.opening=!1}api(t,s={}){return this.hass.callApi("POST","eleconomy/panel",{action:t,...s})}fail(t){let s=t;this.error=us[s?.body?.error??s?.error??""]??"Lecture impossible. V\xE9rifiez la connexion puis r\xE9essayez."}top(){this.scrollTop=0,this.requestUpdate()}async load(){if(this.draft||this.connecting||!this.isConnected)return;let t=++this.seq;this.opening=!0,window.clearTimeout(this.timer);try{let s=this.report,i=s&&this.anchor?vt(this.anchor,this.period,s.today,s.earliest):{},n=await this.api("open",i);if(t!==this.seq)return;if(this.error="",this.report=n,!n.config)this.draft=new ae(n.catalog,null,()=>this.requestUpdate());else if((!this.anchor||this.follow&&s?.today!==n.today)&&(this.anchor=n.today,n.days.at(-1)?.[0]!==this.anchor)){this.load();return}}catch(s){t===this.seq&&this.fail(s)}finally{if(t===this.seq){this.opening=!1,this.requestUpdate();let s=["running","reading"].some(i=>i===this.report?.local.state||i===this.report?.remote.state);!this.draft&&!this.connecting&&this.isConnected&&(this.timer=window.setTimeout(()=>{this.load()},s?1800:3e4))}}}async change(t){if(!this.busy){this.busy=!0,this.error="",this.seq++,window.clearTimeout(this.timer),this.requestUpdate();try{await t()}catch(s){this.fail(s)}finally{this.busy=!1,this.requestUpdate()}}}home(){if(!this.file?.busy)return this.file?.discard(),this.file=void 0,this.connecting=!1,this.draft=void 0,this.error="",this.top(),this.load()}settings(){return this.change(async()=>{let t=await this.api("settings");this.report={...this.report,...t},this.draft=new ae(t.catalog,t.config,()=>this.requestUpdate()),this.file=new ke(this.hass,()=>this.requestUpdate()),this.top()})}save(){if(!this.file?.busy)return this.change(async()=>{await this.api("save",{form:this.draft.payload}),this.details=!1,await this.home()})}remote(){this.seq++,window.clearTimeout(this.timer),this.remoteBack=!!this.draft,this.connecting=!0,this.error="",this.top()}authorize(t){t.preventDefault();let s=t.target,i=new FormData(s),n=this.report?.demo,a={meter:n?"00000000000000":i.get("meter"),token:n?"demo":i.get("token"),consent:i.get("consent")==="on"};return s.reset(),this.change(async()=>{await this.api("connect",a),await this.home()})}go(t,s=this.period){let i=this.report;this.anchor=t>i.today?i.today:t<i.earliest?i.earliest:t,this.period=s,this.selected=-1,this.details=!1,this.follow=this.anchor===i.today,this.load(),this.requestUpdate()}live(){let t=this.report?.config?.power;if(!t)return p;let s=this.hass.states[t],i=s?.attributes.unit_of_measurement,n=Number(s?.state)*(i==="kW"?1e3:1),a=Number.isFinite(n)&&["kW","W"].includes(i);return o`<span class="live" title="Puissance en direct">${a?o`<i></i> ${gt(n)} W`:"Direct indisponible"}</span>`}remoteForm(){let t=this.report.demo;return o`<form class="connect flow" @submit=${this.authorize}>
      <h1>Historique Enedis</h1>
      <section class="panel fields">
        ${t?o`<p>Simulation locale sur une courbe fictive. Aucune connexion externe et aucun identifiant à saisir.</p>`:o`<p>Depuis le portail MyElectricalData V2, autorisez l’accès Enedis à la courbe de consommation du compteur. Retrouvez le PRM et le secret dans les paramètres API.</p>
         <a href="https://www.v2.myelectricaldata.fr/" target="_blank" rel="noopener noreferrer" referrerpolicy="no-referrer">Autoriser sur MyElectricalData ↗</a>
         <label>PRM du compteur · 14 chiffres<input type="password" name="meter" autocomplete="off" inputmode="numeric" pattern="[0-9]{14}" maxlength="14" required></label>
         <label>Secret client personnel<input type="password" name="token" autocomplete="new-password" maxlength="4096" required></label>
         <small>Stockage privé dans Home Assistant. Utilisez une connexion sécurisée. Ne partagez jamais ces identifiants.</small>`}
        <p class="quiet">Import en arrière-plan sur 365 jours, par lots de 7 jours au maximum. Une lecture toutes les 12 h pendant la reprise, selon les disponibilités de la passerelle.</p>
        <label class="check"><input type="checkbox" name="consent" required>
          ${t?"J\u2019autorise la simulation sur le compteur fictif.":"J\u2019autorise la lecture Enedis via cette passerelle et confirme que le PRM correspond au compteur du foyer."}</label>
      </section>
      ${this.error?o`<p class="error" role="alert">${this.error}</p>`:p}
      <div class="between"><button type="button" @click=${()=>{this.remoteBack?(this.connecting=!1,this.error="",this.top()):this.home()}}>Retour</button>
       <button class="primary" ?disabled=${this.busy}>${t?"Simuler l\u2019import":"Connecter Enedis"}</button></div>
    </form>`}job(t,s){if(!s.total)return p;let i=s.next?_e(s.next):"",n={backfill:"D\xE9lai de 12 h entre deux lots d\u2019historique",routine:"Lecture quotidienne, d\xE9lai de 24 h",empty:"Aucun relev\xE9 exploitable re\xE7u pour ce lot",unavailable:"Aucun relev\xE9 disponible ou service indisponible",limited:"Limite de lecture du fournisseur atteinte",temporary:"Service temporairement indisponible"};return o`<div class="fields">
      <div class="between"><b>${t} · ${Ht[s.state??""]??"En attente"}</b><span>${s.done} / ${s.total} jours traités</span></div>
      <progress aria-label=${t} value=${s.done} max=${s.total}></progress>
      <small>${s.covered} complets · ${s.partial} partiels · ${s.empty} sans relevés · ${x(s.energy)} lus à la source</small>
      ${s.last?o`<small>Dernière lecture réussie le ${_e(s.last)}
        ${s.received?o`<br>Dates reçues · ${s.received.length?s.received.map(a=>w(a,{dateStyle:"short"})).join(", "):"Aucun relev\xE9 exploitable"}`:o`<br>Dates du lot non enregistrées par la version précédente`}</small>`:p}
      ${n[s.reason??s.state??""]?o`<small>${n[s.reason??s.state??""]}</small>`:p}
      ${i&&s.enabled&&!["reauth","forbidden"].includes(s.state??"")?o`<small>Prochaine lecture possible le ${i}</small>`:p}
    </div>`}imports(t){return o`<section class="panel fields">
      <h2>Historique</h2>${this.job("Home Assistant",t.local)}
      <div><button ?disabled=${this.busy||t.local.state==="running"} @click=${()=>this.change(async()=>{await this.api("restart"),await this.home()})}>Relire l’historique local</button></div>
      <div class="divider"></div>
      ${this.draft?.changedMeter?o`<small>Enregistrez le changement de compteur avant d’importer des relevés.</small>`:this.file?.render(t,this.busy)}
      <div class="divider"></div>
      ${t.remote.enabled?o`${this.job("Enedis via MyElectricalData",t.remote)}
        <div class="cluster"><button @click=${this.remote}>Renouveler l’autorisation</button>
          <button @click=${()=>this.change(async()=>{await this.api("disconnect"),await this.home()})}>Déconnecter Enedis</button></div>
        <small>La déconnexion retire les identifiants locaux et conserve les relevés. Révoquez aussi l’accès chez le fournisseur.</small>`:o`<div class="between"><b>Enedis · non connecté</b><button @click=${this.remote}>Autoriser Enedis</button></div>`}
      <small>Enedis fait foi pour le foyer. Un créneau n’est compté qu’une fois. Les imports de fichiers ne sollicitent pas MyElectricalData.</small>
    </section>`}provenance(t){let s=t.totals,i=this.period==="Jour"?t.detail:null,n=i?$t(t):[],a=new Set(t.days.flatMap(d=>d[7].sources));return o`<section class="panel details">
      <div class="between"><h2>Détail des relevés</h2><button class="plain" @click=${()=>{this.details=!1,this.requestUpdate()}}>Fermer ×</button></div>
      <div class="columns"><div>
        <div class="line"><b>Couverture des relevés</b><span>${L(s.seconds)} sur ${L(s.elapsed)}</span></div>
        ${i?.graph.length?o`<div class="line"><span>Dernier relevé</span><b>${q(i.graph.at(-1)[1])==="00:00"?"24:00":q(i.graph.at(-1)[1])}</b></div>`:p}
        <div class="line"><span>Home Assistant</span><b>${x(!a.has("local")&&!s.local?null:s.local)}</b></div>
        <div class="line"><span>Enedis</span><b>${x(![...a].some(d=>d!=="local")&&!s.enedis?null:s.enedis)}</b></div>
        ${a.size?o`<small>Sources retenues · ${[...a].map(G).join(", ")}</small>`:p}
      </div><div>
        <div class="line"><b>Énergie valorisée</b><span>${x(s.priced)} sur ${x(s.energy)}</span></div>
        ${["hp","hc","base"].map(d=>s[d]?o`<div class="line"><span>${d.toUpperCase()} · ${x(s[d])}</span><b>${T(s[d+"_cost"])}</b></div>`:p)}
        ${s.unpriced?o`<p class="warn">${x(s.energy-s.priced)} sans prix certain. Vérifiez la date d’effet, les horaires et les relevés à cheval sur deux tarifs.</p>`:p}
        ${s.unknown?o`<p class="warn">${s.unknown} jour(s) sans contrat applicable.</p>`:p}
      </div></div>
      ${i?o`<div>
        ${n.length?o`<h3>Sans relevés</h3><p>${n.map(([d,l])=>q(d)+" \u2013 "+(q(l)==="00:00"?"24:00":q(l))).join(" \xB7 ")}</p>`:p}
        ${Object.entries(i.issues).map(([d,l])=>Object.keys(l).length?o`<p class="quiet">${G(d)} · ${Object.entries(l).map(([c,f])=>(hs[c]??c)+" \xD7 "+f).join(" \xB7 ")}</p>`:p)}
      </div>
      ${i.overlaps.length?o`<div><h3>Chevauchements</h3>
        <p class="quiet">Enedis prime sur Home Assistant lors des nouvelles lectures. Entre deux courbes Enedis, le pas le plus fin prime à couverture égale, puis le fichier. L’écart compare Home Assistant à Enedis sur les mêmes créneaux.</p>
        <ul class="list">${i.overlaps.map(([d,l,c])=>o`<li><span>${q(d)} · ${l.map(G).join(" + ")} retenu</span>
          <b>${c==null?"\xC9cart non comparable":c===0?"Concordance":x(c)}</b></li>`)}</ul></div>`:p}`:o`<div><p>${s.full} jours complets · ${s.partial} partiels · ${s.empty} sans relevés</p>
        <details><summary>Examiner les jours</summary><ul class="list">${t.days.map(([d,l,,,c,,,f])=>o`<li>
          <button class="link" @click=${()=>this.go(d,"Jour")}>${w(d)}</button>
          <span>${L(c)} / ${L(f.elapsed)} · ${x(l)}</span></li>`)}</ul></details></div>`}
      <details><summary>Avancement des imports</summary><div class="flow">${this.job("Home Assistant",t.local)}
        ${t.remote.enabled?this.job("Enedis",t.remote):"Enedis non connect\xE9"}</div></details>
    </section>`}dashboard(t){let s=t.totals,i=t.days[0][0],n=t.days.at(-1)[0],a=this.period,d=s.seconds<s.elapsed,l=s.unpriced>0||s.unknown>0,c=s.seconds===s.unpriced&&s.known!=null,f=t.days.some(u=>u[7].sources.includes("local")),h=t.days.some(u=>u[7].sources.some(v=>v!=="local")),m=t.remote;return o`<section class="between period">
      <div class="tabs periods">${ft.map(u=>o`<button aria-pressed=${a===u} @click=${()=>this.go(this.anchor,u)}>${u}</button>`)}</div>
      <div class="cluster">
        <button class="square" aria-label="Période précédente" ?disabled=${i<=t.earliest} @click=${()=>this.go(J(i,-1,a))}>${F("left")}</button>
        <label class="calendar">${bt(i,n,a)}
          <input type="date" aria-label="Choisir la date" .value=${this.anchor} min=${t.earliest} max=${t.today}
            @change=${u=>{let v=u.target.value;v&&this.go(v)}}></label>
        <button class="square" aria-label="Période suivante" ?disabled=${n>=t.today} @click=${()=>this.go(J(i,1,a))}>${F("right")}</button>
        <button aria-label="Période actuelle" ?disabled=${n>=t.today} @click=${()=>this.go(t.today)}>${F("calendar")}<span class="hideSmall">Aujourd’hui</span></button>
      </div>
    </section>
    <div class="metrics" data-ready>
      <section class="panel metric"><h2>${F("wallet")}Dépenses</h2><strong class="amount">${T(s.known)}</strong>
        <p>${c?"Abonnement seul \xB7 \xE9nergie non chiffr\xE9e":o`Énergie ${T(s.seconds>s.unpriced?s.cost:null)} · Abonnement ${T(s.unknown===t.days.length?null:s.subscription)}`}</p></section>
      <section class="panel metric"><h2>${F("energy")}Consommation</h2><strong class="amount">${x(s.seconds?s.energy:null)}</strong>
        <p>${h?f?"Enedis et "+t.config.name:"Enedis":t.config.name}</p></section>
    </div>
    <details class="estimate">
      <summary><span>Dépenses estimées en fin de mois</span>
        <b>${t.estimate.amount==null?"Donn\xE9es insuffisantes":T(t.estimate.amount)}</b></summary>
      <small>${w(t.estimate.month+"-01",{month:"long",year:"numeric"})} ·
        ${t.estimate.days} jour(s) complet(s) valorisé(s). Moyenne des coûts d’énergie des jours terminés,
        étendue au mois, puis ajout de l’abonnement une seule fois.
        Au moins deux journées complètes et un contrat couvrant le mois sont nécessaires.</small>
    </details>
    <div class="status">
      <div class="between"><div class="notice">
        <span class=${d||l?"warn":""}>${s.elapsed?s.seconds?d?"Relev\xE9s partiels":n===t.today?"\xC0 jour":"Complet":"Sans relev\xE9s":"Journ\xE9e en cours"}${l?" \xB7 Co\xFBt incomplet":""}</span>
        <button class="link" aria-expanded=${this.details} @click=${()=>{this.details=!this.details,this.requestUpdate()}}>${this.details?"Masquer le d\xE9tail":"Voir les relev\xE9s"}</button></div>
        <div class="notice">${t.local.state!=="done"?o`<span class="progressLabel">${t.local.state==="error"?"Import local interrompu":"Import local "+t.local.done+"/"+t.local.total}</span>`:p}
          ${m.enabled?o`<span class="progressLabel">Enedis ${["waiting","reading","done"].includes(m.state)?m.done+"/"+m.total:"\xB7 "+(Ht[m.state]??"En attente")}</span>`:o`<button class="link" @click=${this.remote}>Autoriser Enedis</button>`}</div>
      </div>
      ${this.details?this.provenance(t):p}
    </div>
    ${St(t,a,this.euro,this.selected,u=>{u!==this.selected&&(this.selected=u,this.requestUpdate())},u=>{this.euro=u,this.requestUpdate()},u=>this.go(u,a==="Ann\xE9e"?"Mois":"Jour"),this.size)}
    ${Rt(t,this.devicesEuro,u=>{this.devicesEuro=u,this.requestUpdate()},this.more,()=>{this.more=!this.more,this.requestUpdate()})}`}render(){let t=this.hostApi?.themes?.darkMode??matchMedia("(prefers-color-scheme: dark)").matches,s=this.report;return o`<main class=${t?"dark":""}>
      <header><div class="row">
        ${this.narrow?o`<button class="square plain" aria-label="Home Assistant" @click=${()=>this.dispatchEvent(new CustomEvent("hass-toggle-menu",{bubbles:!0,composed:!0}))}>${F("menu")}</button>`:p}
        <img class="brand" alt="Eleconomy" src="/eleconomy-assets/eleconomy-${t?"dark":"light"}.svg">
        ${s?.demo?o`<span class="tag">Démo</span>`:p}
      </div>
      ${s?.config&&!this.draft&&!this.connecting?o`<div class="cluster">${this.live()}
        <button aria-label="Paramètres" @click=${this.settings}>${F("settings")}<span class="hideSmall">Paramètres</span></button>
      </div>`:p}</header>
      ${this.connecting?this.remoteForm():this.draft?o`
        ${s?.config?o`<div class="setup back"><button class="plain" ?disabled=${this.busy||this.file?.busy} @click=${()=>this.home()}>← Retour à Eleconomy</button></div>`:p}
        ${this.draft.render(this.busy||!!this.file?.busy,()=>{this.save()},()=>{this.home()},this.error)}
        ${s?.config?o`<div class="setup">${this.imports(s)}</div>`:p}`:o`${this.error?o`<div role="alert" class="error between">${this.error}<button @click=${this.load}>Réessayer</button></div>`:p}
          ${s?.config&&s.days?this.dashboard(s):this.error?p:o`<p class="spin">Ouverture d’Eleconomy…</p>`}`}
    </main>`}};var Fe="M18 5.2A9.9 9.9 0 0 0 3.2 9.2H2a1.05 1.05 0 0 0 0 2.1h.65a9.9 9.9 0 0 0-.06 1.55H1.95a1.05 1.05 0 1 0 0 2.1h1.03a9.8 9.8 0 0 0 10.83 7.01l1.37-3.1a7.1 7.1 0 0 1-9.17-3.91h4.95a1.05 1.05 0 0 0 0-2.1h-5.4a7 7 0 0 1 .09-1.55h6.89a1.05 1.05 0 0 0 0-2.1H6.35a7.12 7.12 0 0 1 9.86-2.02Z",We="M21.05 2.1 12.6 13.95a.4.4 0 0 0 .32.64h4.1l-2.88 8.06c-.15.4.31.63.57.3l9.1-11.65a.4.4 0 0 0-.31-.65h-4.45l2.63-8.3c.14-.42-.36-.6-.63-.25Z",ms="M0 0h19v5H6v6h11v5H6v7h13v5H0Z M23 0h6v28h-6Z M50 20H36a5.6 5.6 0 0 0 9.6 2l3.6 3.3a11 11 0 1 1 1.1-6.5ZM36 16h9a4.5 4.5 0 0 0-9 0Z M72 12l-4 3.1a5.5 5.5 0 1 0 0 6.7l4 3.2a10.7 10.7 0 1 1 0-13Z",fs="M94 18a10.7 10.7 0 1 1-21.4 0 10.7 10.7 0 0 1 21.4 0Zm-5.8 0a4.9 4.9 0 1 0-9.8 0 4.9 4.9 0 0 0 9.8 0Z M97 8h5.6v2.3a8 8 0 0 1 14 5.5V28h-6V17c0-5.4-7.6-5.4-7.6.1V28h-6Z M141 18a10.7 10.7 0 1 1-21.4 0 10.7 10.7 0 0 1 21.4 0Zm-5.8 0a4.9 4.9 0 1 0-9.8 0 4.9 4.9 0 0 0 9.8 0Z M144 8h5.7v2.4a7.5 7.5 0 0 1 12 .5c5.4-6.8 14.6-3.9 14.6 5.5V28h-6V17c0-5.1-6.9-5.1-6.9 0v11h-6V17c0-5.1-7.4-5.1-7.4 0v11h-6Z M178 8h6.6l5.2 12.6L195 8h6.2l-9.8 22.8c-2.4 5.6-6 7.9-12.4 6.9-38.4-6-64.4-5.8-105.4-4.1 38.8-5.8 76.2-5.5 104.1-1.6 4.6.7 7.1.1 8.5-3.4Z",W=(r,e,t)=>`<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 ${r} ${e}" role="img" aria-labelledby="title"><title id="title">Eleconomy</title>${t}</svg>
`,Ce=(r,e)=>`<path fill="${r}" d="${Fe}"/><path fill="${e}" d="${We}"/>`,oe='<defs><linearGradient id="frame" x2="1" y2="1"><stop stop-color="#01434A"/><stop offset="1" stop-color="#061D24"/></linearGradient><linearGradient id="euro" x2="0" y2="1"><stop stop-color="#26DED1"/><stop offset=".65" stop-color="#14B8A6"/><stop offset="1" stop-color="#0B9C91"/></linearGradient><linearGradient id="bolt" x2="0" y2="1"><stop stop-color="#FFEC77"/><stop offset=".62" stop-color="#FACC15"/><stop offset="1" stop-color="#F3B605"/></linearGradient></defs>',Q=Ce("url(#euro)","url(#bolt)"),Ne=(r,e)=>W(64,64,`${oe}<rect width="64" height="64" rx="16" fill="${r}"/><g transform="translate(9 9) scale(1.92)">${e}</g>`),Ve=r=>`<g transform="translate(91 13) skewX(-11)" fill-rule="evenodd"><path fill="${r}" d="${ms}"/><path fill="url(#euro)" d="${fs}"/></g>`,yi={"eleconomy.svg":W(308,80,`${oe}<rect width="308" height="80" rx="14" fill="url(#frame)"/><g transform="translate(8 6) scale(2.8)">${Q}</g><path stroke="#72949A" opacity=".65" d="M81 13v54"/>${Ve("#fff")}<text x="89" y="66" fill="#B7C7CA" font-family="system-ui,sans-serif" font-size="12">Suivi \xB7 Analyse \xB7 Co\xFBt \xB7 \xC9conomies</text>`),"eleconomy-light.svg":W(293,48,`${oe}<g transform="scale(2)">${Q}</g><g transform="translate(-28 -10)">${Ve("#132B33")}</g>`),"eleconomy-dark.svg":W(293,48,`${oe}<g transform="scale(2)">${Q}</g><g transform="translate(-28 -10)">${Ve("#F5FAFC")}</g>`),"icon.svg":Ne("url(#frame)",Q),"icon-light.svg":Ne("#F8FBFB",Q),"icon-oled.svg":Ne("#000",Ce("#fff","#fff")),"icon-transparent.svg":W(24,24,`${oe}${Q}`),"icon-mono.svg":W(24,24,Ce("currentColor","currentColor")),"icon-24.svg":W(24,24,Ce("#14B8A6","#FACC15"))};window.customIcons??={};window.customIcons.eleconomy??={getIcon:async r=>({path:r==="brand"?Fe+" "+We:"",viewBox:"0 0 24 24"}),getIconList:async()=>[{name:"brand",keywords:["electricity","euro"]}]};customElements.get("eleconomy-panel")||customElements.define("eleconomy-panel",Ee);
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
