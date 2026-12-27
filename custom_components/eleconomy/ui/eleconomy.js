var J=globalThis,G=J.ShadowRoot&&(J.ShadyCSS===void 0||J.ShadyCSS.nativeShadow)&&"adoptedStyleSheets"in Document.prototype&&"replace"in CSSStyleSheet.prototype,he=Symbol(),Me=new WeakMap,B=class{constructor(e,t,s){if(this._$cssResult$=!0,s!==he)throw Error("CSSResult is not constructable. Use `unsafeCSS` or `css` instead.");this.cssText=e,this.t=t}get styleSheet(){let e=this.o,t=this.t;if(G&&e===void 0){let s=t!==void 0&&t.length===1;s&&(e=Me.get(t)),e===void 0&&((this.o=e=new CSSStyleSheet).replaceSync(this.cssText),s&&Me.set(t,e))}return e}toString(){return this.cssText}},Te=n=>new B(typeof n=="string"?n:n+"",void 0,he),ue=(n,...e)=>{let t=n.length===1?n[0]:e.reduce((s,i,r)=>s+(o=>{if(o._$cssResult$===!0)return o.cssText;if(typeof o=="number")return o;throw Error("Value passed to 'css' function must be a 'css' function result: "+o+". Use 'unsafeCSS' to pass non-literal values, but take care to ensure page security.")})(i)+n[r+1],n[0]);return new B(t,n,he)},Pe=(n,e)=>{if(G)n.adoptedStyleSheets=e.map(t=>t instanceof CSSStyleSheet?t:t.styleSheet);else for(let t of e){let s=document.createElement("style"),i=J.litNonce;i!==void 0&&s.setAttribute("nonce",i),s.textContent=t.cssText,n.appendChild(s)}},me=G?n=>n:n=>n instanceof CSSStyleSheet?(e=>{let t="";for(let s of e.cssRules)t+=s.cssText;return Te(t)})(n):n;var{is:ot,defineProperty:at,getOwnPropertyDescriptor:lt,getOwnPropertyNames:ct,getOwnPropertySymbols:pt,getPrototypeOf:dt}=Object,K=globalThis,Re=K.trustedTypes,ht=Re?Re.emptyScript:"",ut=K.reactiveElementPolyfillSupport,N=(n,e)=>n,ge={toAttribute(n,e){switch(e){case Boolean:n=n?ht:null;break;case Object:case Array:n=n==null?n:JSON.stringify(n)}return n},fromAttribute(n,e){let t=n;switch(e){case Boolean:t=n!==null;break;case Number:t=n===null?null:Number(n);break;case Object:case Array:try{t=JSON.parse(n)}catch{t=null}}return t}},ze=(n,e)=>!ot(n,e),He={attribute:!0,type:String,converter:ge,reflect:!1,useDefault:!1,hasChanged:ze};Symbol.metadata??=Symbol("metadata"),K.litPropertyMetadata??=new WeakMap;var w=class extends HTMLElement{static addInitializer(e){this._$Ei(),(this.l??=[]).push(e)}static get observedAttributes(){return this.finalize(),this._$Eh&&[...this._$Eh.keys()]}static createProperty(e,t=He){if(t.state&&(t.attribute=!1),this._$Ei(),this.prototype.hasOwnProperty(e)&&((t=Object.create(t)).wrapped=!0),this.elementProperties.set(e,t),!t.noAccessor){let s=Symbol(),i=this.getPropertyDescriptor(e,s,t);i!==void 0&&at(this.prototype,e,i)}}static getPropertyDescriptor(e,t,s){let{get:i,set:r}=lt(this.prototype,e)??{get(){return this[t]},set(o){this[t]=o}};return{get:i,set(o){let u=i?.call(this);r?.call(this,o),this.requestUpdate(e,u,s)},configurable:!0,enumerable:!0}}static getPropertyOptions(e){return this.elementProperties.get(e)??He}static _$Ei(){if(this.hasOwnProperty(N("elementProperties")))return;let e=dt(this);e.finalize(),e.l!==void 0&&(this.l=[...e.l]),this.elementProperties=new Map(e.elementProperties)}static finalize(){if(this.hasOwnProperty(N("finalized")))return;if(this.finalized=!0,this._$Ei(),this.hasOwnProperty(N("properties"))){let t=this.properties,s=[...ct(t),...pt(t)];for(let i of s)this.createProperty(i,t[i])}let e=this[Symbol.metadata];if(e!==null){let t=litPropertyMetadata.get(e);if(t!==void 0)for(let[s,i]of t)this.elementProperties.set(s,i)}this._$Eh=new Map;for(let[t,s]of this.elementProperties){let i=this._$Eu(t,s);i!==void 0&&this._$Eh.set(i,t)}this.elementStyles=this.finalizeStyles(this.styles)}static finalizeStyles(e){let t=[];if(Array.isArray(e)){let s=new Set(e.flat(1/0).reverse());for(let i of s)t.unshift(me(i))}else e!==void 0&&t.push(me(e));return t}static _$Eu(e,t){let s=t.attribute;return s===!1?void 0:typeof s=="string"?s:typeof e=="string"?e.toLowerCase():void 0}constructor(){super(),this._$Ep=void 0,this.isUpdatePending=!1,this.hasUpdated=!1,this._$Em=null,this._$Ev()}_$Ev(){this._$ES=new Promise(e=>this.enableUpdating=e),this._$AL=new Map,this._$E_(),this.requestUpdate(),this.constructor.l?.forEach(e=>e(this))}addController(e){(this._$EO??=new Set).add(e),this.renderRoot!==void 0&&this.isConnected&&e.hostConnected?.()}removeController(e){this._$EO?.delete(e)}_$E_(){let e=new Map,t=this.constructor.elementProperties;for(let s of t.keys())this.hasOwnProperty(s)&&(e.set(s,this[s]),delete this[s]);e.size>0&&(this._$Ep=e)}createRenderRoot(){let e=this.shadowRoot??this.attachShadow(this.constructor.shadowRootOptions);return Pe(e,this.constructor.elementStyles),e}connectedCallback(){this.renderRoot??=this.createRenderRoot(),this.enableUpdating(!0),this._$EO?.forEach(e=>e.hostConnected?.())}enableUpdating(e){}disconnectedCallback(){this._$EO?.forEach(e=>e.hostDisconnected?.())}attributeChangedCallback(e,t,s){this._$AK(e,s)}_$ET(e,t){let s=this.constructor.elementProperties.get(e),i=this.constructor._$Eu(e,s);if(i!==void 0&&s.reflect===!0){let r=(s.converter?.toAttribute!==void 0?s.converter:ge).toAttribute(t,s.type);this._$Em=e,r==null?this.removeAttribute(i):this.setAttribute(i,r),this._$Em=null}}_$AK(e,t){let s=this.constructor,i=s._$Eh.get(e);if(i!==void 0&&this._$Em!==i){let r=s.getPropertyOptions(i),o=typeof r.converter=="function"?{fromAttribute:r.converter}:r.converter?.fromAttribute!==void 0?r.converter:ge;this._$Em=i;let u=o.fromAttribute(t,r.type);this[i]=u??this._$Ej?.get(i)??u,this._$Em=null}}requestUpdate(e,t,s,i=!1,r){if(e!==void 0){let o=this.constructor;if(i===!1&&(r=this[e]),s??=o.getPropertyOptions(e),!((s.hasChanged??ze)(r,t)||s.useDefault&&s.reflect&&r===this._$Ej?.get(e)&&!this.hasAttribute(o._$Eu(e,s))))return;this.C(e,t,s)}this.isUpdatePending===!1&&(this._$ES=this._$EP())}C(e,t,{useDefault:s,reflect:i,wrapped:r},o){s&&!(this._$Ej??=new Map).has(e)&&(this._$Ej.set(e,o??t??this[e]),r!==!0||o!==void 0)||(this._$AL.has(e)||(this.hasUpdated||s||(t=void 0),this._$AL.set(e,t)),i===!0&&this._$Em!==e&&(this._$Eq??=new Set).add(e))}async _$EP(){this.isUpdatePending=!0;try{await this._$ES}catch(t){Promise.reject(t)}let e=this.scheduleUpdate();return e!=null&&await e,!this.isUpdatePending}scheduleUpdate(){return this.performUpdate()}performUpdate(){if(!this.isUpdatePending)return;if(!this.hasUpdated){if(this.renderRoot??=this.createRenderRoot(),this._$Ep){for(let[i,r]of this._$Ep)this[i]=r;this._$Ep=void 0}let s=this.constructor.elementProperties;if(s.size>0)for(let[i,r]of s){let{wrapped:o}=r,u=this[i];o!==!0||this._$AL.has(i)||u===void 0||this.C(i,void 0,r,u)}}let e=!1,t=this._$AL;try{e=this.shouldUpdate(t),e?(this.willUpdate(t),this._$EO?.forEach(s=>s.hostUpdate?.()),this.update(t)):this._$EM()}catch(s){throw e=!1,this._$EM(),s}e&&this._$AE(t)}willUpdate(e){}_$AE(e){this._$EO?.forEach(t=>t.hostUpdated?.()),this.hasUpdated||(this.hasUpdated=!0,this.firstUpdated(e)),this.updated(e)}_$EM(){this._$AL=new Map,this.isUpdatePending=!1}get updateComplete(){return this.getUpdateComplete()}getUpdateComplete(){return this._$ES}shouldUpdate(e){return!0}update(e){this._$Eq&&=this._$Eq.forEach(t=>this._$ET(t,this[t])),this._$EM()}updated(e){}firstUpdated(e){}};w.elementStyles=[],w.shadowRootOptions={mode:"open"},w[N("elementProperties")]=new Map,w[N("finalized")]=new Map,ut?.({ReactiveElement:w}),(K.reactiveElementVersions??=[]).push("2.1.2");var be=globalThis,Ue=n=>n,Q=be.trustedTypes,qe=Q?Q.createPolicy("lit-html",{createHTML:n=>n}):void 0,ve="$lit$",A=`lit$${Math.random().toFixed(9).slice(2)}$`,$e="?"+A,mt=`<${$e}>`,R=document,I=()=>R.createComment(""),V=n=>n===null||typeof n!="object"&&typeof n!="function",xe=Array.isArray,je=n=>xe(n)||typeof n?.[Symbol.iterator]=="function",fe=`[ 	
\f\r]`,j=/<(?:(!--|\/[^a-zA-Z])|(\/?[a-zA-Z][^>\s]*)|(\/?$))/g,De=/-->/g,Le=/>/g,T=RegExp(`>|${fe}(?:([^\\s"'>=/]+)(${fe}*=${fe}*(?:[^ 	
\f\r"'\`<>=]|("|')|))|$)`,"g"),Oe=/'/g,Be=/"/g,Ie=/^(?:script|style|textarea|title)$/i,ye=n=>(e,...t)=>({_$litType$:n,strings:e,values:t}),a=ye(1),Ve=ye(2),Rt=ye(3),H=Symbol.for("lit-noChange"),p=Symbol.for("lit-nothing"),Ne=new WeakMap,P=R.createTreeWalker(R,129);function Fe(n,e){if(!xe(n)||!n.hasOwnProperty("raw"))throw Error("invalid template strings array");return qe!==void 0?qe.createHTML(e):e}var Ze=(n,e)=>{let t=n.length-1,s=[],i,r=e===2?"<svg>":e===3?"<math>":"",o=j;for(let u=0;u<t;u++){let c=n[u],l,d,h=-1,m=0;for(;m<c.length&&(o.lastIndex=m,d=o.exec(c),d!==null);)m=o.lastIndex,o===j?d[1]==="!--"?o=De:d[1]!==void 0?o=Le:d[2]!==void 0?(Ie.test(d[2])&&(i=RegExp("</"+d[2],"g")),o=T):d[3]!==void 0&&(o=T):o===T?d[0]===">"?(o=i??j,h=-1):d[1]===void 0?h=-2:(h=o.lastIndex-d[2].length,l=d[1],o=d[3]===void 0?T:d[3]==='"'?Be:Oe):o===Be||o===Oe?o=T:o===De||o===Le?o=j:(o=T,i=void 0);let b=o===T&&n[u+1].startsWith("/>")?" ":"";r+=o===j?c+mt:h>=0?(s.push(l),c.slice(0,h)+ve+c.slice(h)+A+b):c+A+(h===-2?u:b)}return[Fe(n,r+(n[t]||"<?>")+(e===2?"</svg>":e===3?"</math>":"")),s]},F=class n{constructor({strings:e,_$litType$:t},s){let i;this.parts=[];let r=0,o=0,u=e.length-1,c=this.parts,[l,d]=Ze(e,t);if(this.el=n.createElement(l,s),P.currentNode=this.el.content,t===2||t===3){let h=this.el.content.firstChild;h.replaceWith(...h.childNodes)}for(;(i=P.nextNode())!==null&&c.length<u;){if(i.nodeType===1){if(i.hasAttributes())for(let h of i.getAttributeNames())if(h.endsWith(ve)){let m=d[o++],b=i.getAttribute(h).split(A),f=/([.?@])?(.*)/.exec(m);c.push({type:1,index:r,name:f[2],strings:b,ctor:f[1]==="."?X:f[1]==="?"?ee:f[1]==="@"?te:U}),i.removeAttribute(h)}else h.startsWith(A)&&(c.push({type:6,index:r}),i.removeAttribute(h));if(Ie.test(i.tagName)){let h=i.textContent.split(A),m=h.length-1;if(m>0){i.textContent=Q?Q.emptyScript:"";for(let b=0;b<m;b++)i.append(h[b],I()),P.nextNode(),c.push({type:2,index:++r});i.append(h[m],I())}}}else if(i.nodeType===8)if(i.data===$e)c.push({type:2,index:r});else{let h=-1;for(;(h=i.data.indexOf(A,h+1))!==-1;)c.push({type:7,index:r}),h+=A.length-1}r++}}static createElement(e,t){let s=R.createElement("template");return s.innerHTML=e,s}};function z(n,e,t=n,s){if(e===H)return e;let i=s!==void 0?t._$Co?.[s]:t._$Cl,r=V(e)?void 0:e._$litDirective$;return i?.constructor!==r&&(i?._$AO?.(!1),r===void 0?i=void 0:(i=new r(n),i._$AT(n,t,s)),s!==void 0?(t._$Co??=[])[s]=i:t._$Cl=i),i!==void 0&&(e=z(n,i._$AS(n,e.values),i,s)),e}var Y=class{constructor(e,t){this._$AV=[],this._$AN=void 0,this._$AD=e,this._$AM=t}get parentNode(){return this._$AM.parentNode}get _$AU(){return this._$AM._$AU}u(e){let{el:{content:t},parts:s}=this._$AD,i=(e?.creationScope??R).importNode(t,!0);P.currentNode=i;let r=P.nextNode(),o=0,u=0,c=s[0];for(;c!==void 0;){if(o===c.index){let l;c.type===2?l=new D(r,r.nextSibling,this,e):c.type===1?l=new c.ctor(r,c.name,c.strings,this,e):c.type===6&&(l=new se(r,this,e)),this._$AV.push(l),c=s[++u]}o!==c?.index&&(r=P.nextNode(),o++)}return P.currentNode=R,i}p(e){let t=0;for(let s of this._$AV)s!==void 0&&(s.strings!==void 0?(s._$AI(e,s,t),t+=s.strings.length-2):s._$AI(e[t])),t++}},D=class n{get _$AU(){return this._$AM?._$AU??this._$Cv}constructor(e,t,s,i){this.type=2,this._$AH=p,this._$AN=void 0,this._$AA=e,this._$AB=t,this._$AM=s,this.options=i,this._$Cv=i?.isConnected??!0}get parentNode(){let e=this._$AA.parentNode,t=this._$AM;return t!==void 0&&e?.nodeType===11&&(e=t.parentNode),e}get startNode(){return this._$AA}get endNode(){return this._$AB}_$AI(e,t=this){e=z(this,e,t),V(e)?e===p||e==null||e===""?(this._$AH!==p&&this._$AR(),this._$AH=p):e!==this._$AH&&e!==H&&this._(e):e._$litType$!==void 0?this.$(e):e.nodeType!==void 0?this.T(e):je(e)?this.k(e):this._(e)}O(e){return this._$AA.parentNode.insertBefore(e,this._$AB)}T(e){this._$AH!==e&&(this._$AR(),this._$AH=this.O(e))}_(e){this._$AH!==p&&V(this._$AH)?this._$AA.nextSibling.data=e:this.T(R.createTextNode(e)),this._$AH=e}$(e){let{values:t,_$litType$:s}=e,i=typeof s=="number"?this._$AC(e):(s.el===void 0&&(s.el=F.createElement(Fe(s.h,s.h[0]),this.options)),s);if(this._$AH?._$AD===i)this._$AH.p(t);else{let r=new Y(i,this),o=r.u(this.options);r.p(t),this.T(o),this._$AH=r}}_$AC(e){let t=Ne.get(e.strings);return t===void 0&&Ne.set(e.strings,t=new F(e)),t}k(e){xe(this._$AH)||(this._$AH=[],this._$AR());let t=this._$AH,s,i=0;for(let r of e)i===t.length?t.push(s=new n(this.O(I()),this.O(I()),this,this.options)):s=t[i],s._$AI(r),i++;i<t.length&&(this._$AR(s&&s._$AB.nextSibling,i),t.length=i)}_$AR(e=this._$AA.nextSibling,t){for(this._$AP?.(!1,!0,t);e!==this._$AB;){let s=Ue(e).nextSibling;Ue(e).remove(),e=s}}setConnected(e){this._$AM===void 0&&(this._$Cv=e,this._$AP?.(e))}},U=class{get tagName(){return this.element.tagName}get _$AU(){return this._$AM._$AU}constructor(e,t,s,i,r){this.type=1,this._$AH=p,this._$AN=void 0,this.element=e,this.name=t,this._$AM=i,this.options=r,s.length>2||s[0]!==""||s[1]!==""?(this._$AH=Array(s.length-1).fill(new String),this.strings=s):this._$AH=p}_$AI(e,t=this,s,i){let r=this.strings,o=!1;if(r===void 0)e=z(this,e,t,0),o=!V(e)||e!==this._$AH&&e!==H,o&&(this._$AH=e);else{let u=e,c,l;for(e=r[0],c=0;c<r.length-1;c++)l=z(this,u[s+c],t,c),l===H&&(l=this._$AH[c]),o||=!V(l)||l!==this._$AH[c],l===p?e=p:e!==p&&(e+=(l??"")+r[c+1]),this._$AH[c]=l}o&&!i&&this.j(e)}j(e){e===p?this.element.removeAttribute(this.name):this.element.setAttribute(this.name,e??"")}},X=class extends U{constructor(){super(...arguments),this.type=3}j(e){this.element[this.name]=e===p?void 0:e}},ee=class extends U{constructor(){super(...arguments),this.type=4}j(e){this.element.toggleAttribute(this.name,!!e&&e!==p)}},te=class extends U{constructor(e,t,s,i,r){super(e,t,s,i,r),this.type=5}_$AI(e,t=this){if((e=z(this,e,t,0)??p)===H)return;let s=this._$AH,i=e===p&&s!==p||e.capture!==s.capture||e.once!==s.once||e.passive!==s.passive,r=e!==p&&(s===p||i);i&&this.element.removeEventListener(this.name,this,s),r&&this.element.addEventListener(this.name,this,e),this._$AH=e}handleEvent(e){typeof this._$AH=="function"?this._$AH.call(this.options?.host??this.element,e):this._$AH.handleEvent(e)}},se=class{constructor(e,t,s){this.element=e,this.type=6,this._$AN=void 0,this._$AM=t,this.options=s}get _$AU(){return this._$AM._$AU}_$AI(e){z(this,e)}},We={M:ve,P:A,A:$e,C:1,L:Ze,R:Y,D:je,V:z,I:D,H:U,N:ee,U:te,B:X,F:se},gt=be.litHtmlPolyfillSupport;gt?.(F,D),(be.litHtmlVersions??=[]).push("3.3.3");var Je=(n,e,t)=>{let s=t?.renderBefore??e,i=s._$litPart$;if(i===void 0){let r=t?.renderBefore??null;s._$litPart$=i=new D(e.insertBefore(I(),r),r,void 0,t??{})}return i._$AI(n),i};var we=globalThis,k=class extends w{constructor(){super(...arguments),this.renderOptions={host:this},this._$Do=void 0}createRenderRoot(){let e=super.createRenderRoot();return this.renderOptions.renderBefore??=e.firstChild,e}update(e){let t=this.render();this.hasUpdated||(this.renderOptions.isConnected=this.isConnected),super.update(e),this._$Do=Je(t,this.renderRoot,this.renderOptions)}connectedCallback(){super.connectedCallback(),this._$Do?.setConnected(!0)}disconnectedCallback(){super.disconnectedCallback(),this._$Do?.setConnected(!1)}render(){return H}};k._$litElement$=!0,k.finalized=!0,we.litElementHydrateSupport?.({LitElement:k});var ft=we.litElementPolyfillSupport;ft?.({LitElement:k});(we.litElementVersions??=[]).push("4.2.2");var Ke=["Jour","Semaine","Mois","Ann\xE9e"];var Ae=(n,e=0)=>new Intl.NumberFormat("fr-FR",{minimumFractionDigits:e,maximumFractionDigits:n}),bt=Ae(2,2),vt=Ae(3),$t=Ae(2),E=n=>n==null?"\u2014":bt.format(n/1e6)+" \u20AC",v=n=>n==null?"\u2014":vt.format(n/1e6)+" kWh",ie=n=>$t.format(n),ne=n=>n==="local"?"Home Assistant":"Enedis",C=n=>{let e=Math.floor(n%3600/60);return Math.floor(n/3600)+" h"+(e?" "+String(e).padStart(2,"0"):"")},xt=new Intl.DateTimeFormat("fr-FR",{timeZone:"Europe/Paris",hour:"2-digit",minute:"2-digit"}),x=n=>xt.format(n*1e3),$=(n,e={day:"numeric",month:"long",year:"numeric"})=>new Date(n+"T12:00Z").toLocaleDateString("fr-FR",{timeZone:"UTC",...e}),yt=n=>n.toISOString().slice(0,10);function L(n,e,t="Jour"){let s=new Date(n+"T12:00Z");return t==="Ann\xE9e"?s.setUTCFullYear(s.getUTCFullYear()+e,0,1):t==="Mois"?s.setUTCMonth(s.getUTCMonth()+e,1):s.setUTCDate(s.getUTCDate()+e*(t==="Jour"?1:7)),yt(s)}function Qe(n,e,t,s){let i=n;e==="Ann\xE9e"&&(i=n.slice(0,4)+"-01-01"),e==="Mois"&&(i=n.slice(0,7)+"-01"),e==="Semaine"&&(i=L(n,-((new Date(n+"T12:00Z").getUTCDay()+6)%7)));let r=L(L(i,1,e),-1);return{first:i<s?s:i,last:r>t?t:r}}function Ye(n,e,t){return t==="Ann\xE9e"?n.slice(0,4):t==="Mois"?$(n,{month:"long",year:"numeric"}):t==="Semaine"?$(n,{day:"numeric",month:"short"})+" \u2013 "+$(e,{day:"numeric",month:"short",year:"numeric"}):$(n)}function Ge(n,e,t){return{label:n,long:e,seconds:0,duration:0,offpeak:0,offpeakCost:0,kwh:null,cost:null,sub:null,unpriced:0,day:t,sources:new Set}}function Xe(n,e){let t=[];if(e==="Jour"&&n.detail){let{graph:s,gaps:i}=n.detail,r=Math.min(s[0]?.[0]??1/0,i[0]?.[0]??1/0),o=n.totals.duration,u=s.length&&s.every(([c,l])=>l-c<=1800&&Math.floor((c-r)/1800)===Math.floor((l-1-r)/1800))?1800:3600;for(let c=0;c<o;c+=u){let l=r+c,d=l+u,h=Ge(x(l),x(l)+" \u2013 "+x(d));if(h.duration=u,!n.totals.unknown){let m=b=>Math.round(b*n.totals.subscription/o);h.sub=m(c+u)-m(c)}t.push(h)}for(let[c,l,d,h,m,b]of s){let f=t[Math.floor((c-r)/u)];f.kwh=(f.kwh??0)+d,f.sources.add(ne(h)),m==="hc"&&(f.offpeak+=d,f.offpeakCost+=b??0),f.seconds+=l-c,b!=null?f.cost=(f.cost??0)+b:f.unpriced+=l-c}}else for(let[s,i,r,o,u,c,l]of n.days){let d=e==="Ann\xE9e",h=$(s,d?{month:"long",year:"numeric"}:void 0);(!d||t.at(-1)?.long!==h)&&t.push(Ge($(s,d?{month:"short"}:e==="Semaine"?{weekday:"short"}:{day:"numeric"}),h,s));let m=t.at(-1);m.seconds+=u,m.duration+=c,m.unpriced+=l,i!=null&&(m.kwh=(m.kwh??0)+i),r!=null&&(m.cost=(m.cost??0)+r),o!=null&&(m.sub=(m.sub??0)+o)}return t}var et=n=>(...e)=>({_$litDirective$:n,values:e}),re=class{constructor(e){}get _$AU(){return this._$AM._$AU}_$AT(e,t,s){this._$Ct=e,this._$AM=t,this._$Ci=s}_$AS(e,t){return this.update(e,t)}update(e,t){return this.render(...t)}};var{I:Jt}=We;var wt={},tt=(n,e=wt)=>n._$AH=e;var st=et(class extends re{constructor(){super(...arguments),this.key=p}render(n,e){return this.key=n,e}update(n,[e,t]){return e!==this.key&&(tt(n),this.key=e),t}});var Z=class{constructor(e,t,s){this.catalog=e;this.current=t;this.update=s;this.confirmed=!1;this.switching=!1;this.energy=t?.energy??e.suggested,this.power=t?.power??"";let i=e.prices,r=!!i.base&&!i.hp&&!i.hc;this.rates=t?structuredClone(t.contracts):[{mode:r?"base":"hphc",hp:(r?i.base:i.hp)?.value??"",hc:i.hc?.value??"",monthly:i.monthly?.value??"",effective:"",confirmed:!1,slots:r?[]:[["",""]]}],this.index=this.rates.length-1}get changedMeter(){return!!this.current&&this.catalog.energy.find(e=>e.id===this.energy)?.identity!==this.current.site}get payload(){return{energy:this.energy,power:this.power,confirmed:this.confirmed,switch_confirmed:this.switching,contracts:this.rates.map(e=>({...e,confirmed:this.confirmed,slots:e.mode==="base"?[]:e.slots}))}}refresh(){this.confirmed=!1,this.update()}render(e,t,s,i){let r=this.catalog,o=this.rates[this.index],u=(l,d)=>a`<label>${d}
      <input name=${l} required inputmode="decimal" autocomplete="off" placeholder="0,00"
       pattern="[0-9]+([.,][0-9]{1,6})?" .value=${o[l]??""}
       @input=${h=>{o[l]=h.target.value,this.refresh()}}></label>`,c=l=>a`<select name=${l} ?required=${l==="energy"}
      @change=${d=>{this[l]=d.target.value,this.switching=!1,this.refresh()}}>
      <option value="" .selected=${!this[l]}>${l==="energy"?"Choisir un index cumul\xE9":"Sans puissance en direct"}</option>
      ${r[l].map(d=>a`<option value=${d.id} .selected=${d.id===this[l]}>${d.name} · ${d.unit}${d.grid?" \xB7 \xC9nergie":""}</option>`)}
      ${this[l]&&!r[l].some(d=>d.id===this[l])?a`<option selected disabled>Source indisponible</option>`:p}
    </select>`;return a`<form class="setup flow" @submit=${l=>{l.preventDefault(),t()}}>
      <div><h1>${this.current?"Param\xE8tres":"Bienvenue dans Eleconomy"}</h1>
        <p>${this.current?"Les tarifs s\u2019appliquent \xE0 partir de leur date d\u2019effet.":"Confirmez votre compteur et votre contrat pour ouvrir le tableau de bord."}</p></div>
      <section class="panel fields">
        <h2><span class="step">1</span> Compteur du foyer</h2>
        <div class="columns"><label>Énergie cumulée · obligatoire${c("energy")}</label>
          <label>Puissance en direct · facultative${c("power")}</label></div>
        ${r.energy.length?p:a`<p class="warn">Aucun index compatible. Vérifiez le capteur d’énergie cumulée en kWh ou Wh dans Home Assistant.</p>`}
        <small>${this.energy?this.energy+" \xB7 ":""}La puissance peut provenir d’un autre compteur.</small>
        ${this.changedMeter?a`<label class="check"><input type="checkbox" required .checked=${this.switching}
          @change=${l=>{this.switching=l.target.checked,this.refresh()}}>
          Utiliser un historique séparé pour ce compteur. Les relevés précédents restent associés à leur compteur.</label>`:p}
        <details><summary>${r.devices.filter(l=>l.id!==this.energy).length} appareils repris depuis Énergie</summary>
          <p class="quiet">Leurs kWh font partie de la consommation du foyer.</p>
          <ul class="list">${r.devices.filter(l=>l.id!==this.energy).map(l=>a`<li>${l.name}</li>`)}</ul>
        </details>
      </section>
      <section class="panel fields">
        <div class="between"><h2><span class="step">2</span> Contrat d’électricité</h2>
          <div class="tabs">${["hphc","base"].map(l=>a`<button type="button" aria-pressed=${l===o.mode}
            @click=${()=>{o.mode=l,this.current||(o.hp=(l==="base"?r.prices.base:r.prices.hp)?.value??""),this.refresh()}}>
            ${l==="base"?"Base":"HP / HC"}</button>`)}</div>
        </div>
        ${this.current?a`<div class="between"><div class="cluster">
          ${this.rates.map((l,d)=>a`<button type="button" class=${d===this.index?"primary":""}
            @click=${()=>{this.index=d,this.refresh()}}>${l.effective&&l.effective.length===10?$(l.effective):"Nouveau tarif"}</button>`)}</div>
          <button type="button" class="link" @click=${()=>{this.rates.push({...structuredClone(o),effective:""}),this.index=this.rates.length-1,this.refresh()}}>+ Nouveau tarif</button>
        </div>`:p}
        ${!this.current&&Object.keys(r.prices).length?a`<details><summary>Valeurs proposées par Home Assistant, à vérifier</summary>
          <ul class="list">${Object.values(r.prices).map(l=>a`<li>${l.id} <b>${l.value} ${l.unit||"\xB7 unit\xE9 non indiqu\xE9e"}</b></li>`)}</ul>
          </details>`:p}
        ${st(this.index,a`<div class="columns">
          ${u("hp",o.mode==="base"?"Prix TTC \xB7 \u20AC/kWh":"Heures pleines TTC \xB7 \u20AC/kWh")}
          ${o.mode==="hphc"?u("hc","Heures creuses TTC \xB7 \u20AC/kWh"):p}
          ${u("monthly","Abonnement TTC \xB7 \u20AC/mois")}
          <label>Date d’effet<input type="date" name="effective" min="2000-01-01" max="2099-12-31" required
            .value=${o.effective} @input=${l=>{o.effective=l.target.value,this.refresh()}}></label>
        </div>`)}
        ${!this.current&&r.prices.monthly&&!r.prices.monthly.unit?a`<small class="warn">L’abonnement proposé n’a pas d’unité. Vérifiez le montant mensuel TTC.</small>`:p}
        ${o.mode==="hphc"?a`<div class="divider"></div>
          <div class="between"><h3>Plages d’heures creuses</h3>
            <button type="button" class="link" ?disabled=${o.slots.length>=8}
             @click=${()=>{o.slots.push(["",""]),this.refresh()}}>+ Ajouter une plage</button></div>
          ${o.slots.map((l,d)=>a`<div class="slot">
            <input type="time" aria-label="Début HC ${d+1}" required .value=${l[0]}
              @input=${h=>{l[0]=h.target.value,this.refresh()}}>
            <span>à</span><input type="time" aria-label="Fin HC ${d+1}" required .value=${l[1]}
              @input=${h=>{l[1]=h.target.value,this.refresh()}}>
            <button type="button" aria-label="Retirer la plage ${d+1}" @click=${()=>{o.slots.splice(d,1),this.refresh()}}>×</button></div>`)}
          ${o.slots.length?a`<small>Indiquez toutes les plages de votre contrat. Une plage peut traverser minuit.</small>`:a`<small class="warn">Sans horaires, seuls les kWh et l’abonnement seront connus pour ce tarif.</small>`}
        `:p}
        ${this.rates.length>1?a`<button type="button" class="link" @click=${()=>{this.rates.splice(this.index,1),this.index=this.rates.length-1,this.refresh()}}>Retirer ce tarif du formulaire</button>`:p}
        <label class="check"><input type="checkbox" name="confirm" required .checked=${this.confirmed}
          @change=${l=>{this.confirmed=l.target.checked,this.update()}}>
          Je confirme le compteur, les montants TTC, les dates et les horaires renseignés.</label>
      </section>
      ${i?a`<p role="alert" class="error">${i}</p>`:p}
      <div class="between">${this.current?a`<button type="button" @click=${s}>Annuler</button>`:a`<small>Vous pourrez autoriser Enedis depuis le tableau de bord.</small>`}
        <button class="primary" type="submit" ?disabled=${e||!this.energy}>${e?"Enregistrement\u2026":this.current?"Enregistrer":"Ouvrir le tableau de bord"}</button>
      </div>
    </form>`}};function it(n,e,t,s,i,r,o,u){let c=Xe(n,e),l=g=>t?(g.cost??0)+(g.sub??0):g.kwh??0,d=Math.max(...c.map(l),1e3),h=10**Math.floor(Math.log10(d/1e6)),m=Math.ceil(d/1e6/h*2)*h/2*1e6,b=Math.max(1,Math.ceil(c.length/(u<530?5:u<850?8:13))),f=s>=0&&s<c.length?s:c.reduce((g,M,_)=>M.seconds?_:g,-1),y=c[f],Se=g=>t?E(g.cost==null&&g.sub==null?null:l(g)):v(g.kwh),ce=g=>[g.seconds===0?"Sans relev\xE9s":g.seconds<g.duration?"Partiel":"",g.unpriced?"Co\xFBt incomplet":"",...g.sources].filter(Boolean).join(" \xB7 ");return a`<section class="panel chart" aria-label="Graphique">
    <div class="between"><h2>${t?"D\xE9penses":"Consommation"} par ${e==="Jour"?c.length>25?"demi-heure":"heure":e==="Ann\xE9e"?"mois":"jour"}</h2>
      <div class="tabs"><button aria-pressed=${t} @click=${()=>r(!0)}>€</button>
        <button aria-pressed=${!t} @click=${()=>r(!1)}>kWh</button></div></div>
    <div class="plot">
      <div class="axis">${[4,3,2,1,0].map(g=>a`<span>${ie(m*g/4/1e6)}</span>`)}</div>
      <div class="bars">${c.map((g,M)=>{let _=t?g.sub??0:0,pe=t?g.offpeakCost:g.offpeak,de=l(g)-_-pe;return a`<button class=${M===f?"selected":""}
          aria-label="${g.long} · ${Se(g)} · ${ce(g)}"
          @focus=${()=>i(M)} @pointerenter=${()=>i(M)} @click=${()=>i(M)}>
          ${pe>0?a`<span class="hc ${de||_?"":"top"}" style="height:${pe/m*100}%"></span>`:p}
          ${de>0?a`<span class=${_?"":"top"} style="height:${de/m*100}%"></span>`:p}
          ${_>0?a`<span class="sub top" style="height:${_/m*100}%"></span>`:p}
          ${!g.seconds&&!_?a`<span class="hole"></span>`:p}
          ${M%b===0?a`<em>${g.label}</em>`:p}
        </button>`})}</div>
    </div>
    <div class="legend">${c.some(g=>g.offpeak)?a`<span><i></i>${n.totals.unpriced?"Autres cr\xE9neaux":"Heures pleines"}</span><span><i class="hc"></i>Heures creuses</span>`:a`<span><i></i>${t?"\xC9nergie":"Consommation"}</span>`}
      ${t?a`<span><i class="sub"></i>Abonnement</span>`:p}
      ${c.some(g=>!g.seconds&&!t)?a`<span><i class="void"></i>Sans relevés</span>`:p}
    </div>
    <p class="barinfo">${y?a`<b>${y.long} · ${Se(y)}</b>
      ${t&&y.sub!=null?a` · dont ${E(y.sub)} d’abonnement`:p}
      ${ce(y)?" \xB7 "+ce(y):""}
      ${y.day?a` · <button class="link" @click=${()=>o(y.day)}>Voir ${e==="Ann\xE9e"?"le mois":"le jour"}</button>`:p}`:"Aucun relev\xE9 sur cette p\xE9riode"}</p>
  </section>`}var nt=ue`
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
.chart{margin-bottom:18px}.legend{display:flex;align-items:center;justify-content:center;gap:15px;color:var(--muted);font-size:13px;flex-wrap:wrap}.legend i{display:inline-block;width:10px;height:10px;border-radius:3px;background:var(--blue);margin-right:5px}.legend .sub{background:var(--fee)}.legend .void{border:1px dashed var(--muted);background:none}
.plot{margin:26px 0 11px;display:grid;grid-template-columns:auto minmax(0,1fr);gap:12px;height:216px;font-size:12px;color:var(--muted);padding-bottom:29px}
.axis{display:flex;flex-direction:column;justify-content:space-between;text-align:right;line-height:1}
.bars{display:flex;gap:clamp(2px,.4cqi,7px);min-width:0;align-items:stretch;position:relative;background:repeating-linear-gradient(to top,var(--line) 0 1px,transparent 1px 25%);border-top:1px solid var(--line)}
.bars button{position:relative;flex:1;margin:0;padding:0;border:0;border-radius:4px;display:flex;flex-direction:column-reverse;justify-content:flex-start;align-items:center;gap:0;background:none;color:var(--muted);font-size:12px}
.bars button:hover,.bars button.selected{background:color-mix(in srgb,var(--accent) 11%,transparent)}
.bars span{width:100%;max-width:66px;background:var(--blue);display:block}.bars .hc,.legend .hc{background:#17b7a4}.bars .sub{background:var(--fee)}.bars .top{border-radius:4px 4px 0 0}.bars .hole{height:4px;border:1px dashed var(--muted);background:none;border-radius:2px}
.bars em{position:absolute;top:calc(100% + 8px);font-style:normal;white-space:nowrap}.bars button:first-child em{left:0}.bars button:last-child em{right:0}
.barinfo{color:var(--muted);font-size:13px;min-height:23px;text-align:center;margin-top:12px}.barinfo b{color:var(--text)}
.device{display:grid;grid-template-columns:minmax(0,1fr) minmax(80px,1.3fr) minmax(100px,.6fr);align-items:center;gap:14px;padding:10px 0}.device>span:last-child{text-align:right;font-weight:600}.device>span:first-child{overflow-wrap:anywhere}
.track{background:var(--line);height:8px;border-radius:8px;overflow:hidden}.track i{display:block;height:100%;background:var(--accent);border-radius:8px}
.deviceList{margin-top:12px}.connect{max-width:670px;margin:18px auto}.connect a{color:var(--accent)}progress{width:100%;accent-color:var(--accent);height:12px}.spin{margin:16vh auto;text-align:center}
@container(max-width:790px){.period{gap:12px}.period>.cluster{width:100%;justify-content:space-between}.panel{padding:17px}.metric{padding:17px 19px}.chart .between{gap:7px}.brand{width:143px}.tabs button{padding-inline:11px}}
@container(max-width:590px){main{padding:0 12px 30px}.columns{grid-template-columns:1fr}.metrics{gap:9px}.metric{padding:14px 12px}.metric h2{font-size:13px;gap:4px}.metric h2 svg{width:16px;height:16px}.metric p{font-size:12px}.amount{font-size:clamp(21px,5.6cqi,31px);letter-spacing:-.7px}
header{padding:15px 0;gap:9px}.brand{width:123px}.hideSmall{display:none}.live{font-size:12px;gap:5px}.tag{font-size:11px}.tabs.periods{display:grid;width:100%;grid-template-columns:repeat(4,1fr)}.periods button{padding-inline:5px}
.calendar{min-width:0;flex:1;font-size:13px}.period .cluster{gap:4px}.period button.square{padding:7px}.chart h2{font-size:15px}.chart{padding-inline:12px}.plot{height:190px;gap:7px}.bars button,.axis{font-size:10px}.device{grid-template-columns:minmax(0,1fr) auto;gap:5px}.device .track{grid-row:2;grid-column:1/-1}.flow{gap:13px}.setup{margin-top:6px}.setup .primary{width:100%}.fields input,.fields select{font-size:16px}.panel{border-radius:14px}.metric .unit{font-size:.77em}.barinfo{min-height:42px}}
@container(max-width:355px){.metrics{grid-template-columns:1fr}.metric h2{font-size:15px}.amount{font-size:27px}.tabs button{padding-inline:5px}.periods button{font-size:12px}.chart h2{font-size:14px}}
`;var At={settings:"M4 6h7m4 0h5M4 12h1m4 0h11M4 18h10m4 0h2M11 4v4m-6 2v4m9 2v4",left:"M15 5l-7 7 7 7",right:"M9 5l7 7-7 7",menu:"M3 5h18M3 12h18M3 19h18",wallet:"M20 6H5a2 2 0 0 1 0-4h13v4M3 4v15a2 2 0 0 0 2 2h15V6m0 5h-5v5h5m-3-2.5h.2",energy:"M7 2h11l-5 8h6L9 22l1-9H5Z",calendar:"M4 5h16v16H4Zm4-3v6m8-6v6M4 11h16m-11 5h6",devices:"M4 3h16v18H4Zm0 5h16M8 5.5h.1M16 14a4 4 0 1 1-8 0 4 4 0 0 1 8 0Z"},S=n=>Ve`<svg viewBox="0 0 24 24" fill="none" stroke="currentColor"
  stroke-width="1.85" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d=${At[n]} /></svg>`,_t={meter:"Choisissez des capteurs compatibles et disponibles.",contracts:"V\xE9rifiez les tarifs et les dates d\u2019effet. Une seule version par date est possible.",date:"Renseignez la date d\u2019effet de chaque tarif.",price:"V\xE9rifiez les prix et l\u2019abonnement TTC.",slots:"V\xE9rifiez les plages d\u2019heures creuses.",time:"Renseignez une heure de d\xE9but et de fin.",overlap:"Deux plages d\u2019heures creuses se chevauchent.",consent:"Confirmez votre autorisation.",disconnect:"D\xE9connectez Enedis avant de changer de compteur.",switch:"Confirmez le changement de compteur.",meter_mismatch:"Ce PRM ne correspond pas au compteur d\xE9j\xE0 associ\xE9.",admin:"Un compte administrateur Home Assistant est n\xE9cessaire.",invalid:"V\xE9rifiez les informations saisies.",range:"Cette p\xE9riode n\u2019est pas disponible."},rt={done:"Termin\xE9",reading:"Lecture en cours",running:"Import en cours",reauth:"Autorisation \xE0 renouveler",forbidden:"Acc\xE8s refus\xE9 \xB7 v\xE9rifiez votre autorisation",waiting:"En attente du prochain cr\xE9neau",error:"Lecture interrompue \xB7 reprise automatique",interrupted:"Lecture interrompue \xB7 reprise pr\xE9vue",invalid_payload:"R\xE9ponse non reconnue",limited:"Quota atteint",temporary:"Service indisponible",unexpected_status:"R\xE9ponse inattendue",off:"D\xE9connect\xE9"},kt={reset:"Rupture d\u2019index",gap:"Cr\xE9neaux de 5 min sans relev\xE9s",missing_statistics:"Statistiques absentes",unsupported_statistics:"Unit\xE9 ou statistique incompatible",invalid_statistics:"Statistiques invalides",index_jump:"\xC9cart entre index et somme",absent:"Aucun relev\xE9 re\xE7u",estimated:"Estimations \xE9cart\xE9es",unqualified:"Qualit\xE9 de mesure non pr\xE9cis\xE9e"},ae=class extends k{constructor(){super(...arguments);this.narrow=!1;this.error="";this.busy=!1;this.connecting=!1;this.remoteBack=!1;this.period="Jour";this.anchor="";this.euro=!0;this.selected=-1;this.details=!1;this.more=!1;this.timer=0;this.seq=0;this.size=900;this.observer=new ResizeObserver(([t])=>{this.size=t.contentRect.width,this.requestUpdate()});this.opening=!1;this.follow=!0}static{this.styles=nt}static{this.properties={narrow:{type:Boolean}}}set hass(t){let s=!this.hostApi,i=this.report?.config?.power,r=this.hostApi;this.hostApi=t,s&&this.isConnected&&this.load(),(s||r?.themes?.darkMode!==t.themes?.darkMode||i&&r?.states[i]!==t.states[i])&&this.requestUpdate()}get hass(){return this.hostApi}connectedCallback(){super.connectedCallback(),this.observer.observe(this),this.hostApi&&this.load()}disconnectedCallback(){super.disconnectedCallback(),this.seq++,window.clearTimeout(this.timer),this.observer.disconnect(),this.opening=!1}api(t,s={}){return this.hass.callApi("POST","eleconomy/panel",{action:t,...s})}fail(t){let s=t;this.error=_t[s?.body?.error??s?.error??""]??"Lecture impossible. V\xE9rifiez la connexion puis r\xE9essayez."}top(){this.scrollTop=0,this.requestUpdate()}async load(){if(this.draft||this.connecting||!this.isConnected)return;let t=++this.seq;this.opening=!0,window.clearTimeout(this.timer);try{let s=this.report,i=s&&this.anchor?Qe(this.anchor,this.period,s.today,s.earliest):{},r=await this.api("open",i);if(t!==this.seq)return;if(this.error="",this.report=r,!r.config)this.draft=new Z(r.catalog,null,()=>this.requestUpdate());else if((!this.anchor||this.follow&&s?.today!==r.today)&&(this.anchor=r.today,r.days.at(-1)?.[0]!==this.anchor)){this.load();return}}catch(s){t===this.seq&&this.fail(s)}finally{if(t===this.seq){this.opening=!1,this.requestUpdate();let s=["running","reading"].some(i=>i===this.report?.local.state||i===this.report?.remote.state);!this.draft&&!this.connecting&&this.isConnected&&(this.timer=window.setTimeout(()=>{this.load()},s?1800:3e4))}}}async change(t){if(!this.busy){this.busy=!0,this.error="",this.seq++,window.clearTimeout(this.timer),this.requestUpdate();try{await t()}catch(s){this.fail(s)}finally{this.busy=!1,this.requestUpdate()}}}home(){return this.connecting=!1,this.draft=void 0,this.error="",this.top(),this.load()}settings(){return this.change(async()=>{let t=await this.api("settings");this.report={...this.report,...t},this.draft=new Z(t.catalog,t.config,()=>this.requestUpdate()),this.top()})}save(){return this.change(async()=>{await this.api("save",{form:this.draft.payload}),this.details=!1,await this.home()})}remote(){this.seq++,window.clearTimeout(this.timer),this.remoteBack=!!this.draft,this.connecting=!0,this.error="",this.top()}authorize(t){t.preventDefault();let s=t.target,i=new FormData(s),r=this.report?.demo,o={meter:r?"00000000000000":i.get("meter"),token:r?"demo":i.get("token"),consent:i.get("consent")==="on"};return s.reset(),this.change(async()=>{await this.api("connect",o),await this.home()})}go(t,s=this.period){let i=this.report;this.anchor=t>i.today?i.today:t<i.earliest?i.earliest:t,this.period=s,this.selected=-1,this.details=!1,this.follow=this.anchor===i.today,this.load(),this.requestUpdate()}live(){let t=this.report?.config?.power;if(!t)return p;let s=this.hass.states[t],i=s?.attributes.unit_of_measurement,r=Number(s?.state)*(i==="kW"?1e3:1),o=Number.isFinite(r)&&["kW","W"].includes(i);return a`<span class="live" title="Puissance en direct">${o?a`<i></i> ${ie(r)} W`:"Direct indisponible"}</span>`}remoteForm(){let t=this.report.demo;return a`<form class="connect flow" @submit=${this.authorize}>
      <h1>Historique Enedis</h1>
      <section class="panel fields">
        ${t?a`<p>Simulation locale sur une courbe fictive. Aucune connexion externe et aucun identifiant à saisir.</p>`:a`<p>Depuis le portail MyElectricalData V2, autorisez l’accès Enedis à la courbe de consommation du compteur. Retrouvez le PRM et le secret dans les paramètres API.</p>
         <a href="https://www.v2.myelectricaldata.fr/" target="_blank" rel="noopener noreferrer" referrerpolicy="no-referrer">Autoriser sur MyElectricalData ↗</a>
         <label>PRM du compteur · 14 chiffres<input type="password" name="meter" autocomplete="off" inputmode="numeric" pattern="[0-9]{14}" maxlength="14" required></label>
         <label>Secret client personnel<input type="password" name="token" autocomplete="new-password" maxlength="4096" required></label>
         <small>Stockage privé dans Home Assistant. Utilisez une connexion sécurisée. Ne partagez jamais ces identifiants.</small>`}
        <p class="quiet">Import en arrière-plan sur 365 jours, par lots de 7 jours au maximum. Une lecture toutes les 12 h pendant la reprise, selon les disponibilités de la passerelle.</p>
        <label class="check"><input type="checkbox" name="consent" required>
          ${t?"J\u2019autorise la simulation sur le compteur fictif.":"J\u2019autorise la lecture Enedis via cette passerelle et confirme que le PRM correspond au compteur du foyer."}</label>
      </section>
      ${this.error?a`<p class="error" role="alert">${this.error}</p>`:p}
      <div class="between"><button type="button" @click=${()=>{this.remoteBack?(this.connecting=!1,this.error="",this.top()):this.home()}}>Retour</button>
       <button class="primary" ?disabled=${this.busy}>${t?"Simuler l\u2019import":"Connecter Enedis"}</button></div>
    </form>`}job(t,s){if(!s.total)return p;let i=s.next?new Date(s.next*1e3).toLocaleString("fr-FR",{timeZone:"Europe/Paris",dateStyle:"short",timeStyle:"short"}):"";return a`<div class="fields">
      <div class="between"><b>${t} · ${rt[s.state??""]??"En attente"}</b><span>${s.done} / ${s.total} jours traités</span></div>
      <progress aria-label=${t} value=${s.done} max=${s.total}></progress>
      <small>${s.covered} complets · ${s.partial} partiels · ${s.empty} sans relevés · ${v(s.energy)} lus à la source</small>
      ${i&&s.enabled&&!["reauth","forbidden"].includes(s.state??"")?a`<small>Prochaine lecture possible le ${i}</small>`:p}
    </div>`}imports(t){return a`<section class="panel fields">
      <h2>Historique</h2>${this.job("Home Assistant",t.local)}
      <div><button ?disabled=${this.busy||t.local.state==="running"} @click=${()=>this.change(async()=>{await this.api("restart"),await this.home()})}>Relire l’historique local</button></div>
      <div class="divider"></div>
      ${t.remote.enabled?a`${this.job("Enedis",t.remote)}
        <div class="cluster"><button @click=${this.remote}>Renouveler l’autorisation</button>
          <button @click=${()=>this.change(async()=>{await this.api("disconnect"),await this.home()})}>Déconnecter Enedis</button></div>
        <small>La déconnexion retire les identifiants locaux et conserve les relevés. Révoquez aussi l’accès chez le fournisseur.</small>`:a`<div class="between"><b>Enedis · non connecté</b><button @click=${this.remote}>Autoriser Enedis</button></div>`}
      <small>Les quantités lues par source peuvent se recouper. Le total du foyer ne compte chaque créneau qu’une fois.</small>
    </section>`}provenance(t){let s=t.totals,i=this.period==="Jour"?t.detail:null;return a`<section class="panel details">
      <div class="between"><h2>Détail des relevés</h2><button class="plain" @click=${()=>{this.details=!1,this.requestUpdate()}}>Fermer ×</button></div>
      <div class="columns"><div>
        <div class="line"><b>Couverture</b><span>${C(s.seconds)} sur ${C(s.duration)}</span></div>
        ${i?.graph.length?a`<div class="line"><span>Dernier relevé</span><b>${x(i.graph.at(-1)[1])==="00:00"?"24:00":x(i.graph.at(-1)[1])}</b></div>`:p}
        <div class="line"><span>Home Assistant</span><b>${v(i&&!i.graph.some(r=>r[3]==="local")?null:s.local)}</b></div>
        <div class="line"><span>Enedis</span><b>${v(i&&!i.graph.some(r=>r[3]==="enedis")?null:s.enedis)}</b></div>
      </div><div>
        <div class="line"><b>Énergie valorisée</b><span>${v(s.priced)} sur ${v(s.energy)}</span></div>
        ${["hp","hc","base"].map(r=>s[r]?a`<div class="line"><span>${r.toUpperCase()} · ${v(s[r])}</span><b>${E(s[r+"_cost"])}</b></div>`:p)}
        ${s.unpriced?a`<p class="warn">${v(s.energy-s.priced)} sans prix certain. Vérifiez la date d’effet, les horaires et les relevés à cheval sur deux tarifs.</p>`:p}
        ${s.unknown?a`<p class="warn">${s.unknown} jour(s) sans contrat applicable.</p>`:p}
      </div></div>
      ${i?a`<div>
        ${i.gaps.length?a`<h3>Sans relevés</h3>${t.days[0][0]===t.today?a`<small>La journée est en cours. Les heures à venir restent à couvrir.</small>`:p}<p>${i.gaps.map(([r,o])=>x(r)+" \u2013 "+(o===i.gaps.at(-1)?.[1]&&x(o)==="00:00"?"24:00":x(o))).join(" \xB7 ")}</p>`:p}
        ${Object.entries(i.issues).map(([r,o])=>Object.keys(o).length?a`<p class="quiet">${ne(r)} · ${Object.entries(o).map(([u,c])=>(kt[u]??u)+" \xD7 "+c).join(" \xB7 ")}</p>`:p)}
      </div>
      ${i.overlaps.length?a`<div><h3>Chevauchements</h3>
        <p class="quiet">La couverture la plus étendue prime, puis le pas le plus fin et enfin Home Assistant. Écart affiché dans le sens Home Assistant moins Enedis.</p>
        <ul class="list">${i.overlaps.map(([r,o,u])=>a`<li><span>${x(r)} · ${o.map(ne).join(" + ")} retenu</span>
          <b>${u==null?"Dur\xE9es diff\xE9rentes":u===0?"Concordance":v(u)}</b></li>`)}</ul></div>`:p}`:a`<div><p>${s.full} jours complets · ${s.partial} partiels · ${s.empty} sans relevés</p>
        <details><summary>Examiner les jours</summary><ul class="list">${t.days.map(([r,o,,,u,c])=>a`<li>
          <button class="link" @click=${()=>this.go(r,"Jour")}>${$(r)}</button>
          <span>${C(u)} / ${C(c)} · ${v(o)}</span></li>`)}</ul></details></div>`}
      <details><summary>Avancement des imports</summary><div class="flow">${this.job("Home Assistant",t.local)}
        ${t.remote.enabled?this.job("Enedis",t.remote):"Enedis non connect\xE9"}</div></details>
    </section>`}devices(t){let s=t.config.devices,i=s.slice().sort((o,u)=>t.devices[u.id][0]-t.devices[o.id][0]),r=t.totals.energy;return a`<section class="panel">
      <div class="between"><h2 class="row title">${S("devices")}Appareils</h2><span class="quiet">Déjà inclus dans le foyer</span></div>
      ${i.length?p:a`<p class="quiet">Aucun appareil suivi dans le tableau de bord Énergie.</p>`}
      <div class="deviceList">${i.slice(0,this.more?void 0:5).map(o=>{let[u,c]=t.devices[o.id],l=r?Math.min(100,u/r*100):0;return a`<div class="device"><span>${o.name}${o.parent?a`<small> · inclus dans ${s.find(d=>d.id===o.parent)?.name??o.parent}</small>`:p}
          ${c&&c<t.totals.duration?a`<small> · ${C(c)}</small>`:p}</span>
          <div class="track"><i style="width:${l}%"></i></div><span>${c?v(u):"\u2014"}</span></div>`})}
      </div>
      ${i.length>5?a`<button class="link" @click=${()=>{this.more=!this.more,this.requestUpdate()}}>${this.more?"R\xE9duire":"Voir les "+i.length+" appareils"}</button>`:p}
    </section>`}dashboard(t){let s=t.totals,i=t.days[0][0],r=t.days.at(-1)[0],o=this.period,u=s.seconds<s.duration,c=s.unpriced>0||s.unknown>0,l=s.seconds===s.unpriced&&s.known!=null,d=t.remote;return a`<section class="between period">
      <div class="tabs periods">${Ke.map(h=>a`<button aria-pressed=${o===h} @click=${()=>this.go(this.anchor,h)}>${h}</button>`)}</div>
      <div class="cluster">
        <button class="square" aria-label="Période précédente" ?disabled=${i<=t.earliest} @click=${()=>this.go(L(i,-1,o))}>${S("left")}</button>
        <label class="calendar">${Ye(i,r,o)}
          <input type="date" aria-label="Choisir la date" .value=${this.anchor} min=${t.earliest} max=${t.today}
            @change=${h=>{let m=h.target.value;m&&this.go(m)}}></label>
        <button class="square" aria-label="Période suivante" ?disabled=${r>=t.today} @click=${()=>this.go(L(i,1,o))}>${S("right")}</button>
        <button aria-label="Période actuelle" ?disabled=${r>=t.today} @click=${()=>this.go(t.today)}>${S("calendar")}<span class="hideSmall">Aujourd’hui</span></button>
      </div>
    </section>
    <div class="metrics" data-ready>
      <section class="panel metric"><h2>${S("wallet")}Dépenses</h2><strong class="amount">${E(s.known)}</strong>
        <p>${l?"Abonnement seul \xB7 \xE9nergie non chiffr\xE9e":a`Énergie ${E(s.seconds>s.unpriced?s.cost:null)} · Abonnement ${E(s.unknown===t.days.length?null:s.subscription)}`}</p></section>
      <section class="panel metric"><h2>${S("energy")}Consommation</h2><strong class="amount">${v(s.seconds?s.energy:null)}</strong>
        <p>${t.config.name}</p></section>
    </div>
    <div class="status">
      <div class="between"><div class="notice">
        <span class=${u||c?"warn":""}>${s.seconds?u?"Partiel":"Complet":"Sans relev\xE9s"} · ${C(s.seconds)} sur ${C(s.duration)}${c?" \xB7 Co\xFBt incomplet":""}</span>
        <button class="link" aria-expanded=${this.details} @click=${()=>{this.details=!this.details,this.requestUpdate()}}>${this.details?"Masquer le d\xE9tail":"Voir les relev\xE9s"}</button></div>
        <div class="notice">${t.local.state!=="done"?a`<span class="progressLabel">${t.local.state==="error"?"Import local interrompu":"Import local "+t.local.done+"/"+t.local.total}</span>`:p}
          ${d.enabled?a`<span class="progressLabel">Enedis ${["waiting","reading","done"].includes(d.state)?d.done+"/"+d.total:"\xB7 "+(rt[d.state]??"En attente")}</span>`:a`<button class="link" @click=${this.remote}>Autoriser Enedis</button>`}</div>
      </div>
      ${this.details?this.provenance(t):p}
    </div>
    ${it(t,o,this.euro,this.selected,h=>{h!==this.selected&&(this.selected=h,this.requestUpdate())},h=>{this.euro=h,this.requestUpdate()},h=>this.go(h,o==="Ann\xE9e"?"Mois":"Jour"),this.size)}
    ${this.devices(t)}`}render(){let t=this.hostApi?.themes?.darkMode??matchMedia("(prefers-color-scheme: dark)").matches,s=this.report;return a`<main class=${t?"dark":""}>
      <header><div class="row">
        ${this.narrow?a`<button class="square plain" aria-label="Home Assistant" @click=${()=>this.dispatchEvent(new CustomEvent("hass-toggle-menu",{bubbles:!0,composed:!0}))}>${S("menu")}</button>`:p}
        <img class="brand" alt="Eleconomy" src="/eleconomy-assets/eleconomy-${t?"dark":"light"}.svg">
        ${s?.demo?a`<span class="tag">Démo</span>`:p}
      </div>
      ${s?.config&&!this.draft&&!this.connecting?a`<div class="cluster">${this.live()}
        <button aria-label="Paramètres" @click=${this.settings}>${S("settings")}<span class="hideSmall">Paramètres</span></button>
      </div>`:p}</header>
      ${this.connecting?this.remoteForm():this.draft?a`
        ${this.draft.render(this.busy,()=>{this.save()},()=>{this.home()},this.error)}
        ${s?.config?a`<div class="setup">${this.imports(s)}</div>`:p}`:a`${this.error?a`<div role="alert" class="error between">${this.error}<button @click=${this.load}>Réessayer</button></div>`:p}
          ${s?.config&&s.days?this.dashboard(s):this.error?p:a`<p class="spin">Ouverture d’Eleconomy…</p>`}`}
    </main>`}};var Ee="M18 5.2A9.9 9.9 0 0 0 3.2 9.2H2a1.05 1.05 0 0 0 0 2.1h.65a9.9 9.9 0 0 0-.06 1.55H1.95a1.05 1.05 0 1 0 0 2.1h1.03a9.8 9.8 0 0 0 10.83 7.01l1.37-3.1a7.1 7.1 0 0 1-9.17-3.91h4.95a1.05 1.05 0 0 0 0-2.1h-5.4a7 7 0 0 1 .09-1.55h6.89a1.05 1.05 0 0 0 0-2.1H6.35a7.12 7.12 0 0 1 9.86-2.02Z",Ce="M21.05 2.1 12.6 13.95a.4.4 0 0 0 .32.64h4.1l-2.88 8.06c-.15.4.31.63.57.3l9.1-11.65a.4.4 0 0 0-.31-.65h-4.45l2.63-8.3c.14-.42-.36-.6-.63-.25Z",Et="M0 0h19v5H6v6h11v5H6v7h13v5H0Z M23 0h6v28h-6Z M50 20H36a5.6 5.6 0 0 0 9.6 2l3.6 3.3a11 11 0 1 1 1.1-6.5ZM36 16h9a4.5 4.5 0 0 0-9 0Z M72 12l-4 3.1a5.5 5.5 0 1 0 0 6.7l4 3.2a10.7 10.7 0 1 1 0-13Z",Ct="M94 18a10.7 10.7 0 1 1-21.4 0 10.7 10.7 0 0 1 21.4 0Zm-5.8 0a4.9 4.9 0 1 0-9.8 0 4.9 4.9 0 0 0 9.8 0Z M97 8h5.6v2.3a8 8 0 0 1 14 5.5V28h-6V17c0-5.4-7.6-5.4-7.6.1V28h-6Z M141 18a10.7 10.7 0 1 1-21.4 0 10.7 10.7 0 0 1 21.4 0Zm-5.8 0a4.9 4.9 0 1 0-9.8 0 4.9 4.9 0 0 0 9.8 0Z M144 8h5.7v2.4a7.5 7.5 0 0 1 12 .5c5.4-6.8 14.6-3.9 14.6 5.5V28h-6V17c0-5.1-6.9-5.1-6.9 0v11h-6V17c0-5.1-7.4-5.1-7.4 0v11h-6Z M178 8h6.6l5.2 12.6L195 8h6.2l-9.8 22.8c-2.4 5.6-6 7.9-12.4 6.9-38.4-6-64.4-5.8-105.4-4.1 38.8-5.8 76.2-5.5 104.1-1.6 4.6.7 7.1.1 8.5-3.4Z",q=(n,e,t)=>`<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 ${n} ${e}" role="img" aria-labelledby="title"><title id="title">Eleconomy</title>${t}</svg>
`,le=(n,e)=>`<path fill="${n}" d="${Ee}"/><path fill="${e}" d="${Ce}"/>`,W='<defs><linearGradient id="frame" x2="1" y2="1"><stop stop-color="#01434A"/><stop offset="1" stop-color="#061D24"/></linearGradient><linearGradient id="euro" x2="0" y2="1"><stop stop-color="#26DED1"/><stop offset=".65" stop-color="#14B8A6"/><stop offset="1" stop-color="#0B9C91"/></linearGradient><linearGradient id="bolt" x2="0" y2="1"><stop stop-color="#FFEC77"/><stop offset=".62" stop-color="#FACC15"/><stop offset="1" stop-color="#F3B605"/></linearGradient></defs>',O=le("url(#euro)","url(#bolt)"),_e=(n,e)=>q(64,64,`${W}<rect width="64" height="64" rx="16" fill="${n}"/><g transform="translate(9 9) scale(1.92)">${e}</g>`),ke=n=>`<g transform="translate(91 13) skewX(-11)" fill-rule="evenodd"><path fill="${n}" d="${Et}"/><path fill="url(#euro)" d="${Ct}"/></g>`,vs={"eleconomy.svg":q(308,80,`${W}<rect width="308" height="80" rx="14" fill="url(#frame)"/><g transform="translate(8 6) scale(2.8)">${O}</g><path stroke="#72949A" opacity=".65" d="M81 13v54"/>${ke("#fff")}<text x="89" y="66" fill="#B7C7CA" font-family="system-ui,sans-serif" font-size="12">Suivi \xB7 Analyse \xB7 Co\xFBt \xB7 \xC9conomies</text>`),"eleconomy-light.svg":q(293,48,`${W}<g transform="scale(2)">${O}</g><g transform="translate(-28 -10)">${ke("#132B33")}</g>`),"eleconomy-dark.svg":q(293,48,`${W}<g transform="scale(2)">${O}</g><g transform="translate(-28 -10)">${ke("#F5FAFC")}</g>`),"icon.svg":_e("url(#frame)",O),"icon-light.svg":_e("#F8FBFB",O),"icon-oled.svg":_e("#000",le("#fff","#fff")),"icon-transparent.svg":q(24,24,`${W}${O}`),"icon-mono.svg":q(24,24,le("currentColor","currentColor")),"icon-24.svg":q(24,24,le("#14B8A6","#FACC15"))};window.customIcons??={};window.customIcons.eleconomy??={getIcon:async n=>({path:n==="brand"?Ee+" "+Ce:"",viewBox:"0 0 24 24"}),getIconList:async()=>[{name:"brand",keywords:["electricity","euro"]}]};customElements.get("eleconomy-panel")||customElements.define("eleconomy-panel",ae);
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
