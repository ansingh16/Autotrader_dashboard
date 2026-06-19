"""Deterministic UK geocoding for dealer locations (no API key, stdlib only).

geocode_uk(postcode, address, town) -> (lat, lng) or (None, None)

Strategy:
  1. If a full UK postcode is present (in postcode/address/town) -> postcodes.io (most
     reliable for UK), with an outcode fallback (e.g. "NN8").
  2. Otherwise free-text the address, then just the town, through Nominatim (OpenStreetMap).

We never ask the LLM for coordinates (they hallucinate). Nominatim calls are throttled to
honour its <=1 req/sec usage policy; results are cached in-process.
"""

import json
import re
import threading
import time
import urllib.parse
import urllib.request

UA = "AutoShortlist/1.0 (personal used-car shortlist tool)"
_NOMINATIM_MIN_INTERVAL = 1.1  # seconds between Nominatim calls (usage policy)
_throttle_lock = threading.Lock()
_last_nominatim = [0.0]
_cache = {}
_cache_lock = threading.Lock()

# UK postcode: outcode (e.g. NN8, SW1A) + incode (e.g. 4LG)
_POSTCODE_RE = re.compile(r"\b([A-Z]{1,2}\d[A-Z\d]?)\s*(\d[A-Z]{2})\b", re.IGNORECASE)


def _get_json(url, attempts=3):
    """GET + parse JSON with a few retries for transient network failures."""
    last = None
    for i in range(attempts):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": UA})
            with urllib.request.urlopen(req, timeout=15) as resp:
                return json.loads(resp.read().decode("utf-8"))
        except Exception as exc:  # URLError, timeout, HTTPError, JSON errors
            last = exc
            time.sleep(0.6 * (i + 1))
    raise last if last else RuntimeError("request failed")


def _find_postcode(*texts):
    """Return (full_postcode, outcode) from the first text containing one, else (None, None)."""
    for t in texts:
        if not t:
            continue
        m = _POSTCODE_RE.search(t)
        if m:
            return (m.group(1) + " " + m.group(2)).upper(), m.group(1).upper()
    return None, None


def _postcodes_io(full_postcode, outcode):
    base = "https://api.postcodes.io/"
    try:
        d = _get_json(base + "postcodes/" + urllib.parse.quote(full_postcode))
        r = d.get("result")
        if r and r.get("latitude") is not None:
            return float(r["latitude"]), float(r["longitude"])
    except Exception:
        pass
    if outcode:
        try:
            d = _get_json(base + "outcodes/" + urllib.parse.quote(outcode))
            r = d.get("result")
            if r and r.get("latitude") is not None:
                return float(r["latitude"]), float(r["longitude"])
        except Exception:
            pass
    return None


def _nominatim(query):
    if not query or not query.strip():
        return None
    with _throttle_lock:
        wait = _NOMINATIM_MIN_INTERVAL - (time.time() - _last_nominatim[0])
        if wait > 0:
            time.sleep(wait)
        _last_nominatim[0] = time.time()
    try:
        url = "https://nominatim.openstreetmap.org/search?" + urllib.parse.urlencode(
            {"q": query, "format": "json", "limit": 1, "countrycodes": "gb"}
        )
        d = _get_json(url)
        if d:
            return float(d[0]["lat"]), float(d[0]["lon"])
    except Exception:
        pass
    return None


def _town_queries(address, town):
    """Build a de-duplicated list of progressively looser place queries to try."""
    queries = []

    def add(q):
        q = (q or "").strip().strip(",")
        if q and q not in queries:
            queries.append(q)

    # Full address, then its last 2-3 comma segments (drops the business name / house no.)
    if address:
        add(address)
        parts = [p.strip() for p in address.split(",") if p.strip()]
        if len(parts) >= 2:
            add(", ".join(parts[-3:]))
            add(", ".join(parts[-2:]))
            add(parts[-1])
    # The town/location field and its first segment, with country hints
    if town:
        add(town)
        first = town.split(",")[0].strip()
        add(first)
        add(first + ", UK")
    return queries


def geocode_uk(postcode="", address="", town=""):
    key = "|".join([postcode or "", address or "", town or ""])
    with _cache_lock:
        if key in _cache:
            cached = _cache[key]
            if cached[0] is not None:   # only trust successful results from cache
                return cached

    result = (None, None)
    full, outcode = _find_postcode(postcode, address, town)
    if full:
        r = _postcodes_io(full, outcode)
        if r:
            result = r
    if result[0] is None:
        for q in _town_queries(address, town):
            r = _nominatim(q)
            if r:
                result = r
                break

    with _cache_lock:
        _cache[key] = result
    return result


if __name__ == "__main__":
    import sys
    print(geocode_uk(*(sys.argv[1:] + ["", "", ""])[:3]))
