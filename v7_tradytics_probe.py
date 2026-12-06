"""Isolated, server-side entitlement probe. Never feeds production automatically.
Session cap is deliberately four requests; it is not an account-wide quota tracker.
Do not schedule this probe or publish its responses without redistribution approval.
"""
import os
import time
from datetime import datetime, timezone
import requests

class Probe:
    def __init__(self, key=None, session=None):
        self.key = key if key is not None else os.getenv("TRADYTICS_API_KEY")
        self.session = session or requests.Session()
        self.cache = {}
        self.calls = 0
        self.last_call = None

    def fetch(self, kind, symbol):
        if kind not in ("options/chain", "darkpool/prints") or symbol not in ("SPY", "QQQ"):
            raise ValueError("Probe restricted to SPY/QQQ chains and prints")
        if not self.key:
            return {"status": "not_configured", "data": None}
        cache_key = (kind, symbol)
        if cache_key in self.cache:
            return self.cache[cache_key]
        if self.calls >= 4:
            return {"status": "session_budget_exhausted", "data": None}
        now = time.monotonic()
        if self.last_call is not None and now-self.last_call < 13:
            return {"status": "rate_limited_locally", "data": None}
        self.calls += 1
        self.last_call = now
        captured = datetime.now(timezone.utc).isoformat()
        try:
            response = self.session.get("https://tradytics.com/api/public/v1/"+kind,
                params={"symbol": symbol, "apiKey": self.key}, timeout=20)
            if response.status_code in (401,403):
                return {"status": "unauthorized", "data": None}
            if response.status_code == 429:
                return {"status": "provider_rate_limited", "data": None}
            if response.status_code != 200:
                return {"status": "provider_error", "data": None}
            payload = response.json()
            if not isinstance(payload,dict) or not isinstance(payload.get("data"),list):
                return {"status": "invalid_payload", "data": None}
        except (requests.RequestException, ValueError):
            # Never log exception URLs: authentication is carried in query params.
            return {"status": "request_failed", "data": None}
        result={"status": "received" if payload["data"] else "empty", "data": payload["data"],
                "fetchedAt": captured, "observedAt": None, "latency": "unverified",
                "symbol": symbol, "source": "Tradytics", "next_cursor": payload.get("next_cursor"),
                "coverage": "partial" if payload.get("next_cursor") else "unverified"}
        self.cache[cache_key]=result
        return result
