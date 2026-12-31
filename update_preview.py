"""Isolated Claude V7 feed. Never writes index.html or macro-feed.json."""
import argparse
import copy
import json
import os
import xml.etree.ElementTree as ET
from datetime import datetime, timezone, timedelta
from pathlib import Path
from urllib.parse import urljoin

import market_features as mf
import update_feed as legacy
import v7_curves
import v7_eurex
import v7_infolib
from expected_move import attach_option_ranges
from v7_refresh_policy import GROUPS, due, health_record, content, source_outcome

ROOT = Path(__file__).resolve().parent
TARGET = ROOT / 'macro-feed-v7.json'
NOW = lambda: datetime.now(timezone.utc)


def dated_rows(rows, key='date'):
    """Idempotent ISO-day windows; revised observations replace the same day."""
    out = {}
    for r in rows:
        day = str(r.get(key, ''))[:10]
        try:
            datetime.strptime(day, '%Y-%m-%d')
        except ValueError:
            continue
        if day <= NOW().date().isoformat():
            out[day] = r
    return [out[k] for k in sorted(out)]


TREASURY_XML = 'https://home.treasury.gov/resource-center/data-chart-center/interest-rates/pages/xml'


def parse_treasury_xml(text):
    """Official Atom/OData feed, independent of the dynamic HTML table."""
    ns = {'m':'http://schemas.microsoft.com/ado/2007/08/dataservices/metadata',
          'd':'http://schemas.microsoft.com/ado/2007/08/dataservices'}
    labels = {'BC_3MONTH':'3M','BC_1YEAR':'1Y','BC_2YEAR':'2Y','BC_5YEAR':'5Y',
              'BC_10YEAR':'10Y','BC_20YEAR':'20Y','BC_30YEAR':'30Y'}
    records = []
    for row in ET.fromstring(text).findall('.//m:properties',ns):
        day = (row.findtext('d:NEW_DATE',default='',namespaces=ns) or '')[:10]
        values = {tenor:legacy.num(row.findtext('d:'+key,default='',namespaces=ns))
                  for key,tenor in labels.items()}
        if any(v is not None for v in values.values()):
            records.append({'date':day,'values':values})
    return dated_rows(records)


def treasury(feed):
    records = []
    # Annual API retains the genuine prior-year YTD base; do not scrape the HTML UI.
    for year in (NOW().year - 1, NOW().year):
        response = legacy.get(TREASURY_XML, {'data':'daily_treasury_yield_curve','field_tdr_date_value':year})
        rows = parse_treasury_xml(response.text)
        if not rows:
            raise ValueError(f'Treasury XML returned no dated yield rows for {year}')
        records.extend(rows)
    v7_curves.store_curve(feed,'us',dated_rows(records),'U.S. Treasury',TREASURY_XML,
        'Official constant maturity par yield; not an individual bond')


def etf_flows(feed):
    dest = feed.setdefault('cryptoSentiment', {}).setdefault('spotEtfFlows', {})
    errors = []
    for symbol in ('BTC','ETH'):
        data = mf._crypto_spot_etf_flows(symbol)
        if not data:
            errors.append(symbol)
            continue
        history = dated_rows((dest.get(symbol) or {}).get('history', []) + data.get('history', []))
        # Today's all-zero placeholders are not a completed session flow.
        history = [r for r in history if r['date'] < NOW().date().isoformat()]
        data['history'] = history[-260:]
        if history:
            data.update(asOf=history[-1]['date'], observedAt=history[-1]['date'], publishedAt=None,
                        fetchedAt=NOW().isoformat(), status='delayed', netFlow1d=history[-1]['netFlowUsdM'])
            for n in (5,21):
                data[f'netFlow{n}d'] = round(sum(r['netFlowUsdM'] for r in history[-n:]),2) if len(history)>=n else None
            dest[symbol] = data
    if not errors:
        feed.setdefault('sourceWarnings', {}).pop('ETF',None)
    if errors:
        feed.setdefault('sourceWarnings', {})['ETF'] = 'Retained previous data: '+', '.join(errors)
    if not dest:
        raise ValueError('Neither ETF source returned usable data')


def dark_ohlc(feed):
    from v7_dark import update
    update(feed, mf.get)


