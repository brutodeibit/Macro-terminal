import json
import unittest
from scripts.cot import serialize_feed

class CotSerialization(unittest.TestCase):
    def test_compaction_preserves_all_rows_and_fields(self):
        data={"reports":[{"rows":[{"name":"Oro · futuros","oi":123,"missing":None}]}]}
        self.assertEqual(json.loads(serialize_feed(data)),data)
        self.assertLess(len(serialize_feed(data)),len(json.dumps(data,indent=2).encode()))
