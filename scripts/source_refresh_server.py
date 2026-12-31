"""Local source refresh service. No GitHub token or browser credentials required."""
import argparse
from contextlib import closing
import copy
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
import re
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import threading
from collections import OrderedDict
import time
from urllib.parse import parse_qs, urlsplit
import uuid

ROOT = Path(__file__).resolve().parents[1]
# Support both script invocation (Windows launcher) and module imports.
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
from v7_refresh_policy import GROUPS
from v7_option_sessions import MADRID, daily_map_day, friday_close, seconds_to_next_map_check
import v7_tradytics_private as tradytics
from v7_tradytics_credentials import get_key
from v7_futures_options import available_markets

ASSETS = {'index.html', 'claude-preview.html', 'design-preview-v2.html',
          'design-preview-v2.js', 'design-preview-v2.css', 'v7-ui.js',
          'source-refresh.js', 'macro-feed-v7.json', 'macro-feed.json',
          'data/cot-feed.json', 'statistical-monitor.html', 'stats-feed.json'}


def utc():
    return datetime.now(timezone.utc).isoformat()


def archive_references(root, cache):
    """Retain the price and timestamp together before the public snapshot changes."""
    feed = json.loads((root / 'macro-feed-v7.json').read_text(encoding='utf-8'))
    with closing(tradytics.sqlite3.connect(cache, timeout=5)) as db, db:
        db.execute("""CREATE TABLE IF NOT EXISTS option_references (
            ticker TEXT, day TEXT, observed TEXT, payload TEXT, PRIMARY KEY(ticker, day))""")
        for market in feed.get('options',{}).get('markets',[]):
            ticker=market.get('ticker')
            price=market.get('spot')
            if ticker not in tradytics.SYMBOLS or not isinstance(price,(int,float)) or not price>0:
                continue
            try:
                at=datetime.fromisoformat(market['quoteObservedAt'].replace('Z','+00:00'))
                if at.tzinfo is None or at>datetime.now(timezone.utc):
                    continue
                local=at.astimezone(tradytics.NY)
                from v7_option_sessions import cash_close_minutes
                close=cash_close_minutes(local.date())
                if close is None or local.hour*60+local.minute<close:
                    continue
            except (KeyError,AttributeError,ValueError,TypeError):
                continue
            payload={key:market.get(key) for key in ('ticker','spot','source','quoteObservedAt')}
            db.execute("""INSERT INTO option_references VALUES(?,?,?,?)
                          ON CONFLICT(ticker,day) DO UPDATE SET observed=excluded.observed,
                          payload=excluded.payload WHERE excluded.observed>option_references.observed""",
                       (ticker,local.date().isoformat(),at.astimezone(timezone.utc).isoformat(),json.dumps(payload)))


