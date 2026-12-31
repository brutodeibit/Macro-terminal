/* Claude V7 extensions: retain existing interaction and layout. */
function v7Fresh(value,days){const t=Date.parse(String(value||''));return Number.isFinite(t)&&t<=Date.now()+86400000&&t>=Date.now()-days*86400000;}
function v7PrintAllowed(p){const day=String(p.timestamp||'').slice(0,10);return (!window.__darkFrom||day>=window.__darkFrom)&&(!window.__darkTo||day<=window.__darkTo)&&(!window.__darkSource||p.source===window.__darkSource);}
function v7PrintRecord(p){return p.realPrint===true&&p.price!=null&&Number.isFinite(Number(p.price))&&Number(p.price)>0&&Number.isFinite(Date.parse(p.timestamp));}
function v7PrintCanOverlay(p,frame){return v7PrintRecord(p)&&(/T.*(?:Z|[+-]\d\d:\d\d)$/.test(String(p.timestamp||''))||(p.timestampPrecision==='date'&&frame==='1d'&&/^\d{4}-\d{2}-\d{2}$/.test(String(p.timestamp||''))));}
function v7PrintEpoch(p,candles,frame){
 if(!v7PrintCanOverlay(p,frame))return NaN;
 if(p.timestampPrecision==='date'){
  const candle=candles.find(c=>Number.isFinite(c.ts)&&new Date(c.ts*1000).toISOString().slice(0,10)===p.timestamp);
  return candle?candle.ts:NaN; // Visual daily anchor, never an inferred execution time.
 }
 return Date.parse(p.timestamp)/1000;
}
function v7PrintCoverage(a,frame,warning=''){
 const rows=(a.prints||[]).filter(v7PrintRecord).filter(v7PrintAllowed),provider=rows.filter(p=>p.sourceMode==='PROVIDER_REPORTED').length;
 const dates=rows.map(p=>String(p.timestamp).slice(0,10)).sort();
 return '<details class="metric p-4"><summary class="cursor-pointer text-sm font-semibold">Fuentes, precisión y cobertura de operaciones</summary><div class="text-xs text-gray-400 mt-3 space-y-2">'+(warning?'<p>'+esc(warning)+'</p>':'')+'<p>'+rows.length+' filas con precio y fecha para este activo y rango; '+provider+' reportadas por InfoLib. Fecha más reciente: '+esc(dates.at(-1)||'sin datos')+'. Esto no representa todo el mercado ni verifica por sí solo el venue.</p><p>'+rows.filter(p=>v7PrintCanOverlay(p,frame)).length+' filas con precisión suficiente para superponer en '+esc(frame)+'. Las filas sin zona horaria se conservan en la tabla y solo se anclan por fecha a una vela diaria; no se inventa una hora de ejecución.</p><p><a class="source-link" href="https://www.finra.org/filing-reporting/otc-transparency" target="_blank" rel="noopener">FINRA ATS/OTC</a>: agregados semanales retrasados, separados de las operaciones individuales.</p><p>Otras fuentes europeas: <a class="source-link" href="https://mfs.deutsche-boerse.com/DETR-posttrade" target="_blank" rel="noopener">Xetra oficial</a>, <a class="source-link" href="https://www.cboe.com/markets/eu/equities/transparency-data/" target="_blank" rel="noopener">Cboe Europe / APA</a> y <a class="source-link" href="https://tradereports.nasdaq.com/nasdaq-apa/trade-reports/post-trade" target="_blank" rel="noopener">Nasdaq APA</a>. Candidatas, sin conexión automática en este monitor. Operación publicada o fuera de bolsa no implica dark pool, lado comprador/vendedor ni institución.</p></div></details>';
}
// Price concentrations describe only returned records, grouped by provider and
// session, with a fixed 0.25% reference-price bucket. Not total market flow.
function v7DarkClusters(asset,count=5){
 const daily=(asset.ohlcTimeframes?.['1d']?.candles||asset.ohlc||[]).filter(c=>Number.isFinite(c.ts)&&Number.isFinite(c.close)&&c.close>0).sort((a,b)=>a.ts-b.ts);
 const sessionDays=[...new Set(daily.map(c=>new Date(c.ts*1000).toISOString().slice(0,10)))].slice(-count);
 if(!sessionDays.length)return {sessions:[],bins:[],width:null};
 const width=Math.max(.01,daily.at(-1).close*.0025),bins=new Map();
 for(const p of (asset.prints||[])){
  const day=String(p.timestamp||'').slice(0,10),price=Number(p.price),notional=Number(p.notional);
  if(!sessionDays.includes(day)||!v7PrintRecord(p)||!v7PrintAllowed(p)||!Number.isFinite(notional)||notional<=0)continue;
  if(notional<Number(window.__darkMinNotional||0)||((window.__darkSide||'ALL')!=='ALL'&&String(p.side||'UNKNOWN').toUpperCase()!==window.__darkSide))continue;
  const source=p.source||'Origen sin identificar',idx=Math.floor(price/width),key=source+'|'+idx;
  const row=bins.get(key)||{source,low:idx*width,high:(idx+1)*width,notional:0,count:0,days:new Set(),last:day};
  row.notional+=notional;row.count++;row.days.add(day);if(day>row.last)row.last=day;bins.set(key,row);
 }
 return {sessions:sessionDays,width,bins:[...bins.values()].map(({days,...r})=>({...r,sessions:days.size})).sort((a,b)=>b.notional-a.notional).slice(0,8)};
}
function v7DarkClusterPanel(asset){
 const count=[1,5,21].includes(window.__darkClusterSessions)?window.__darkClusterSessions:5;
 const c=v7DarkClusters(asset,count);
 return '<details class="metric p-4"><summary>Concentraciones por precio · muestra de operaciones</summary><div class="flex flex-wrap gap-3 mt-3 text-xs"><label>Sesiones <select aria-label="Sesiones de concentraciones" onchange="window.__darkClusterSessions=Number(this.value);renderContent()">'+[1,5,21].map(n=>'<option '+(count===n?'selected':'')+'>'+n+'</option>').join('')+'</select></label><label><input type="checkbox" '+(window.__darkClusters?'checked':'')+' onchange="window.__darkClusters=this.checked;renderContent()"> Superponer zonas en diario</label></div><p class="text-xs text-gray-400 mt-2">'+(c.sessions.length?esc(c.sessions[0]+' → '+c.sessions.at(-1)):'Sin calendario de velas diario')+' · '+c.sessions.length+' sesiones observadas · bandas de '+(c.width==null?'—':fmtNum(c.width,2))+' (0,25% del último cierre, mínimo 0,01). Separado por fuente; persistencia = sesiones con filas, no posición institucional.</p>'+(!c.bins.length?'<p class="text-xs mt-2">Sin prints de importe conocido en esta ventana; no equivale a cero actividad.</p>':'<div class="overflow-x-auto mt-3"><table class="w-full text-xs"><thead><tr><th>Zona</th><th>Nocional reportado</th><th>Filas</th><th>Sesiones</th><th>Última</th><th>Fuente</th></tr></thead><tbody>'+c.bins.map(r=>'<tr><td class="p-2">'+fmtNum(r.low,2)+'–'+fmtNum(r.high,2)+'</td><td>'+fmtCompactMoney(r.notional)+'</td><td>'+r.count+'</td><td>'+r.sessions+'</td><td>'+esc(r.last)+'</td><td>'+esc(r.source)+'</td></tr>').join('')+'</tbody></table></div>')+'</details>';
}
function v7LabelLayout(annotations,trace,layout,el){
 const xs=(trace.x||[]).map(Number),ys=(trace.high||trace.y||[]).concat(trace.low||[]).filter(Number.isFinite);
 if(!xs.length||!ys.length)return annotations;
 const width=Math.max(280,(el.clientWidth||900)-110),height=Math.max(220,(layout.height||520)-120);
 const xmin=Math.min(...xs),xspan=Math.max(1,Math.max(...xs)-xmin),ymin=Math.min(...ys),yspan=Math.max(.01,Math.max(...ys)-ymin);
 const px=x=>(Number(x)-xmin)/xspan*width,py=y=>height-(y-ymin)/yspan*height;
 const placed=[],boxes=xs.map((x,i)=>({x:px(x)-2,y:py((trace.high||trace.y)[i]),w:4,h:Math.max(3,(trace.high&&trace.low)?((trace.high[i]-trace.low[i])/yspan*height):3)}));
 const overlap=(a,b)=>Math.max(0,Math.min(a.x+a.w,b.x+b.w)-Math.max(a.x,b.x))*Math.max(0,Math.min(a.y+a.h,b.y+b.h)-Math.max(a.y,b.y));
 return annotations.map((a,i)=>{
  const w=Math.min(230,Math.max(100,String(a.text).length*6)),h=24,x=px(a.x),y=py(a.y);
  const candidates=[[-100,-65],[100,65],[-100,65],[100,-65],[0,-100],[0,100],[-150,0],[150,0]].map(([dx,dy])=>{
   const cx=Math.max(w/2,Math.min(width-w/2,x+dx)),cy=Math.max(h/2,Math.min(height-h/2,y+dy)),box={x:cx-w/2,y:cy-h/2,w,h};
   const cost=placed.reduce((s,b)=>s+overlap(box,b)*100,0)+boxes.reduce((s,b)=>s+overlap(box,b)*5,0)+Math.hypot(cx-x,cy-y);
   return {box,cost,dx:cx-x,dy:cy-y};
  }).sort((a,b)=>a.cost-b.cost);
  const best=candidates[0];placed.push(best.box);
  return {...a,showarrow:true,ax:best.dx,ay:best.dy,arrowhead:0,arrowwidth:1,xanchor:'center',yanchor:'middle',bgcolor:'rgba(0,0,0,0)',font:{size:window.__darkLabelSize||11,color:v7Palette().ink}};
 });
}
const v7Catalog=optionsDisplayCatalog;
optionsDisplayCatalog=function(o){
 const entries=v7Catalog(o);
 for (const entry of [
  {code:'SXXP',family:'STOXX Europe 600',label:'STOXX Europe 600 · índice',kind:'index'},
  {code:'EXSA',family:'STOXX Europe 600',label:'iShares STOXX Europe 600 UCITS ETF (DE)',kind:'etf'}
 ]) {
  if (!entries.some(existing=>existing.code===entry.code)) entries.push(entry);
 }
 return entries.map(x=>['SX5E','FEZ','SXXP','EXSA'].includes(x.code)?{...x,family:'EURO STOXX'}:x)
;
};
function v7Palette(){
 const style=typeof getComputedStyle==='function'?getComputedStyle(document.body):null;
 const color=(key,fallback)=>style?.getPropertyValue(key).trim()||fallback;
 return {panel:color('--ui-panel','#101a2a'),ink:color('--ui-text','#e2e8f0'),
         grid:color('--ui-border','#334155'),accent:color('--ui-accent','#60a5fa')};
}
const v7OldTheme=setTheme;
setTheme=function(theme){v7OldTheme(theme);if(window.Plotly){const p=v7Palette();document.querySelectorAll('.js-plotly-plot').forEach(el=>Plotly.relayout(el,{'font.color':p.ink,'xaxis.gridcolor':p.grid,'yaxis.gridcolor':p.grid,'paper_bgcolor':'transparent','plot_bgcolor':'transparent'}));}};

