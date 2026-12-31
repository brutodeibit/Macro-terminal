import ast, unittest, sys, types, json
from pathlib import Path
from unittest.mock import patch
from datetime import datetime, timezone
from v7_refresh_policy import health_record, source_outcome
from v7_economy_state import synchronize

class Macro(unittest.TestCase):
    def test_completed_curve_job_with_stale_two_year_is_partial(self):
        now=datetime(2026,12,31,tzinfo=timezone.utc)
        bonds={'tenors':[{'term':'2Y','yield':'4.1%','observedAt':'2026-12-17'},
                         {'term':'10Y','yield':'4.8%','observedAt':'2026-12-30'}]}
        self.assertEqual(source_outcome('UK_CURVE',{'economies':{'uk':{'bonds':bonds}}},True,now),'partial')
        bonds['tenors'][0]['observedAt']='2026-12-30'
        self.assertEqual(source_outcome('UK_CURVE',{'economies':{'uk':{'bonds':bonds}}},False,now),'unchanged')
    def test_options_refresh_preserves_dated_eurex_markets(self):
        import update_preview
        old={'ticker':'EXS1','source':'Eurex · EXS1','asOf':'2026-12-24',
             'profiles':[{'expiration':'2027-01-15','observedAt':'2026-12-24'}]}
        feed={'options':{'markets':[old]}}
        def refreshed(target):
            target['options']={'markets':[{'ticker':'SPX','source':'Yahoo Finance'}]}
        with patch.object(update_preview.mf,'update_options',side_effect=refreshed),patch.dict('os.environ',{'MACRO_LOCAL_INDEX_CHARTS':'0'}):
            update_preview.options(feed)
        self.assertEqual({row['ticker'] for row in feed['options']['markets']},{'SPX','EXS1'})
        self.assertEqual(next(row for row in feed['options']['markets'] if row['ticker']=='EXS1')['asOf'],'2026-12-24')
    def test_index_candle_health_does_not_call_failed_attempt_a_refresh(self):
        from v7_refresh_policy import content
        before={'options':{'indexCandles':{'SPX':{'candles':[{'ts':1}], 'observedAt':'2026-12-24T00:00:00+00:00'}}}}
        after={'options':{'indexCandles':{'SPX':{'candles':[{'ts':1}], 'observedAt':'2026-12-24T00:00:00+00:00',
                                                'lastError':'Sin respuesta OHLC del proveedor', 'attemptedAt':'2026-12-31T00:00:00+00:00'}}}}
        self.assertEqual(content(before),content(after))
        self.assertEqual(source_outcome('INDEX_CANDLES', after, False),'partial')
        self.assertEqual(source_outcome('INDEX_CANDLES',{'options':{'indexCandles':{'SPX':{'lastError':'error'}}}},False),'unavailable')
    def test_partial(self):
        status=source_outcome('EUROSTAT',{'sourceWarnings':{'EUROSTAT_EU':'error'}},True)
        self.assertEqual(status,'partial')
        self.assertEqual(health_record({'lastSuccessfulCheckAt':'previous'},24,datetime.now(timezone.utc),status,True)['lastSuccessfulCheckAt'],'previous')
    def test_rates(self):
        f={'economies':{'eu':{'rates':{'official':'2%','officialObservedAt':'2026-11-01'}},'de':{}}}
        row=dict(date='2026-10-01',newRate=1,sourceUrl='url')
        with patch.dict(sys.modules,v7_meetings=types.SimpleNamespace(is_decision_publication=lambda *args:True)),patch.object(Path,'read_text',return_value=json.dumps(dict(meetings={'eu':[row]},checkedAt='x'))):
            synchronize(f,'2026-12-01')
        self.assertEqual(f['economies']['de']['rates']['official'],'2%')
        self.assertEqual(f['economies']['eu']['conference']['sourceUrl'],'url')
    def test_bonds(self):
        src=(Path(__file__).resolve().parents[1]/'update_preview.py').read_text(encoding='utf8')
        fn=next(n for n in ast.parse(src).body if getattr(n,'name','')=='finalize')
        loop=next(n for n in fn.body if isinstance(n,ast.For))
        bonds={'history':[{'date':'2026-12-01','values':{'10Y':0,'2Y':None,'3M':-1}}],'tenors':[{'yield':0},{'yield':0,'observedAt':'2026-12-01'}]}
        exec(compile(ast.Module(body=[loop],type_ignores=[]),'curve','exec'),{'feed':{'economies':{'ca':{'bonds':bonds}}}})
        self.assertEqual([x['yield'] for x in bonds['tenors']],[None,0])
        self.assertEqual([x['value'] for x in bonds['spreads']],['+100.0 pb'])