class RefreshManager:
    def __init__(self, root=ROOT, runner=None, cooldown=900):
        self.root, self.runner, self.cooldown = Path(root), runner, cooldown
        self.lock = threading.Lock()
        self.job = None
        self.last_started = {}
        self.tradytics_lock = threading.Lock()
        self.futures_lock = threading.Lock()
        self.last_futures = []
        self.price_lock = threading.Lock()
        self.model_lock = threading.Lock()
        self.models = OrderedDict()
        self.indexed_snapshot = None

    def reference(self, ticker, day):
        path = tradytics.cache_path()
        path.parent.mkdir(parents=True,exist_ok=True)
        with self.price_lock:
            version = (self.root/'macro-feed-v7.json').stat().st_mtime_ns
            if version != self.indexed_snapshot:
                archive_references(self.root,path)
                self.indexed_snapshot = version
            with closing(tradytics.sqlite3.connect(path,timeout=5)) as db:
                row=db.execute('SELECT payload FROM option_references WHERE ticker=? AND day=?',(ticker,day)).fetchone()
                return json.loads(row[0]) if row else {}

    def model_for(self, ticker, day, captured_at, market):
        # Keep raw chains private and cache only compact valuation results.
        from v7_tradytics_chain import attach_reference_model
        reference = self.reference(ticker, day)
        key = ticker, day, captured_at, json.dumps(reference, sort_keys=True)
        with self.model_lock:
            if key not in self.models:
                valued = attach_reference_model(market, reference)
                profiles = [{k:v for k,v in p.items() if k != 'contractAnalytics'}
                            for p in valued['profiles']]
                self.models[key] = dict(valued, profiles=profiles)
                if len(self.models)>96:
                    self.models.popitem(last=False)
            self.models.move_to_end(key)
            return self.models[key]

    def futures_view(self):
        with self.futures_lock:
            path=tradytics.cache_path().with_name('authorized-futures-options.json')
            try:
                self.last_futures=available_markets(path)
            except FileNotFoundError:
                return {'markets': self.last_futures,'status':'sin fichero autorizado'}
            except (OSError,ValueError,TypeError,KeyError,AttributeError) as exc:
                return {'markets': self.last_futures,'status':'fichero rechazado: '+type(exc).__name__}
            return {'markets':self.last_futures,'status':'fichero verificado'}

    def status(self):
        with self.lock:
            return copy.deepcopy(self.job)

    def start(self, group, *, automatic=False, options_day=None, idle_only=False):
        if group not in GROUPS:
            return 400, {'error': 'Grupo de fuentes desconocido.'}
        with self.lock:
            if self.job and self.job['state'] == 'running':
                if idle_only:
                    return 409, {'error': 'Hay un lote activo.'}
                return 202, copy.deepcopy(self.job)
            now = time.monotonic()
            sources = GROUPS[group]
            if automatic and group == 'all':
                sources = [s for s in sources if s not in GROUPS['options']]
            selected = [s for s in sources if now-self.last_started.get(s,-1e10)>=self.cooldown]
            remaining = max((self.cooldown-(now-self.last_started.get(s,-1e10)) for s in sources),default=0)
            if selected:
                remaining = 0
            if remaining > 0:
                return 429, {'error': 'Espera antes de repetir la consulta de estas fuentes.',
                             'retryAfter': round(remaining) + 1}
            for source in selected:
                self.last_started[source] = now
            self.job = {'id': uuid.uuid4().hex, 'group': group, 'state': 'running',
                        'startedAt': utc(), 'sources': selected, 'progress': [{'source':s,'status':'cooldown'} for s in sources if s not in selected]}
            result = copy.deepcopy(self.job)
        threading.Thread(target=self._run, args=(group,selected,automatic,options_day), daemon=True).start()
        return 202, result

    def _run(self, group, sources, automatic=False, options_day=None):
        try:
            with tempfile.TemporaryDirectory(prefix='macro-refresh-') as tmp:
                work = Path(tmp)
                for pattern in ('*.py', 'v7-*.json'):
                    for src in self.root.glob(pattern):
                        shutil.copy2(src, work / src.name)
                shutil.copy2(self.root / 'macro-feed-v7.json', work / 'macro-feed-v7.json')
                if self.runner:
                    self.runner(work, sources, self._progress)
                else:
                    self._collect(work, sources, force=not automatic or bool(options_day))
                output = work / 'macro-feed-v7.json'
                feed = json.loads(output.read_text(encoding='utf-8'))
                if not isinstance(feed.get('economies'), dict) or not feed['economies']:
                    raise ValueError('La consulta no produjo un feed válido; se conserva la copia anterior.')
                # No partially collected snapshots are exposed while a job is running.
                pending = self.root / 'macro-feed-v7.refresh.tmp'
                if options_day and set(GROUPS['options']).issubset(sources):
                    feed['localOptionsRefreshDay'] = options_day
                    pending.write_text(json.dumps(feed, ensure_ascii=False), encoding='utf-8')
                else:
                    shutil.copyfile(output, pending)
                if not self.runner and 'OPTIONS' in sources:
                    try:
                        self.reference('SPX', '')
                    except (OSError,ValueError,tradytics.sqlite3.Error):
                        self._progress('OPTIONS reference_archive_unavailable')
                os.replace(pending, self.root / 'macro-feed-v7.json')
                if group in ('all','options','dark') and not automatic and not self.runner:
                    with self.lock:
                        self.job['progress'].append({'source':'TRADYTICS_PRIVADO','status':'consulting'})
                    state = self.collect_private(group)
                    with self.lock:
                        self.job['progress'][-1]={'source':'TRADYTICS_PRIVADO','status':state}
                if group in ('all','options') and not self.runner:
                    status=self.futures_view()['status']
                    with self.lock:
                        self.job['progress'].append({'source':'FUTUROS_IMPORTADOS','status':status})
                health = {key: feed.get('sourceHealth', {}).get(key, {}) for key in sources}
                with self.lock:
                    self.job.update(state='completed', finishedAt=utc(),
                                    generatedAt=feed.get('generatedAt'), health=health,
                                    optionsDay=feed.get('localOptionsRefreshDay'))
        except Exception as exc:
            with self.lock:
                self.job.update(state='failed', finishedAt=utc(),
                                error='Consulta fallida; copia anterior conservada ('+type(exc).__name__+')')

    def collect_private(self, group='all'):
        key = get_key()
        if not key:
            return 'not_configured'
        if not self.tradytics_lock.acquire(blocking=False):
            return 'already_running'
        try:
            if group=='live':
                return tradytics.collect_open_session(tradytics.cache_path(),key)
            return tradytics.collect(tradytics.cache_path(), key, group=group)
        except (OSError, ValueError, tradytics.sqlite3.Error) as exc:
            return 'retained · '+type(exc).__name__
        finally:
            self.tradytics_lock.release()

    def _progress(self, line):
        # Updater status lines only, never provider responses, tokens or URLs.
        words = line.strip().split()
        if len(words) == 2 and words[0] in {s for values in GROUPS.values() for s in values}:
            if words[1] in {'processed', 'unchanged', 'unavailable', 'unchanged_or_unavailable', 'retained', 'cached','partial','authorization_required'}:
                with self.lock:
                    self.job['progress'].append({'source': words[0], 'status': words[1]})

    def _collect(self, work, sources, force=True):
        command = [sys.executable, '-u', str(work / 'update_preview.py')]
        if sources:
            command.extend(['--sources',*sources])
            if force:
                command.append('--force')
        else:
            command.append('--recalculate')
        with subprocess.Popen(command, cwd=work, env={**os.environ, 'MACRO_LOCAL_INDEX_CHARTS':'1'}, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                              text=True, encoding='utf-8', errors='replace') as proc:
            timer = threading.Timer(1800, proc.kill)
            timer.start()
            try:
                for line in proc.stdout:
                    self._progress(line)
                if proc.wait() != 0:
                    raise RuntimeError('La consulta no terminó. Se conserva la copia anterior. Comprueba las dependencias y la conexión.')
            finally:
                timer.cancel()