renderCurveChart=function(data){
 const bonds=data.bonds||{},pts=curveDatePoints(bonds);
 if(pts.length<2)return '<div class="curve-wrap text-sm">Curva sin suficientes vencimientos observados.</div>';
 const id='v7-curve-'+data.id;
 setTimeout(()=>__loadPlotly().then(P=>{
  const el=document.getElementById(id);if(!el)return;
  const p=v7Palette(),hist=bonds.history||[],traces=[];
  for(const [offset,label,color] of [[21,'21 sesiones antes','#64748b'],[5,'5 sesiones antes','#a78bfa']]){
   const row=hist[hist.length-1-offset];if(!row)continue;
   const values=pts.map(t=>row.values?.[t.term]??null);
   if(values.filter(x=>x!==null).length>1)traces.push({x:pts.map(t=>t.term),y:values,name:label+' · '+row.date,mode:'lines+markers',line:{color,dash:'dot',width:1.5},connectgaps:false});
  }
  traces.push({x:pts.map(t=>t.term),y:pts.map(t=>t.y),mode:'lines+markers',name:'Curva · '+(bonds.date||'sin fecha'),line:{color:p.accent,width:3},marker:{size:8},hovertemplate:'%{x}: %{y:.3f}%<extra></extra>'});
  const newer=(bonds.tenors||[]).filter(t=>t.observedAt>bonds.date&&pts.some(p=>p.term===t.term)&&Number.isFinite(verifiedBondYield(t)));
  for(const row of newer) {
   traces.push({x:[row.term],y:[verifiedBondYield(row)],mode:'markers',name:row.term+' · '+row.observedAt,
                marker:{color:'#38bdf8',size:11,symbol:'diamond'},hovertemplate:'%{x}: %{y:.3f}%<extra>'+esc(row.source||'')+'</extra>'});
  }
  P.newPlot(el,traces,{height:480,paper_bgcolor:'transparent',plot_bgcolor:'transparent',font:{color:p.ink,size:13},margin:{l:68,r:25,t:55,b:65},xaxis:{title:'Vencimiento',type:'category',gridcolor:p.grid},yaxis:{title:'Rendimiento (%)',gridcolor:p.grid,automargin:true},legend:{orientation:'h',y:1.15},hovermode:'x unified'},{responsive:true,scrollZoom:true,displaylogo:false,modeBarButtonsToRemove:['select2d','lasso2d']});
 }),70);
 return '<div class="curve-wrap"><div id="'+id+'" style="height:480px"></div><div class="text-xs text-gray-400">'+esc(bonds.source||'Fuente sin identificar')+' · '+esc(bonds.date||'sin fecha')+' · '+esc(bonds.status==='estimated'?'Curva oficial estimada':'Rendimientos observados')+' · '+esc(bonds.methodology||'Sin interpolación propia')+'</div></div>';
};

function renderEurexRollover(history, code) {
 const dates = Object.keys(history || {}).sort().reverse();
 if (!code || !dates.length) return '';
 const [latest, previous] = dates;
 const priorRows = history[previous]?.rows || [];
 const currentRows = history[latest].rows;
 const key = r => r.expiration + ':' + r.type;
 const currentKeys = new Set(currentRows.map(key));
 const priorByKey = new Map(priorRows.map(r => [key(r), r]));
 const rows = currentRows.concat(priorRows.filter(r => r.expiration <= latest && !currentKeys.has(key(r))));
 rows.sort((a,b) => a.expiration.localeCompare(b.expiration) || a.type.localeCompare(b.type));
 const total = (r, call, put) => Number.isFinite(r?.[call]) && Number.isFinite(r?.[put]) ? r[call]+r[put] : null;
 const body = rows.map(r => {
  const active = currentKeys.has(key(r));
  const oi = active ? total(r,'callOpenInterest','putOpenInterest') : null;
  const old = total(priorByKey.get(key(r)),'callOpenInterest','putOpenInterest');
  const delta = r.expiration > latest && oi !== null && old !== null ? oi-old : null;
  const volume = active ? total(r,'callVolume','putVolume') : null;
  const beforeExpiry = r.expiration<=latest && dates.find(day => day<r.expiration &&
   history[day].rows.some(item => key(item)===key(r) && total(item,'callOpenInterest','putOpenInterest')!==null));
  const lastBefore = beforeExpiry && history[beforeExpiry].rows.find(item => key(item)===key(r));
  const kind = ({M:'Mensual',W:'Semanal',E:'Fin de mes',Q:'Trimestral'})[r.type]||r.type;
  return '<tr><td>'+esc(r.expiration)+' · '+esc(kind)+(r.expiration<=latest?' · vencido':'')+
   (lastBefore?'<small class="block text-gray-400">OI previo '+fmtNum(total(lastBefore,'callOpenInterest','putOpenInterest'),0)+' · '+esc(beforeExpiry)+'</small>':'')+'</td>'+
   '<td>'+fmtNum(old,0)+'</td><td>'+fmtNum(oi,0)+'</td><td>'+
   (delta>0?'+':'')+fmtNum(delta,0)+'</td><td>'+fmtNum(volume,0)+'</td></tr>';
 }).join('');
 return '<details class="metric p-4"><summary class="cursor-pointer font-semibold">Vencimientos y rollover · Eurex '+esc(code)+'</summary>'+
  '<p class="text-xs text-gray-400 my-3">Cierre '+esc(latest)+(previous?' · comparación con '+esc(previous):' · esperando otro cierre comparable')+
  '. El cambio de interés abierto describe la posición agregada. El traslado efectivo entre vencimientos requiere identificar las operaciones vinculadas.</p>'+
  '<div class="overflow-auto max-h-80"><table class="w-full text-xs"><thead><tr><th>Vencimiento</th><th>OI anterior</th><th>OI último</th><th>Variación OI</th><th>Volumen último</th></tr></thead><tbody>'+
  body+'</tbody></table></div></details>';
}

const US_EXPIRY_SOURCES = {
 Cboe:'https://cdn.cboe.com/resources/options/Cboe2026OPTIONSCalendar.pdf',
 CME:'https://www.cmegroup.com/daily_bulletin/current/Section47_E_Mini_S_And_P_500_Call_Options.pdf',
 Roll:'https://www.cmegroup.com/trading/equity-index/rolldates.html'
};
const US_EXPIRY_EVENTS = [
 ['2026-11-18','Cboe','VIX','Mensual'],
 ['2026-11-20','Cboe','SPX','Mensual · liquidación AM'],
 ['2026-11-27','CME','ES','Semanal · EOW4'],
 ['2026-11-30','Cboe','SPXW','Fin de mes · liquidación PM'],
 ['2026-11-30','CME','ES','Fin de mes · opciones sobre futuros'],
 ['2026-12-04','CME','ES','Semanal · EOW1'],
 ['2026-12-11','CME','ES','Semanal · EOW2'],
 ['2026-12-14','Roll','ES','Fecha habitual de rollover de futuros'],
 ['2026-12-16','Cboe','VIX','Mensual'],
 ['2026-12-18','Cboe','SPX','Mensual · liquidación AM'],
 ['2026-12-18','CME','ES','Trimestral · futuro y opción trimestral'],
 ['2026-12-31','Cboe','SPXW','Fin de trimestre · liquidación PM'],
 ['2026-12-31','CME','ES','Fin de mes · opciones sobre futuros'],
 ['2027-01-29','CME','ES','Fin de mes · opciones sobre futuros'],
 ['2027-02-26','CME','ES','Fin de mes · opciones sobre futuros'],
 ['2027-03-15','Roll','ES','Fecha habitual de rollover de futuros'],
 ['2027-03-19','CME','ES','Trimestral · futuro y opción trimestral'],
 ['2027-03-31','CME','ES','Fin de mes · opciones sobre futuros']
];

function renderUSExpiryCalendar() {
 const today = new Date().toLocaleDateString('sv-SE',{timeZone:'America/New_York'});
 const from = new Date(Date.parse(today+'T00:00:00Z')-14*86400000).toISOString().slice(0,10);
 const events = US_EXPIRY_EVENTS.filter(([date])=>date>=from);
 const rows = events.map(([date, source, code, label]) =>
  '<tr><td>'+date+(date<today?' · pasado':'')+'</td><td>'+code+'</td><td>'+label+
  '</td><td><a class="underline" target="_blank" rel="noopener noreferrer" href="'+
  US_EXPIRY_SOURCES[source]+'">'+(source==='Roll'?'CME · calendario roll':source)+'</a></td></tr>').join('');
 return '<details class="metric p-4"><summary class="font-semibold cursor-pointer">Vencimientos clave · EE. UU.</summary>'+
  '<p class="text-xs text-gray-400 my-3">Selección verificada el 22/11/2026. Fechas de mercado. Calendario Cboe hasta diciembre de 2026 y CME hasta marzo de 2027. Para fechas diarias y cambios, consulta las listas oficiales.</p>'+
  (rows?'<div class="overflow-auto max-h-72"><table class="w-full text-xs"><thead><tr><th>Fecha</th><th>Contrato</th><th>Evento</th><th>Fuente</th></tr></thead><tbody>'+rows+'</tbody></table></div>':
    '<p class="text-xs text-gray-400">No hay eventos cubiertos en el periodo actual.</p>')+
  '<p class="text-xs mt-3"><a class="underline" href="https://www.cboe.com/available_weeklys/" target="_blank" rel="noopener noreferrer">Series listadas Cboe</a> · '+
  '<a class="underline" href="https://www.cmegroup.com/market-data/daily-bulletin.html" target="_blank" rel="noopener noreferrer">Boletín diario CME</a> · '+
  '<a class="underline" href="https://www.cmegroup.com/trading/equity-index/paceofroll/main.html" target="_blank" rel="noopener noreferrer">Seguimiento oficial del rollover de futuros</a></p></details>';
}

