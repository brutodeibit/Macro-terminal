import math
import unittest
from datetime import date

from v7_eurex_model import black_price
from v7_futures_options import model_futures, normalize_snapshot
from v7_option_sources import needs_fallback, select_chains, spx_aggregate
from v7_tradytics_chain import normalize_chain
from expected_move import attach_option_ranges

DAY = date(2026, 12, 11)


def profile(day, **values):
    return {"expiration": day, "contractCode": "SPY", "oiCoveragePct": 100,
            "gammaNet": 42, "gammaFlip": 700, "callWallOi": 702, "putWallOi": 697, "maxPain": 700,
            "ivAtm": 14, "totalOpenInterest": 100, "totalVolume": 20,
            "strikeMap": [{"strike": 700}], **values}


def chain(source, profiles):
    return {"ticker": "SPY", "source": source, "asOf": DAY.isoformat(), "spot": 700, "profiles": profiles}


class OptionsSourceTests(unittest.TestCase):
    def test_partial_chain_leaves_metric_available_from_another_snapshot(self):
        dates = ["2026-12-17", "2026-12-31", "2027-01-21"]
        massive = chain("Massive", [profile(d, gammaNet=None, gammaFlip=None) for d in dates])
        yahoo = chain("Yahoo", [profile(d, ivAtm=None, maxPain=None) for d in dates])
        self.assertTrue(needs_fallback(massive, DAY))
        combined = select_chains([massive, yahoo], None, DAY)
        self.assertEqual(combined["source"], "Massive")
        self.assertIsNone(combined["profiles"][0]["gammaNet"])
        self.assertEqual(combined["alternativeChains"][0]["profiles"][0]["gammaNet"], 42)
        self.assertIsNone(combined["alternativeChains"][0]["profiles"][0]["ivAtm"])
        self.assertFalse(needs_fallback(chain("Massive",[profile(d) for d in dates]), DAY))

    def test_stale_complete_chain_does_not_override_fresh_partial_chain(self):
        dates = ["2026-12-17", "2026-12-31", "2027-01-21"]
        stale = chain("Massive", [profile(d) for d in dates])
        stale["asOf"] = "2026-12-01"
        fresh = chain("Yahoo", [profile(d, gammaNet=None) for d in dates])
        selected = select_chains([stale, fresh], None, DAY)
        self.assertEqual(selected["source"], "Yahoo")
        self.assertEqual(selected["alternativeChains"][0]["source"], "Massive")
        self.assertIsNone(selected["profiles"][0]["gammaNet"])

    def test_future_dated_snapshot_cannot_be_primary(self):
        dates = ["2026-12-17", "2026-12-31", "2027-01-21"]
        future = chain("Massive", [profile(d) for d in dates])
        future["asOf"] = "2026-12-15"
        fresh = chain("Yahoo", [profile(d, gammaNet=None) for d in dates])
        self.assertEqual(select_chains([future, fresh], None, DAY)["source"], "Yahoo")

    def test_last_valid_alternative_keeps_date(self):
        live=chain("Yahoo",[profile("2026-12-17",gammaNet=None)])
        old=chain("Massive",[profile("2026-12-17")])
        old["asOf"]="2026-12-10"
        result=select_chains([live],old,DAY)["alternativeChains"][0]
        self.assertTrue(result["retainedChain"])
        self.assertEqual(result["asOf"],"2026-12-10")

    def test_aggregate_cannot_create_a_fictitious_expiration(self):
        modeled=spx_aggregate({"data":{"asOfDate":"2026-12-10","netGex":0,"gexFlipPrice":0}})
        self.assertEqual(modeled["netGex"],0)
        self.assertNotIn("gexFlipPrice",modeled)
        self.assertNotIn("expiration",modeled)
        self.assertIsNone(spx_aggregate({"data":{"netGex":10}}))

    def test_futures_inversion_and_crossing_preserve_units(self):
        years,discount=30/365,math.exp(-.04*30/365)
        rows=[{"strike":k,"type":side,"openInterest":100,
               "settlementPrice":black_price(7000,k,.25*math.sqrt(years),discount,side)}
              for k,side in [(6950,"P"),(6990,"P"),(7010,"C"),(7100,"C")]]
        priced,result=model_futures(rows,7000,years,discount,50)
        self.assertEqual(result["gammaFlipModel"]["priceBasis"],"matched futures/forward")
        self.assertAlmostEqual(result["ivAtm"],25)
        self.assertAlmostEqual(priced[0]["iv"],.25)
        self.assertIsNotNone(result["gammaFlip"])
        _,micro=model_futures(rows,7000,years,discount,5)
        self.assertAlmostEqual(result["gammaNet"],10*micro["gammaNet"])
        self.assertAlmostEqual(result["gammaFlip"],micro["gammaFlip"])
        _,partial=model_futures(rows,7000,years,discount,50,complete=False)
        self.assertIsNone(partial["gammaNet"])
        self.assertAlmostEqual(partial["ivAtm"],25)

    def test_american_import_keeps_observed_metrics_without_black76(self):
        item=dict(futureRoot="ES",underlyingContract="ESH27",contractCode="ES",exchange="CME",
                  multiplier=50,currency="USD",source="Test",sourceUrl="https://example.com/",
                  observedAt="2026-12-11T21:00:00Z",expirationAt="2027-01-21T21:00:00Z",
                  exerciseStyle="American",futurePrice=7000,complete=True,
                  rows=[dict(strike=7000,type=s,openInterest=12,volume=3,bid=14,ask=16,iv=.19)
                        for s in ("C","P")])
        _,contract,_,p=normalize_snapshot(item)
        self.assertEqual(contract,"ESH27")
        self.assertEqual(p["maxPain"],7000)
        self.assertEqual(p["totalOpenInterest"],24)
        self.assertEqual(p["atmStraddle"]["premium"],30)
        self.assertNotIn("gammaNet",p)
        market=chain("Proveedor autorizado",[p]); market["ticker"]="CME:ESH27"
        attach_option_ranges(market)
        self.assertIn("expectedRanges",p)
        item["multiplier"]=5
        with self.assertRaises(ValueError):
            normalize_snapshot(item)

    def test_tradytics_pagination_retains_iv_but_not_aggregate_for_tail(self):
        rows=[dict(contract="SPY"+occ+side+"00700000",type="call" if side=="C" else "put",
                   strike=700,expiry=expiry,bid=3,ask=4,underlying_price=700,iv=.19,gamma=.003,
                   open_interest=500,volume=24,updated_at="2026-12-11T20:59:30Z")
              for occ,expiry in [("261218","2026-12-18"),("261231","2026-12-31")] for side in ("C","P")]
        date_value,data=normalize_chain({"data":rows,"meta":{"next_cursor":"opaque"}},"SPY",DAY.isoformat())
        p,q=data["market"]["profiles"]
        self.assertEqual(date_value,DAY.isoformat())
        self.assertEqual(p["gammaNet"],0)
        self.assertIsNone(q["gammaNet"])
        self.assertEqual(q["ivAtm"],19)
        self.assertTrue(q["chainQuality"]["partialPage"])
        self.assertEqual(q["atmStraddle"]["premium"],7)
        self.assertIsNone(normalize_chain({"data":rows},"QQQ",DAY.isoformat()))

    def test_current_contracts_endpoint_preserves_data_without_a_spot(self):
        from v7_tradytics_chain import normalize_contracts
        rows=[dict(contract='SPY261218'+side+'00700000',symbol='SPY',type=kind,
                   strike=700,expiry='2026-12-18',open_interest=120,iv=.2,gamma=.003)
              for side,kind in [('C','call'),('P','put')]]
        payload={'meta':{'date':'2026-12-11','symbol':'SPY','as_of':'2026-12-11T21:20:01Z'},'data':rows}
        _,result=normalize_contracts(payload,'SPY','2026-12-11')
        p=result['market']['profiles'][0]
        self.assertEqual(p['totalOpenInterest'],240)
        self.assertEqual(p['maxPain'],700)
        self.assertIsNone(p['gammaNet'])
        self.assertIsNone(p['ivAtm'])
        self.assertIsNone(result['market']['spot'])
        self.assertEqual(len(p['contractAnalytics']),2)
        payload['next_cursor']='more'
        self.assertIsNone(normalize_contracts(payload,'SPY','2026-12-11')[1]['market']['profiles'][0]['maxPain'])

    def test_reference_model_requires_the_same_session_and_labels_its_inputs(self):
        from v7_tradytics_chain import normalize_contracts, attach_reference_model
        rows=[dict(contract='SPY261218'+side+str(k*1000).zfill(8),symbol='SPY',type=kind,
                   strike=k,expiry='2026-12-18',open_interest=120,iv=.2,gamma=.003)
              for side,kind in [('C','call'),('P','put')] for k in (695,700,705)]
        payload={'meta':{'date':'2026-12-11','symbol':'SPY','as_of':'2026-12-11T21:20:01Z'},'data':rows}
        market=normalize_contracts(payload,'SPY','2026-12-11')[1]['market']
        ref={'spot':700,'source':'Test close','quoteObservedAt':'2026-12-10T21:00:00Z'}
        self.assertIsNone(attach_reference_model(market,ref)['profiles'][0].get('gammaNet'))
        ref['quoteObservedAt']='2026-12-11T21:00:00Z'
        result=attach_reference_model(market,ref)['profiles'][0]
        self.assertIsNotNone(result['gammaNet'])
        self.assertEqual(result['referencePriceSource'],'Test close')
        self.assertEqual(result['totalOpenInterest'],720)
        self.assertIsNone(result.get('totalVolume'))
        self.assertIn('expectedRanges',result)
        self.assertIsNone(market['profiles'][0]['gammaNet'])

    def test_reference_model_keeps_opening_and_closing_spx_series_separate(self):
        from v7_tradytics_chain import normalize_contracts, attach_reference_model
        rows=[dict(contract=root+'261218'+side+str(k*1000).zfill(8),symbol='SPX',type=kind,
                   strike=k,expiry='2026-12-18',open_interest=120 if side=='C' else 90,iv=.2,gamma=.003)
              for root in ('SPX','SPXW') for side,kind in [('C','call'),('P','put')]
              for k in (6895,6900,6905)]
        payload={'meta':{'date':'2026-12-11','symbol':'SPX','as_of':'2026-12-11T21:20:01Z'},'data':rows}
        market=normalize_contracts(payload,'SPX','2026-12-11')[1]['market']
        ref={'spot':6900,'source':'Test close','quoteObservedAt':'2026-12-11T21:00:00Z'}
        am, pm = attach_reference_model(market,ref)['profiles']
        self.assertEqual((am['contractCode'],pm['contractCode']),('SPX','SPXW'))
        self.assertEqual(am['expirationAt'],'2026-12-18T14:30:00+00:00')
        self.assertEqual(pm['expirationAt'],'2026-12-18T21:00:00+00:00')
        self.assertIn('Clase AM',am['modelScope'])
        self.assertIsNotNone(am['gammaNet'])
        self.assertNotEqual(am['gammaNet'],pm['gammaNet'])

    def test_partial_gex_and_atm_have_independent_coverage(self):
        from datetime import datetime, timezone
        from market_features import _option_summary, _option_observed_fields
        expiry=datetime(2026,12,18,21,tzinfo=timezone.utc)
        now=datetime(2026,12,11,21,tzinfo=timezone.utc)
        rows=[dict(strike=97,type='C',iv=.25,gamma=.01,openInterest=5,volume=100,
                   oiDataAvailable=True,volumeDataAvailable=True),
              dict(strike=103,type='C',iv=.23,gamma=.01,openInterest=5,volume=0,
                   oiDataAvailable=True,volumeDataAvailable=False),
              dict(strike=100,type='P',iv=None,gamma=None,openInterest=90,volume=0,
                   oiDataAvailable=True,volumeDataAvailable=False)]
        profile=_option_summary(rows,100,expiry,valuation_time=now,reprice=True)
        profile['chainQuality']={}
        _option_observed_fields(profile,rows)
        self.assertIsNone(profile['gammaNet'])
        self.assertIsNone(profile['gammaFlip'])
        self.assertEqual(profile['partialGamma']['gammaOiCoveragePct'],10)
        self.assertEqual(profile['ivAtmMethod'],'estimated_strike_interpolation')
        self.assertIsNotNone(profile['expectedMove'])
        self.assertEqual(profile['callVolume'],100)
        self.assertIsNone(profile['putCallVolume'])
        self.assertIsNone(profile['totalVolume'])
        self.assertEqual(profile['putCallOi'],9)


if __name__=="__main__":
    unittest.main()
