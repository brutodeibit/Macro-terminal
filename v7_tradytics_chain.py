"""Private, dated Tradytics chain adapter. Never written into a public feed."""
from collections import defaultdict
from datetime import datetime
import math
import re
from zoneinfo import ZoneInfo

from expected_move import attach_option_ranges

NY = ZoneInfo("America/New_York")
ROOTS = {"SPX": {"SPX", "SPXW"}, "NDX": {"NDX", "NDXP"}, "DJX": {"DJX", "DJXW"},
         "RUT": {"RUT", "RUTW"}, "VIX": {"VIX", "VIXW"}}
SOURCE = "Tradytics · cadena al cierre"
CHAIN_URL = "https://tradytics.com/docs/options-contracts/options-chain"


def _number(value, positive=False):
    return value if type(value) in (float, int) and math.isfinite(value) and (value>0 if positive else value>=0) else None


def normalize_chain(payload, symbol, day):
    import market_features as mf

    if not isinstance(payload, dict) or not isinstance(payload.get("data"), list) or not day:
        return None
    clock = datetime.fromisoformat(day + "T16:00:00").replace(tzinfo=NY)
    meta = payload.get("meta") or {}
    if not isinstance(meta, dict) or meta.get("date") not in (None, day):
        return None
    rows = payload["data"]
    paginated = bool(payload.get("next_cursor") or meta.get("next_cursor")) or len(rows)>=1000
    groups = defaultdict(list)
    identifiers = set()
    for raw in rows:
        if not isinstance(raw,dict) or raw.get("symbol", symbol) != symbol:
            return None
        match = re.fullmatch(r"([A-Z]{1,6})(\d{6})([CP])(\d{8})", str(raw.get("contract","")))
        if not match or match[1] not in ROOTS.get(symbol,{symbol}):
            return None
        expiry, strike = raw.get("expiry"), _number(raw.get("strike"),positive=True)
        if not expiry or strike is None or expiry[2:].replace("-","") != match[2] or int(match[4])/1000 != strike:
            return None
        if raw["contract"] in identifiers or raw.get("type") != {"C":"call","P":"put"}[match[3]]:
            return None
        identifiers.add(raw["contract"])
        quote_at = str(raw.get("updated_at") or "")
        if quote_at:
            try:
                stamp=datetime.fromisoformat(quote_at.replace("Z","+00:00"))
                if stamp.tzinfo is None or stamp.astimezone(NY).date()!=clock.date():
                    return None
            except ValueError:
                return None
        groups[(expiry,match[1])].append(raw)
    if not groups:
        return None
    last_expiry=max(expiry for expiry,_ in groups)
    profiles=[]
    for (expiry,root), contracts in sorted(groups.items()):
        exp, years, am = mf._option_expiration_bounds(expiry,root,clock)
        spot_values={_number(r.get("underlying_price"),positive=True) for r in contracts} - {None}
        if years<=0 or len(spot_values)!=1:
            continue
        spot=spot_values.pop()
        if symbol=="DJX" and spot>3000:
            spot/=100
        mapped=[]
        for r in contracts:
            iv=_number(r.get("iv"),positive=True)
            oi,vol=_number(r.get("open_interest")),_number(r.get("volume"))
            delta=r.get("delta")
            mapped.append(dict(strike=r["strike"],type="C" if r["type"]=="call" else "P",
                openInterest=oi or 0,oiDataAvailable=oi is not None,volume=vol or 0,volumeDataAvailable=vol is not None,
                iv=iv if iv and iv<3 else None,gamma=_number(r.get("gamma")),
                vega=_number(r.get("vega")),delta=delta if type(delta) in (int,float) and -1<=delta<=1 else None,
                bid=_number(r.get("bid")),ask=_number(r.get("ask")),expiration=exp))
        if not any(.75<r["strike"]/spot<1.25 for r in mapped):
            continue
        p=mf._option_summary(mapped,spot,exp,valuation_time=clock,reprice=not am and symbol!="VIX")
        complete=not (paginated and expiry==last_expiry)
        oi_complete=all(r["oiDataAvailable"] for r in mapped)
        p.update(contractCode=root,observedAt=day,expirationAt=exp.isoformat(),
                 expirationPrecision="assumed_standard_close",underlyingClose=spot,
                 source=SOURCE,sourceUrl=CHAIN_URL,dataStatus="HISTÓRICA · cadena Tradytics al cierre",
                 gexCurrency="USD",gexUnit="USD per 1% underlying move",
                 oiCoveragePct=100*sum(r["oiDataAvailable"] for r in mapped)/len(mapped),
                 modelScope="Contratos estándar · OI de la sesión previa, griegas del proveedor",
                 chainQuality={"receivedContracts":len(mapped),"distinctStrikes":len({r["strike"] for r in mapped}),
                    "validBidAskContracts":sum(r["bid"] is not None and r["ask"] is not None and 0<r["bid"]<=r["ask"] for r in mapped),
                    "validProviderIvContracts":sum(r["iv"] is not None for r in mapped),"partialPage":not complete})
        mf._option_observed_fields(p,mapped)
        if not complete or not oi_complete or not p.get("totalOpenInterest"):
            for name in ("gammaNet","gammaTotal","gammaPositive","gammaNegative","gammaFlip","zeroGamma","callWall","putWall",
                         "gammaFlipRoots","gammaScenario","gammaFlipSensitivity","gammaFlipDistance","maxPain","maxPainDistance","maxPainDistancePct"):
                p[name]=None
            p["gammaFlipStatus"]="Último vencimiento paginado o interés abierto insuficiente"
        elif am or symbol=="VIX":
            for name in ("gammaFlip","zeroGamma","gammaFlipRoots","gammaScenario","gammaFlipDistance"):
                p[name]=None
            p["gammaFlipStatus"]="La clase de liquidación o el forward requiere un modelo específico"
        profiles.append(p)
    if not profiles:
        return None
    market={"ticker":symbol,"spot":profiles[0]["underlyingClose"],"profiles":profiles,
            "source":SOURCE,"sourceUrl":CHAIN_URL,"asOf":day,"referenceOnly":False,
            "dataStatus":"HISTÓRICA · uso privado","method":"Tradytics · cierre y OI de la sesión anterior. Las páginas parciales conservan strikes, IV y volumen de la muestra."}
    attach_option_ranges(market)
    return day, {"market":market, "partial":paginated}


