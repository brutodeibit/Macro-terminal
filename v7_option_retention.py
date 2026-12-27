"""Keep the last chain on source failure without giving it a new observation date."""
from copy import deepcopy
from datetime import datetime, timezone


def has_strikes(market):
    return any(p.get('strikeMap') or p.get('topGexStrikes') for p in market.get('profiles', []))


def retain_displaced_profiles(market, prior):
    """Archive displaced expiry captures without merging them into the live chain."""
    if not prior:
        return market

    def key(profile, source=None):
        return (profile.get('expiration'), profile.get('contractCode'), profile.get('source') or source)

    def capture_key(profile):
        return (*key(profile), profile.get('observedAt') or profile.get('asOf'))

    archive = {}
    for row in (*prior.get('lastValidProfiles', []), *market.get('lastValidProfiles', [])):
        archive[capture_key(row)] = {**deepcopy(row), 'historicalOnly': True}
    latest = {key(p, market.get('source')): p for p in market.get('profiles', [])}
    metrics = ('gammaNet', 'gammaFlip', 'ivAtm', 'maxPain', 'callWallOi', 'putWallOi',
               'callWallGex', 'putWallGex', 'expectedMove', 'expectedRanges', 'strikeMap',
               'topGexStrikes', 'totalOpenInterest', 'totalVolume')
    for p in prior.get('profiles', []):
        stamp = p.get('asOf') or p.get('observedAt') or prior.get('asOf')
        fresh = latest.get(key(p, prior.get('source')), {})
        if not stamp or not any(p.get(field) not in (None, [], {}) and
                                fresh.get(field) in (None, [], {}) for field in metrics):
            continue
        saved = deepcopy(p)
        saved.update(asOf=stamp, source=p.get('source') or prior.get('source'),
                     historicalOnly=True, dataStatus='STALE · perfil histórico')
        saved.setdefault('spot', p.get('underlyingClose', prior.get('spot')))
        saved.setdefault('spotAtObservation', saved['spot'])
        archive[capture_key(saved)] = saved
    if not archive:
        return market
    return {**market, 'lastValidProfiles': sorted(
        archive.values(), key=lambda p: (str(p.get('observedAt') or p.get('asOf') or ''),
                                          str(p.get('expiration') or '')),
    )[-48:]}


def retain_chains(current, previous):
    old = {m.get('ticker'): m for m in previous}
    result = []
    for market in current:
        prior = old.pop(market.get('ticker'), None)
        if prior and has_strikes(prior) and not has_strikes(market):
            retained = deepcopy(prior)
            retained.update(retainedChain=True, referenceOnly=False,
                            dataStatus='STALE · última cadena conservada; consulta sin cadena nueva',
                            updatedAttempt=datetime.now(timezone.utc).isoformat())
            # Never combine today's spot with yesterday's strike-derived levels.
            retained['latestReference'] = {k: deepcopy(market[k]) for k in
                ('spot', 'quote', 'asOf', 'source', 'dataStatus', 'stats') if k in market}
            if market.get('layers'):
                retained.setdefault('layers', {}).update(deepcopy(market['layers']))
            result.append(retained)
        else:
            if prior and prior.get('recoveryArchive'):
                market = deepcopy(market)
                market['recoveryArchive'] = deepcopy(prior['recoveryArchive'])
            result.append(retain_displaced_profiles(market, prior))
    for prior in old.values():
        if has_strikes(prior):
            result.extend(retain_chains([{'ticker': prior['ticker']}], [prior]))
    return result
