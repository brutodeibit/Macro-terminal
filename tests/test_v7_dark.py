import unittest
from datetime import datetime, timezone
from v7_dark import four_hour, candles_from_series

class DarkTests(unittest.TestCase):
    def test_four_hour_never_crosses_session(self):
        rows=[]
        for day in (5,6):
            start=datetime(2026,11,day,14,30,tzinfo=timezone.utc).timestamp()
            rows.extend({'ts':start+i*3600,'open':100+i,'high':102+i,'low':99+i,'close':101+i} for i in range(7))
        result=four_hour(rows,'America/New_York')
        self.assertEqual([r['observations'] for r in result],[4,3,4,3])
        self.assertEqual((result[0]['open'],result[0]['high'],result[0]['low'],result[0]['close']),(100,105,99,104))
    def test_invalid_candles_not_fabricated(self):
        series={'timestamp':[1,2], 'indicators':{'quote':[{'open':[100,None],'high':[102,102],'low':[99,99],'close':[101,101]}]}}
        self.assertEqual(len(candles_from_series(series)),1)

    def test_index_chart_rejects_etf_and_preserves_candles(self):
        from v7_dark import option_candles
        feed={'options':{'markets':[{'ticker':'NDX'}]}}
        q={'open':[20]*5,'close':[21]*5,'low':[19]*5,'high':[22]*5}
        def chart(symbol):
            return {'meta':{'symbol':symbol,'instrumentType':'INDEX'},'indicators':{'quote':[q]},'timestamp':[1,2,3,4,5]}
        option_candles(feed,chart)
        old=feed['options']['indexCandles']['NDX']
        self.assertEqual(old['symbol'],'^NDX')
        old['fetchedAt']='2025-01-01'
        option_candles(feed,lambda _:chart('QQQ'))
        saved=feed['options']['indexCandles']['NDX']
        self.assertIn('lastError',saved)
        self.assertEqual(old['candles'],saved['candles'])
        self.assertEqual(old['observedAt'],saved['observedAt'])

    def test_index_chart_force_retries_and_preserves_last_good(self):
        from v7_dark import option_candles
        feed={'options':{'markets':[{'ticker':'SPX'}]}}
        q={'open':[20]*5,'close':[21]*5,'low':[19]*5,'high':[22]*5}
        option_candles(feed,lambda symbol:{'meta':{'symbol':symbol,'instrumentType':'INDEX'},
            'indicators':{'quote':[q]},'timestamp':[1,2,3,4,5]})
        old=feed['options']['indexCandles']['SPX']['candles']
        option_candles(feed,lambda _:None,force=True)
        self.assertEqual(feed['options']['indexCandles']['SPX']['candles'],old)
        self.assertEqual(feed['options']['indexCandles']['SPX']['lastError'],'Sin respuesta OHLC del proveedor')


    def test_djx_uses_scaled_index_and_daily_cache(self):
        from v7_dark import option_candles
        feed={"options":{"markets":[{"ticker":"DJX"}]}}
        q={k:[42000]*5 for k in ("open","high","low","close")}
        def chart(symbol):
            self.assertEqual(symbol,"^DJI")
            return {"meta":{"symbol":symbol,"instrumentType":"INDEX"},"timestamp":[1,2,3,4,5],"indicators":{"quote":[q]}}
        option_candles(feed,chart)
        option_candles(feed,lambda _:self.fail("duplicate request"))
        self.assertEqual(feed["options"]["indexCandles"]["DJX"]["candles"][0]["close"],420)
