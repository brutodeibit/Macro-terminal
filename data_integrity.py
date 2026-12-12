"""Pure transforms. Observation periods are not publication timestamps."""
from datetime import date
import math

def monthly_value(rows, year, month):
    return rows.get(f'{year:04d}-{month:02d}')

def transform_monthly(rows, period, mode):
    value = rows.get(period)
    if value is None or not math.isfinite(value):
        return None
    year, month = map(int, period[:7].split('-'))
    if mode == 'level':
        return value
    if mode == 'yoy':
        base = monthly_value(rows, year-1, month)
        return (value/base-1)*100 if base is not None and base > 0 else None
    if mode == 'change':
        previous = date(year, month, 1).toordinal()-1
        d = date.fromordinal(previous)
        base = monthly_value(rows, d.year, d.month)
        return value-base if base is not None else None
    raise ValueError(mode)

def bls_observation(rows, series):
    values = {}
    for row in rows:
        try:
            period = row['period']
            if not period.startswith('M') or not 1 <= int(period[1:]) <= 12:
                continue
            value = float(row['value'])
            if math.isfinite(value):
                values[f"{row['year']}-{period[1:]}"] = value
        except (KeyError, TypeError, ValueError):
            continue
    if not values:
        return None
    period = max(values)
    mode = {'CES0000000001':'change','CES0500000003':'yoy'}.get(series,'level')
    value = transform_monthly(values, period, mode)
    return (value, period, mode) if value is not None else None
