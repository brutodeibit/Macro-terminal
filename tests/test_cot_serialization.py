import json
import unittest
from scripts.cot import serialize_feed, partition_reports

class CotSerialization(unittest.TestCase):
    def test_compaction_preserves_all_rows_and_fields(self):
        data={"reports":[{"rows":[{"name":"Oro · futuros","oi":123,"missing":None}]}]}
        self.assertEqual(json.loads(serialize_feed(data)),data)
        self.assertLess(len(serialize_feed(data)),len(json.dumps(data,indent=2).encode()))

    def test_partition_retains_every_row_and_field(self):
        data=[{'source':'https://www.cftc.gov/files/dea/history/fut_fin_txt_2026.zip','rows':[{'report_date_as_yyyy-mm-dd':'2026-01-01','v':1},{'report_date_as_yyyy-mm-dd':'2026-02-01','v':2},{'report_date_as_yyyy-mm-dd':'2026-02-01','v':2}]}]
        manifest,parts=partition_reports(data)
        self.assertEqual(manifest[0]['rowCount'],3)
        self.assertEqual(len(parts),2)
        self.assertEqual([r for p in parts.values() for r in json.loads(p)['rows']],data[0]['rows'])
