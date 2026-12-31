"""Evaluate timestamped expected ranges. Input: one normalized JSON object per line.

See docs/REFRESCO_Y_COBERTURA_20261122.md for the required observations.
"""
import argparse
from collections import defaultdict
from datetime import datetime
import json

from expected_move import expected_move, evaluate_band, gamma_regime


def instant(value):
    dt = datetime.fromisoformat(value.replace('Z','+00:00'))
    if dt.tzinfo is None:
        raise ValueError('UTC offset required')
    return dt


def backtest(rows):
    groups=defaultdict(list)
    seen=set()
    for r in rows:
        at, start, end = (instant(r[k]) for k in ('knownAt','start','end'))
        if not at <= start < end:
            raise ValueError('Forecast must be known by the start of the evaluated window')
        if r.get('observedThrough') is None or instant(r['observedThrough']) < end:
            raise ValueError('Realized window is incomplete')
        key=(r['ticker'],r['horizon'],start,end)
        if key in seen:
            raise ValueError('Duplicate realized interval')
        seen.add(key)
        regime = gamma_regime(r.get('netGex')) if r.get('gammaKnownAt') and instant(r['gammaKnownAt']) <= start else 'unavailable'
        events = tuple(sorted(set(r.get('events', []))))
        for sigma in (1,1.5,2,3):
            b=expected_move(r['spot'],r['ivDecimal'],r['periods'],r['annualPeriods'],sigma)
            lower,upper=b['lower'],b['upper']
            low,high=r.get('low'),r.get('high')
            result=evaluate_band(lower,upper,r['close'],low,high)
            if result['pathInside'] is not None:
                result.update(upperBreak=high>upper,lowerBreak=low<lower,
                              breakAndCloseInside=(high>upper or low<lower) and result['closeInside'])
            groups[(*key[:2],regime,events,sigma)].append(result)
    totals=[]
    for (ticker,horizon,regime,events,sigma), records in sorted(groups.items()):
        counters={}
        for name in ('closeInside','pathInside','upperBreak','lowerBreak','breakAndCloseInside'):
            valid=[r[name] for r in records if r.get(name) is not None]
            counters[name]={'count':sum(valid),'sample':len(valid),'rate':sum(valid)/len(valid) if valid else None}
        totals.append({'symbol':ticker,'horizon':horizon,'gammaRegime':regime,'events':events,
                       'sigma':sigma,'windows':len(records),'metrics':counters})
    return totals


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('history')
    args=parser.parse_args()
    with open(args.history,encoding='utf-8-sig') as source:
        observations=(json.loads(line) for line in source if line.strip())
        print(json.dumps(backtest(observations),ensure_ascii=False,indent=2))
