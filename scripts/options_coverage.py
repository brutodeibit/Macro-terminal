"""Print a reproducible metric-coverage matrix from one saved V7 snapshot."""
import argparse
from collections import Counter
from datetime import date
import json
from pathlib import Path
import re
import sys

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from v7_option_sources import available, has_resolved_flip, numeric

FIELDS=(
 ("GEX neto","gammaNet","M"),
 ("GEX +","gammaPositive","M"),
 ("GEX −","gammaNegative","M"),
 ("Signo","gammaNet","M"),
 ("Flip","gammaFlip","M"),
 ("Call Wall","callWallOi","M"),
 ("Put Wall","putWallOi","M"),
 ("Call Wall Γ","callWall","M"),
 ("Put Wall Γ","putWall","M"),
 ("Max Pain","maxPain","M"),
 ("IV ATM","ivAtm","M"),
 ("Call OI","callOi","P"), ("Put OI","putOi","P"),
 ("Call Vol.","callVolume","P"), ("Put Vol.","putVolume","P"),
 ("P/C OI","putCallOi","M"), ("P/C Vol.","putCallVolume","M"),
 ("OI/strike","strikeOi","P"), ("Vol./strike","strikeVolume","P"),
 ("Γ calculable","gammaCoveragePct","M"),
 ("GEX/strike","strikeGex","M"),
 ("Venc.","expiration","P"),
 ("0DTE","sameDay","P"),
 ("Rango IV","expectedRanges","M"),
 ("Straddle","atmStraddle","M"),
)


def date_only(value):
    try:
        return date.fromisoformat(str(value)[:10])
    except ValueError:
        return None


def state(profile, field, kind, retained, observation_day):
    if field=="gammaFlip" and not available(profile,field) and has_resolved_flip(profile):
        return "R/S" if retained else "S"
    if field in {"gammaNet","gammaPositive","gammaNegative"} and not available(profile,field) and available(profile.get("partialGamma") or {},field):
        return "R/Q" if retained else "Q"
    if field=="gammaFlip" and available(profile,field) and (profile.get("gammaSample") or {}).get("partial"):
        return "R/Q" if retained else "Q"
    if field in {"strikeGex","strikeOi","strikeVolume"}:
        keys={"strikeGex":("gex",),"strikeOi":("callOi","putOi"),"strikeVolume":("callVolume","putVolume")}[field]
        present=any(numeric(r.get(k)) for r in profile.get("strikeMap",[]) for k in keys)
        if present and (profile.get("chainQuality") or {}).get("partialPage"):
            return "R/Q" if retained else "Q"
    elif field=="sameDay":
        if observation_day is None or not profile.get("expiration"):
            return "I"
        return (("R/P" if retained else "P") if date_only(profile.get("expiration"))==observation_day else "N/A")
    elif field in {"expiration","expectedRanges","atmStraddle"}:
        present=bool(profile.get(field))
    elif field in {"totalOpenInterest","totalVolume"}:
        sides=("callOi","putOi") if field=="totalOpenInterest" else ("callVolume","putVolume")
        present=available(profile,field) or any(available(profile,key) for key in sides)
    else:
        present=available(profile,field)
        if present and field=="ivAtm" and "estimated_" in str(profile.get("ivAtmMethod")):
            return "R/E" if retained else "E"
    return "R/"+kind if present and retained else kind if present else "I"


def cells(market, p):
    day=date_only(p.get("referencePriceObservedAt") or p.get("observedAt")
                  or market.get("quoteObservedAt"))
    retained=bool(market.get("retainedChain") or p.get("retainedProfile"))
    return [state(p,field,kind,retained,day) for _,field,kind in FIELDS]