def handler(manager, port):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_):
            pass

        def allowed(self):
            return (self.headers.get('Host') in {f'localhost:{port}', f'127.0.0.1:{port}'}
                    and self.headers.get('Origin') in {None, f'http://localhost:{port}',
                        f'http://127.0.0.1:{port}', 'http://127.0.0.1:8765',
                        'http://localhost:8765', 'https://brutodeibit.github.io'})

        def headers_for(self, code, mime='application/json'):
            self.send_response(code)
            self.send_header('Content-Type', mime + '; charset=utf-8')
            self.send_header('Cache-Control', 'no-store')
            self.send_header('X-Content-Type-Options', 'nosniff')
            origin = self.headers.get('Origin')
            if origin:
                self.send_header('Access-Control-Allow-Origin', origin)
                self.send_header('Vary', 'Origin')
            self.end_headers()

        def reply(self, code, body):
            self.headers_for(code)
            self.wfile.write(json.dumps(body, ensure_ascii=False).encode('utf-8'))

        def do_OPTIONS(self):
            if not self.allowed():
                self.send_error(403)
                return
            self.send_response(204)
            self.send_header('Access-Control-Allow-Origin', self.headers.get('Origin', ''))
            self.send_header('Access-Control-Allow-Methods', 'GET, POST, OPTIONS')
            self.send_header('Access-Control-Allow-Headers', 'Content-Type, X-Macro-Refresh')
            self.send_header('Access-Control-Allow-Private-Network', 'true')
            self.end_headers()

        def do_GET(self):
            if not self.allowed():
                self.send_error(403)
                return
            name = urlsplit(self.path).path
            if name in ('/api/private-tradytics','/api/private-futures-options'):
                origin = self.headers.get('Origin')
                if (origin and origin != 'http://' + self.headers['Host']) or self.headers.get('Sec-Fetch-Site') == 'cross-site':
                    self.send_error(403)
                    return
                if name == '/api/private-futures-options':
                    self.reply(200, manager.futures_view())
                    return
                ticker = parse_qs(urlsplit(self.path).query).get('symbol', [''])[0]
                if ticker not in tradytics.SYMBOLS:
                    self.send_error(404)
                    return
                try:
                    data=tradytics.cached_symbol(tradytics.cache_path(),ticker,model_for=manager.model_for)
                except (OSError, ValueError, tradytics.sqlite3.Error):
                    self.reply(503, {'error': 'Histórico privado temporalmente inaccesible'})
                    return
                self.reply(200, {'configured':bool(get_key()), 'data':data})
                return
            if name == '/api/refresh':
                self.reply(200, {'service': 'macro-source-refresh-v1', 'codeVersion': 'opciones-desk-v3', 'privateConfigured': bool(get_key()), 'job': manager.status()})
                return
            name = name.lstrip('/') or 'index.html'
            if name not in ASSETS and not re.fullmatch(r'data/cot/fut_(?:fin|disagg)_txt_20\d{2}/(?:20\d{2}-\d{2}|unknown)\.json', name):
                self.send_error(404)
                return
            file = manager.root / name
            if not file.is_file():
                self.send_error(404)
                return
            mime = {'.html': 'text/html', '.js': 'text/javascript', '.css': 'text/css'}.get(file.suffix, 'application/json')
            self.headers_for(200, mime)
            self.wfile.write(file.read_bytes())

        def do_POST(self):
            if not self.allowed() or self.headers.get('X-Macro-Refresh') != '1':
                self.send_error(403)
                return
            if urlsplit(self.path).path != '/api/refresh':
                self.send_error(404)
                return
            try:
                length = int(self.headers.get('Content-Length', 0))
                if not 0 < length <= 512:
                    raise ValueError()
                if self.headers.get_content_type() != 'application/json':
                    raise ValueError()
                body = json.loads(self.rfile.read(length))
                if not isinstance(body, dict):
                    raise ValueError()
                code, result = manager.start(body.get('group'))
                self.reply(code, result)
            except (ValueError, TypeError):
                self.reply(400, {'error': 'Solicitud no válida.'})
    return Handler


