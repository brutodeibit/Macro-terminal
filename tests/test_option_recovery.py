import copy
import unittest
from datetime import datetime, timedelta, timezone
from unittest.mock import Mock, patch

import market_features as mf
from v7_option_retention import retain_chains


class OptionRecovery(unittest.TestCase):
    def test_flip_checks_missing_oi_near_spot_even_when_total_passes(self):
        from v7_quant import gamma_flip
        rows=[
            {'strike':90,'type':'P','openInterest':90,'iv':.15},
            {'strike':110,'type':'C','openInterest':90,'iv':.15},
            {'strike':100,'type':'C','openInterest':20,'iv':None},
        ]
        result=gamma_flip(rows,100,.07)
        self.assertEqual(result['gammaFlipCoveragePct'],90)
        self.assertEqual(result['gammaSample']['nearSpotOiCoveragePct'],0)
        self.assertIsNone(result['gammaFlip'])
        self.assertGreater(gamma_flip(rows,100,.07,experimental_minimum=.90)['gammaFlip'],0)

    def test_gamma_flip_reports_multiple_roots(self):
        from v7_quant import gamma_flip
        rows=[{'strike':k,'type':side,'openInterest':100,'iv':.12}
              for k,side in [(85,'P'),(95,'C'),(105,'P'),(115,'C')]]
        result=gamma_flip(rows,100,.035)
        self.assertEqual(len(result['gammaFlipRoots']),3)
        self.assertEqual(len(result['gammaFlipSensitivity']),4)

    def test_midpoint_iv_fit_and_reject_no_quote_or_no_time_value(self):
        value=mf._bs_price(100,100,.1,.25,.04,'C')
        self.assertAlmostEqual(mf._midpoint_model_iv(value-.01,value+.01,100,100,.1,'C'),.25,places=6)
        self.assertIsNone(mf._midpoint_model_iv(0,2,100,100,.1,'C'))
        self.assertIsNone(mf._midpoint_model_iv(200,201,100,100,.1,'C'))

    def test_gamma_coverage_weighted_by_positive_oi(self):
        expiry=datetime.now(timezone.utc)+timedelta(days=30)
        rows=[{'strike':100,'type':'C','openInterest':100,'gamma':.02,'iv':.2},
              {'strike':100,'type':'P','openInterest':100,'gamma':.02,'iv':.2}]
        rows.extend({'strike':k,'type':'C','openInterest':0,'gamma':None,'iv':None} for k in range(110,120))
        with patch.dict('os.environ',{'MACRO_V7':'1'}):
            p=mf._option_summary(rows,100,expiry)
        self.assertEqual(p['gammaOiCoveragePct'],100)
        self.assertEqual(p['gammaNet'],0)
        self.assertTrue(all(x['gex'] is not None for x in p['strikeMap']))

    def test_reference_does_not_erase_chain_or_change_valuation_spot(self):
        old = {'ticker':'SPY','spot':100,'asOf':'2026-11-17',
               'profiles':[{'expiration':'2026-12-18','strikeMap':[{'strike':100,'callOi':12}]}]}
        before = copy.deepcopy(old)
        ref = {'ticker':'SPY','referenceOnly':True,'spot':110,'asOf':'2026-11-23'}
        result = retain_chains([ref], [old])[0]
        self.assertEqual(result['spot'],100)
        self.assertEqual(result['asOf'],'2026-11-17')
        self.assertEqual(result['latestReference']['spot'],110)
        self.assertTrue(result['retainedChain'])
        self.assertFalse(result['referenceOnly'])
        self.assertEqual(old,before)

    def test_new_chain_replaces_retained_and_aggregate_does_not(self):
        old={'ticker':'SPX','retainedChain':True,'profiles':[{'strikeMap':[{'strike':100}]}]}
        new={'ticker':'SPX','profiles':[{'strikeMap':[{'strike':101}]}]}
        self.assertEqual(retain_chains([new],[old]),[new])
        aggregate={'ticker':'SPX','profiles':[{'gammaFlip':103}]}
        self.assertTrue(retain_chains([aggregate],[old])[0]['retainedChain'])

    def test_missing_symbol_is_retained_but_empty_reference_is_not_chain(self):
        old={'ticker':'GLD','profiles':[{'strikeMap':[{'strike':100}]}]}
        self.assertEqual(retain_chains([], [old])[0]['ticker'],'GLD')
        ref={'ticker':'GLD','profiles':[]}
        self.assertEqual(retain_chains([ref], [ref]),[ref])

    def test_displaced_model_saved_without_overwriting_new_quote(self):
        prior={'ticker':'SPY','asOf':'2026-11-20','spot':100,'profiles':[{'expiration':'2026-12-18','contractCode':'SPY','gammaNet':1000,'strikeMap':[{'strike':100}]}]}
        new={'ticker':'SPY','asOf':'2026-12-01','spot':110,'profiles':[{'expiration':'2026-12-18','contractCode':'SPY','gammaNet':None,'strikeMap':[{'strike':100}]}]}
        result=retain_chains([new],[prior])[0]
        self.assertIsNone(result['profiles'][0]['gammaNet'])
        self.assertEqual(result['lastValidProfiles'][0]['gammaNet'],1000)
        self.assertEqual(result['lastValidProfiles'][0]['spot'],100)

    def test_partial_refresh_archives_full_profiles_through_second_cycle(self):
        first = dict(expiration='2027-01-15', contractCode='NDXP', gammaNet=0,
                     observedAt='2026-12-22', strikeMap=[{'strike':100}])
        removed = dict(first, contractCode='NDX', topGexStrikes=[{'strike':110}])
        prior = dict(ticker='NDX', source='Yahoo', spot=100, profiles=[first, removed])
        current = dict(prior, profiles=[dict(first, gammaNet=None, observedAt='2026-12-23')])
        updated = retain_chains([current], [prior])[0]
        second = retain_chains([current], [updated])[0]
        self.assertEqual(second['profiles'], current['profiles'])
        self.assertEqual(len(second['lastValidProfiles']), 2)
        archived = {p['contractCode']:p for p in second['lastValidProfiles']}
        self.assertEqual(archived['NDXP']['gammaNet'], 0)
        self.assertEqual(archived['NDX']['topGexStrikes'], [{'strike':110}])
        self.assertTrue(all(p['historicalOnly'] for p in archived.values()))
        archived['NDXP']['strikeMap'][0]['strike'] = 1
        self.assertEqual(first['strikeMap'][0]['strike'], 100)

    def test_distinct_sources_for_same_contract_and_observation_are_archived(self):
        row = dict(expiration='2027-01-15', contractCode='NDXP', observedAt='2026-12-22',
                   strikeMap=[{'strike':100}])
        prior = dict(ticker='NDX', profiles=[dict(row, source='A'), dict(row, source='B')])
        fresh = dict(ticker='NDX', profiles=[dict(row, source='C')])
        result = retain_chains([fresh], [prior])[0]
        self.assertEqual(result['profiles'], fresh['profiles'])
        self.assertEqual({p['source'] for p in result['lastValidProfiles']}, {'A', 'B'})

    def test_same_quote_degraded_chain_retains_complete_dated_profile(self):
        fixed=dict(ticker='NDX',spot=100,source='Yahoo Finance public option chain',
                   quoteObservedAt='2026-12-18T21:00:00+00:00')
        profile=dict(contractCode='NDXP',expiration='2027-01-15',ivAtm=25,gammaNet=200,
                     strikeMap=[{'strike':100}])
        old=dict(fixed,asOf='2026-12-19T15:00:00+00:00',profiles=[profile])
        new=dict(fixed,asOf='2026-12-21T07:00:00+00:00',
                 profiles=[dict(profile,ivAtm=None,gammaNet=None)])
        saved=retain_chains([new],[old])[0]['profiles'][0]
        self.assertEqual(saved['gammaNet'],200)
        self.assertEqual(saved['asOf'],old['asOf'])
        self.assertTrue(saved['retainedProfile'])

    def test_refresh_preserves_recovery_archive_without_nesting(self):
        archived={'asOf':'2026-11-19','profiles':[{'gammaFlip':100}]}
        old={'ticker':'SPY','recoveryArchive':archived,'profiles':[{'strikeMap':[{'strike':100}]}]}
        new={'ticker':'SPY','profiles':[{'strikeMap':[{'strike':101}]}]}
        result=retain_chains([new],[old])[0]
        self.assertEqual(result['recoveryArchive'],archived)
        self.assertNotIn('recoveryArchive',new)

    def test_missing_gamma_never_discards_observed_oi(self):
        expiry=datetime.now(timezone.utc)+timedelta(days=30)
        rows=[{'strike':100,'type':'C','openInterest':123,'gamma':None},
              {'strike':100,'type':'P','openInterest':45,'gamma':None}]
        result=mf._option_summary(rows,100,expiry)
        self.assertEqual(result['strikeMap'][0]['callOi'],123)
        self.assertEqual(result['strikeMap'][0]['putOi'],45)
        self.assertIsNone(result['strikeMap'][0]['gex'])
        self.assertIsNone(result['gammaNet'])
        self.assertEqual(result['strikeMapOiCoveragePct'],100)

    def test_zero_call_oi_is_not_a_call_wall(self):
        rows=[{'strike':90,'type':'C','openInterest':0,'gamma':None},
              {'strike':110,'type':'P','openInterest':5,'gamma':None}]
        p=mf._option_summary(rows,100,datetime.now(timezone.utc)+timedelta(days=20))
        self.assertIsNone(p['callWallOi'])
        self.assertEqual(p['putWallOi'],110)

    def test_chart_keeps_oi_concentrations_outside_nearest_strikes(self):
        rows=[{'strike':k,'type':'C','openInterest':10000 if k==10 else 1,'gamma':None} for k in range(10,150)]
        result=mf._option_summary(rows,100,datetime.now(timezone.utc)+timedelta(days=30))
        self.assertEqual(len(result['strikeMap']),60)
        self.assertIn(10,[r['strike'] for r in result['strikeMap']])
        self.assertEqual(result['strikeMapTotalStrikes'],140)

    def test_yahoo_initializes_cookie_and_does_not_leak_crumb(self):
        session=Mock()
        session.get.side_effect=[Mock(status_code=404),Mock(text='test-crumb'),
                                 Mock(status_code=200,json=lambda:{'optionChain':{'result':[{'expirationDates':[1]}]}})]
        with patch.object(mf,'_YAHOO_OPTIONS_SESSION',None),patch.object(mf,'_YAHOO_OPTIONS_CRUMB',None),patch.object(mf.requests,'Session',return_value=session):
            self.assertEqual(mf._yahoo_option_chain('SPY'),{'expirationDates':[1]})
        self.assertEqual(session.get.call_args_list[0].args[0],'https://fc.yahoo.com')

    def test_nested_yahoo_expiry_rows_are_parsed(self):
        day=(datetime.now(timezone.utc)+timedelta(days=10)).replace(hour=0,minute=0,second=0,microsecond=0)
        expiry=int(day.timestamp())
        calls=[{'strike':k,'openInterest':10,'volume':2,'impliedVolatility':.2,'bid':1,'ask':2} for k in (90,100,110)]
        def symbols(rows,side):
            return [dict(row,contractSymbol=f"SPY{day:%y%m%d}{side}{row['strike']*1000:08d}") for row in rows]
        payload={'quote':{'regularMarketPrice':100},'expirationDates':[expiry],
                 'options':[{'expirationDate':expiry,'calls':symbols(calls,'C')+symbols(calls[:1],'C')+
                             [dict(symbols(calls[:1],'C')[0],contractSymbol=f"QQQ{day:%y%m%d}C00090000")],
                             'puts':symbols(calls,'P')}]}
        with patch.object(mf,'_yahoo_option_chain',return_value=payload):
            result=mf.opt('SPY')
        self.assertIsNotNone(result)
        self.assertEqual(result['profiles'][0]['totalOpenInterest'],60)
        self.assertEqual(result['profiles'][0]['chainQuality']['rejectedContractsAcrossClasses'],2)
        self.assertEqual(result['profiles'][0]['oiCoveragePct'],100)
        self.assertIsNone(result['oiObservedAt'])
        self.assertTrue(result['asOf'])

    def test_zero_day_oi_survives_but_unverified_intraday_gamma_does_not(self):
        from zoneinfo import ZoneInfo
        day=datetime.now(ZoneInfo('America/New_York')).date()
        expiry=int(datetime.fromisoformat(day.isoformat()).replace(tzinfo=timezone.utc).timestamp())
        def rows(side):
            return [{'strike':100,'openInterest':10,'impliedVolatility':.2,
                     'contractSymbol':f'SPY{day:%y%m%d}{side}00100000'}]
        payload={'quote':{'regularMarketPrice':100},'expirationDates':[expiry],
                 'options':[{'expirationDate':expiry,'calls':rows('C'),'puts':rows('P')}]}
        with patch.object(mf,'_yahoo_option_chain',return_value=payload):
            result=mf.opt('SPY')
        p=result['profiles'][0]
        self.assertEqual(p['totalOpenInterest'],20)
        self.assertEqual(p['callWallOi'],100)
        self.assertEqual(p['putWallOi'],100)
        self.assertEqual(p['maxPain'],100)
        self.assertIsNone(p['gammaFlip'])
        self.assertIsNone(p['gammaNet'])
        self.assertTrue(all(x['gex'] is None for x in p['strikeMap']))

    def test_am_index_keeps_oi_walls_and_payout_without_gamma(self):
        day=(datetime.now(timezone.utc)+timedelta(days=20)).replace(hour=0,minute=0,second=0,microsecond=0)
        expiry=int(day.timestamp())
        calls=[{'strike':k,'openInterest':oi,'volume':3,'impliedVolatility':.2,
                'bid':2,'ask':2.1,'contractSymbol':f'SPX{day:%y%m%d}C{int(k*1000):08d}'}
               for k,oi in ((90,10),(100,50),(110,100))]
        puts=[{**x,'openInterest':oi,'contractSymbol':x['contractSymbol'].replace('C','P')}
              for x,oi in zip(calls,(100,50,10))]
        payload={'quote':{'regularMarketPrice':100},'expirationDates':[expiry],
                 'options':[{'expirationDate':expiry,'calls':calls,'puts':puts}]}
        with patch.object(mf,'_yahoo_option_chain',return_value=payload):
            p=mf.opt('SPX')['profiles'][0]
        self.assertEqual(p['callWallOi'],110)
        self.assertEqual(p['putWallOi'],90)
        self.assertEqual(p['maxPain'],100)
        self.assertIsNone(p['gammaNet'])
        self.assertIsNone(p['callWall'])
        self.assertIsNone(p['gammaFlipDistance'])

    def test_yahoo_future_expiry_restores_labeled_sample_levels(self):
        day=(datetime.now(timezone.utc)+timedelta(days=20)).replace(hour=0,minute=0,second=0,microsecond=0)
        expiry=int(day.timestamp())
        calls=[{'strike':k,'openInterest':100,'volume':3,'impliedVolatility':.2,
                'bid':2,'ask':2.1,'contractSymbol':f'SPY{day:%y%m%d}C{int(k*1000):08d}'}
               for k in (90,95,100,105,110)]
        puts=[{**x,'contractSymbol':x['contractSymbol'].replace('C','P')} for x in calls]
        payload={'quote':{'regularMarketPrice':100},'expirationDates':[expiry],
                 'options':[{'expirationDate':expiry,'calls':calls,'puts':puts}]}
        with patch.dict('os.environ',{'MACRO_V7':'1'}),patch.object(mf,'_yahoo_option_chain',return_value=payload):
            result=mf.opt('SPY')
        p=result['profiles'][0]
        self.assertEqual(p['maxPain'],100)
        self.assertIsNotNone(p['gammaNet'])
        self.assertTrue(any(x['gex'] is not None for x in p['strikeMap']))
        self.assertIn('MUESTRA YAHOO',p['modelScope'])
        self.assertEqual(p['gammaFlipCoveragePct'],100)

    def test_monthly_not_excluded_by_four_weekly_buckets(self):
        start=datetime.now(timezone.utc).replace(hour=0,minute=0,second=0,microsecond=0)
        dates=[start+timedelta(days=n) for n in (0,1,8,32)]
        monthly=next(start+timedelta(days=n) for n in range(1,45)
                     if (start+timedelta(days=n)).weekday()==4 and 15<=(start+timedelta(days=n)).day<=21)
        expiries=sorted({int(d.timestamp()) for d in dates+[monthly]})
        def chain(sym,expiry=None):
            day=datetime.fromtimestamp(expiry,tz=timezone.utc) if expiry is not None else start
            def rows(side):
                return [{'strike':100,'openInterest':0,'impliedVolatility':.2,
                         'contractSymbol':f'SPY{day:%y%m%d}{side}00100000'}]
            return {'quote':{'regularMarketPrice':100},'expirationDates':expiries,
                    'options':[{'expirationDate':expiry,'calls':rows('C'),'puts':rows('P')}]}
        with patch.object(mf,'_yahoo_option_chain',side_effect=chain):
            result=mf.opt('SPY')
        self.assertIn(monthly.date().isoformat(),[p['expiration'] for p in result['profiles']])
        monthly_profile=next(p for p in result['profiles'] if p['expiration']==monthly.date().isoformat())
        monthly_days=(monthly.date()-start.date()).days
        if 7 < monthly_days <= 30:
            self.assertEqual(monthly_profile['bucket'],'7-30D')
        elif 30 < monthly_days <= 90:
            self.assertEqual(monthly_profile['bucket'],'30-90D')
        self.assertTrue(all(p['gammaNet'] is None for p in result['profiles']))

    def test_yahoo_am_pm_classes_remain_separate_at_same_expiry(self):
        day=(datetime.now(timezone.utc)+timedelta(days=20)).replace(hour=0,minute=0,second=0,microsecond=0)
        expiry=int(day.timestamp())
        calls=[{'strike':100,'openInterest':oi,'impliedVolatility':.2,'bid':2,'ask':2.1,
                'contractSymbol':f'{root}{day:%y%m%d}C00100000'} for root,oi in [('SPX',10),('SPXW',30)]]
        puts=[{**x,'contractSymbol':x['contractSymbol'].replace('C','P')} for x in calls]
        payload={'quote':{'regularMarketPrice':100},'expirationDates':[expiry],
                 'options':[{'expirationDate':expiry,'calls':calls,'puts':puts}]}
        with patch.object(mf,'_yahoo_option_chain',return_value=payload):
            profiles=mf.opt('SPX')['profiles']
        self.assertEqual(len(profiles),2)
        self.assertEqual({p['contractCode']:p['totalOpenInterest'] for p in profiles},{'SPX':20,'SPXW':60})
        self.assertTrue(all(p['maxPain']==100 for p in profiles))
        self.assertTrue(all(p['putCallOi']==1 for p in profiles))

    def test_actual_collector_keeps_chain_when_only_reference_arrives(self):
        from contextlib import ExitStack
        old={'ticker':'SPY','spot':100,'asOf':'2026-11-17',
             'profiles':[{'expiration':'2026-12-18','strikeMap':[{'strike':100,'callOi':12}]}]}
        feed={'options':{'markets':[old],'history':{'SPY':[]}}}
        with ExitStack() as stack:
            stack.enter_context(patch.object(mf,'OPTION_CATALOG',[{'code':'SPY','yahoo':'SPY','label':'SPY','family':'S&P 500','kind':'etf'}]))
            for fn in ('_massive_option_chain','opt','_barchart_option_overview','_crypto_spot_etf_flows','_deribit_options'):
                stack.enter_context(patch.object(mf,fn,return_value=None))
            stack.enter_context(patch.object(mf,'_option_reference_entry',return_value={'ticker':'SPY','referenceOnly':True,'spot':110}))
            mf.update_options(feed)
        self.assertEqual(feed['options']['markets'][0]['profiles'],old['profiles'])
        self.assertEqual(feed['options']['history']['SPY'],[])
        self.assertEqual(feed['options']['providerStatus']['retainedMarkets'],1)


if __name__=='__main__':
    unittest.main()


class NasdaqGammaTests(unittest.TestCase):
    def test_am_only_verified_standard_monthly_outside_final_week(self):
        day=datetime(2027,1,15).date()
        allowed=mf._ndx_monthly_open
        self.assertTrue(allowed("NDX","NDX",day,day-timedelta(days=8)))
        self.assertFalse(allowed("NDX","NDX",day,day-timedelta(days=7)))
        self.assertFalse(allowed("NDX","NDXP",day,day-timedelta(days=8)))
        self.assertFalse(allowed("NDX","NDX",day+timedelta(days=1),day-timedelta(days=8)))

    def test_same_strike_no_fake_observed_iv(self):
        call=dict(type="C",strike=100,iv=.25,ivProviderAvailable=True)
        put=dict(type="P",strike=100,iv=None,oiDataAvailable=True,openInterest=5)
        other=dict(put,strike=105)
        self.assertEqual(mf._paired_index_gamma([call,put,other],100,.1),1)
        self.assertAlmostEqual(put["gamma"],mf._bs_greeks(100,100,.1,.25,.04,"C")[1])
        self.assertIsNone(put["iv"])
        self.assertNotIn("modelIv",other)