def coverage_fields(p):
    q=p.get("chainQuality") or {}
    return {
        "contracts":q.get("receivedContracts",p.get("chainCount")),
        "strikes":q.get("distinctStrikes",p.get("strikeMapTotalStrikes")),
        "oiContracts":q.get("openInterestReportedContracts"),
        "volumeContracts":q.get("volumeReportedContracts"),
        "oiCoveragePct":p.get("oiCoveragePct"),
        "gammaOiCoveragePct":p.get("gammaOiCoveragePct"),
        "bidAsk":q.get("validBidAskContracts"),
        "normalizationRejected":q.get("rejectedContractsAcrossClasses"),
        "providerIv":q.get("validProviderIvContracts"),
        "settlements":q.get("settlementContracts"),
        "atmIv2Pct":p.get("atmIvContractsWithin2Pct"),
        "atmIvMethod":p.get("ivAtmMethod"),
        "unknownMarketCoverage":q.get("unknownMarketCoverage"),
        "partialPage":q.get("partialPage"),
    }


def missing_reason(market, p):
    quality=p.get("chainQuality") or {}
    if not p.get("expiration") and not market.get("providerAggregate"):
        return market.get("dataStatus") or "Proveedor o contrato sin perfil en la captura"
    reasons=[]
    if not available(p,"gammaNet") and "partialGamma" in p:
        reasons.append("Validación GEX: solo muestra parcial")
    if not has_resolved_flip(p) and not market.get("providerAggregate"):
        scope=p.get("gammaFlipStatus") or "No consta revaloración suficiente en la captura"
        reasons.append("Modelo Flip: "+scope)
    if not available(p,"ivAtm") and not market.get("providerAggregate"):
        reasons.append("IV ATM: sin observaciones cercanas suficientes o sin precio compatible")
    if not p.get("expectedRanges") and not market.get("providerAggregate"):
        reasons.append("Rango: "+str(p.get("expectedRangeReason") or p.get("expectedRangeUnavailable") or "IV, referencia o plazo sin confirmar"))
    if p.get("sourceError"):
        reasons.append("Consulta del vencimiento: "+p["sourceError"])
    for label,field in (("OI","totalOpenInterest"),("Volumen","totalVolume")):
        if not available(p,field) and not market.get("providerAggregate"):
            count=quality.get(("openInterest" if label=="OI" else "volume")+"ReportedContracts")
            evidence=f"{count} filas reportadas" if count is not None else "sin cobertura verificable"
            reasons.append(f"Proveedor {label}: {evidence}")
    return " · ".join(reasons)

def audit_inputs(feed, include_private=False):
    options=feed.get("options",{})
    public={m["ticker"]:m for m in options.get("markets",[])}
    for entry in options.get("catalog",[]):
        code=entry.get("code")
        if code:
            public.setdefault(code,{"ticker":code,"dataStatus":"Instrumento del catálogo sin cadena en esta captura"})
    if not include_private:
        return public,[]
    from v7_futures_options import SPECS,available_markets
    from v7_tradytics_chain import attach_reference_model
    from v7_tradytics_private import cache_path,cached_symbol,SYMBOLS
    path=cache_path()
    import sqlite3
    from contextlib import closing
    references={}
    if path.is_file():
        with closing(sqlite3.connect(path)) as db:
            if db.execute("SELECT 1 FROM sqlite_master WHERE name='option_references'").fetchone():
                references={(ticker,day):json.loads(value) for ticker,day,value in db.execute(
                    "SELECT ticker,day,payload FROM option_references")}
    private=[]
    for symbol in SYMBOLS:
        saved=cached_symbol(path,symbol)
        chain=saved.get("chain")
        if chain:
            reference=references.get((symbol,chain["session"]),public.get(symbol,{}))
            market=attach_reference_model(chain["market"],reference)
            for profile in market["profiles"]:
                profile["retainedProfile"]=True
            private.append(market)
        elif not saved:
            private.append({"ticker":symbol,"source":"Tradytics (privado)",
                            "dataStatus":"Sin observación válida en la caché del proveedor"})
        for scope in ("gamma","gammaExpiry","0dte"):
            if scope in saved:
                agg=saved[scope]
                profiles=[{"expiration":r["expiry"],"gammaNet":r["net"]} for r in agg.get("rows",[])
                          if scope=="gammaExpiry" and r.get("expiry")]
                private.append({"ticker":symbol,"source":"Tradytics (privado) · "+scope,
                    "asOf":agg["session"],"dataStatus":agg.get("scope",""),
                    "providerAggregate":True,"profiles":profiles or [{"gammaNet":agg.get("total"),
                    "gammaFlip":agg.get("levels",{}).get("flip"),
                    **({"expiration":agg["session"]} if scope=="0dte" else {})}]})
    futures=[]
    try:
        futures=available_markets(path.with_name("authorized-futures-options.json"))
    except FileNotFoundError:
        pass
    except (ValueError,TypeError,OSError) as exc:
        private.append({"ticker":"Futuros","source":"Importación local",
                        "dataStatus":"Archivo rechazado · "+type(exc).__name__})
    private.extend(futures)
    for symbol,(venue,_,_) in SPECS.items():
        matched=any(any(re.fullmatch(re.escape(symbol)+r"[FGHJKMNQUVXZ]\d{1,4}",
                                     str(p.get("contractCode") or "").rsplit(" / ",1)[-1])
                        for p in m.get("profiles",[])) for m in futures)
        if not matched:
            private.append({"ticker":symbol+" (futuro)","source":venue,
                            "dataStatus":"Sin cadena autorizada importada para el futuro"})
    for symbol in ("MYM","M2K","FDAX","FDXM","FESX","FXXP"):
        private.append({"ticker":symbol+" (futuro)","source":"Catálogo de revisión",
                        "dataStatus":"Futuro de referencia. Sin cadena de opciones sobre este futuro verificada."})
    return public,private


