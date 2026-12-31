"""Keep the last chain on source failure without giving it a new observation date."""
from copy import deepcopy
from datetime import datetime, timezone


def prune_expired(options, now):
    """Retire expired contracts in operational chains after archiving observations."""
    def expired(profile):
        stamp = profile.get('expirationAt')
        if stamp:
            try:
                instant = datetime.fromisoformat(str(stamp).replace('Z', '+00:00'))
                if instant.tzinfo is not None:
                    return instant <= now
            except ValueError:
                pass
        day = profile.get('expiration')
        return isinstance(day, str) and len(day) == 10 and day < now.date().isoformat()

    for market in options.get('markets', []):
        for chain in [market, *market.get('alternativeChains', [])]:
            rows = chain.get('profiles', [])
            live = [profile for profile in rows if not expired(profile)]
            if len(rows) == len(live):
                continue
            chain['profiles'] = live
            dates = sorted({p['expiration'] for p in live if p.get('expiration')})
            if chain.get('expiration') not in dates:
                chain['expiration'] = next(iter(dates), None)
            if chain.get('monthlyExpiration') not in dates:
                chain['monthlyExpiration'] = None


def has_strikes(market):
    return any(p.get('strikeMap') or p.get('topGexStrikes') for p in market.get('profiles', []))


def _profile_key(profile, market):
    return (profile.get('expiration'), profile.get('contractCode'),
            profile.get('source') or market.get('source'))


def _capture_key(profile):
    return (*_profile_key(profile, {}), profile.get('observedAt') or profile.get('asOf'))


def retain_displaced_profiles(market, prior):
    """Keep complete displaced profiles as historical evidence per expiry.
    Never merge a number computed with an older spot/IV into a current profile.
    """
    if not prior:
        return market
    archive = {}
    for row in (*prior.get('lastValidProfiles', []), *market.get('lastValidProfiles', [])):
        archive[_capture_key(row)] = {**deepcopy(row), 'historicalOnly': True}
    latest = {_profile_key(p, market): p for p in market.get('profiles', [])}
    metrics = ('gammaNet', 'gammaFlip', 'ivAtm', 'maxPain', 'callWallOi', 'putWallOi',
               'callWallGex', 'putWallGex', 'expectedMove', 'expectedRanges', 'strikeMap',
               'topGexStrikes', 'totalOpenInterest', 'totalVolume')
    for profile in prior.get('profiles', []):
        if not (profile.get('observedAt') or profile.get('asOf') or prior.get('asOf')):
            continue
        fresh = latest.get(_profile_key(profile, prior), {})
        if not any(profile.get(key) not in (None, [], {}) and fresh.get(key) in (None, [], {})
                   for key in metrics):
            continue
        saved = deepcopy(profile)
        saved.update(asOf=profile.get('asOf') or profile.get('observedAt') or prior.get('asOf'),
                     source=profile.get('source') or prior.get('source'),
                     historicalOnly=True,
                     dataStatus='STALE · perfil histórico')
        saved.setdefault('spot', profile.get('underlyingClose', prior.get('spot')))
        saved.setdefault('spotAtObservation', saved['spot'])
        archive[_capture_key(saved)] = saved
    if archive:
        market = {**market, 'lastValidProfiles': sorted(
            archive.values(), key=lambda p: (str(p.get('observedAt') or p.get('asOf') or ''),
                                              str(p.get('expiration') or '')),
        )[-48:]}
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
            if market.get('aggregateExposure'):
                retained['aggregateExposure'] = deepcopy(market['aggregateExposure'])
            if market.get('layers'):
                retained.setdefault('layers', {}).update(deepcopy(market['layers']))
            result.append(retained)
        else:
            # Before a new underlying quote, Yahoo can return a degraded copy
            # of the same chain. Retain the whole dated profile, never fill
            # individual metrics across snapshots.
            if (prior and market.get('source') == prior.get('source') == 'Yahoo Finance public option chain'
                    and market.get('quoteObservedAt') and market['quoteObservedAt'] == prior.get('quoteObservedAt')
                    and market.get('spot') == prior.get('spot')):
                previous_profiles = {(p.get('contractCode'),p.get('expiration')):p for p in prior.get('profiles',[])}
                metrics = ('gammaNet','gammaFlip','ivAtm','callWallOi','putWallOi','maxPain')
                profiles=[]
                for profile in market.get('profiles',[]):
                    saved=previous_profiles.get((profile.get('contractCode'),profile.get('expiration')))
                    if (saved and any(saved.get(k) is not None and profile.get(k) is None for k in metrics)
                            and not any(saved.get(k) is None and profile.get(k) is not None for k in metrics)):
                        profile={**saved,'retainedProfile':True,'asOf':saved.get('asOf') or prior.get('asOf'),
                                 'sourceError':'La nueva descarga perdió métricas con el mismo precio y hora de referencia'}
                    profiles.append(profile)
                market={**market,'profiles':profiles}
            if prior and prior.get('recoveryArchive'):
                market = deepcopy(market)
                market['recoveryArchive'] = deepcopy(prior['recoveryArchive'])
            result.append(retain_displaced_profiles(market, prior))
    for prior in old.values():
        if has_strikes(prior):
            result.extend(retain_chains([{'ticker': prior['ticker']}], [prior]))
    return result
