"""Expected-move models and maturity-specific dashboard enrichment.
IV is annualized decimal; time basis must match the IV convention.
Bands are arithmetic approximations, not calibrated probabilities.
"""
from datetime import date
from math import sqrt, isfinite, erf

def expected_move(spot, iv, periods, annual_periods=252, sigma=1):
    vals = (spot, iv, periods, annual_periods, sigma)
    if not all(isinstance(v, (int, float)) and not isinstance(v, bool) and isfinite(v) for v in vals):
        raise ValueError('Inputs must be finite numbers')
    if spot <= 0 or iv <= 0 or periods <= 0 or annual_periods <= 0 or sigma <= 0:
        raise ValueError('Positive inputs required; expired/missing IV cannot produce a range')
    fraction = sigma * iv * sqrt(periods / annual_periods)
    move = spot * fraction
    return {'reference': spot, 'ivDecimal': iv, 'periods': periods,
            'annualPeriods': annual_periods, 'sigma': sigma, 'move': move,
            'movePct': 100*fraction, 'lower': spot-move, 'upper': spot+move,
            'normalModelCoverage': erf(sigma/sqrt(2)),
            'method': 'arithmetic_iv_sqrt_time', 'status': 'modeled',
            'warning': 'Arithmetic lower bound below zero' if spot-move < 0 else None}

def gamma_regime(net_gex, neutral_band=0):
    if not isinstance(neutral_band,(int,float)) or not isfinite(neutral_band) or neutral_band < 0:
        raise ValueError('Invalid neutral band')
    if net_gex is None or not isinstance(net_gex,(int,float)) or isinstance(net_gex,bool) or not isfinite(net_gex):
        return 'unavailable'
    if abs(net_gex) <= neutral_band: return 'neutral'
    return 'positive' if net_gex > 0 else 'negative'

def evaluate_band(lower, upper, close, low=None, high=None):
    """One observation; caller must align point-in-time reference and horizon.
    Close containment and whole-path containment are distinct metrics.
    """
    if not all(isinstance(v,(int,float)) and isfinite(v) for v in (lower,upper,close)) or lower>upper:
        raise ValueError('Invalid band or close')
    path = None
    if low is not None and high is not None:
        if not all(isinstance(v,(int,float)) and isfinite(v) for v in (low,high)) or not low<=close<=high:
            raise ValueError('Invalid realized extremes')
        path = lower<=low and high<=upper
    return {'closeInside': lower<=close<=upper, 'pathInside': path}

def atm_straddle(rows, spot):
    """Same-strike call and put with bilateral quotes from one expiry/class."""
    sides = {}
    if not isinstance(spot,(int,float)) or not isfinite(spot) or spot <= 0:
        return None
    for row in rows:
        k, bid, ask = (row.get(key) for key in ('strike','bid','ask'))
        side = row.get('type')
        if side not in ('C','P') or not all(isinstance(x,(int,float)) and isfinite(x) for x in (k,bid,ask)):
            continue
        if not (0 < bid <= ask) or abs(k/spot-1) > .02:
            continue
        sides.setdefault(k,{})[side] = (bid+ask)/2
    pairs = [k for k, quotes in sides.items() if len(quotes)==2]
    if not pairs:
        return None
    strike = min(pairs,key=lambda k:(abs(k-spot),k))
    premium = sum(sides[strike].values())
    return {'strike':strike,'premium':premium,'premiumPct':100*premium/spot,
            'lower':strike-premium,'upper':strike+premium,'method':'atm_straddle_midpoint'}


def _positive(x):
    return type(x) in (int,float) and isfinite(x) and x>0


def _year_fraction(profile):
    model = profile.get('settlementModel') or {}
    years = model.get('years')
    if _positive(years):
        return years
    days = profile.get('daysToExpiry')
    return days/365 if _positive(days) else None


def _basis(market, p):
    return (p.get('valuationAt') or p.get('observedAt') or market.get('asOf'),
            p.get('source') or market.get('source'),
            p.get('contractCode'),p.get('underlyingClose') or p.get('spot') or market.get('spot'))