function renderOptionsHistory(history) {
 const openInterest = row => Number.isFinite(row?.callOi)&&Number.isFinite(row?.putOi) ? row.callOi+row.putOi : null;
 const rows = history.map((row,i)=>{
  const previous = history[i-1];
  const a=openInterest(previous), b=openInterest(row);
  const delta = row.source && previous?.source===row.source && row.expiration===previous.expiration &&
   row.date<row.expiration && a!==null && b!==null ? b-a : null;
  return '<tr><td>'+esc(row.date)+'</td><td>'+fmtNum(row.callOi,0)+'</td><td>'+fmtNum(row.putOi,0)+'</td>'+
   '<td>'+(delta>0?'+':'')+fmtNum(delta,0)+'</td><td>'+fmtNum(row.gammaFlip,2)+'</td><td>'+esc(row.source||'—')+'</td></tr>';
 }).join('');
 return '<p class="mt-4 text-xs">Variación entre capturas de la misma fuente y el mismo vencimiento. Cobertura: '+history.length+
  ' fechas capturadas.</p><div class="overflow-x-auto"><table class="w-full text-xs"><thead><tr>'+
  '<th>Fecha</th><th>Call OI</th><th>Put OI</th><th>Variación OI</th><th>Flip</th><th>Fuente</th></tr></thead><tbody>'+
  rows+'</tbody></table></div>';
}

