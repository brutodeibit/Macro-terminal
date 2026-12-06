"""Keep the last chain on source failure without giving it a new observation date."""
from copy import deepcopy
from datetime import datetime, timezone


def has_strikes(market):
    return any(p.get('strikeMap') or p.get('topGexStrikes') for p in market.get('profiles', []))


def retain_displaced_profiles(market, prior):
    """Keep last calculable levels as explicitly historical evidence per expiry.
    Never merge a number computed with an older spot/IV into a current profile.
    """
    if not prior:return market
    key=lambda p:(p.get('expiration'),p.get('contractCode'))
    capture_key=lambda p:(*key(p),p.get('asOf'),p.get('source'))
    archive={capture_key(p):p for p in prior.get('lastValidProfiles',[])}
    latest={key(p):p for p in market.get('profiles',[])}
    metrics=('gammaNet','gammaFlip','ivAtm','maxPain','callWallOi','putWallOi')
    for p in prior.get('profiles',[]):
        q=latest.get(key(p),{})
        if any(p.get(k) is not None and q.get(k) is None for k in metrics) and (p.get('observedAt') or prior.get('asOf')):
            saved={k:p.get(k) for k in ('expiration','contractCode','observedAt','totalOpenInterest',*metrics)}
            saved.update(asOf=prior.get('asOf'),spot=prior.get('spot'),source=p.get('source') or prior.get('source'))
            archive[capture_key(saved)]=saved
    if archive:
        market=deepcopy(market)
        market['lastValidProfiles']=sorted(archive.values(),key=lambda p:(str(p.get('asOf')),str(p.get('expiration'))))[-24:]
    return market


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
