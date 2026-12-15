import {css} from "lit";
import {metricStyles} from "./metrics.ts";

export const design=css`
  :host{container:panel / inline-size;scroll-padding-bottom:84px}
  main{min-height:100%;max-width:none;padding:0 max(18px,calc((100% - 1520px)/2)) 36px;
    background:var(--primary-background-color,#f3f6fa);color:var(--primary-text-color,#102338);
    --positive:color-mix(in srgb,#10b981 62%,var(--primary-text-color));
    --negative:color-mix(in srgb,#fb4767 62%,var(--primary-text-color));
    --reference:color-mix(in srgb,#829ab7 73%,var(--primary-text-color));font-variant-numeric:tabular-nums;overflow-wrap:anywhere}
  [data-theme=dark]{color-scheme:dark;--primary-background-color:#111827;--card-background-color:#1e293b;
    --primary-text-color:#f1f5f9;--secondary-text-color:#abbcd0;--divider-color:#3a485e;
    --econ-accent:#2dd4bf;--econ-blue:#60a5fa;--positive:#34d399;--negative:#fb7185;--reference:#b4c4d8}
  [data-theme=light]{color-scheme:light;--primary-background-color:#f2f6fa;--card-background-color:#fff;
    --primary-text-color:#12263d;--secondary-text-color:#4b6176;--divider-color:#d6e0e9;
    --econ-accent:#0d9488;--positive:#047857;--negative:#be123c;--reference:#536f8c}
  [data-motion=false] *{transition:none!important;animation:none!important}
  .hero{border:0;background:none;padding:16px 0 8px}
  .brand img{width:38px}.brand svg{width:176px}.brand small{display:none}
  nav.primary{grid-template-columns:repeat(4,1fr);gap:6px;border-bottom:1px solid var(--divider-color);
    padding:0 0 10px;margin-bottom:12px}
  nav a{white-space:normal;text-align:center;padding:6px}
  nav.utilities{display:flex;margin:0;gap:4px}
  nav.utilities a{font-size:.92rem;padding:6px 12px}
  .import-note a,.recovery summary{display:flex;align-items:center;min-height:44px;font-weight:600;color:inherit}
  .recovery summary:before{content:"＋";margin-right:8px}.recovery[open] summary:before{content:"−"}
  .recovery[open]{background:var(--card-background-color);padding:12px;border-radius:14px}
  .recovery .import-tile{padding:0;border:none;box-shadow:none}
  .import-note a{text-decoration:none;justify-content:center;background:color-mix(in srgb,var(--econ-accent) 9%,transparent);border-radius:12px}
  .import-note a{gap:6px;flex-wrap:wrap;padding:6px}.import-note progress{width:min(120px,35%)}
  .slot.today>.tile{background:color-mix(in srgb,var(--econ-accent) 10%,var(--card-background-color));border-color:color-mix(in srgb,var(--econ-accent) 45%,transparent)}
  .slot.today .amount{font-size:clamp(2rem,10cqi,3.4rem);letter-spacing:-.03em}
  .slot.today .tip{min-height:44px}
  .finance-help a{position:relative;z-index:2}
  .finance-help p{margin-block:5px}
  .quartet:empty{display:none}
  nav a[aria-current=page]{color:color-mix(in srgb,var(--econ-accent) 48%,var(--primary-text-color));
    background:color-mix(in srgb,var(--econ-accent) 14%,var(--card-background-color))}
  .tile,.slot>.tile,.tile.accent,.tile.blue,.tile.yellow,.tile.forecast{background:var(--card-background-color,#fff);
    border:1px solid color-mix(in srgb,var(--secondary-text-color) 17%,transparent);border-radius:14px;
    box-shadow:0 2px 6px #07152a06;padding:clamp(14px,1.3vw,22px);position:relative}
  .tile-heading{flex-wrap:wrap}
  .tile h3,.metric h3{display:flex;align-items:center;gap:7px;font-size:1rem;font-weight:600;line-height:1.35}
  .tile h3 ha-icon{color:color-mix(in srgb,var(--econ-accent) 75%,var(--primary-text-color))}
  .tiles{gap:14px;align-items:stretch;grid-auto-flow:row}
  .tiles>.slot{grid-column:span var(--span);container:slot / inline-size}
  .slot>.tile{height:100%}.slot.history{--econ-chart-min:146px;--econ-chart-max:205px}
  @container panel (min-width:1041px){.stacked>.history{grid-row:span 2;--econ-chart-max:254px}}
  .slot:is(.power,.tariff)>.tile{padding-block:14px}
  .slot.power{--econ-power-height:100px}
  .slot.power .power-window{float:right;margin-left:10px;font-size:.88rem}
  @container slot (min-width:460px){
    .power :is(.amount,.secondary-value){display:inline-block;vertical-align:middle;margin:0 10px 0 0}
    .power .power-window{margin-top:0}
    .power eleconomy-curve{clear:both}
  }
  .slot.tariff .amount{margin:6px 0}.slot .chip{border:none;border-radius:6px;font-size:.86rem}
  .slot.tariff .bad{color:var(--negative)}
  .slot .quiet,.tile .quiet,small,dl,.device-meta{font-size:.92rem;line-height:1.45}
  .tile .device-meta,.tile .device-meta small{color:var(--secondary-text-color);font-size:.88rem}
  .device-meta b{color:var(--primary-text-color)}
  .tile .device-name{line-height:1.4}
  .tile .device button{min-height:34px}
  .tile .device-name ha-icon{align-self:center}
  .slot .amount{font-size:clamp(1.38rem,10cqi,2.1rem)}
  .slot.today .money{display:grid;grid-template-columns:minmax(0,1fr) auto;min-height:2.25rem}
  .slot.today .amount{overflow-wrap:anywhere}
  .slot.today .variation{max-width:100%;justify-self:start}
  .slot.settlement .amount{font-size:clamp(1.25rem,6.6cqi,1.85rem)}
  .metric,.slot .metric{display:flex;flex-direction:column;justify-content:center;min-height:136px}
  .metric .quiet{min-height:1.4em}
  ${metricStyles}
  .amount{min-width:0;font-size:clamp(1.45rem,2.3vw,2.1rem)}
  .open-card{position:absolute;inset:0;border-radius:inherit}
  .open-card:hover{box-shadow:inset 0 0 0 1px var(--econ-accent)}
  .slot:has(.tip:is(:hover,:focus)),.tile:has(.tip:is(:hover,:focus)){z-index:5}
  .personalize>summary{list-style:none;color:var(--secondary-text-color);display:inline-flex;align-items:center;gap:6px}
  .personalize[open]{background:var(--card-background-color);padding:16px;border-radius:14px}
  .custom-list .tools{padding:8px;border-bottom:1px solid var(--divider-color);margin:0}
  .custom-list label:first-child{width:100%}
  .section-stack{grid-template-columns:minmax(0,1fr);gap:14px}
  .quartet{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,210px),1fr));gap:14px}
  .quartet .amount{margin-block:8px;font-size:clamp(1.2rem,2vw,1.8rem)}
  .tile.settlement-lead{border-inline-start:4px solid var(--econ-accent);
    background:color-mix(in srgb,var(--econ-accent) 5%,var(--card-background-color,#fff))}
  .settlement-body{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,360px),1fr));gap:10px 24px;align-items:center}
  .settlement-body .amount{font-size:clamp(1.8rem,3vw,2.6rem);margin-bottom:6px}
  .settlement-body dl{padding:14px;background:var(--card-background-color,#fff);border-radius:10px;margin:0;gap:10px}
  .settlement-body dd{font-weight:600}
  .simulator .tools label{flex:1 1 155px;display:grid;min-width:0}
  .simulator .tools input{width:100%;min-width:0}
  .periods{margin:0;position:sticky;top:0;background:var(--primary-background-color);padding:6px 0;z-index:6}
  .periods button{min-width:38px}
  .quick-period,.unit-switch{display:flex;gap:3px;padding:3px;border-radius:10px;background:var(--card-background-color,#fff)}
  .quick-period button,.unit-switch button{border:0}
  .quick-period button[aria-pressed=true]{color:color-mix(in srgb,var(--econ-accent) 40%,var(--primary-text-color))}
  .date-nav{display:flex;gap:6px;align-items:center;margin-inline-start:auto}
  .date-nav button:not(:last-child){font-size:1.3rem;padding:3px 8px}
  .device-tools{display:flex;align-items:end;flex-wrap:wrap;gap:10px 14px}
  .device-tools input{flex:1 1 180px;min-width:0}
  .device-tools label{display:grid;gap:4px;font-size:.91rem;color:var(--secondary-text-color);min-width:0}
  .device-tools select{font-size:1rem;color:var(--primary-text-color);width:100%;min-width:0}
  .device-tools .unit-switch{background:var(--primary-background-color)}
  .filters{padding:6px 0 10px;margin:0;border-bottom:1px solid var(--divider-color)}
  .filters summary{display:inline-flex;align-items:center;gap:6px;min-height:34px}
  .filters summary:after{content:"＋"}.filters[open] summary:after{content:"−"}
  .inventory h2{margin:0}
  .device-list.cards{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,235px),1fr));gap:12px}
  .cards .device{background:var(--primary-background-color);border-radius:12px;padding:12px;grid-template-columns:1fr}
  .cards .device-meta{text-align:start}.cards .device-meta b{font-size:1.5rem}
  .device .meter{height:9px}.device{margin-block:10px}
  .slot.devices .device{margin-block:8px}.slot.devices .meter{height:6px}
  .slot.devices .device-meta,.slot.devices .device-meta small{font-size:.85rem}
  .slot.devices .device-meta b{font-size:1.07rem}
  .alerts{padding:0;margin:8px 0;list-style:none}
  .alerts li{display:flex;flex-wrap:wrap;align-items:center;gap:6px 14px;padding-block:9px;border-top:1px solid var(--divider-color)}
  .alerts span{flex:1 1 260px;line-height:1.45}
  .origin-key{display:flex;flex-wrap:wrap;gap:7px 16px;font-size:.94rem}
  .origin-key span{display:flex;align-items:center;gap:6px}
  .origin-key b{text-align:center;border-radius:6px;padding:5px;min-width:28px}
  .origin-grid{display:grid;grid-template-columns:repeat(7,minmax(0,1fr));text-align:center;gap:4px;margin:12px auto}
  .origin-grid button{padding:3px;font-size:.95rem}
  [data-kind=E]{background:color-mix(in srgb,var(--positive) 16%,transparent)}
  [data-kind=L]{background:color-mix(in srgb,var(--econ-blue) 16%,transparent)}
  [data-kind=P]{background:color-mix(in srgb,#fbbf24 18%,transparent)}
  [data-kind=M]{background:color-mix(in srgb,#a78bfa 22%,transparent)}
  [data-kind=I]{background:color-mix(in srgb,var(--econ-accent) 14%,transparent)}
  [data-kind="–"]{background:var(--primary-background-color)}
  .origin-grid [aria-pressed=true]{outline:2px solid currentColor}
  .slider{position:relative;margin:8px 0}
  .slider input{display:block;width:100%;padding:0;margin:0}
  .slider i{position:absolute;left:calc(7px + (100% - 16px)*var(--at));top:2px;bottom:2px;width:2px;background:currentColor;pointer-events:none}
  .cycle svg{height:clamp(175px,20vw,270px);width:100%;fill:none}
  .cycle path{stroke:var(--line,var(--econ-accent));stroke-width:2.2;vector-effect:non-scaling-stroke}
  .cycle .guide{stroke:var(--divider-color);stroke-width:1}
  .cycle .paid{--line:var(--econ-blue)}.cycle .estimate{--line:#d97706}
  .cycle .today{stroke:var(--secondary-text-color);stroke-width:1}
  .cycle .future{stroke-dasharray:4 4;stroke-width:1.6}
  .keys span:before{content:"";display:inline-block;width:22px;border-top:3px solid var(--line,var(--econ-accent));margin:0 6px 3px 0}
  .keys .future:before{border-top:2px dashed currentColor}
  .keys,.ends{font-size:.94rem;line-height:1.5}.ends{display:flex;justify-content:space-between;gap:8px;flex-wrap:wrap}
  .ends small{font-size:inherit}
  progress{accent-color:var(--econ-accent);height:10px;width:100%}
  @container panel (max-width:1040px){
    .tiles{grid-template-columns:repeat(6,minmax(0,1fr))}
    .tiles>.slot{grid-column:span 3}
    .tiles>.slot.history{grid-column:1/-1}
    .date-nav{margin:0}
    .periods{position:static}
    .quartet{grid-template-columns:repeat(2,minmax(0,1fr))}
  }
  @container panel (max-width:700px){
    main{padding:0 10px calc(92px + env(safe-area-inset-bottom))}
    .hero{padding-block:10px}.hero,.brand{gap:7px}.brand svg{width:135px}.refresh small{display:none}
    nav.primary{position:fixed;bottom:0;inset-inline:0;margin:0;z-index:15;gap:0;grid-template-columns:repeat(4,minmax(0,1fr));
      border-top:1px solid var(--divider-color);background:var(--card-background-color,#fff);padding:5px 0 calc(5px + env(safe-area-inset-bottom))}
    nav.primary a{flex-direction:column;gap:4px;font-size:clamp(12px,3.4vw,14px);padding:5px 0;min-height:54px}
    nav.utilities a{padding:0;min-width:44px}nav.utilities a:first-child span{display:none}
    nav.utilities a:last-child ha-icon{display:none}
    .brand img{width:30px}.brand svg{width:100px}
    .hero .refresh button,.hero .menu{padding:5px;min-width:38px}
    .tiles{grid-template-columns:repeat(2,minmax(0,1fr));gap:9px}
    .tiles>.slot{grid-column:span 2}
    .tiles>.slot:is(.yesterday,.year){grid-column:span 1}
    .slot>.tile,.tile{padding:12px}
    .slot.tariff :is(.tile-heading,.chips){display:inline-flex;vertical-align:middle;margin:0 8px 0 0;max-width:100%}
    .periods{gap:6px;padding:0}
    .quick-period,.date-nav{width:100%}
    .quick-period button,.periods>button{flex:auto;font-size:.92rem;padding:6px}
    .quick-period button{padding-inline:3px}
    .date-nav{display:grid;grid-template-columns:auto minmax(0,1fr) auto auto;text-align:center;gap:4px}
    .date-nav button:last-child{padding-inline:6px;max-width:90px;font-size:.87rem}
    .periods form{margin:0}
    .device-tools{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:8px}
    .device-tools input{grid-column:1/-1;width:100%}
    .device-tools select{padding-inline:4px;font-size:.94rem}
    .unit-switch button{flex:1}
    .tracked .metric,.history-totals .metric{min-height:0}
    .history-totals{gap:8px;grid-template-columns:repeat(2,minmax(0,1fr))}
    .history-totals .amount{font-size:clamp(1.04rem,4vw,1.4rem)}
    .history-totals .money{gap:4px}
    .history-totals .tip{font-size:.81rem}
    .inventory input::placeholder{color:var(--secondary-text-color);opacity:1}
    .tracked .tile h3{margin:0}
    .origin-key{display:grid;grid-template-columns:1fr 1fr;gap:6px}
    .origin-key span{font-size:.88rem}
    .metric h3,.tile h3{font-size:.93rem}
    .origin-grid{gap:2px}.origin-grid button{padding:1px;font-size:.86rem}
  }
  @container slot (max-width:220px){
    .slot .metric{padding:10px;min-height:120px}.metric h3{gap:4px}.metric h3 ha-icon{display:none}
    .slot .metric .amount{font-size:clamp(1.06rem,11cqi,1.38rem)}.variation{font-size:.76rem}
    .money{gap:4px}.quiet{font-size:.79rem}
  }
  @container panel (max-width:355px){
    .brand svg{width:80px}.brand img{display:none}
    .quartet,.history-totals{grid-template-columns:1fr}
    .history-totals .metric{display:grid;grid-template-columns:1fr auto;gap:3px}
    .history-totals .money{margin:0}.history-totals .variation{max-width:none}
    .periods>button{padding-inline:3px;font-size:.86rem}
  }
`;