const TRADYTICS_OPTION_LINK = 'https://tradytics.com/markets';
const TRADYTICS_DARK_LINK = 'https://tradytics.com/darkpool';
function tradyticsPanel(symbol, mode) {
 if (!['SPY','SPX','QQQ','NDX','GLD','DJX','DIA','RUT','IWM','SLV','USO','BNO','IBIT','ETHA','VIX','EWG','FEZ','IAU','AAPL','NVDA','HYG','LQD','TLT','SGOV'].includes(symbol)) return '';
 if (mode==='dark'&&!['SPY','QQQ','GLD','DIA','IWM','SLV','USO','BNO'].includes(symbol)) return '';
 const local=['localhost','127.0.0.1'].includes(location.hostname);
 const link=mode==='dark'?TRADYTICS_DARK_LINK:TRADYTICS_OPTION_LINK;
 const title=mode==='dark'?'Tradytics · bloques y concentraciones 1/5/21 sesiones':'Tradytics · cadena y exposición gamma';
 if (!local) return '<div class="metric p-3 text-xs"><b>Tradytics privado · sin conexión en esta vista</b><p class="mt-1">Se muestran las fuentes públicas indicadas en cada vencimiento. La sesión privada de Tradytics todavía no está conectada a esta web.</p><a class="source-link" href="'+link+'" target="_blank" rel="noopener">'+title+' ↗</a></div>';
 return '<details '+(mode==='options'?'open ':'')+'class="metric p-4" data-tradytics="'+symbol+'" data-tradytics-mode="'+mode+'"><summary>'+title+'</summary><p class="text-xs mt-2"><a class="source-link" href="'+link+'" target="_blank" rel="noopener">Consultar Tradytics ↗</a></p><div class="mt-2 text-sm" role="status"></div></details>';
}
function renderTradyticsOptions(data) {
 const chain=data.chain?.market;
 const chainHtml=chain?.profiles?.length?
  '<p class="text-xs mb-3">Cadena al cierre · '+esc(chain.asOf)+' · '+chain.profiles.length+' perfiles. '+(data.chain.partial?'La última fecha puede quedar paginada. ':'')+
  '<button type="button" class="source-link" data-use-tradytics>Mostrar cadena en los gráficos</button></p>':'';

 const expiry=data.gammaExpiry;
 const selectedMarket=optionMarkets(macroDatabase.__options||{}).find(m=>m.ticker===window.__optTicker);
 const selected=selectedMarket&&optionsSelectedProfile(optionSourceView(selectedMarket));
 const matchingExpiry=selected&&expiry?.rows?.find(row=>row.expiry===selected.expiration&&Number.isFinite(row.net));
 const expiryReading=matchingExpiry?'<div class="metric rounded-lg p-3 mb-3"><strong>GEX de Tradytics para el vencimiento '+esc(matchingExpiry.expiry)+'</strong><p class="mt-1">'+fmtCompactMoney(matchingExpiry.net)+' USD por movimiento del 1 %</p><p class="text-xs">Sesión '+esc(expiry.session)+' · agregado del proveedor por fecha de vencimiento.</p></div>':'';
 const split=expiry?.rows?.length?'<details class="mt-2"><summary>GEX por vencimiento · sesión '+esc(expiry.session)+'</summary><ul>'+expiry.rows.map(r=>'<li>'+esc(r.expiry)+' · '+fmtCompactMoney(r.net)+'</li>').join('')+'</ul></details>':'';
 const delta=data.delta?'<p class="text-xs">DEX de Tradytics '+fmtNum(data.delta.total,0)+' acciones · '+esc(data.delta.session)+'</p>':'';
 const guide='<details class="mb-4 text-xs"><summary>Interpretar el mapa de opciones</summary><p class="mt-2">Gamma Flip es el cruce del modelo, no una orden de compra o venta. Si los dealers están cortos de gamma, su cobertura puede amplificar movimientos en ambos sentidos; un squeeze también depende del posicionamiento, el precio y la liquidez.</p><p class="mt-2">El movimiento esperado se calcula con IV y plazo. El signo del GEX aporta contexto y no sustituye esa medida. Call/Put Wall señalan concentraciones según el criterio de cada fuente, con su fecha y vencimiento.</p></details>';
 const series=data.gammaProfile?.rows?.length?
  '<details class="metric p-3 mb-3" data-provider-gamma-profile><summary>Gamma agregado frente al precio · '+esc(data.gammaProfile.session)+'</summary><div data-provider-plot style="height:310px"></div></details>':'';
 const history=data.gammaHistory?.rows?.length?
  '<details class="metric p-3 mb-3"><summary>Histórico agregado de Tradytics · '+esc(data.gammaHistory.session)+'</summary><div class="overflow-x-auto"><table class="w-full text-xs"><thead><tr><th>Sesión</th><th>GEX</th><th>DEX</th><th>Vanna</th><th>Charm</th></tr></thead><tbody>'+
  data.gammaHistory.rows.map(r=>'<tr><td>'+esc(r.date)+'</td>'+['net_gamma_usd','net_delta','net_vanna_usd','net_charm'].map(k=>'<td>'+fmtCompactMoney(r[k])+'</td>').join('')+'</tr>').join('')+'</tbody></table></div></details>':'';
 const changes=data.gammaChanges;
 const changeBlock=changes?'<details class="metric p-3 mb-3"><summary>Cambio GEX · '+esc(changes.previousSession)+' → '+esc(changes.session)+'</summary><p class="text-xs">Agregado de Tradytics '+fmtCompactMoney(changes.change_total)+' USD por movimiento del 1 %</p><ul class="text-xs">'+changes.rows?.map(r=>'<li>'+esc(r.expiry)+' · '+fmtCompactMoney(r.change_net)+'</li>').join('')+'</ul></details>':'';
 return expiryReading+guide+chainHtml+delta+split+series+history+changeBlock+[['gamma','Todos los vencimientos'],['0dte','0DTE · histórico de la sesión']].map(([key,title])=>{
  const r=data[key];
  if (!r) return '';
  const row=(name,value)=>'<dt>'+name+'</dt><dd class="font-semibold">'+(value==null?'—':fmtNum(value,2))+'</dd>';
  const last=r.levels||{};
  const strikes=(r.rows||[]).slice().sort((a,b)=>Math.abs(b.net)-Math.abs(a.net)).slice(0,12);
  const dayNY=new Intl.DateTimeFormat('sv-SE',{timeZone:'America/New_York',year:'numeric',month:'2-digit',day:'2-digit'}).format(new Date());
  const slotLabels={open:'Apertura',midday:'Mediodía',late:'Tramo final'};
  const slots=r.intradaySlots?.length?'<div class="mt-3 overflow-x-auto"><table class="w-full text-xs"><thead><tr><th>Ventana de Nueva York</th><th>Hora del dato</th><th>GEX / 1 %</th></tr></thead><tbody>'+
    r.intradaySlots.map(row=>'<tr><td>'+esc(slotLabels[row.window]||row.window)+'</td><td>'+esc(row.time||'—')+'</td><td>'+fmtCompactMoney(row.total)+' USD</td></tr>').join('')+'</tbody></table></div>':'';
  return '<div class="rounded-xl border border-slate-700 p-4 mb-4"><h3 class="font-bold">'+title+'</h3><span class="mini-pill">'+esc(r.session)+(key==='0dte'&&r.session<dayNY?' · sesión anterior':'')+'</span>'+
   '<p class="text-xs">'+esc(r.time||'Hora de la fuente sin indicar')+' · '+esc(r.scope||'modelo de Tradytics')+' · USD por movimiento del 1 %</p>'+
   '<dl class="grid grid-cols-2 md:grid-cols-3 gap-x-6 gap-y-4 mt-4">'+row('GEX neto',r.total)+row('Gamma Flip',last.flip)+row('Call Wall',last.call_wall)+row('Put Wall',last.put_wall)+row('Max Pain',last.max_pain)+'</dl>'+
   (last.flip==null?'<p class="text-xs">Tradytics no devuelve un cruce en esta captura.</p>':'')+
   (strikes.length?'<details><summary>Strikes con mayor exposición absoluta'+(r.partial?' · página parcial':'')+'</summary><ul>'+strikes.map(s=>'<li>'+fmtNum(s.strike,2)+' · '+fmtCompactMoney(s.net)+'</li>').join('')+'</ul></details>':'')+
   slots+'<p class="text-xs">Cambios de GEX por capturas · '+[1,5,21].map(n=>n+': '+(r.history?.[n]?fmtCompactMoney(r.total-r.history[n].total):'—')).join(' · ')+'</p>'+
   '<details class="mt-3"><summary>Histórico de capturas</summary><ul>'+(r.history||[]).map(h=>'<li>'+esc(h.session)+' · GEX '+fmtCompactMoney(h.total)+' · Flip '+(h.flip==null?'—':fmtNum(h.flip,2))+'</li>').join('')+'</ul></details></div>';
 }).join('');
}
async function tradyticsOverlay(panel, windows, value) {
 const chart=panel.closest('#sec-darkpool')?.querySelector('.dp-chart-wrap.js-plotly-plot');
 if (!chart||chart.data?.[0]?.type!=='candlestick'||window.__darkPoolTicker!==panel.dataset.tradytics) return false;
 const rows=windows['levels'+value]?.rows||[];
 const shapes=(chart.layout.shapes||[]).filter(shape=>!String(shape.name||'').startsWith('Tradytics ·'));
 const session=windows['levels'+value]?.session;
 for(const row of rows.slice(0,5)) {
  shapes.push({name:'Tradytics · '+session, type:'rect', xref:'paper', x0:0, x1:1, yref:'y', y0:row.low,y1:row.high,
               fillcolor:'rgba(56,189,248,.14)',line:{width:1,color:'rgba(56,189,248,.5)'},layer:'below'});
 }
 const plotly=await __loadPlotly();
 await plotly.relayout(chart,{shapes});
 return true;
}
function renderDarkFlow(flow) {
 if(!flow?.rows?.length)return '';
 const columns=[['dark_notional_usd','Fuera de bolsa'],['exchange_notional_usd','En bolsa'],['dark_prints','Bloques fuera de bolsa']];
 const venues=new Map();
 for(const row of flow.rows)for(const [venue,value] of Object.entries(row.venues||{})) venues.set(venue,(venues.get(venue)||0)+value);
 const venueList=[...venues].sort((a,b)=>b[1]-a[1]).slice(0,8).map(([v,n])=>'<li>'+esc(v)+' · '+fmtCompactMoney(n)+' USD</li>').join('');
 return '<details class="mt-4"><summary>Actividad agregada en bloques · '+esc(flow.session)+'</summary>'+
  '<p class="text-xs mt-2">Tradytics · intervalos de 30 min · nocional negociado en USD'+(flow.partial?' · página parcial':'')+'.</p>'+
  '<div class="overflow-auto max-h-72"><table class="w-full text-xs"><thead><tr><th>Hora UTC</th>'+columns.map(([,label])=>'<th>'+label+'</th>').join('')+
  '</tr></thead><tbody>'+flow.rows.map(row=>'<tr><td>'+esc(row.time.slice(11,16))+'</td>'+columns.map(([key])=>'<td>'+fmtCompactMoney(row[key])+'</td>').join('')+'</tr>').join('')+
  '</tbody></table></div>'+(venueList?'<ul class="mt-3 text-xs">'+venueList+'</ul>':'')+'</details>';
}
function renderTradyticsLevels(data) {
 const daily=data.daily;
 const summary=daily?'<p class="text-xs">Sesión '+esc(daily.session)+' · bloques fuera de bolsa '+fmtCompactMoney(daily.dark_notional_usd)+' · en bolsa '+fmtCompactMoney(daily.exchange_notional_usd)+' · operaciones agregadas '+fmtNum(daily.prints,0)+'</p>':'';
 const history=daily?.history?.length?'<details class="mt-4"><summary>Totales guardados por sesión</summary><ul>'+daily.history.map(row=>'<li>'+esc(row.session)+' · '+fmtCompactMoney(row.dark_notional_usd)+' USD'+(Number.isFinite(row.rank)?' · puesto en 12 meses '+fmtNum(row.rank,0):'')+'</li>').join('')+'</ul></details>':'';
 const prints=data.prints;
 const tape=prints?.rows?.length?'<details class="mt-4"><summary>Operaciones fuera de bolsa · '+esc(prints.session)+(prints.partial?' · página parcial':'')+'</summary><div class="overflow-auto max-h-72"><table class="w-full text-xs"><thead><tr><th>Hora reportada UTC</th><th>Precio</th><th>Acciones</th><th>Nocional</th></tr></thead><tbody>'+
  prints.rows.map(r=>'<tr><td>'+esc(r.time)+'</td><td>'+fmtNum(r.price,2)+'</td><td>'+fmtNum(r.size,0)+'</td><td>'+fmtCompactMoney(r.notional)+'</td></tr>').join('')+
  '</tbody></table></div></details>':'';
 return summary+history+renderDarkFlow(data.darkFlow)+tape+[1,5,21].map(n=>{
  const r=data['levels'+n];
  if (!r) return '';
  const period=r.from&&r.to?esc(r.from)+' → '+esc(r.to):'Sesión solicitada '+esc(r.session);
  const peak=Math.max(1,...r.rows.map(row=>row.notional_usd));
  return '<div class="mt-4"><h3 class="font-bold">'+n+' sesiones · '+period+'</h3><div class="overflow-x-auto"><table class="w-full text-xs"><thead><tr><th>Zona USD</th><th>Nocional · perfil</th><th>Cuota del nocional</th><th>Operaciones agregadas</th><th>Distancia al cierre</th></tr></thead><tbody>'+
   r.rows.map(s=>'<tr><td>'+fmtNum(s.low,2)+'–'+fmtNum(s.high,2)+'</td><td>'+fmtCompactMoney(s.notional_usd)+'<meter class="ml-2" aria-label="Nocional relativo al mayor nivel mostrado" min="0" max="'+peak+'" value="'+s.notional_usd+'"></meter></td><td>'+(Number.isFinite(s.share)?fmtNum(s.share*100,1)+' %':'—')+'</td><td>'+fmtNum(s.prints,0)+'</td><td>'+(Number.isFinite(s.distance_pct)?fmtNum(s.distance_pct,2)+' %':'—')+'</td></tr>').join('')+
   '</tbody></table></div></div>';
 }).join('');
}
const tradyticsViews=new Map();
function readTradyticsView(symbol){
 const key=symbol+'|'+(window.__feedRevision||'');
 const current=tradyticsViews.get(key);
 if(current&&Date.now()<current.expires)return current.pending;
 const entry={expires:Date.now()+60000};
 entry.pending=fetch('/api/private-tradytics?symbol='+encodeURIComponent(symbol),
    {mode:'same-origin',cache:'no-store',signal:AbortSignal.timeout(60000)})
  .then(response=>{if(!response.ok)throw Error();return response.json();})
  .then(value=>{entry.expires=Date.now()+120000;return value;})
  .catch(error=>{tradyticsViews.delete(key);throw error;});
 if(tradyticsViews.size>=35)tradyticsViews.delete(tradyticsViews.keys().next().value);
 tradyticsViews.set(key,entry);
 return entry.pending;
}
document.addEventListener?.('toggle',async event=>{
 const panel=event.target;
 if (!panel.open||!panel.dataset?.tradytics||panel.dataset.loading) return;
 const target=panel.querySelector('[role=status]');
 panel.dataset.loading='1';
 try {
  const {configured,data}=await readTradyticsView(panel.dataset.tradytics);
  if(!panel.isConnected)return;
  const html=panel.dataset.tradyticsMode==='dark'?renderTradyticsLevels(data):renderTradyticsOptions(data);
  if (html) {
   const summary=panel.closest('#sec-options')?.querySelector('[data-aggregate-reading]');
   const aggregate=data.gamma;
   const aggregateFlip=aggregate?.levels?.flip;
   const levels=aggregate?.levels||{};
   const expiry=panel.closest('#sec-options')?.querySelector('[aria-label="Vencimiento opciones"]')?.value?.split(':').pop();
   const expiryGex=data.gammaExpiry?.rows?.find(row=>row.expiry===expiry&&Number.isFinite(row.net));
   if(summary&&!aggregate){
    summary.hidden=false;
    summary.textContent=configured?'Tradytics · sin captura agregada para este instrumento.':'Tradytics · credencial local sin configurar.';
   }
   if(summary&&aggregate&&Number.isFinite(aggregate.total)){
    summary.hidden=false;
    const metrics=[['GEX / 1 %',fmtCompactMoney(aggregate.total)+' USD'],
     ['Gamma Flip',aggregateFlip>0?fmtNum(aggregateFlip,2):'Sin nivel publicado'],
     ['Call Wall',levels.call_wall>0?fmtNum(levels.call_wall,2):null],
     ['Put Wall',levels.put_wall>0?fmtNum(levels.put_wall,2):null]];
    summary.innerHTML='<strong>Tradytics · todos los vencimientos · '+esc(aggregate.session)+'</strong>'+
     '<span class="block mt-1">Lectura agregada del proveedor. Se muestra aparte del vencimiento seleccionado.</span>'+
     '<dl class="grid grid-cols-2 md:grid-cols-4 mt-2 gap-3">'+metrics.filter(([,v])=>v).map(([k,v])=>
       '<div><dt>'+k+'</dt><dd class="font-bold text-base">'+esc(v)+'</dd></div>').join('')+'</dl>'+
     (expiryGex?'<span class="block mt-2">GEX por fecha · '+esc(expiry)+' · todas las clases · '+fmtCompactMoney(expiryGex.net)+' USD / 1 % · sesión '+esc(data.gammaExpiry.session)+'</span>':'');
   }
   panel.__gammaProfile=data.gammaProfile;
   target.innerHTML=html;
   if(data.chain?.market){
    const chain=data.chain.market;
    const signature=data.chain.capturedAt+'|'+chain.profiles.map(p=>[p.referencePriceObservedAt,p.underlyingClose,p.gammaFlip,p.gammaNet].join(':')).join('|');
    if(window.__privateOptionVersions?.[chain.ticker]!==signature){
     (window.__privateOptionChains??={})[chain.ticker]=chain;
     (window.__privateOptionVersions??={})[chain.ticker]=signature;
     // Render the provider picker even when the private chain only covers a different expiry.
     if(panel.dataset.tradyticsMode==='options'&&chain.ticker===window.__optTicker){renderContent();return;}
    }
   }
   const showChain=target.querySelector('[data-use-tradytics]');
   if(showChain) showChain.addEventListener('click',()=>{
    const chain=data.chain.market;
    (window.__privateOptionChains??={})[chain.ticker]=chain;
    (window.__optSources??={})[chain.ticker]=chain.source;
    renderContent();
   });
   if (panel.dataset.tradyticsMode==='dark'&&[1,5,21].some(n=>data['levels'+n]?.rows?.length)) {
    const chooser=document.createElement('label');
    chooser.textContent='Zonas Tradytics en las velas ';
    const select=document.createElement('select');
    select.setAttribute('aria-label','Zonas Tradytics en las velas');
    select.innerHTML='<option value="">Ocultas</option>'+[1,5,21].filter(n=>data['levels'+n]?.rows?.length).map(n=>'<option value="'+n+'">'+n+' sesiones</option>').join('');
    const note=document.createElement('small');
    select.onchange=async()=>{
     try {
      const shown=await tradyticsOverlay(panel,data,select.value);
      note.textContent=shown?(select.value?' · Bandas agregadas de la sesión '+data['levels'+select.value].session:''):' · Selecciona una vista con velas.';
     } catch (_) {note.textContent=' · No se pudo superponer.';}
    };
    chooser.append(select,note);
    target.prepend(chooser);
   }
  } else {
   target.textContent=configured?'Sin captura válida de Tradytics para este activo.':'El servicio local necesita la clave de Tradytics para recopilar datos.';
   const summary=panel.closest('#sec-options')?.querySelector('[data-aggregate-reading]');
   if(summary){summary.hidden=false;summary.textContent=target.textContent;}
  }
 } catch (_) {
  target.textContent='Servicio privado de Tradytics temporalmente inaccesible.';
  const summary=panel.closest('#sec-options')?.querySelector('[data-aggregate-reading]');
  if(summary){summary.hidden=false;summary.textContent=target.textContent;}
 } finally {
  delete panel.dataset.loading;
 }
},true);

