"""Shared refresh groups and conservative source cache policy (UTC)."""
from datetime import datetime, timedelta, timezone

GROUPS = {
    'market': ['RISK','FX','GLOBAL','ROTATION','BREADTH','OHLC'],
    'bonds': ['TREASURY','CURVES','CANADA_CURVE','ECB_CURVE','CANADA_LONG_CURVE','JAPAN_CURVE','AUSTRALIA_CURVE','UK_CURVE','NZ_CURVE','SWISS_CURVE','GERMANY_CURVE','BONDS'],
    'options': ['SQUAWK','OPTIONS','EUREX'],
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
            'lastSuccessfulCheckAt':now.isoformat() if status in ('processed','partial') else prior.get('lastSuccessfulCheckAt'),
            'lastContentChangeAt':now.isoformat() if changed else prior.get('lastContentChangeAt')}

# Financial content vs transport metadata. An identical financial observation fetched
# at a new time must not be counted as new information.
TRANSPORT = {'fetchedAt','checkedAt','generatedAt','updatedAttempt','lastOfficialCheck','lastOfficialAttempt','lastUpdated','sourceHealth','sourceWarnings','publication'}
def content(value):
    if isinstance(value,dict):
        return {k:content(v) for k,v in value.items() if k not in TRANSPORT}
    if isinstance(value,list):
        return [content(x) for x in value]
    return value

# The report is a coverage summary, never substitutes observation timestamps.
def source_outcome(name, feed, changed):
    warnings=feed.get('sourceWarnings',{})
    if name=='INFOLIB_PRINTS' and warnings.get(name):
        return 'authorization_required'
    if name=='ETF' and warnings.get('ETF'):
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