def finalize(feed):
    """Archive real snapshots once per observation day and expiry, never backfill."""
    from v7_economy_state import synchronize
    from v7_bank_schedule import apply_cached
    synchronize(feed,NOW().date().isoformat())
    apply_cached(feed,NOW(),legacy.CENTRAL_BANK_EVENTS)
    for economy in feed.get('economies',{}).values():
        indicator_history = economy.setdefault('indicatorHistory', {})
        for indicator in economy.get('indicators', []):
            name = indicator.get('name')
            if not name or not indicator.get('source') or mf.num(indicator.get('actual')) is None:
                continue
            record = {k: indicator.get(k) for k in ('date', 'actual', 'est', 'source', 'sourceUrl')}
            history = dated_rows(indicator_history.get(name, []) + [record])
            if history:
                indicator_history[name] = history[-3:]
        latest=(economy.get('conference',{}).get('history') or [{}])[0]
        if (latest.get('manuallyVerifiedAt') and latest.get('newRate') is not None
                and latest.get('date') and latest.get('sourceUrl')):
            rates = economy.setdefault('rates', {})
            previous_date = str(rates.get('officialObservedAt') or '')[:10]
            verified_date = str(latest['date'])[:10]
            if not previous_date or verified_date >= previous_date:
                rates.update(official=latest.get('officialRateLabel') or f"{latest['newRate']:.2f}%",
                    officialObservedAt=latest['date'], officialSourceUrl=latest['sourceUrl'])
        bonds=economy.get('bonds',{})
        had_undated=False
        for tenor in bonds.get('tenors', []):
            if tenor.get('yield') is not None and not tenor.get('observedAt'):
                tenor['yield']=None
                tenor['status']='unavailable · no dated source observation'
                for field in ('change1dBp','change5sBp','change21sBp','changeYtdBp'):
                    tenor[field]=None
                had_undated=True
        if had_undated and not bonds.get('history'):
            bonds['shape']='Sin curva fechada'
            bonds['shapeDesc']='El feed no ha recuperado observaciones oficiales fechadas para estos vencimientos.'
            bonds['spreads']=[]
        if bonds.get('history'):
            import math
            vals={k:v for k,v in (bonds['history'][-1].get('values') or {}).items()
                  if type(v) in (float,int) and math.isfinite(v)}
            spread=(vals['10Y']-vals['2Y'])*100 if vals.get('10Y') is not None and vals.get('2Y') is not None else None
            bonds['shape']=f'10Y − 2Y: {spread:+.1f} pb' if spread is not None else 'Curva por vencimientos'
            bonds['shapeDesc']=bonds.get('methodology') or 'Rendimientos oficiales publicados; las diferencias se expresan en puntos básicos.'
            bonds['spreads'] = [
                {'label': f'{long} − {short}', 'value': f'{(vals[long]-vals[short])*100:+.1f} pb',
                 'desc': bonds['history'][-1]['date']}
                for long, short in [('10Y','2Y'), ('10Y','3M'), ('30Y','10Y')]
                if vals.get(long) is not None and vals.get(short) is not None
            ]
    from v7_option_sources import update_provider_counts
    options = feed.get('options',{})
    update_provider_counts(options)
    archive = options.setdefault('dailySnapshots',{})
    for market in options.get('markets',[]):
        ticker=market.get('ticker')
        for view in [market,*market.get('alternativeChains',[])]:
            attach_option_ranges(view)
            if view.get('referenceOnly') or view.get('retainedChain') or str(view.get('dataStatus','')).startswith('UNAVAILABLE'):
                continue
            for profile in view.get('profiles',[]):
                if ticker=='VIX':
                    for key in ('gammaFlip','zeroGamma'):
                        profile[key]=None
                    profile['gammaFlipStatus']='VIX requires a forward model; equity spot model not used'
                    for key in ('gammaFlipModel','gammaFlipSensitivity','gammaFlipRoots','gammaFlipCoveragePct'):
                        profile.pop(key,None)
                if not ticker or not profile.get('expiration') or profile.get('retainedProfile'):
                    continue
                key=ticker+':'+profile['expiration']+((':'+profile['contractCode']) if profile.get('contractCode') else '')
                stamp=str(profile.get('observedAt') or view.get('asOf') or '')[:10]
                if not stamp:
                    continue
                source=profile.get('source') or view.get('source')
                row={'date':stamp,'dateBasis':'observation' if profile.get('observedAt') else 'snapshot capture',
                     'expiration':profile['expiration'],'source':source,
                     **{k:profile.get(k) for k in ('callOi','putOi','callVolume','putVolume','gammaNet','gammaFlip',
                                                   'callWallOi','putWallOi','maxPain','ivAtm')}}
                previous=archive.get(key,[])
                if source:
                    scoped=key+'@'+source
                    historical=[r for r in previous if r.get('source')==source]
                    archive[scoped]=dated_rows(historical+archive.get(scoped,[])+[row])[-90:]
                if view is market:
                    archive[key]=dated_rows(previous+[row])[-90:]
    from v7_option_retention import prune_expired
    prune_expired(options, NOW())
    update_provider_counts(options)
    feed['weeklyFxSchema'] = {'version':1,'status':'awaiting_user_examples','fields':[
        'previousWeekBias','eventsAndSurprises','nextWeekExpectations','verifiedRatePricing',
        'hypothesis','catalysts','invalidation','observedPriceReaction'], 'automaticTrading':False}


