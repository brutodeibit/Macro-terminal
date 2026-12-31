"""Private authorized futures-option imports, never website harvesting.

All prices in native quote points; cash exposure is currency per 1% forward
move. Series must be normalized by the authorized supplier before import.
"""
from collections import defaultdict
from datetime import datetime, timezone
from functools import lru_cache
import json
import math
from pathlib import Path
import re
from urllib.parse import urlparse

from expected_move import attach_option_ranges
from v7_eurex_model import implied_total_vol, number
from v7_quant import gamma_flip

# Value of one quoted point. A US Treasury quote is per $100 face value.
# EUR 100,000 Eurex bond futures are quoted in percentage points of par.
SPECS = {
    "ES": ("CME", 50, "USD"), "MES": ("CME", 5, "USD"),
    "NQ": ("CME", 20, "USD"), "MNQ": ("CME", 2, "USD"),
    "YM": ("CBOT", 5, "USD"), "RTY": ("CME", 50, "USD"),
    "GC": ("COMEX", 100, "USD"), "MGC": ("COMEX", 10, "USD"), "SI": ("COMEX", 5000, "USD"),
    "CL": ("NYMEX", 1000, "USD"), "B": ("ICE Futures Europe", 1000, "USD"),
    "BTC": ("CME", 5, "USD"), "MBT": ("CME", .1, "USD"),
    "ETH": ("CME", 50, "USD"), "MET": ("CME", .1, "USD"),
    "ZT": ("CBOT", 2000, "USD"), "ZF": ("CBOT", 1000, "USD"), "ZN": ("CBOT", 1000, "USD"),
    "TN": ("CBOT", 1000, "USD"), "ZB": ("CBOT", 1000, "USD"), "UB": ("CBOT", 1000, "USD"),
    "FGBS": ("Eurex", 1000, "EUR"), "FGBM": ("Eurex", 1000, "EUR"),
    "FGBL": ("Eurex", 1000, "EUR"), "FGBX": ("Eurex", 1000, "EUR"),
}


def aware(raw):
    dt = datetime.fromisoformat(raw.replace("Z", "+00:00"))
    if dt.tzinfo is None:
        raise ValueError("Se necesita un timestamp con zona horaria")
    return dt.astimezone(timezone.utc)


def positive(x):
    return number(x) and x > 0


def model_futures(rows, future_price, years, discount, multiplier, *, complete=True):
    """IV/gamma reference on the exact futures delivery, not cash spot."""
    priced = []
    for row in rows:
        k, side = row["strike"],row["type"]
        iv = row.get("iv")
        origin = "provider" if positive(iv) and iv<3 else None
        if origin is None and positive(row.get("settlementPrice")) and positive(discount):
            total = implied_total_vol(row["settlementPrice"],future_price,k,discount,side)
            iv = total/math.sqrt(years) if total is not None else None
            origin = "Black-76 settlement" if positive(iv) and iv<3 else None
        if origin is None:
            iv=None
        gamma=None
        if iv is not None and positive(discount):
            v=iv*math.sqrt(years)
            d1=math.log(future_price/k)/v+v/2
            gamma=discount*math.exp(-d1*d1/2)/(math.sqrt(2*math.pi)*future_price*v)
        priced.append({**row,"iv":iv,"gamma":gamma,"ivSource":origin})
    valid=[r for r in priced if r["iv"] is not None]
    near=[min((r for r in valid if r["type"]==side),key=lambda r:abs(r["strike"]-future_price),default=None)
          for side in ("C","P")]
    iv_atm=50*sum(r["iv"] for r in near) if all(near) and all(abs(r["strike"]/future_price-1)<=.02 for r in near) else None
    oi=sum(r["openInterest"] or 0 for r in priced)
    covered=sum(r["openInterest"] or 0 for r in priced if r["gamma"] is not None)
    answer={"ivAtm":iv_atm,"gammaFlip":None,"gammaNet":None,"gammaFlipStatus":"Datos de OI/IV o descuento insuficientes",
            "gammaOiCoveragePct":100*covered/oi if oi else None,
            "ivCoveragePct":100*len(valid)/len(rows) if rows else None,
            "providerIvCoveragePct":100*sum(r["ivSource"]=="provider" for r in priced)/len(rows) if rows else None}
    if not positive(discount):
        answer["gammaFlipStatus"]="Falta descuento correspondiente a la liquidación y al vencimiento"
    elif complete and all(r["openInterest"] is not None for r in priced) and oi and covered/oi>=.90:
        result=gamma_flip(priced,future_price,years,rate=-math.log(discount)/years,
                          multiplier=multiplier,forward_discount=discount)
        answer.update(result,gammaNet=sum((1 if r["type"]=="C" else -1)*(r["openInterest"] or 0)
                       *(r["gamma"] or 0)*multiplier*future_price**2*.01 for r in priced))
    elif not complete:
        answer["gammaFlipStatus"]="Universo parcial · sin estimación de GEX neto ni Gamma Flip"
    return priced,answer


