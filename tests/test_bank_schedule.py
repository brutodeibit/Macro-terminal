import unittest
from datetime import datetime, timezone
from v7_bank_schedule import parse_schedule, refresh, apply_cached

class BankScheduleTests(unittest.TestCase):
    def test_fed_strategy_meeting_excluded(self):
        html="""<div class='panel'><h4>2027 FOMC Meetings</h4><div class='fomc-meeting'><span class='fomc-meeting__month'>January</span><span class='fomc-meeting__date'>26-27</span></div><div class='fomc-meeting'><span class='fomc-meeting__month'>October</span><span class='fomc-meeting__date'>26-27</span>Monetary Policy Strategy Meeting</div></div>"""
        self.assertEqual(parse_schedule('us',html),['2027-01-27'])
    def test_boe_and_boj_date_only(self):
        self.assertEqual(parse_schedule('uk','<h2>2027 confirmed dates</h2><table><tr><td>Thursday 4 February</td><td>MPC summary</td></tr></table>'),['2027-02-04'])
        self.assertEqual(parse_schedule('jp','<h2>2027</h2><table><tr><td>Jan. 21 (Thurs.), 22 (Fri.)</td><td>Jan. 22</td></tr></table>'),['2027-01-22'])
    def test_fallback_and_shared_euro_area_rolling_date(self):
        feed={'economies':{'us':{},'eu':{},'de':{}}}
        now=datetime(2027,1,28,tzinfo=timezone.utc)
        def unavailable(*_):raise ValueError('offline')
        refresh(feed,unavailable,now)
        apply_cached(feed,now)
        self.assertEqual(feed['economies']['us']['rates']['nextMeeting'],'2027-03-17')
        self.assertEqual(feed['economies']['de']['rates']['nextMeeting'],'2027-02-04')
        self.assertTrue(all('T' not in e['date'] for e in feed['economicCalendar']['events']))
        self.assertTrue(all(e['status']=='scheduled' and e['actual']=='' for e in feed['economicCalendar']['events']))

    def test_today_stays_scheduled_until_decision_verified(self):
        now=datetime(2027,1,27,tzinfo=timezone.utc)
        f={'economies':{'us':{}},'officialBankSchedule':{'us':{'dates':['2027-01-27','2027-03-17'],'sourceUrl':'https://example.com','status':'retrieved','checkedAt':now.isoformat()}}}
        apply_cached(f,now)
        self.assertEqual(f['economies']['us']['rates']['nextMeeting'],'2027-01-27')
        f['economies']['us']['conference']={'history':[{'date':'2027-01-27','verified':True,'publicationType':'decision'}]}
        apply_cached(f,now)
        self.assertEqual(f['economies']['us']['rates']['nextMeeting'],'2027-03-17')