def normalize_contracts(payload,symbol,day):
    """Current contracts endpoint can omit quotes and underlying price."""
    from market_features import _max_pain
    meta=payload.get('meta') or {}
    if meta.get('date')!=day or meta.get('symbol')!=symbol or not isinstance(payload.get('data'),list):
        return None
    stamp=meta.get('as_of')
    if not stamp or str(stamp)[:10]!=day:return None
    groups=defaultdict(list)
    seen=set()
    for r in payload['data']:
        match=re.fullmatch(r'([A-Z]{1,6})(\d{6})([CP])(\d{8})',str(r.get('contract','')))
        if (not match or match[1] not in ROOTS.get(symbol,{symbol}) or r.get('symbol')!=symbol
            or r.get('expiry','')[2:].replace('-','')!=match[2]
            or _number(r.get('strike'),positive=True)!=int(match[4])/1000
            or r.get('type')!={'C':'call','P':'put'}[match[3]] or r['contract'] in seen):
            return None
        seen.add(r['contract']);groups[r['expiry'],match[1]].append(r)
    partial=bool(payload.get('next_cursor'))
    profiles=[]
    for (expiry,root),rows in sorted(groups.items()):
        strikes={};calls=[];puts=[]
        for r in rows:
            oi=_number(r.get('open_interest'))
            row=dict(strike=r['strike'],type='C' if r['type']=='call' else 'P',openInterest=oi)
            (calls if row['type']=='C' else puts).append(row)
            bar=strikes.setdefault(r['strike'],dict(strike=r['strike'],gex=None))
            side='call' if row['type']=='C' else 'put'
            bar[side+'Oi']=oi;bar[side+'Volume']=None
        p=dict(expiration=expiry,contractCode=root,observedAt=stamp,source=SOURCE,
               sourceUrl='https://tradytics.com/docs/options-contracts/options-contracts',
               dataStatus='HISTÓRICA · contratos Tradytics',strikeMap=sorted(strikes.values(),key=lambda x:x['strike']),
               daysToExpiry=(datetime.fromisoformat(expiry).date()-datetime.fromisoformat(day).date()).days,
               gammaFlipStatus='Falta precio sincronizado del subyacente; griegas disponibles por contrato',
               gammaNet=None,gammaFlip=None,ivAtm=None,
               chainQuality=dict(receivedContracts=len(rows),distinctStrikes=len(strikes),partialPage=partial,
                   validProviderIvContracts=sum(_number(r.get('iv'),positive=True) is not None for r in rows),
                   validBidAskContracts=0,missingOiContracts=sum(r['openInterest'] is None for r in calls+puts)),
               contractAnalytics=[{k:r.get(k) for k in ('contract','type','strike','open_interest','iv','delta','gamma','theta','vega')} for r in rows])
        for name,subset in (('call',calls),('put',puts)):
            valid=[r for r in subset if r['openInterest'] is not None]
            p[name+'Oi']=sum(r['openInterest'] for r in valid) if valid else None
            p[name+'WallOi']=max(valid,key=lambda r:r['openInterest'],default={}).get('strike')
        if p['callOi'] is not None and p['putOi'] is not None:
            p['totalOpenInterest']=p['callOi']+p['putOi']
        p['maxPain']=_max_pain(calls,puts) if not partial and all(r['openInterest'] is not None for r in calls+puts) else None
        profiles.append(p)
    if not profiles:return None
    return day,dict(partial=partial,market=dict(ticker=symbol,spot=None,asOf=stamp,profiles=profiles,
        source=SOURCE,sourceUrl='https://tradytics.com/docs/options-contracts/options-contracts',
        dataStatus='HISTÓRICA · contratos del proveedor',referenceOnly=False,
        method='Contratos, OI y griegas de Tradytics. Sin precio del subyacente ni bid/ask en la ruta actual.'))