document.addEventListener?.('toggle',async event=>{
 const detail=event.target;
 if(!detail.open||!detail.hasAttribute?.('data-provider-gamma-profile'))return;
 const host=detail.querySelector('[data-provider-plot]');
 const profile=detail.closest('[data-tradytics]')?.__gammaProfile;
 if(!host||host.dataset.ready||!profile?.rows?.length)return;
 host.dataset.ready='1';
 try{
  const P=await __loadPlotly();
  if(!host.isConnected)return;
  const x=profile.rows.map(row=>row.price);
  await P.newPlot(host,[['Todo','all_expiries_usd','#38bdf8'],
   ['≤ '+(profile.nearTermDays??6)+' días','near_term_usd','#fbbf24']].map(([name,key,color])=>
    ({x,y:profile.rows.map(row=>row[key]),type:'scatter',mode:'lines',name,line:{color}})),
    {margin:{l:65,r:18,t:12,b:42},paper_bgcolor:'transparent',plot_bgcolor:'transparent',
     font:{color:v7Palette().ink},xaxis:{title:'Precio hipotético'},yaxis:{title:'USD / 1 %'},hovermode:'x unified'},
    {responsive:true,displaylogo:false,scrollZoom:true});
 }catch(_){host.textContent='Perfil gráfico temporalmente inaccesible.';delete host.dataset.ready;}
},true);

function optionObservedVolatility(m,p){
 if(p.priceBasis==='futures')return '';
 const prices=macroDatabase.__darkPoolPrints?.assets?.[m.ticker]?.ohlcTimeframes||{};
 const asOf=Date.parse(p.referencePriceObservedAt||p.valuationAt||p.observedAt||m.asOf);
 const daily=(prices['1d']?.candles||[]).filter(row=>Number.isFinite(row.close)&&row.close>0&&row.ts*1000<=asOf)
  .sort((a,b)=>a.ts-b.ts).slice(-22);
 const iv=Number.isFinite(p.ivAtm)?p.ivAtm:null;
 const realized=daily.length===22?daily.slice(1).map((row,i)=>Math.log(row.close/daily[i].close)):[];
 let comparison='';
 if(realized.length){
  const mean=realized.reduce((a,b)=>a+b,0)/realized.length;
  const annual=['BTC','ETH'].includes(m.ticker)?365:252;
  const vol=100*Math.sqrt(annual*realized.reduce((a,b)=>a+(b-mean)**2,0)/(realized.length-1));
  comparison='<p class="text-xs">Realizada · 21 retornos '+fmtNum(vol,2)+' % anualizada · último cierre '+new Date(daily.at(-1).ts*1000).toISOString().slice(0,10)+(iv!=null?' · implícita '+fmtNum(iv,2)+' %':'')+'</p>';
 }
 const current=(prices['1h']?.candles||[]).filter(row=>Number.isFinite(row.close)&&row.close>0&&row.ts*1000>asOf)
  .sort((a,b)=>b.ts-a.ts)[0];
 const anchor=p.expectedRanges?.horizons.find(row=>row.horizon==='1D');
 if(!current||!anchor||Date.now()-current.ts*1000>6*3600000)return comparison;
 const vol=anchor.ivPct/100;
 const move=current.close*vol/Math.sqrt(anchor.annualPeriods);
 return comparison+'<p class="text-xs mt-2">Rango 1σ recalculado con la última vela: '+fmtNum(current.close-move,2)+' — '+fmtNum(current.close+move,2)+
  ' · '+new Date(current.ts*1000).toISOString()+' · IV de la captura '+esc(p.expectedRanges.asOf)+'.</p>';
}

function dataProvenance(rows) {
 const states={processed:'Actualizado',partial:'Cobertura parcial',retained:'Último válido conservado',
  cached:'En caché',unchanged:'Sin observación nueva',unavailable:'Sin datos verificables',
  unchanged_or_unavailable:'Sin cambio verificado',authorization_required:'Requiere autorización'};
 const stamp=value=>value&&String(value).length>10&&Number.isFinite(Date.parse(value))
  ? new Intl.DateTimeFormat('es-ES',{dateStyle:'short',timeStyle:'short',timeZone:'Europe/Madrid'}).format(new Date(value))+' Madrid'
  : value||'—';
 return '<details class="metric p-3 mt-3 text-xs" data-data-provenance><summary>Vigencia y fuentes</summary><div class="overflow-auto"><table class="mt-2 w-full text-left"><thead><tr><th>Dato</th><th>Fuente</th><th>Fecha efectiva</th><th>Última consulta</th><th>Estado · retraso</th></tr></thead><tbody>'+rows.map(row=>{
  const health=macroDatabase.__sourceHealth?.[row.channel]||{};
  const delay=Number.isFinite(row.delay)?row.delay+' min':row.delay||'retraso no informado';
  return '<tr class="border-t border-slate-700/40">'+[row.label,row.source||'—',stamp(row.observed),stamp(row.checked||health.checkedAt),[row.state||states[health.status],delay].filter(Boolean).join(' · ')].map(value=>'<td class="py-1.5 pr-3">'+esc(value)+'</td>').join('')+'</tr>';
 }).join('')+'</tbody></table></div></details>';
}

function optionQuantPanel(m, p) {
 const range=p.expectedRanges, straddle=p.atmStraddle;
 const number=Number.isFinite;
 const spot=range?.reference??p.underlyingClose??p.spot??m.spot;
 const daily=range?.horizons.find(row=>row.horizon==='1D');
 const band=daily?.bands.find(value=>value.sigma===1);
 const net=p.gammaNet;
 const regime=number(net)?(net<0?'Negativo':net>0?'Positivo':'Equilibrado'):'Sin dato';
 const tone=number(net)?(net<0?'text-rose-300':net>0?'text-emerald-300':''):'';
 const units=p.gexUnit||(p.gexCurrency||'USD')+' / movimiento del 1 %';
 const ivMethodLabels={provider:'IV de proveedor',contract_iv:'IV de la cadena',midpoint_model:'IV recuperada del bid/ask',estimated_strike_interpolation:'IV estimada entre strikes'};
 const ivDescription=(p.ivAtmMethod||'').split(' + ').filter(Boolean).map(method=>ivMethodLabels[method]||method).join(' · ');
 const methods={exact:'IV del vencimiento',total_variance_interpolation:'IV por interpolación de varianza',selected_expiry_proxy:'IV del vencimiento como aproximación'};
 const rangeValue=band?'±'+fmtNum(band.move,2)+' · '+fmtNum(band.movePct,2)+' %':'—';
 const rangeDetail=band?fmtNum(band.lower,2)+' a '+fmtNum(band.upper,2)+' · '+methods[daily.ivBasis]:'IV y referencia compatibles pendientes';
 const stat=(title,value,detail='',color='',level=null)=>'<div class="rounded-lg border border-slate-700/70 p-3"'+
  (level!==null?' data-option-level="'+esc(title)+'" data-option-value="'+level+'"':'')+'><dt class="text-xs text-gray-400">'+title+'</dt><dd class="mt-1 text-lg font-bold tabular-nums '+color+'">'+value+'</dd>'+(detail?'<dd class="mt-1 text-xs text-gray-400">'+detail+'</dd>':'')+'</div>';
 const priceLevel=(label,value,fallback='')=>{
  if(!number(value)||value<=0)return stat(label,'—',fallback);
  if(!number(spot)||spot<=0)return stat(label,fmtNum(value,2),'','',value);
  const difference=value-spot;
  const pct=(difference>=0?'+':'')+fmtNum(difference/spot*100,2)+' % respecto a la referencia';
  const scale=band?.move>0?' · '+fmtNum(Math.abs(difference)/band.move,2)+'× el rango 1D':'';
  return stat(label,fmtNum(value,2),pct+scale,'',value);
 };
 const flipStatus=String(p.gammaFlipStatus||'');
 const missingFlip=flipStatus.startsWith('No sign change')?(flipStatus.includes('30%')?'Sin cruce dentro de ±30 % de la referencia':'Sin cruce en el tramo modelado'):
  (Number.isFinite(p.gammaFlipCoveragePct)?fmtNum(p.gammaFlipCoveragePct,1)+' % del OI con IV utilizable. ':'')+
  esc(flipStatus&&flipStatus!=='Insufficient data'?flipStatus:'Faltan datos para calcular el cruce');
 const partial=p.partialGamma?.gammaNet!=null?'<p class="text-xs mt-3">GEX de la fracción calculable '+fmtCompactMoney(p.partialGamma.gammaNet)+' · '+fmtNum(p.partialGamma.gammaOiCoveragePct,1)+' % del OI informado. '+esc(p.partialGamma.reason)+'.</p>':'';
 const walls=[
  p.callWallOi>0?['Call Wall · OI',p.callWallOi]:['Call Wall · modelo',p.callWall],
  p.putWallOi>0?['Put Wall · OI',p.putWallOi]:['Put Wall · modelo',p.putWall],
 ];
 const convention=({NDX:'AM',NDXP:'PM',SPX:'AM',SPXW:'PM'})[p.contractCode];
 const expiry=p.contractCode?p.contractCode+(convention?' · '+convention:'')+' · '+p.expiration:p.expiration;
 const timestamp=range?.asOf||p.valuationAt||p.observedAt||m.asOf||'—';
 const source=p.source||range?.source||m.source||'—';
 const observed=p.observedAt||(p.settlementModel?m.asOf:null);
 const chainSource=p.source||m.source||'';
 const channel=/eurex/i.test(chainSource)?'EUREX':/tradytics/i.test(chainSource)?null:'OPTIONS';
 const status=p.retainedProfile||m.retainedChain?'Último válido conservado':null;
 const chainStamp={source:chainSource,observed,channel,checked:m.fetchedAt,delay:m.delayMinutes,state:status};
 const provenance=dataProvenance([
  {...chainStamp,label:'OI y volumen de la cadena'},
  {...chainStamp,label:'IV ATM',state:status||(!number(p.ivAtm)?'Sin IV utilizable':null)},
  {...chainStamp,label:'GEX y Gamma Flip · modelo',observed:p.referencePriceObservedAt||observed,
   state:status||(number(net)?'Modelado':p.partialGamma?'Modelo parcial':'Sin datos para el modelo')},
  {label:'Movimiento esperado · modelo',source:range?.source||chainSource,observed:range?.asOf,
   checked:m.fetchedAt,channel,delay:m.delayMinutes,state:status||(range?'Modelado':'Sin IV y referencia compatibles')},
 ]);
 const stats='<p class="mb-3 text-xs text-gray-400">'+esc(expiry)+' · '+esc(source)+' · '+esc(timestamp)+(p.referencePriceObservedAt?' · Modelo con cierre de la misma sesión':'')+(number(spot)&&spot>0?' · Referencia '+fmtNum(spot,2):'')+'</p>'+
  '<dl class="grid grid-cols-2 gap-3 lg:grid-cols-3">'+
  stat('Movimiento esperado 1D · 1σ',rangeValue,rangeDetail)+
  stat('IV ATM del vencimiento',number(p.ivAtm)&&p.ivAtm>0?fmtNum(p.ivAtm,2)+' %':'—',esc(ivDescription||'Volatilidad anualizada'))+
  stat('GEX neto modelado',fmtCompactMoney(net),esc(regime)+(number(net)?' · '+esc(units):''),tone)+
  priceLevel('Gamma Flip',p.gammaFlip??p.zeroGamma,missingFlip)+walls.map(([label,value])=>priceLevel(label,value)).join('')+priceLevel('Max Pain',p.maxPain)+'</dl>'+provenance;
 const contributions=number(p.gammaPositive)&&number(p.gammaNegative)?
  '<p class="mt-3 text-xs text-gray-400">GEX positivo '+fmtCompactMoney(p.gammaPositive)+' · GEX negativo '+fmtCompactMoney(p.gammaNegative)+' · '+esc(units)+'</p>':'';
 const interpretation=net<0&&number(net)?
  'La gamma negativa puede amplificar movimientos en ambos sentidos si la cobertura del modelo representa el flujo real.':
  net>0&&number(net)?'La cobertura asociada a gamma positiva puede amortiguar movimientos si predomina ese flujo.':'El régimen gamma queda pendiente de una estimación con cobertura suficiente.';
 const guidance='<p class="mt-3 text-xs text-gray-400">'+interpretation+' El rango usa IV y plazo. El múltiplo indica la distancia del nivel respecto al movimiento de 1σ, sin incorporar el GEX al cálculo.</p>';
 const table=range?'<div class="overflow-x-auto mt-3"><table class="w-full text-xs"><thead><tr><th>Horizonte</th><th>IV utilizada</th><th>1σ</th><th>2σ</th><th>3σ</th></tr></thead><tbody>'+
  range.horizons.map(row=>'<tr><th scope="row" class="py-2">'+esc(row.horizon)+'</th><td>'+fmtNum(row.ivPct,2)+' % · '+esc(methods[row.ivBasis]||row.ivBasis)+'<br>'+esc(row.ivExpiries.join(' / '))+'</td>'+
  row.bands.map(b=>'<td class="py-2 px-2 whitespace-nowrap">'+fmtNum(b.lower,2)+' — '+fmtNum(b.upper,2)+'<br>±'+fmtNum(b.move,2)+' / '+fmtNum(b.movePct,2)+' %</td>').join('')+'</tr>').join('')+'</tbody></table></div>'+
  '<p class="text-xs mt-2">Referencia '+fmtNum(range.reference,2)+' · '+esc(range.asOf)+' · '+esc(range.source)+' · '+(p.referencePriceObservedAt?'cierre de referencia':range.anchor==='settlement_snapshot'?'cierre de liquidación':'estimación de la captura')+'. '+(range.horizons[0]?.annualPeriods===365?'1/7/30 días naturales.':'1/5/21 sesiones, base 252.')+' Vencimiento en ACT/365. Las bandas aritméticas son escenarios de IV.</p>':'<p class="text-xs mt-2">'+esc(p.expectedRangeReason||p.expectedRangeUnavailable||p.referencePriceStatus||'Rango por IV sin entradas verificables para esta captura.')+'</p>';
 const premium=straddle?'<p class="text-xs mt-2">Straddle ATM · strike '+fmtNum(straddle.strike,2)+' · prima media '+fmtNum(straddle.premium,2)+' ('+fmtNum(straddle.premiumPct,2)+' %) · equilibrio teórico '+fmtNum(straddle.lower,2)+' — '+fmtNum(straddle.upper,2)+'.</p>':'';
 const advanced=[['DEX',p.dexProxy],['Vanna',p.vannaProxy],['Charm',p.charm],['Vega ATM',p.atmVega],['Skew 25Δ · puntos de IV',p.riskReversal25d]]
  .filter(([,v])=>Number.isFinite(v));
 const greekDetails=optionWorkspaceView()!=='map'&&advanced.length?'<details class="mt-3"><summary>Griegas y skew</summary><ul class="text-xs">'+
  advanced.map(([label,value])=>'<li>'+label+' · '+fmtCompactMoney(value)+'</li>').join('')+'</ul><p class="text-xs">Estimaciones del vencimiento. Véanse método y unidades en Datos y calidad.</p></details>':'';
 const scenario=p.gammaScenario?.length?'<details class="mt-3" data-gamma-scenario><summary>Gamma frente al precio hipotético · '+p.gammaScenario.length+' escenarios</summary><div data-gamma-plot style="height:300px" aria-label="Gamma modelada frente al precio hipotético"></div></details>':'';
 return '<article class="metric rounded-xl p-4" aria-label="Mapa del vencimiento seleccionado"><h2 class="font-bold mb-2">Rango esperado y niveles de opciones</h2>'+stats+contributions+partial+guidance+(optionWorkspaceView()==='volatility'?optionObservedVolatility(m,p):'')+
  '<details class="mt-3"><summary>Fórmula, rangos por horizonte y straddle</summary><p class="text-xs mt-2">Movimiento 1σ = precio de referencia × IV anualizada × √(plazo en años).</p>'+table+premium+'</details>'+greekDetails+scenario+'</article>';
}