def normalize_snapshot(item):
    from market_features import _max_pain
    from expected_move import atm_straddle

    root=item["futureRoot"]
    exchange,multiplier,currency=SPECS[root]
    if item["exchange"]!=exchange or item["multiplier"]!=multiplier or item["currency"]!=currency:
        raise ValueError("Mercado, moneda o valor del punto incompatible")
    contract,option=item["underlyingContract"],item["contractCode"]
    if not re.fullmatch(re.escape(root)+r"[FGHJKMNQUVXZ]\d{2,4}",contract) or not re.fullmatch(r"[A-Z0-9]{1,14}", option):
        raise ValueError("Se necesita el contrato de futuro con mes/año y la clase de opción")
    source=item["source"]
    url=urlparse(item["sourceUrl"])
    if not isinstance(source,str) or not source or url.scheme!="https" or not url.hostname or url.username or url.query:
        raise ValueError("Identificar la fuente autorizada por su nombre y una URL HTTPS sin credenciales")
    observed,expiry=aware(item["observedAt"]),aware(item["expirationAt"])
    if observed>datetime.now(timezone.utc) or expiry<=observed:
        raise ValueError("La fecha observada debe preceder al vencimiento y a la captura")
    future_price=item.get("futurePrice")
    if item.get("exerciseStyle") not in {"European","American"} or not positive(future_price):
        raise ValueError("Se necesita estilo de ejercicio y precio positivo del mismo futuro")
    discount=item.get("discountFactor")
    premium=item.get("premiumStyle")
    if item["exerciseStyle"]=="European" and premium not in {"premium_paid","futures_style"}:
        raise ValueError("Prima europea: especificar premium_paid o futures_style")
    if premium=="futures_style":
        if discount not in (None,1):
            raise ValueError("Prima futures-style: no se descuenta por segunda vez")
        discount=1
    if discount is not None and (not positive(discount) or not .5<=discount<=1.5):
        raise ValueError("Factor de descuento fuera de rango")
    years=(expiry-observed).total_seconds()/(365*86400)
    rows=[]
    seen=set()
    for r in item["rows"]:
        key=(r["strike"],r["type"])
        if key in seen or not positive(key[0]) or key[1] not in {"C","P"}:
            raise ValueError("Strike duplicado o contrato inválido")
        seen.add(key)
        for field in ("openInterest","volume","settlementPrice","bid","ask","iv"):
            value=r.get(field)
            if value is not None and (not number(value) or value<0):
                raise ValueError("Campo inválido: "+field)
        rows.append({**r,"openInterest":r.get("openInterest")})
    if not rows:
        raise ValueError("Sin filas")
    complete=item.get("complete") is True
    p={"expiration":expiry.date().isoformat(),"expirationAt":expiry.isoformat(),
       "expirationPrecision":"provider_timestamp","observedAt":observed.isoformat(),"daysToExpiry":365*years,
       "contractCode":option+" / "+contract,"spot":future_price,"source":source,
       "sourceUrl":item["sourceUrl"],"gexCurrency":currency,
       "gexUnit":currency+" per 1% underlying move",
       "modelScope":("Serie completa declarada por el proveedor" if complete else "Muestra parcial"),
       "priceBasis":"futures","dataStatus":"HISTÓRICA · importación autorizada"}
    for side,label in (("C","call"),("P","put")):
        subset=[r for r in rows if r["type"]==side]
        for field,display in (("openInterest","Oi"),("volume","Volume")):
            vals=[r[field] for r in subset if r.get(field) is not None]
            p[label+display]=sum(vals) if vals else None
        p[label+"WallOi"]=max((r for r in subset if positive(r["openInterest"])),
                               key=lambda r:r["openInterest"],default={}).get("strike")
    if all(p[k] is not None for k in ("callOi","putOi")):
        p["totalOpenInterest"]=p["callOi"]+p["putOi"]
    if all(p[k] is not None for k in ("callVolume","putVolume")):
        p["totalVolume"]=p["callVolume"]+p["putVolume"]
    if p.get("totalOpenInterest"):
        c, q=([r for r in rows if r["type"]==side] for side in ("C","P"))
        p["maxPain"]=_max_pain(c,q)
    p["atmStraddle"]=atm_straddle(rows,future_price)
    if item["exerciseStyle"]=="European":
        rows, modeled=model_futures(rows,future_price,years,discount,multiplier,complete=complete)
        p.update(modeled)
    else:
        ivs=[r["iv"] for r in rows if positive(r.get("iv")) and r["iv"]<3 and abs(r["strike"]/future_price-1)<=.01]
        p.update(ivAtm=100*sum(ivs)/len(ivs) if ivs else None,
                 gammaFlipStatus="Ejercicio americano; Black-76 inadecuado")
    strikes={}
    for r in rows:
        k=r["strike"]
        bar=strikes.setdefault(k,{"strike":k,"gex":None})
        label="call" if r["type"]=="C" else "put"
        bar.update({label+"Oi":r["openInterest"],label+"Volume":r.get("volume")})
        if r.get("gamma") is not None and r["openInterest"] is not None:
            bar[label+"Gex"]=(1 if label=="call" else -1)*r["gamma"]*r["openInterest"]*multiplier*future_price**2*.01
    for bar in strikes.values():
        values=[bar[k] for k in ("callGex","putGex") if k in bar]
        sides=sum(k in bar for k in ("callOi","putOi"))
        if values and len(values)==sides:
            bar["gex"]=sum(values)
    p["strikeMap"]=sorted(strikes.values(),key=lambda x:x["strike"])
    p["chainQuality"]={"receivedContracts":len(rows),"distinctStrikes":len(strikes),
                       "missingOiContracts":sum(r["openInterest"] is None for r in rows),
                       "validBidAskContracts":sum(positive(r.get("bid")) and positive(r.get("ask")) and r["bid"]<=r["ask"] for r in rows),
                       "settlementContracts":sum(positive(r.get("settlementPrice")) for r in rows)}
    return (root,contract,observed,p)