def _horizon_iv(terms, target, fallback):
    """Interpolate total variance within same-snapshot expiries; label proxies."""
    lower = [r for r in terms if r[0]<=target]
    upper = [r for r in terms if r[0]>=target]
    if lower and upper:
        lo, hi = max(lower), min(upper)
        if lo[0]==hi[0]:
            return lo[1], 'exact', [lo[2]]
        w=(target-lo[0])/(hi[0]-lo[0])
        variance=(1-w)*lo[0]*lo[1]**2+w*hi[0]*hi[1]**2
        return sqrt(variance/target), 'total_variance_interpolation', [lo[2],hi[2]]
    return fallback[1], 'selected_expiry_proxy', [fallback[2]]


def attach_option_ranges(market):
    """Enrich original profiles in place. Valuation and source stay fixed on reread."""
    ticker = market.get('ticker')
    if market.get('referenceOnly') or ticker=='VIX':
        return
    profiles=market.get('profiles',[])
    for profile in profiles:
        profile.pop('expectedRanges',None)
        profile.pop('expectedRangeReason',None)
        profile['netGammaRegime']=gamma_regime(profile.get('gammaNet'))
    crypto=ticker in ('BTC','ETH') and 'Deribit' in str(market.get('source'))
    annual=365 if crypto else 252
    for p in profiles:
        valuation, source, _, spot = _basis(market,p)
        level=p.get('ivAtm')
        years=_year_fraction(p)
        reason = p.get('expectedRangeUnavailable')
        if not reason and not _positive(level):
            reason = 'Sin IV ATM utilizable para este vencimiento'
        if not reason and (not _positive(spot) or not valuation or not source):
            reason = 'Falta el precio de referencia, su fecha de valoración o su fuente'
        if not reason and not years:
            reason = 'Sin plazo positivo verificado hasta el vencimiento'
        if reason:
            p['expectedRangeReason'] = reason
            continue
        try:
            expiry=date.fromisoformat(p.get('expiration',''))
            day=date.fromisoformat(str(valuation)[:10])
        except (ValueError,TypeError):
            p['expectedRangeReason'] = 'Fecha de valoración o vencimiento inválida'
            continue
        if expiry<day or (expiry==day and p.get('expirationPrecision')=='assumed_standard_close'):
            p['expectedRangeReason'] = 'Contrato vencido o plazo intradía sin hora verificada'
            continue
        raw_terms=[]
        for sibling in profiles:
            if sibling.get('expectedRangeUnavailable') or _basis(market,sibling)!=_basis(market,p):
                continue
            t=_year_fraction(sibling)
            if t and _positive(sibling.get('ivAtm')) and sibling.get('expiration'):
                raw_terms.append((t,sibling['ivAtm']/100,sibling['expiration']))
        selected=(years,level/100,p['expiration'])
        horizons=[]
        for label, periods in zip(('1D','1S','1M','Vencimiento'),(1,7 if crypto else 5,30 if crypto else 21,years*365)):
            basis = 365 if label=='Vencimiento' else annual
            iv, method, expiries=(selected[1],'exact',[selected[2]]) if label=='Vencimiento' else _horizon_iv(raw_terms,periods/basis,selected)
            bands=[expected_move(spot,iv,periods,basis,sigma) for sigma in (1,2,3)]
            horizons.append({'horizon':label,'ivPct':100*iv,'ivBasis':method,'ivExpiries':expiries,
                             'annualPeriods':basis,'bands':[{k:b[k] for k in ('sigma','move','movePct','lower','upper')} for b in bands]})
        exact=horizons[-1]['bands'][0]
        p.update(expectedMove=exact['move'],expectedMovePct=exact['movePct'])
        p['expectedRanges']={'reference':spot,'asOf':valuation,'source':source,
                             'anchor':'settlement_snapshot' if p.get('underlyingClose') else 'option_snapshot',
                             'spotObservedAt':p.get('observedAt') or market.get('quoteObservedAt'),
                             'expiryTimePrecision':p.get('expirationPrecision'),'horizons':horizons}
