import unittest
from data_integrity import bls_observation, transform_monthly
from market_features import _option_gex

class IntegrityTests(unittest.TestCase):
    def test_bea_pce_uses_explicit_annual_rates(self):
        from unittest.mock import patch, Mock
        from update_feed import bea_pce_release
        link = '<a href="/news/2026/personal-income-and-outlays-october-2026">Current Release</a>'
        body = (
            '<p>From the preceding month, the PCE price index increased 0.3 percent.</p>'
            '<p>From the same month one year ago, the PCE price index for October increased <b>3.8 percent</b>. '
            'Excluding food and energy, the PCE price index decreased 0.2 percent from one year ago.</p>'
        )
        with patch('update_feed.get', side_effect=[Mock(text=link),Mock(text=body)]):
            values, period, source = bea_pce_release()
        self.assertEqual(values, {'PCEPI':3.8,'PCEPILFE':-0.2})
        self.assertEqual(period, '2026-10')
        self.assertTrue(source.startswith('https://www.bea.gov/news/'))

    def test_bls_missing_observations_do_not_abort_other_series(self):
        rows = [
            {'year':'2026','period':'M11','value':'-'},
            {'year':'2026','period':'M10','value':'4.3'},
            {'year':'2026','period':'M09','value':'NaN'},
        ]
        self.assertEqual(bls_observation(rows,'LNS14000000'),(4.3,'2026-10','level'))

    def test_month_gap_is_not_previous_month(self):
        self.assertIsNone(transform_monthly({'2026-01':100,'2026-03':110},'2026-03','change'))
    def test_payroll_is_change_in_thousands(self):
        rows=[{'year':'2026','period':'M02','value':'159100'},{'year':'2026','period':'M01','value':'159000'}]
        self.assertEqual(bls_observation(rows,'CES0000000001'),(100,'2026-02','change'))
    def test_wages_are_annual_growth(self):
        rows=[{'year':'2026','period':'M02','value':'39'},{'year':'2025','period':'M02','value':'37.5'}]
        self.assertAlmostEqual(bls_observation(rows,'CES0500000003')[0],4)
    def test_price_index_is_not_inflation(self):
        self.assertAlmostEqual(transform_monthly({'2026-02':103,'2025-02':100},'2026-02','yoy'),3)
    def test_cumulative_crossing_is_not_gamma_flip(self):
        result=_option_gex([{'strike':110,'gamma':.02,'openInterest':200}],[{'strike':90,'gamma':.01,'openInterest':100}],100)
        self.assertIsNone(result['gammaFlip'])
        self.assertIsNotNone(result['cumulativeStrikeCrossing'])

if __name__=='__main__': unittest.main()