document.addEventListener?.('toggle',async event=>{
 const panel=event.target;
 if (!panel.open||!panel.hasAttribute?.('data-gamma-scenario')) return;
 const host=panel.querySelector('[data-gamma-plot]');
 if (!host||host.dataset.ready) return;
 const market=optionMarkets(macroDatabase.__options||{}).find(m=>m.ticker===window.__optTicker);
 const profile=market&&optionsSelectedProfile(optionSourceView(market));
 const data=profile?.gammaScenario;
 if (!data?.length) return;
 host.dataset.ready='1';
 try {
  const plotly=await __loadPlotly();
  const theme=v7Palette();
  const x=data.map(row=>row.price),y=data.map(row=>row.gex);
  await plotly.newPlot(host,[{x,y,type:'scatter',mode:'lines',name:'GEX modelado',line:{color:'#38bdf8'},hovertemplate:'Spot %{x:.2f}<br>GEX %{y:,.0f}<extra></extra>'}],
   {margin:{l:65,r:18,t:12,b:42},font:{color:theme.ink},paper_bgcolor:'transparent',plot_bgcolor:'transparent',
    xaxis:{title:'Precio hipotético',gridcolor:theme.grid},yaxis:{title:(profile.gexCurrency||'USD')+' / 1 %',zeroline:true,gridcolor:theme.grid}},
   {responsive:true,displaylogo:false});
 } catch (_) {
  host.dataset.ready='';
  host.textContent='Perfil gráfico temporalmente inaccesible.';
 }
},true);

document.addEventListener?.('toggle',async event=>{
 const panel=event.target;
 if(!panel.open||!panel.hasAttribute?.('data-private-futures'))return;
 const target=panel.querySelector('[role=status]');
 try {
  const request=await fetch('/api/private-futures-options',{mode:'same-origin',cache:'no-store'});
  if(!request.ok)throw Error();
  const result=await request.json();
  window.__authorizedFutures=result.markets;
  target.innerHTML='<p>'+esc(result.status)+'</p>'+result.markets.map((m,i)=>
   '<button class="source-link mr-3" data-future-index="'+i+'">'+esc(m.name)+'</button>').join('');
  target.querySelectorAll('[data-future-index]').forEach(button=>button.addEventListener('click',()=>{
   const market=result.markets[Number(button.dataset.futureIndex)];
   window.__optTicker=market.ticker;
   window.__optFamily=market.family;
   renderContent();
  }));
 } catch (_) {
  target.textContent='Servicio de archivos autorizados temporalmente inaccesible.';
 }
},true);

