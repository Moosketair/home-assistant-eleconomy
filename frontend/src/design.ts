import {css} from "lit";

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
  nav{grid-template-columns:repeat(5,1fr) auto;gap:6px;border-bottom:1px solid var(--divider-color);
    padding:0 0 10px;margin-bottom:12px}
  nav a{white-space:normal;text-align:center;padding:6px}
  nav a:last-child span,nav .short{display:none}
  nav a:last-child{width:48px}
  nav a[aria-current=page]{color:color-mix(in srgb,var(--econ-accent) 48%,var(--primary-text-color));
    background:color-mix(in srgb,var(--econ-accent) 14%,var(--card-background-color))}
  .tile,.slot>.tile,.tile.accent,.tile.blue,.tile.yellow,.tile.forecast{background:var(--card-background-color,#fff);
    border:1px solid color-mix(in srgb,var(--secondary-text-color) 17%,transparent);border-radius:14px;
    box-shadow:0 2px 6px #07152a06;padding:clamp(14px,1.3vw,22px);position:relative}
  .tile-heading{flex-wrap:wrap}
  .tile h3,.metric h3{display:flex;align-items:center;gap:7px;font-size:1rem;font-weight:600;line-height:1.35}
  .tile h3 ha-icon{color:color-mix(in srgb,var(--econ-accent) 75%,var(--primary-text-color))}
  .tiles{gap:14px;align-items:stretch;grid-auto-flow:row}
  .tiles>.slot,.tiles>.slot:is(.history,.devices,.sources,.power){grid-column:span var(--span);container:slot / inline-size}
  .slot>.tile{height:100%}.slot.history{grid-row:span 2;--econ-chart-min:185px;--econ-chart-max:280px}
  .slot.power .power-window{float:right;margin-left:10px}
  .slot.tariff .amount{margin:8px 0}.slot .chip{border:none;border-radius:6px}
  .slot.tariff .bad{color:var(--negative)}
  .slot .quiet,.tile .quiet{line-height:1.55}
  .simulator{margin-top:0}
  .slot .amount{font-size:clamp(1.38rem,10cqi,2.1rem)}
  .slot.settlement .amount{font-size:clamp(1.25rem,6.6cqi,1.85rem)}
  .metric,.slot .metric{display:flex;flex-direction:column;justify-content:center;min-height:136px}
  .metric .quiet{min-height:1.4em}
  .money{display:flex;align-items:center;gap:7px;margin:9px 0 5px}
  .amount{min-width:0;font-size:clamp(1.45rem,2.3vw,2.1rem)}
  .open-card{position:absolute;inset:0;border-radius:inherit}
  .open-card:hover{box-shadow:inset 0 0 0 1px var(--econ-accent)}
  .tip,.tip:hover{padding:0;background:none;min-height:24px;border:0;line-height:1.12;min-width:0;
    font-weight:650;z-index:2;max-width:42%;font-size:.92rem}
  .tip.lower,.check{color:var(--positive)}.tip.higher{color:var(--negative)}
  .tip.check{width:22px;font-size:1.12rem}
  .tip span{display:none;position:absolute;left:4px;right:4px;top:calc(100% - 8px);padding:10px;
    color:var(--primary-text-color);background:var(--card-background-color);border:1px solid var(--divider-color);
    border-radius:8px;line-height:1.45;font-size:.85rem;box-shadow:0 5px 16px #09153125;overflow-wrap:anywhere}
  .tip:not([data-dismissed]):is(:hover,:focus) span{display:block}
  .slot:has(.tip:is(:hover,:focus)),.tile:has(.tip:is(:hover,:focus)){z-index:5}
  .personalize>summary{list-style:none;color:var(--secondary-text-color);display:inline-flex;align-items:center;gap:6px}
  .personalize[open]{background:var(--card-background-color);padding:16px;border-radius:14px}
  .custom-list .tools{padding:8px;border-bottom:1px solid var(--divider-color);margin:0}
  .custom-list label:first-child{width:100%}
  .section-stack{grid-template-columns:minmax(0,1fr);gap:14px}
  .quartet{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:14px}
  .quartet .amount{margin-block:8px;font-size:clamp(1.2rem,2vw,1.8rem)}
  .periods{margin:0;position:sticky;top:0;background:var(--primary-background-color);padding:10px 0;z-index:6}
  .periods button{min-width:40px}
  .device-list.cards{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,235px),1fr));gap:12px}
  .cards .device{background:var(--primary-background-color);border-radius:12px;padding:12px;grid-template-columns:1fr}
  .cards .device-meta{text-align:start}.cards .device-meta b{font-size:1.5rem}
  .device .meter{height:9px}.device{margin-block:10px}
  .slot.devices .device{margin-block:6px}.slot.devices .meter{height:5px}
  .origin-grid{display:grid;grid-template-columns:repeat(7,minmax(0,1fr));text-align:center;gap:4px;margin:12px auto}
  .origin-grid button{padding:3px;font-size:.85rem}
  [data-kind=E]{background:color-mix(in srgb,var(--positive) 16%,transparent)}
  [data-kind=L]{background:color-mix(in srgb,var(--econ-blue) 16%,transparent)}
  [data-kind=P],[data-kind=M]{background:color-mix(in srgb,#fbbf24 16%,transparent)}
  .origin-grid [aria-pressed=true]{outline:2px solid currentColor}
  .slider{position:relative;margin:8px 0}
  .slider input{display:block;width:100%;padding:0;margin:0}
  .slider i{position:absolute;left:calc(7px + (100% - 16px)*var(--at));top:2px;bottom:2px;width:2px;background:currentColor;pointer-events:none}
  .cycle svg{height:210px;width:100%;fill:none}
  .cycle path{stroke:var(--line,var(--econ-accent));stroke-width:2.2;vector-effect:non-scaling-stroke}
  .cycle .guide{stroke:var(--divider-color);stroke-width:1}
  .cycle .paid{--line:var(--econ-blue)}.cycle .estimate{--line:#d97706}
  .cycle .today{stroke:var(--secondary-text-color);stroke-width:1}
  .cycle .future{stroke-dasharray:4 4;stroke-width:1.6}
  .keys span:before{content:"";display:inline-block;width:22px;border-top:3px solid var(--line,var(--econ-accent));margin:0 6px 3px 0}
  .keys .future:before{border-top:2px dashed currentColor}
  .keys,.ends{font-size:.88rem}.ends{display:flex;justify-content:space-between}
  progress{accent-color:var(--econ-accent);height:10px;width:100%}
  @container panel (max-width:1040px){
    .tiles{grid-template-columns:repeat(6,minmax(0,1fr))}
    .tiles>.slot,.tiles>.slot:is(.history,.devices,.sources,.power){grid-column:span 3}
    .tiles>.slot.history{grid-column:span 6;grid-row:auto}
    .quartet{grid-template-columns:repeat(2,minmax(0,1fr))}
  }
  @container panel (max-width:700px){
    main{padding:0 10px calc(92px + env(safe-area-inset-bottom))}
    .hero{padding-block:10px}.brand svg{width:135px}.refresh small{display:none}
    nav{position:fixed;bottom:0;inset-inline:0;margin:0;z-index:15;gap:0;grid-template-columns:repeat(6,minmax(0,1fr));
      border-top:1px solid var(--divider-color);background:var(--card-background-color,#fff);padding:5px 0 calc(5px + env(safe-area-inset-bottom))}
    nav a,nav a:last-child{flex-direction:column;gap:4px;font-size:clamp(10px,2.8vw,13px);padding:5px 0;width:auto;min-height:54px}
    nav a span,nav a:last-child span{display:none}nav a .short,nav a:last-child .short{display:block}
    .tiles{grid-template-columns:repeat(2,minmax(0,1fr));gap:9px}
    .tiles>.slot,.tiles>.slot:is(.history,.devices,.sources,.power){grid-column:span 2}
    .tiles>.slot:is(.today,.yesterday,.month,.year){grid-column:span 1}
    .slot>.tile,.tile{padding:12px}.periods{position:static}
    .metric h3,.tile h3{font-size:.93rem}
    .origin-grid{gap:2px}.origin-grid button{padding:1px;font-size:.76rem}
  }
  @container slot (max-width:220px){
    .slot .metric{padding:10px;min-height:120px}.metric h3{gap:4px}.metric h3 ha-icon{display:none}
    .slot .metric .amount{font-size:clamp(1.06rem,11cqi,1.38rem)}.variation{font-size:.76rem}
    .money{gap:4px}.quiet{font-size:.79rem}
  }
  @container panel (max-width:355px){
    nav a .short,nav a:last-child .short{display:none}
    .quartet{grid-template-columns:1fr}
  }
`;
