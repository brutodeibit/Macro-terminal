const fs=require('node:fs'),vm=require('node:vm'),assert=require('node:assert/strict');
const html=fs.readFileSync('index.html','utf8');
const elem=()=>({innerHTML:'',classList:{add(){},remove(){}},querySelectorAll:()=>[]});
const ctx={console,window:{addEventListener(){}},document:{body:elem(),getElementById:elem,querySelector:elem,querySelectorAll:()=>[]},localStorage:{getItem:()=>null},setTimeout(){},setInterval(){},location:{protocol:'https:'}};
vm.createContext(ctx);
for(const script of html.matchAll(/<script\b[^>]*>([\s\S]*?)<\/script>/gi))vm.runInContext(script[1],ctx);
const day=n=>new Date(Date.now()+n*86400000).toISOString().slice(0,10);
assert.equal(vm.runInContext('optionProfileMetrics({callOi:0,partialGamma:{gammaNet:99}})',ctx),'OI');
assert.equal(vm.runInContext('optionProfileMetrics({callOi:10,gammaNet:0,gammaFlip:103})',ctx),'OI + GEX + Flip');
assert.equal(vm.runInContext('optionProfileMetrics({gammaFlip:103})',ctx),'Flip');
ctx.m={ticker:'SPY',asOf:day(-7),retainedChain:true,profiles:[{expiration:day(-1),totalOpenInterest:100},{expiration:day(1),totalOpenInterest:0},{expiration:day(20),totalOpenInterest:100}]};
assert.equal(vm.runInContext('optionsUsableProfiles(m).length',ctx),2);
assert.equal(vm.runInContext('optionsSelectedProfile(m).expiration',ctx),day(20));
let notice=vm.runInContext('optionAvailabilityNotice(m)',ctx);
assert(notice.includes('última')||notice.includes('anterior'));
assert(notice.includes('Consultar vencimientos caducados (1)'));
vm.runInContext('window.__optShowExpired=true',ctx);
assert.equal(vm.runInContext('optionsUsableProfiles(m).length',ctx),3);
ctx.oldDate=day(-1);
vm.runInContext('window.__optExpiration=oldDate',ctx);
assert.equal(vm.runInContext('optionsSelectedProfile(m).expiration',ctx),day(-1));
assert(vm.runInContext('optionAvailabilityNotice(m)',ctx).includes('no representan posicionamiento vigente'));
assert(vm.runInContext('optionAvailabilityNotice({ticker:"NONE",profiles:[]})',ctx).includes('cotización no sustituye'));
console.log('Options recovery: expired history opt-in, explicit selection, default populated OI, dated retention and unavailable states OK');

ctx.sample={profiles:[{expiration:day(1),totalOpenInterest:1,gammaNet:2,maxPain:100},{expiration:day(20),totalOpenInterest:10000,maxPain:101}]};
vm.runInContext('window.__optExpiration=null;window.__optShowExpired=false',ctx);
assert.equal(vm.runInContext('optionsSelectedProfile(sample).expiration',ctx),day(20));

vm.runInContext("window.__optTenor='week'",ctx);
assert.equal(vm.runInContext('optionsSelectedProfile(sample).expiration',ctx),day(1));
vm.runInContext("window.__optTenor='0dte'",ctx);
assert.equal(vm.runInContext('optionsSelectedProfile(sample)',ctx),null);
assert(vm.runInContext('optionAvailabilityNotice(sample)',ctx).includes('No hay vencimientos en este filtro'));
ctx.profile={expiration:day(7),contractCode:'SPXW',gammaNet:null,gammaFlip:null};
ctx.history={ticker:'SPX',source:'Yahoo',lastValidProfiles:[
 {expiration:day(7),contractCode:'SPXW',gammaNet:1234567,gammaFlip:5320,asOf:day(-2),source:'Yahoo'},
 {expiration:day(7),contractCode:'SPX',gammaFlip:1111,asOf:day(-1),source:'Yahoo'},
 {expiration:day(8),contractCode:'SPXW',gammaFlip:2222,asOf:day(-1),source:'Yahoo'}
]};
const history=vm.runInContext('historicalGammaNote(history,profile)',ctx);
assert.match(history,/histórico del mismo contrato/);
assert.match(history,/5[.,]?320|5320/);
assert.match(history,/1\.2M/);
assert(!history.includes('1111')&&!history.includes('2222'));
assert.equal(ctx.profile.gammaFlip,null,'Historical fallback does not overwrite the current profile');
ctx.history.profiles=[ctx.profile];
for(const archived of ctx.history.lastValidProfiles) archived.historicalOnly=true;
vm.runInContext("window.__optTenor='all'",ctx);
assert.equal(vm.runInContext('optionsUsableProfiles(history).length',ctx),1);
assert.match(vm.runInContext('optionRecoveryArchive(history)',ctx),/HISTÓRICO/);

ctx.scopes={ticker:'SPX',profiles:[
 {expiration:day(7),contractCode:'SPX',totalOpenInterest:10000},
 {expiration:day(7),contractCode:'SPXW',totalOpenInterest:100,gammaNet:-20,gammaFlip:5300,expectedRanges:{}}]};
vm.runInContext('window.__optTenor=null;window.__optExpiration=null',ctx);
assert.equal(vm.runInContext('optionsSelectedProfile(scopes).contractCode',ctx),'SPXW');
vm.runInContext('window.__optExpiration=optionProfileKey(scopes.profiles[0])',ctx);
assert.equal(vm.runInContext('optionsSelectedProfile(scopes).contractCode',ctx),'SPX');

ctx.original={ticker:'NDX',source:'public',profiles:[
 {expiration:day(1),contractCode:'NDXP',valuationAt:day(-1),totalOpenInterest:2500},
 {expiration:day(5),contractCode:'NDX',valuationAt:day(-1),totalOpenInterest:3000}]};
ctx.privateChain={ticker:'NDX',source:'private',profiles:[
 {expiration:day(5),contractCode:'NDX',valuationAt:day(-1),totalOpenInterest:100,gammaFlip:100,gammaNet:-900},
 {expiration:day(5),contractCode:'NDXP',valuationAt:day(-1),totalOpenInterest:110,gammaFlip:103,gammaNet:-250}]};
vm.runInContext('macroDatabase.__options={markets:[original]};window.__optSources={};window.__privateOptionChains={NDX:privateChain};window.__optExpiration=null;',ctx);
const calc=code=>vm.runInContext(code,ctx);
assert.equal(calc('optionSourceView(original).source'),'private');
ctx.original.profiles[1].gammaFlip=120;
ctx.original.profiles[1].gammaNet=1200;
ctx.original.profiles[1].expectedRanges={};
assert.equal(calc('optionSourceView(original).source'),'private','Same-session Tradytics chain has priority over Yahoo metrics');
assert.equal(calc('optionExpiryChoices(optionSourceView(original)).length'),3);
calc('window.__optExpiration=optionProfileKey(original.profiles[1])');
assert.equal(calc('optionsSelectedProfile(optionSourceView(original)).gammaFlip'),100);
calc('window.__optExpiration=optionProfileKey(original.profiles[0])');
assert.equal(calc('optionSourceView(original).source'),'public');
calc("window.__optExpiration=null;window.__optSources.NDX='public'");
assert.equal(calc('optionSourceView(original).source'),'public');
ctx.privateChain.profiles.forEach(p=>p.valuationAt=day(-4));
calc('window.__optSources.NDX=""');
assert.equal(calc('optionSourceView(original).source'),'public');