def report(feed, detail=False, include_private=False):
    public,private=audit_inputs(feed,include_private)
    print("P = dato o modelo de proveedor, M = cálculo, E = estimación, Q = parcial, R = histórico, "
          "S = sin cruce, N/A = no aplicable, I = ausente o insuficiente. La cobertura de filas "
          "recibidas puede ser mayor que la cobertura verificable del mercado. Fecha de corte por fila.")
    print()
    columns=["Instrumento","Fuente","Observación / captura"]+[label for label,_,_ in FIELDS]+["Cobertura y motivo"]
    print("| "+" | ".join(columns)+" |")
    print("|"+"|".join(["---"]*len(columns))+"|")
    tally=Counter()
    for market in [*public.values(),*private]:
        ticker=market["ticker"]
        for m in [market,*market.get("alternativeChains",[])]:
            profiles=m.get("profiles") or [{}]
            if m.get("lastValidProfiles"):
                profiles=[*profiles,*({**p,"retainedProfile":True} for p in m["lastValidProfiles"])]
            if detail:
                for p in profiles:
                    row=cells(m,p)
                    if m.get("providerAggregate"):
                        row=[x if x not in ("M","E") else "P" for x in row]
                    tally.update(row)
                    quality=", ".join(f"{k}={v}" for k,v in coverage_fields(p).items() if v is not None)
                    reason=" · ".join(filter(None,[str(p.get("bucket") or ""),
                        p.get("gammaFlipStatus"),p.get("oiStatus"),m.get("dataStatus"),
                        (p.get("partialGamma") or {}).get("reason"),missing_reason(m,p)]))
                    stamp=str(p.get("observedAt") or p.get("valuationAt") or p.get("asOf") or m.get("asOf") or "—")
                    title=f"{ticker} {p.get('contractCode','')} {p.get('expiration','')}".strip()
                    source=p.get("source") or m.get("source") or "—"
                    if m.get("requestedSymbol"):
                        source += f" · solicitado {m['requestedSymbol']} / reconocido {m.get('recognizedSymbol') or 'no informado'}"
                    candles=(feed.get("options",{}).get("indexCandles") or {}).get(ticker,{})
                    if not candles.get("candles"):
                        prints=feed.get("darkPoolPrints") or {}
                        asset=prints.get("europePrice") if ticker=="EXSA" else (prints.get("assets") or {}).get(ticker)
                        candles=((asset or {}).get("ohlcTimeframes") or {}).get("1d",{})
                    chart=("Velas 1D "+str(candles.get("observedAt") or "sin fecha")
                           if p.get("priceBasis")!="futures" and candles.get("candles")
                           else "Mapa de niveles si hay referencias del contrato")
                    fields=[title,source,stamp,*row,quality+" · "+reason+" · "+chart]
                    print("| "+" | ".join(str(x).replace("|","/").replace("\n"," ") for x in fields)+" |")
            else:
                ranks={"N/A":0,"I":1,"R/S":2,"S":3,"R/P":4,"R/M":4,"R/E":4,"R/Q":4,"Q":5,"E":6,"P":7,"M":7}
                row=[max(col,key=lambda status:ranks[status]) for col in zip(*(cells(m,p) for p in profiles))]
                print("| "+" | ".join([ticker,m.get("source") or "—",str(m.get("asOf") or "—")[:10],
                                       *row,f"{len(m.get('profiles',[]))} perfiles · {m.get('dataStatus') or '—'}"])+" |")
    spx=public.get("SPX",{}).get("aggregateExposure")
    if spx:
        print()
        print(f"SPX agregado {spx['source']} · {spx['observedAt']} · GEX {spx.get('netGex')} · "
              f"Flip {spx.get('gexFlipPrice')}. Universo de vencimientos sin desglose confirmado.")
    if detail:
        print()
        print("Recuento de celdas por estado · "+", ".join(f"{k}: {v}" for k,v in sorted(tally.items())))