def bank_due(eid, checked_at, now=None, schedule=None):
    now = now or NOW()
    try:
        age = now - datetime.fromisoformat(checked_at)
    except (TypeError, ValueError):
        return True
    if age < timedelta(0):
        return True
    nearby = any(e['economyId']==eid and -timedelta(hours=3) <= now-datetime.fromisoformat(e['date'].replace('Z','+00:00')) <= timedelta(days=2) for e in legacy.CENTRAL_BANK_EVENTS)
    for day in (schedule or {}).get(eid,{}).get('dates',[]):
        try:
            if -1 <= (now.date()-datetime.strptime(day,'%Y-%m-%d').date()).days <= 2:nearby=True
        except (TypeError,ValueError):continue
    return age >= timedelta(hours=2 if nearby else 24)


def meetings(feed, force=False):
    bootstrap = json.loads((ROOT/'v7-meeting-bootstrap.json').read_text(encoding='utf-8'))
    for eid,cfg in legacy.CENTRAL_BANK_PUBLICATIONS.items():
        conference = feed['economies'][eid].setdefault('conference', {})
        if not force and not bank_due(eid, conference.get('lastOfficialCheck'),schedule=feed.get('officialBankSchedule')):
            continue
        archive = list(conference.get('meetingArchive', []))
        previous_press_links = {row['date']: row['pressConferenceUrl'] for row in archive if row.get('date') and row.get('pressConferenceUrl')}
        for seed in bootstrap['meetings'].get(eid, []):
            archive.append(dict(seed, id=eid+':'+seed['date'], meetingDate=seed['date'],
                source=cfg['bank'], verified=True, status='observed', publishedAt=seed['date'],
                fetchedAt=None, manuallyVerifiedAt=bootstrap['checkedAt'], publicationType='decision',
                retrievalMethod='official-document-bootstrap'))
        try:
            items = []
            press_conferences = {}
            try:
                tree = ET.fromstring(legacy.get(cfg['feed']).text)
                for node in tree.iter():
                    if node.tag.split('}')[-1] not in ('item','entry'):
                        continue
                    fields = {c.tag.split('}')[-1]:c for c in node}
                    def value(*names):
                        for name in names:
                            if name in fields:
                                return ''.join(fields[name].itertext()).strip()
                        return ''
                    link = fields.get('link')
                    items.append({'title':value('title'), 'link':link.get('href') or value('link') if link is not None else '',
                                  'published':value('pubDate','published','updated')})
            except Exception:
                pass
            if eid != 'us':
                from v7_meetings import discover
                try:
                    items.extend(discover(eid))
                    conference.pop('archiveError',None)
                except Exception as exc:conference['archiveError']=str(exc)[:180]
            if eid == 'us':
                from v7_meetings import fed_press_conferences
                try:
                    press_conferences = fed_press_conferences()
                except Exception as exc:
                    conference['pressConferenceError'] = str(exc)[:180]
                else:
                    conference.pop('pressConferenceError', None)
                url = f'https://www.federalreserve.gov/newsevents/pressreleases/{NOW().year}-press-fomc.htm'
                soup = legacy.BeautifulSoup(legacy.get(url).text, 'html.parser')
                for a in soup.find_all('a', href=True):
                    import re
                    match = re.search(r'monetary(\d{8})a.htm', a['href'])
                    if match and 'FOMC statement' in a.get_text():
                        day = datetime.strptime(match[1], '%Y%m%d').replace(tzinfo=timezone.utc)
                        items.append({'title':a.get_text(' ',strip=True),'link':urljoin(url,a['href']), 'published':day.isoformat()})
            usable_publication = False
            for item in items:
                import re
                title = item.get('title','')
                when = legacy._publication_date(item)
                # Minutes, speeches, implementation notes and reports are documents, not extra meetings.
                if not when or when > NOW() or (not item.get('officialArchive') and not re.search(cfg['match'], title, re.I)):
                    continue
                from v7_meetings import is_decision_publication
                if not is_decision_publication(eid, title, item.get('link', '')):
                    continue
                if not item.get('link'):
                    continue
                usable_publication = True
                day = when.date().isoformat()
                prior = next((r for r in reversed(archive) if r.get('date')==day), {})
                record = {'id':eid+':'+day,'meetingDate':day,'date':day,
                    'publishedAt':when.isoformat(),'fetchedAt':NOW().isoformat(),
                    'title':title,'source':cfg['bank'],'sourceUrl':item.get('link'),
                    'decision':None,'previousRate':None,'newRate':None,'vote':None,
                    'tone':'Pendiente de lectura del documento', 'summary':title,
                    'publicationType':'decision','verified':True,'status':'observed',
                    'keyPoints':[], 'interpretation':None}
                for key in ('decision','previousRate','newRate','vote','rateLabel','summary','keyPoints','tone','manuallyVerifiedAt'):
                    if prior.get(key) is not None:record[key]=prior[key]
                archive.append(record)
            archive = dated_rows(archive)
            for row in archive:
                if row['date'] in press_conferences:
                    row['pressConferenceUrl'] = press_conferences[row['date']]
                elif row['date'] in previous_press_links:
                    row['pressConferenceUrl'] = previous_press_links[row['date']]
            conference['meetingArchive'] = archive
            conference['history'] = list(reversed(archive))[:3]
            conference['verificationStatus'] = f'{len(conference["history"])}/3 reuniones con publicación oficial recuperada'
            conference['lastOfficialAttempt'] = NOW().isoformat()
            if usable_publication:
                conference['lastOfficialCheck'] = conference['lastOfficialAttempt']
            else:
                conference['verificationStatus'] += ' · consulta sin publicaciones utilizables'
            if conference['history']:
                conference['date'] = conference['history'][0]['date']
                conference['summary'] = conference['history'][0].get('summary')
                conference['tone'] = conference['history'][0].get('tone') or 'Sin clasificación automática'
        except Exception as exc:
            conference['verificationStatus'] = 'Fuente no recuperada: '+type(exc).__name__
            # Old free-text cards are not silently promoted to verified meetings.
            conference['history'] = list(reversed(dated_rows(archive)))[:3]
    feed['economies']['de']['conference'] = copy.deepcopy(feed['economies']['eu']['conference'])


