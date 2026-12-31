"""Official Eurex OI chains; separately labelled settlement-derived scenarios."""
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo
import json
import math
from bs4 import BeautifulSoup

PRODUCTS = {
 'DAX': ('ODAX', 'https://www.eurex.com/ex-en/markets/idx/dax/DAX-Options-70044'),
 'SX5E': ('OESX', 'https://www.eurex.com/ex-en/markets/idx/stx/euro-stoxx-50-derivatives/products/EURO-STOXX-50-Index-Options-69660'),
 'SXXP': ('OXXP', 'https://www.eurex.com/ex-en/markets/idx/stx/stoxx-europe-600/products/STOXX-Europe-600-Index-Options-70284'),
 'EXS1': ('EXS1', 'https://www.eurex.com/ex-en/markets/etf-etc/eqt-idx-etfs/iShares-Core-DAX-UCITS-DE-Options-944928'),
 'EUN2': ('EUN2', 'https://www.eurex.com/ex-en/markets/etf-etc/eqt-idx-etfs/iShares-Core-EURO-STOXX-50-UCITS-Options-944948'),
 'EXSA': ('EXSA', 'https://www.eurex.com/ex-en/markets/etf-etc/eqt-idx-etfs/iShares-STOXX-Europe-600-UCITS-DE-Options-946866'),
}
FUTURES_OPTIONS = {
 'OGBS': ('FGBS', 'Euro-Schatz', 'Options-on-Euro-Schatz-Futures-137264'),
 'OGBM': ('FGBM', 'Euro-Bobl', 'Options-on-Euro-Bobl-Futures-137292'),
 'OGBL': ('FGBL', 'Euro-Bund', 'Options-on-Euro-Bund-Futures-137308'),
 'OGBX': ('FGBX', 'Euro-Buxl', 'Options-on-Euro-Buxl-Futures-2266776'),
}
FUTURES_ROOTS = {
 code: (code, 'https://www.eurex.com/ex-en/markets/int/long-term-interest-rates/fix-opt/government-bonds/'+page)
 for code,(_,_,page) in FUTURES_OPTIONS.items()
}
PRODUCTS.update(FUTURES_ROOTS)

def futures_catalog():
    return [{'code':code,'label':label+' · opciones sobre '+root,'family':'Futuros · renta fija',
             'kind':'future_option','source':'Eurex · '+code,'sourceUrl': FUTURES_ROOTS[code][1]}
            for code,(root,label,_) in FUTURES_OPTIONS.items()]

DAILY_PRODUCTS = {
 'DAX': ('ODAP', 'https://www.eurex.com/ex-en/markets/idx/dax/DAX-End-of-Day-Options-3734540'),
 'SX5E': ('OEXP', 'https://www.eurex.com/ex-en/markets/idx/stx/euro-stoxx-50-derivatives/products/EURO-STOXX-50-End-of-Day-Index-Options-3657352'),
}

def expiration_time(day, code):
    hour, minute = {'ODAX':(13,0), 'EXSA':(17,30), 'EXS1':(17,30), 'EUN2':(17,30), 'ODAP':(17,30), 'OEXP':(17,30)}.get(code, (12,0))
    return datetime.strptime(day,'%Y%m%d').replace(hour=hour,minute=minute,tzinfo=ZoneInfo('Europe/Berlin')).astimezone(timezone.utc)

def chain_rows(data, expiration):
    rows=[]
    for side,key in [('C','dataRowsCall'),('P','dataRowsPut')]:
        for x in data.get(key,[]):
            strike=x.get('strike'); oi=x.get('openInterest')
            if not isinstance(strike,(int,float)) or not math.isfinite(strike) or strike<=0 or not isinstance(oi,(int,float)) or not math.isfinite(oi) or oi<0:
                continue
            rows.append({'strike':strike,'openInterest':oi,'volume':x.get('volume') or 0,'volumeDataAvailable':type(x.get('volume')) in (int,float),
                         'type':side,'expiration':expiration,'gamma':None,'iv':None,
                         'settlementPrice':x.get('dSettle'),'version':x.get('versionNumber')})
    return rows


def attach_standard_marks(strike_map, rows):
    # A settlement belongs to one exact strike, side and contract version.
    marks={}
    for row in rows:
        price=row.get('settlementPrice')
        if row.get('version') in (None,0) and type(price) in (float,int) and math.isfinite(price) and price>0:
            key=(row['strike'],row['type'])
            marks.setdefault(key,[]).append(price)
    for strike in strike_map:
        for side,field in (('C','callSettlement'),('P','putSettlement')):
            matches=marks.get((strike['strike'],side),[])
            strike[field]=matches[0] if len(matches)==1 else None


