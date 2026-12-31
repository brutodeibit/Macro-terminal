'use strict';
// Run against the local monitor. Uses cached observations only, never provider APIs.
const assert=require('node:assert/strict');
const {chromium}=require(process.env.MACRO_PLAYWRIGHT_MODULE||'playwright');
(async()=>{
 const browser=await chromium.launch({executablePath:process.env.BROWSER_EXE,args:['--no-proxy-server','--disable-gpu']});
 const errors=[];
 try{
 const page=await browser.newPage({viewport:{width:1366,height:920}});
 page.on('pageerror',e=>errors.push(e.message));
 const replay=process.env.MACRO_REPLAY;
 if(replay){
  const fs=require('node:fs'),path=require('node:path');
  const snapshots=JSON.parse(fs.readFileSync(path.join(replay,'captures.json'),'utf8'));
  const allowed=new Set(['index.html','macro-feed-v7.json','design-preview-v2.js','design-preview-v2.css','v7-ui.js','source-refresh.js']);

  await page.route('**/*',async r=>{
   const url=new URL(r.request().url()),name=url.pathname.slice(1)||'index.html';
   if(url.host==='cdn.tailwindcss.com'&&fs.existsSync(path.join(replay,'tw.js')))return r.fulfill({path:path.join(replay,'tw.js')});
   if(url.host==='cdn.plot.ly'&&name==='plotly-2.35.2.min.js')return r.fulfill({path:path.join(replay,name)});
   if(url.host==='127.0.0.1:8766'){
    if(allowed.has(name))return r.fulfill({path:name==='macro-feed-v7.json'?path.join(replay,name):name});
    if(name==='api/private-tradytics')return r.fulfill({json:{configured:true,data:snapshots[url.searchParams.get('symbol')]||{}}});
   }
   return r.fulfill({status:404,body:''});
  });
 }
 await page.goto('http://127.0.0.1:8766/#global/opciones/cadena',{waitUntil:'domcontentloaded',timeout:150000});
 await page.waitForFunction(()=>typeof macroDatabase!=='undefined'&&macroDatabase.__feedMeta,null,{timeout:150000});
 console.log('Página cargada',replay?'reproducción':'servicio local');
 await page.evaluate(async()=>{await __loadPlotly()});
 const tickers=await page.evaluate(()=>optionsDisplayCatalog(macroDatabase.__options).map(i=>i.code));
 const summary={instruments:0,profiles:0,flip:0,gex:0,plots:0,aggregate:0};
 for(const ticker of tickers){
  const result=await page.evaluate(async ticker=>{
   Object.assign(window,{__optTicker:ticker,__optFamily:'__ALL__',__optExpiration:null,__optSources:{},__optTenor:'all',__optionView:'map',__optShowExpired:false});
   renderContent();
   const raw=optionMarkets(macroDatabase.__options).find(m=>m.ticker===ticker);
   if (!raw)throw Error('Missing market '+ticker);
   const privatePanel=document.querySelector('#sec-options [data-tradytics]');
   const data=privatePanel?(await readTradyticsView(ticker)).data:{};
   if(data.chain?.market){
    for(let i=0;i<60&&!window.__privateOptionChains?.[ticker];i++)await new Promise(r=>setTimeout(r,80));
    if(!window.__privateOptionChains?.[ticker])throw Error(ticker+' chain not mounted');
   }
   const active=optionSourceView(raw);
   const visible=optionsSelectedProfile(active);
   const candidates=optionExpiryChoices(active);
   const map=document.querySelector('#sec-options');
   const visibleFlip=map.querySelector('[data-option-level="Gamma Flip"]');
   if(visible?.gammaFlip>0&&Number(visibleFlip?.dataset.optionValue)!==visible.gammaFlip)throw Error(ticker+' flip mismatch');
   let profiles=0,flip=0,gex=0;
   for(const chain of [raw,...(raw.alternativeChains||[]),data.chain?.market].filter(Boolean)){
    for(const p of optionsAllProfiles(chain)){
     const template=document.createElement('template');template.innerHTML=optionQuantPanel(chain,p);
     const level=template.content.querySelector('[data-option-level="Gamma Flip"]');
     if(p.gammaFlip>0){
      if(Number(level?.dataset.optionValue)!==p.gammaFlip)throw Error(ticker+' contract flip');
      flip++;
     }
     if(Number.isFinite(p.gammaNet)){
      if(!template.content.textContent.includes(fmtCompactMoney(p.gammaNet)))throw Error(ticker+' contract GEX');
      gex++;
     }
     if(!chain.retainedChain&&!candidates.some(q=>optionProfileKey(q)===optionProfileKey(p)))throw Error(ticker+' omitted expiry');
     profiles++;
    }
   }
   return {ticker,profiles,flip,gex,active:visible?.contractCode,source:active.source?.split(' ')[0],
    chart:!!(visible?.strikeMap||[]).some(row=>Number.isFinite(row.gex)),hasFlip:visible?.gammaFlip>0,aggregate:Number.isFinite(data.gamma?.total)};
  },ticker);
  if(result.chart){
   await page.evaluate(()=>[...document.querySelectorAll('.option-workspace-tabs button')].find(b=>b.textContent==='Exposición').click());
   await page.waitForFunction(()=>document.querySelector('#opt-gex-chart')?.data?.some(trace=>trace.y?.some(Number.isFinite)),null,{timeout:90000,polling:150});
   if(result.hasFlip)assert(await page.evaluate(()=>document.querySelector('#opt-gex-chart').layout.shapes.some(s=>s.x0===Number(document.querySelector('[data-option-level="Gamma Flip"]').dataset.optionValue))),ticker);
   summary.plots++;
  }
  console.log(ticker,result.source,result.active,result.profiles,result.gex,result.flip,result.aggregate);
  for(const k of ['profiles','flip','gex','aggregate'])summary[k]+=Number(result[k]);
  summary.instruments++;
 }
 console.log(summary);assert.deepEqual(errors,[]);
 }finally{await browser.close();}
})().catch(err=>{console.error(err);process.exitCode=1;});