def curves(feed):
    # The fallback must not replace official dated curves while their jobs are cached.
    preserved = {eid: copy.deepcopy(eco.get('bonds', {}))
                 for eid, eco in feed['economies'].items()
                 if eid == 'us' or eco.get('bonds', {}).get('history')}
    mf.update_bond_curves(feed)
    for eid, bonds in preserved.items():
        feed['economies'][eid]['bonds'] = bonds


def calendar(feed):
    from v7_bank_schedule import refresh, events
    legacy.update_central_bank_calendar(feed)
    schedule=refresh(feed,legacy.get,NOW(),legacy.CENTRAL_BANK_EVENTS)
    cal=feed.setdefault('economicCalendar',{})
    old=[e for e in cal.get('events',[]) if not str(e.get('event','')).lower().startswith(('fed ·','bce ·','boe ·','boj ·','snb ·','rba ·','rbnz ·','boc ·'))]
    cal['events']=sorted(old+events(schedule,legacy.CENTRAL_BANK_EVENTS),key=lambda e:e.get('date',''))
    cal['bankScheduleStatus']='partial' if any(v['status']!='retrieved' for v in schedule.values()) else 'retrieved'


def release_calendar(feed):
    from v7_calendar import update
    update(feed, mf.get)


def official_europe_macro(feed):
    from v7_official_macro import update
    update(feed, mf.get)


