"""Combine whole dated records after a Git integration; never merge JSON arrays by lines."""
import copy
import json
import subprocess
from pathlib import Path


def integrate(local, remote):
    result = copy.deepcopy(remote)
    options = result.setdefault('options', {})
    markets = options.setdefault('markets', [])
    present = {row['ticker'] for row in markets}
    if len(present) != len(markets):
        raise ValueError('Duplicate remote ticker')
    for market in local.get('options', {}).get('markets', []):
        if market['ticker'] not in present:
            retained = copy.deepcopy(market)
            retained['retainedChain'] = True
            retained['dataStatus'] = 'HISTORICAL / DELAYED · last dated snapshot retained'
            markets.append(retained)
            present.add(market['ticker'])
    options['indexCandles'] = copy.deepcopy(local.get('options', {}).get('indexCandles', {}))
    for key, rows in local.get('options', {}).get('dailySnapshots', {}).items():
        options.setdefault('dailySnapshots', {}).setdefault(key, copy.deepcopy(rows))
    for key, economy in local.get('economies', {}).items():
        target = result.setdefault('economies', {}).setdefault(key, {})
        for field, stamp in [('rates', 'officialObservedAt'), ('conference', 'date'), ('bonds', 'date')]:
            left, right = economy.get(field, {}), target.get(field, {})
            if left.get(stamp) and str(left[stamp]) >= str(right.get(stamp) or ''):
                target[field] = copy.deepcopy(left)
    for source in ('INDEX_CANDLES','TREASURY','UK_CURVE','NZ_CURVE','SWISS_CURVE',
                   'AUSTRALIA_CURVE','CANADA_CURVE','MEETINGS'):
        old = local.get('sourceHealth', {}).get(source)
        if old:
            result.setdefault('sourceHealth', {})[source] = copy.deepcopy(old)
    return result


if __name__ == '__main__':
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument('local_ref')
    parser.add_argument('remote_ref')
    args = parser.parse_args()
    def load(ref):
        return json.loads(subprocess.check_output(['git', 'show', ref+':macro-feed-v7.json']))
    result = integrate(load(args.local_ref), load(args.remote_ref))
    target = Path('macro-feed-v7.json')
    temporary = target.with_suffix('.tmp')
    temporary.write_text(json.dumps(result, ensure_ascii=False, indent=2)+'\n', encoding='utf-8')
    temporary.replace(target)
    print('Integrated', len(result['options']['markets']), 'whole market records')