function optionOfficialMarks(profile){
 const available=(profile.strikeMap||[]).filter(row=>Number.isFinite(row.callSettlement)||Number.isFinite(row.putSettlement));
 if(!available.length)return '';
 const price=(v,d)=>Number.isFinite(v)?fmtNum(v,d):'—';
 return '<details class="metric p-4"><summary>Liquidaciones Eurex por strike · '+esc(profile.expiration)+'</summary>'+
  '<p class="text-xs my-2">Clase '+esc(profile.contractCode)+' · sesión '+esc(profile.observedAt)+
  ' · serie estándar. Son precios de liquidación publicados. Cuando el ejercicio americano exige más datos, la IV y el GEX quedan pendientes.</p>'+
  '<div class="overflow-auto max-h-96"><table class="w-full text-xs"><thead><tr><th>Strike</th><th>Liquidación call</th><th>Liquidación put</th><th>OI call</th><th>OI put</th><th>Vol. call</th><th>Vol. put</th></tr></thead><tbody>'+
  available.map(row=>'<tr><th scope="row">'+price(row.strike,2)+'</th>'+
   ['callSettlement','putSettlement','callOi','putOi','callVolume','putVolume'].map((key,i)=>'<td>'+price(row[key],i<2?3:0)+'</td>').join('')+'</tr>').join('')+'</tbody></table></div></details>';
}
const v7Options=renderOptionsSection;
renderOptionsSection=function(){
 const html=v7Options(),o=macroDatabase.__options||{},m=optionSourceView(optionMarkets(o).find(x=>x.ticker===window.__optTicker)||{}),p=optionsSelectedProfile(m)||{};
 const roots=(p.gammaFlipRoots||[]).map(x=>fmtNum(x,2)).join(' · '),model=p.gammaFlipModel;
 const coverage = p.gammaFlipCoveragePct;
 const sm=p.settlementModel;
 const referenceNote=p.referencePriceObservedAt?'<p class="metric p-3 text-xs">Modelo propio con cierre de referencia '+esc(p.referencePriceSource)+' · '+esc(p.referencePriceObservedAt)+'. '+esc(p.modelScope)+'</p>':'';
 const exsaSources=sm?.contractUrl&&sm?.dividendUrl?
  '<p class="text-xs mt-2"><a class="underline" href="'+esc(sm.contractUrl)+'" target="_blank" rel="noopener noreferrer">Contrato EXSA en Eurex</a> · '+
  '<a class="underline" href="'+esc(sm.dividendUrl)+'" target="_blank" rel="noopener noreferrer">Calendario de distribuciones de iShares</a></p>':'';
 const settlementNotice=sm?'<div class="metric p-4 border border-amber-700/60"><b>Europa · '+esc(p.contractCode||'')+' · '+(sm.status==='derived'?'modelo diario de liquidación':Number.isFinite(p.ivAtm)?'IV de liquidación disponible · GEX sin dato':'modelo no disponible')+'</b><p class="text-sm text-gray-300 mt-2">'+(sm.status==='derived'?'GEX y Gamma Flip son estimaciones a fecha '+esc(p.observedAt)+', en '+esc(p.gexUnit||'EUR')+'. IV derivada de precios de liquidación, no griegas publicadas por Eurex. No son niveles intradía.':esc(sm.reason||p.gammaFlipStatus||'Faltan entradas verificables'))+'</p>'+(sm.status==='derived'?'<details class="mt-2 text-xs text-gray-400"><summary>Calidad y supuestos del cálculo</summary><p class="mt-2">'+esc(sm.method)+' · Cobertura OI '+fmtNum(sm.oiCoveragePct,1)+'% · '+sm.pairedStrikes+' pares call/put. Error de paridad '+fmtNum(sm.parityRmse,4)+' puntos. Multiplicador '+sm.multiplier+' EUR/punto.</p><p>Forward ajustado '+fmtNum(sm.forward,2)+' · descuento '+fmtNum(sm.discountFactor,6)+'. Tipos y carry implícitos en los precios; no expectativas oficiales del banco central. OI e IV por strike constantes, calls positivas y puts negativas como hipótesis; no posiciones observadas de dealers. ACT/365 por fechas; sin valoración intradía.</p></details>':'')+'</div>':'';
 const flipNote = p.gammaSample?.partial && Number.isFinite(coverage)
  ? `<p class="text-xs text-amber-300">Gamma Flip modelado sobre muestra parcial · ${fmtNum(coverage,1)}% del OI informado. Cobertura cerca del precio ${fmtNum(p.gammaSample.nearSpotOiCoveragePct,1)}%. Consulta la sensibilidad en Datos y modelo.</p>`
  : '';
 const history=optionHistoryRows(m,p).slice(-21);
 const details='<details class="metric p-4 mt-4"><summary class="cursor-pointer text-sm font-bold">Datos, modelo y evolución · '+esc(p.expiration||'sin vencimiento')+'</summary><div class="grid md:grid-cols-2 gap-4 mt-4 text-sm"><div><b>Gamma Flip</b><p>'+esc(p.gammaFlipStatus||'No calculable con este snapshot')+'</p><p>Cobertura OI con IV: '+fmtNum(p.gammaFlipCoveragePct,1)+'%. Cruces: '+esc(roots||'ninguno calculable')+'.</p><p>'+esc(model?.method||'Sin modelo revalorado disponible')+'</p><p>Supuestos: r='+fmtNum(model?.rate,3)+'; q='+fmtNum(model?.dividendYield,3)+'. OI fijo, IV por strike constante; exposición estimada.</p><p>Sensibilidad: '+esc(p.gammaFlipSensitivity?JSON.stringify(p.gammaFlipSensitivity):'no disponible')+'</p></div><div><b>Put/Call y Max Pain</b><p>OI: '+fmtNum(p.putCallOi,2)+' · Volumen: '+fmtNum(p.putCallVolume,2)+'. Mismo vencimiento; no son señales automáticas de compra/venta.</p><p>Max Pain minimiza el pago intrínseco agregado del OI observado. Walls OI son concentraciones de contratos; GEX aplica gamma y un supuesto de signo.</p><p>IV ATM es la volatilidad del activo y vencimiento seleccionados, no el VIX. Datos: '+esc(m.asOf||'sin fecha')+' · '+esc(m.source||'sin fuente')+'</p></div></div>'+renderOptionsHistory(history)+'</details>';
 const tabs=['localhost','127.0.0.1'].includes(location.hostname)?
  '<details data-private-futures class="metric p-4"><summary>Futuros · cadenas autorizadas locales</summary><div role="status" class="text-xs mt-2"></div></details>':'';
 const djx=(o.markets||[]).find(x=>x.ticker==='DJX'),rawDow=djx?.referenceIndex?.price;
 const dowValue=rawDow??(Number.isFinite(djx?.spot)?djx.spot*100:null);
 const dow=['DJX','DIA'].includes(window.__optTicker)?'<div class="metric p-4"><div class="flex flex-wrap gap-3 justify-between"><b>Dow Jones · DJIA / DJI</b><span>'+fmtNum(dowValue,2)+' puntos</span></div><p class="text-sm text-gray-400 mt-2">'+(rawDow!=null?'Precio del índice de referencia · '+esc(djx.referenceIndex.source):'Equivalente del índice calculado como DJX × 100')+' · '+esc(djx?.asOf||'sin fecha')+'</p><p class="text-xs text-gray-400 mt-2">DJX / DJXW: opciones sobre 1/100 del DJIA; multiplicador 100 USD por punto. DIA: ETF con precio y cadena propios. Los strikes y el OI se interpretan en la escala del instrumento seleccionado.</p></div>':'';
 const rollover=renderEurexRollover(o.eurexExpiryHistory?.[p.contractCode],p.contractCode);
 const calendar=renderUSExpiryCalendar();
 const view=optionWorkspaceView(), map=p.expiration&&(view==='map'||view==='volatility'||view==='exposure')?optionQuantPanel(m,p):'';
 const djxMarks=m.ticker==='DJX'?'<p class="text-xs"><a class="source-link" href="https://www.cboe.com/markets/us/options/market-statistics/product-data/proprietary-index-marking-prices" target="_blank" rel="noopener noreferrer">Cboe · referencia de cierre DJX/DJXW ↗</a></p>':'';
 const references=dow+djxMarks+(view==='data'?tabs+referenceNote+settlementNotice+exsaSources+rollover+calendar+optionOfficialMarks(p):'');
 const panel=tradyticsPanel(m.ticker,'options');
 const separate=view==='map'&&panel&&['localhost','127.0.0.1'].includes(location.hostname)?'<div data-aggregate-reading class="metric p-3 text-xs" role="status">Consultando la caché local de Tradytics…</div>':'';
 const previous=view==='map'&&p.expiration&&!Number.isFinite(p.gammaNet)?historicalGammaNote(m,p):'';
 return html.replace('<!--options-map-->',map+previous+separate+references+(view==='exposure'||view==='data'?panel:'<div hidden>'+panel+'</div>'))
  .replace('</div></section>',flipNote+details+'</div></section>');
};

function v7CboePrints(text) {
 const lines = text.replace(/^\uFEFF/,'').split(/\r?\n/);
 const fields = lines.shift().split(',').map(s=>s.trim());
 const required = ['Trading Date Time','Publication Date Time','Trade ID','Symbol','Price',
  'Price Currency','Price Notation','Executed Shares','Execution Venue','Market Mechanism',
  'Modification Indicator','Deferral Or Enrichment Type'];
 if (required.some(name=>!fields.includes(name))) throw new Error('El CSV carece de campos del formato posnegociación Cboe.');
 const positions = Object.fromEntries(required.map(field=>[field,fields.indexOf(field)]));
 const valid = new Map();
 const cancelled = new Set();
 for (const line of lines) {
  if (!line.includes('DE0002635307')) continue;
  const cells = line.split(',');
  const value = field=>cells[positions[field]]?.trim();
  if (cells.length!==fields.length || value('Symbol')!=='DE0002635307' || value('Price Currency')!=='EUR') continue;
  const time = value('Trading Date Time'), published = value('Publication Date Time');
  const id = value('Trade ID'), venue=value('Execution Venue');
  const utc=s=>/^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d+)?Z$/.test(s||'')&&Number.isFinite(Date.parse(s));
  if (!utc(time) || !utc(published) || Date.parse(published)<Date.parse(time) ||
      !/^[0-9A-Z]+$/.test(id||'') || !/^[A-Z0-9]{4}$/.test(venue||'')) continue;
  const key = venue+'|'+published.slice(0,10)+'|'+id;
  if (value('Modification Indicator')) {
   cancelled.add(key);
   continue;
  }
  if (value('Price Notation')!=='MONE' || value('Deferral Or Enrichment Type')) continue;
  const price = Number(value('Price')), size = Number(value('Executed Shares'));
  if (!(Number.isFinite(price)&&price>0&&Number.isSafeInteger(size)&&size>0)) continue;
  const mechanism = value('Market Mechanism');
  valid.set(key,{time,published,venue,price,size,
   category:mechanism==='DB'?'Libro oscuro':mechanism==='OB'?'Fuera de libro':'Mecanismo '+(mechanism||'sin dato')});
 }
 return [...valid].filter(([key])=>!cancelled.has(key)).map(([, row])=>row).sort((a,b)=>b.time.localeCompare(a.time));
}

async function v7LoadCboePrints(input) {
 const file = input.files[0];
 if (!file) return;
 const panel = input.closest('details');
 const status = panel.querySelector('[role=status]');
 const body = panel.querySelector('tbody');
 const graph = panel.querySelector('.europe-print-plot');
 input.disabled = true;
 try {
  if (file.size>32*1024*1024) throw new Error('Usa un archivo por minuto u hora de hasta 32 MB.');
  const rows = v7CboePrints(await file.text());
  const displayed = rows.slice(0,200);
  body.innerHTML = displayed.map(p=>'<tr><td>'+esc(p.time)+'</td><td>'+fmtNum(p.price,4)+
   '</td><td>'+fmtNum(p.size,0)+'</td><td>'+esc(p.venue)+' · '+esc(p.category)+'</td></tr>').join('');
  const price = macroDatabase.__darkPoolPrints?.europePrice;
  const candles = price?.ohlc || [];
  const byDay = new Map(candles.map(c=>[new Date(c.ts*1000).toISOString().slice(0,10),c]));
  const plotted = displayed.filter(p=>byDay.has(p.time.slice(0,10)));
  status.textContent = rows.length+' operaciones individuales de EXSA en EUR en este archivo. '+
   (rows.length>displayed.length?'Mostrando las '+displayed.length+' más recientes. ':'')+
   plotted.length+' coinciden con una vela diaria de EXSA.DE. Cobertura limitada al archivo.';
  graph.hidden = !plotted.length;
  if (!plotted.length) return;
  const P=await __loadPlotly();
  const dates = candles.map(c=>new Date(c.ts*1000));
  P.react(graph,[
   {type:'candlestick',name:'EXSA.DE · Yahoo Finance',x:dates,open:candles.map(c=>c.open),
    high:candles.map(c=>c.high),low:candles.map(c=>c.low),close:candles.map(c=>c.close)},
   {type:'scatter',mode:'markers',name:'Cboe Europe',
    x:plotted.map(p=>new Date(byDay.get(p.time.slice(0,10)).ts*1000)),
    y:plotted.map(p=>p.price),marker:{size:8,color:'#38bdf8',line:{color:'#0f172a',width:1}},
    customdata:plotted.map(p=>[p.time,p.size,p.venue,p.category]),
    hovertemplate:'%{customdata[0]}<br>%{y:.4f} EUR · %{customdata[1]} participaciones<br>%{customdata[2]} · %{customdata[3]}<extra></extra>'}
  ],{paper_bgcolor:'transparent',plot_bgcolor:'transparent',font:{color:'#cbd5e1'},
   margin:{l:58,r:24,t:20,b:38},yaxis:{title:'Precio (EUR)'},xaxis:{rangeslider:{visible:false}},dragmode:'pan'},
  {responsive:true,displaylogo:false,scrollZoom:true});
 } catch (error) {
  status.textContent=error.message;
  body.replaceChildren();
  graph.hidden = true;
 } finally {
  input.disabled = false;
 }
}