def archive_expirations(options, code, url, date, overview):
    """Keep exchange totals by session, including series that expired that day."""
    observed = datetime.strptime(date, '%Y%m%d').date()
    rows = []
    for item in overview.get('dataRows', []):
        expiry = datetime.strptime(item['date'], '%Y%m%d').date()
        if not 0 <= (expiry - observed).days <= 90:
            continue
        row = {'expiration': expiry.isoformat(), 'type': item['contractType']}
        for key in ('callOpenInterest', 'putOpenInterest', 'callVolume', 'putVolume'):
            value = item.get(key)
            row[key] = value if type(value) in (int, float) and math.isfinite(value) and value >= 0 else None
        rows.append(row)
    if not rows:
        return
    history = options.setdefault('eurexExpiryHistory', {}).setdefault(code, {})
    history[observed.isoformat()] = {'sourceUrl': url, 'rows': rows}
    oldest = (datetime.fromisoformat(max(history)).date() - timedelta(days=45)).isoformat()
    for day in list(history):
        if day < oldest:
            del history[day]

def update(feed):
    import market_features as mf
    from v7_option_retention import retain_displaced_profiles
    now=datetime.now(timezone.utc)
    options = feed.setdefault('options', {})
    markets = options.setdefault('markets', [])
    for ticker,(code,page) in list(PRODUCTS.items()) + list(DAILY_PRODUCTS.items()):
        try:
            soup=BeautifulSoup(mf.get(page).text,'html.parser')
            configs=[json.loads(tag.string or tag.get_text()) for tag in soup.find_all('script',attrs={'data-product':True})]
            config=next(c for c in configs if c.get('productId') and c.get('busDate'))
            url='https://www.eurex.com/api/v1/overallstatistics/'+config['productId']
            date=config['busDate']
            overview=mf.get(url,{'busdate':date,'filtertype':'overview'}).json()
            if overview.get('meta',{}).get('productCode')!=code:raise ValueError('Wrong Eurex product')
            archive_expirations(options, code, url, date, overview)
            history = options.get('eurexExpiryHistory', {}).get(code, {})
            # Backfill up to two listed sessions for comparisons around expiry.
            prior_dates = sorted({
                datetime.strptime(label.split()[0], '%d-%m-%Y').strftime('%Y%m%d')
                for label in overview['header'].get('tradingDates', [])
            } - {date}, reverse=True)
            for prior_day in [day for day in prior_dates if day < date][:2]:
                if datetime.strptime(prior_day, '%Y%m%d').date().isoformat() in history:
                    continue
                try:
                    old = mf.get(url, {'busdate': prior_day, 'filtertype': 'overview'}).json()
                    if old.get('meta', {}).get('productCode') == code:
                        archive_expirations(options, code, url, prior_day, old)
                except (ValueError, KeyError, OSError):
                    continue
            spot = None if code in FUTURES_OPTIONS else mf.num(
                overview.get('header',{}).get('underlyingClosingPrice'))
            if spot is not None and (not math.isfinite(spot) or spot<=0):
                spot=None
            prior=next((m for m in markets if m.get('ticker')==ticker),{})
            profiles=[];selected=set()
            expiry_errors={}
            candidates = sorted(overview.get('dataRows', []), key=lambda row: row['date'])
            upcoming = [row for row in candidates
                        if expiration_time(row['date'], code) > now
                        and (expiration_time(row['date'], code).date()-now.date()).days <= 90]
            milestones = [next((row for row in upcoming if row['contractType'] in types), None)
                          for types in (('M', 'Q'), ('E',))]
            for expiry in upcoming:
                exp=expiration_time(expiry['date'],code)
                days=(exp.date()-now.date()).days
                if exp<=now or days>90 or (code in FUTURES_OPTIONS and days==0):continue
                bucket='0DTE' if days==0 else 'NEXT' if days<=7 else '7-30D' if days<=30 else '30-90D'
                if bucket in selected and expiry not in milestones:continue
                if any(p['expiration'] == exp.date().isoformat() for p in profiles):continue
                try:
                    detail=mf.get(url,{'busdate':date,'filtertype':'detail','productdate':expiry['date'],'contracttype':expiry['contractType']}).json()
                    if detail.get('meta',{}).get('productCode')!=code:
                        raise ValueError('Wrong chain product')
                    rows=chain_rows(detail,exp)
                    if not rows:
                        raise ValueError('No valid strike/OI rows')
                except (ValueError, KeyError, TypeError, OSError) as exc:
                    status=getattr(getattr(exc,'response',None),'status_code',None)
                    expiry_errors[exp.date().isoformat()]=f'HTTP {status}' if status else str(exc)[:100]
                    continue
                if spot is not None:
                    p=mf._option_summary(rows,spot,exp)
                else:
                    # The exchange can publish open interest without a closing
                    # price. Show its independent fields without a guessed spot.
                    calls=[r for r in rows if r['type']=='C']
                    puts=[r for r in rows if r['type']=='P']
                    p={'expiration':exp.date().isoformat(),
                       'daysToExpiry':(exp-now).total_seconds()/86400,
                       'maxPain':mf._max_pain(calls,puts)}
                    for name,subset in (('call',calls),('put',puts)):
                        p[name+'Oi']=sum(r['openInterest'] for r in subset)
                        p[name+'Volume']=sum(r['volume'] for r in subset)
                        p[name+'WallOi']=max((r for r in subset if r['openInterest']>0),
                                             key=lambda r:r['openInterest'],default={}).get('strike')
                    p['totalOpenInterest']=p['callOi']+p['putOi']
                    p['totalVolume']=p['callVolume']+p['putVolume']
                # Missing Greeks must not erase observed OI or create zero GEX.
                strikes={}
                for r in rows:
                    z=strikes.setdefault(r['strike'],dict(strike=r['strike'],gex=None,callOi=0,putOi=0,callVolume=0,putVolume=0))
                    side='call' if r['type']=='C' else 'put'
                    z[side+'Oi']+=r['openInterest'];z[side+'Volume']+=r['volume']
                p.update(bucket=bucket,expirationAt=exp.isoformat(),underlyingClose=spot,strikeMap=sorted(strikes.values(),key=lambda x:x['strike']),
                         source='Eurex · '+code,sourceUrl=url,sourceWindow='Official OI/volume by strike; settlement prices, no IV/Greeks supplied.',
                         gammaFlip=None,gammaFlipStatus='No IV/Greeks in official statistics',
                         oiCoveragePct=100*len(rows)/max(1,len(detail.get('dataRowsCall',[]))+len(detail.get('dataRowsPut',[]))),
                         observedAt=datetime.strptime(date,'%Y%m%d').date().isoformat(),fetchedAt=now.isoformat(),
                         dataStatus='REAL / DELAYED · Eurex OI and volume',contractCode=code)
                from v7_eurex_model import settlement_model
                modeled = settlement_model(rows, spot, p['observedAt'], exp, code)
                p.update(modeled)
                attach_standard_marks(p['strikeMap'],rows)
                if code in FUTURES_OPTIONS:
                    p.pop('expirationAt',None)
                    p['priceBasis']='futures'
                    p['referencePriceStatus']='Sin cierre confirmado del futuro entregable de esta expiración.'
                elif spot is None:
                    p['referencePriceStatus']='Eurex no devuelve un cierre del subyacente en esta sesión.'
                if modeled['settlementModel']['status'] == 'derived':
                    p['sourceWindow'] = ('Official daily OI/volume. IV, Greeks, GEX and Gamma Flip modeled '
                                         'from settlement prices and fitted same-expiry carry; not live quotes.')
                    p['dataStatus'] = 'OBSERVED OI + MODELED DAILY SETTLEMENT ANALYTICS'
                p['chainQuality']={'receivedContracts':len(rows),'distinctStrikes':len(strikes),
                    'settlementContracts':sum(type(r.get('settlementPrice')) in (int,float) and r['settlementPrice']>0 for r in rows),
                    'missingOiContracts':len(detail.get('dataRowsCall',[]))+len(detail.get('dataRowsPut',[]))-len(rows)}
                mf._option_observed_fields(p,rows)
                profiles.append(p);selected.add(bucket)
            if not profiles:
                raise ValueError('No unexpired chains · '+', '.join(expiry_errors.values()))
            fresh_expiries={p['expiration'] for p in profiles}
            for old in prior.get('profiles',[]):
                expiry=old.get('expiration')
                if old.get('contractCode')==code and expiry in expiry_errors and expiry not in fresh_expiries:
                    profiles.append({**old,'retainedProfile':True,'sourceError':expiry_errors[expiry]})
            expiry_coverage = {**prior.get('expiryCoverage', {}), code: {
                'observedAt': datetime.strptime(date,'%Y%m%d').date().isoformat(),
                'availableExpirations': sorted({row['date'] for row in overview.get('dataRows', [])
                    if expiration_time(row['date'],code)>now and (expiration_time(row['date'],code).date()-now.date()).days <= 90}),
                'selectedExpirations': sorted(fresh_expiries),
                'expiryErrors': expiry_errors,
                'method':'First expiry per time bucket, plus nearest standard and month-end when listed. Up to 90 calendar days.'}}
            profiles = [p for p in prior.get('profiles',[]) if p.get('contractCode') and p['contractCode'] != code
                        and str(p.get('source','')).startswith('Eurex')] + profiles
            entry={**prior,'ticker':ticker,'name':prior.get('name',ticker),'spot':spot,'referenceOnly':False,
                   'profiles':profiles,'source':'Eurex · '+code,'sourceUrl':page,'asOf':datetime.strptime(date,'%Y%m%d').date().isoformat(),
                   'expiryCoverage':expiry_coverage,
                   'dataStatus':'REAL / DELAYED · official Eurex chains',
                   'method':'Observed OI/volume and calculated Max Pain. Validated European index profiles may include explicitly modeled settlement IV/GEX/Gamma Flip; see per-expiry coverage and assumptions.'}
            entry.pop('retainedChain',None)
            entry = retain_displaced_profiles(entry, prior)
            markets[:]=[m for m in markets if m.get('ticker')!=ticker]+[entry]
            warnings=feed.setdefault('sourceWarnings',{})
            if expiry_errors:
                warnings['EUREX_'+code]=' · '.join(f'{expiry}: {error}' for expiry,error in expiry_errors.items())
            else:
                warnings.pop('EUREX_'+code,None)
        except Exception as exc:
            feed.setdefault('sourceWarnings',{})['EUREX_'+code]=str(exc)[:180]
