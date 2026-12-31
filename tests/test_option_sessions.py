import tempfile
import unittest
from contextlib import closing
from datetime import datetime
from pathlib import Path
from unittest.mock import Mock
from zoneinfo import ZoneInfo
import v7_tradytics_private as connector
from v7_option_sessions import capture_window

class OptionSessionTests(unittest.TestCase):
    def test_timezone_holidays_and_early_close(self):
        def at(day,time):return datetime.fromisoformat(day+'T'+time).replace(tzinfo=ZoneInfo('America/New_York'))
        self.assertIsNone(capture_window(at('2026-12-13','10:00')))
        self.assertIsNone(capture_window(at('2026-12-25','10:00')))
        self.assertIsNone(capture_window(at('2026-12-24','13:30')))
        self.assertIsNone(capture_window(at('2027-03-26','10:00')))
        self.assertEqual(capture_window(at('2026-12-14','09:35')),('2026-12-14','open'))
        self.assertEqual(capture_window(at('2026-12-14','12:00'))[1],'midday')
        self.assertEqual(capture_window(at('2026-12-14','15:00'))[1],'late')
        self.assertIsNone(capture_window(at('2026-12-14','16:01')))
        madrid=datetime.fromisoformat('2027-03-15T14:40').replace(tzinfo=ZoneInfo('Europe/Madrid'))
        self.assertEqual(capture_window(madrid),('2027-03-15','open'))

    def test_nightly_map_selects_the_completed_session_in_madrid(self):
        from v7_option_sessions import completed_session, daily_map_day, seconds_to_next_map_check

        def at(value):
            return datetime.fromisoformat(value).replace(tzinfo=ZoneInfo('Europe/Madrid'))

        self.assertEqual(completed_session(at('2026-12-14T00:01')), '2026-12-11')
        self.assertEqual(completed_session(at('2026-12-15T00:01')), '2026-12-14')
        self.assertEqual(completed_session(at('2026-12-18T00:01')), '2026-12-17')
        self.assertEqual(completed_session(at('2026-12-19T00:01')), '2026-12-17')
        self.assertEqual(completed_session(at('2026-12-15T00:00')), '2026-12-11')
        self.assertEqual(completed_session(at('2027-03-16T00:01')), '2027-03-15')
        self.assertEqual(completed_session(at('2026-12-28T00:01')), '2026-12-24')
        self.assertIsNone(daily_map_day(at('2026-12-14T00:00')))
        self.assertIsNone(daily_map_day(at('2026-12-19T00:01')))
        self.assertEqual(daily_map_day(at('2026-12-14T00:01')), '2026-12-14')
        self.assertEqual(seconds_to_next_map_check(at('2026-12-13T23:59:30')), 90)

    def test_friday_close_catches_up_after_restart(self):
        from v7_option_sessions import friday_close, next_standard_expiry

        def at(value):
            return datetime.fromisoformat(value).replace(tzinfo=ZoneInfo('Europe/Madrid'))

        self.assertIsNone(friday_close(at('2026-12-18T23:29')))
        self.assertEqual(friday_close(at('2026-12-18T23:30')), '2026-12-18')
        self.assertIsNone(friday_close(at('2026-12-18T23:30'),provider=True))
        self.assertEqual(friday_close(at('2026-12-19T01:00'),provider=True), '2026-12-18')
        self.assertEqual(friday_close(at('2026-12-20T14:00')), '2026-12-18')
        self.assertIsNone(friday_close(at('2026-12-21T00:01')))
        self.assertIsNone(friday_close(at('2026-12-25T23:30')))
        self.assertEqual(next_standard_expiry('2026-12-11'), '2026-12-18')
        self.assertEqual(next_standard_expiry('2026-12-18'), '2027-01-15')

    def test_capture_is_bounded_and_wrong_session_keeps_last_valid(self):
        with tempfile.TemporaryDirectory() as folder:
            path=Path(folder)/'cache.sqlite3'
            now=datetime(2026,12,14,10,tzinfo=connector.NY)
            clock=[now.timestamp()]
            http=Mock()
            def request(url,params,timeout,allow_redirects):
                self.assertTrue(url.endswith('/options/exposure/0dte'))
                self.assertNotIn('date',params)
                data={'data':{'symbol':params['symbol'],'date':'2026-12-14','time':'2026-12-14T15:00:00Z',
                      'unit':'usd_per_1pct_move','total':123,'rows':[],'levels':{}}}
                return Mock(status_code=200,json=lambda:data)
            http.get.side_effect=request
            def pause(seconds):clock[0]+=seconds
            for _ in range(2):
                self.assertEqual(connector.collect_open_session(path,'test',now=now,http=http,pause=pause,clock=lambda:clock[0]),'checked')
            self.assertEqual(http.get.call_count,3)
            first=connector.cached_symbol(path,'SPX')['0dte']
            self.assertEqual(first['total'],123)
            self.assertEqual([x['window'] for x in first['intradaySlots']],['open'])
            # A same-day snapshot from the previous window cannot fill lunch.
            clock[0]=datetime(2026,12,14,12,10,tzinfo=connector.NY).timestamp()
            lunch=datetime.fromtimestamp(clock[0],connector.NY)
            self.assertEqual(connector.collect_open_session(path,'test',now=lunch,http=http,pause=pause,clock=lambda:clock[0]),'checked')
            last=connector.cached_symbol(path,'SPX')['0dte']
            self.assertEqual(last['captureWindow'],'open')
            self.assertEqual(last['intradaySlots'],first['intradaySlots'])
            with closing(connector.connect(path)) as db:
                self.assertEqual(db.execute("SELECT COUNT(*) FROM attempts WHERE status='no_verified_data'").fetchone()[0],3)

    def test_daily_budget_reserves_capacity_for_session_captures(self):
        from datetime import timezone
        stamp=datetime(2026,12,14,1,tzinfo=timezone.utc).timestamp()
        with tempfile.TemporaryDirectory() as folder:
            with closing(connector.connect(Path(folder)/'cache.sqlite3')) as db:
                for n in range(36):
                    self.assertEqual(connector.reserve(db,str(n),'2026-12-11',stamp+n*17,budget=connector.batch_budget(stamp)), 'ok')
                self.assertEqual(connector.reserve(db,'daily-extra','2026-12-11',stamp+1000,budget=connector.batch_budget(stamp)),'budget')
                for i in range(9):
                    self.assertEqual(connector.reserve(db,'0dte-'+str(i),'2026-12-14',stamp+1000+i*17),'ok')
                self.assertEqual(connector.reserve(db,'extra','2026-12-14',stamp+1200),'budget')
        self.assertEqual(connector.batch_budget(datetime(2026,12,24,16,tzinfo=timezone.utc).timestamp()),39)
        self.assertEqual(connector.batch_budget(datetime(2026,12,24,18,tzinfo=timezone.utc).timestamp()),45)

    def test_periodic_service_runs_live_before_batch_inside_window(self):
        from unittest.mock import patch
        from scripts import source_refresh_server as server

        manager=Mock()
        manager.collect_private.return_value='checked'
        stop=Mock()
        stop.is_set.side_effect=[False,False,True]
        with patch.object(server,'datetime',wraps=datetime) as calendar:
            calendar.now.return_value=datetime(2026,12,14,10,tzinfo=connector.NY)
            server.collect_tradytics_periodically(manager,stop)
        self.assertEqual([call.args[0] for call in manager.collect_private.call_args_list],['live','auto'])

if __name__=='__main__':unittest.main()