def attach_reference_model(market,reference):
    """Explicit equivalent-model scenario using a dated same-session reference close."""
    from copy import deepcopy
    import market_features as mf
    spot=_number(reference.get('spot'),positive=True)
    observed=reference.get('quoteObservedAt')
    if not spot or not observed:return market
    try:
        quote=datetime.fromisoformat(observed.replace('Z','+00:00'))
        if quote.tzinfo is None:return market
        day=quote.astimezone(NY).date().isoformat()
    except (ValueError,TypeError):return market
    output=deepcopy(market)
    for p in output.get('profiles',[]):
        if not p.get('contractAnalytics') or str(p.get('observedAt',''))[:10]!=day:continue
        root=p.get('contractCode');expiry,years,am=mf._option_expiration_bounds(p['expiration'],root,quote)
        if years<=0 or market['ticker']=='VIX' or p['expiration']==day:continue
        if am and root not in ('SPX','NDX'):
            p['gammaFlipStatus']='Clase AM sin convención verificada para este cálculo'
            continue
        rows=[]
        for row in p['contractAnalytics']:
            side='C' if row['type']=='call' else 'P'
            iv=_number(row.get('iv'),positive=True)
            if iv is not None and iv>=3:iv=None
            delta,gamma,vanna,charm=mf._bs_greeks(spot,row['strike'],years,iv,.04,side)
            oi=_number(row.get('open_interest'))
            rows.append(dict(strike=row['strike'],type=side,openInterest=oi or 0,oiDataAvailable=oi is not None,
                volume=0,volumeDataAvailable=False,iv=iv,ivDataAvailable=iv is not None,ivSource="provider",
                gamma=gamma,delta=delta,vanna=vanna,charm=charm,
                vega=gamma*spot*spot*iv*years if gamma is not None and iv is not None else None,expiration=expiry))
        model=mf._option_summary(rows,spot,expiry,valuation_time=quote,reprice=True)
        model['chainQuality']=p['chainQuality']
        mf._option_observed_fields(model,rows)
        partial=p['chainQuality'].get('partialPage') or any(not r['oiDataAvailable'] for r in rows)
        if partial:
            if any(row['oiDataAvailable'] and row['openInterest']>0 for row in rows):
                mf._partial_gamma(model,'Paginación u OI incompletos en la muestra Tradytics')
            for k in ('callWall','putWall','gammaNet','gammaTotal','gammaPositive','gammaNegative','gammaFlip','zeroGamma',
                      'gammaFlipRoots','gammaScenario','gammaFlipSensitivity','maxPain'):
                model[k]=None
            model['gammaFlipStatus']='Muestra paginada o OI incompleto; sin agregado calculable'
        settlement = ('Clase AM: plazo modelado hasta las 09:30 de Nueva York, referencia de apertura de los componentes. '
                      if am else '')
        p.update(model,underlyingClose=spot,valuationAt=quote.isoformat(),expirationAt=expiry.isoformat(),
                 referencePriceSource=reference.get('source'),referencePriceObservedAt=observed,
                 modelScope='Escenario europeo equivalente: IV de Tradytics y cierre de referencia de la misma sesión. '
                            'r=4%, q=0. Horas de cotización individuales sin verificar. '+settlement,
                 gexCurrency='USD',gexUnit='USD per 1% underlying move',
                 dataStatus='OI OBSERVADO + MODELO CON CIERRE DE REFERENCIA')
    attach_option_ranges(output)
    return output
