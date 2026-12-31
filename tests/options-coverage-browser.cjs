'use strict';
const assert=require('node:assert/strict');
const fs=require('node:fs');
const http=require('node:http');
const {execFileSync}=require('node:child_process');
const {chromium}=require(process.env.MACRO_PLAYWRIGHT_MODULE||'playwright');
const feed=JSON.parse(fs.readFileSync(process.argv[2]||'macro-feed-v7.json','utf8'));
const before=process.env.MACRO_BASELINE;
const bytes=name=>before?execFileSync('git',['show',before+':'+name],{maxBuffer:24*1024*1024}):fs.readFileSync(name);
const assets=new Set(['index.html','v7-ui.js','design-preview-v2.js','design-preview-v2.css','source-refresh.js']);
const server=http.createServer((request,response)=>{
 const name=new URL(request.url,'http://localhost').pathname.slice(1)||'index.html';
 if(name==='macro-feed-v7.json'||name==='macro-feed.json'){
  response.writeHead(200,{'Content-Type':'application/json'}).end(JSON.stringify(feed));
 }else if(assets.has(name)){
  const mime={'.html':'text/html','.js':'text/javascript','.css':'text/css'}[name.slice(name.lastIndexOf('.'))];
  response.writeHead(200,{'Content-Type':mime}).end(bytes(name));
 }else response.writeHead(404).end();
});
const active=(m)=>m.profiles.find(p=>p.expiration>=new Date().toISOString().slice(0,10)&&
  (!p.expirationAt||Date.parse(p.expirationAt)>Date.now())&&p.strikeMap?.length);
(async()=>{
 await new Promise(resolve=>server.listen(0,'127.0.0.1',resolve));
 let browser;
 try {
  browser=await chromium.launch({executablePath:process.env.BROWSER_EXE});
  let checks=0, gex=0, iv=0;
  for(const viewport of [{width:1440,height:1000},{width:420,height:880}]){
   const page=await browser.newPage({viewport}),errors=[];
   page.on('pageerror',e=>errors.push(e.message));
   await page.goto('http://127.0.0.1:'+server.address().port+'/#global/opciones/cadena',{waitUntil:'domcontentloaded',timeout:90000});
   await page.waitForFunction(()=>typeof macroDatabase!=='undefined'&&macroDatabase.__feedMeta,null,{timeout:90000});
   if(process.env.MACRO_RENDER_METRICS){
    const sample=await page.evaluate(()=>{
     const node=document.querySelector('#sec-options');
     const start=performance.now();
     const renders=Array.from({length:3},()=>renderOptionsSection().length);
     return {msPerRender:(performance.now()-start)/3,nodes:node?.querySelectorAll('*').length,htmlLength:renders[0]};
    });
    console.log(JSON.stringify({version:before||'working',width:viewport.width,...sample}));
   }
   const shots=process.env.MACRO_SHOTS;
   if(shots&&(before||process.env.MACRO_SMOKE==='1')) {
    await page.locator('#sec-options').waitFor();
    await page.screenshot({path:shots+'/'+(before?'antes':'mapa')+'-'+viewport.width+'.png',animations:'disabled',timeout:85000});
   }
   if(before){await page.close();continue;}
   for(const ticker of (viewport.width>500?(process.env.MACRO_QUICK?['SPX','SPY','NDX','QQQ','DJX','DIA','DAX','EXS1','SX5E','EUN2','SXXP','EXSA','OGBL','BTC','ETH']:feed.options.markets.map(m=>m.ticker)):['SPX','DAX','EXS1','OGBL','BTC'])){
    const m=feed.options.markets.find(x=>x.ticker===ticker);
    assert(m,ticker+' debe estar en el catálogo');
    const p=active(m);
    await page.evaluate(({ticker,p})=>{
     window.__optTicker=ticker; window.__optFamily='__ALL__';
     window.__optExpiration=p?optionProfileKey(p):null;
     window.__optionView='exposure';
     renderContent();
    },{ticker,p});
    await page.locator('#sec-options').waitFor();
    if(ticker==='SPX'&&m.aggregateExposure)await page.getByText('SPX · exposición agregada',{exact:true}).waitFor();
    if(!p)continue;
    if(p.strikeMap.some(x=>Number.isFinite(x.callOi)||Number.isFinite(x.putOi))){
     await page.waitForFunction(()=>document.getElementById('opt-oi-chart')?.data?.length,{},{timeout:20000});
     assert(await page.locator('#opt-oi-chart').evaluate(el=>el.data.some(s=>s.y.some(Number.isFinite))),ticker+' OI trazado');
    }
    if(p.strikeMap.some(x=>Number.isFinite(x.gex))){
     await page.waitForFunction(()=>document.getElementById('opt-gex-chart')?.data?.length,{},{timeout:20000});
     assert(await page.locator('#opt-gex-chart').evaluate(el=>el.data.some(s=>s.y.some(Number.isFinite))),ticker+' GEX trazado');
     gex++;
    }
    if(Number.isFinite(p.ivAtm)){
     await page.getByRole('button',{name:'Volatilidad',exact:true}).click();
     await page.waitForFunction(()=>document.getElementById('opt-term-chart')?.data?.length,{},{timeout:20000});
     assert(await page.locator('#opt-term-chart').evaluate((el,p)=>el.data[0].y.includes(p.ivAtm),p),ticker+' IV trazada');
     iv++;
    }
    if(p.expectedRanges)assert((await page.locator('#sec-options').textContent()).includes('Vencimiento'));
    checks++;
   }
   await page.getByRole('button',{name:'Datos y calidad',exact:true}).click();
   await page.getByRole('heading',{name:'Vencimientos y cobertura'}).waitFor();
   const themes=page.getByLabel('Tema visual',{exact:true});
   const intensity=page.locator('.v2-modes');
   for(const theme of ['graphite','carbon','institutional','gold','mystic']){
    await themes.selectOption(theme);
    for(const [level,label] of [['essential','Esencial'],['advanced','Avanzado'],['ultra','Ultra']]){
     await intensity.getByRole('radio',{name:label}).check();
     assert(await page.locator('html').evaluate((root,[t,l])=>root.dataset.theme===t&&root.dataset.mode===l,[theme,level]));
    }
   }
   if(shots){
    await page.screenshot({path:shots+'/datos-ultra-'+viewport.width+'.png',animations:'disabled',timeout:85000});
    await page.getByRole('button',{name:'Mapa operativo',exact:true}).click();
    await page.screenshot({path:shots+'/mapa-ultra-'+viewport.width+'.png',animations:'disabled',timeout:85000});
   }
   assert.deepEqual(errors,[]);
   await page.close();
  }
  if(before)return;
  assert(checks>=6&&gex>=2&&iv>=2);
  console.log('Opciones escritorio/móvil · perfiles '+checks+' · GEX '+gex+' · IV '+iv+' · sin errores JS');
 } finally {
  if(browser)await browser.close();
  server.close();
 }
})().catch(error=>{console.error(error);process.exitCode=1;});