def options(feed):
    previous = feed.get('options', {})
    preserved = copy.deepcopy([m for m in feed.get('options', {}).get('markets', [])
                               if m.get('ticker') in v7_eurex.PRODUCTS and str(m.get('source', '')).startswith('Eurex')])
    mf.update_options(feed)
    for key in ('eurexExpiryHistory', 'dailySnapshots'):
        if key in previous:
            feed.setdefault('options', {})[key] = previous[key]
    markets = feed.setdefault('options', {}).setdefault('markets', [])
    tickers = {m['ticker'] for m in preserved}
    markets[:] = [m for m in markets if m.get('ticker') not in tickers] + preserved
    if os.getenv('MACRO_LOCAL_INDEX_CHARTS', '1') == '1':
        from v7_dark import option_candles
        feed['options']['indexCandles'] = previous.get('indexCandles', {})
        option_candles(feed, mf.chart)


def index_candles(feed, force=False):
    """Refresh dated OHLC independently of the slower option-chain job."""
    if os.getenv('MACRO_LOCAL_INDEX_CHARTS', '1') == '0':
        return
    from v7_dark import option_candles
    option_candles(feed, mf.chart, force=force)


def dark_prints(feed):
    previous = copy.deepcopy(feed.get('darkPoolPrints', {}))
    mf.update_dark_pool_prints(feed)
    current = feed.setdefault('darkPoolPrints', {})
    if 'europePrice' in previous:
        current['europePrice'] = previous['europePrice']
    for symbol, asset in previous.get('assets', {}).items():
        target = current.setdefault('assets', {}).setdefault(symbol, {})
        if len(asset.get('priceSeries', [])) > len(target.get('priceSeries', [])):
            target['priceSeries'] = copy.deepcopy(asset['priceSeries'])
        for field in ('ohlcTimeframes', 'ohlc', 'ohlcSource', 'ohlcObservedAt', 'ohlcErrors'):
            if asset.get(field) is not None and target.get(field) is None:
                target[field] = copy.deepcopy(asset[field])
        rows = [p for p in asset.get('prints', []) if p.get('sourceMode') == 'PROVIDER_REPORTED']
        if rows:
            target['prints'] = [p for p in target.get('prints', []) if p.get('sourceMode') != 'PROVIDER_REPORTED'] + rows
    if previous.get('infolib'):
        current['infolib'] = previous['infolib']


JOBS = {
 'TREASURY':(treasury, 6), 'CURVES':(curves, 6), 'CANADA_CURVE':(v7_curves.canada, 24), 'ECB_CURVE':(v7_curves.euro_area, 24),
 'CANADA_LONG_CURVE':(v7_curves.canada_long, 24), 'JAPAN_CURVE':(v7_curves.japan, 24),
 'AUSTRALIA_CURVE':(v7_curves.australia, 24),
 'UK_CURVE':(v7_curves.united_kingdom, 24),
 'NZ_CURVE':(v7_curves.new_zealand, 24),
 'SWISS_CURVE':(v7_curves.switzerland, 24), 'SWISS_10Y':(v7_curves.swiss_daily_10y, 12),
 'GERMANY_CURVE':(v7_curves.germany, 24),
 'ETF':(etf_flows, 6), 'MEETINGS':(meetings, 2),
 'CALENDAR':(calendar, 24), 'ECONOMIC_CALENDAR':(legacy.update_te, 6), 'RELEASE_CALENDAR':(release_calendar, 6),
 'MACRO':(legacy.update_us, 6), 'FX':(mf.update_fx, 1),
 'EUROSTAT':(official_europe_macro, 24),
 'SQUAWK':(mf.update_squawkflow, 2),
 'OPTIONS':(options, 2), 'CRYPTO':(mf.update_crypto_sentiment, 6),
 'INDEX_CANDLES':(index_candles, 6),
 'EUREX':(v7_eurex.update, 2),
 'COT':(mf.update_cot, 24), 'DARK_POOLS':(mf.update_dark_pools, 24), 'DARK_PRINTS':(dark_prints, 12),
 'INFOLIB_PRINTS':(v7_infolib.update, 12),
 'GLOBAL':(mf.update_global_markets, 6), 'BREADTH':(mf.update_market_breadth, 6),
 'ROTATION':(mf.update_markets_rotation, 24), 'RISK':(legacy.update_risk, 1),
 'BONDS':(mf.update_bond_market, 6), 'SENTIMENT':(mf.update_traditional_sentiment, 24),
 'FEAR':(mf.update_traditional_fear_greed, 6), 'OHLC':(dark_ohlc,12),
}


