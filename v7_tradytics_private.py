"""Private Tradytics cache shared by the local dashboard and a scheduled command.

The public V7 collectors never import or publish this cache.
"""
import argparse
from contextlib import closing
from datetime import datetime, time as time_of_day, timedelta, timezone
import json
import math
import os
from pathlib import Path
import sqlite3
import time
from zoneinfo import ZoneInfo

import requests

BASE = 'https://tradytics.com/api/public/v1'
NY = ZoneInfo('America/New_York')
SYMBOLS = ('EWG','FEZ','IAU','AAPL','NVDA','HYG','LQD','TLT','SGOV','SPY', 'SPX', 'QQQ', 'NDX', 'GLD', 'DJX', 'DIA', 'RUT', 'IWM', 'SLV', 'USO', 'BNO', 'IBIT', 'ETHA', 'VIX')
DARK = ('SPY', 'QQQ', 'GLD', 'DIA', 'IWM', 'SLV', 'USO', 'BNO')
PRIORITY = ('SPY','QQQ','GLD')
BY_EXPIRY = ('SPY','SPX','QQQ','GLD')
CHAIN_SYMBOLS = ('SPX','SPY','NDX','QQQ','DIA','GLD','IAU','SLV','USO','BNO')
# Extra monthly chains rotate within the same daily ceiling. Never substitute ETFs.
ROTATION_SYMBOLS = ('IWM','RUT','FEZ','EWG','IBIT','LQD','HYG','TLT','AAPL','NVDA','SGOV','DJX','ETHA','VIX')
LIVE_SYMBOLS = ('SPX','SPY','QQQ')
BUDGET = 45
INTERVAL = 16


def cache_path():
    root = Path(os.environ.get('LOCALAPPDATA') or Path.home())
    return root / 'MacroMonitor' / 'tradytics.sqlite3'


def connect(path):
    path.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(path, timeout=10)
    db.executescript("""
        CREATE TABLE IF NOT EXISTS attempts (
            stamp REAL NOT NULL, job TEXT NOT NULL, candidate TEXT NOT NULL, status TEXT
        );
        CREATE TABLE IF NOT EXISTS captures (
            job TEXT NOT NULL, session TEXT NOT NULL, captured TEXT NOT NULL,
            payload TEXT NOT NULL, PRIMARY KEY(job, session)
        );
        CREATE TABLE IF NOT EXISTS states (key TEXT PRIMARY KEY, value TEXT NOT NULL);
    """)
    return db


