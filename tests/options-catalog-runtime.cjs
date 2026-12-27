const fs=require('node:fs'),vm=require('node:vm'),assert=require('node:assert/strict');
const html=fs.readFileSync('index.html','utf8');
const collected=new Map();
const element=()=>({isConnected:true,innerHTML:'',style:{},insertAdjacentHTML(){},remove(){},classList:{add(){},remove(){}},querySelectorAll:()=>[]});
const ctx={console,window:{addEventListener(){},innerWidth:1280,Plotly:{newPlot:async(id,data,layout)=>collected.set(id,{data,layout})}},
 document:{body:element(),getElementById:element,querySelector:element,querySelectorAll:()=>[]},
 localStorage:{getItem:()=>null,setItem(){}},setTimeout(){},setInterval(){},location:{protocol:'http:',hostname:'127.0.0.1'}};
vm.createContext(ctx);
const run=code=>vm.runInContext(code,ctx);
for(const script of html.matchAll(/<script\b[^>]*>([\s\S]*?)<\/script>/gi))run(script[1]);
run(fs.readFileSync('v7-ui.js','utf8'));
ctx.feed=JSON.parse(fs.readFileSync(process.argv[2]||'macro-feed-v7.json','utf8'));
const cache=process.argv[3]?JSON.parse(fs.readFileSync(process.argv[3],'utf8')):{};
ctx.window.__privateOptionChains=Object.fromEntries(Object.entries(cache).filter(([,d])=>d.chain?.market).map(([ticker,d])=>[ticker,d.chain.market]));
run('for(const [k,v] of Object.entries(feed))macroDatabase["__"+k]=v;window.__optTenor="all";window.__optionView="map"');
(async()=>{
 const counts={assets:0,contracts:0,flip:0,gex:0,iv:0,byStrike:0,candles:0,levelMaps:0,flipOnCandles:0};
 for(const market of ctx.feed.options.markets){
  counts.assets++;ctx.raw=market;ctx.window.__optTicker=market.ticker;
  const rows=run('optionExpiryChoices(optionSourceView(raw))');
  for(const candidate of rows){
   ctx.req=candidate;
   const panel=run('window.__optExpiration=optionProfileKey(req);renderOptionsSection()');
   const p=run('optionsSelectedProfile(optionSourceView(raw))');
   const id=market.ticker+' '+p.contractCode+' '+p.expiration;
   assert.equal(p.contractCode,candidate.contractCode,id);assert.equal(p.expiration,candidate.expiration,id);
   collected.clear();
   run('__drawOptionsCharts(optionSourceView(raw),optionsSelectedProfile(optionSourceView(raw)))');
   await new Promise(resolve=>setImmediate(resolve));
   const bars=collected.get('opt-gex-chart'),price=collected.get('opt-price-plot');
   if(price?.data[0].type==='candlestick')counts.candles++;
   if(price?.data[0].name==='Niveles de la captura'){
    assert(price.data[0].x.every(Number.isFinite),id);
    assert(price.data[0].y.every(label=>typeof label==='string'),id);
    counts.levelMaps++;
   }
   if(Number.isFinite(p.gammaNet)){counts.gex++;assert(panel.includes(run('fmtCompactMoney(req.gammaNet)')),id)}
   if(Number.isFinite(p.ivAtm))counts.iv++;
   if(Number.isFinite(p.gammaNet)&&p.strikeMap?.some(row=>Number.isFinite(row.gex))){
    assert(bars?.data[0].y.some(Number.isFinite),id);counts.byStrike++;
   }
   if(p.gammaFlip>0){
    counts.flip++;
    assert(panel.includes('data-option-value="'+p.gammaFlip+'"'),id);
    if(bars)assert(bars.layout.shapes.some(s=>s.x0===p.gammaFlip),id);
    if(price?.data[0].type==='candlestick'){
     assert(price.layout.shapes.some(s=>s.y0===p.gammaFlip),id);
     const [lo,hi]=price.layout.yaxis.range;
     assert(lo<p.gammaFlip&&p.gammaFlip<hi,id);counts.flipOnCandles++;
    }
   }
   // Exposición and Volatilidad mount without the map. A missing candle host
   // must not abort the rendering of unrelated Plotly traces.
   if(price&&(bars||p.expectedRanges)){
    ctx.document.getElementById=id=>['opt-price-plot','opt-price-levels'].includes(id)?null:element();
    collected.clear();
    run('__drawOptionsCharts(optionSourceView(raw),optionsSelectedProfile(optionSourceView(raw)))');
    await new Promise(resolve=>setImmediate(resolve));
    if(bars)assert(collected.has('opt-gex-chart'),id+' missing GEX outside map');
    if(p.expectedRanges)assert(collected.has('opt-cone-chart'),id+' missing range outside map');
    ctx.document.getElementById=element;
   }
   counts.contracts++;
  }
 }
 assert(counts.levelMaps>0,'El feed público debe mostrar niveles aunque falten velas');
 assert.equal(run("optionExpectedRanges({ticker:'VIX',spot:17},{ivAtm:50,expiration:'2027-01-20',valuationAt:'2026-12-18T21:00:00Z'})"),null);
 console.log('Tarjetas y datos enviados a Plotly',counts);
})().catch(err=>{console.error(err);process.exitCode=1;});
