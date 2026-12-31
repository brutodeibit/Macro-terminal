import unittest
import json
from unittest.mock import patch, Mock
from datetime import datetime, timezone, timedelta
from v7_eurex import chain_rows, expiration_time
from market_features import _max_pain

class EurexTests(unittest.TestCase):
    def test_archive_keeps_expiring_series_and_distinguishes_missing_from_zero(self):
        from v7_eurex import archive_expirations
        options = {}
        for day, oi in [('20261119', 100), ('20261120', 0)]:
            archive_expirations(options, 'OESX', 'https://example.invalid', day, {
                'dataRows': [{'date': '20261120', 'contractType': 'M', 'callOpenInterest': oi}]
            })
        history = options['eurexExpiryHistory']['OESX']
        self.assertEqual(history['2026-11-19']['rows'][0]['callOpenInterest'], 100)
        self.assertEqual(history['2026-11-20']['rows'][0]['callOpenInterest'], 0)
        self.assertIsNone(history['2026-11-20']['rows'][0]['putOpenInterest'])

    def test_selected_expiries_and_contract_coverage_are_recorded(self):
        import v7_eurex
        today=datetime.now(timezone.utc)
        busdate=(today-timedelta(days=2)).strftime('%Y%m%d')
        dates=[(today+timedelta(days=d)).strftime('%Y%m%d') for d in (10,40)]
        def get(url, params=None):
            if params is None:
                cfg=json.dumps({'productId':'test','busDate':busdate})
                return Mock(text='<script data-product="true">'+cfg+'</script>')
            if params['filtertype']=='overview':
                return Mock(json=lambda:{'meta':{'productCode':'OESX'},'header':{'underlyingClosingPrice':100},
                         'dataRows':[{'date':day,'contractType':'M'} for day in dates]})
            return Mock(json=lambda:{'meta':{'productCode':'OESX'},'dataRowsCall':[{'strike':100,'openInterest':10}],
                                     'dataRowsPut':[{'strike':100,'openInterest':20}]})
        feed={'options':{'markets':[]}}
        with patch.object(v7_eurex,'PRODUCTS',{'SX5E':('OESX','https://example.invalid')}), patch.object(v7_eurex,'DAILY_PRODUCTS',{}),patch('market_features.get',side_effect=get):
            v7_eurex.update(feed)
        market=feed['options']['markets'][0]
        self.assertEqual(market['expiryCoverage']['OESX']['availableExpirations'],dates)
        self.assertEqual(len(market['expiryCoverage']['OESX']['selectedExpirations']),2)
        self.assertTrue(all(p['underlyingClose']==100 for p in market['profiles']))
        self.assertTrue(all(p['gammaFlip'] is None for p in market['profiles']))

        # A failed expiry must not discard the successfully refreshed expiry.
        from requests import HTTPError, Response
        response=Response()
        response.status_code=503
        def partial(url, params=None):
            if params and params.get('productdate')==dates[1]:
                raise HTTPError(response=response)
            return get(url,params)
        with patch.object(v7_eurex,'PRODUCTS',{'SX5E':('OESX','https://example.invalid')}), patch.object(v7_eurex,'DAILY_PRODUCTS',{}),patch('market_features.get',side_effect=partial):
            v7_eurex.update(feed)
        market=feed['options']['markets'][0]
        self.assertEqual(market['expiryCoverage']['OESX']['selectedExpirations'],[expiration_time(dates[0],'OESX').date().isoformat()])
        self.assertEqual([p['sourceError'] for p in market['profiles'] if p.get('retainedProfile')],['HTTP 503'])

        # A later overview can omit an expiry entirely.
        dates.pop()
        with patch.object(v7_eurex,'PRODUCTS',{'SX5E':('OESX','https://example.invalid')}), patch.object(v7_eurex,'DAILY_PRODUCTS',{}), patch('market_features.get',side_effect=get):
            v7_eurex.update(feed)
        market=feed['options']['markets'][0]
        self.assertEqual(len(market['profiles']),1)
        saved,=market['lastValidProfiles']
        self.assertTrue(saved['historicalOnly'])
        self.assertEqual(saved['contractCode'],'OESX')
        self.assertTrue(saved['strikeMap'])

    def test_contract_cutoffs_and_daylight_saving(self):
        self.assertEqual(expiration_time('20261120','ODAX').hour,12)
        self.assertEqual(expiration_time('20260619','ODAX').hour,11)
        self.assertEqual(expiration_time('20261120','OXXP').hour,11)
        self.assertEqual(expiration_time('20261120','EXSA').isoformat(),'2026-11-20T16:30:00+00:00')

    def test_missing_oi_excluded_and_no_fake_greeks(self):
        expiry=datetime(2027,1,15,tzinfo=timezone.utc)
        rows=chain_rows({'dataRowsCall':[{'strike':100,'openInterest':12,'dSettle':5},
                                       {'strike':110,'openInterest':None}],
                         'dataRowsPut':[{'strike':100,'openInterest':20,'volume':3}]},expiry)
        self.assertEqual(len(rows),2)
        self.assertEqual([r['type'] for r in rows],['C','P'])
        self.assertTrue(all(r['gamma'] is None and r['iv'] is None for r in rows))
        self.assertEqual(_max_pain(rows[:1],rows[1:]),100)

    def test_strike_marks_keep_standard_series_and_do_not_mix_versions(self):
        from v7_eurex import attach_standard_marks
        rows=[{'strike':100,'type':'C','settlementPrice':5,'version':0},
              {'strike':100,'type':'C','settlementPrice':8,'version':1},
              {'strike':100,'type':'P','settlementPrice':0,'version':0},
              {'strike':101,'type':'P','settlementPrice':2,'version':0},
              {'strike':101,'type':'P','settlementPrice':3,'version':None}]
        strikes=[{'strike':100},{'strike':101}]
        attach_standard_marks(strikes,rows)
        self.assertEqual(strikes,[{'strike':100,'callSettlement':5,'putSettlement':None},
                                  {'strike':101,'callSettlement':None,'putSettlement':None}])
