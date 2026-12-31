"""OHLC timeframes; 4h bars aggregate observations within exchange sessions."""
import math
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

def candles_from_series(series):
    q=(series.get('indicators',{}).get('quote') or [{}])[0]
    out=[]
    for i,ts in enumerate(series.get('timestamp',[])):
        values={k:q.get(k,[])[i] if i<len(q.get(k,[])) else None for k in ('open','high','low','close')}
        if all(isinstance(v,(int,float)) and math.isfinite(v) for v in values.values()):
            if values['low']<=min(values['open'],values['close'])<=max(values['open'],values['close'])<=values['high']:
                out.append({'ts':ts,**values})
    return sorted(out,key=lambda x:x['ts'])

def four_hour(candles, exchange_zone):
    zone=ZoneInfo(exchange_zone);sessions={}
    for c in candles:
        day=datetime.fromtimestamp(c['ts'],zone).date()
        sessions.setdefault(day,[]).append(c)
    result=[]
    for day,rows in sorted(sessions.items()):
        anchor=rows[0]['ts'];groups={}
        for c in rows:groups.setdefault(int((c['ts']-anchor)//14400),[]).append(c)
        for _,group in sorted(groups.items()):
            result.append({'ts':group[0]['ts'],'open':group[0]['open'],
                'high':max(c['high'] for c in group),'low':min(c['low'] for c in group),
                'close':group[-1]['close'],'observations':len(group)})
    return result

def update(feed,get):
    section = feed.setdefault('darkPoolPrints', {})
    assets = section.get('assets', {})
    europe = section.setdefault('europePrice', {})
    for symbol,asset in [*assets.items(), ('EXSA.DE', europe)]:
        frames=asset.setdefault('ohlcTimeframes',{})
        intervals = [('1d','3mo')] if symbol == 'EXSA.DE' else [('1d','1y'),('1h','60d')]
        for frame,period in intervals:
            try:
                params = {'range':period, 'interval':frame}
                if symbol != 'EXSA.DE':
                    params['includePrePost'] = 'false'
                try:
                    payload=get('https://query1.finance.yahoo.com/v8/finance/chart/'+symbol, params).json()
                except OSError:
                    if symbol != 'EXSA.DE':
                        raise
                    payload=get('https://query2.finance.yahoo.com/v8/finance/chart/'+symbol, params).json()
                series=(payload.get('chart',{}).get('result') or [{}])[0]
                if symbol == 'EXSA.DE' and (series.get('meta', {}).get('symbol') != symbol
                                           or series.get('meta', {}).get('currency') != 'EUR'):
                    raise ValueError('Expected EXSA.DE in EUR')
                candles=candles_from_series(series)
                if not candles:raise ValueError('No valid OHLC')
                zone=series.get('meta',{}).get('exchangeTimezoneName','America/New_York')
                meta={'source':'Yahoo Finance','observedAt':datetime.fromtimestamp(candles[-1]['ts'],timezone.utc).isoformat(),
                      'fetchedAt':datetime.now(timezone.utc).isoformat(),'timezone':zone,'status':'delayed'}
                frames[frame]={**meta,'candles':candles}
                if frame=='1h':
                    frames['4h']={**meta,'status':'calculated','candles':four_hour(candles,zone),
                                  'method':'1h OHLC aggregated from session start; final session bar may be shorter than 4h.'}
                else:
                    asset.update(ohlc=candles,ohlcSource='Yahoo Finance · daily OHLC',ohlcObservedAt=meta['observedAt'],
                                 priceSeries=[{'ts':c['ts'],'price':c['close']} for c in candles])
            except Exception as exc:
                asset.setdefault('ohlcErrors',{})[frame]=str(exc)[:160]
                continue
            asset.setdefault('ohlcErrors',{}).pop(frame,None)

# Index candles belong to options, never to the list of TRF instruments.
INDEX_CHARTS = {"NDX":"^NDX", "SPX":"^GSPC", "RUT":"^RUT", "VIX":"^VIX",
                "DAX":"^GDAXI", "SX5E":"^STOXX50E", "SXXP":"^STOXX"}

def option_candles(feed, chart, force=False):
    section = feed.setdefault("options", {})
    series = section.setdefault("indexCandles", {})
    markets = {m["ticker"] for m in section.get("markets", [])}
    symbols = {**INDEX_CHARTS, "DJX":"^DJI", **{k:k for k in ("TLT","SGOV","HYG","LQD","FEZ","EWG","IBIT")}}
    def collect(pair):
        ticker, symbol = pair
        if ticker not in markets:
            return
        old = series.get(ticker, {})
        now = datetime.now(timezone.utc)
        try:
            if old.get("symbol") != symbol:
                old = {}
            if not force and old.get("candles") and old.get("observedAt","")[:10] == now.date().isoformat():
                return
            last = old.get("attemptedAt") or old.get("fetchedAt")
            if not force and last and 0 <= (now-datetime.fromisoformat(last)).total_seconds() < 3600:
                return
            response = chart(symbol) or {}
            if not response:
                raise ValueError("Sin respuesta OHLC del proveedor")
            meta = response.get("meta", {})
            if meta.get("symbol") != symbol or meta.get("instrumentType") != ("INDEX" if symbol.startswith("^") else "ETF"):
                raise ValueError("Símbolo o clase no verificados")
            bars = candles_from_series(response)
            if len(bars) < 5 or any(bar["low"] <= 0 for bar in bars):
                raise ValueError("Serie OHLC insuficiente")
            if bars[-1]["ts"] > now.timestamp()+60 or (old.get("candles") and bars[-1]["ts"] < old["candles"][-1]["ts"]):
                raise ValueError("Fecha futura o anterior al histórico")
            if len({bar["ts"] for bar in bars}) != len(bars):
                raise ValueError("Timestamps OHLC duplicados")
            if ticker == "DJX":
                bars = [{**bar, **{k:bar[k]/100 for k in ("open","high","low","close")}} for bar in bars]
            series[ticker] = {"scale":0.01 if ticker=="DJX" else 1, "symbol":symbol, "source":"Yahoo Finance", "status":"delayed",
                "sourceUrl":"https://finance.yahoo.com/quote/"+symbol+"/history/",
                "timezone":meta.get("exchangeTimezoneName"), "fetchedAt":now.isoformat(),
                "observedAt":datetime.fromtimestamp(bars[-1]["ts"],timezone.utc).isoformat(),
                "candles":bars[-70:]}
        except (ValueError, KeyError, TypeError, OSError, OverflowError, AttributeError, IndexError) as exc:
            series[ticker] = {**old, "lastError":str(exc)[:100] if type(exc) is ValueError else type(exc).__name__, "attemptedAt":now.isoformat()}

    from concurrent.futures import ThreadPoolExecutor
    with ThreadPoolExecutor(max_workers=2) as pool:
        list(pool.map(collect, symbols.items()))
