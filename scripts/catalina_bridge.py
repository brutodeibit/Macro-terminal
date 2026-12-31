"""Local account-only command queue for Catalina. All actions are explicit."""
import argparse
from contextlib import closing
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import sqlite3
import time
from uuid import UUID, uuid4

ACTIONS = {
    'refresh': {'market', 'bonds', 'options', 'dark', 'economy', 'central', 'flows', 'macro'},
    'retry': {'tradytics'},
    'recalculate': {'snapshot'},
}
MAX_AGE = 3600


def directory():
    return Path(os.environ['LOCALAPPDATA']) / 'MacroMonitor'


def connect(folder):
    folder.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(folder / 'catalina-orders.sqlite3', timeout=5)
    db.execute("""CREATE TABLE IF NOT EXISTS orders (
        id TEXT PRIMARY KEY, action TEXT NOT NULL, target TEXT NOT NULL,
        created REAL NOT NULL, state TEXT NOT NULL, result TEXT, finished REAL
    )""")
    return db


def submit(folder, identifier, action, target):
    identifier = str(UUID(identifier))
    if target not in ACTIONS.get(action, set()):
        raise ValueError('Acción o destino no permitido')
    with closing(connect(folder)) as db, db:
        db.execute("""INSERT OR IGNORE INTO orders
            (id, action, target, created, state) VALUES (?,?,?,?, 'queued')""",
            (identifier, action, target, time.time()))
        row = db.execute('SELECT action, target, state, result FROM orders WHERE id=?',
                         (identifier,)).fetchone()
        if row[:2] != (action, target):
            raise ValueError('Identificador reutilizado con otra solicitud')
        return dict(id=identifier, state=row[2], result=json.loads(row[3]) if row[3] else None)


def recover(folder):
    with closing(connect(folder)) as db, db:
        db.execute("""UPDATE orders SET state='interrupted', finished=?
                   WHERE state='dispatching'""", (time.time(),))


def dispatch(folder, manager):
    if (manager.status() or {}).get('state') == 'running':
        return
    with closing(connect(folder)) as db, db:
        db.execute('BEGIN IMMEDIATE')
        now = time.time()
        db.execute("""UPDATE orders SET state='expired', finished=?
                    WHERE state='queued' AND created<?""", (now, now - MAX_AGE))
        order = db.execute("""SELECT id, action, target FROM orders
                            WHERE state='queued' ORDER BY created, id LIMIT 1""").fetchone()
        if order is None:
            return
        identifier, action, target = order
        db.execute("UPDATE orders SET state='dispatching' WHERE id=?", (identifier,))
    result = {}
    state = 'rejected'
    try:
        if target in ACTIONS.get(action, set()):
            if action == 'retry':
                status = manager.collect_private('auto')
                result = {'status': status}
                state = 'queued' if status == 'already_running' else 'completed'
            else:
                group = target if action == 'refresh' else 'recalculate'
                code, job = manager.start(group, automatic=True, idle_only=True)
                result = {'httpStatus': code, 'jobId': job.get('id'),
                          'retryAfter': job.get('retryAfter')}
                state = {202: 'accepted', 409: 'queued', 429: 'limited'}.get(code, 'rejected')
    except Exception as exc:
        state, result = 'failed', {'error': type(exc).__name__}
    with closing(connect(folder)) as db, db:
        db.execute('UPDATE orders SET state=?, result=?, finished=? WHERE id=?',
                   (state, json.dumps(result), None if state == 'queued' else time.time(), identifier))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest='command', required=True)
    commands.add_parser('status')
    events = commands.add_parser('events')
    events.add_argument('--offset', type=int, default=0)
    order = commands.add_parser('submit')
    order.add_argument('action', choices=ACTIONS)
    order.add_argument('target')
    order.add_argument('--id', default=str(uuid4()))
    query = commands.add_parser('order')
    query.add_argument('id')
    args = parser.parse_args()
    folder = directory()
    if args.command == 'submit':
        try:
            result = submit(folder, args.id, args.action, args.target)
        except ValueError as exc:
            parser.error(str(exc))
    elif args.command == 'order':
        with closing(connect(folder)) as db:
            row = db.execute('SELECT state, result FROM orders WHERE id=?',
                             (str(UUID(args.id)),)).fetchone()
        result = dict(state=row[0], result=json.loads(row[1]) if row[1] else None) if row else None
    elif args.command == 'status':
        path = folder / 'daily-health.json'
        result = json.loads(path.read_text(encoding='utf-8')) if path.exists() else None
    else:
        path = folder / 'daily-health-events.jsonl'
        result = {'offset': max(0, args.offset), 'events': []}
        if path.exists():
            with path.open('rb') as stream:
                stream.seek(result['offset'])
                for _ in range(100):
                    line = stream.readline()
                    if not line.endswith(b'\n'):
                        break
                    result['events'].append(json.loads(line))
                    result['offset'] = stream.tell()
    print(json.dumps(result, ensure_ascii=True))


if __name__ == '__main__':
    main()
