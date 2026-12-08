import unittest
from v7_infolib import normalize, update, merge_prints
from unittest.mock import patch, Mock


@patch.dict('os.environ', {'INFOLIB_PUBLIC_FEED_AUTHORIZED':'true'})
class InfoLibTests(unittest.TestCase):
    def test_visible_rows_update_counts_and_source_status_idempotently(self):
        rows = [dict(date='2026-11-13 04:08 PM', symbol='AAPL', price=100, size=200, avg_paid=20000)]
        feed = {'darkPoolPrints': {'assets': {'AAPL': {'prints': [], 'printCount': 0,
                    'shareCount': 0, 'notional': 0, 'dataStatus': 'STALE'}}}}
        with patch('market_features.get', return_value=Mock(json=lambda: {'raw': rows})):
            update(feed)
            update(feed)
        section = feed['darkPoolPrints']
        asset = section['assets']['AAPL']
        self.assertEqual(asset['printCount'], 1)
        self.assertEqual(asset['shareCount'], 200)
        self.assertEqual(asset['notional'], 20000)
        self.assertEqual(asset['observedAt'], '2026-11-13')
        self.assertIn('PROVIDER REPORTED', asset['dataStatus'])
        self.assertEqual(section['visiblePrintCount'], 1)
        self.assertEqual(len(section['prints']), 1)
        self.assertEqual(section['infolib']['visibleRows'], 1)
        self.assertIn('InfoLib', section['sources'])

    def test_date_only_without_direction_inference(self):
        row = normalize(dict(date='2026-11-13 04:08 PM', symbol='AAPL', price=100, size=200, avg_paid=20000))
        self.assertEqual(row['timestamp'], '2026-11-13')
        self.assertEqual(row['timestampPrecision'], 'date')
        self.assertEqual(row['side'], 'UNKNOWN')
        self.assertIsNone(row['timezone'])

    def test_reject_inconsistent_or_nonfinite_value(self):
        for value in (50000, float('nan')):
            self.assertIsNone(normalize(dict(date='2026-11-13 04:08 PM', symbol='AAPL', price=100, size=200, avg_paid=value)))

    def test_repeat_identical_prints_in_same_batch_not_collapsed(self):
        row=normalize(dict(date='2026-11-13 04:08 PM',symbol='AAPL',price=100,size=200,avg_paid=20000))
        result=merge_prints([], [row,row])
        self.assertEqual(len(result),2)
        self.assertEqual(len(merge_prints(result,[row,row])),2)

    def test_gold_backfill_then_incremental_preserves_observation_date(self):
        row = dict(date='2026-03-10 04:00 PM', symbol='GLD', price=100, size=20, avg_paid=2000)
        feed = {'darkPoolPrints': {'assets': {'GLD': {}, 'SPY': {}}}}
        with patch('market_features.get', side_effect=[
                Mock(json=lambda: {'raw':[row, dict(row,symbol='IAU')]}),
                Mock(json=lambda: {'raw':[dict(row,symbol='OTHER')]})]) as get:
            update(feed)
            update(feed)
        self.assertEqual([call.args[1]['limit'] for call in get.call_args_list], [5000,2000])
        assets=feed['darkPoolPrints']['assets']
        for ticker in ('GLD','IAU'):
            self.assertEqual(assets[ticker]['observedAt'],'2026-03-10')
            self.assertEqual(assets[ticker]['infoLibSampleRows'],0)
            self.assertEqual(len(assets[ticker]['prints']),1)
        self.assertEqual(assets['SPY']['prints'],[])

    def test_requires_source_permission_before_any_request(self):
        with patch.dict('os.environ', {'INFOLIB_PUBLIC_FEED_AUTHORIZED':''}), patch('market_features.get') as get:
            feed={'darkPoolPrints':{'assets':{}}}
            update(feed)
            get.assert_not_called()
            self.assertIn('INFOLIB_PRINTS',feed['sourceWarnings'])
