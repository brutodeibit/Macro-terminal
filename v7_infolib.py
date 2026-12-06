"""Provider-reported off-exchange rows; date precision only until timezone verified."""
from datetime import datetime, timezone
import math
from collections import Counter

URL='https://infolib.org/market-dashboard/get-darkpools-raw'

def normalize(row):
    try:
        stamp=datetime.strptime(row['date'],'%Y-%m-%d %I:%M %p')
        price=float(row['price']);size=float(row['size']);value=float(row['avg_paid'])
        if not all(math.isfinite(x) and x>0 for x in (price,size,value)):return None
        if abs(price*size-value)>max(1,price*size*.001):return None
        return dict(ticker=row['symbol'],timestamp=stamp.date().isoformat(),reportedTime=row['date'],
                    timestampPrecision='date',timezone=None,price=price,size=size,notional=price*size,
                    side='UNKNOWN',realPrint=True,source='InfoLib · provider-reported print',sourceUrl=URL,
                    providerId=str(row['id']) if row.get('id') is not None else None,
                    sourceMode='PROVIDER_REPORTED',sideBasis='Direction and institution not disclosed',
                    priceBasis='Provider reported price; execution venue not disclosed')
    except (ValueError,KeyError,TypeError):return None

def identity(p):
    # IDs are authoritative only within a provider and symbol. Without an ID,
    # the identical row count is a lower-bound multiplicity, not a unique tape ID.
    if p.get('providerId'):
        return (p.get('source'),p.get('ticker'),'id',p['providerId'])
    return (p.get('source'),p.get('ticker'),p.get('reportedTime') or p.get('timestamp'),p.get('price'),p.get('size'))


def merge_prints(existing, incoming):
    counts=Counter(identity(p) for p in existing)
    seen=Counter()
    result=list(existing)
    for p in incoming:
        key=identity(p)
        seen[key]+=1
        if p.get('providerId') and seen[key]>1:
            continue
        if seen[key]>counts[key]:
            result.append(p)
    return sorted(result,key=lambda p:str(p.get('timestamp','')))[-300:]


def update(feed):
    import market_features as mf
    rows=mf.get(URL,{'limit':2000}).json().get('raw',[])
    normalized=[p for row in rows if (p:=normalize(row))]
    if not normalized:raise ValueError('No valid provider rows')
    section=feed.setdefault('darkPoolPrints',{});assets=section.setdefault('assets',{})
    fetched = datetime.now(timezone.utc).isoformat()
    visible = []
    for symbol,asset in assets.items():
        incoming=[p for p in normalized if p['ticker']==symbol]
        existing=asset.get('prints',[])
        asset['prints']=merge_prints(existing,incoming)
        if incoming:
            asset['printCount'] = len(asset['prints'])
            asset['shareCount'] = sum(float(p.get('size') or 0) for p in asset['prints'])
            asset['notional'] = sum(float(p.get('notional') or 0) for p in asset['prints'])
            asset['observedAt'] = max(p['timestamp'] for p in asset['prints'] if p.get('sourceMode')=='PROVIDER_REPORTED')
            asset['fetchedAt'] = fetched
            asset['dataStatus'] = 'PROVIDER REPORTED · InfoLib · fecha ' + asset['observedAt']
            asset['note'] = ('InfoLib: filas reportadas por el proveedor; no verificadas contra un tape consolidado. '
                             'Sin zona horaria ni venue documentados: solo fecha, sin inferir BUY/SELL o instituciones.')
        visible.extend(asset['prints'])
    section['prints'] = sorted(visible, key=lambda p: str(p.get('timestamp', '')), reverse=True)[:300]
    section['visiblePrintCount'] = len(visible)
    section['sources'] = list(dict.fromkeys(section.get('sources', []) + ['InfoLib']))
    section['dataStatus'] = 'PARTIAL · provider-reported rows; other sources may be stale or unavailable'
    section['infolib']={'fetchedAt':fetched,'rows':len(normalized),'sourceUrl':URL,
                       'visibleRows':sum(p.get('sourceMode') == 'PROVIDER_REPORTED' for p in visible),
                       'note':'Partial provider sample; identical rows without IDs are retained by observed multiplicity, not assumed unique between polls. Provider-reported rows. Timezone not supplied: plotted by date only on daily charts; no BUY/SELL or institution inference.'}
