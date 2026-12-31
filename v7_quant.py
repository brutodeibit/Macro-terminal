"""Reproducible equity/ETF gamma scenario model. Not observed dealer inventory."""
import math

REFERENCE_OI_COVERAGE = .90


def gamma_flip(rows, spot, years, rate=0.04, dividend=0.0, multiplier=100.0, *,
               forward_discount=None, experimental_minimum=None):
    result = {"gammaFlip": None, "zeroGamma": None, "gammaFlipRoots": [],
              "gammaFlipStatus": "Insufficient data", "gammaFlipModel": {
                  "method": "Black-Scholes spot repricing; constant strike IV; calls positive, puts negative",
                  "rate": rate, "dividendYield": dividend, "multiplier": multiplier,
                  "rangePct": [-30, 30], "observedDealerPositions": False}}
    if forward_discount is not None:
        if not math.isfinite(forward_discount) or forward_discount <= 0:
            raise ValueError("Positive discount factor required")
        result["gammaFlipModel"].update(method="Black-76 forward repricing; constant strike IV; calls positive, puts negative",
                                         discountFactor=forward_discount, priceBasis="matched futures/forward")
    if not spot or spot <= 0 or years <= 0:
        result["gammaFlipStatus"] = "Expired or invalid underlying"
        return result
    valid = []
    missing = []
    unclassifiable_oi = 0.0
    for row in rows:
        oi = row.get("openInterest")
        if not isinstance(oi, (int, float)) or not math.isfinite(oi) or oi <= 0:
            continue
        k, iv = row.get("strike"), row.get("iv")
        side, t = row.get("type"), row.get("yearsToExpiry", years)
        if not (isinstance(k, (int, float)) and math.isfinite(k) and k > 0
                and side in ("C", "P") and isinstance(t, (int, float)) and math.isfinite(t) and t > 0):
            unclassifiable_oi += oi
            continue
        sign = 1 if side == "C" else -1
        if isinstance(iv, (int, float)) and math.isfinite(iv) and 0 < iv < 3 and row.get("oiDataAvailable", True):
            valid.append((k, iv, oi, sign, t))
        else:
            missing.append((k, None, oi, sign, t))
    total = sum(x[2] for x in valid + missing) + unclassifiable_oi
    coverage = sum(x[2] for x in valid) / total if total else 0
    result["gammaFlipCoveragePct"] = round(coverage * 100, 2)

    def share(predicate):
        subset = sum(x[2] for x in valid + missing if predicate(x))
        return sum(x[2] for x in valid if predicate(x)) / subset if subset else 0.0

    atm = share(lambda x: abs(x[0]/spot-1) <= .05)
    calls = share(lambda x: x[3] == 1)
    puts = share(lambda x: x[3] == -1)
    result["gammaSample"] = {
        "nearSpotBandPct": 5, "nearSpotOiCoveragePct": round(atm*100, 2),
        "callOiCoveragePct": round(calls*100, 2), "putOiCoveragePct": round(puts*100, 2),
        "unclassifiableOi":unclassifiable_oi,
        "largestMissing": [{"strike": k, "side": "C" if sign == 1 else "P", "oi": oi}
                           for k, _, oi, sign, _ in sorted(missing, key=lambda x: -x[2])[:5]],
    }
    if unclassifiable_oi:
        result["gammaFlipStatus"] = "Insufficient data: positive OI with invalid contract or maturity"
        return result
    minimum = REFERENCE_OI_COVERAGE if experimental_minimum is None else experimental_minimum
    if coverage < minimum or len({x[3] for x in valid}) < 2:
        result["gammaFlipStatus"] = "Insufficient data: OI with usable IV or one-sided sample"
        return result
    if missing and experimental_minimum is None and min(atm, calls, puts) < .80:
        result["gammaFlipStatus"] = "Insufficient data: near-spot or side OI coverage below 80%"
        return result

    def exposure(s, put_weight=1.0, iv_shift=1.0, additions=()):
        value = 0.0
        for k, iv, oi, sign, t in (valid + additions if additions else valid):
            vol = iv * iv_shift
            carry = 0 if forward_discount is not None else rate - dividend
            discount = forward_discount if forward_discount is not None else math.exp(-dividend*t)
            d1 = (math.log(s / k) + (carry + vol * vol / 2) * t) / (vol * math.sqrt(t))
            gamma = discount*math.exp(-d1*d1/2)/(math.sqrt(2*math.pi)*s*vol*math.sqrt(t))
            value += sign * (put_weight if sign < 0 else 1) * oi * gamma * multiplier * s * s * .01
        return value

    def roots(weight=1.0, shift=1.0, additions=()):
        found = []
        a = spot * .7
        fa = exposure(a, weight, shift, additions)
        last_nonzero = (a,fa) if fa != 0 else None
        for i in range(1, 241):
            b = spot * (.7 + .6 * i / 240)
            fb = exposure(b, weight, shift, additions)
            if fb != 0 and last_nonzero is not None and last_nonzero[1] * fb < 0:
                lo, hi, flo = last_nonzero[0], b, last_nonzero[1]
                for _ in range(35):
                    mid = (lo + hi) / 2
                    fm = exposure(mid, weight, shift, additions)
                    if flo * fm <= 0:
                        hi = mid
                    else:
                        lo, flo = mid, fm
                root = (lo + hi) / 2
                if not found or abs(root - found[-1]) > spot * 1e-6:
                    found.append(root)
            if fb != 0:
                last_nonzero = (b,fb)
            a, fa = b, fb
        return found

    # Equal zero over the entire scenario range is not a unique flip.
    # A zero grid point only counts when nonzero neighbours have opposite signs.
    crossings = roots()
    sensitivity = {"putWeight80": roots(.8), "putWeight120": roots(1.2),
                   "iv90": roots(1, .9), "iv110": roots(1, 1.1)}
    spot_gex = exposure(spot)
    result["gammaSpotGex"] = spot_gex
    if missing and experimental_minimum is None:
        # Stress one missing side at a time. Proxy IV is used only for the
        # adverse scenarios and never becomes part of the published surface.
        proxies = {1: [], -1: []}
        for k, _, oi, sign, t in missing:
            closest = min((r for r in valid if r[3] == sign and r[4] == t),
                          key=lambda r: abs(math.log(r[0]/k)), default=None)
            if closest is None:
                result["gammaFlipStatus"] = "Insufficient data: no matching IV for missing OI stress"
                return result
            proxies[sign].append((k, closest[1], oi, sign, t))
        scenario_gex = []
        for sign, side in ((1, "Call"), (-1, "Put")):
            for factor in (.75, 1.0, 1.25):
                additions = [(k, iv*factor, oi, s, t) for k, iv, oi, s, t in proxies[sign]]
                sensitivity[f"missing{side}Iv{factor*100:.0f}"] = roots(additions=additions)
                scenario_gex.append(exposure(spot, additions=additions))
        result["gammaSample"]["missingOiStressGexAtSpot"] = [min(scenario_gex), max(scenario_gex)]
        result["gammaFlipSensitivity"] = sensitivity
        if any(len(test) != len(crossings) or any(abs(a-b) > spot*.01 for a, b in zip(crossings, test))
               for test in sensitivity.values()):
            result["gammaFlipStatus"] = "Insufficient data: partial-sample roots unstable under sensitivity tests"
            return result
        result["gammaSample"]["partial"] = True
    nearest = min(crossings, key=lambda x: abs(x - spot)) if crossings else None
    # Sample the same repricing function used in the root solver.
    scenario = [{'price': spot*(.7+.015*i), 'gex':exposure(spot*(.7+.015*i))}
                for i in range(41)]
    result['gammaScenario'] = scenario
    result.update(gammaFlip=nearest, zeroGamma=nearest, gammaFlipRoots=crossings,
                  gammaFlipStatus=("MODELED · partial sample" if missing else "MODELED") if crossings else "No sign change within ±30% of spot",
                  gammaFlipSensitivity=sensitivity)
    return result

