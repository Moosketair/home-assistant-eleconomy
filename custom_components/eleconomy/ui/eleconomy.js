var he=globalThis,me=he.ShadowRoot&&(he.ShadyCSS===void 0||he.ShadyCSS.nativeShadow)&&"adoptedStyleSheets"in Document.prototype&&"replace"in CSSStyleSheet.prototype,Pe=Symbol(),st=new WeakMap,te=class{constructor(e,t,s){if(this._$cssResult$=!0,s!==Pe)throw Error("CSSResult is not constructable. Use `unsafeCSS` or `css` instead.");this.cssText=e,this.t=t}get styleSheet(){let e=this.o,t=this.t;if(me&&e===void 0){let s=t!==void 0&&t.length===1;s&&(e=st.get(t)),e===void 0&&((this.o=e=new CSSStyleSheet).replaceSync(this.cssText),s&&st.set(t,e))}return e}toString(){return this.cssText}},it=r=>new te(typeof r=="string"?r:r+"",void 0,Pe),qe=(r,...e)=>{let t=r.length===1?r[0]:e.reduce((s,i,n)=>s+(a=>{if(a._$cssResult$===!0)return a.cssText;if(typeof a=="number")return a;throw Error("Value passed to 'css' function must be a 'css' function result: "+a+". Use 'unsafeCSS' to pass non-literal values, but take care to ensure page security.")})(i)+r[n+1],r[0]);return new te(t,r,Pe)},rt=(r,e)=>{if(me)r.adoptedStyleSheets=e.map(t=>t instanceof CSSStyleSheet?t:t.styleSheet);else for(let t of e){let s=document.createElement("style"),i=he.litNonce;i!==void 0&&s.setAttribute("nonce",i),s.textContent=t.cssText,r.appendChild(s)}},ze=me?r=>r:r=>r instanceof CSSStyleSheet?(e=>{let t="";for(let s of e.cssRules)t+=s.cssText;return it(t)})(r):r;var{is:Jt,defineProperty:Gt,getOwnPropertyDescriptor:Xt,getOwnPropertyNames:Kt,getOwnPropertySymbols:Qt,getPrototypeOf:Yt}=Object,fe=globalThis,nt=fe.trustedTypes,es=nt?nt.emptyScript:"",ts=fe.reactiveElementPolyfillSupport,se=(r,e)=>r,He={toAttribute(r,e){switch(e){case Boolean:r=r?es:null;break;case Object:case Array:r=r==null?r:JSON.stringify(r)}return r},fromAttribute(r,e){let t=r;switch(e){case Boolean:t=r!==null;break;case Number:t=r===null?null:Number(r);break;case Object:case Array:try{t=JSON.parse(r)}catch{t=null}}return t}},ot=(r,e)=>!Jt(r,e),at={attribute:!0,type:String,converter:He,reflect:!1,useDefault:!1,hasChanged:ot};Symbol.metadata??=Symbol("metadata"),fe.litPropertyMetadata??=new WeakMap;var P=class extends HTMLElement{static addInitializer(e){this._$Ei(),(this.l??=[]).push(e)}static get observedAttributes(){return this.finalize(),this._$Eh&&[...this._$Eh.keys()]}static createProperty(e,t=at){if(t.state&&(t.attribute=!1),this._$Ei(),this.prototype.hasOwnProperty(e)&&((t=Object.create(t)).wrapped=!0),this.elementProperties.set(e,t),!t.noAccessor){let s=Symbol(),i=this.getPropertyDescriptor(e,s,t);i!==void 0&&Gt(this.prototype,e,i)}}static getPropertyDescriptor(e,t,s){let{get:i,set:n}=Xt(this.prototype,e)??{get(){return this[t]},set(a){this[t]=a}};return{get:i,set(a){let p=i?.call(this);n?.call(this,a),this.requestUpdate(e,p,s)},configurable:!0,enumerable:!0}}static getPropertyOptions(e){return this.elementProperties.get(e)??at}static _$Ei(){if(this.hasOwnProperty(se("elementProperties")))return;let e=Yt(this);e.finalize(),e.l!==void 0&&(this.l=[...e.l]),this.elementProperties=new Map(e.elementProperties)}static finalize(){if(this.hasOwnProperty(se("finalized")))return;if(this.finalized=!0,this._$Ei(),this.hasOwnProperty(se("properties"))){let t=this.properties,s=[...Kt(t),...Qt(t)];for(let i of s)this.createProperty(i,t[i])}let e=this[Symbol.metadata];if(e!==null){let t=litPropertyMetadata.get(e);if(t!==void 0)for(let[s,i]of t)this.elementProperties.set(s,i)}this._$Eh=new Map;for(let[t,s]of this.elementProperties){let i=this._$Eu(t,s);i!==void 0&&this._$Eh.set(i,t)}this.elementStyles=this.finalizeStyles(this.styles)}static finalizeStyles(e){let t=[];if(Array.isArray(e)){let s=new Set(e.flat(1/0).reverse());for(let i of s)t.unshift(ze(i))}else e!==void 0&&t.push(ze(e));return t}static _$Eu(e,t){let s=t.attribute;return s===!1?void 0:typeof s=="string"?s:typeof e=="string"?e.toLowerCase():void 0}constructor(){super(),this._$Ep=void 0,this.isUpdatePending=!1,this.hasUpdated=!1,this._$Em=null,this._$Ev()}_$Ev(){this._$ES=new Promise(e=>this.enableUpdating=e),this._$AL=new Map,this._$E_(),this.requestUpdate(),this.constructor.l?.forEach(e=>e(this))}addController(e){(this._$EO??=new Set).add(e),this.renderRoot!==void 0&&this.isConnected&&e.hostConnected?.()}removeController(e){this._$EO?.delete(e)}_$E_(){let e=new Map,t=this.constructor.elementProperties;for(let s of t.keys())this.hasOwnProperty(s)&&(e.set(s,this[s]),delete this[s]);e.size>0&&(this._$Ep=e)}createRenderRoot(){let e=this.shadowRoot??this.attachShadow(this.constructor.shadowRootOptions);return rt(e,this.constructor.elementStyles),e}connectedCallback(){this.renderRoot??=this.createRenderRoot(),this.enableUpdating(!0),this._$EO?.forEach(e=>e.hostConnected?.())}enableUpdating(e){}disconnectedCallback(){this._$EO?.forEach(e=>e.hostDisconnected?.())}attributeChangedCallback(e,t,s){this._$AK(e,s)}_$ET(e,t){let s=this.constructor.elementProperties.get(e),i=this.constructor._$Eu(e,s);if(i!==void 0&&s.reflect===!0){let n=(s.converter?.toAttribute!==void 0?s.converter:He).toAttribute(t,s.type);this._$Em=e,n==null?this.removeAttribute(i):this.setAttribute(i,n),this._$Em=null}}_$AK(e,t){let s=this.constructor,i=s._$Eh.get(e);if(i!==void 0&&this._$Em!==i){let n=s.getPropertyOptions(i),a=typeof n.converter=="function"?{fromAttribute:n.converter}:n.converter?.fromAttribute!==void 0?n.converter:He;this._$Em=i;let p=a.fromAttribute(t,n.type);this[i]=p??this._$Ej?.get(i)??p,this._$Em=null}}requestUpdate(e,t,s,i=!1,n){if(e!==void 0){let a=this.constructor;if(i===!1&&(n=this[e]),s??=a.getPropertyOptions(e),!((s.hasChanged??ot)(n,t)||s.useDefault&&s.reflect&&n===this._$Ej?.get(e)&&!this.hasAttribute(a._$Eu(e,s))))return;this.C(e,t,s)}this.isUpdatePending===!1&&(this._$ES=this._$EP())}C(e,t,{useDefault:s,reflect:i,wrapped:n},a){s&&!(this._$Ej??=new Map).has(e)&&(this._$Ej.set(e,a??t??this[e]),n!==!0||a!==void 0)||(this._$AL.has(e)||(this.hasUpdated||s||(t=void 0),this._$AL.set(e,t)),i===!0&&this._$Em!==e&&(this._$Eq??=new Set).add(e))}async _$EP(){this.isUpdatePending=!0;try{await this._$ES}catch(t){Promise.reject(t)}let e=this.scheduleUpdate();return e!=null&&await e,!this.isUpdatePending}scheduleUpdate(){return this.performUpdate()}performUpdate(){if(!this.isUpdatePending)return;if(!this.hasUpdated){if(this.renderRoot??=this.createRenderRoot(),this._$Ep){for(let[i,n]of this._$Ep)this[i]=n;this._$Ep=void 0}let s=this.constructor.elementProperties;if(s.size>0)for(let[i,n]of s){let{wrapped:a}=n,p=this[i];a!==!0||this._$AL.has(i)||p===void 0||this.C(i,void 0,n,p)}}let e=!1,t=this._$AL;try{e=this.shouldUpdate(t),e?(this.willUpdate(t),this._$EO?.forEach(s=>s.hostUpdate?.()),this.update(t)):this._$EM()}catch(s){throw e=!1,this._$EM(),s}e&&this._$AE(t)}willUpdate(e){}_$AE(e){this._$EO?.forEach(t=>t.hostUpdated?.()),this.hasUpdated||(this.hasUpdated=!0,this.firstUpdated(e)),this.updated(e)}_$EM(){this._$AL=new Map,this.isUpdatePending=!1}get updateComplete(){return this.getUpdateComplete()}getUpdateComplete(){return this._$ES}shouldUpdate(e){return!0}update(e){this._$Eq&&=this._$Eq.forEach(t=>this._$ET(t,this[t])),this._$EM()}updated(e){}firstUpdated(e){}};P.elementStyles=[],P.shadowRootOptions={mode:"open"},P[se("elementProperties")]=new Map,P[se("finalized")]=new Map,ts?.({ReactiveElement:P}),(fe.reactiveElementVersions??=[]).push("2.1.2");var Ue=globalThis,lt=r=>r,ve=Ue.trustedTypes,ct=ve?ve.createPolicy("lit-html",{createHTML:r=>r}):void 0,Ie="$lit$",q=`lit$${Math.random().toFixed(9).slice(2)}$`,Oe="?"+q,ss=`<${Oe}>`,B=document,re=()=>B.createComment(""),ne=r=>r===null||typeof r!="object"&&typeof r!="function",je=Array.isArray,ft=r=>je(r)||typeof r?.[Symbol.iterator]=="function",Le=`[ 	
\f\r]`,ie=/<(?:(!--|\/[^a-zA-Z])|(\/?[a-zA-Z][^>\s]*)|(\/?$))/g,dt=/-->/g,pt=/>/g,O=RegExp(`>|${Le}(?:([^\\s"'>=/]+)(${Le}*=${Le}*(?:[^ 	
\f\r"'\`<>=]|("|')|))|$)`,"g"),ut=/'/g,ht=/"/g,vt=/^(?:script|style|textarea|title)$/i,Be=r=>(e,...t)=>({_$litType$:r,strings:e,values:t}),o=Be(1),Z=Be(2),Hs=Be(3),z=Symbol.for("lit-noChange"),d=Symbol.for("lit-nothing"),mt=new WeakMap,j=B.createTreeWalker(B,129);function gt(r,e){if(!je(r)||!r.hasOwnProperty("raw"))throw Error("invalid template strings array");return ct!==void 0?ct.createHTML(e):e}var bt=(r,e)=>{let t=r.length-1,s=[],i,n=e===2?"<svg>":e===3?"<math>":"",a=ie;for(let p=0;p<t;p++){let l=r[p],c,h,u=-1,m=0;for(;m<l.length&&(a.lastIndex=m,h=a.exec(l),h!==null);)m=a.lastIndex,a===ie?h[1]==="!--"?a=dt:h[1]!==void 0?a=pt:h[2]!==void 0?(vt.test(h[2])&&(i=RegExp("</"+h[2],"g")),a=O):h[3]!==void 0&&(a=O):a===O?h[0]===">"?(a=i??ie,u=-1):h[1]===void 0?u=-2:(u=a.lastIndex-h[2].length,c=h[1],a=h[3]===void 0?O:h[3]==='"'?ht:ut):a===ht||a===ut?a=O:a===dt||a===pt?a=ie:(a=O,i=void 0);let g=a===O&&r[p+1].startsWith("/>")?" ":"";n+=a===ie?l+ss:u>=0?(s.push(c),l.slice(0,u)+Ie+l.slice(u)+q+g):l+q+(u===-2?p:g)}return[gt(r,n+(r[t]||"<?>")+(e===2?"</svg>":e===3?"</math>":"")),s]},ae=class r{constructor({strings:e,_$litType$:t},s){let i;this.parts=[];let n=0,a=0,p=e.length-1,l=this.parts,[c,h]=bt(e,t);if(this.el=r.createElement(c,s),j.currentNode=this.el.content,t===2||t===3){let u=this.el.content.firstChild;u.replaceWith(...u.childNodes)}for(;(i=j.nextNode())!==null&&l.length<p;){if(i.nodeType===1){if(i.hasAttributes())for(let u of i.getAttributeNames())if(u.endsWith(Ie)){let m=h[a++],g=i.getAttribute(u).split(q),v=/([.?@])?(.*)/.exec(m);l.push({type:1,index:n,name:v[2],strings:g,ctor:v[1]==="."?be:v[1]==="?"?$e:v[1]==="@"?ye:V}),i.removeAttribute(u)}else u.startsWith(q)&&(l.push({type:6,index:n}),i.removeAttribute(u));if(vt.test(i.tagName)){let u=i.textContent.split(q),m=u.length-1;if(m>0){i.textContent=ve?ve.emptyScript:"";for(let g=0;g<m;g++)i.append(u[g],re()),j.nextNode(),l.push({type:2,index:++n});i.append(u[m],re())}}}else if(i.nodeType===8)if(i.data===Oe)l.push({type:2,index:n});else{let u=-1;for(;(u=i.data.indexOf(q,u+1))!==-1;)l.push({type:7,index:n}),u+=q.length-1}n++}}static createElement(e,t){let s=B.createElement("template");return s.innerHTML=e,s}};function N(r,e,t=r,s){if(e===z)return e;let i=s!==void 0?t._$Co?.[s]:t._$Cl,n=ne(e)?void 0:e._$litDirective$;return i?.constructor!==n&&(i?._$AO?.(!1),n===void 0?i=void 0:(i=new n(r),i._$AT(r,t,s)),s!==void 0?(t._$Co??=[])[s]=i:t._$Cl=i),i!==void 0&&(e=N(r,i._$AS(r,e.values),i,s)),e}var ge=class{constructor(e,t){this._$AV=[],this._$AN=void 0,this._$AD=e,this._$AM=t}get parentNode(){return this._$AM.parentNode}get _$AU(){return this._$AM._$AU}u(e){let{el:{content:t},parts:s}=this._$AD,i=(e?.creationScope??B).importNode(t,!0);j.currentNode=i;let n=j.nextNode(),a=0,p=0,l=s[0];for(;l!==void 0;){if(a===l.index){let c;l.type===2?c=new W(n,n.nextSibling,this,e):l.type===1?c=new l.ctor(n,l.name,l.strings,this,e):l.type===6&&(c=new xe(n,this,e)),this._$AV.push(c),l=s[++p]}a!==l?.index&&(n=j.nextNode(),a++)}return j.currentNode=B,i}p(e){let t=0;for(let s of this._$AV)s!==void 0&&(s.strings!==void 0?(s._$AI(e,s,t),t+=s.strings.length-2):s._$AI(e[t])),t++}},W=class r{get _$AU(){return this._$AM?._$AU??this._$Cv}constructor(e,t,s,i){this.type=2,this._$AH=d,this._$AN=void 0,this._$AA=e,this._$AB=t,this._$AM=s,this.options=i,this._$Cv=i?.isConnected??!0}get parentNode(){let e=this._$AA.parentNode,t=this._$AM;return t!==void 0&&e?.nodeType===11&&(e=t.parentNode),e}get startNode(){return this._$AA}get endNode(){return this._$AB}_$AI(e,t=this){e=N(this,e,t),ne(e)?e===d||e==null||e===""?(this._$AH!==d&&this._$AR(),this._$AH=d):e!==this._$AH&&e!==z&&this._(e):e._$litType$!==void 0?this.$(e):e.nodeType!==void 0?this.T(e):ft(e)?this.k(e):this._(e)}O(e){return this._$AA.parentNode.insertBefore(e,this._$AB)}T(e){this._$AH!==e&&(this._$AR(),this._$AH=this.O(e))}_(e){this._$AH!==d&&ne(this._$AH)?this._$AA.nextSibling.data=e:this.T(B.createTextNode(e)),this._$AH=e}$(e){let{values:t,_$litType$:s}=e,i=typeof s=="number"?this._$AC(e):(s.el===void 0&&(s.el=ae.createElement(gt(s.h,s.h[0]),this.options)),s);if(this._$AH?._$AD===i)this._$AH.p(t);else{let n=new ge(i,this),a=n.u(this.options);n.p(t),this.T(a),this._$AH=n}}_$AC(e){let t=mt.get(e.strings);return t===void 0&&mt.set(e.strings,t=new ae(e)),t}k(e){je(this._$AH)||(this._$AH=[],this._$AR());let t=this._$AH,s,i=0;for(let n of e)i===t.length?t.push(s=new r(this.O(re()),this.O(re()),this,this.options)):s=t[i],s._$AI(n),i++;i<t.length&&(this._$AR(s&&s._$AB.nextSibling,i),t.length=i)}_$AR(e=this._$AA.nextSibling,t){for(this._$AP?.(!1,!0,t);e!==this._$AB;){let s=lt(e).nextSibling;lt(e).remove(),e=s}}setConnected(e){this._$AM===void 0&&(this._$Cv=e,this._$AP?.(e))}},V=class{get tagName(){return this.element.tagName}get _$AU(){return this._$AM._$AU}constructor(e,t,s,i,n){this.type=1,this._$AH=d,this._$AN=void 0,this.element=e,this.name=t,this._$AM=i,this.options=n,s.length>2||s[0]!==""||s[1]!==""?(this._$AH=Array(s.length-1).fill(new String),this.strings=s):this._$AH=d}_$AI(e,t=this,s,i){let n=this.strings,a=!1;if(n===void 0)e=N(this,e,t,0),a=!ne(e)||e!==this._$AH&&e!==z,a&&(this._$AH=e);else{let p=e,l,c;for(e=n[0],l=0;l<n.length-1;l++)c=N(this,p[s+l],t,l),c===z&&(c=this._$AH[l]),a||=!ne(c)||c!==this._$AH[l],c===d?e=d:e!==d&&(e+=(c??"")+n[l+1]),this._$AH[l]=c}a&&!i&&this.j(e)}j(e){e===d?this.element.removeAttribute(this.name):this.element.setAttribute(this.name,e??"")}},be=class extends V{constructor(){super(...arguments),this.type=3}j(e){this.element[this.name]=e===d?void 0:e}},$e=class extends V{constructor(){super(...arguments),this.type=4}j(e){this.element.toggleAttribute(this.name,!!e&&e!==d)}},ye=class extends V{constructor(e,t,s,i,n){super(e,t,s,i,n),this.type=5}_$AI(e,t=this){if((e=N(this,e,t,0)??d)===z)return;let s=this._$AH,i=e===d&&s!==d||e.capture!==s.capture||e.once!==s.once||e.passive!==s.passive,n=e!==d&&(s===d||i);i&&this.element.removeEventListener(this.name,this,s),n&&this.element.addEventListener(this.name,this,e),this._$AH=e}handleEvent(e){typeof this._$AH=="function"?this._$AH.call(this.options?.host??this.element,e):this._$AH.handleEvent(e)}},xe=class{constructor(e,t,s){this.element=e,this.type=6,this._$AN=void 0,this._$AM=t,this.options=s}get _$AU(){return this._$AM._$AU}_$AI(e){N(this,e)}},$t={M:Ie,P:q,A:Oe,C:1,L:bt,R:ge,D:ft,V:N,I:W,H:V,N:$e,U:ye,B:be,F:xe},is=Ue.litHtmlPolyfillSupport;is?.(ae,W),(Ue.litHtmlVersions??=[]).push("3.3.3");var yt=(r,e,t)=>{let s=t?.renderBefore??e,i=s._$litPart$;if(i===void 0){let n=t?.renderBefore??null;s._$litPart$=i=new W(e.insertBefore(re(),n),n,void 0,t??{})}return i._$AI(r),i};var Ne=globalThis,L=class extends P{constructor(){super(...arguments),this.renderOptions={host:this},this._$Do=void 0}createRenderRoot(){let e=super.createRenderRoot();return this.renderOptions.renderBefore??=e.firstChild,e}update(e){let t=this.render();this.hasUpdated||(this.renderOptions.isConnected=this.isConnected),super.update(e),this._$Do=yt(t,this.renderRoot,this.renderOptions)}connectedCallback(){super.connectedCallback(),this._$Do?.setConnected(!0)}disconnectedCallback(){super.disconnectedCallback(),this._$Do?.setConnected(!1)}render(){return z}};L._$litElement$=!0,L.finalized=!0,Ne.litElementHydrateSupport?.({LitElement:L});var rs=Ne.litElementPolyfillSupport;rs?.({LitElement:L});(Ne.litElementVersions??=[]).push("4.2.2");var wt=["Jour","Semaine","Mois","Ann\xE9e"];var Ve=(r,e=0)=>new Intl.NumberFormat("fr-FR",{minimumFractionDigits:e,maximumFractionDigits:r}),ns=Ve(2,2),as=Ve(3),os=Ve(2),_=r=>r==null?"\u2014":ns.format(r/1e6)+" \u20AC",y=r=>r==null?"\u2014":as.format(r/1e6)+" kWh",_t=r=>os.format(r),ls={local:"Home Assistant",enedis:"Enedis via MyElectricalData",csv:"Enedis CSV",daily:"Enedis CSV journalier",xlsx:"Enedis XLSX",xlsx_daily:"Enedis XLSX journalier"},G=r=>ls[r]??r,xt=r=>r==="daily"||r==="xlsx_daily",U=r=>{let e=Math.floor(r%3600/60);return Math.floor(r/3600)+" h"+(e?" "+String(e).padStart(2,"0"):"")},cs=new Intl.DateTimeFormat("fr-FR",{timeZone:"Europe/Paris",hour:"2-digit",minute:"2-digit"}),H=r=>cs.format(r*1e3),x=(r,e={day:"numeric",month:"long",year:"numeric"})=>new Date(r+"T12:00Z").toLocaleDateString("fr-FR",{timeZone:"UTC",...e}),Fe=r=>r.toISOString().slice(0,10);function kt(r,e){let t=new Date(r+"T12:00Z");return t.setUTCDate(t.getUTCDate()+e),Fe(t)}function we(r,e,t){let s=new Date(r+"T12:00Z");s.setUTCMonth(s.getUTCMonth()+e,1);let i=new Date(s);return i.setUTCMonth(i.getUTCMonth()+1,0),s.setUTCDate(Math.min(t,i.getUTCDate())),Fe(s)}function X(r,e=1){let t=we(r,0,e),s=r<t?-1:0;return{first:s===0?t:we(r,s,e),last:kt(we(r,s+1,e),-1)}}function J(r,e,t="Jour",s=1){if(t==="Mois")return we(X(r,s).first,e,s);if(t!=="Ann\xE9e")return kt(r,e*(t==="Jour"?1:7));let i=new Date(r+"T12:00Z");return i.setUTCFullYear(i.getUTCFullYear()+e,0,1),Fe(i)}function At(r,e,t,s,i=1){let n=r;e==="Ann\xE9e"&&(n=r.slice(0,4)+"-01-01"),e==="Semaine"&&(n=J(r,-((new Date(r+"T12:00Z").getUTCDay()+6)%7)));let a=e==="Mois"?X(r,i):null;a&&(n=a.first);let p=a?.last??J(J(n,1,e),-1);return{first:n<s?s:n,last:p>t?t:p}}function _e(r,e){if(r===e)return x(r);let t={day:"numeric",month:"short",...r.slice(0,4)!==e.slice(0,4)?{year:"numeric"}:{}};return x(r,t)+" \u2013 "+x(e,{day:"numeric",month:"short",year:"numeric"})}function Ct(r,e,t){return t==="Ann\xE9e"?r.slice(0,4):t==="Mois"||t==="Semaine"?_e(r,e):x(r)}function Et(r){let e=r.detail?.gaps??[],t=r.days[0]?.[7];if(!t)return e;let s=t.start+t.elapsed;return e.map(([i,n])=>[Math.max(i,t.start),Math.min(n,s)]).filter(([i,n])=>i<n)}var ds=["hp","hc","base"];function St(r,e,t){return{label:r,long:e,seconds:0,duration:0,elapsed:0,kwh:null,energy:{hp:0,hc:0,base:0},rates:{hp:0,hc:0,base:0},cost:null,sub:null,unpriced:0,day:t,sources:new Set}}var ps=new Intl.DateTimeFormat("fr-FR",{timeZone:"Europe/Paris",hour:"2-digit",minute:"2-digit",timeZoneName:"shortOffset"});function us(r,e,t){let[,,,s,,i,,n]=r,a=t+i,p=m=>Math.round(m*(s??0)/i),l=e.length&&e.every(([m,g])=>Math.floor((m-t)/1800)===Math.floor((g-1-t)/1800))?1800:3600,c=[t];for(let m=t+l;m<a;m+=l)e.some(([g,v])=>g<m&&m<v)||c.push(m);c.push(a);let h=m=>{let g=H(m);return m===a?"24:00":i===9e4&&g.startsWith("02:")?ps.format(m*1e3):g},u=0;return c.slice(0,-1).map((m,g)=>{let v=c[g+1],b=St(H(m),h(m)+" \u2013 "+h(v));for(b.duration=v-m,b.elapsed=Math.max(0,Math.min(b.duration,(n?.elapsed??i)-(m-t))),s!=null&&(b.sub=p(v-t)-p(m-t));u<e.length&&e[u][0]<v;u++){let[w,k,E,T,S,M]=e[u];b.kwh=(b.kwh??0)+E,b.seconds+=k-w,b.sources.add(G(T)),(S==="hp"||S==="hc"||S==="base")&&(b.energy[S]+=E,b.rates[S]+=M??0),M!=null?b.cost=(b.cost??0)+M:b.unpriced+=k-w}return b})}function Mt(r,e){let t=r.days[0];if(e==="Jour"&&t){let i=t[7],{graph:n=[],gaps:a=[]}=r.detail??{},p=i?.start??Math.min(n[0]?.[0]??1/0,a[0]?.[0]??1/0);if(Number.isFinite(p)&&(r.detail||t[1]==null)&&!i?.sources.some(xt)&&!n.some(l=>xt(l[3])))return us(t,n,p)}let s=[];for(let[i,n,a,p,l,c,h,u]of r.days){let m=e==="Ann\xE9e",g=x(i,m?{month:"long",year:"numeric"}:void 0);(!m||s.at(-1)?.long!==g)&&s.push(St(x(i,m?{month:"short"}:e==="Semaine"?{weekday:"short"}:{day:"numeric"}),g,i));let v=s.at(-1);if(v.seconds+=l,v.duration+=c,v.elapsed+=u?.elapsed??c,v.unpriced+=h,n!=null&&(v.kwh=(v.kwh??0)+n),a!=null&&(v.cost=(v.cost??0)+a),p!=null&&(v.sub=(v.sub??0)+p),u){for(let b of ds)v.energy[b]+=u[b],v.rates[b]+=u[`${b}_cost`];for(let b of u.sources)v.sources.add(G(b))}}return s}var Tt={ATTRIBUTE:1,CHILD:2,PROPERTY:3,BOOLEAN_ATTRIBUTE:4,EVENT:5,ELEMENT:6},ke=r=>(...e)=>({_$litDirective$:r,values:e}),K=class{constructor(e){}get _$AU(){return this._$AM._$AU}_$AT(e,t,s){this._$Ct=e,this._$AM=t,this._$Ci=s}_$AS(e,t){return this.update(e,t)}update(e,t){return this.render(...t)}};var{I:hs}=$t,Rt=r=>r;var Dt=()=>document.createComment(""),Q=(r,e,t)=>{let s=r._$AA.parentNode,i=e===void 0?r._$AB:e._$AA;if(t===void 0){let n=s.insertBefore(Dt(),i),a=s.insertBefore(Dt(),i);t=new hs(n,a,r,r.options)}else{let n=t._$AB.nextSibling,a=t._$AM,p=a!==r;if(p){let l;t._$AQ?.(r),t._$AM=r,t._$AP!==void 0&&(l=r._$AU)!==a._$AU&&t._$AP(l)}if(n!==i||p){let l=t._$AA;for(;l!==n;){let c=Rt(l).nextSibling;Rt(s).insertBefore(l,i),l=c}}}return t},I=(r,e,t=r)=>(r._$AI(e,t),r),ms={},Ae=(r,e=ms)=>r._$AH=e,Pt=r=>r._$AH,Ce=r=>{r._$AR(),r._$AA.remove()};var qt=ke(class extends K{constructor(){super(...arguments),this.key=d}render(r,e){return this.key=r,e}update(r,[e,t]){return e!==this.key&&(Ae(r),this.key=e),t}});var oe=class{constructor(e,t,s){this.catalog=e;this.current=t;this.update=s;this.confirmed=!1;this.switching=!1;this.energy=t?.energy??e.suggested,this.power=t?.power??"",this.cycleDay=t?.cycle_day??1;let i=e.prices,n=!!i.base&&!i.hp&&!i.hc;this.rates=t?structuredClone(t.contracts):[{mode:n?"base":"hphc",hp:(n?i.base:i.hp)?.value??"",hc:i.hc?.value??"",monthly:i.monthly?.value??"",effective:"",confirmed:!1,slots:n?[]:[["",""]]}],this.index=this.rates.length-1}get changedMeter(){let e=this.catalog.energy.find(t=>t.id===this.energy);return!!this.current&&(e?e.identity!==this.current.site:this.energy!==this.current.energy)}get payload(){return{energy:this.energy,power:this.power,confirmed:this.confirmed,switch_confirmed:this.switching,cycle_day:this.cycleDay,contracts:this.rates.map(e=>({...e,confirmed:this.confirmed,slots:e.mode==="base"?[]:e.slots}))}}refresh(){this.confirmed=!1,this.update()}render(e,t,s,i){let n=this.catalog,a=this.rates[this.index],p=(c,h)=>o`<label>${h}
      <input name=${c} required inputmode="decimal" autocomplete="off" placeholder="0,00"
       pattern="[0-9]+([.,][0-9]{1,6})?" .value=${a[c]??""}
       @input=${u=>{a[c]=u.target.value,this.refresh()}}></label>`,l=c=>o`<select name=${c} ?required=${c==="energy"}
      @change=${h=>{this[c]=h.target.value,this.switching=!1,this.refresh()}}>
      <option value="" .selected=${!this[c]}>${c==="energy"?"Choisir un index cumul\xE9":"Sans puissance en direct"}</option>
      ${n[c].map(h=>o`<option value=${h.id} .selected=${h.id===this[c]}>${h.name} · ${h.unit}${h.grid?" \xB7 \xC9nergie":""}</option>`)}
      ${this[c]&&!n[c].some(h=>h.id===this[c])?o`<option selected disabled>Source indisponible</option>`:d}
    </select>`;return o`<form class="setup flow" @submit=${c=>{c.preventDefault(),t()}}>
      <div><h1>${this.current?"Param\xE8tres":"Bienvenue dans Eleconomy"}</h1>
        <p>${this.current?"Les tarifs s\u2019appliquent \xE0 partir de leur date d\u2019effet.":"Confirmez votre compteur et votre contrat pour ouvrir le tableau de bord."}</p></div>
      <section class="panel fields">
        <h2><span class="step">1</span> Compteur du foyer</h2>
        <div class="columns"><label>Énergie cumulée · obligatoire${l("energy")}</label>
          <label>Puissance en direct · facultative${l("power")}</label></div>
        ${n.energy.length?d:o`<p class="warn">Aucun index compatible. Vérifiez le capteur d’énergie cumulée en kWh ou Wh dans Home Assistant.</p>`}
        <small>${this.energy?this.energy+" \xB7 ":""}La puissance peut provenir d’un autre compteur.</small>
        ${this.changedMeter?o`<label class="check"><input type="checkbox" required .checked=${this.switching}
          @change=${c=>{this.switching=c.target.checked,this.refresh()}}>
          Utiliser un historique séparé pour ce compteur. Les relevés précédents restent associés à leur compteur.</label>`:d}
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
          ${this.rates.map((c,h)=>o`<button type="button" class=${h===this.index?"primary":""}
            @click=${()=>{this.index=h,this.refresh()}}>${c.effective&&c.effective.length===10?x(c.effective):"Nouveau tarif"}</button>`)}</div>
          <button type="button" class="link" @click=${()=>{this.rates.push({...structuredClone(a),effective:""}),this.index=this.rates.length-1,this.refresh()}}>+ Nouveau tarif</button>
        </div>`:d}
        ${!this.current&&Object.keys(n.prices).length?o`<details><summary>Valeurs proposées par Home Assistant, à vérifier</summary>
          <ul class="list">${Object.values(n.prices).map(c=>o`<li>${c.id} <b>${c.value} ${c.unit||"\xB7 unit\xE9 non indiqu\xE9e"}</b></li>`)}</ul>
          </details>`:d}
        ${qt(this.index,o`<div class="columns">
          ${p("hp",a.mode==="base"?"Prix TTC \xB7 \u20AC/kWh":"Heures pleines TTC \xB7 \u20AC/kWh")}
          ${a.mode==="hphc"?p("hc","Heures creuses TTC \xB7 \u20AC/kWh"):d}
          ${p("monthly","Abonnement TTC \xB7 \u20AC/mois")}
          <label>Date d’effet<input type="date" name="effective" min="2000-01-01" max="2099-12-31" required
            .value=${a.effective} @input=${c=>{a.effective=c.target.value,this.refresh()}}></label>
        </div>`)}
        ${!this.current&&n.prices.monthly&&!n.prices.monthly.unit?o`<small class="warn">L’abonnement proposé n’a pas d’unité. Vérifiez le montant mensuel TTC.</small>`:d}
        ${a.mode==="hphc"?o`<div class="divider"></div>
          <div class="between"><h3>Plages d’heures creuses</h3>
            <button type="button" class="link" ?disabled=${a.slots.length>=8}
             @click=${()=>{a.slots.push(["",""]),this.refresh()}}>+ Ajouter une plage</button></div>
          ${a.slots.map((c,h)=>o`<div class="slot">
            <input type="time" aria-label="Début HC ${h+1}" required .value=${c[0]}
              @input=${u=>{c[0]=u.target.value,this.refresh()}}>
            <span>à</span><input type="time" aria-label="Fin HC ${h+1}" required .value=${c[1]}
              @input=${u=>{c[1]=u.target.value,this.refresh()}}>
            <button type="button" aria-label="Retirer la plage ${h+1}" @click=${()=>{a.slots.splice(h,1),this.refresh()}}>×</button></div>`)}
          ${a.slots.length?o`<small>Indiquez toutes les plages de votre contrat. Une plage peut traverser minuit.</small>`:o`<small class="warn">Sans horaires, seuls les kWh et l’abonnement seront connus pour ce tarif.</small>`}
        `:d}
        ${this.rates.length>1?o`<button type="button" class="link" @click=${()=>{this.rates.splice(this.index,1),this.index=this.rates.length-1,this.refresh()}}>Retirer ce tarif du formulaire</button>`:d}
        <label class="check"><input type="checkbox" name="confirm" required .checked=${this.confirmed}
          @change=${c=>{this.confirmed=c.target.checked,this.update()}}>
          Je confirme le compteur, les montants TTC, les dates et les horaires renseignés.</label>
      </section>
      <section class="panel fields">
        <h2>Cycle de facturation</h2>
        <label class="cycle-day">Jour de début du cycle
          <input type="number" name="cycle_day" aria-label="Jour de début du cycle" inputmode="numeric"
            min="1" max="31" step="1" required .value=${Number.isNaN(this.cycleDay)?"":String(this.cycleDay)}
            @input=${c=>{this.cycleDay=c.target.valueAsNumber,this.update()}}></label>
        <small>Si le jour choisi n’existe pas, le cycle commence le dernier jour de ce mois.</small>
      </section>
      ${i?o`<p role="alert" class="error">${i}</p>`:d}
      <div class="between">${this.current?o`<button type="button" @click=${s}>Annuler</button>`:o`<small>Vous pourrez autoriser Enedis depuis le tableau de bord.</small>`}
        <button class="primary" type="submit" ?disabled=${e||!this.energy}>${e?"Enregistrement\u2026":this.current?"Enregistrer":"Ouvrir le tableau de bord"}</button>
      </div>
    </form>`}};var We={hp:"Heures pleines",hc:"Heures creuses",base:"Tarif Base",unallocated:"Non ventil\xE9",sub:"Abonnement"},fs=new Intl.NumberFormat("fr-FR",{maximumFractionDigits:4});function zt(r,e){let t=e?_:y,s=e?1e4:1e3;return r!=null&&r>0&&r<s?"< "+t(s):t(r)}function vs(r,e){let t=e?r.rates:r.energy,i=((e?r.cost:r.kwh)??0)-t.hp-t.hc-t.base;return{...t,unallocated:i,sub:e?r.sub??0:0}}function Ht(r,e,t,s,i,n,a,p){let l=Mt(r,e),c=f=>t?(f.cost??0)+(f.sub??0):f.kwh??0,h=Math.max(...l.map(c),t?1e4:1e3),u=10**Math.floor(Math.log10(h/1e6)),m=Math.ceil(h/1e6/u*2)*u/2*1e6,g=l.map(f=>zt(t?f.cost==null&&f.sub==null?null:c(f):f.kwh,t)),v=l.map(f=>vs(f,t)),b=Math.min(p,1370)-(p<590?80:110),w=p>=1050?19:p>=800?25:36,k=Math.max(w,b/Math.max(1,l.length)),E=Math.max(0,...g.map(f=>f.length))*7+14,T=Math.max(1,Math.ceil((E+Math.max(0,E-k)/2)/k)),S=-T,M=g.map((f,$)=>f==="\u2014"||$-S<T?!1:(S=$,!0)),pe=Math.max(1,Math.ceil(54/k)),ee=l.reduce((f,$,D)=>$.seconds?D:f,-1),A=s>=0&&s<l.length?s:ee>=0?ee:l.reduce((f,$,D)=>$.elapsed>0&&t&&$.sub!=null?D:f,-1),C=l[A];C&&g[A]!=="\u2014"&&M.forEach((f,$)=>{Math.abs($-A)<T&&(M[$]=$===A)});let et=(f,$)=>{let D=f.currentTarget.closest(".chart").querySelectorAll(".bars button"),ue=Math.max(0,Math.min(D.length-1,A+$)),R=D[ue];R&&(i(ue),R.focus({preventScroll:!0}),R.scrollIntoView({block:"nearest",inline:"center",behavior:"instant"}))},tt=f=>[!f.elapsed&&!f.seconds?"\xC0 venir":f.seconds?f.seconds<f.elapsed?"Relev\xE9s partiels":"":"Sans relev\xE9s",t&&f.unpriced?"Co\xFBt incomplet":"",f.sources.size?"Sources retenues \xB7 "+[...f.sources].join(", "):""].filter(Boolean),Wt=e==="Ann\xE9e"?"mois":e!=="Jour"||l[0]?.day?"jour":l.length&&l.every(f=>f.duration===1800)?"demi-heure":l.every(f=>f.duration===3600)?"heure":"cr\xE9neau",De=Object.keys(We).filter(f=>v.some($=>$[f]>0)||f==="unallocated"&&l.some($=>$.unpriced)||f==="sub"&&t&&l.some($=>$.sub!=null));return o`<section class="panel chart" aria-label="Graphique">
    <div class="between"><h2>${t?"D\xE9penses":"Consommation"} par ${Wt}</h2>
      <div class="tabs" role="group" aria-label="Unité du graphique du foyer"><button aria-pressed=${t} @click=${()=>n(!0)}>€</button>
        <button aria-pressed=${!t} @click=${()=>n(!1)}>kWh</button></div></div>
    <div class="plot">
      <div class="axis" aria-hidden="true">${[4,3,2,1,0].map(f=>o`<span>${fs.format(m*f/4/1e6)}</span>`)}</div>
      <div class="plot-scroll"><div class="bars" style="min-width:${l.length*w}px">${l.map((f,$)=>{let D=De.filter(R=>v[$][R]>0),ue=[f.long,g[$],...tt(f)].join(" \xB7 ");return o`<button class=${$===A?"selected":""} aria-pressed=${$===A} aria-label=${ue}
          @focus=${()=>i($)} @pointerenter=${R=>{R.pointerType==="mouse"&&i($)}} @click=${()=>i($)}>
          ${D.map((R,Zt)=>o`<span aria-hidden="true" class="segment ${R} ${Zt===D.length-1?"top":""}"
            style="height:${v[$][R]/m*100}%"></span>`)}
          ${f.elapsed&&!f.seconds?o`<span aria-hidden="true" class="hole"></span>`:d}
          ${M[$]?o`<span aria-hidden="true" class="bar-value"
            style="bottom:calc(${c(f)/m*100}% + 4px)">${g[$]}</span>`:d}
          ${$%pe===0?o`<em aria-hidden="true">${f.label}</em>`:d}
        </button>`})}</div></div>
    </div>
    ${l.length*w>b?o`<div class="chart-navigation">
      <button class="square" aria-label="Barre précédente" ?disabled=${A<1}
        @click=${f=>et(f,-1)}>←</button>
      <span>Faire défiler les barres</span>
      <button class="square" aria-label="Barre suivante" ?disabled=${A===l.length-1}
        @click=${f=>et(f,1)}>→</button>
    </div>`:d}
    <div class="legend">${De.map(f=>o`<span><i class=${f}></i>${We[f]}</span>`)}
      ${l.some(f=>f.elapsed&&!f.seconds)?o`<span><i class="void"></i>Sans relevés</span>`:d}
    </div>
    <div class="barinfo">${C?o`<p><b>${C.long} · ${g[A]}</b>
      ${tt(C).map(f=>" \xB7 "+f)}
      ${t&&C.unpriced&&C.kwh!=null?o` · ${y(C.kwh-C.energy.hp-C.energy.hc-C.energy.base)} sans tarif attribué`:d}
      ${C.day&&e!=="Jour"?o` · <button class="link" @click=${()=>a(C.day)}>Voir ${e==="Ann\xE9e"?"le cycle":"le jour"}</button>`:d}</p>
      <p>${De.filter(f=>v[A][f]>0||f==="sub"&&C.sub!=null).map(f=>o`<span>${We[f]} ${zt(v[A][f],t)}</span>`)}</p>`:"Aucun relev\xE9 sur cette p\xE9riode"}</div>
  </section>`}var Lt=(r,e,t)=>{let s=new Map;for(let i=e;i<=t;i++)s.set(r[i],i);return s},Ut=ke(class extends K{constructor(r){if(super(r),r.type!==Tt.CHILD)throw Error("repeat() can only be used in text expressions")}dt(r,e,t){let s;t===void 0?t=e:e!==void 0&&(s=e);let i=[],n=[],a=0;for(let p of r)i[a]=s?s(p,a):a,n[a]=t(p,a),a++;return{values:n,keys:i}}render(r,e,t){return this.dt(r,e,t).values}update(r,[e,t,s]){let i=Pt(r),{values:n,keys:a}=this.dt(e,t,s);if(!Array.isArray(i))return this.ut=a,n;let p=this.ut??=[],l=[],c,h,u=0,m=i.length-1,g=0,v=n.length-1;for(;u<=m&&g<=v;)if(i[u]===null)u++;else if(i[m]===null)m--;else if(p[u]===a[g])l[g]=I(i[u],n[g]),u++,g++;else if(p[m]===a[v])l[v]=I(i[m],n[v]),m--,v--;else if(p[u]===a[v])l[v]=I(i[u],n[v]),Q(r,l[v+1],i[u]),u++,v--;else if(p[m]===a[g])l[g]=I(i[m],n[g]),Q(r,i[u],i[m]),m--,g++;else if(c===void 0&&(c=Lt(a,g,v),h=Lt(p,u,m)),c.has(p[u]))if(c.has(p[m])){let b=h.get(a[g]),w=b!==void 0?i[b]:null;if(w===null){let k=Q(r,i[u]);I(k,n[g]),l[g]=k}else l[g]=I(w,n[g]),Q(r,i[u],w),i[b]=null;g++}else Ce(i[m]),m--;else Ce(i[u]),u++;for(;g<=v;){let b=Q(r,l[v+1]);I(b,n[g]),l[g++]=b}for(;u<=m;){let b=i[u++];b!==null&&Ce(b)}return this.ut=a,Ae(r,l),z}});var gs=Z`<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.85"
  stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M4 3h16v18H4Zm0 5h16M8 5.5h.1M16 14a4 4 0 1 1-8 0 4 4 0 0 1 8 0Z" /></svg>`,bs=[0,0,null,0,0,0,0,0];function $s(r){let e=0;for(let t of r)e=Math.imul(e,31)+t.codePointAt(0);return Math.floor((Math.imul(e,2654435769)>>>0)*360/2**32)}function It(r,e,t,s,i){let n=r.config?.devices??[],a=e?r.totals.cost:r.totals.energy,p=r.totals.elapsed??r.totals.duration,l=e?_:y,c=n.map(h=>{let[u,m,g,v,b,w,k,E]=r.devices[h.id]??bs;return{m:h,kwh:u,seconds:m,cost:g,unpriced:v,value:e?g:m?u:null,hp:e?k:b,hc:e?E:w}}).sort((h,u)=>(u.value??-1)-(h.value??-1)||u.kwh-h.kwh);return o`<section class="panel devices">
    <div class="between"><div><h2 class="row title">${gs}Appareils</h2><small>Déjà inclus dans le foyer</small></div>
      ${c.length?o`<div class="tabs" role="group" aria-label="Unité des appareils">
        <button aria-pressed=${e} @click=${()=>t(!0)}>€</button>
        <button aria-pressed=${!e} @click=${()=>t(!1)}>kWh</button></div>`:d}</div>
    ${c.length?d:o`<p class="quiet">Aucun appareil suivi dans le tableau de bord Énergie.</p>`}
    <div class="deviceList">${Ut(c.slice(0,s?void 0:5),({m:h})=>h.id,({m:h,kwh:u,seconds:m,cost:g,value:v,unpriced:b,hp:w,hc:k})=>{let E=m>0&&m<p,T=m>0&&(g==null||E||b>0),S=w>0&&k>0&&w+k===v,M=a>0&&v!=null?Math.min(100,v/a*100):0,pe=S?M*w/v:M,ee=h.parent?n.find(C=>C.id===h.parent)?.name??h.parent:"",A=o`<b><i aria-hidden="true"></i>${h.name}</b>`;return o`<div class="device" style="--device-hue:${$s(h.id)}">
        <div class="device-name">${p||m?o`<details class="device-detail">
          <summary>${A}</summary>
          <p>Couverture des relevés · ${U(m)} sur ${U(p)}${e&&m?" \xB7 "+y(u):""}</p>
          ${E||T?o`<p class="warn">${E?"Relev\xE9s partiels":""}${E&&T?" \xB7 ":""}${T?"Co\xFBt incomplet":""}</p>`:d}
          ${S?o`<p class="device-split"><span><i aria-hidden="true"></i>HP ${l(w)}</span>
            <span><i class="device-hc" aria-hidden="true"></i>HC ${l(k)}</span></p>`:d}</details>`:A}
          ${ee?o`<small>Inclus dans ${ee}</small>`:d}
          ${p&&!m?o`<small>Sans relevés</small>`:d}</div>
        <div class="track" aria-hidden="true"><i style="width:${pe}%"></i>
          ${S?o`<i class="device-hc" style="width:${M-pe}%"></i>`:d}</div>
        <div class="device-value"><b>${l(v)}</b></div>
      </div>`})}</div>
    ${c.length>5?o`<button class="link" aria-expanded=${s} @click=${i}>
      ${s?"R\xE9duire":"Voir les "+c.length+" appareils"}</button>`:d}
  </section>`}var le=r=>new Date(r*1e3).toLocaleString("fr-FR",{timeZone:"Europe/Paris",dateStyle:"short",timeStyle:"short"}),Ze=(r,e)=>r===e?x(r):"Du "+x(r)+" au "+x(e);function Ot(r){return!r.ranges||r.ranges.length<=1?o`<span>${Ze(r.first,r.last)}</span>`:o`<details><summary>${Ze(r.first,r.last)} · ${r.days} jours reçus</summary>
    <ul class="list">${r.ranges.map(([e,t])=>o`<li>${Ze(e,t)}</li>`)}</ul></details>`}async function ys(r){return new Promise((e,t)=>{let s=new FileReader;s.onload=()=>e(String(s.result).split(",")[1]),s.onerror=()=>t(new Error),s.readAsDataURL(r)})}var Se=class{constructor(e,t){this.hass=e;this.update=t;this.checked=!1;this.error="";this.done=!1;this.working=""}async run(e,t){if(!this.working){this.error="",this.working=e,this.done=!1,this.update();try{await t()}catch(s){let i=s,n=i?.body??i,a=n?.error;this.error=a==="file"&&n.message?n.message:a==="meter_mismatch"?"Ce fichier correspond \xE0 un autre compteur. Aucun relev\xE9 import\xE9.":a==="expired"?"Cet aper\xE7u a expir\xE9. S\xE9lectionnez \xE0 nouveau le fichier.":a==="size"?"Choisissez un fichier de 8 Mio maximum.":"Impossible de traiter le fichier. V\xE9rifiez le format et la connexion."}finally{this.working="",this.update()}}}read(e){return this.run("Lecture du fichier\u2026",async()=>{if(this.checked=!1,this.preview=void 0,!e.size||e.size>8*1024*1024){this.error="Choisissez un fichier non vide de 8 Mio maximum.";return}this.preview=await this.hass.callApi("POST","eleconomy/file",{action:"file_preview",content:await ys(e)})})}apply(e){return this.run("Import en cours\u2026",async()=>{let t=this.preview;!t||!this.checked||(e.csv=await this.hass.callApi("POST","eleconomy/panel",{action:"file_apply",preview:t.preview,confirmed:!0}),this.preview=void 0,this.done=!0)})}discard(){let e=this.preview;this.preview=void 0,this.error="",this.checked=!1,e&&this.hass.callApi("POST","eleconomy/panel",{action:"file_cancel",preview:e.preview}).catch(()=>{}),this.update()}get busy(){return!!this.working}render(e,t){let s=this.preview,i=e.csv,n=this.busy||t;return o`<section class="file-import fields" aria-label="Fichier Enedis">
      <div class="between"><div><h3>Fichier Enedis</h3>
        <small>Export de consommation · 8 Mio maximum</small></div>
        <button type="button" class="file-picker" ?disabled=${n}
          @click=${a=>a.currentTarget.nextElementSibling.click()}>
          ${s?"Changer de fichier":"Importer un CSV Enedis ou un XLSX"}</button>
        <input hidden type="file" aria-label="Choisir le fichier Enedis" accept=".csv,.xlsx"
          @change=${a=>{let p=a.target,l=p.files?.[0];p.value="",l&&this.read(l)}}></div>
      ${this.working?o`<small role="status">${this.working}</small>`:d}
      ${this.error?o`<p class="error" role="alert">${this.error}</p>`:d}
      ${s?o`<div class="preview fields">
        <h3>Aperçu avant import · ${s.format.toUpperCase()}</h3>
        <div class="between">${Ot(s)}<b>${y(s.energy)} lus</b></div>
        <small>${s.rows} mesure(s) retenue(s) · ${s.rejected} ligne(s) écartée(s)</small>
        ${s.rejected?o`<ul class="list">${Object.entries(s.reasons).map(([a,p])=>o`<li>${a}<b>${p}</b></li>`)}</ul>`:d}
        ${s.daily?o`<p class="warn">Totaux journaliers uniquement. Sans courbe Enedis complète, ces totaux remplacent les relevés locaux du jour. Aucune répartition HP/HC ni courbe horaire ne sera inventée. Le coût HP/HC restera incomplet.</p>`:o`<p>La courbe Enedis prime. Les relevés locaux ne complètent que les créneaux libres, sans découper de cumul.</p>`}
        ${s.identified?d:o`<small>Ce fichier ne précise pas le numéro du compteur. Vérifiez son origine.</small>`}
        <label class="check"><input type="checkbox" name="confirm-file" .checked=${this.checked}
          @change=${a=>{this.checked=a.target.checked,this.update()}}>
          Je confirme qu’il s’agit de la consommation de ${e.config.name}, hors production et injection.</label>
        <div class="between"><button ?disabled=${n} @click=${()=>this.discard()}>Annuler l’import</button>
          <button class="primary" ?disabled=${n||!this.checked} @click=${()=>this.apply(e)}>Valider l’import</button></div>
      </div>`:d}
      ${i?o`<div class="fields last-file" role="status">
        <b>${this.done?"Import termin\xE9":"Dernier import"} · ${i.format.toUpperCase()} · ${le(i.at)}</b>
        ${Ot(i)}<small>${y(i.energy)} lus · ${i.rows} mesure(s) · ${i.rejected} ligne(s) écartée(s)
        ${i.daily?" \xB7 Totaux journaliers sans d\xE9tail horaire":""}</small>
      </div>`:d}
    </section>`}};var xs={day:"M7 2h11l-5 8h6L9 22l1-9H6Z",cycle:"M4 5h16v16H4Zm0 6h16M8 3v4m8-4v4",estimate:"M20 6H5a2 2 0 0 1 0-4h13v4M3 4v15a2 2 0 0 0 2 2h15V6m0 5h-5a2 2 0 0 0 0 4h5Z"},ws={day:"Aujourd\u2019hui",cycle:"Cycle en cours",estimate:"Estimation \xE0 la cl\xF4ture"},_s={day:"Hier \xE0 la m\xEAme heure",cycle:"Cycle pr\xE9c\xE9dent au m\xEAme stade",estimate:"Co\xFBt du cycle pr\xE9c\xE9dent termin\xE9"};function Ge({first:r,last:e,at:t}){return _e(r,e)+(t?" \xE0 "+t:"")}function ks(r){let e=Math.round(Math.abs(r)/1e4),t=e===0?"equal":r>0?"up":"down",s=t==="up"?"\u2197":t==="down"?"\u2198":"",i=t==="up"?"En hausse de ":t==="down"?"En baisse de ":"\xC9cart nul. ";return o`<span class="variation ${t}">
    ${s?o`<span aria-hidden="true">${s}</span>`:d}
    <span class="sr-only">${i}</span>${_(e*1e4)}
  </span>`}var Je=(r,e)=>({amount:null,cost:null,subscription:null,incomplete:!1,first:r,last:e,comparison:null});function jt(r,e){let t=X(r.today,r.config?.cycle_day??1),s=r.overview??{day:Je(r.today,r.today),cycle:Je(t.first,t.last),estimate:{...Je(t.first,t.last),amount:r.estimate.amount}};return o`<section class="overview" aria-label="Dépenses du foyer" data-ready>
    ${["day","cycle","estimate"].map(i=>{let n=s[i],a=n.comparison,p=n.cost!=null||n.subscription!=null,l=p||n.incomplete||i==="estimate"||a||i==="cycle"&&e!==d;return o`<article class="panel overview-card" data-card=${i}>
        <h2>${Z`<svg viewBox="0 0 24 24" fill="none" stroke="currentColor"
          stroke-width="1.85" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d=${xs[i]} /></svg>`}
          ${ws[i]}</h2>
        <div class="reading">
          ${i==="estimate"&&n.amount==null?o`<strong class="metric-unavailable">Données insuffisantes</strong>`:o`<strong class="amount">${_(n.amount)}</strong>`}
          ${a&&n.amount!=null?ks(a.delta):d}
        </div>
        ${a&&n.amount!=null?o`<p class="reference">${_s[i]}</p>`:d}
        <p class="card-date">${i==="estimate"?o`Clôture le ${x(n.last)}${n.amount!=null?" \xB7 abonnement inclus":""}`:_e(n.first,n.last)}</p>
        ${i!=="estimate"&&n.cost==null&&n.subscription!=null?o`<p class="card-date">Abonnement seul</p>`:i!=="estimate"&&n.amount==null?o`<p class="card-date">Montant indisponible</p>`:d}
        ${l?o`<details class="overview-detail">
          <summary>Détail ${i==="day"?"du jour":i==="cycle"?"du cycle":"de l\u2019estimation"}</summary>
          ${p?o`<p>Énergie ${_(n.cost)} · Abonnement ${_(n.subscription)}</p>`:d}
          ${n.incomplete&&n.amount!=null?o`<p>Les relevés ou les tarifs sont incomplets.</p>`:d}
          ${a?o`<p>Référence · ${Ge(a)}</p>`:d}
          ${i==="estimate"?o`<p>${r.estimate.days} jour(s) terminé(s), couverts et valorisés.
            La moyenne du coût de leur énergie est étendue au cycle, avec l’abonnement compté une seule fois.
            Le résultat tient compte des dépenses déjà connues. Au moins deux jours complets et un contrat
            couvrant le cycle sont nécessaires.</p>`:d}
          ${i==="cycle"?e:d}
        </details>`:d}
      </article>`})}
  </section>`}var Bt=qe`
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
.overview{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:12px}
.overview-card{padding:16px 18px;overflow-wrap:anywhere}
.overview-card h2{font-size:16px;line-height:1.25}
.overview-card svg,.title svg{color:var(--accent)}
.reading{display:flex;flex-wrap:wrap;align-items:center;gap:3px 8px;margin:6px 0 3px}
.amount{font-size:clamp(25px,3.4cqi,38px);letter-spacing:-.04em;font-weight:720;line-height:1.2}
.metric-unavailable{font-size:16px;color:var(--muted);padding-block:3px}
.variation{display:inline-flex;align-items:center;gap:4px;padding:2px 6px;border-radius:6px;font-size:12px;font-weight:650;white-space:nowrap}
.variation.up{color:#94372d;background:#fbe8e2}.variation.down{color:#086641;background:#dff3ea}
.dark .variation.up{color:#ffd2c6;background:#4b282b}.dark .variation.down{color:#a7e8cd;background:#183c37}
.variation.equal{color:var(--muted);background:var(--bg)}
.sr-only{position:absolute;width:1px;height:1px;overflow:hidden;clip-path:inset(50%);white-space:nowrap}
.reference,.card-date,.overview-detail p{color:var(--muted);font-size:12px}
.card-date{margin-top:3px}
.overview-detail{margin-top:4px}.overview-detail summary{font-size:12px;min-height:23px}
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
@container(max-width:790px){.period{gap:12px}.period>.cluster{width:100%;justify-content:space-between}.panel{padding:17px}.overview-card{padding:14px 12px}.chart .between{gap:7px}.brand{width:143px}.tabs button{padding-inline:11px}}
@container(max-width:590px){main{padding:0 12px 30px}.columns{grid-template-columns:1fr}.overview{gap:9px}.overview-card h2{font-size:14px;gap:5px}.overview-card h2 svg{width:16px;height:16px}.file-picker{width:100%}
header{padding:15px 0;gap:9px}.brand{width:123px}.hideSmall{display:none}.live{font-size:12px;gap:5px}.tag{font-size:11px}.tabs.periods{display:grid;width:100%;grid-template-columns:repeat(4,1fr)}.periods button{padding-inline:5px}
.calendar{min-width:0;flex:1;font-size:13px}.period .cluster{gap:4px}.period button.square{padding:7px}.chart h2{font-size:15px}.chart{padding-inline:12px}.plot{--plot-height:146px;gap:7px}.bars button,.axis{font-size:10px}.device{grid-template-columns:minmax(0,1fr) auto;gap:5px}.device .track{grid-row:2;grid-column:1/-1}.flow{gap:13px}.setup{margin-top:6px}.setup .primary{width:100%}.fields input,.fields select{font-size:16px}.panel{border-radius:14px}.barinfo{min-height:42px}}
@container(max-width:510px){.overview{grid-template-columns:1fr}.overview-card{padding:9px 11px}.reading{margin-block:4px 2px}.amount{font-size:clamp(22px,6cqi,28px)}.overview-detail{margin-top:2px}}
@container(max-width:355px){.tabs button{padding-inline:5px}.periods button{font-size:12px}.chart h2{font-size:14px}}
`;var As={settings:"M4 6h7m4 0h5M4 12h1m4 0h11M4 18h10m4 0h2M11 4v4m-6 2v4m9 2v4",left:"M15 5l-7 7 7 7",right:"M9 5l7 7-7 7",menu:"M3 5h18M3 12h18M3 19h18",calendar:"M4 5h16v16H4Zm4-3v6m8-6v6M4 11h16m-11 5h6"},ce=r=>Z`<svg viewBox="0 0 24 24" fill="none" stroke="currentColor"
  stroke-width="1.85" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d=${As[r]} /></svg>`,Cs={meter:"Choisissez des capteurs compatibles et disponibles.",contracts:"V\xE9rifiez les tarifs et les dates d\u2019effet. Une seule version par date est possible.",date:"Renseignez la date d\u2019effet de chaque tarif.",price:"V\xE9rifiez les prix et l\u2019abonnement TTC.",slots:"V\xE9rifiez les plages d\u2019heures creuses.",time:"Renseignez une heure de d\xE9but et de fin.",overlap:"Deux plages d\u2019heures creuses se chevauchent.",consent:"Confirmez votre autorisation.",disconnect:"D\xE9connectez Enedis avant de changer de compteur.",switch:"Confirmez le changement de compteur.",meter_mismatch:"Ce PRM ne correspond pas au compteur d\xE9j\xE0 associ\xE9.",admin:"Un compte administrateur Home Assistant est n\xE9cessaire.",invalid:"V\xE9rifiez les informations saisies.",range:"Cette p\xE9riode n\u2019est pas disponible.",cycle_day:"Choisissez un jour de d\xE9but du cycle entre 1 et 31.",client_required:"Saisissez le Client ID depuis les param\xE8tres API de MyElectricalData.",secret_required:"Saisissez votre secret client MyElectricalData.",identity:"MyElectricalData refuse les identifiants. V\xE9rifiez le Client ID et saisissez le secret client actuel.",enedis_consent:"Renouvelez le consentement Enedis dans MyElectricalData, puis relancez la lecture ici.",forbidden:"V\xE9rifiez que le PRM est actif et associ\xE9 \xE0 ce compte dans le portail MyElectricalData.",temporary:"La passerelle est temporairement injoignable. R\xE9essayez plus tard.",limited:"La passerelle reporte la demande \xE0 cause d\u2019une limite de lecture.",unavailable:"Les relev\xE9s Enedis ne sont pas encore disponibles."},Nt={done:"Termin\xE9",reading:"Lecture en cours",running:"Import en cours",reauth:"Connexion \xE0 v\xE9rifier",forbidden:"Acc\xE8s au PRM refus\xE9",client_required:"Client ID requis",secret_required:"Secret client requis",identity:"Identifiants refus\xE9s",enedis_consent:"Consentement \xE0 renouveler",unavailable:"Relev\xE9s indisponibles",partial:"Relev\xE9s partiels",waiting:"En attente du prochain cr\xE9neau",error:"Lecture interrompue \xB7 reprise automatique",interrupted:"Lecture interrompue \xB7 reprise pr\xE9vue",invalid_payload:"R\xE9ponse non reconnue",limited:"Quota atteint",temporary:"Service indisponible",unexpected_status:"R\xE9ponse inattendue",off:"D\xE9connect\xE9"},Es={morning:"Lecture de la veille pr\xE9vue au cr\xE9neau du matin de ce compteur.",midday:"Nouvelle tentative pr\xE9vue \xE0 midi pour compl\xE9ter la veille.",backfill:"L\u2019historique ancien reprend apr\xE8s la lecture de la veille.",partial:"Une partie des relev\xE9s de la veille a \xE9t\xE9 re\xE7ue.",empty:"Aucun relev\xE9 exploitable re\xE7u pour ce lot.",unavailable:"La passerelle n\u2019a pas encore les relev\xE9s demand\xE9s.",limited:"La passerelle a demand\xE9 d\u2019attendre avant la prochaine lecture.",temporary:"La passerelle est temporairement injoignable.",interrupted:"La derni\xE8re lecture a \xE9t\xE9 interrompue."},Vt={reauth:"V\xE9rifier la connexion MyElectricalData",client_required:"Compl\xE9ter la connexion MyElectricalData",secret_required:"Compl\xE9ter la connexion MyElectricalData",identity:"V\xE9rifier les identifiants MyElectricalData",forbidden:"V\xE9rifier le compteur MyElectricalData",enedis_consent:"Reprendre apr\xE8s consentement"},Ss={complete:"Relev\xE9s complets",partial:"Relev\xE9s partiels",empty:"Aucun relev\xE9 re\xE7u"};function Me(r){return Vt[r.state??""]??Vt[r.reason??""]}function Ft(r){let e=r;return e?.body?.error??e?.error??""}var Ms={reset:"Rupture d\u2019index",gap:"Cr\xE9neaux de 5 min sans relev\xE9s",missing_statistics:"Statistiques absentes",unsupported_statistics:"Unit\xE9 ou statistique incompatible",invalid_statistics:"Statistiques invalides",index_jump:"\xC9cart entre index et somme",absent:"Aucun relev\xE9 re\xE7u",estimated:"Estimations \xE9cart\xE9es",unqualified:"Qualit\xE9 de mesure non pr\xE9cis\xE9e"},Te=class extends L{constructor(){super(...arguments);this.narrow=!1;this.error="";this.busy=!1;this.connecting=!1;this.remoteBack=!1;this.editClient=!1;this.editSecret=!1;this.period="Jour";this.anchor="";this.euro=!0;this.selected=-1;this.details=!1;this.more=!1;this.devicesEuro=!0;this.timer=0;this.seq=0;this.size=900;this.observer=new ResizeObserver(([t])=>{this.size=t.contentRect.width,this.requestUpdate()});this.opening=!1;this.follow=!0;this.chartView=""}static{this.styles=Bt}static{this.properties={narrow:{type:Boolean}}}updated(){let t=this.renderRoot.querySelector(".plot-scroll");if(!t){this.chartView="";return}let s=t.querySelector("button.selected"),i=[this.period,this.report?.days[0]?.[0],t.clientWidth,t.scrollWidth].join("/");if(i!==this.chartView)if(this.chartView=i,s&&t.scrollWidth>t.clientWidth){let n=s.getBoundingClientRect();t.scrollLeft+=n.left-t.getBoundingClientRect().left+(n.width-t.clientWidth)/2}else t.scrollLeft=0}set hass(t){let s=!this.hostApi,i=this.report?.config?.power,n=this.hostApi;this.hostApi=t,s&&this.isConnected&&this.load(),(s||n?.themes?.darkMode!==t.themes?.darkMode||i&&n?.states[i]!==t.states[i])&&this.requestUpdate()}get hass(){return this.hostApi}connectedCallback(){super.connectedCallback(),this.observer.observe(this),this.hostApi&&this.load()}disconnectedCallback(){super.disconnectedCallback(),this.file?.discard(),this.file=void 0,this.seq++,window.clearTimeout(this.timer),this.observer.disconnect(),this.opening=!1}api(t,s={}){return this.hass.callApi("POST","eleconomy/panel",{action:t,...s})}fail(t){this.error=Cs[Ft(t)]??"Lecture impossible. V\xE9rifiez la connexion puis r\xE9essayez.";let s=t,i=s?.body?.retry_after??s?.retry_after;typeof i=="number"&&Number.isFinite(i)&&i>0&&(this.error+=" Nouvel essai possible le "+le(Math.floor(Date.now()/1e3)+i)+".")}top(){this.scrollTop=0,this.requestUpdate()}async load(){if(this.draft||this.connecting||!this.isConnected)return;let t=++this.seq;this.opening=!0,window.clearTimeout(this.timer);try{let s=this.report,i=s&&this.anchor?At(this.anchor,this.period,s.today,s.earliest,s.config?.cycle_day??1):{},n=await this.api("open",i);if(t!==this.seq)return;if(this.error="",(s?.revision!==n.revision||s?.today!==n.today)&&(this.periodCheck=void 0),this.report=n,!n.config)this.draft=new oe(n.catalog,null,()=>this.requestUpdate());else if((!this.anchor||this.follow&&s?.today!==n.today)&&(this.anchor=n.today,n.days.at(-1)?.[0]!==this.anchor)){this.load();return}}catch(s){t===this.seq&&this.fail(s)}finally{if(t===this.seq){this.opening=!1,this.requestUpdate();let s=["running","reading"].some(i=>i===this.report?.local.state||i===this.report?.remote.state);!this.draft&&!this.connecting&&this.isConnected&&(this.timer=window.setTimeout(()=>{this.load()},s?1800:3e4))}}}async change(t){if(!this.busy){this.busy=!0,this.error="",this.seq++,window.clearTimeout(this.timer),this.requestUpdate();try{await t()}catch(s){this.fail(s)}finally{this.busy=!1,this.requestUpdate()}}}home(){if(!this.file?.busy)return this.file?.discard(),this.file=void 0,this.connecting=!1,this.gateway=void 0,this.draft=void 0,this.error="",this.top(),this.load()}settings(){return this.change(async()=>{let t=await this.api("settings");this.report={...this.report,...t},this.draft=new oe(t.catalog,t.config,()=>this.requestUpdate()),this.file=new Se(this.hass,()=>this.requestUpdate()),this.top()})}save(){if(!this.file?.busy)return this.change(async()=>{let t=this.draft.payload;await this.api("save",{form:t}),this.report?.config&&(this.report.config={...this.report.config,cycle_day:t.cycle_day}),this.details=!1,this.periodCheck=void 0,await this.home()})}remote(){if(!(this.busy||this.file?.busy))return this.remoteBack=!!this.draft,this.connecting=!0,this.gateway=void 0,this.editClient=!1,this.editSecret=this.report?.remote.state==="identity",this.top(),this.loadGateway()}loadGateway(){return this.change(async()=>{this.gateway=this.report?.demo?{meter_saved:!1,client_saved:!1,secret_saved:!1}:await this.api("gateway_settings")})}leaveGateway(){this.remoteBack?(this.connecting=!1,this.gateway=void 0,this.error="",this.top()):this.home()}authorize(t){if(t.preventDefault(),this.busy||!this.gateway)return;let s=t.currentTarget,i=new FormData(s),n={consent:i.get("consent")==="on"};for(let p of["meter","client_id","client_secret"]){let l=i.get(p);typeof l=="string"&&l.trim()&&(n[p]=l.trim())}this.report?.demo&&Object.assign(n,{meter:"00000000000000",client_id:"demo-client",client_secret:"demo"});let a=s.elements.namedItem("client_secret");return a&&(a.value=""),this.change(async()=>{try{await this.api("connect",n)}catch(p){let l=Ft(p);throw(l==="identity"||l==="secret_required")&&(this.editSecret=!0),l==="client_required"&&(this.editClient=!0),p}await this.home()})}go(t,s=this.period){let i=this.report;this.anchor=t>i.today?i.today:t<i.earliest?i.earliest:t,this.period=s,this.selected=-1,this.details=!1,this.follow=this.anchor===i.today,this.periodCheck=void 0,this.load(),this.requestUpdate()}async comparePeriod(){if(this.period!=="Semaine"&&this.period!=="Ann\xE9e"||this.periodCheck?.pending||this.opening)return;let t={pending:!0,failed:!1,comparison:null};this.periodCheck=t,this.requestUpdate();try{let s=await this.api("comparison",{period:this.period,anchor:this.anchor});t.comparison=s.comparison}catch{t.failed=!0}finally{t.pending=!1,this.periodCheck===t&&this.requestUpdate()}}comparisonDetail(){let t=this.period;if(t!=="Semaine"&&t!=="Ann\xE9e")return d;let s=this.periodCheck,i=s?.comparison,n=t==="Semaine"?"la semaine affich\xE9e":"l\u2019ann\xE9e affich\xE9e",a=t==="Semaine"?"la semaine pr\xE9c\xE9dente":"l\u2019ann\xE9e pr\xE9c\xE9dente";return o`<div class="period-comparison">
      <button class="link" ?disabled=${s?.pending||this.opening}
        @click=${this.comparePeriod}>Comparer ${n}</button>
      ${s?o`<p aria-live="polite">${s.pending?"Comparaison en cours\u2026":s.failed?"Comparaison indisponible. R\xE9essayez.":i?o`${Math.abs(i.delta)<5e3?"\xC9cart nul":_(Math.abs(i.delta))+(i.delta>0?" de plus":" de moins")}
          par rapport à ${a}. Référence · ${Ge(i)}`:"Couverture insuffisante pour comparer ces p\xE9riodes."}</p>`:d}
    </div>`}live(){let t=this.report?.config?.power;if(!t)return d;let s=this.hass.states[t],i=s?.attributes.unit_of_measurement,n=Number(s?.state)*(i==="kW"?1e3:1),a=Number.isFinite(n)&&["kW","W"].includes(i);return o`<span class="live" title="Puissance en direct">${a?o`<i></i> ${_t(n)} W`:"Direct indisponible"}</span>`}remoteForm(){let t=this.report.demo,s=this.gateway;if(!s)return o`<section class="connect flow" aria-label="Connexion MyElectricalData">
      <h1>Connexion MyElectricalData</h1>
      ${this.error?o`<p class="error" role="alert">${this.error}</p>`:o`<p class="quiet" role="status">Vérification des identifiants enregistrés…</p>`}
      <div class="between"><button type="button" ?disabled=${this.busy} @click=${this.leaveGateway}>Retour</button>
        ${this.error?o`<button class="primary" type="button" ?disabled=${this.busy} @click=${this.loadGateway}>Réessayer</button>`:d}</div>
    </section>`;let i=!s.client_saved||this.editClient,n=!s.secret_saved||this.editSecret,a=s.meter_saved&&!i&&!n;return o`<form class="connect flow" @submit=${this.authorize}>
      <h1>Connexion MyElectricalData</h1>
      <section class="panel fields">
        ${t?o`<p>Simulation locale sur une courbe fictive. Aucune connexion externe et aucun identifiant à saisir.</p>`:o`<p>Vérifiez que le consentement Enedis est actif sur le portail MyElectricalData V2. Le Client ID et le secret client se trouvent dans ses paramètres API.</p>
         <a href="https://www.v2.myelectricaldata.fr/" target="_blank" rel="noopener noreferrer" referrerpolicy="no-referrer">Autoriser sur MyElectricalData ↗</a>
         ${s.meter_saved?o`<p class="quiet">PRM du compteur déjà enregistré.</p>`:o`<label>PRM du compteur · 14 chiffres<input type="password" name="meter" autocomplete="off" inputmode="numeric" pattern="[0-9]{14}" maxlength="14" required ?disabled=${this.busy}></label>`}
         ${s.client_saved?o`<div class="between"><small>Client ID enregistré.</small>
           <button class="link" type="button" aria-expanded=${i} ?disabled=${this.busy}
             @click=${()=>{this.editClient=!this.editClient,this.requestUpdate()}}>${i?"Garder le Client ID enregistr\xE9":"Modifier le Client ID"}</button></div>`:d}
         ${i?o`<label>Client ID MyElectricalData<input type="text" name="client_id" autocomplete="off" autocapitalize="off" spellcheck="false" maxlength="256" required ?disabled=${this.busy}></label>`:d}
         ${s.secret_saved?o`<div class="between"><small>Secret client conservé dans Home Assistant.</small>
           <button class="link" type="button" aria-expanded=${n} ?disabled=${this.busy}
             @click=${()=>{this.editSecret=!this.editSecret,this.requestUpdate()}}>${n?"Garder le secret enregistr\xE9":"Remplacer le secret"}</button></div>`:d}
         ${n?o`<label>${s.secret_saved?"Secret client de remplacement":"Secret client MyElectricalData"}<input type="password" name="client_secret" autocomplete="new-password" maxlength="4096" required ?disabled=${this.busy}></label>`:d}`}
        <p class="quiet">Les relevés de la veille sont prioritaires le matin. L’historique ancien reprend en arrière-plan selon les disponibilités de la passerelle.</p>
        <label class="check"><input type="checkbox" name="consent" required>
          ${t?"J\u2019autorise la simulation sur le compteur fictif.":a?"Je confirme que le consentement Enedis est actif et j\u2019autorise la reprise de la lecture.":"J\u2019autorise la lecture Enedis via MyElectricalData pour le compteur du foyer."}</label>
      </section>
      ${this.error?o`<p class="error" role="alert">${this.error}</p>`:d}
      <div class="between"><button type="button" ?disabled=${this.busy} @click=${this.leaveGateway}>Retour</button>
       <button class="primary" ?disabled=${this.busy}>${this.busy?"V\xE9rification\u2026":t?"Simuler l\u2019import":a?"Reprendre la lecture":"Connecter Enedis"}</button></div>
    </form>`}job(t,s){if(!s.total)return d;let i=s.next?le(s.next):"",n=Es[s.reason??s.state??""],a=s.coverage?Ss[s.coverage]:null;return o`<div class="fields">
      <div class="between"><b>${t} · ${Nt[s.state??""]??"En attente"}</b><span>${s.done} / ${s.total} jours traités</span></div>
      <progress aria-label=${t} value=${s.done} max=${s.total}></progress>
      <small>${s.covered} complets · ${s.partial} partiels · ${s.empty} sans relevés · ${y(s.energy)} lus à la source</small>
      ${s.yesterday&&a?o`<small>Lecture du ${x(s.yesterday)} · ${a}</small>`:d}
      ${s.last?o`<small>Dernière lecture réussie le ${le(s.last)}
        ${s.received?o`<br>Dates reçues · ${s.received.length?s.received.map(p=>x(p,{dateStyle:"short"})).join(", "):"Aucun relev\xE9 exploitable"}`:o`<br>Dates du lot non enregistrées par la version précédente`}</small>`:d}
      ${n?o`<small>${n}</small>`:d}
      ${i&&s.enabled&&!Me(s)?o`<small>Prochaine lecture possible le ${i}</small>`:d}
    </div>`}imports(t){return o`<section class="panel fields">
      <h2>Historique</h2>${this.job("Home Assistant",t.local)}
      <div><button ?disabled=${this.busy||t.local.state==="running"} @click=${()=>this.change(async()=>{await this.api("restart"),await this.home()})}>Relire l’historique local</button></div>
      <div class="divider"></div>
      ${this.draft?.changedMeter?o`<small>Enregistrez le changement de compteur avant d’importer des relevés.</small>`:this.file?.render(t,this.busy)}
      <div class="divider"></div>
      ${t.remote.enabled?o`${this.job("Enedis via MyElectricalData",t.remote)}
        <div class="cluster"><button ?disabled=${this.busy||this.file?.busy} @click=${this.remote}>${Me(t.remote)??"G\xE9rer la connexion Enedis"}</button>
          <button @click=${()=>this.change(async()=>{await this.api("disconnect"),await this.home()})}>Déconnecter Enedis</button></div>
        <small>La déconnexion retire les identifiants locaux et conserve les relevés. Révoquez aussi l’accès chez le fournisseur.</small>`:o`<div class="between"><b>Enedis · non connecté</b><button ?disabled=${this.busy||this.file?.busy} @click=${this.remote}>Autoriser Enedis</button></div>`}
      <small>Enedis fait foi pour le foyer. Un créneau n’est compté qu’une fois. Les imports de fichiers ne sollicitent pas MyElectricalData.</small>
    </section>`}provenance(t){let s=t.totals,i=this.period==="Jour"?t.detail:null,n=i?Et(t):[],a=new Set(t.days.flatMap(p=>p[7].sources));return o`<section class="panel details">
      <div class="between"><h2>Détail des relevés</h2><button class="plain" @click=${()=>{this.details=!1,this.requestUpdate()}}>Fermer ×</button></div>
      <div class="columns"><div>
        <div class="line"><b>Couverture des relevés</b><span>${U(s.seconds)} sur ${U(s.elapsed)}</span></div>
        ${s.seconds<s.elapsed?o`<p class="warn">${s.seconds?"Relev\xE9s partiels":"Aucun relev\xE9 sur la p\xE9riode \xE9coul\xE9e"}.</p>`:d}
        ${i?.graph.length?o`<div class="line"><span>Dernier relevé</span><b>${H(i.graph.at(-1)[1])==="00:00"?"24:00":H(i.graph.at(-1)[1])}</b></div>`:d}
        <div class="line"><span>Home Assistant</span><b>${y(!a.has("local")&&!s.local?null:s.local)}</b></div>
        <div class="line"><span>Enedis</span><b>${y(![...a].some(p=>p!=="local")&&!s.enedis?null:s.enedis)}</b></div>
        ${a.size?o`<small>Sources retenues · ${[...a].map(G).join(", ")}</small>`:d}
      </div><div>
        <div class="line"><b>Dépenses connues</b><span>${_(s.known)}</span></div>
        <p>Énergie ${_(s.seconds>s.unpriced?s.cost:null)} ·
          Abonnement ${_(s.unknown===t.days.length?null:s.subscription)}</p>
        <div class="line"><b>Énergie valorisée</b><span>${y(s.priced)} sur ${y(s.energy)}</span></div>
        ${["hp","hc","base"].map(p=>s[p]?o`<div class="line"><span>${p.toUpperCase()} · ${y(s[p])}</span><b>${_(s[p+"_cost"])}</b></div>`:d)}
        ${s.unpriced?o`<p class="warn">${y(s.energy-s.priced)} sans prix certain. Vérifiez la date d’effet, les horaires et les relevés à cheval sur deux tarifs.</p>`:d}
        ${s.unknown?o`<p class="warn">${s.unknown} jour(s) sans contrat applicable.</p>`:d}
      </div></div>
      ${i?o`<div>
        ${n.length?o`<h3>Sans relevés</h3><p>${n.map(([p,l])=>H(p)+" \u2013 "+(H(l)==="00:00"?"24:00":H(l))).join(" \xB7 ")}</p>`:d}
        ${Object.entries(i.issues).map(([p,l])=>Object.keys(l).length?o`<p class="quiet">${G(p)} · ${Object.entries(l).map(([c,h])=>(Ms[c]??c)+" \xD7 "+h).join(" \xB7 ")}</p>`:d)}
      </div>
      ${i.overlaps.length?o`<div><h3>Chevauchements</h3>
        <p class="quiet">Enedis prime sur Home Assistant lors des nouvelles lectures. Entre deux courbes Enedis, le pas le plus fin prime à couverture égale, puis le fichier. L’écart compare Home Assistant à Enedis sur les mêmes créneaux.</p>
        <ul class="list">${i.overlaps.map(([p,l,c])=>o`<li><span>${H(p)} · ${l.map(G).join(" + ")} retenu</span>
          <b>${c==null?"\xC9cart non comparable":c===0?"Concordance":y(c)}</b></li>`)}</ul></div>`:d}`:o`<div><p>${s.full} jours complets · ${s.partial} partiels · ${s.empty} sans relevés</p>
        <details><summary>Examiner les jours</summary><ul class="list">${t.days.map(([p,l,,,c,,,h])=>o`<li>
          <button class="link" @click=${()=>this.go(p,"Jour")}>${x(p)}</button>
          <span>${U(c)} / ${U(h.elapsed)} · ${y(l)}</span></li>`)}</ul></details></div>`}
      <details><summary>Avancement des imports</summary><div class="flow">${this.job("Home Assistant",t.local)}
        ${t.remote.enabled?this.job("Enedis",t.remote):"Enedis non connect\xE9"}</div></details>
    </section>`}dashboard(t){let s=t.totals,i=t.days[0][0],n=t.days.at(-1)[0],a=this.period,p=s.seconds===s.unpriced&&s.known!=null,l=t.config?.cycle_day??1,c=a==="Mois"?X(n,l):{first:i,last:n},h=t.remote;return o`${jt(t,this.comparisonDetail())}
    <section class="history" aria-label="Historique">
    <h2 class="history-title">Historique</h2>
    <div class="between period">
      <div class="tabs periods">${wt.map(u=>o`<button aria-pressed=${a===u} @click=${()=>this.go(this.anchor,u)}>${u}</button>`)}</div>
      <div class="cluster">
        <button class="square" aria-label="Période précédente" ?disabled=${i<=t.earliest} @click=${()=>this.go(J(c.first,-1,a,l))}>${ce("left")}</button>
        <label class="calendar">${Ct(c.first,c.last,a)}
          <input type="date" aria-label="Choisir la date" .value=${this.anchor} min=${t.earliest} max=${t.today}
            @change=${u=>{let m=u.target.value;m&&this.go(m)}}></label>
        <button class="square" aria-label="Période suivante" ?disabled=${n>=t.today} @click=${()=>this.go(J(c.first,1,a,l))}>${ce("right")}</button>
        <button aria-label="Période actuelle" ?disabled=${n>=t.today} @click=${()=>this.go(t.today)}>${ce("calendar")}<span class="hideSmall">Aujourd’hui</span></button>
      </div>
    </div>
    <p class="history-totals">Dépenses connues <b>${_(s.known)}</b>
      ${p?o`<small>Abonnement seul</small>`:d}
      <span>Consommation <b>${y(s.seconds?s.energy:null)}</b></span></p>
    ${c.first<i?o`<small>Historique disponible à partir du ${x(i)}.</small>`:d}
    <div class="status">
      <div class="between"><div class="notice">
        ${s.seconds?s.known==null?o`<span class="warn">Dépenses indisponibles</span>`:d:o`<span class=${s.elapsed?"warn":""}>${s.elapsed?"Sans relev\xE9s":"En attente des premiers relev\xE9s"}</span>`}
        <button class="link" aria-expanded=${this.details} @click=${()=>{this.details=!this.details,this.requestUpdate()}}>${this.details?"Masquer le d\xE9tail":"Voir les relev\xE9s"}</button></div>
        <div class="notice">${t.local.state!=="done"?o`<span class="progressLabel">${t.local.state==="error"?"Import local interrompu":"Import local "+t.local.done+"/"+t.local.total}</span>`:d}
          ${h.enabled?o`<span class="progressLabel">Enedis ${["waiting","reading","done"].includes(h.state)?h.done+"/"+h.total:"\xB7 "+(Nt[h.state]??"En attente")}</span>
            ${Me(h)?o`<button class="link" ?disabled=${this.busy} @click=${this.remote}>${Me(h)}</button>`:d}`:o`<button class="link" @click=${this.remote}>Autoriser Enedis</button>`}</div>
      </div>
      ${this.details?this.provenance(t):d}
    </div>
    ${Ht(t,a,this.euro,this.selected,u=>{u!==this.selected&&(this.selected=u,this.requestUpdate())},u=>{this.euro=u,this.requestUpdate()},u=>this.go(u,a==="Ann\xE9e"?"Mois":"Jour"),this.size)}
    </section>
    ${It(t,this.devicesEuro,u=>{this.devicesEuro=u,this.requestUpdate()},this.more,()=>{this.more=!this.more,this.requestUpdate()})}`}render(){let t=this.hostApi?.themes?.darkMode??matchMedia("(prefers-color-scheme: dark)").matches,s=this.report;return o`<main class=${t?"dark":""}>
      <header><div class="row">
        ${this.narrow?o`<button class="square plain" aria-label="Home Assistant" @click=${()=>this.dispatchEvent(new CustomEvent("hass-toggle-menu",{bubbles:!0,composed:!0}))}>${ce("menu")}</button>`:d}
        <img class="brand" alt="Eleconomy" src="/eleconomy-assets/eleconomy-${t?"dark":"light"}.svg">
        ${s?.demo?o`<span class="tag">Démo</span>`:d}
      </div>
      ${s?.config&&!this.draft&&!this.connecting?o`<div class="cluster">${this.live()}
        <button aria-label="Paramètres" @click=${this.settings}>${ce("settings")}<span class="hideSmall">Paramètres</span></button>
      </div>`:d}</header>
      ${this.connecting?this.remoteForm():this.draft?o`
        ${s?.config?o`<div class="setup back"><button class="plain" ?disabled=${this.busy||this.file?.busy} @click=${()=>this.home()}>← Retour à Eleconomy</button></div>`:d}
        ${this.draft.render(this.busy||!!this.file?.busy,()=>{this.save()},()=>{this.home()},this.error)}
        ${s?.config?o`<div class="setup">${this.imports(s)}</div>`:d}`:o`${this.error?o`<div role="alert" class="error between">${this.error}<button @click=${this.load}>Réessayer</button></div>`:d}
          ${s?.config&&s.days?this.dashboard(s):this.error?d:o`<p class="spin">Ouverture d’Eleconomy…</p>`}`}
    </main>`}};var Qe="M18 5.2A9.9 9.9 0 0 0 3.2 9.2H2a1.05 1.05 0 0 0 0 2.1h.65a9.9 9.9 0 0 0-.06 1.55H1.95a1.05 1.05 0 1 0 0 2.1h1.03a9.8 9.8 0 0 0 10.83 7.01l1.37-3.1a7.1 7.1 0 0 1-9.17-3.91h4.95a1.05 1.05 0 0 0 0-2.1h-5.4a7 7 0 0 1 .09-1.55h6.89a1.05 1.05 0 0 0 0-2.1H6.35a7.12 7.12 0 0 1 9.86-2.02Z",Ye="M21.05 2.1 12.6 13.95a.4.4 0 0 0 .32.64h4.1l-2.88 8.06c-.15.4.31.63.57.3l9.1-11.65a.4.4 0 0 0-.31-.65h-4.45l2.63-8.3c.14-.42-.36-.6-.63-.25Z",Ts="M0 0h19v5H6v6h11v5H6v7h13v5H0Z M23 0h6v28h-6Z M50 20H36a5.6 5.6 0 0 0 9.6 2l3.6 3.3a11 11 0 1 1 1.1-6.5ZM36 16h9a4.5 4.5 0 0 0-9 0Z M72 12l-4 3.1a5.5 5.5 0 1 0 0 6.7l4 3.2a10.7 10.7 0 1 1 0-13Z",Rs="M94 18a10.7 10.7 0 1 1-21.4 0 10.7 10.7 0 0 1 21.4 0Zm-5.8 0a4.9 4.9 0 1 0-9.8 0 4.9 4.9 0 0 0 9.8 0Z M97 8h5.6v2.3a8 8 0 0 1 14 5.5V28h-6V17c0-5.4-7.6-5.4-7.6.1V28h-6Z M141 18a10.7 10.7 0 1 1-21.4 0 10.7 10.7 0 0 1 21.4 0Zm-5.8 0a4.9 4.9 0 1 0-9.8 0 4.9 4.9 0 0 0 9.8 0Z M144 8h5.7v2.4a7.5 7.5 0 0 1 12 .5c5.4-6.8 14.6-3.9 14.6 5.5V28h-6V17c0-5.1-6.9-5.1-6.9 0v11h-6V17c0-5.1-7.4-5.1-7.4 0v11h-6Z M178 8h6.6l5.2 12.6L195 8h6.2l-9.8 22.8c-2.4 5.6-6 7.9-12.4 6.9-38.4-6-64.4-5.8-105.4-4.1 38.8-5.8 76.2-5.5 104.1-1.6 4.6.7 7.1.1 8.5-3.4Z",F=(r,e,t)=>`<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 ${r} ${e}" role="img" aria-labelledby="title"><title id="title">Eleconomy</title>${t}</svg>
`,Re=(r,e)=>`<path fill="${r}" d="${Qe}"/><path fill="${e}" d="${Ye}"/>`,de='<defs><linearGradient id="frame" x2="1" y2="1"><stop stop-color="#01434A"/><stop offset="1" stop-color="#061D24"/></linearGradient><linearGradient id="euro" x2="0" y2="1"><stop stop-color="#26DED1"/><stop offset=".65" stop-color="#14B8A6"/><stop offset="1" stop-color="#0B9C91"/></linearGradient><linearGradient id="bolt" x2="0" y2="1"><stop stop-color="#FFEC77"/><stop offset=".62" stop-color="#FACC15"/><stop offset="1" stop-color="#F3B605"/></linearGradient></defs>',Y=Re("url(#euro)","url(#bolt)"),Xe=(r,e)=>F(64,64,`${de}<rect width="64" height="64" rx="16" fill="${r}"/><g transform="translate(9 9) scale(1.92)">${e}</g>`),Ke=r=>`<g transform="translate(91 13) skewX(-11)" fill-rule="evenodd"><path fill="${r}" d="${Ts}"/><path fill="url(#euro)" d="${Rs}"/></g>`,ji={"eleconomy.svg":F(308,80,`${de}<rect width="308" height="80" rx="14" fill="url(#frame)"/><g transform="translate(8 6) scale(2.8)">${Y}</g><path stroke="#72949A" opacity=".65" d="M81 13v54"/>${Ke("#fff")}<text x="89" y="66" fill="#B7C7CA" font-family="system-ui,sans-serif" font-size="12">Suivi \xB7 Analyse \xB7 Co\xFBt \xB7 \xC9conomies</text>`),"eleconomy-light.svg":F(293,48,`${de}<g transform="scale(2)">${Y}</g><g transform="translate(-28 -10)">${Ke("#132B33")}</g>`),"eleconomy-dark.svg":F(293,48,`${de}<g transform="scale(2)">${Y}</g><g transform="translate(-28 -10)">${Ke("#F5FAFC")}</g>`),"icon.svg":Xe("url(#frame)",Y),"icon-light.svg":Xe("#F8FBFB",Y),"icon-oled.svg":Xe("#000",Re("#fff","#fff")),"icon-transparent.svg":F(24,24,`${de}${Y}`),"icon-mono.svg":F(24,24,Re("currentColor","currentColor")),"icon-24.svg":F(24,24,Re("#14B8A6","#FACC15"))};window.customIcons??={};window.customIcons.eleconomy??={getIcon:async r=>({path:r==="brand"?Qe+" "+Ye:"",viewBox:"0 0 24 24"}),getIconList:async()=>[{name:"brand",keywords:["electricity","euro"]}]};customElements.get("eleconomy-panel")||customElements.define("eleconomy-panel",Te);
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