def run(selected=None, force=False):
    os.environ['MACRO_V7'] = '1'
    feed = json.loads((TARGET if TARGET.exists() else ROOT/'macro-feed.json').read_text(encoding='utf-8'))
    health = feed.setdefault('sourceHealth', {})
    candidates = list(JOBS) if selected is None else [name for name in JOBS if name in set(selected)]
    for name in candidates:
        fn, hours = JOBS[name]
        prior = health.get(name, {})
        if not due(prior, hours, NOW(), force):
            print(name, 'cached', flush=True)
            continue
        old = copy.deepcopy(feed)
        before = content(feed)
        try:
            preserved_flows = copy.deepcopy(feed.get('cryptoSentiment',{}).get('spotEtfFlows',{}))
            if name in ('MEETINGS', 'INDEX_CANDLES'):fn(feed, force=force)
            else:fn(feed)
            if name == 'CRYPTO' and preserved_flows:
                feed.setdefault('cryptoSentiment',{})['spotEtfFlows'] = preserved_flows
            changed = content(feed) != before
            health[name] = health_record(prior,hours,NOW(),source_outcome(name,feed,changed,NOW()),changed)
        except Exception as exc:
            feed = old
            health = feed.setdefault('sourceHealth', {})
            health[name] = health_record(prior,hours,NOW(),'retained',False)
            health[name]['error'] = type(exc).__name__
        print(name, health[name]['status'], flush=True)
        feed['sourceHealth'] = health
        finalize(feed)
        feed['version'] = 7
        feed['updated'] = NOW().isoformat()
        feed['generatedAt'] = feed['updated']
        feed['publication'] = {'commit':os.getenv('GITHUB_SHA'), 'runId':os.getenv('GITHUB_RUN_ID'),
                               'note':'Generated snapshot; observation dates remain on each source. Publication requires successful push.'}
        tmp = TARGET.with_suffix('.tmp')
        tmp.write_text(json.dumps(feed, ensure_ascii=False, indent=2)+'\n', encoding='utf-8')
        tmp.replace(TARGET)
    # Reviewed evidence can change even when every network job is still cached.
    before_review = json.dumps(feed, sort_keys=True)
    finalize(feed)
    if json.dumps(feed, sort_keys=True) != before_review:
        feed['generatedAt'] = feed['updated'] = NOW().isoformat()
        feed['publication'] = {'commit':os.getenv('GITHUB_SHA'),'runId':os.getenv('GITHUB_RUN_ID'),
                               'note':'Reviewed evidence refreshed; observation dates retained.'}
        tmp = TARGET.with_suffix('.tmp')
        tmp.write_text(json.dumps(feed, ensure_ascii=False, indent=2)+'\n',encoding='utf-8')
        tmp.replace(TARGET)
    return feed


if __name__ == '__main__':
    p = argparse.ArgumentParser()
    p.add_argument('--sources', nargs='+', choices=JOBS)
    p.add_argument('--group', choices=GROUPS)
    p.add_argument('--force', action='store_true')
    p.add_argument('--recalculate', action='store_true', help='Recalculate reviewed evidence without network queries')
    a = p.parse_args()
    if a.recalculate:
        run([], False)
    else:
        run(a.sources if a.sources is not None else (GROUPS[a.group] if a.group else None), a.force)
