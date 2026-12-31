import unittest
from scripts.integrate_public_snapshot import integrate


class SnapshotIntegrationTests(unittest.TestCase):
    def test_whole_markets_keep_contract_identity_and_missing_history(self):
        local={'options':{'markets':[{'ticker':'NVDA','profiles':[{'contractCode':'NVDA'}]},
                {'ticker':'EXS1','asOf':'2026-12-24','profiles':[]}],
                'indexCandles':{'SPX':{'observedAt':'2026-12-30'}}}}
        remote={'options':{'markets':[{'ticker':'AAPL','profiles':[{'contractCode':'AAPL'}]},
                 {'ticker':'NVDA','profiles':[{'contractCode':'NVDA','ivAtm':20}]}]}}
        merged=integrate(local,remote)
        rows={m['ticker']:m for m in merged['options']['markets']}
        self.assertEqual(rows['NVDA']['profiles'],remote['options']['markets'][1]['profiles'])
        self.assertEqual(rows['AAPL']['profiles'][0]['contractCode'],'AAPL')
        self.assertTrue(rows['EXS1']['retainedChain'])
        self.assertEqual(rows['EXS1']['asOf'],'2026-12-24')
        self.assertIn('SPX',merged['options']['indexCandles'])
        self.assertNotIn('retainedChain',local['options']['markets'][1])
