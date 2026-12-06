import unittest
from datetime import datetime, timedelta, timezone
from v7_refresh_policy import GROUPS, due, health_record, content
from update_preview import JOBS

class RefreshPolicy(unittest.TestCase):
    def test_all_sources_and_no_duplicates(self):
        self.assertEqual(set(GROUPS['all']),set(JOBS))
        self.assertEqual(len(GROUPS['all']),len(JOBS))
    def test_malformed_cache_and_backoff(self):
        now=datetime(2026,12,6,tzinfo=timezone.utc)
        self.assertTrue(due({'checkedAt':'invalid'},2,now))
        error=health_record({},24,now,'retained',False)
        self.assertFalse(due(error,24,now+timedelta(minutes=20)))
        self.assertTrue(due(error,24,now+timedelta(minutes=31)))
        self.assertTrue(due(error,24,now,True))
    def test_capture_is_not_observation(self):
        a={'row':{'observedAt':'2026-12-01','fetchedAt':'a','yield':1}}
        b={'row':{'observedAt':'2026-12-01','fetchedAt':'b','yield':1}}
        self.assertEqual(content(a),content(b))
        b['row']['yield']=2
        self.assertNotEqual(content(a),content(b))