function v7CboePrintPanel() {
 return '<details class="metric p-4"><summary class="cursor-pointer font-semibold">Operaciones de EXSA · Cboe Europe</summary>'+
  '<p class="text-xs text-gray-400 my-3">Importa un CSV posnegociación de Cboe Europe. Se procesa en este navegador. El gráfico agrupa por vela diaria y conserva la hora UTC de cada ejecución.</p>'+
  '<label class="block text-sm">Archivo CSV de Cboe <input class="block mt-2" type="file" accept=".csv,text/csv" onchange="v7LoadCboePrints(this)"></label>'+
  '<p class="text-xs my-3" role="status" aria-live="polite"></p>'+
  '<div hidden class="europe-print-plot" style="height:360px"></div>'+
  '<div class="overflow-auto max-h-72"><table class="w-full text-xs"><thead><tr><th>Ejecución UTC</th><th>Precio EUR</th><th>Participaciones</th><th>Centro y mecanismo</th></tr></thead><tbody></tbody></table></div>'+
  '<a class="text-xs underline" href="https://www.cboe.com/markets/eu/equities/transparency-data/" target="_blank" rel="noopener noreferrer">Descargas posnegociación de Cboe Europe</a></details>';
}

function v7ReportedPrintStats(asset) {
 const sources=new Map();
 for(const p of (asset.prints||[]).filter(v7PrintRecord).filter(v7PrintAllowed)){
  const notional=Number(p.notional),size=Number(p.size),price=Number(p.price);
  if(!Number.isFinite(notional)||notional<=0||notional<(window.__darkMinNotional||0))continue;
  if(window.__darkSide&&window.__darkSide!=='ALL'&&String(p.side||'UNKNOWN').toUpperCase()!==window.__darkSide)continue;
  const source=p.source||'Origen sin identificar';
  const stats=sources.get(source)||{notionals:[],shares:0,pricedShares:0};
  stats.notionals.push(notional);
  if(Number.isFinite(size)&&size>0){stats.shares+=size;stats.pricedShares+=size*price;}
  sources.set(source,stats);
 }
 if(!sources.size)return '';
 return '<details class="metric p-4"><summary>Estadísticas de las operaciones mostradas</summary><ul class="mt-3 space-y-3">'+[...sources].map(([source,row])=>{
  const n=row.notionals.sort((a,b)=>a-b),mid=Math.floor(n.length/2),total=n.reduce((a,b)=>a+b,0);
  const median=n.length%2?n[mid]:(n[mid-1]+n[mid])/2;
  return '<li><b>'+esc(source)+'</b><p class="text-xs">Nocional '+fmtCompactMoney(total)+' · '+n.length+' operaciones · media '+fmtCompactMoney(total/n.length)+' · mediana '+fmtCompactMoney(median)+(row.shares?' · precio ponderado '+fmtNum(row.pricedShares/row.shares,2)+' sobre '+fmtNum(row.shares,0)+' acciones con tamaño':'')+'</p></li>';
 }).join('')+'</ul><p class="text-xs mt-3">Muestra filtrada y separada por fuente. Operaciones sin nocional quedan fuera.</p></details>';
}

const v7Dark=renderDarkPoolSection;
renderDarkPoolSection=function(){
 const html=v7Dark(),a=macroDatabase.__darkPoolPrints?.assets?.[window.__darkPoolTicker]||{};
 const frames=a.ohlcTimeframes||{},chosen=window.__darkTimeframe||'1d';
 const timeframe='<div class="metric p-4 flex flex-wrap gap-3 items-center"><label>Velas <select aria-label="Temporalidad dark pools" onchange="window.__darkTimeframe=this.value;renderContent()">'+['1d','4h','1h'].map(k=>'<option value="'+k+'" '+(chosen===k?'selected ':'')+((frames[k]?.candles?.length|| (k==='1d'&&a.ohlc?.length))?'':'disabled')+'>'+({'1d':'Diario','4h':'4 horas · agregado','1h':'1 hora'})[k]+'</option>').join('')+'</select></label><span class="text-xs text-gray-400">'+esc(frames[chosen]?.observedAt||a.ohlcObservedAt||'sin fecha')+' · '+esc(frames[chosen]?.timezone||'UTC')+' · retrasado'+(chosen==='4h'?' · agrupado por sesión; última vela puede ser inferior a 4 h':'')+'</span></div>';
 const sources=[...new Set((a.prints||[]).filter(v7PrintRecord).map(row=>row.source).filter(Boolean))].sort();
 if(window.__darkSource&&!sources.includes(window.__darkSource))window.__darkSource='';
 const sourceFilter='<div class="metric p-3 flex flex-wrap gap-4"><label>Fuente de las operaciones <select aria-label="Fuente de Dark Pools" onchange="window.__darkSource=this.value;renderContent()"><option value="">Todas</option>'+sources.map(source=>'<option '+(window.__darkSource===source?'selected ':'')+'value="'+esc(source)+'">'+esc(source)+'</option>').join('')+'</select></label><label><input type="checkbox" '+(window.__darkOptionOverlay?'checked':'')+' onchange="window.__darkOptionOverlay=this.checked;renderContent()"> Niveles de opciones del mismo activo</label></div>';
 const controls='<details class="metric p-4"><summary class="cursor-pointer text-sm">Dark pools · fechas y presentación</summary><div class="flex flex-wrap gap-4 mt-4 text-sm"><label>Desde <input type="date" value="'+esc(window.__darkFrom||'')+'" onchange="window.__darkFrom=this.value;renderContent()"></label><label>Hasta <input type="date" value="'+esc(window.__darkTo||'')+'" onchange="window.__darkTo=this.value;renderContent()"></label><label>Línea <input type="range" min="1" max="2" step="0.25" value="'+(window.__darkLineWidth||1)+'" onchange="window.__darkLineWidth=Number(this.value);renderContent()"></label><label>Opacidad <input type="range" min="0.2" max="1" step="0.05" value="'+(window.__darkOpacity??.65)+'" onchange="window.__darkOpacity=Number(this.value);renderContent()"></label><label>Texto <input type="range" min="10" max="15" value="'+(window.__darkLabelSize||11)+'" onchange="window.__darkLabelSize=Number(this.value);renderContent()"></label><label><input type="checkbox" '+(window.__darkHideLabels?'':'checked')+' onchange="window.__darkHideLabels=!this.checked;renderContent()"> Etiquetas</label></div></details><p class="text-xs text-gray-400">Precio: '+esc(a.ohlcObservedAt||'sin fecha OHLC')+' · '+esc(a.ohlcSource||'serie puntual')+' · Filas reportadas con precio y fecha: '+(a.prints||[]).filter(v7PrintRecord).length+'. Los agregados ATS no identifican compras o ventas individuales.</p>';
 const reported=(a.prints||[]).filter(v7PrintRecord);
 const bySource=sources.map(source=>{
  const rows=reported.filter(row=>row.source===source);
  return {label:'Operaciones individuales',source,observed:rows.map(row=>row.timestamp).filter(Boolean).sort().at(-1),
   channel:/infolib/i.test(source)?'INFOLIB_PRINTS':'DARK_PRINTS',state:a.dataStatus};
 });
 const provenance=dataProvenance([
  ...bySource,
  ...(!bySource.length?[{label:'Operaciones individuales',state:'Sin prints verificables',channel:'DARK_PRINTS'}]:[]),
  {label:'Velas '+chosen,source:frames[chosen]?.source||a.ohlcSource,observed:frames[chosen]?.observedAt||a.ohlcObservedAt,
   channel:'OHLC',state:'Retrasado'},
 ]);
 return html.replace(/(<section id="sec-darkpool"[^>]*>)/,'$1'+timeframe+sourceFilter+controls+v7PrintCoverage(a,chosen,macroDatabase.__sourceWarnings?.INFOLIB_PRINTS)+provenance+tradyticsPanel(window.__darkPoolTicker,'dark')+v7ReportedPrintStats(a)+v7DarkClusterPanel(a)+v7CboePrintPanel());
};

const v7Sentiment=renderCryptoBondSection;
renderCryptoBondSection=function(){
 const html=v7Sentiment(),h=macroDatabase.__cryptoSentiment?.fearGreed?.history||[];
 const history='<div class="metric p-4"><div class="text-xs text-gray-400 mb-3">Últimas 7 observaciones · Fear & Greed</div><div class="grid grid-cols-2 sm:grid-cols-4 lg:grid-cols-7 gap-3">'+h.slice(-7).map(r=>'<div class="text-center"><div class="text-xs text-gray-400">'+esc(r.date)+'</div><div class="text-xl font-bold mt-1" style="color:'+fearVisualTone(r.value).color+'">'+fmtNum(r.value,0)+'</div><div class="text-xs text-gray-400">'+esc(r.classification||'')+'</div></div>').join('')+'</div></div>';
 const monday = new Date();
 monday.setUTCHours(0,0,0,0);
 monday.setUTCDate(monday.getUTCDate()-(monday.getUTCDay()+6)%7);
 const dayMs = 86400000;
 const weekly = Array.from({length:4},(_,i)=>{
  const end = monday.getTime()-(3-i)*7*dayMs;
  const start = new Date(end-7*dayMs).toISOString().slice(0,10);
  const cutoff = new Date(end).toISOString().slice(0,10);
  const last = h.filter(row=>row.date>=start&&row.date<cutoff&&Number.isFinite(row.value)).sort((a,b)=>a.date.localeCompare(b.date)).at(-1);
  return `<div class="rounded-xl border border-gray-700 p-4"><div class="text-sm font-semibold text-gray-200">Semana del ${start.split("-").reverse().join("/")}</div><div class="text-2xl font-bold text-white mt-2">${last?fmtNum(last.value,0):"—"}</div>${last?`<div class="text-sm text-gray-300 mt-1">Último dato · ${esc(last.date)}</div>`:""}</div>`;
 }).join('');
 const weeks = h.length?`<div class="metric p-4"><div class="text-xs text-gray-400 mb-3">Última observación de cada semana cerrada</div><div class="grid grid-cols-2 lg:grid-cols-4 gap-3">${weekly}</div></div>`:'';
 return html.replace('<div id="crypto-etf-flows"',history+weeks+'<div id="crypto-etf-flows"');
};
