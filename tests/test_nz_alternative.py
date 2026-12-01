import json, unittest
from datetime import datetime
from zoneinfo import ZoneInfo
from v7_curves import parse_nz_alternative

class NZAlternativeTests(unittest.TestCase):
    def fixture(self):
        stamp=datetime(2026,1,5,tzinfo=ZoneInfo('Pacific/Auckland')).timestamp()*1000
        html='<div id="chart-wrapper-79437"><select class="chart-selector">'+''.join(f'<option value="chart-79437-{i}">Govt bond {t} yrs %</option>' for i,t in enumerate([10,2,5,1]))+'</select></div>'
        return {'79437':{'csv_data':[[[stamp,v]] for v in [4.75,3.86,4.25,3.66]]}},html
    def test_labels_and_nz_midnight(self):
        data,html=self.fixture(); rows=parse_nz_alternative(data,html)
        self.assertEqual(rows,[{'date':'2026-01-05','values':{'10Y':4.75,'2Y':3.86,'5Y':4.25,'1Y':3.66}}])
    def test_swap_label_never_becomes_government_yield(self):
        data,html=self.fixture()
        with self.assertRaises(ValueError):parse_nz_alternative(data,html.replace('Govt bond 2 yrs','Swap 2 yrs'))
    def test_missing_and_nonfinite_not_zero(self):
        data,html=self.fixture();data['79437']['csv_data'][1]=[[1,None],[2,float('nan')]]
        with self.assertRaises(ValueError):parse_nz_alternative(data,html)
