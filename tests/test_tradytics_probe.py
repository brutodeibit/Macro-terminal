import unittest
from unittest.mock import Mock
from v7_tradytics_probe import Probe

class TradyticsProbe(unittest.TestCase):
    def test_not_configured_never_calls_provider(self):
        s=Mock();p=Probe(key="",session=s)
        self.assertEqual(p.fetch("options/chain","SPY")["status"],"not_configured")
        s.get.assert_not_called()
    def test_denied_does_not_expose_key(self):
        s=Mock();s.get.return_value.status_code=403
        r=Probe(key="fixture-secret",session=s).fetch("options/chain","SPY")
        self.assertEqual(r["status"],"unauthorized")
        self.assertNotIn("fixture-secret",str(r))
    def test_fixture_cached_and_not_mislabeled_live(self):
        s=Mock();s.get.return_value.status_code=200
        s.get.return_value.json.return_value={"data":[{"symbol":"SPY","price":100,"kind":"open","venue":"nasdaq"}],"next_cursor":"more"}
        p=Probe(key="fixture-only",session=s)
        a=p.fetch("darkpool/prints","SPY");b=p.fetch("darkpool/prints","SPY")
        self.assertEqual(a,b);self.assertEqual(s.get.call_count,1)
        self.assertEqual(a["latency"],"unverified");self.assertEqual(a["coverage"],"partial")
        self.assertNotIn("side",a["data"][0])
    def test_does_not_substitute_index_with_etf(self):
        with self.assertRaises(ValueError):Probe(key="").fetch("options/chain","SPX")