def batch_budget(stamp):
    """Preserve the slots of the US session inside this UTC quota day."""
    from v7_option_sessions import cash_close_minutes, session_slots

    utc_day=datetime.fromtimestamp(stamp,timezone.utc).date()
    close=cash_close_minutes(utc_day)
    if close is None:
        return BUDGET
    close_at=datetime.combine(utc_day,time_of_day(close//60,close%60),NY)
    remaining=BUDGET-len(LIVE_SYMBOLS)*len(session_slots(utc_day))
    return max(0,remaining) if stamp<close_at.timestamp() else BUDGET


def reserve(db, job, candidate, stamp, budget=None):
    """Atomic across the launcher and any scheduled invocation using this cache."""
    db.execute('BEGIN IMMEDIATE')
    try:
        midnight = datetime.fromtimestamp(stamp, timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0).timestamp()
        db.execute('DELETE FROM attempts WHERE stamp < ?', (midnight - 7 * 86400,))
        previous = db.execute('SELECT stamp,status FROM attempts WHERE job=? AND candidate=? ORDER BY stamp DESC',
                              (job, candidate)).fetchall()
        if previous:
            prev_time, status = previous[0]
            if len(previous) >= (3 if job=='gamma:SPY' and status=='no_verified_data' else 2) or status not in {None, 'request_failed','500','502','503','504','no_verified_data'} or stamp-prev_time < 1800:
                return 'tried'
        total = db.execute('SELECT COUNT(*) FROM attempts WHERE stamp >= ?', (midnight,)).fetchone()[0]
        last = db.execute('SELECT MAX(stamp) FROM attempts').fetchone()[0]
        if total >= min(BUDGET,budget if budget is not None else BUDGET):
            return 'budget'
        if last is not None and stamp - last < INTERVAL:
            return 'wait'
        db.execute('INSERT INTO attempts VALUES (?,?,?,NULL)', (stamp, job, candidate))
        return 'ok'
    finally:
        db.commit()


def session_day(value):
    try:
        return datetime.strptime(value, '%Y-%m-%d').date().isoformat()
    except (TypeError, ValueError):
        return None


def number(value):
    return value if type(value) in (float, int) and math.isfinite(value) else None


def normalize(kind, symbol, payload, expected=None):
    if not isinstance(payload, dict):
        return None
    data = payload.get('data')
    if kind in ('gamma','gammaExpiry','0dte','delta'):
        if not isinstance(data, dict) or data.get('symbol') != symbol or data.get('unit') != ('shares' if kind=='delta' else 'usd_per_1pct_move'):
            return None
        day = session_day(data.get('date'))
        if day is None or expected and day != expected or number(data.get('total')) is None:
            return None
        raw_levels = data.get('levels') or {}
        if not isinstance(raw_levels, dict):
            return None
        raw_rows = data.get('rows') or []
        if not isinstance(raw_rows, list):
            return None
        rows = []
        for row in raw_rows:
            if not isinstance(row,dict) or number(row.get('net')) is None:
                continue
            if kind=='gammaExpiry':
                expiry=session_day(row.get('expiry'))
                if expiry and expiry>=day:
                    rows.append({'expiry':expiry,'net':row['net']})
            elif number(row.get('strike')) and row['strike']>0:
                rows.append({'strike':row['strike'],'net':row['net']})
        return day, {
            'total':data['total'], 'time':data.get('time'), 'spot':number(data.get('spot')),
            'levels':{k:number(raw_levels.get(k)) for k in ('flip','call_wall','put_wall','max_pain')},
            'rows':rows, 'partial':bool(data.get('next_cursor')),
            'scope':('SPX 0DTE · modelo del proveedor' if symbol=='SPX' else '0DTE · flujo direccional de opciones') if kind=='0dte' else 'Modelo agregado del proveedor',
        }
    if kind=='gammaProfile' and isinstance(data,dict):
        day=session_day(data.get('date'))
        if day!=expected or data.get('symbol')!=symbol or data.get('unit')!='usd_per_1pct_move':
            return None
        rows=[{k:row[k] for k in ('price','all_expiries_usd','near_term_usd')}
              for row in (data.get('points') or []) if isinstance(row,dict)
              and all(number(row.get(k)) is not None for k in ('price','all_expiries_usd','near_term_usd'))
              and row['price']>0]
        if len(rows)<2 or any(a['price']>=b['price'] for a,b in zip(rows,rows[1:])):
            return None
        return day,{'rows':rows,'spot':number(data.get('spot')),'flip':number(data.get('flip')),
                    'nearTermFlip':number(data.get('near_term_flip')),
                    'nearTermDays':number(data.get('near_term_dte'))}
    if kind=='gammaHistory' and expected and isinstance(data,list):
        rows={}
        for row in data:
            day=session_day(row.get('date')) if isinstance(row,dict) else None
            if day and day<=expected and number(row.get('net_gamma_usd')) is not None:
                rows[day]={'date':day,**{k:number(row.get(k)) for k in
                           ('net_gamma_usd','net_delta','net_vanna_usd','net_charm')}}
        if rows:
            return max(rows),{'rows':sorted(rows.values(),key=lambda row:row['date'])[-22:],
                               'partial':bool(payload.get('next_cursor'))}
        return None
    if kind=='gammaChanges' and isinstance(data,dict):
        day=session_day(data.get('current_date'))
        prior=session_day(data.get('previous_date'))
        if (day!=expected or not prior or prior>=day or data.get('symbol')!=symbol or
                data.get('greek')!='gamma' or data.get('unit')!='usd_per_1pct_move' or data.get('period')!='1d'):
            return None
        values={k:number(data.get(k)) for k in ('current_total','previous_total','change_total')}
        if any(value is None for value in values.values()):
            return None
        rows=[]
        for row in data.get('rows') or []:
            expiry=session_day(row.get('expiry')) if isinstance(row,dict) else None
            if expiry and number(row.get('change_net')) is not None:
                rows.append({'expiry':expiry,'change_net':row['change_net']})
        return day,{**values,'previousSession':prior,'rows':rows,'partial':bool(data.get('next_cursor'))}
    if kind=='prints' and expected and isinstance(data,list):
        rows = {}
        for row in data:
            if not isinstance(row,dict) or row.get('symbol')!=symbol or row.get('venue')!='dark_pool' or row.get('kind')!='trade':
                continue
            provider_id = row.get('id')
            price,size,notional = (number(row.get(k)) for k in ('price','size','notional_usd'))
            if type(provider_id) is not int or provider_id<=0 or type(size) is not int or not price or price<=0 or size<=0:
                continue
            if notional is None or abs(notional-price*size)>max(1,price*size*.001):
                continue
            try:
                at = datetime.fromisoformat(row['time'].replace('Z','+00:00'))
                if at.tzinfo is None or at.astimezone(NY).date().isoformat()!=expected:
                    continue
            except (KeyError,AttributeError,TypeError,ValueError):
                continue
            rows[str(provider_id)]={'id':str(provider_id),'time':at.astimezone(timezone.utc).isoformat(),
                                   'price':price,'size':size,'notional':notional}
        if rows:
            return expected, {'rows':sorted(rows.values(),key=lambda x:x['time'],reverse=True),
                              'partial':bool(payload.get('next_cursor'))}
        return None
    if kind=='darkFlow' and expected and isinstance(data,list):
        rows={}
        fields=('dark_notional_usd','exchange_notional_usd','dark_prints','exchange_prints',
                'buy_notional_usd','sell_notional_usd','mid_notional_usd','net_notional_usd')
        for row in data:
            if not isinstance(row,dict) or row.get('date')!=expected:
                continue
            try:
                at=datetime.fromisoformat(row['time'].replace('Z','+00:00'))
                if at.tzinfo is None or at.astimezone(NY).date().isoformat()!=expected:
                    continue
            except (KeyError,AttributeError,TypeError,ValueError):
                continue
            values={k:number(row.get(k)) for k in fields}
            if values['dark_notional_usd'] is None or any(v is not None and v<0 for k,v in values.items() if k!='net_notional_usd'):
                continue
            venues=row.get('venues')
            venues={k:v for k,v in venues.items() if number(v) is not None and v>=0} if isinstance(venues,dict) else {}
            stamp=at.astimezone(timezone.utc).isoformat()
            rows[stamp]={'time':stamp,**values,'venues':venues}
        if rows:
            return expected,{'rows':sorted(rows.values(),key=lambda row:row['time']),
                             'partial':bool(payload.get('next_cursor'))}
        return None
    if kind=='daily' and expected and isinstance(data,list):
        fields=('dark_notional_usd','exchange_notional_usd','opening_auction_usd','closing_auction_usd','prints','rank')
        for row in data:
            if isinstance(row,dict) and row.get('symbol')==symbol and row.get('date')==expected:
                values={k:number(row.get(k)) for k in fields}
                if values['dark_notional_usd'] is not None and all(v is None or v>=0 for v in values.values()):
                    return expected, values
        return None
    if kind in ('levels1','levels5','levels21') and expected and isinstance(data, list):
        # The request specifies the end date. Preserve the actual window if provided.
        meta = payload.get('meta') or {}
        if not isinstance(meta, dict):
            return None
        end = session_day(meta.get('to'))
        if end and end != expected:
            return None
        rows = []
        for row in data:
            if not isinstance(row, dict):
                continue
            fields = {k:number(row.get(k)) for k in ('low','high','price','notional_usd','prints')}
            if any(v is None for v in fields.values()) or not 0 < fields['low'] <= fields['price'] <= fields['high']:
                continue
            if fields['notional_usd'] > 0 and fields['prints'] > 0:
                fields['distance_pct']=number(row.get('distance_pct'))
                share=number(row.get('share'))
                fields['share']=share if share is not None and 0<=share<=1 else None
                rows.append(fields)
        if rows:
            return expected, {'rows':rows, 'from':session_day(meta.get('from')), 'to':end}
    return None


def fetch(http, key, kind, symbol, day=None, *, live=False):
    if kind == '0dte':
        endpoint = '/options/exposure/0dte'
        params = {'view':'strikes'}
    elif kind in ('gamma','gammaExpiry','delta'):
        endpoint = '/options/exposure'
        params = {'greek':'delta' if kind=='delta' else 'gamma', 'by':'strike', 'limit':1000}
        if kind == 'gammaExpiry':
            params['by'] = 'expiry'
    elif kind in ('gammaProfile','gammaHistory','gammaChanges'):
        routes={'gammaProfile':'profile','gammaHistory':'history','gammaChanges':'changes'}
        endpoint='/options/exposure/'+routes[kind]
        if kind=='gammaHistory':
            start=datetime.fromisoformat(day).date()-timedelta(days=33)
            params={'from':start.isoformat(),'to':day,'limit':35}
        elif kind=='gammaChanges':
            params={'greek':'gamma','period':'1d','by':'expiry','limit':30}
        else:
            params={}
    elif kind=='prints':
        endpoint = '/darkpool/prints'
        params = {'venue':'dark_pool','kind':'trade','limit':100,'sort':'notional'}
    elif kind=='darkFlow':
        endpoint = '/darkpool/flow'
        params = {'interval':'30m','venue':'all'}
    elif kind=='daily':
        endpoint = '/darkpool/daily'
        params = {}
    else:
        endpoint = '/darkpool/levels'
        params = {'window':int(kind[6:]), 'limit':12}
    if day and not live and kind not in ('gammaProfile','gammaHistory','gammaChanges'):
        params['date'] = day
    try:
        response = http.get(BASE + endpoint, params={**params, 'symbol':symbol, 'apiKey':key},
                            timeout=20, allow_redirects=False)
        if response.status_code != 200:
            if response.status_code==403:
                try:
                    error=response.json()
                except ValueError:
                    error={}
                if isinstance(error,dict) and (
                        error.get('code')=='missing_scope' or error.get('error')=='missing_scope' or
                        isinstance(error.get('error'),dict) and error['error'].get('code')=='missing_scope'):
                    return 'missing_scope',None
            return str(response.status_code), None
        value=normalize(kind,symbol,response.json(),day)
        if live and value:
            try:
                observed=datetime.fromisoformat(value[1]['time'].replace('Z','+00:00'))
                if observed.tzinfo is None or observed.astimezone(NY).date().isoformat()!=day:
                    return 'no_verified_data',None
            except (KeyError,AttributeError,TypeError,ValueError):return 'no_verified_data',None
        return ('received', value) if value else ('no_verified_data', None)
    except (requests.RequestException, ValueError):
        # Avoid logging credential-bearing URLs or raw responses.
        return 'request_failed', None


def fetch_chain(key, symbol, day, client=None, *, extra_page=None):
    """Fetch one monthly scope. Any additional request needs a quota reservation."""
    from v7_tradytics_chain import normalize_contracts
    from v7_option_sessions import next_standard_expiry
    try:
        from tradytics import Client, TradyticsError
    except ImportError:
        return "sdk_unavailable", None
    try:
        client = client or Client(key, timeout=20, max_retries=0)
        args = dict(symbol=symbol, date=day, expiry=next_standard_expiry(day), limit=1000)
        payload = client.options.contracts(**args)
        if payload.get('next_cursor') and extra_page and extra_page():
            try:
                following = client.options.contracts(**args, cursor=payload['next_cursor'])
                first, second = payload.get('meta', {}), following.get('meta', {})
                same_snapshot = all(first.get(k) and first[k] == second.get(k)
                                    for k in ('date','symbol','as_of'))
                if same_snapshot and isinstance(following.get('data'), list):
                    payload = {**following, 'data': payload['data'] + following['data']}
            except TradyticsError as exc:
                if exc.status in (401, 402, 403, 429):
                    return str(exc.status), normalize_contracts(payload,symbol,day)
        value = normalize_contracts(payload,symbol,day)
        return ("received",value) if value else ("no_verified_data",None)
    except TradyticsError as exc:
        return ('chain_forbidden' if exc.status==403 else 'request_failed' if not exc.status else str(exc.status)),None
    except (OSError,ValueError,TypeError):
        return "request_failed",None


def collect(path, key, *, group='all', now=None, http=None, pause=time.sleep, clock=time.time):
    if not key:
        return 'not_configured'
    now = now or datetime.now(NY)
    now = now.astimezone(NY)
    if group=='auto':
        from v7_option_sessions import completed_session, daily_map_day, friday_close
        friday = friday_close(now,provider=True)
        if daily_map_day(now) is None and not friday:
            return 'outside_schedule'
        candidate = friday or completed_session(now)
    else:
        from v7_option_sessions import holiday
        candidate=now.date()
        if now.hour<19:
            candidate-=timedelta(days=1)
        while holiday(candidate):
            candidate-=timedelta(days=1)
        candidate=candidate.isoformat()
    with closing(connect(path)) as db, closing(requests.Session()) as session:
        http = http or session
        halted = db.execute("SELECT value FROM states WHERE key='pause_until'").fetchone()
        if halted and clock() < float(halted[0]):
            return 'provider_paused'

        def reserve_batch(job):
            stamp=clock()
            return reserve(db,job,candidate,stamp,budget=batch_budget(stamp))

        def capture(kind, symbol, day):
            capture_job = f'{kind}:{symbol}'
            # Attempts from the removed /options/chain endpoint must not block /contracts.
            job = f'contracts-monthly:{symbol}' if kind=='chain' else capture_job
            # Missing entitlement applies to this route, not to the account.
            # Reuse the denial for this session without spending another call.
            route_kinds = ('gamma','gammaExpiry','delta') if kind in ('gamma','gammaExpiry','delta') else (job.split(':',1)[0],)
            denied = any(db.execute(
                "SELECT 1 FROM attempts WHERE candidate=? AND job LIKE ? "
                "AND status IN ('403','missing_scope','chain_forbidden') LIMIT 1",
                (candidate, route_kind + ':%'),
            ).fetchone() for route_kind in route_kinds)
            if denied:
                return 'missing_scope', None
            attempt = reserve_batch(job)
            if attempt == 'wait':
                pause(INTERVAL)
                attempt = reserve_batch(job)
            if attempt != 'ok':
                return attempt, None
            def extra_page():
                # One extra page per main index, counted in the same persistent budget.
                page_job = f'{job}:page2'
                page_attempt = reserve_batch(page_job)
                if page_attempt=='wait':
                    pause(INTERVAL)
                    page_attempt = reserve_batch(page_job)
                if page_attempt=='ok':
                    with db:
                        db.execute('UPDATE attempts SET status=? WHERE job=? AND candidate=? AND status IS NULL',
                                   ('requested',page_job,candidate))
                return page_attempt=='ok'

            if kind=='chain':
                status, data = fetch_chain(key,symbol,day,extra_page=extra_page if symbol in ('SPX','NDX') else None)
            else:
                status, data = fetch(http,key,kind,symbol,day)
            with db:
                db.execute('UPDATE attempts SET status=? WHERE job=? AND candidate=? AND status IS NULL',
                           (status,job,candidate))
            if status in ('401','402','429'):
                with db:
                    db.execute("INSERT OR REPLACE INTO states VALUES ('pause_until',?)", (str(clock()+12*3600),))
            if data:
                observed, payload = data
                with db:
                    db.execute('INSERT OR REPLACE INTO captures VALUES (?,?,?,?)',
                               (capture_job, observed, datetime.now(timezone.utc).isoformat(), json.dumps(payload)))
            return status, data

        # The options batch waits for a verified publication. Dark-pool
        # requests are validated independently against the requested session.
        day=candidate
        if group!='dark':
            discovery=db.execute('SELECT value FROM states WHERE key=?', ('session:'+candidate,)).fetchone()
            if discovery:
                day=discovery[0]
            else:
                status,data=capture('gamma','SPY',candidate)
                if not data and status not in ('403','missing_scope'):
                    return status
                if data:
                    day=data[0]
                    with db:
                        db.execute('INSERT OR REPLACE INTO states VALUES (?,?)', ('session:'+candidate,day))
        jobs = []
        benchmark=PRIORITY[datetime.fromisoformat(day).toordinal()%len(PRIORITY)]
        dark_symbol=DARK[datetime.fromisoformat(day).toordinal()%len(DARK)]
        if group == 'auto':
            jobs += [('chain',s) for s in CHAIN_SYMBOLS]
            # Cover two additional symbols each session before lower-priority
            # aggregate requests. Count trading days, so weekends never skip a pair.
            from v7_option_sessions import holiday
            end = datetime.fromisoformat(day).date()
            anchor = end.replace(year=2026,month=1,day=1)
            offset = 2*sum(not holiday(anchor+timedelta(days=i)) for i in range((end-anchor).days))
            jobs += [('chain',s) for s in (ROTATION_SYMBOLS[(offset+i)%len(ROTATION_SYMBOLS)] for i in range(2))
                     if s in SYMBOLS and s not in CHAIN_SYMBOLS]
            # Daily levels first. Otherwise aggregate requests can starve the
            # entire OTC batch. Rotate secondary windows inside the same cap.
            jobs += [('levels1',s) for s in PRIORITY]
            if dark_symbol not in PRIORITY:
                jobs += [('levels1',dark_symbol)]
            jobs += [('prints',dark_symbol)]
            jobs += [('levels5',benchmark), ('levels21',benchmark)]
            jobs += [('gammaChanges',benchmark)]
            # The verified DJX route returned 404. Keep it available for
            # explicit refreshes without consuming a daily background call.
            core = ('SPX','NDX','QQQ','GLD','DIA','SLV','USO','BNO')
            tail = [s for s in SYMBOLS if s not in core+('SPY','DJX')]
            start = offset % max(1,len(tail))
            jobs += [('gamma',s) for s in (*core,*tail[start:],*tail[:start]) if s in SYMBOLS]
            jobs += [('gammaExpiry',s) for s in BY_EXPIRY]
            jobs += [('0dte',s) for s in LIVE_SYMBOLS]
            jobs += [(kind,benchmark) for kind in ('daily','darkFlow')]
        if group in ('all','options'):
            # These aggregates have their own universe. Keep one benchmark
            # per manual batch under the same shared quota.
            jobs += [('gammaProfile','SPX'),('gammaHistory',benchmark),('gammaChanges',benchmark)]
            if group=='all':
                jobs += [(kind,benchmark) for kind in ('levels1','levels5','levels21','daily','darkFlow')]
            jobs += [('chain',s) for s in CHAIN_SYMBOLS]
            jobs += [('gamma',s) for s in SYMBOLS if s != 'SPY']
            jobs += [('0dte','SPX'),('delta','SPY')]
            jobs += [('gammaExpiry',s) for s in BY_EXPIRY]
        if group in ('all','dark'):
            jobs += [('levels1',s) for s in PRIORITY]
            jobs += [(f'levels{window}',s) for s in DARK for window in (5,21)]
            jobs += [('daily',s) for s in PRIORITY]
            jobs += [('darkFlow',s) for s in PRIORITY]
            if group=='dark':
                jobs.insert(0,('prints',dark_symbol))
        blocked_levels = db.execute(
            "SELECT 1 FROM attempts WHERE candidate=? AND job LIKE 'levels%:%' AND status IN ('403','missing_scope') LIMIT 1",
            (candidate,),
        ).fetchone() is not None
        for kind, symbol in jobs:
            if kind.startswith('levels') and blocked_levels:
                continue
            status, _ = capture(kind, symbol, day)
            if kind.startswith('levels') and status in ('403','missing_scope'):
                blocked_levels = True
                continue
            if kind=='prints' and status=='403':
                continue
            if status in ('401','402','429','budget','wait'):
                return status
        return 'checked'


def collect_open_session(path,key,*,now=None,http=None,pause=time.sleep,clock=time.time):
    from v7_option_sessions import capture_window
    window=capture_window(now or datetime.now(NY))
    if not key:return 'not_configured'
    if window is None:return 'outside_session'
    day,slot=window
    with closing(connect(path)) as db,closing(requests.Session()) as session:
        halted=db.execute("SELECT MAX(CAST(value AS REAL)) FROM states WHERE key IN ('pause_until','live_pause_until')").fetchone()
        if halted and halted[0] and clock()<float(halted[0]):return 'provider_paused'
        for symbol in LIVE_SYMBOLS:
            job=f'0dte-session:{symbol}:{slot}'
            status=reserve(db,job,day,clock())
            if status=='wait':
                pause(INTERVAL);status=reserve(db,job,day,clock())
            if status in ('tried',):continue
            if status!='ok':return status
            status,data=fetch(http or session,key,'0dte',symbol,day,live=True)
            if data:
                provider_time=datetime.fromisoformat(data[1]['time'].replace('Z','+00:00'))
                if capture_window(provider_time,observation=True)!=window or provider_time.timestamp()>clock()+60:
                    status,data='no_verified_data',None
            with db:
                db.execute('UPDATE attempts SET status=? WHERE job=? AND candidate=? AND status IS NULL',(status,job,day))
                if data:
                    observed,value=data
                    value['captureWindow']=slot
                    saved_at=datetime.fromtimestamp(clock(),timezone.utc).isoformat()
                    record=json.dumps(value)
                    db.executemany('INSERT OR REPLACE INTO captures VALUES (?,?,?,?)',
                        [('0dte:'+symbol,observed,saved_at,record),(job,observed,saved_at,record)])
                if status in ('401','402','403','429'):
                    db.execute("INSERT OR REPLACE INTO states VALUES (?,?)",('pause_until' if status in ('401','429') else 'live_pause_until',str(clock()+12*3600)))
            if status in ('401','402','403','429'):return status
    return 'checked'


def cached_symbol(path, symbol, *, model_for=None):
    """Optional model callback must value each capture against its own close."""
    result = {}
    if not path.is_file():
        return result
    with closing(sqlite3.connect(path)) as db:
        for kind in ('chain','gamma','gammaExpiry','0dte','delta','gammaProfile','gammaHistory','gammaChanges','levels1','levels5','levels21','daily','darkFlow','prints'):
            captures = db.execute('SELECT session,captured,payload FROM captures WHERE job=? ORDER BY session DESC LIMIT 22',
                                  (f'{kind}:{symbol}',)).fetchall()
            if captures:
                day, captured, payload = captures[0]
                result[kind] = {'session':day, 'capturedAt':captured, **json.loads(payload)}
                if kind=='chain':
                    market=result[kind]['market']
                    history={}
                    prior=[]
                    for session,stamp,raw in reversed(captures):
                        snapshot = market if session == day else json.loads(raw)['market']
                        if model_for:
                            snapshot = model_for(symbol,session,stamp,snapshot)
                            if session == day:
                                market=result[kind]['market']=dict(snapshot)
                        for p in snapshot['profiles']:
                            key=f"{symbol}:{p['expiration']}:{p['contractCode']}@{p['source']}"
                            fields=('expiration','source','callOi','putOi','callVolume','putVolume','gammaNet',
                                    'gammaFlip','callWallOi','putWallOi','maxPain','ivAtm')
                            record={'date':session,**{k:p.get(k) for k in fields}}
                            history.setdefault(key,[]).append(record)
                            if session < day and (p.get('gammaNet') is not None or p.get('gammaFlip') is not None):
                                prior.append(dict(record,contractCode=p['contractCode'],observedAt=p.get('observedAt') or session))
                    market['dailySnapshots']=history
                    if prior:
                        market['lastValidProfiles']=prior
                if kind=='daily':
                    result[kind]['history']=[{'session':s,**json.loads(raw)} for s,_,raw in captures]
                if kind in ('gamma','0dte'):
                    result[kind]['history'] = [
                        {'session':s,'total':entry['total'],'flip':entry['levels']['flip']}
                        for s, _, raw in captures if (entry:=json.loads(raw))
                    ]
                if kind=='0dte':
                    last_slots=[]
                    for slot in ('open','midday','late'):
                        row=db.execute('SELECT captured,payload FROM captures WHERE job=? AND session=?',
                                       (f'0dte-session:{symbol}:{slot}',day)).fetchone()
                        if row:
                            saved=json.loads(row[1])
                            last_slots.append({'window':slot,'capturedAt':row[0],'time':saved.get('time'),
                                               'total':saved.get('total')})
                    result[kind]['intradaySlots']=last_slots
    return result


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.parse_args()
    print(collect(cache_path(), os.getenv('TRADYTICS_API_KEY')), flush=True)
