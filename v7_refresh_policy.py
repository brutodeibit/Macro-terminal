"""Shared refresh groups and conservative source cache policy (UTC)."""
from datetime import datetime, timedelta, timezone

GROUPS = {
    'market': ['RISK','FX','GLOBAL','ROTATION','BREADTH','OHLC','INDEX_CANDLES'],
    'bonds': ['TREASURY','CURVES','CANADA_CURVE','ECB_CURVE','CANADA_LONG_CURVE','JAPAN_CURVE','AUSTRALIA_CURVE','UK_CURVE','NZ_CURVE','SWISS_CURVE','SWISS_10Y','GERMANY_CURVE','BONDS'],
    'options': ['SQUAWK','OPTIONS','EUREX','INDEX_CANDLES'],
    'dark': ['DARK_POOLS','DARK_PRINTS','INFOLIB_PRINTS','OHLC'],
    'economy': ['MACRO','EUROSTAT','ECONOMIC_CALENDAR','RELEASE_CALENDAR'],
    'central': ['MEETINGS','CALENDAR'],
    'flows': ['ETF','COT','CRYPTO','SENTIMENT','FEAR','ROTATION'],
}
GROUPS['macro'] = list(dict.fromkeys(GROUPS['central']+GROUPS['economy']+GROUPS['bonds']+['FX','RISK']))
GROUPS['all'] = list(dict.fromkeys(s for values in GROUPS.values() for s in values))
GROUPS['recalculate'] = []

# A check is not an observation. Retry less often when an upstream fails.
def utc_date(value):
    try:
        dt = datetime.fromisoformat(str(value).replace('Z','+00:00'))
        return dt.astimezone(timezone.utc) if dt.tzinfo else None
    except (TypeError, ValueError):
        return None

def due(prior, hours, now, force=False):
    if force:
        return True
    next_at = utc_date(prior.get('nextCheckAt'))
    checked = utc_date(prior.get('checkedAt'))
    if checked is None or checked > now:
        return True
    return now >= (next_at or checked + timedelta(hours=hours))

def health_record(prior, hours, now, status, changed):
    failures = int(prior.get('consecutiveFailures',0) or 0)+1 if status=='retained' else 0
    # Bound retry delay; for daily sources it is still worthwhile to retry at the next scheduler tick.
    delay = min(hours, max(.25, .25*2**min(failures,6))) if failures else hours
    return {'checkedAt':now.isoformat(),'intervalHours':hours,'status':status,'changed':changed,
            'consecutiveFailures':failures,'nextCheckAt':(now+timedelta(hours=delay)).isoformat(),
            'lastSuccessfulCheckAt':now.isoformat() if status=='processed' else prior.get('lastSuccessfulCheckAt'),
            'lastContentChangeAt':now.isoformat() if changed else prior.get('lastContentChangeAt')}

# Financial content vs transport metadata. An identical financial observation fetched
# at a new time must not be counted as new information.
TRANSPORT = {'fetchedAt','checkedAt','generatedAt','updatedAttempt','lastOfficialCheck','lastOfficialAttempt','lastUpdated','sourceHealth','sourceWarnings','publication','attemptedAt','lastError'}
def content(value):
    if isinstance(value,dict):
        return {k:content(v) for k,v in value.items() if k not in TRANSPORT}
    if isinstance(value,list):
        return [content(x) for x in value]
    return value

# The report is a coverage summary, never substitutes observation timestamps.
def source_outcome(name, feed, changed, now=None):
    warnings=feed.get('sourceWarnings',{})
    curve_economy={'UK_CURVE':'uk','NZ_CURVE':'nz','SWISS_CURVE':'ch',
                   'AUSTRALIA_CURVE':'au','CANADA_CURVE':'ca'}
    if name in curve_economy:
        now=now or datetime.now(timezone.utc)
        rows={row.get('term'):row for row in feed.get('economies',{}).get(curve_economy[name],{}).get('bonds',{}).get('tenors',[])}
        dates=[]
        for term in ('2Y','10Y'):
            row=rows.get(term,{})
            try:
                if row.get('yield') is None or not row.get('observedAt'):
                    return 'partial'
                dates.append(datetime.fromisoformat(str(row['observedAt'])[:10]).date())
            except ValueError:
                return 'partial'
        if any(day>now.date() or (now.date()-day).days>10 for day in dates):
            return 'partial'
        if (name=='NZ_CURVE' and warnings.get('NZ_PRIMARY')) or (name=='CANADA_CURVE' and any((k.startswith('CANADA_group/') or k.startswith('CANADA_TB.')) and v for k,v in warnings.items())):
            return 'partial'
        return 'processed' if changed else 'unchanged'
    if name=='INDEX_CANDLES':
        series=feed.get('options',{}).get('indexCandles',{})
        failed=[row for row in series.values() if row.get('lastError')]
        valid=[row for row in series.values() if row.get('candles')]
        if failed:
            return 'partial' if valid else 'unavailable'
        return 'processed' if changed else ('unchanged' if valid else 'unavailable')
    if name=='INFOLIB_PRINTS' and warnings.get(name):
        return 'authorization_required'
    if name in ('ETF','EUROSTAT','MACRO','ECONOMIC_CALENDAR') and any(
            v and (k==name or k.startswith(name+'_')) for k,v in warnings.items()):
        return 'partial'
    if name=='OPTIONS':
        coverage=feed.get('options',{}).get('providerStatus',{})
        if coverage.get('retainedMarkets') or coverage.get('referenceOnlyMarkets') or coverage.get('partialChainMarkets'):
            return 'partial'
    if name=='EUREX' and any(k.startswith('EUREX_') for k in warnings):
        return 'partial'
    if name=='CALENDAR' and feed.get('economicCalendar',{}).get('bankScheduleStatus')=='partial':
        return 'partial'
    if name=='MEETINGS':
        conferences=[e.get('conference',{}) for eid,e in feed.get('economies',{}).items() if eid!='de']
        if any(str(c.get('verificationStatus','')).startswith('Fuente no recuperada') or 'sin publicaciones utilizables' in str(c.get('verificationStatus','')) for c in conferences):
            return 'partial'
    return 'processed' if changed else 'unchanged_or_unavailable'
