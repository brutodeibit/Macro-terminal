"""Option providers keep their contract universe, timestamps and model intact."""
from datetime import date
from math import isfinite


METRICS = (
    "gammaNet", "gammaFlip", "callWallOi", "putWallOi", "maxPain", "ivAtm",
    "totalOpenInterest", "totalVolume",
)


def numeric(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool) and isfinite(value)


def available(profile, field):
    value = profile.get(field)
    if field == "strikeMap":
        return bool(value)
    return numeric(value) and (value > 0 if field in {"gammaFlip", "ivAtm"} else True)


def maturity(profile, day):
    try:
        days = (date.fromisoformat(profile["expiration"]) - day).days
    except (ValueError, KeyError, TypeError):
        return None
    if days < 0:
        return None
    return 0 if days == 0 else 7 if days <= 7 else 30 if days <= 30 else 90 if days <= 90 else 365


def has_resolved_flip(profile):
    return available(profile, "gammaFlip") or str(profile.get("gammaFlipStatus", "")).startswith(
        "No sign change"
    )


def needs_fallback(market, day):
    profiles = (market or {}).get("profiles", [])
    terms = {maturity(profile, day) for profile in profiles}
    relevant = [p for p in profiles if maturity(p, day) in {0, 7, 30, 90}]
    # Absence of a same-day listing is allowed. Check whether the snapshot
    # covers the standard forward horizons and calculate independent metrics.
    return not {7, 30, 90}.issubset(terms) or any(
        (p.get("oiCoveragePct") or 0) < 100 or (p.get("chainQuality") or {}).get("partialPage")
        or not all(available(p, field) for field in METRICS if field != "gammaFlip")
        or not has_resolved_flip(p)
        for p in relevant
    )


def snapshot_day(market):
    """Return the provider's observation day, not the date the feed was rebuilt."""
    stamp = market.get("asOf") or market.get("quoteObservedAt")
    if not isinstance(stamp, str):
        return None
    try:
        return date.fromisoformat(stamp[:10])
    except ValueError:
        return None


def current_snapshot(market, day):
    observed = snapshot_day(market)
    return observed is not None and observed <= day and (day - observed).days <= 3


def chain_score(market, day):
    # Compare usefulness over distinct maturity buckets, never raw number of
    # strikes (a wider but unpriceable sample would win that comparison).
    scores = {}
    for p in market.get("profiles", []):
        term = maturity(p, day)
        if term is None:
            continue
        score = sum(available(p, field) for field in METRICS if field != "gammaFlip")
        score += has_resolved_flip(p) + available(p, "strikeMap")
        scores[term] = max(score, scores.get(term, 0))
    return sum(scores.values())


def select_chains(candidates, previous, day):
    """Pick a default view; all alternatives can be inspected without merging."""
    chains = [m for m in candidates if m and m.get("profiles")]
    if not chains:
        return None
    # Freshness is a hard prerequisite for the default view. A stale but
    # metric-rich chain remains inspectable as an alternative, not the primary.
    chains.sort(key=lambda m: (current_snapshot(m, day), chain_score(m, day)), reverse=True)
    primary = chains[0]
    alternatives = list(chains[1:])
    if any(needs_fallback(m, day) for m in chains):
        for old in [previous, *(previous or {}).get("alternativeChains", [])]:
            if (not old or not old.get("asOf") or not old.get("profiles")
                    or any(m.get("source") == old.get("source") for m in chains + alternatives)):
                continue
            if not any(maturity(p, day) is not None for p in old["profiles"]):
                continue
            alternatives.append({**old, "retainedChain": True,
                                 "dataStatus": "STALE · última cadena de esta fuente"})
    keys = ("ticker", "source", "sourceUrl", "asOf", "quoteObservedAt", "spot", "profiles",
            "requestedSymbol", "recognizedSymbol",
            "method", "dataStatus", "referenceOnly", "retainedChain", "termStructure")
    return {**primary, "alternativeChains": [
        {key: m[key] for key in keys if key in m} for m in alternatives if m.get("source")
    ]}


def update_provider_counts(options):
    markets = options.get("markets", [])
    profiles = [m for m in markets if m.get("profiles") and not m.get("referenceOnly")]
    status = options.setdefault("providerStatus", {})
    status.update(
        profileMarkets=len(profiles),
        partialChainMarkets=sum(any((p.get("chainQuality") or {}).get("partialPage")
                                    or (p.get("chainQuality") or {}).get("unknownMarketCoverage")
                                    for p in m["profiles"])
                                or "Yahoo Finance public option chain" in str(m.get("source",""))
                                for m in profiles),
        referenceOnlyMarkets=len(markets)-len(profiles),
        retainedMarkets=sum(bool(m.get("retainedChain")) for m in markets),
    )


def spx_aggregate(record):
    """An undated or all-expiry total can never fill an expiry-specific cell."""
    raw = record.get("data") if isinstance(record,dict) else None
    if not isinstance(raw, dict):
        return None
    stamp = raw.get("asOfDate")
    try:
        date.fromisoformat(str(stamp)[:10])
    except ValueError:
        return None
    fields = ("spotPrice", "netGex", "gexFlipPrice", "callWall", "putWall", "maxGammaStrike")
    values = {key: raw[key] for key in fields if numeric(raw.get(key))
              and (key == "netGex" or raw[key] > 0)}
    if not (set(values) - {"spotPrice"}):
        return None
    return {**values, "observedAt": stamp, "source": "SquawkFlow",
            "sourceUrl": "https://squawkflow.com/docs/endpoints",
            "scope": "provider_aggregate", "status": "modeled_by_provider"}