@lru_cache(maxsize=3)
def _load(path, identity):
    data=json.loads(path.read_text(encoding="utf-8-sig"))
    if not isinstance(data,list):
        raise ValueError("El archivo requiere una lista de snapshots normalizados")
    by_future=defaultdict(list)
    for item in data:
        root,contract,observed,profile=normalize_snapshot(item)
        by_future[(root,contract,profile["source"])].append((observed,profile))
    markets=[]
    for (root,contract,source), captures in by_future.items():
        latest={}
        for observed,p in sorted(captures,key=lambda entry:entry[0]):
            latest[(p["contractCode"],p["expirationAt"])]=observed,p
        observed,newest=max(latest.values(),key=lambda value:value[0])
        market={"ticker":SPECS[root][0].split()[0]+":"+contract,"family":"Futuros · opciones",
                "spot":newest["spot"],"name":contract+" · "+SPECS[root][0],
                "dataStatus":"HISTÓRICA · fichero local", "asOf":observed.isoformat(),"source":source,
                "sourceUrl":newest["sourceUrl"],"profiles":[p for _,p in latest.values()],
                "method":"Opciones del futuro indicado. Liquidaciones y multiplicadores conservan su unidad original."}
        attach_option_ranges(market)
        markets.append(market)
    if len({m["ticker"] for m in markets})!=len(markets):
        raise ValueError("Identificar una sola fuente por contrato en el fichero local")
    return markets


def available_markets(path: Path):
    info=path.stat()
    if info.st_size>12_000_000:
        raise ValueError("Instantánea demasiado grande")
    return _load(path,(info.st_mtime_ns,info.st_size))
