import tempfile
import unittest
from contextlib import closing
from datetime import datetime
from pathlib import Path
from unittest.mock import Mock, patch

import v7_tradytics_private as connector


def gamma(symbol, day):
    return {'data':{'symbol':symbol,'date':day,'unit':'usd_per_1pct_move','total':-12345,
                    'levels':{'flip':None},'rows':[{'strike':700,'net':-12345}]}}


class TradyticsPrivateTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name)/'cache.sqlite3'
        self.now = datetime(2026,12,11,20,tzinfo=connector.NY)
        self.stamp = self.now.timestamp()

    def test_collection_once_per_session_and_null_flip(self):
        http=Mock()

        def request(url, params, timeout, allow_redirects):
            self.assertFalse(allow_redirects)
            if url.endswith(('/options/exposure','/options/exposure/0dte')):
                value=gamma(params['symbol'],params['date'])
                if params.get('greek')=='delta':value['data']['unit']='shares'
            elif url.endswith(('/options/exposure/profile','/options/exposure/history','/options/exposure/changes','/darkpool/flow')):
                return Mock(status_code=404)
            elif url.endswith('/darkpool/daily'):
                value={'data':[{'symbol':params['symbol'],'date':params['date'],'dark_notional_usd':1000}]}
            else:
                value={'data':[{'price':699,'low':698,'high':700,'notional_usd':1000,'prints':2}],
                       'meta':{'to':params['date'],'from':'2026-12-07'}}
            return Mock(status_code=200,json=lambda:value)
        http.get.side_effect=request

        def pause(seconds):
            self.stamp += seconds

        aggregate_requests = (len(connector.SYMBOLS) + 9 + 2*len(connector.DARK)
                              + 3*len(connector.PRIORITY) + len(connector.BY_EXPIRY))
        with (patch.object(connector,'fetch_chain',return_value=('no_verified_data',None)) as sdk,
              patch.object(connector,'BUDGET',aggregate_requests+len(connector.CHAIN_SYMBOLS))):
            for _ in range(2):
                self.assertEqual(connector.collect(self.path,'test',now=self.now,http=http,pause=pause,clock=lambda:self.stamp),'checked')
        self.assertEqual(sdk.call_count,len(connector.CHAIN_SYMBOLS))
        self.assertEqual(http.get.call_count, aggregate_requests-4)
        self.assertEqual(connector.cached_symbol(self.path,'SPY')['gamma']['session'],'2026-12-11')
        self.assertIsNone(connector.cached_symbol(self.path,'SPY')['gamma']['levels']['flip'])
        self.assertEqual(connector.cached_symbol(self.path,'GLD')['levels5']['rows'][0]['prints'],2)
        self.assertEqual(connector.cached_symbol(self.path,'SPX')['0dte']['history'][0]['session'],'2026-12-11')
        self.assertEqual(connector.cached_symbol(self.path,'SPY')['delta']['total'],-12345)
        self.assertNotIn('apiKey',str(connector.cached_symbol(self.path,'SPY')))

    def test_auto_recovers_chain_after_legacy_attempt(self):
        day = '2026-12-11'
        http = Mock()
        http.get.return_value = Mock(status_code=200,json=lambda:gamma('SPY',day))
        profile = {'expiration':'2026-12-18','contractCode':'SPXW','source':'Tradytics'}
        with closing(connector.connect(self.path)) as db:
            with db:
                db.execute('INSERT INTO attempts (job,candidate,stamp,status) VALUES (?,?,?,?)',
                           ('chain:SPX',day,self.stamp-90,'410'))

        def pause(seconds):
            self.stamp += seconds

        with (patch.object(connector,'CHAIN_SYMBOLS',('SPX',)),
              patch.object(connector,'SYMBOLS',('SPY',)),
              patch.object(connector,'BY_EXPIRY',()),
              patch.object(connector,'fetch_chain',return_value=('received',(day,{'market':{'profiles':[profile]}}))) as sdk):
            self.assertEqual(connector.collect(self.path,'test',group='auto',now=self.now,
                                              http=http,pause=pause,clock=lambda:self.stamp),'checked')
        sdk.assert_called_once()
        saved = connector.cached_symbol(self.path,'SPX')['chain']['market']['profiles']
        self.assertEqual(saved,[profile])

    def test_prints_keep_only_explicit_dark_pool_reported_trades(self):
        sample=dict(id=179701234567890123,price=100,size=7,notional_usd=700,
                    time='2026-12-11T15:00:00Z',symbol='SPY',venue='dark_pool',kind='trade')
        payload={'data':[sample,sample,dict(sample,id=2,venue='nasdaq'),dict(sample,id=3,kind='close'),
                         dict(sample,id=4,time='2026-12-12T15:00:00Z')],'next_cursor':'next'}
        day,normalized=connector.normalize('prints','SPY',payload,'2026-12-11')
        self.assertEqual(day,'2026-12-11')
        self.assertEqual([r['id'] for r in normalized['rows']],[str(sample['id'])])
        self.assertTrue(normalized['partial'])
        self.assertNotIn('side',normalized['rows'][0])

    def test_denied_exposure_does_not_block_chains_or_retry_denied_route(self):
        calls = []
        def request(url, params, **kwargs):
            calls.append(url)
            return Mock(status_code=403, json=lambda:{'code':'missing_scope'})
        def pause(seconds):
            self.stamp += seconds
        with (patch.object(connector,'fetch_chain',return_value=('no_verified_data',None)) as sdk,
              patch.object(connector,'SYMBOLS',('SPY','SPX','QQQ'))):
            result = connector.collect(self.path,'test',group='options',now=self.now,
                http=Mock(get=request),pause=pause,clock=lambda:self.stamp)
        self.assertEqual(result,'checked')
        self.assertEqual(sdk.call_count,len(connector.CHAIN_SYMBOLS))
        self.assertEqual(calls.count(connector.BASE+'/options/exposure'),1)
        with closing(connector.connect(self.path)) as db:
            self.assertIsNone(db.execute("SELECT value FROM states WHERE key='pause_until'").fetchone())

    def test_chain_rotation_covers_entire_configured_catalog(self):
        self.assertEqual(set(connector.SYMBOLS),
                         set(connector.CHAIN_SYMBOLS) | set(connector.ROTATION_SYMBOLS))

    def test_denied_dark_routes_do_not_stop_authorized_options_batch(self):
        requests = []

        def request(url, params, **kwargs):
            route = url.rsplit('/', 1)[-1]
            requests.append((route, params['symbol']))
            if route in ('levels', 'prints'):
                return Mock(status_code=403, json=lambda:{})
            if route!='exposure':
                return Mock(status_code=404)
            return Mock(status_code=200,json=lambda:gamma(params['symbol'],params['date']))

        def pause(seconds):
            self.stamp += seconds

        with (patch.object(connector,'fetch_chain',return_value=('no_verified_data',None)),
              patch.object(connector,'SYMBOLS',('SPY','SPX')),
              patch.object(connector,'BY_EXPIRY',()),
              patch.object(connector,'LIVE_SYMBOLS',()),
              patch.object(connector,'PRIORITY',('SPY','GLD'))):
            self.assertEqual(connector.collect(self.path,'test',group='auto',now=self.now,
                             http=Mock(get=request),pause=pause,clock=lambda:self.stamp),'checked')
        self.assertEqual([r for r in requests if r[0]=='levels'],[('levels','SPY')])
        self.assertEqual(sum(r[0]=='prints' for r in requests),1)
        self.assertIn(('exposure','SPX'),requests)
        self.assertIn('gamma',connector.cached_symbol(self.path,'SPX'))

    def test_dark_flow_keeps_aggregates_and_validates_the_session(self):
        day='2026-12-11'
        row={'date':day,'time':'2026-12-11T15:00:00Z',
             'dark_notional_usd':1000,'dark_prints':2,'venues':{'dark_pool':1000}}
        payload={'data':[row,dict(row,time='2026-12-12T15:00:00Z')],'next_cursor':'next'}
        observed,result=connector.normalize('darkFlow','SPY',payload,day)
        self.assertEqual(observed,day)
        self.assertTrue(result['partial'])
        self.assertEqual(len(result['rows']),1)
        self.assertIsNone(result['rows'][0]['exchange_notional_usd'])
        self.assertNotIn('price',result['rows'][0])

    def test_wrong_session_and_other_asset_rejected(self):
        self.assertIsNone(connector.normalize('gamma','SPY',gamma('QQQ','2026-12-11'),'2026-12-11'))
        self.assertIsNone(connector.normalize('gamma','SPY',gamma('SPY','2026-12-10'),'2026-12-11'))
        self.assertIsNone(connector.normalize('gamma','SPY',gamma('SPY','2099-12-11'),'2026-12-11'))

    def test_key_and_quota_gates(self):
        http=Mock()
        self.assertEqual(connector.collect(self.path,'',http=http),'not_configured')
        http.get.assert_not_called()
        http.get.return_value.status_code=429
        self.assertEqual(connector.collect(self.path,'test',now=self.now,http=http,clock=lambda:self.stamp),'429')
        self.assertEqual(connector.collect(self.path,'test',now=self.now,http=http,clock=lambda:self.stamp),'provider_paused')
        self.assertEqual(http.get.call_count,1)
        with closing(connector.connect(self.path)) as db, patch.object(connector,'BUDGET',1):
            self.assertEqual(connector.reserve(db,'gamma:QQQ','2026-12-11',self.stamp+3600),'budget')

    def test_transient_request_has_at_most_one_retry(self):
        http=Mock()
        http.get.return_value.status_code=503
        for expected,age in [('503',0),('tried',30),('503',1800),('tried',3600)]:
            self.assertEqual(connector.collect(self.path,'test',now=self.now,http=http,clock=lambda:self.stamp+age),expected)
        self.assertEqual(http.get.call_count,2)
