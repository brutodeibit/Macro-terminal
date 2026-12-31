import json
from datetime import datetime, timezone
from pathlib import Path
import tempfile
import unittest
from scripts.daily_health import due_day, evaluate, persist
from scripts.catalina_bridge import dispatch, submit
from scripts.source_refresh_server import RefreshManager
from unittest.mock import patch
from uuid import uuid4

class DailyHealthTests(unittest.TestCase):
    def test_dates_and_no_duplicate_alerts(self):
        now = datetime(2026, 12, 17, 2, tzinfo=timezone.utc)
        result = evaluate({'options': {'markets': [{'ticker': 'SPY', 'asOf': '2026-12-16'}]}},
                          {'service': 'local', 'privateConfigured': True},
                          [('chain:SPY', '2026-12-16', now.isoformat())], now)
        self.assertEqual(result['state'], 'ok')
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'health.json'
            result['issues'] = {'test': 'failure'}
            persist(result, path)
            self.assertEqual(len(result['changes']), 1)
            persist(result, path)
            self.assertEqual(result['changes'], [])
            result['issues'] = {}
            result['state'] = 'updating'
            persist(result, path)
            self.assertIn('test', result['issues'])
            result['issues'] = {}
            result['state'] = 'ok'
            persist(result, path)
            self.assertEqual(result['changes'], [{'id':'test','state':'resolved'}])

    def test_service_failure_and_stale_data(self):
        report = evaluate({'options': {'markets':[{'ticker':'SPY','asOf':'2026-12-11'}]}}, {}, [],
                          datetime(2026,12,17,2,tzinfo=timezone.utc))
        self.assertIn('service', report['issues'])
        self.assertIn('public:SPY', report['issues'])

    def test_private_captures_older_than_expected_close(self):
        now = datetime(2026, 12, 21, 0, 15, tzinfo=timezone.utc)
        feed = {'options': {'markets': [{'ticker': 'SPY', 'source': 'Yahoo',
                                         'asOf': '2026-12-18T21:00:00+00:00'}]}}
        service = {'service': 'local', 'privateConfigured': True}
        stale = evaluate(feed, service, [('chain:SPY', '2026-12-11', now.isoformat())], now)
        self.assertIn('tradytics:stale', stale['issues'])
        current = evaluate(feed, service, [('chain:SPY', '2026-12-18', now.isoformat())], now)
        self.assertNotIn('tradytics:stale', current['issues'])

    def test_schedule_midnight_and_weekend_catch_up(self):
        self.assertIsNone(due_day(datetime(2026,12,16,23,0,tzinfo=timezone.utc), None))
        self.assertEqual(due_day(datetime(2026,12,16,23,1,tzinfo=timezone.utc), None), '2026-12-17')
        saturday = datetime(2026,12,19,9,tzinfo=timezone.utc)
        self.assertEqual(due_day(saturday, '2026-12-17'), '2026-12-18')
        self.assertIsNone(due_day(saturday, '2026-12-18'))

    def test_expired_contract_and_quota_diagnostics(self):
        now = datetime(2026,12,17,2,tzinfo=timezone.utc)
        report = evaluate({'options': {'markets': [{'ticker': 'SPX', 'source': 'Yahoo',
            'asOf': now.isoformat(), 'profiles': [{'expiration':'2026-12-16',
                'expirationAt':'2026-12-16T21:00:00+00:00'}]}]}},
            {'service': 'local', 'privateConfigured': True},
            [('chain:SPY','2026-12-15',now.isoformat())], now,
            [('chain:SPY','2026-12-16','429')])
        self.assertIn('expiry:SPX', report['issues'])
        self.assertEqual(report['issues']['tradytics:chain:SPY'], 'Cuota agotada')
        self.assertIsNone(report['publicObservations'][0]['profiles'][0]['observedAt'])

    def test_catalina_rejects_unknown_orders_and_dispatches_once(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder)
            manager = RefreshManager(path)
            identifier = str(uuid4())
            with self.assertRaises(ValueError):
                submit(path, identifier, 'refresh', 'all')
            self.assertEqual(submit(path, identifier, 'recalculate', 'snapshot')['state'], 'queued')
            with self.assertRaises(ValueError):
                submit(path, identifier, 'refresh', 'options')
            with patch.object(manager, 'start', return_value=(202, {'id':'actual-job'})) as start:
                dispatch(path, manager)
                dispatch(path, manager)
                start.assert_called_once_with('recalculate', automatic=True, idle_only=True)
            self.assertEqual(submit(path, identifier, 'recalculate', 'snapshot')['result']['jobId'], 'actual-job')

if __name__ == '__main__':
    unittest.main()
