"""Read-only local health report. No market requests, credentials or AI calls."""
import json
import os
from pathlib import Path
import sqlite3
import sys
from contextlib import closing
from datetime import datetime, timezone
from urllib.request import urlopen

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from v7_option_sessions import MADRID, NY, completed_session, daily_map_day
from v7_refresh_policy import utc_date
from scripts.options_coverage import FIELDS, cells


def due_day(now, previous_day):
    day = daily_map_day(now)
    if day is None:
        # A restart during the weekend can recover Friday, once.
        local = now.astimezone(MADRID)
        if local.weekday() < 5:
            return None
        from datetime import timedelta
        day = (local.date() - timedelta(days=local.weekday() - 4)).isoformat()
    return day if day != previous_day else None


def evaluate(feed, service, captures, now, attempts=()):
    expected = str(completed_session(now))[:10]
    issues = {}
    job = service.get('job') or {}
    running = job.get('state') == 'running'
    if job.get('state') == 'failed':
        issues['refresh'] = 'Actualización fallida; se conserva el último snapshot'
    if not service.get('service'):
        issues['service'] = 'Servicio local inaccesible'
    if not service.get('privateConfigured'):
        issues['credentials'] = 'Tradytics no configurado o servicio inaccesible'
    markets = feed.get('options', {}).get('markets', [])
    if not markets:
        issues['feed'] = 'Snapshot sin catálogo de opciones'
    dates = []
    for market in markets:
        ticker = market.get('ticker', '?')
        source = market.get('source') or ''
        profiles = []
        datetime_market = 'yahoo' in source.lower()
        for profile in market.get('profiles', []):
            observed = profile.get('observedAt') or profile.get('referencePriceObservedAt')
            quote_at = utc_date(observed)
            session = quote_at.astimezone(NY).date().isoformat() if quote_at and datetime_market else str(observed or '')[:10]
            expiration_at = utc_date(profile.get('expirationAt'))
            expiry = profile.get('expiration')
            profile_zone = NY if datetime_market else MADRID
            expired = (expiration_at <= now if expiration_at else
                       bool(expiry and expiry < now.astimezone(profile_zone).date().isoformat()))
            profiles.append({'expiration': expiry, 'expired': expired, 'observedAt': observed,
                             'source': profile.get('source') or source,
                             'session': session or None,
                             'coverage': {field: value for (_, field, _), value in zip(FIELDS, cells(market, profile))}})
        quote = market.get('quoteObservedAt') or (market.get('asOf') if not source else None)
        dates.append({'ticker': ticker, 'observed': quote, 'source': source,
                      'snapshotAt': market.get('asOf'), 'retained': bool(market.get('retainedChain')),
                      'profiles': profiles})
        if not running and (not quote and not profiles or
                not source and quote and str(quote)[:10] < expected):
            issues['public:' + ticker] = 'Observación anterior al cierre esperado o sin fecha'
        if profiles and all(p['expired'] for p in profiles):
            issues['expiry:' + ticker] = 'El snapshot solo contiene vencimientos caducados'
    if not captures:
        issues['private:empty'] = 'Sin capturas privadas disponibles'
    private = []
    for name, session, captured in captures:
        private.append({'job': name, 'session': session, 'capturedAt': captured,
                        'matchesExpectedSession': str(session)[:10] == expected})
    if (not running and service.get('privateConfigured') and captures
            and all(str(session)[:10] < expected for _, session, _ in captures)):
        issues['tradytics:stale'] = 'No hay capturas privadas para el último cierre esperado; se conserva el último dato válido'
    for name, candidate, status in attempts:
        if candidate == expected and status in {'401','402','403','429','request_failed',
                                                '500','502','503','504','no_verified_data'}:
            reason = {'429':'Cuota agotada', 'no_verified_data':'Sin dato verificable'}.get(status)
            issues['tradytics:' + name] = reason or ('Error de Tradytics: ' + status)
    health = feed.get('sourceHealth', {})
    for name, outcome in health.items():
        if outcome.get('status') in {'retained', 'authorization_required'}:
            issues['source:' + name] = outcome['status']
    prints = feed.get('darkPoolPrints', {})
    print_assets = {}
    for ticker, asset in prints.get('assets', {}).items():
        rows = [row for row in asset.get('prints', []) if row.get('realPrint') is True]
        print_assets[ticker] = {'printCount': len(rows),
                                'latestPrintAt': max((row.get('timestamp') or '' for row in rows), default='') or None,
                                'sources': sorted({row['source'] for row in rows if row.get('source')}),
                                'venueAggregates': bool(asset.get('venueClusters')),
                                'status': asset.get('dataStatus')}
    return {'checkedAt': now.isoformat(), 'expectedUsSession': expected,
            'state': 'updating' if running else 'attention' if issues else 'ok',
            'issues': issues, 'publicObservations': dates, 'sourceHealth': health,
            'darkPrints': {'status': prints.get('dataStatus'), 'lastSuccess': prints.get('lastSuccessfulUpdate'),
                           'assets': print_assets},
            'privateObservations': private}


