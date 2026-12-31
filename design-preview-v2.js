(() => {
  'use strict';
  if (new URLSearchParams(location.search).get('layout') === 'classic') return;

  // Optional local bookmark for a contract. No private observations in the URL.
  const link=new URLSearchParams(location.search);
  const darkSymbol=link.get('dark');
  if (/^[A-Z0-9]{1,12}$/.test(darkSymbol||'')) window.__darkPoolTicker=darkSymbol;
  const symbol=link.get('options'), contract=link.get('contract'),expiry=link.get('expiry');
  if (symbol && /^[A-Z0-9]{1,12}$/.test(symbol)) {
    window.__optTicker=symbol;
    if (/^[A-Z0-9]{1,12}$/.test(contract||'') && /^\d{4}-\d{2}-\d{2}$/.test(expiry||'')) {
      window.__optExpiration=contract+':'+expiry;
    }
  }

  const themes = [
    ['institutional','Institutional Blue'], ['graphite','Graphite Pro'],
    ['carbon','Carbon Turquoise'], ['gold','Obsidian Gold'], ['mystic','Mystic Carbon']
  ];
  const modes = [['essential','Esencial'],['advanced','Avanzado'],['ultra','Ultra']];
  const globalGroups = [
    ['mercado','Panel de mercado',[
      ['resumen','Resumen','sec-resumen'],['regimen','Régimen','sec-risk'],
      ['divisas','Divisas y carry','sec-fx'],['regiones','Mercados regionales','sec-global-markets'],
      ['bonos','Bonos y crédito','sec-bond-market'],['rotacion','Rotación','sec-rotation']
    ]],
    ['sentimiento','Sentimiento',[
      ['bolsa','Bolsa y amplitud','sec-sentiment'],['cripto','Crypto Fear & Greed','sec-sentiment'],
      ['etf','Flujos ETF spot','sec-sentiment']
    ]],
    ['posicionamiento','Posicionamiento',[['cot','COT','sec-cot']]],
    ['opciones','Opciones',[['cadena','Cadena y niveles','sec-options']]],
    ['darkpools','Dark Pools',[['dark','Operaciones y OTC','sec-darkpool']]],
    ['confluencias','Confluencias',[['mapa','Mapa conjunto','sec-darkpool']]]
  ];
  const economyTabs = [
    ['semana','Sesgo semanal','sec-fx-weekly'],['tipos','Tipos y expectativas','sec-tipos'],
    ['central','Banco central','sec-conferencia'],['lectura','Lectura macro','v2-macro-reading'],
    ['curva','Curva soberana','sec-bonos'],['indicadores','Indicadores','sec-indicadores']
  ];

  const $ = id => document.getElementById(id);
  const root = document.documentElement;
  const dashboard = $('mainDashboard');
  const sidebar = $('countryNav');
  const classicRender = renderContent;
  const classicSidebar = renderSidebar;
  const classicScroll = scrollToSection;
  const classicFeedStatus = setFeedStatus;
  const plots = new WeakMap();
  const globalPanels = new Map();
  const lastEconomyTab = new Map();
  const lastGlobalTab = new Map();
  let countryRendered, feedRevision, groupKey = 'mercado', tabKey = 'resumen', active, chrome;

  function make(tag, attrs, ...children) {
    const el = document.createElement(tag);
    for (const [key,value] of Object.entries(attrs ?? {})) el.setAttribute(key,value);
    el.append(...children.flat());
    return el;
  }
  function button(text, action, attrs = {}) {
    const el = make('button',{type:'button',...attrs},text);
    el.addEventListener('click',action);
    return el;
  }
  function readPreference(key,choices,fallback) {
    try {
      const value = localStorage.getItem('macroPreviewV2.'+key);
      if (choices.some(([candidate]) => candidate === value)) return value;
    } catch {}
    return fallback;
  }
  function savePreference(key,value) {
    root.dataset[key] = value;
    try { localStorage.setItem('macroPreviewV2.'+key,value); } catch {}
  }
  savePreference('theme',readPreference('theme',themes,'institutional'));
  savePreference('mode',readPreference('mode',modes,'advanced'));
  root.classList.add('macro-v2');
  for (const name of [...document.body.classList]) {
    if (name.startsWith('theme-')) document.body.classList.remove(name);
  }
  document.title = 'Macro Monitor';
  document.head.append(make('link',{rel:'stylesheet',href:'design-preview-v2.css?v=20261215.desk'}));

  const classicPalette = v7Palette;
  v7Palette = function () {
    const style = getComputedStyle(document.body);
    const token = (name,fallback) => style.getPropertyValue('--v2-'+name).trim() || fallback;
    const p = classicPalette();
    return {panel:token('panel',p.panel),ink:token('ink',p.ink),grid:token('line',p.grid),accent:token('accent',p.accent)};
  };

  function drawVisible() {
    if (!active) return;
    const panel = active;
    requestAnimationFrame(() => {
      if (active !== panel) return;
      for (const el of panel.querySelectorAll('.v2-plot-host, .js-plotly-plot')) {
        if (el.closest('[hidden]')) continue;
        const plot = plots.get(el);
        if (plot?.pending) plot.pending();
        else if (el._fullLayout) {
          updatePlotColors(el);
          window.Plotly?.Plots.resize(el);
        }
      }
    });
  }
  function updatePlotColors(el) {
    const p = v7Palette(), layout = el._fullLayout;
    if (!layout) return;
    const colors = {'font.color':p.ink,'hoverlabel.bgcolor':p.panel,'hoverlabel.font.color':p.ink};
    for (const key of Object.keys(layout).filter(key => /^(x|y)axis\d*$/.test(key))) {
      colors[key+'.gridcolor'] = p.grid;
      colors[key+'.tickfont.color'] = p.ink;
    }
    if (el.id === 'opt-oi-chart') {
      const secondary = getComputedStyle(document.body).getPropertyValue('--v2-accent2').trim();
      window.Plotly.restyle(el,{'marker.color':[p.accent,secondary]},[0,1]);
    }
    window.Plotly.relayout(el,colors);
  }
  function darkTools(el,P) {
    if (!el.matches('#sec-darkpool .dp-chart-wrap') || el.previousElementSibling?.classList.contains('v2-chart-tools')) return;
    const bar = make('div',{class:'v2-chart-tools','aria-label':'Interacción con el gráfico de velas'});
    for (const [value,label] of [['pan','Desplazar'],['zoom','Ampliar región']]) {
      const control = button(label,() => {
        for (const child of bar.children) child.setAttribute('aria-pressed',String(child === control));
        P.relayout(el,{dragmode:value});
      },{'aria-pressed':String(value === 'pan')});
      bar.append(control);
    }
    el.before(bar);
  }
  function configurePlotly() {
    const load = __loadPlotly;
    __loadPlotly = function () {
      return load().then(P => {
        if (P.__macroPreviewV2) return P;
        P.__macroPreviewV2 = true;
        const originalPlot = P.newPlot;
        P.newPlot = function (element,traces,layout,config) {
          const el = typeof element === 'string' ? $(element) : element;
          if (!el || !el.isConnected) return Promise.resolve(el);
          el.classList.add('v2-plot-host');
          const p = v7Palette();
          if(el.matches('[data-gamma-plot]')){
            const scope=el.closest('.desk');
            const val=Number(scope?.querySelector('[data-option-level="Gamma Flip"]')?.dataset.optionValue);
            if(val>0)layout={...layout,shapes:[{type:'line',x0:val,x1:val,y0:0,y1:1,yref:'paper',line:{color:'#ffca60',dash:'dot',width:1.4}}],
              annotations:[{x:val,y:1,yref:'paper',text:'Flip '+fmtNum(val,2),showarrow:false,font:{size:11,color:'#ffca60'}}]};
          }
          const axis = layout.yaxis ?? {};
          layout = {...layout, yaxis:{...axis}, font:{...layout.font,color:p.ink}};
          config = {...config,showTips:false};
          if (el.id === 'opt-oi-chart') {
            const colors = [p.accent,getComputedStyle(document.body).getPropertyValue('--v2-accent2').trim()];
            traces = traces.map((trace,i) => ({type:'bar',x:trace.x,y:trace.y,name:trace.name,
              marker:{color:colors[i]},hovertemplate:trace.hovertemplate}));
            layout.barmode = 'group';
            layout.yaxis.rangemode = 'tozero';
          }
          if (el.id === 'opt-gex-chart') {
            layout.yaxis.zerolinewidth = 2;
            layout.yaxis.zerolinecolor = p.ink;
            layout.margin = {...layout.margin,r:28};
          }
          if (['opt-oi-chart','opt-gex-chart','opt-price-plot'].includes(el.id)) {
            layout.xaxis = {...layout.xaxis,showspikes:true,spikemode:'across',spikesnap:'cursor'};
          }
          if (el.matches('#sec-darkpool .dp-chart-wrap')) {
            layout.hoverdistance = 30;
            layout.xaxis = {...layout.xaxis,showspikes:true,spikemode:'across',spikesnap:'cursor'};
          }
          const draw = () => {
            plots.delete(el);
            if (!el.isConnected) return Promise.resolve(el);
            return Promise.resolve(originalPlot.call(P,el,traces,layout,config)).then(() => {
              if (el.isConnected) { darkTools(el,P); updatePlotColors(el); el.deskApply?.(); }
              return el;
            }).catch(error => {
              if (el.isConnected) {
                el.append(make('p',{class:'v2-message',role:'status'},'Este gráfico no pudo dibujarse. Sus datos y avisos siguen en el panel.'));
                console.warn('Macro Monitor · Plotly',error);
              }
              return el;
            });
          };
          if (el.closest('[hidden]')) {
            plots.set(el,{pending:draw});
            return Promise.resolve(el);
          }
          return draw();
        };
        return P;
      });
    };
  }

  function copyLevels(panel) {
    const cards=[...panel.querySelectorAll('[data-option-level]')];
    if(!cards.length)return;
    const status=make('p',{class:'v2-level-meta',role:'status'});
    for(const card of cards){
      const name=card.dataset.optionLevel;
      const value=card.dataset.optionValue;
      const displayed=card.querySelector('dd');
      const copy=button('Copiar',async()=>{
        try{
          await navigator.clipboard.writeText(value);
          status.textContent=name+' copiado';
        }catch{
          const range=document.createRange();
          range.selectNodeContents(displayed);
          getSelection().removeAllRanges();
          getSelection().addRange(range);
          status.textContent=name+' seleccionado para copiar';
        }
      },{'aria-label':'Copiar '+name,title:'Copiar valor del dato: '+value});
      card.classList.add('v2-level');
      card.append(copy);
    }
    (cards[0].closest('.desk-kpis')||cards[0].parentElement).after(status);
  }

  function emptyPanels() {
    for (const chart of dashboard.querySelectorAll('.js-plotly-plot')) window.Plotly?.purge(chart);
    dashboard.replaceChildren();
    globalPanels.clear();
    countryRendered = undefined;
    active = null;
  }
  function setupSentiment(container) {
    const section = container.querySelector('#sec-sentiment');
    const flow = section?.querySelector('#crypto-etf-flows');
    const children = [...(section?.children ?? [])];
    const index = children.indexOf(flow);
    if (index < 2) return;
    children.forEach((node,i) => {
      node.dataset.sentimentView = i === 0 ? 'bolsa' : i === index ? 'etf' : i > index ? 'bonos' : 'cripto';
    });
  }
  // Compose the desk from the existing renderers. No financial observations live here.
  const box=(name,...nodes)=>make('div',{class:'desk-'+name},...nodes);
  const title=text=>make('h3',{},text);
  const note=text=>make('p',{class:'desk-note'},text);
  const finite=Number.isFinite;
  const price=v=>finite(v)?fmtNum(v,2):'—';
  const compact=v=>finite(v)?fmtCompactMoney(v):'—';
  const colors={pos:'#32cfac',neg:'#ff637d',flip:'#ffca60',pain:'#b69afa',range:'#51cafa'};
  const changes=new Map();
  function animateReadings(host,key) {
    const values=[...host.querySelectorAll('dd:first-of-type, .desk-kpi strong')];
    const current=values.map(el=>el.textContent);
    const previous=changes.get(key);
    changes.set(key,current);
    if(changes.size>120)changes.delete(changes.keys().next().value);
    if(!previous||document.hidden||root.dataset.mode==='essential'||matchMedia('(prefers-reduced-motion: reduce), (max-width:767px)').matches)return;
    values.forEach((node,i)=>{
      if(current[i]!==previous[i])node.animate([{opacity:.55,transform:'translateY(4px)',textShadow:'0 0 15px currentColor'},{opacity:1,transform:'none',textShadow:'none'}],{duration:220});
    });
  }
  function chart(panel,series,layout={}) {
    const host=box('plot');
    panel.append(host);
    __loadPlotly().then(P=>{
      if(!host.isConnected)return;
      const small=innerWidth<640;
      return P.newPlot(host,series,{height:small?250:285,margin:{l:65,r:18,t:18,b:50},showlegend:false,
        xaxis:{automargin:true,nticks:small?4:7},yaxis:{automargin:true,nticks:7},...layout},
        {scrollZoom:true,responsive:true,displaylogo:false});
    }).catch(()=>{host.replaceChildren(note('No se pudo cargar Plotly.'));});
  }
  function miniRows(items){
    return make('dl',{class:'desk-list'},items.map(([name,value,color])=>
      make('div',{},make('dt',{},name),make('dd',{style:'color:'+(color||'inherit')},value))));
  }
  function kpi(label,value,detail,color){
    return box('kpi',make('span',{},label),make('strong',{style:'color:'+(color||'inherit')},value),note(detail));
  }
  function heading(name,symbol,ref,controls){
    const head=box('head',box('identity',make('small',{},'DERIVADOS  /  LIQUIDEZ'),make('h2',{},name)),
      box('quote',make('b',{},symbol),make('span',{},price(ref))),controls);
    const hud=box('hud',make('i',{}),make('i',{}),make('i',{}));
    hud.setAttribute('aria-hidden','true');
    head.prepend(hud);
    return head;
  }
  function optionDesk(section){
    const ticker=window.__optTicker;
    const raw=optionMarkets(macroDatabase.__options||{}).find(m=>m.ticker===ticker);
    if(!raw)return;
    const m=optionSourceView(raw),p=optionsSelectedProfile(m)||{},view=optionWorkspaceView();
    const controls=section.querySelector('.glass'), tabs=section.querySelector('.option-workspace-tabs');
    const selector=section.querySelector('.option-selectors');
    if(!controls||!selector||!tabs)return;
    const [family,instrument]=controls.querySelectorAll('select');
    family.setAttribute('aria-label','Familia de opciones');instrument.setAttribute('aria-label','Instrumento de opciones');
    const refs=tabs.nextElementSibling;
    refs.classList.add('desk-instruments');
    for(const b of refs.querySelectorAll('button'))b.setAttribute('aria-pressed',String(b.querySelector('b')?.textContent===ticker));
    const pick=box('pick',family,instrument);
    const source=controls.querySelector('label');
    if(source)selector.lastElementChild.append(source);
    controls.remove();
    const ref=p.expectedRanges?.reference??p.underlyingClose??p.spot??m.spot;
    section.prepend(heading('Options Intelligence',ticker,ref,pick),refs,tabs,selector);
    const card=section.querySelector('article[aria-label="Mapa del vencimiento seleccionado"]');
    if(!card)return;
    const stats=card.querySelector('dl'),[move,iv,gex,flip,call,put,pain]=stats.children;
    const caption=card.querySelector('p');
    const tools=box('description',caption);
    if(finite(p.gammaFlipCoveragePct))tools.append(make('b',{},'OI con IV '+fmtNum(p.gammaFlipCoveragePct,1)+' %'));
    const distances=miniRows([call,put,pain,flip].filter(el=>el.dataset.optionLevel).map(el=>
      [el.dataset.optionLevel,el.querySelector('dd+dd')?.textContent||'—']));
    card.querySelector('h2').after(distances);
    for(const entry of [call,put,pain,flip])if(entry.dataset.optionLevel)entry.querySelector('dd+dd')?.remove();
    move.querySelector('dt').textContent='Movimiento 1D · 1σ';
    iv.querySelector('dt').textContent='IV ATM';
    const walls=box('walls',call,put);
    const range=box('range',move,iv);
    stats.replaceChildren(gex,flip,range,walls,pain);
    stats.className='desk-kpis';
    [gex,flip,move,iv,call,put,pain].forEach((el,i)=>{
      el.style.setProperty('--reading',[!finite(p.gammaNet)?'inherit':p.gammaNet<0?colors.neg:colors.pos,colors.flip,colors.range,colors.range,colors.pos,colors.neg,colors.pain][i]);
    });
    pain.append(make('small',{},p.expiration));
    selector.after(tools,stats);
    animateReadings(stats,[ticker,p.contractCode,p.expiration,p.source].join('|'));
    const scenario=card.querySelector('[data-gamma-scenario]');
    const method=card.querySelector('details');
    card.querySelector('h2').textContent='Lectura del modelo';
    const workspace=box('workspace'), left=box('column'),right=box('column');
    workspace.dataset.view=view;
    workspace.append(left,right);
    stats.after(workspace);
    if(view==='map'){
      const candles=section.querySelector('#opt-price-levels');
      if(candles)left.append(candles);
      const byStrike=box('panel',title('GEX por strike'),note((p.contractCode||ticker)+' · '+p.expiration+' · '+(p.gexUnit||'exposición estimada / 1 %')));
      right.append(byStrike);
      const bars=(p.strikeMap||[]).filter(r=>finite(r.gex)&&finite(r.strike))
        .sort((a,b)=>Math.abs(b.gex)-Math.abs(a.gex)).slice(0,14).sort((a,b)=>a.strike-b.strike);
      if(bars.length){
        const max=Math.max(...bars.map(r=>Math.abs(r.gex)))||1;
        chart(byStrike,[{type:'bar',orientation:'h',x:bars.map(r=>r.gex),y:bars.map(r=>String(r.strike)),
          marker:{color:bars.map(r=>r.gex>=0?colors.pos:colors.neg)},hovertemplate:'Strike %{y}<br>GEX %{x:,.0f}<extra></extra>'}],
          {height:350,xaxis:{range:[-max*1.12,max*1.12],zeroline:true,zerolinewidth:2,nticks:4,tickformat:'.2s'},yaxis:{type:'category',automargin:true}});
        byStrike.append(note('Hasta 14 strikes por magnitud absoluta. Vista completa en Exposición.'));
      }else byStrike.append(note('La cadena elegida no desglosa gamma por strike.'));
      const history=box('panel',title('Evolución del GEX'));
      const rows=optionHistoryRows(m,p).sort((a,b)=>a.date.localeCompare(b.date)).slice(-21);
      const observed=rows.filter(r=>finite(r.gammaNet));
      history.append(note((p.contractCode||ticker)+' · '+p.expiration+' · '+observed.length+' cálculos en las últimas '+rows.length+' capturas de la misma fuente.'));
      if(observed.length)chart(history,[{type:'bar',x:rows.map(r=>r.date),y:rows.map(r=>r.gammaNet??null),
        marker:{color:rows.map(r=>r.gammaNet>=0?colors.pos:colors.neg)},hovertemplate:'%{x}<br>GEX %{y:,.0f}<extra></extra>'}],
        {xaxis:{type:'category',nticks:6},yaxis:{tickformat:'.2s'}});
      left.append(history);
      const tenors=box('panel',title('Exposición por plazo'),note('Suma de vencimientos con GEX · misma clase, sesión y proveedor.'));
      const buckets=new Map();
      for(const row of optionsUsableProfiles(m)){
        if(row.contractCode!==p.contractCode||optionObservationDay(m,row)!==optionObservationDay(m,p)||(row.source||m.source)!==(p.source||m.source))continue;
        const key=optionTenorBand(row.expiration);
        if(!buckets.has(key))buckets.set(key,new Map());
        buckets.get(key).set(row.expiration,row.gammaNet);
      }
      const totals=[...buckets].map(([key,dates])=>{
        const values=[...dates.values()].filter(finite);
        return [key,values.length?values.reduce((a,b)=>a+b,0):null,values.length+'/'+dates.size];
      });
      const limit=Math.max(1,...totals.map(([,v])=>Math.abs(v)));
      for(const [key,value,count] of totals){
        const bar=make('i',{style:'width:'+Math.abs(value)/limit*100+'%;background:'+(value<0?colors.neg:colors.pos)});
        tenors.append(box('meter',make('span',{},key+' · '+count),box('track',bar),make('b',{},compact(value))));
      }
      const distance=finite(p.gammaFlip)&&p.gammaFlip>0&&ref>0?Math.abs(p.gammaFlip-ref):null;
      right.append(tenors,box('panel',title('Lectura rápida'),miniRows([
        ['Gamma',!finite(p.gammaNet)?'Sin cálculo':p.gammaNet<0?'Negativa':p.gammaNet>0?'Positiva':'Equilibrada'],
        ['Distancia al flip',distance==null?'—':price(distance/ref*100)+' %'],['Put / Call · OI',price(p.putCallOi)]
      ])),card);
    }else if(view==='exposure'){
      const heat=section.querySelector('#opt-heatmap'), original=heat.parentElement;
      left.append(box('panel',original.querySelector('label'),heat));
      if(scenario){scenario.open=true;right.append(box('panel',scenario));}
      right.append(card);
      workspace.after(original);
    }else{
      const term=section.querySelector('#opt-term-chart'),cone=section.querySelector('#opt-cone-chart');
      const original=term.parentElement;
      left.append(box('panel',title('IV ATM por vencimiento'),term));
      right.append(box('panel',title('Movimiento esperado'),cone));
      method.open=true;
      original.querySelector('h3')?.remove();
      workspace.after(card,original);
    }
  }
  let darkView='map',darkWindow=5,showZones=true,showPrints=true;
  function darkDesk(section){
    const symbol=window.__darkPoolTicker;
    const asset=macroDatabase.__darkPoolPrints?.assets?.[symbol];
    if(!asset)return;
    const combined=groupKey==='confluencias';
    const view=combined?'map':darkView;
    const general=section.querySelector('.glass');
    const chartHost=section.querySelector('.dp-chart-wrap');
    const details=section.querySelector('[data-tradytics]');
    const filter=section.querySelector('[aria-label="Fuente de Dark Pools"]')?.closest('.metric');
    const frames=section.querySelector('[aria-label="Temporalidad dark pools"]')?.closest('.metric');
    if(!general||!filter||!frames)return;
    const spot=asset.lastPrice;
    const select=general.querySelector('select');
    select.setAttribute('aria-label','Activo de Dark Pools');
    const head=heading(combined?'Mapa de confluencias':'Dark Pool Intelligence',symbol,spot,box('pick',select));
    const nav=box('nav');
    if(!combined)for(const [id,label] of [['map','Mapa operativo'],['stats','Estadísticas'],['rows','Prints y fuentes']])
      nav.append(button(label,()=>{darkView=id;renderContent();},{'aria-pressed':String(view===id)}));
    const windows=box('windows');
    for(const n of [1,5,21,0])windows.append(button(n?n+'D':'Archivo',()=>{
      darkWindow=n; window.__darkClusterSessions=n||21;renderContent();
    },{'aria-pressed':String(darkWindow===n)}));
    nav.append(windows);
    const filters=general.children[1];
    const sliders=filter.nextElementSibling;
    if(combined)filter.querySelector('input[type=checkbox]').closest('label').hidden=true;
    const extraFilters=make('details',{class:'desk-filters'},make('summary',{},'Filtros y presentación'),filter,filters,sliders);
    if(window.__darkSide&&window.__darkSide!=='ALL'||window.__darkSource||window.__darkFrom||window.__darkTo||Number(window.__darkMinNotional))extraFilters.open=true;
    const tools=box('controls',frames,extraFilters);
    const data=make('details',{class:'desk-panel'},make('summary',{},'Fuentes, filtros de cobertura y actividad fuera de bolsa'));
    const originalChart=chartHost?.parentElement;
    const rows=section.lastElementChild;
    const panels=box('workspace'),left=box('column'),right=box('column');
    panels.dataset.view=view;
    panels.append(left,right);
    const stats=box('kpis'),legend=note('Consultando las observaciones guardadas…');
    for(const el of [...section.children])if(el!==originalChart&&el!==rows)data.append(el);
    if(view==='rows'){
      data.open=true;extraFilters.open=true;
      section.replaceChildren(head,nav,tools,legend,stats,rows,data);
      if(details)details.open=true;
    }else{
      data.append(rows);
      section.replaceChildren(head,nav,tools,legend,stats,panels,data);
    }
    const toggle=(label,value,update)=>{
      const input=make('input',{type:'checkbox'});input.checked=value;
      input.onchange=()=>{update(input.checked);renderContent();};
      return make('label',{},input,' '+label);
    };
    if(view==='map'&&chartHost){
      left.append(box('panel',title(combined?'Niveles del mismo instrumento':'Precio y concentraciones'),chartHost,
        box('layers',toggle('Zonas',showZones,on=>showZones=on),toggle('Prints',showPrints,on=>showPrints=on)),
        note('Área por nocional. Los agregados se dibujan como bandas. Las operaciones sin lado verificado se muestran en lavanda.')));
      chartHost.dataset.combined=String(combined);
      chartHost.dataset.prints=String(showPrints);
    }else if(view==='map')left.append(note('Sin serie de precio compatible para este instrumento.'));
    const sessions=(asset.ohlcTimeframes?.['1d']?.candles||asset.ohlc||[]).map(r=>new Date(r.ts*1000).toISOString().slice(0,10));
    const dates=new Set(darkWindow?sessions.slice(-darkWindow):sessions);
    const selected=(asset.prints||[]).filter(v7PrintRecord).filter(v7PrintAllowed).filter(r=>
      (!darkWindow||dates.has(r.timestamp.slice(0,10)))&&(!window.__darkSide||window.__darkSide==='ALL'||r.side===window.__darkSide)&&r.notional>0&&r.notional>=Number(window.__darkMinNotional||0));
    if(chartHost)chartHost.deskPrints=selected;
    const useAggregate=darkWindow&&!window.__darkFrom&&!window.__darkTo&&!window.__darkSource&&(!window.__darkSide||window.__darkSide==='ALL')&&!Number(window.__darkMinNotional);
    const load=(details||(combined&&['localhost','127.0.0.1'].includes(location.hostname)))?readTradyticsView(symbol).then(v=>v.data).catch(()=>null):Promise.resolve({});
    load.then(saved=>{
      if(!section.isConnected)return;
      const snapshot=useAggregate?saved?.['levels'+darkWindow]:null;
      const aggregate=!!snapshot?.rows?.length;
      const grouped=new Map();
      for(const row of selected){
        const id=row.source+'|'+row.price;
        const g=grouped.get(id)||{price:row.price,notional_usd:0,prints:0,days:new Set()};
        g.notional_usd+=row.notional;g.prints++;g.days.add(row.timestamp.slice(0,10));grouped.set(id,g);
      }
      const levels=(aggregate?[...snapshot.rows]:[...grouped.values()]).filter(r=>r.price>0&&r.notional_usd>0).sort((a,b)=>b.notional_usd-a.notional_usd);
      const total=levels.reduce((v,r)=>v+r.notional_usd,0);
      const count=levels.length&&levels.every(r=>finite(r.prints))?levels.reduce((v,r)=>v+r.prints,0):null;
      const below=levels.filter(r=>r.price<spot).reduce((v,r)=>v+r.notional_usd,0);
      const best=levels[0];
      const last=sessions.at(-1);
      const origin=aggregate?'Tradytics · niveles agregados '+snapshot.from+' → '+(snapshot.to||snapshot.session)+(snapshot.session!==last?' · histórico':''):
        (saved===null?'Caché privada inaccesible · ':'')+(darkWindow?'Últimas '+darkWindow+' sesiones':'Archivo de operaciones')+' · '+selected.length+' filas con importe conocido';
      legend.textContent=origin+' · Precio '+(last||'sin fecha')+' · Cobertura parcial';
      const nearby=levels.slice().sort((a,b)=>Math.abs(a.price-spot)-Math.abs(b.price-spot))[0];
      const gap=nearby&&spot>0?price(100*(nearby.price/spot-1))+' %':'—';
      stats.replaceChildren(kpi('Nocional cubierto',compact(total||null),'USD · muestra',colors.pain),
        kpi('Prints cubiertos',count??'—',aggregate?'Recuento agregado':'Con importe'),
        kpi('Mayor concentración',price(best?.price),compact(best?.notional_usd),colors.pain),
        kpi('Nocional bajo precio',spot>0&&total?price(below/total*100)+' %':'—','Por nivel, sin dirección'),
        kpi('Distancia al nivel',gap,'Más cercano'));
      if(!combined)animateReadings(stats,symbol+'|'+darkWindow+'|'+view);
      if(view==='rows')return;
      const activity=box('panel',title('Actividad histórica'));
      const series=new Map();
      if(aggregate){
        for(const row of saved.daily?.history||[])if(finite(row.dark_notional_usd)&&row.session<=snapshot.session)series.set(row.session,row.dark_notional_usd);
      }else for(const r of selected){const d=r.timestamp.slice(0,10);series.set(d,(series.get(d)||0)+r.notional);}
      const days=[...series.keys()].sort().slice(-(darkWindow||sessions.length||21));
      activity.append(note(days.length?(aggregate?'Tradytics · agregado diario independiente':'Operaciones individuales')+' · USD · '+days.length+' fechas disponibles':'Sin histórico comparable para esta selección.'));
      if(days.length)chart(activity,[{type:'bar',x:days,y:days.map(d=>series.get(d)),marker:{color:colors.pain},hovertemplate:'%{x}<br>%{y:,.0f} USD<extra></extra>'}],{xaxis:{type:'category',nticks:5}});
      left.append(activity);
      const profile=box('panel',title('Perfil por precio'),note(origin));
      const top=levels.slice(0,10);
      if(!top.length)profile.append(note('Sin niveles en la ventana. Consulta Archivo para ver las operaciones anteriores.'));
      const raw=combined&&optionMarkets(macroDatabase.__options||{}).find(r=>r.ticker===symbol);
      if(raw&&saved?.chain?.market?.ticker===symbol)(window.__privateOptionChains??={})[symbol]=saved.chain.market;
      const activeMarket=raw&&optionSourceView(raw);
      const opt=activeMarket&&optionsSelectedProfile(activeMarket);
      const levelsOpt=opt&&opt.priceBasis!=='futures'?
        [['Call Wall',opt.callWallOi,colors.pos],['Put Wall',opt.putWallOi,colors.neg],['Gamma Flip',opt.gammaFlip,colors.flip],['Max Pain',opt.maxPain,colors.pain]]
          .filter(([,v])=>finite(v)&&v>0):[];
      if(view==='map'&&chartHost&&(top.length||levelsOpt.length)){
        // One price axis for both series. No unlinked second scale on zoom.
        const apply=async()=>{
          if(!chartHost.isConnected||!chartHost.data||chartHost.dataset.profile)return;
          chartHost.dataset.profile='1';
          const P=await __loadPlotly();
          const scale=chartHost.clientWidth>540?.76:.81;
          const shapes=(chartHost.layout.shapes||[]).map(shape=>shape.xref==='paper'?{...shape,xref:'x domain'}:shape);
          for(const [name,v,color] of levelsOpt)if(!(window.__optHiddenLevels||[]).includes(name)){
            shapes.push({name,type:'line',xref:'x domain',x0:0,x1:1,y0:v,y1:v,line:{color,width:1.6,dash:'dash'}});
          }
          if(!top.length){await P.relayout(chartHost,{shapes});return;}
          if(showZones)for(const r of top.slice(0,5)){
            shapes.push({name:'Perfil · '+symbol,type:aggregate?'rect':'line',xref:'x domain',x0:0,x1:1,
              y0:r.low??r.price,y1:r.high??r.price,line:{color:colors.pain,width:1,dash:'dot'},layer:'below',fillcolor:'#ac93fa24',opacity:.8});
          }
          await P.relayout(chartHost,{'xaxis.domain':[0,scale-.02],xaxis2:{domain:[scale,1],anchor:'y',showgrid:false,showticklabels:false,fixedrange:true},shapes});
          if(!chartHost.isConnected)return;
          const width=top.map(r=>r.high>r.low?(r.high-r.low)*.85:Math.max(.01,r.price*.0015));
          await P.addTraces(chartHost,{type:'bar',orientation:'h',xaxis:'x2',yaxis:'y',width,x:top.map(r=>r.notional_usd),y:top.map(r=>r.price),
            marker:{color:colors.pain},name:'Perfil · USD',showlegend:false,hovertemplate:'Nivel %{y:.2f}<br>%{x:,.0f} USD<extra></extra>'});
        };
        chartHost.deskApply=()=>apply().catch(()=>profile.append(note('Perfil disponible en la tabla.')));
        if(chartHost._fullLayout)chartHost.deskApply();
      }else if(top.length)chart(profile,[{type:'bar',orientation:'h',x:top.map(r=>r.notional_usd),y:top.map(r=>String(r.price)),marker:{color:colors.pain}}],{yaxis:{type:'category',automargin:true}});
      if(view==='stats'){
        const split=box('panel',title('Distribución del nocional'));
        if(total&&spot>0)chart(split,[{type:'bar',x:['Debajo','En precio','Encima'],y:[below,levels.filter(r=>r.price===spot).reduce((s,r)=>s+r.notional_usd,0),levels.filter(r=>r.price>spot).reduce((s,r)=>s+r.notional_usd,0)],marker:{color:colors.pain}}]);
        else split.append(note('Sin importe o precio de referencia.'));
        const sizes=box('panel',title('Tamaño individual y persistencia'));
        if(selected.length){
          chart(sizes,[{type:'histogram',x:selected.map(r=>r.notional),marker:{color:colors.range},name:'Operaciones'}],{xaxis:{title:'Nocional USD'}});
          sizes.append(miniRows([...grouped.values()].sort((a,b)=>b.days.size-a.days.size).slice(0,5).map(r=>[price(r.price),r.days.size+' sesiones'])));
        }else sizes.append(note('Los agregados no permiten reconstruir tamaños individuales o persistencia. Selecciona Archivo para consultar las filas disponibles.'));
        left.append(sizes);right.append(profile,split);return;
      }
      const table=make('table',{},make('thead',{},make('tr',{},['Nivel','USD','Prints'].map(t=>make('th',{},t)))));
      for(const r of top)table.append(make('tr',{},[price(r.price),compact(r.notional_usd),r.prints??'—'].map(v=>make('td',{},v))));
      profile.append(table);
      right.append(profile);
      if(combined){
        const flip=levelsOpt.find(r=>r[0]==='Gamma Flip')?.[1];
        const closest=finite(flip)?levels.slice().sort((a,b)=>Math.abs(a.price-flip)-Math.abs(b.price-flip))[0]:nearby;
        const distance=closest&&finite(flip)?Math.abs(closest.price-flip):null;
        const optDate=opt?optionObservationDay(activeMarket,opt):'';
        const scope=opt?[opt.expiration,opt.contractCode].filter(Boolean).join(' · '):'Sin vencimiento';
        stats.replaceChildren(kpi('Gamma Flip',price(flip),scope,colors.flip),
          kpi('Nivel DP',price(closest?.price),finite(flip)?'Más próximo al flip':'Más próximo al precio',colors.pain),
          kpi('Distancia entre niveles',price(distance),finite(distance)&&spot>0?price(100*distance/spot)+' % del precio':'Sin pareja de niveles'),
          ...['Call Wall','Put Wall'].map((name,i)=>kpi(name+' · OI',price(levelsOpt.find(r=>r[0]===name)?.[1]),scope,i?colors.neg:colors.pos)));
        if(optDate)legend.textContent+=' · Opciones '+optDate+' · '+(opt.source||activeMarket.source);
        animateReadings(stats,symbol+'|combined|'+darkWindow);
        const layers=left.querySelector('.desk-layers');
        for(const [name,value] of levelsOpt)layers?.append(toggle(name+' '+price(value),!(window.__optHiddenLevels||[]).includes(name),on=>{
          const hidden=new Set(window.__optHiddenLevels||[]);if(on)hidden.delete(name);else hidden.add(name);window.__optHiddenLevels=[...hidden];
        }));
        const rows=top.map(r=>['DP',r.price,colors.pain]).concat(levelsOpt).sort((a,b)=>Math.abs(a[1]-spot)-Math.abs(b[1]-spot));
        right.prepend(box('panel',title('Niveles próximos'),note(opt?'Opciones · '+opt.expiration+' · '+optionObservationDay(activeMarket,opt):'Sin vencimiento compatible del mismo activo.'),
          miniRows(rows.map(([label,val,color])=>[label+' · '+price(val),spot>0?price((val/spot-1)*100)+' %':'—',color])),
          note('Distancias a la misma referencia. Las fechas pueden diferir. La proximidad no predice la dirección.')));
      }
      right.append(box('panel',title('Lectura rápida'),note('El perfil muestra hasta diez concentraciones. No se asigna comprador o vendedor a un nivel agregado. '+(aggregate?'Las burbujas corresponden solo a operaciones individuales con anclaje verificable.':''))));
    });
  }

  function mountGlobal(id,replace) {
    if(id==='sec-darkpool'&&globalPanels.get(id)?.dataset.desk!==groupKey)replace=true;
    if (!globalPanels.has(id) || replace) {
      const old = globalPanels.get(id);
      if (old) {
        for (const chart of old.querySelectorAll('.js-plotly-plot')) window.Plotly?.purge(chart);
        old.remove();
      }
      const panel = make('section',{class:'v2-view',hidden:'',role:'tabpanel'});
      try { panel.innerHTML = renderGlobalView(id); }
      catch (error) {
        console.error('Macro Monitor · panel',error);
        panel.append(make('p',{class:'v2-message',role:'status'},'El panel no pudo mostrarse en esta actualización.'));
      }
      if (id === 'sec-sentiment') setupSentiment(panel);
      panel.dataset.desk=groupKey;
      const section=panel.querySelector('#'+id);
      if(section && (id==='sec-options'||id==='sec-darkpool')){
        section.classList.add('desk');
        if(id==='sec-options'){optionDesk(section);copyLevels(section);}
        else darkDesk(section);
      }
      globalPanels.set(id,panel);
      dashboard.append(panel);
    }
    const panel = globalPanels.get(id);
    if (id === 'sec-sentiment') for (const child of panel.querySelectorAll('[data-sentiment-view]')) {
      child.hidden = child.dataset.sentimentView !== tabKey;
    }
    return panel;
  }

  function mountEconomy() {
    const kept = [...globalPanels.values()];
    for (const node of [...dashboard.children]) {
      if (!kept.includes(node)) {
        for (const chart of node.querySelectorAll('.js-plotly-plot')) window.Plotly?.purge(chart);
      }
      node.remove();
    }
    kept.forEach(panel => { panel.hidden = true; });
    classicRender();
    const sections = new Map(economyTabs.filter(([, ,id])=>id!=='v2-macro-reading').map(([, ,id])=>[id,id]));
    let id = 'sec-fx-weekly';
    const items = [...dashboard.children];
    const panels = new Map();
    for (const node of items) {
      if (sections.has(node.id)) id = node.id;
      else if (id === 'sec-conferencia') id = 'v2-macro-reading';
      if (!panels.has(id)) panels.set(id,make('section',{class:'v2-view',hidden:'',role:'tabpanel','data-economy-panel':id}));
      panels.get(id).append(node);
    }
    dashboard.replaceChildren(...kept,...panels.values());
    countryRendered = currentCountryKey;
  }
  function selectCountry(key) {
    const tab = key === '__global' ? groupKey+'/'+(lastGlobalTab.get(groupKey)||'') : key+'/'+(lastEconomyTab.get(key)||'');
    navigate((key === '__global' ? 'global/' : 'economia/')+tab);
  }
  function navigate(route) {
    if (location.hash === '#'+route) return;
    history.pushState(null,'','#'+route);
    renderRoute();
  }
  function buildTabs(tabs) {
    const list = $('topTabs');
    const focus = list.contains(document.activeElement);
    list.setAttribute('role','tablist');
    list.setAttribute('aria-label','Apartados');
    list.replaceChildren(...tabs.map(([key,label]) => button(label,() => {
      navigate(currentCountryKey === '__global' ? 'global/'+groupKey+'/'+key : 'economia/'+currentCountryKey+'/'+key);
    },{id:'v2-tab-'+key,role:'tab','aria-selected':String(tabKey===key),
      'aria-controls':'v2-active-view',tabindex:tabKey===key?'0':'-1'})));
    if (focus) list.querySelector('[aria-selected=true]')?.focus();
  }
  function refreshNavigation(tabs) {
    const global = currentCountryKey === '__global';
    chrome.groups.hidden = !global;
    for (const item of chrome.groups.children) item.setAttribute('aria-pressed',String(item.dataset.group===groupKey));
    chrome.context.textContent = global ? 'Panel global' : 'Economías / '+(macroDatabase[currentCountryKey]?.name || currentCountryKey);
    buildTabs(tabs);
  }
  function show(panel) {
    for (const view of dashboard.children) {
      view.hidden = view !== panel;
      if (view === panel) {
        view.id = 'v2-active-view';
        view.setAttribute('aria-labelledby','v2-tab-'+tabKey);
      } else view.removeAttribute('id');
    }
    if (active !== panel && panel) {
      panel.classList.remove('v2-enter');
      requestAnimationFrame(() => { if (active === panel) panel.classList.add('v2-enter'); });
    }
    active = panel;
    drawVisible();
  }
  function renderActive({replace=false} = {}) {
    if (feedRevision !== macroDatabase.__feedMeta) {
      feedRevision = macroDatabase.__feedMeta;
      emptyPanels();
    }
    const global = currentCountryKey === '__global';
    const group = globalGroups.find(([key]) => groupKey === key);
    const tabs = global ? group[2] : economyTabs;
    const [key,,sectionId] = tabs.find(([id]) => id === tabKey) ?? tabs[0];
    tabKey = key;
    root.dataset.desk=global&&['sec-options','sec-darkpool'].includes(sectionId)?groupKey:'';
    refreshNavigation(tabs);
    if (global) {
      $('countryTitle').textContent = group[1];
      $('countrySubtitle').textContent = 'Monitor Macro Global';
      show(mountGlobal(sectionId,replace));
    } else {
      if (countryRendered !== currentCountryKey || replace) mountEconomy();
      show(dashboard.querySelector('[data-economy-panel="'+sectionId+'"]') ?? dashboard.firstElementChild);
    }
  }
  function renderRoute() {
    let [scope,id,tab] = location.hash.slice(1).split('/');
    if (scope === 'global' && id === 'liquidez') {
      id = tab === 'bonos' ? 'mercado' : 'darkpools';
      tab = tab === 'bonos' ? 'bonos' : 'dark';
      history.replaceState(null,'','#global/'+id+'/'+tab);
    }
    if (scope === 'economia' && Object.hasOwn(macroDatabase,id) && macroDatabase[id]?.id) {
      currentCountryKey = id;
      tabKey = economyTabs.some(([key]) => tab === key) ? tab : lastEconomyTab.get(id) || 'semana';
      lastEconomyTab.set(id,tabKey);
    } else {
      currentCountryKey = '__global';
      if (globalGroups.some(([key])=>key===id)) groupKey = id;
      const group = globalGroups.find(([key]) => groupKey === key);
      tabKey = group[2].some(([key]) => tab === key) ? tab : lastGlobalTab.get(groupKey)||group[2][0][0];
      lastGlobalTab.set(groupKey,tabKey);
    }
    renderSidebar();
    renderActive();
    document.querySelector('main').scrollTo({top:0,behavior:'instant'});
  }

  function quickNavigation() {
    const dialog=make('dialog',{class:'v2-command-dialog','aria-label':'Buscar activo o módulo'});
    const query=make('input',{type:'search',placeholder:'Ej. SPY, QQQ, Japón, COT','aria-label':'Buscar activo o módulo'});
    const results=make('div',{class:'v2-command-results'});
    const close=button('Cerrar',()=>dialog.close());
    dialog.append(make('div',{class:'v2-command-head'},query,close),results);
    document.body.append(dialog);
    const normalize=s=>String(s).normalize('NFD').replace(/[\u0300-\u036f]/g,'').toLowerCase();
    function refresh(){
      const items=[];
      for(const [group,name,tabs] of globalGroups)for(const [id,label] of tabs)items.push([name+' · '+label,()=>navigate('global/'+group+'/'+id)]);
      for(const [id,data] of Object.entries(macroDatabase))if(data?.id===id)items.push([data.name+' · '+id.toUpperCase(),()=>navigate('economia/'+id+'/semana')]);
      for(const item of optionsDisplayCatalog(macroDatabase.__options||{}))items.push(['Opciones · '+item.code+' · '+item.label,()=>{window.__optTicker=item.code;window.__optFamily=item.family;window.__optExpiration=null;window.__optTenor='all';if(location.hash==='#global/opciones/cadena')renderActive({replace:true});else navigate('global/opciones/cadena');}]);
      for(const symbol of Object.keys(macroDatabase.__darkPoolPrints?.assets||{}))items.push(['Dark Pools · '+symbol,()=>{window.__darkPoolTicker=symbol;if(location.hash==='#global/darkpools/dark')renderActive({replace:true});else navigate('global/darkpools/dark');}]);
      const q=normalize(query.value.trim());
      results.replaceChildren(...items.filter(([label])=>normalize(label).includes(q)).slice(0,30).map(([label,action])=>button(label,()=>{dialog.close();action();})));
      if(!results.children.length)results.append(make('p',null,'Sin coincidencias'));
    }
    const open=()=>{query.value='';refresh();dialog.showModal();query.focus();};
    query.addEventListener('input',refresh);
    query.addEventListener('keydown',e=>{if(e.key==='Enter'){e.preventDefault();results.querySelector('button')?.click();}});
    document.addEventListener('keydown',e=>{if((e.ctrlKey||e.metaKey)&&e.key.toLowerCase()==='k'){e.preventDefault();if(!dialog.open)open();}});
    return button('Buscar',open,{'aria-label':'Buscar activo o módulo','title':'Ctrl+K'});
  }

  function buildChrome() {
    const originalHeader = $('countryTitle').closest('header');
    originalHeader.classList.add('v2-header');
    originalHeader.querySelector('[aria-label="Apariencia"]')?.setAttribute('hidden','');
    originalHeader.querySelector('.theme-switcher')?.remove();
    const context = make('span',{class:'v2-context'},'Panel global');
    const select = make('select',{'aria-label':'Tema visual'},themes.map(([key,name])=>make('option',{value:key},name)));
    select.value = root.dataset.theme;
    select.addEventListener('change',() => { savePreference('theme',select.value); drawVisible(); });
    const segmented = make('fieldset',{class:'v2-modes'},make('legend',{class:'sr-only'},'Modo de presentación'));
    for (const [key,name] of modes) {
      const input = make('input',{type:'radio',name:'v2-mode',value:key});
      input.checked = root.dataset.mode === key;
      input.addEventListener('change',() => savePreference('mode',key));
      segmented.append(make('label',null,input,make('span',null,name)));
    }
    const focusMode=button('Concentración',()=>{const on=root.dataset.focus!=='true';root.dataset.focus=String(on);focusMode.setAttribute('aria-pressed',String(on));drawVisible();},{'aria-pressed':'false','aria-label':'Modo concentración'});
    savePreference('particles',readPreference('particles',[['on'],['off']],'off'));
    const particles=button('Partículas',()=>{
      savePreference('particles',root.dataset.particles==='on'?'off':'on');
      particles.setAttribute('aria-pressed',String(root.dataset.particles==='on'));
    },{class:'desk-particles','aria-pressed':String(root.dataset.particles==='on')});
    document.addEventListener('visibilitychange',()=>root.classList.toggle('desk-paused',document.hidden));
    const toolbar = make('div',{class:'v2-topbar'},context,
      make('div',{class:'v2-preferences'},quickNavigation(),focusMode,make('label',null,'Tema ',select),segmented,particles));
    originalHeader.before(toolbar);
    $('countryTitle').before(make('div',{class:'v2-kicker'},'MACRO MONITOR'));
    const groups = make('nav',{class:'v2-groups','aria-label':'Módulos globales'},globalGroups.map(([id,name]) =>
      button(name,()=>navigate('global/'+id+'/'+(lastGlobalTab.get(id)||'')),{'data-group':id})));
    $('topTabs').before(groups);
    $('topTabs').addEventListener('keydown',event => {
      const list = [...$('topTabs').children];
      const i = list.indexOf(document.activeElement), n = list.length;
      if (i<0 || !['ArrowLeft','ArrowRight','Home','End'].includes(event.key)) return;
      const next = {ArrowLeft:(i+n-1)%n,ArrowRight:(i+1)%n,Home:0,End:n-1}[event.key];
      event.preventDefault(); list[next].click();
    });
    return {context,groups};
  }

  chrome = buildChrome();
  renderTopTabs = () => {};
  renderSidebar = function () {
    classicSidebar();
    sidebar.querySelector('.nav-item.active')?.setAttribute('aria-current','page');
  };
  renderContent = () => renderActive({replace:true});
  setFeedStatus = function (message,ok) {
    const local = ['127.0.0.1','localhost'].includes(location.hostname);
    classicFeedStatus(local ? message.replace('GitHub Pages','copia local del feed') : message,ok);
  };
  switchCountry = selectCountry;
  scrollToSection = function (id) {
    const global = currentCountryKey === '__global';
    const globalTab = global && globalGroups.flatMap(([key,,tabs])=>tabs.map(t=>[key,...t])).find(([, , , section])=>section===id);
    const economy = !global && economyTabs.find(([, ,section])=>section===id);
    if (globalTab) navigate('global/'+globalTab[0]+'/'+globalTab[1]);
    else if (economy) navigate('economia/'+currentCountryKey+'/'+economy[0]);
    else classicScroll(id);
  };
  window.addEventListener('DOMContentLoaded',() => {
    configurePlotly();
    renderRoute();
  });
  window.addEventListener('hashchange',renderRoute);
})();
