"""Small The Odds API v4 client. Never logs the API key."""
import math
import time

import requests

import config


class OddsApiError(Exception):
    pass


def region_equivalents(bookmakers=None, regions=None):
    """Cost multiplier: regions, or ceil(books / 10) when bookmakers= is used."""
    if bookmakers:
        return max(1, math.ceil(len(bookmakers) / 10))
    return len(regions or [])


class OddsApi:
    def __init__(self, api_key, session=None, timeout=60):
        if not api_key:
            raise OddsApiError("ODDS_API_KEY is not set")
        self._key = api_key
        self.session = session or requests.Session()
        self.timeout = timeout
        self.credits_spent = 0
        self.calls = []
        self.last_used = None
        self.last_remaining = None

    def _get(self, path, params, label):
        params = dict(params)
        params["apiKey"] = self._key
        url = config.API_BASE + path
        last_err = None
        for attempt in range(3):
            try:
                resp = self.session.get(url, params=params, timeout=self.timeout,
                                        headers={"Accept": "application/json"})
            except requests.RequestException as e:
                last_err = f"network error: {type(e).__name__}"
                time.sleep(2 * (attempt + 1))
                continue
            if resp.status_code in (429, 500, 502, 503, 504) and attempt < 2:
                last_err = f"HTTP {resp.status_code}"
                time.sleep(3 * (attempt + 1))
                continue
            h = {k.lower(): v for k, v in resp.headers.items()}
            used = h.get("x-requests-used")
            remaining = h.get("x-requests-remaining")
            last = h.get("x-requests-last")
            if used is not None:
                self.last_used = used
            if remaining is not None:
                self.last_remaining = remaining
            try:
                cost = int(float(last)) if last is not None else 0
            except ValueError:
                cost = 0
            self.credits_spent += cost
            self.calls.append((label, resp.status_code, cost))
            print(f"  {label}: HTTP {resp.status_code} | x-requests-last={last} "
                  f"x-requests-used={used} x-requests-remaining={remaining}")
            if resp.status_code != 200:
                # Body can contain an error message but never the key.
                raise OddsApiError(f"{label}: HTTP {resp.status_code} {resp.text[:200]}")
            return resp.json()
        raise OddsApiError(f"{label}: failed after retries ({last_err})")

    def events(self):
        """Free list of in-play and pre-match events."""
        return self._get(f"/sports/{config.SPORT_KEY}/events",
                         {"dateFormat": config.DATE_FORMAT}, "events (free)")

    def _book_params(self, bookmakers):
        if bookmakers:
            return {"bookmakers": ",".join(bookmakers)}
        return {"regions": ",".join(config.REGIONS)}

    def event_props(self, event_id):
        """Props for one game. The API takes at most MAX_BOOKMAKERS_PER_CALL books
        per call, so a longer list is split into chunks (same credits: each 10
        books costs 1 region either way) and the bookmakers are merged back in
        config order."""
        base = {
            "markets": ",".join(config.PROPS_MARKETS),
            "oddsFormat": config.ODDS_FORMAT,
            "dateFormat": config.DATE_FORMAT,
            "includeLinks": "true",
            "includeSids": "true",
        }
        books = config.PROPS_BOOKMAKERS
        if not books:
            params = dict(base, **self._book_params(None))
            return self._get(f"/sports/{config.SPORT_KEY}/events/{event_id}/odds", params,
                             f"props {event_id[:8]}")
        n = config.MAX_BOOKMAKERS_PER_CALL
        chunks = [books[i:i + n] for i in range(0, len(books), n)]
        merged = None
        for i, chunk in enumerate(chunks, 1):
            params = dict(base, bookmakers=",".join(chunk))
            label = f"props {event_id[:8]}" + (f" ({i}/{len(chunks)})" if len(chunks) > 1 else "")
            data = self._get(f"/sports/{config.SPORT_KEY}/events/{event_id}/odds", params, label)
            if merged is None:
                merged = dict(data)
                merged["bookmakers"] = list(data.get("bookmakers") or [])
            else:
                merged["bookmakers"].extend(data.get("bookmakers") or [])
        order = {b: i for i, b in enumerate(books)}
        merged["bookmakers"].sort(key=lambda b: order.get(b.get("key"), len(order)))
        return merged

    def game_odds(self):
        """One bulk call for h2h, spreads and totals across the whole slate."""
        params = {
            "markets": ",".join(config.GAME_MARKETS),
            "oddsFormat": config.ODDS_FORMAT,
            "dateFormat": config.DATE_FORMAT,
            "includeLinks": "true",
            "includeSids": "true",
        }
        params.update(self._book_params(config.GAME_BOOKMAKERS))
        return self._get(f"/sports/{config.SPORT_KEY}/odds", params, "game odds (bulk)")
