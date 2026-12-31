"""Build a close-only SPX/VIX benchmark from FRED's downloadable daily series."""
import argparse
import csv
from datetime import datetime, time
import json
from zoneinfo import ZoneInfo
from option_range_backtest import backtest

NY = ZoneInfo('America/New_York')


def joined_observations(path):
    equity = []
    vols = {}
    with open(path,encoding='utf-8-sig',newline='') as source:
        reader=csv.DictReader(source)
        if not {'SP500','VIXCLS'}.issubset(reader.fieldnames or []):
            raise ValueError('CSV requires both SP500 and VIXCLS columns')
        for r in reader:
            day = datetime.strptime(r.get('observation_date') or r['DATE'],'%Y-%m-%d').date()
            if r.get('SP500') not in ('','.'):
                equity.append((day,float(r['SP500'])))
            if r.get('VIXCLS') not in ('','.'):
                vols[day] = float(r['VIXCLS'])
    equity.sort()
    for i,(day,spot) in enumerate(equity):
        if not vols.get(day):
            continue
        known_at = datetime.combine(day,time(17),NY).isoformat()
        for periods,horizon in ((1,'1D'),(5,'1S'),(21,'1M')):
            if i+periods>=len(equity):
                continue
            end, close = equity[i+periods]
            start = datetime.combine(equity[i+1][0],time(9,30),NY).isoformat()
            through = datetime.combine(end,time(17),NY).isoformat()
            yield {'ticker':'SPX · VIX de cierre anterior','horizon':horizon,'knownAt':known_at,
                   'start':start,'end':through,'observedThrough':through,'spot':spot,
                   'ivDecimal':vols[day]/100,'periods':periods,'annualPeriods':252,'close':close}


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('fred_csv')
    args=parser.parse_args()
    print(json.dumps(backtest(joined_observations(args.fred_csv)),ensure_ascii=False,indent=2))