def persist(report, path):
    try:
        previous = json.loads(path.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        previous = {}
    old, new = previous.get('issues', {}), report['issues']
    if report['state'] == 'updating' or 'service' in new:
        new = {**old, **new}
        report['issues'] = new
    changes = [{'id': k, 'state': 'open', 'message': v} for k,v in new.items() if old.get(k) != v]
    changes += [{'id': k, 'state': 'resolved'} for k in old if k not in new]
    report['changes'] = changes
    path.parent.mkdir(parents=True, exist_ok=True)
    event = {'at': report['checkedAt'], 'state': report['state'], 'changes': changes}
    with path.with_name('daily-health-runs.jsonl').open('a', encoding='utf-8') as out:
        out.write(json.dumps(event, ensure_ascii=False) + '\n')
    if changes:
        with path.with_name('daily-health-events.jsonl').open('a', encoding='utf-8') as out:
            out.write(json.dumps({'at': report['checkedAt'], 'changes': changes}, ensure_ascii=False) + '\n')
    temp = path.with_suffix('.tmp')
    temp.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
    os.replace(temp, path)


def main(service=None, day=None):
    folder = Path(os.environ['LOCALAPPDATA']) / 'MacroMonitor'
    if service is None:
        try:
            with urlopen('http://127.0.0.1:8766/api/refresh', timeout=10) as response:
                service = json.load(response)
        except (OSError, ValueError):
            service = {}
    try:
        feed = json.loads((ROOT / 'macro-feed-v7.json').read_text(encoding='utf-8-sig'))
    except (OSError, ValueError):
        feed = {}
    captures = []
    attempts = []
    try:
        with closing(sqlite3.connect((folder / 'tradytics.sqlite3').as_uri() + '?mode=ro', uri=True, timeout=5)) as db:
            captures = db.execute('SELECT job, session, captured FROM captures c WHERE captured = (SELECT MAX(captured) FROM captures WHERE job=c.job)').fetchall()
            attempts = db.execute('SELECT job, candidate, status FROM attempts WHERE rowid IN (SELECT MAX(rowid) FROM attempts GROUP BY job, candidate)').fetchall()
    except sqlite3.Error:
        pass
    report = evaluate(feed, service, captures, datetime.now(timezone.utc), attempts)
    report['scheduledDay'] = day
    report['localDay'] = datetime.now(timezone.utc).astimezone(MADRID).date().isoformat()
    path = folder / 'daily-health.json'
    if day is None:
        try:
            report['scheduledDay'] = json.loads(path.read_text(encoding='utf-8')).get('scheduledDay')
        except (OSError, ValueError):
            pass
    persist(report, path)
    print(json.dumps({'state': report['state'], 'issues': len(report['issues']), 'changes': len(report['changes'])}))
    return report


if __name__ == '__main__':
    main()