def collect_tradytics_periodically(manager, stop):
    from v7_option_sessions import capture_window
    while not stop.is_set():
        try:
            if capture_window(datetime.now(timezone.utc)):
                live_status=manager.collect_private('live')
                if live_status not in ('tried','checked','not_configured'):
                    print('Tradytics 0DTE:',live_status,flush=True)
            if not stop.is_set():
                status=manager.collect_private('auto')
                if status not in ('tried','checked','not_configured'):
                    print('Tradytics privado:',status,flush=True)
        except (OSError, ValueError, tradytics.sqlite3.Error) as exc:
            print('Tradytics privado:', type(exc).__name__, flush=True)
        stop.wait(seconds_to_next_map_check(datetime.now(timezone.utc)))


def collect_public_periodically(manager, stop):
    """Run options once per Madrid weekday and keep the other source schedules."""
    try:
        feed = json.loads((manager.root/'macro-feed-v7.json').read_text(encoding='utf-8'))
        checked_day = feed.get('localOptionsRefreshDay')
        del feed
    except (OSError, ValueError):
        checked_day = None
    last_hour = None
    next_options_attempt = 0
    while not stop.is_set():
        now = datetime.now(MADRID)
        map_day = daily_map_day(now)
        friday = friday_close(now)
        options_day = f'{friday}-close' if friday else map_day
        status = manager.status() or {}
        if status.get('state') == 'completed':
            checked_day = status.get('optionsDay') or checked_day
        if status.get('state') != 'running':
            hour = (map_day, now.hour)
            if options_day and checked_day != options_day and time.monotonic() >= next_options_attempt:
                code, _ = manager.start('options', automatic=True, options_day=options_day)
                if code == 202:
                    next_options_attempt = time.monotonic() + 3600
            elif map_day and last_hour != hour:
                code, _ = manager.start('all', automatic=True)
                if code == 202:
                    last_hour = hour
        stop.wait(seconds_to_next_map_check(datetime.now(timezone.utc)))


def check_health_periodically(manager, stop):
    """Run the local check and connector inside the existing Windows service."""
    from scripts.catalina_bridge import directory, dispatch, recover
    from scripts.daily_health import due_day, main as check_health
    folder = directory()
    try:
        previous_day = json.loads((folder / 'daily-health.json').read_text(encoding='utf-8')).get('scheduledDay')
    except (OSError, ValueError):
        previous_day = None
    recovered = False
    while not stop.wait(20):
        try:
            if not recovered:
                recover(folder)
                recovered = True
            now = datetime.now(MADRID)
            day = due_day(now, previous_day)
            if day and manager.tradytics_lock.acquire(blocking=False):
                try:
                    configured = bool(get_key())
                    with manager.lock:
                        job = manager.job or {}
                        if job.get('state') != 'running' and (job.get('optionsDay') == day or
                                now.date().isoformat() != day or (now.hour, now.minute) >= (0, 31)):
                            check_health({'service': 'macro-source-refresh-v1', 'job': job,
                                          'privateConfigured': configured}, day=day)
                            previous_day = day
                finally:
                    manager.tradytics_lock.release()
            dispatch(folder, manager)
        except (OSError, ValueError, tradytics.sqlite3.Error) as exc:
            print('Health report:', type(exc).__name__, flush=True)


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--port', type=int, default=8766)
    parser.add_argument('--automatic',action='store_true')
    args = parser.parse_args()
    manager = RefreshManager()
    try:
        server=ThreadingHTTPServer(('127.0.0.1',args.port),handler(manager,args.port))
    except OSError as exc:
        if getattr(exc,'winerror',None)==10048:
            print('El servicio local ya está activo.')
            raise SystemExit(0)
        raise
    print(f'Macro Monitor: http://127.0.0.1:{args.port}/', flush=True)
    stop = threading.Event()
    threading.Thread(target=collect_tradytics_periodically,args=(manager,stop),daemon=True).start()
    if args.automatic:
        threading.Thread(target=collect_public_periodically,args=(manager,stop),daemon=True).start()
        threading.Thread(target=check_health_periodically,args=(manager,stop),daemon=True).start()
    try:
        server.serve_forever()
    finally:
        stop.set()
        server.server_close()