def compare(before, after):
    """Keep the same counting rules for both snapshots."""
    metrics=(("GEX", "gammaNet"), ("GEX parcial", "partialGamma"), ("Flip", "gammaFlip"),
             ("Sin cruce", "noCross"), ("IV ATM","ivAtm"), ("Rango IV","expectedRanges"),
             ("Muros OI","oiWalls"), ("Muros GEX","gexWalls"), ("Max Pain","maxPain"))
    def counts(market):
        counts=Counter()
        for p in market.get("profiles", []):
            counts['profiles']+=1
            for _, field in metrics:
                status={
                    "noCross":str(p.get("gammaFlipStatus","")).startswith("No sign change"),
                    "oiWalls":any(available(p,key) for key in ("callWallOi","putWallOi")),
                    "gexWalls":any(available(p,key) for key in ("callWall","putWall")),
                    "partialGamma":available(p.get("partialGamma") or {},"gammaNet"),
                    "expectedRanges":bool(p.get("expectedRanges")),
                }
                counts[field]+=status[field] if field in status else available(p,field)
        return counts
    print("Cada cifra cuenta perfiles guardados antes → después. La matriz por contrato indica fecha, fuente y estado.")
    print("| Activo | Perfiles | "+" | ".join(label for label,_ in metrics)+" |")
    print("|"+"|".join(["---"]*(2+len(metrics)))+"|")
    a,b=({m['ticker']:m for m in d['options']['markets']} for d in (before,after))
    for symbol in dict.fromkeys([*a,*b]):
        x,y=counts(a.get(symbol,{})),counts(b.get(symbol,{}))
        print("| "+symbol+" | "+" | ".join(f"{x[key]} → {y[key]}" for key in ("profiles",*(k for _,k in metrics)))+" |")
    print()


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("snapshot",type=Path)
    cli.add_argument("--detail",action="store_true")
    cli.add_argument("--before",type=Path,help="Añade la comparación con el snapshot anterior.")
    cli.add_argument("--local-private",action="store_true",help="Incluye caché local. El resultado es privado.")
    cli.add_argument("--output",type=Path,help="Guardar Markdown UTF-8, sin imprimir datos por consola.")
    args=cli.parse_args()
    feed=json.loads(args.snapshot.read_text(encoding="utf-8-sig"))
    before=json.loads(args.before.read_text(encoding="utf-8-sig")) if args.before else None
    def render():
        if before:
            compare(before,feed)
        report(feed,args.detail,args.local_private)
    if args.output:
        from contextlib import redirect_stdout
        with args.output.open("w",encoding="utf-8") as target,redirect_stdout(target):
            render()
    else:
        render()
