import unittest
from expected_move import expected_move, gamma_regime, evaluate_band
class TestOptions(unittest.TestCase):
    def test_rule_16(self):
        self.assertAlmostEqual(expected_move(100, .16, 1, 256)['move'],1)
    def test_session_basis(self):
        self.assertAlmostEqual(expected_move(7300,.24,1)['move'],110.36562611869435,places=5)
    def test_scale(self):
        self.assertAlmostEqual(expected_move(100,.2,4)['move'],2*expected_move(100,.2,1)['move'])
    def test_crypto(self):
        self.assertLess(expected_move(100,.6,1,365)['move'],expected_move(100,.6,1,252)['move'])
    def test_sigma(self):
        self.assertAlmostEqual(expected_move(100,.2,1,sigma=2)['normalModelCoverage'],.9544997361)
    def test_invalid(self):
        for iv in [None,0,-.2,float('nan'),float('inf'),True]:
            with self.assertRaises(ValueError): expected_move(100,iv,1)
    def test_expired(self):
        with self.assertRaises(ValueError): expected_move(100,.2,0)
    def test_regime(self):
        self.assertEqual([gamma_regime(x) for x in [-1,0,1,None,float('nan')]],['negative','neutral','positive','unavailable','unavailable'])
    def test_neutral_band(self):
        self.assertEqual(gamma_regime(-.5,1),'neutral')
    def test_containment(self):
        self.assertEqual(evaluate_band(90,110,105,89,109),{'closeInside':True,'pathInside':False})
    def test_no_path(self):
        self.assertIsNone(evaluate_band(90,110,110)['pathInside'])

    def test_expiry_profiles_do_not_mix_contract_classes(self):
        from expected_move import attach_option_ranges
        a=dict(expiration='2026-12-18',contractCode='SPXW',daysToExpiry=5,ivAtm=20,gammaNet=-20)
        b=dict(expiration='2026-12-25',contractCode='SPX',daysToExpiry=12,ivAtm=40)
        market=dict(ticker='SPX',spot=100,asOf='2026-12-13',source='test',profiles=[a,b])
        attach_option_ranges(market)
        self.assertEqual(a['netGammaRegime'],'negative')
        self.assertEqual(a['expectedRanges']['horizons'][1]['ivExpiries'],['2026-12-18'])
        self.assertEqual(a['expectedRanges']['horizons'][-1]['annualPeriods'],365)
        self.assertAlmostEqual(a['expectedRanges']['horizons'][0]['bands'][0]['move'],20/(252**.5))

    def test_straddle_same_strike_and_bid_ask(self):
        from expected_move import atm_straddle
        rows=[dict(strike=100,type='C',bid=2,ask=4),dict(strike=100,type='P',bid=1,ask=3)]
        self.assertEqual(atm_straddle(rows,100)['premium'],5)
        rows[1]['strike']=101
        self.assertIsNone(atm_straddle(rows,100))

    def test_existing_iv_reports_explicit_block_for_unverified_0dte(self):
        from expected_move import attach_option_ranges
        expiry=dict(expiration='2026-12-21',contractCode='NDXP',daysToExpiry=.2,ivAtm=21.5,
                    expirationPrecision='assumed_standard_close')
        market=dict(ticker='NDX',spot=100,asOf='2026-12-21',source='test',profiles=[expiry])
        attach_option_ranges(market)
        self.assertEqual(expiry['ivAtm'],21.5)
        self.assertIn('hora',expiry['expectedRangeReason'])
        self.assertNotIn('expectedRanges',expiry)

    def test_backtest_rejects_leakage_and_splits_close_and_path(self):
        from option_range_backtest import backtest
        row=dict(ticker='SPY',horizon='1D',knownAt='2020-01-03T14:00:00Z',start='2020-01-03T14:30:00Z',
                 end='2020-01-03T21:00:00Z',observedThrough='2020-01-03T21:00:00Z',
                 spot=100,ivDecimal=.2,periods=1,annualPeriods=252,close=100,low=96,high=104,events=['NFP'])
        result=backtest([row])[0]
        self.assertEqual(result['metrics']['closeInside']['count'],1)
        self.assertEqual(result['metrics']['pathInside']['count'],0)
        self.assertEqual(result['metrics']['breakAndCloseInside']['count'],1)
        with self.assertRaises(ValueError):
            backtest([dict(row,knownAt='2020-01-03T15:00:00Z')])
if __name__=='__main__': unittest.main()