def compare_gamma_snapshots(own, provider, tolerance_seconds=900, max_spot_gap_pct=.5):
    """Compare two explicitly matched models; never infer scope or observed time."""
    from datetime import datetime
    scope = ('ticker','expiration','contractCode','gexUnit')
    missing = [k for k in (*scope,'observedAt','spot') if own.get(k) is None or provider.get(k) is None]
    if missing:
        return {'status':'insufficient_metadata','fields':missing}
    mismatch=[k for k in scope if not own[k] or own[k]!=provider[k]]
    if mismatch:
        return {'status':'different_scope','fields':mismatch}

    def stamp(value):
        t=datetime.fromisoformat(value.replace('Z','+00:00'))
        if t.tzinfo is None:
            raise ValueError('UTC offset required')
        return t

    def finite(value):
        return type(value) in (int,float) and math.isfinite(value)

    try:
        imbalance_seconds=abs((stamp(own['observedAt'])-stamp(provider['observedAt'])).total_seconds())
    except (AttributeError,TypeError,ValueError):
        return {'status':'invalid_observation_timestamp'}
    if imbalance_seconds>tolerance_seconds:
        return {'status':'different_observation_time','gapSeconds':imbalance_seconds}
    if not all(finite(p['spot']) and p['spot']>0 for p in (own,provider)):
        return {'status':'invalid_spot'}
    spot_gap=(provider['spot']/own['spot']-1)*100
    if abs(spot_gap)>max_spot_gap_pct:
        return {'status':'different_reference_price','spotGapPct':spot_gap}
    net_own,net_provider=own.get('gammaNet'),provider.get('gammaNet')
    flip_own,flip_provider=own.get('gammaFlip'),provider.get('gammaFlip')
    both_net=finite(net_own) and finite(net_provider)
    both_flip=finite(flip_own) and finite(flip_provider) and flip_own>0 and flip_provider>0
    return {'status':'aligned','gapSeconds':imbalance_seconds,'spotGapPct':spot_gap,
            'gexDifference':net_provider-net_own if both_net else None,
            'signAgreement':((net_own>0)-(net_own<0))==((net_provider>0)-(net_provider<0)) if both_net else None,
            'flipDifference':flip_provider-flip_own if both_flip else None,
            'flipDifferencePctOfSpot':100*(flip_provider-flip_own)/own['spot'] if both_flip else None,
            'ownOiCoveragePct':own.get('gammaFlipCoveragePct'),'providerOiCoveragePct':provider.get('gammaFlipCoveragePct')}


if __name__=='__main__':
    import argparse
    import json
    from pathlib import Path
    cli=argparse.ArgumentParser(description='Compare exact-scope gamma model snapshots')
    cli.add_argument('own_snapshot',type=Path)
    cli.add_argument('provider_snapshot',type=Path)
    args=cli.parse_args()
    a,b=(json.loads(p.read_text(encoding='utf-8-sig')) for p in (args.own_snapshot,args.provider_snapshot))
    print(json.dumps(compare_gamma_snapshots(a,b),indent=2))
