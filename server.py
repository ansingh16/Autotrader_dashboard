"""AutoShortlist - a tiny local web app to track used-car listings on top of Autotrader.

Run:  python3 server.py   (then open http://localhost:8000)

Standard-library only. Serves the static dashboard and a small JSON API, and drives the
local `claude` CLI in a background thread to analyse each car added by URL.
"""

import base64
import binascii
import hashlib
import json
import os
import re
import threading
import uuid
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse

import analyze
import dealer_check
import export_xlsx
import geocode
import history_check
import plate_ocr
import reliability
import share

HERE = os.path.dirname(os.path.abspath(__file__))
STATIC_DIR = os.path.join(HERE, "static")
CARS_PATH = os.path.join(HERE, "cars.json")
PORT = int(os.environ.get("PORT", "8000"))

_lock = threading.Lock()  # guards all cars.json read-modify-write

CONTENT_TYPES = {
    ".html": "text/html; charset=utf-8",
    ".js": "application/javascript; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".json": "application/json; charset=utf-8",
}


# ----------------------------------------------------------------------------- storage
def _load():
    try:
        with open(CARS_PATH, "r", encoding="utf-8") as f:
            return json.load(f)
    except (OSError, json.JSONDecodeError):
        return []


def _save(cars):
    tmp = CARS_PATH + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(cars, f, indent=2, ensure_ascii=False)
    os.replace(tmp, CARS_PATH)


def _update_car(car_id, changes):
    """Merge `changes` into the car with id == car_id under the lock. Returns the car or None."""
    with _lock:
        cars = _load()
        for car in cars:
            if car["id"] == car_id:
                car.update(changes)
                _save(cars)
                return car
        return None


# ----------------------------------------------------------------------------- sources
# Listing sources the tracker accepts. "score" is the finance-broker fundability we assign a car
# from that source WITHOUT running a dealer check: the vetted aggregators pre-screen their dealers
# (AA Cars Standards, heycar/Motors curation) and the retailers sell their own stock, so a broker
# funds them readily. Autotrader lists mixed independents, so its cars still need the dealer check
# (score None → left blank until /api/dealercheck runs).
SOURCES = {
    "autotrader.co.uk": {"label": "Autotrader", "score": None},
    "zuto.com":         {"label": "Zuto (verified)", "score": 10},
    "theaa.com":        {"label": "AA Cars",    "score": 9},
    "heycar.com":       {"label": "heycar",     "score": 9},
    "heycar.co.uk":     {"label": "heycar",     "score": 9},
    "cinch.co.uk":      {"label": "cinch",      "score": 10},
    "motors.co.uk":     {"label": "Motors",     "score": 9},
    "motorpoint.co.uk": {"label": "Motorpoint", "score": 10},
}


def _source_for(url):
    """Return (host_key, meta) for a supported listing URL, else (None, None)."""
    try:
        host = urlparse(url).netloc.lower().split(":")[0]
    except ValueError:
        return None, None
    if host.startswith("www."):
        host = host[4:]
    for key, meta in SOURCES.items():
        if host == key or host.endswith("." + key):
            return key, meta
    return None, None


# ----------------------------------------------------------------------------- advert id
def _advert_id(url):
    for pat in (r"/car-details/(\d+)", r"/cardetails/([\w-]+)", r"/vehicle/([\w-]+)",
                r"/car/([\w-]+)", r"/listing/([\w-]+)"):
        m = re.search(pat, url)
        if m:
            return m.group(1)
    # Fallback: a stable short hash of the path (query stripped) so re-pastes still dedupe.
    base = url.split("?", 1)[0].rstrip("/")
    return "u-" + hashlib.sha1(base.encode("utf-8")).hexdigest()[:12]


def _zuto_underlying_url(url):
    """Decode a Zuto listing link to the underlying (fetchable) marketplace URL, or None.

    Zuto's own listing pages are login-walled, but the id in the path is base64 of
    "<source><advert-id>" (e.g. ".../search/details/YXV0b3RyYWRlcjIwMjYwNTI1MjY4MTQ3Mg/" decodes
    to "autotrader202605252681472"). We rewrite that to the readable Autotrader advert URL.
    """
    m = re.search(r"/details/([A-Za-z0-9_\-]+)", url)
    if not m:
        return None
    seg = m.group(1)
    try:
        decoded = base64.urlsafe_b64decode(seg + "=" * (-len(seg) % 4)).decode("utf-8", "replace")
    except (binascii.Error, ValueError):
        return None
    am = re.match(r"autotrader(\d+)$", decoded.strip())
    if am:
        return "https://www.autotrader.co.uk/car-details/" + am.group(1)
    return None  # unknown underlying source (Zuto page is gated, so we can't read it)


def _resolve_listing(url):
    """Return (fetch_url, source_meta) for a pasted link, or (None, None) if unsupported.

    Zuto links are rewritten to the underlying Autotrader URL (which is fetchable) while still
    credited to Zuto as the verified/fundable source; everything else passes through unchanged.
    """
    key, meta = _source_for(url)
    if meta is None:
        return None, None
    if key == "zuto.com":
        fetch = _zuto_underlying_url(url)
        return (fetch, meta) if fetch else (None, None)
    return url, meta


# ----------------------------------------------------------------------------- background job
def _run_analysis(car_id, url, relaxed=None):
    with _lock:
        cars = _load()
        car = next((c for c in cars if c["id"] == car_id), None)
    known = (car or {}).get("known_facts", "")
    history = (car or {}).get("history") or None
    result = analyze.analyze_url(url, relaxed=relaxed, known_facts=known, history=history)
    if result.get("status") == "done":
        lat, lng = geocode.geocode_uk(
            postcode=result.get("dealer_postcode", ""),
            address=result.get("dealer_address", ""),
            town=result.get("location", ""),
        )
        result["lat"] = lat
        result["lng"] = lng
    _update_car(car_id, result)


def _start_analysis(car_id, url, relaxed=None):
    threading.Thread(target=_run_analysis, args=(car_id, url, relaxed), daemon=True).start()


def _acquire_history(car_id, url):
    """Best-effort: read the plate from the advert photos (if not known) and look up the vehicle
    history on Total Car Check, storing both. Returns True if usable history was stored.

    Cheap when there's nothing to read: non-Autotrader listings have no atcdn photos, so the plate
    step returns immediately WITHOUT a Claude call, and history is skipped.
    """
    with _lock:
        cars = _load()
        car = next((c for c in cars if c["id"] == car_id), None)
    if car is None:
        return False
    reg = str(car.get("reg") or "").strip()
    if not reg and not (car.get("history") or {}).get("summary"):
        pr = plate_ocr.read_plate(url)
        reg = str(pr.get("reg") or "").strip()
        _update_car(car_id, {
            "reg": reg,
            "reg_confidence": pr.get("reg_confidence", ""),
            "reg_note": pr.get("reg_note", ""),
        })
    if not reg:
        return False
    history = history_check.check_history(reg)
    _update_car(car_id, {"history": history})
    return not history.get("error")


def _run_intake(car_id, url, relaxed=None):
    """Full first-pass intake for a newly added car: gather the plate + vehicle history, THEN run
    the analysis so the history feeds the decision (one analysis, not two)."""
    _acquire_history(car_id, url)
    _run_analysis(car_id, url, relaxed)


def _start_intake(car_id, url):
    threading.Thread(target=_run_intake, args=(car_id, url), daemon=True).start()


def _run_history_batch(car_ids):
    """Sequentially run the plate+history intake and re-analysis for each car id (background)."""
    for cid in car_ids:
        with _lock:
            cars = _load()
            car = next((c for c in cars if c["id"] == cid), None)
        if car is None:
            continue
        _update_car(cid, {"status": "analyzing", "error": None})
        try:
            _run_intake(cid, car.get("url", ""))
        except Exception as e:  # never leave a car stuck as "analyzing"
            _update_car(cid, {"status": "done", "error": "history batch: " + str(e)[:200]})


# ----------------------------------------------------------------------------- HTTP handler
class Handler(BaseHTTPRequestHandler):
    server_version = "AutoShortlist/1.0"

    def log_message(self, fmt, *args):  # quieter logging
        print("[%s] %s" % (datetime.now().strftime("%H:%M:%S"), fmt % args))

    # -- helpers
    def _send_json(self, obj, status=200):
        body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _read_body(self):
        length = int(self.headers.get("Content-Length", 0) or 0)
        if not length:
            return {}
        try:
            return json.loads(self.rfile.read(length).decode("utf-8"))
        except (ValueError, UnicodeDecodeError):
            return {}

    def _serve_static(self, path):
        if path == "/" or path == "":
            path = "/index.html"
        # map "/" -> static/index.html, "/app.js" -> static/app.js, "/static/x" -> static/x
        rel = path[len("/static/"):] if path.startswith("/static/") else path.lstrip("/")
        full = os.path.normpath(os.path.join(STATIC_DIR, rel))
        if not full.startswith(STATIC_DIR) or not os.path.isfile(full):
            self.send_error(404, "Not found")
            return
        ext = os.path.splitext(full)[1]
        with open(full, "rb") as f:
            data = f.read()
        self.send_response(200)
        self.send_header("Content-Type", CONTENT_TYPES.get(ext, "application/octet-stream"))
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    # -- routes
    def do_GET(self):
        path = urlparse(self.path).path
        if path == "/api/cars":
            with _lock:
                self._send_json(_load())
            return
        if path == "/api/health":
            # The frontend uses this to detect a stale (un-restarted) server build.
            self._send_json({
                "ok": True, "fields": analyze.FIELDS,
                "has_geocode": True, "export": True, "reliability": True,
                "finance": True,
            })
            return
        if path == "/api/export.xlsx":
            with _lock:
                cars = _load()
            data = export_xlsx.build_xlsx(cars)
            self.send_response(200)
            self.send_header(
                "Content-Type",
                "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            )
            self.send_header(
                "Content-Disposition", 'attachment; filename="%s"' % export_xlsx.filename()
            )
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)
            return
        if path == "/api/share.html":
            with _lock:
                cars = _load()
            data = share.build_html(cars).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header(
                "Content-Disposition", 'attachment; filename="autoshortlist-dashboard.html"'
            )
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)
            return
        self._serve_static(path)

    def do_POST(self):
        path = urlparse(self.path).path
        if path == "/api/cars":
            self._add_car()
            return
        if path == "/api/reliability":
            self._score_reliability()
            return
        if path == "/api/dealercheck":
            self._check_dealers()
            return
        if path == "/api/history-all":
            self._history_all()
            return
        m = re.match(r"^/api/cars/([^/]+)/reanalyze$", path)
        if m:
            self._reanalyze(m.group(1))
            return
        m = re.match(r"^/api/cars/([^/]+)/geocode$", path)
        if m:
            self._geocode(m.group(1))
            return
        m = re.match(r"^/api/cars/([^/]+)/plate$", path)
        if m:
            self._read_plate(m.group(1))
            return
        m = re.match(r"^/api/cars/([^/]+)/history$", path)
        if m:
            self._check_history(m.group(1))
            return
        m = re.match(r"^/api/cars/([^/]+)/relax$", path)
        if m:
            self._relax(m.group(1))
            return
        m = re.match(r"^/api/cars/([^/]+)/facts$", path)
        if m:
            self._set_facts(m.group(1))
            return
        self.send_error(404, "Not found")

    def do_PATCH(self):
        path = urlparse(self.path).path
        m = re.match(r"^/api/cars/([^/]+)$", path)
        if m:
            self._patch_car(m.group(1))
            return
        self.send_error(404, "Not found")

    def do_DELETE(self):
        path = urlparse(self.path).path
        m = re.match(r"^/api/cars/([^/]+)$", path)
        if m:
            self._delete_car(m.group(1))
            return
        self.send_error(404, "Not found")

    # -- handlers
    def _add_car(self):
        body = self._read_body()
        url = (body.get("url") or "").strip()
        if not url:
            self._send_json({"error": "No URL provided"}, 400)
            return
        fetch_url, src_meta = _resolve_listing(url)
        if src_meta is None:
            self._send_json({"error": "Unsupported or unreadable link. Paste a listing from "
                                      "Autotrader, AA Cars, heycar, cinch, Motors, Motorpoint, "
                                      "or a Zuto share link."}, 400)
            return
        # Zuto links are rewritten to the readable Autotrader page; store the normalised URL so
        # analysis fetches it and the "advert" link opens something viewable.
        url = fetch_url

        car_id = _advert_id(url)
        with _lock:
            cars = _load()
            if any(c["id"] == car_id for c in cars):
                self._send_json({"error": "That car is already in your list"}, 409)
                return
            car = {
                "id": car_id,
                "url": url,
                "status": "analyzing",
                "added_at": datetime.now().isoformat(timespec="seconds"),
                "error": None,
                "priority": "Medium",
                "notes": "",
            }
            for key in analyze.FIELDS:
                car.setdefault(key, [] if key in ("watch_out", "criteria_flags") else "")
            car["lat"] = None
            car["lng"] = None
            car["known_facts"] = ""
            # Dealer finance-broker fundability (also settable by /api/dealercheck; kept out of
            # analyze.FIELDS so a re-analyze never wipes it). A car from a pre-vetted source is
            # marked fundable up front, so it needs no dealer check.
            car["finance_source"] = src_meta["label"]
            if src_meta.get("score"):
                car["finance_score"] = src_meta["score"]
                car["finance_broker"] = "Likely"
                car["finance_summary"] = (
                    src_meta["label"] + " pre-vets its sellers, so a finance broker "
                    "(Zuto / CarFinance247) funds a purchase from here readily."
                )
            else:
                car["finance_score"] = ""
                car["finance_broker"] = ""
                car["finance_summary"] = ""
            # Registration read from the advert photos on demand (see /api/cars/{id}/plate);
            # kept out of analyze.FIELDS so a re-analyze never clears it.
            car["reg"] = ""
            car["reg_confidence"] = ""
            car["reg_note"] = ""
            car["history"] = {}  # Total Car Check lookup (see /api/cars/{id}/history)
            cars.append(car)
            _save(cars)

        _start_intake(car_id, url)  # analysis + auto plate/history in the background
        self._send_json(car, 201)

    def _reanalyze(self, car_id):
        car = _update_car(car_id, {"status": "analyzing", "error": None})
        if car is None:
            self._send_json({"error": "Not found"}, 404)
            return
        _start_analysis(car_id, car["url"])
        self._send_json(car)

    def _relax(self, car_id):
        """Re-evaluate the car with its currently-failed hard criteria relaxed to soft."""
        with _lock:
            cars = _load()
            car = next((c for c in cars if c["id"] == car_id), None)
        if car is None:
            self._send_json({"error": "Not found"}, 404)
            return
        flags = [f for f in (car.get("criteria_flags") or []) if str(f).strip()]
        if not flags:
            self._send_json({"error": "This car has no failed criteria to relax"}, 400)
            return
        _update_car(car_id, {"status": "analyzing", "error": None})
        _start_analysis(car_id, car["url"], relaxed=flags)
        self._send_json({"ok": True, "relaxed_flags": flags})

    def _set_facts(self, car_id):
        """Store buyer-confirmed facts (overrides/missing info) and re-evaluate using them."""
        body = self._read_body()
        facts = str(body.get("facts", "")).strip()
        car = _update_car(car_id, {"known_facts": facts, "status": "analyzing", "error": None})
        if car is None:
            self._send_json({"error": "Not found"}, 404)
            return
        _start_analysis(car_id, car["url"])  # _run_analysis re-reads known_facts from storage
        self._send_json({"ok": True})

    def _score_reliability(self):
        """Re-rate every analysed car for engine/mechanical reliability in one Claude call.

        Runs synchronously (one cheap, web-free session) so the caller gets the result back;
        ThreadingHTTPServer keeps other requests responsive meanwhile.
        """
        with _lock:
            cars = _load()
        try:
            scores = reliability.score_cars(cars)
        except RuntimeError as e:
            self._send_json({"error": str(e)}, 502)
            return
        if not scores:
            self._send_json({"error": "No analysed cars to score yet"}, 400)
            return
        for cid, val in scores.items():
            _update_car(cid, {
                "reliability_score": val.get("score", ""),
                "reliability_summary": val.get("summary", ""),
            })
        self._send_json({"ok": True, "scored": len(scores)})

    def _check_dealers(self):
        """Research every dealer's reputation + finance-broker (Zuto/CarFinance247) fundability.

        One Claude call (web-enabled, dealers deduplicated) so all dealers are rated on one scale.
        Synchronous, like reliability scoring — the caller gets the result back.
        """
        with _lock:
            cars = _load()
        try:
            results = dealer_check.check_dealers(cars)
        except RuntimeError as e:
            self._send_json({"error": str(e)}, 502)
            return
        if not results:
            self._send_json({"error": "No analysed cars to check yet"}, 400)
            return
        for cid, val in results.items():
            _update_car(cid, {
                "finance_score": val.get("finance_score", ""),
                "finance_broker": val.get("finance_broker", ""),
                "finance_summary": val.get("finance_summary", ""),
            })
        self._send_json({"ok": True, "checked": len(results)})

    def _geocode(self, car_id):
        """Re-geocode from the already-stored address (no Claude re-run)."""
        with _lock:
            cars = _load()
            car = next((c for c in cars if c["id"] == car_id), None)
        if car is None:
            self._send_json({"error": "Not found"}, 404)
            return

        def job():
            lat, lng = geocode.geocode_uk(
                postcode=car.get("dealer_postcode", ""),
                address=car.get("dealer_address", ""),
                town=car.get("location", ""),
            )
            _update_car(car_id, {"lat": lat, "lng": lng})

        threading.Thread(target=job, daemon=True).start()
        self._send_json({"ok": True})

    def _read_plate(self, car_id):
        """Read the car's number plate from its advert photos (one vision Claude call).

        Synchronous, like reliability/dealercheck — the caller gets the reg back. Many dealers
        blur plates, so an empty reg with an explanatory note is a normal (not error) result.
        """
        with _lock:
            cars = _load()
            car = next((c for c in cars if c["id"] == car_id), None)
        if car is None:
            self._send_json({"error": "Not found"}, 404)
            return
        result = plate_ocr.read_plate(car.get("url", ""))
        _update_car(car_id, {
            "reg": result.get("reg", ""),
            "reg_confidence": result.get("reg_confidence", ""),
            "reg_note": result.get("reg_note", ""),
        })
        self._send_json({"ok": True, **result})

    def _history_all(self):
        """Kick off a background batch that reads the plate + Total Car Check history for every
        analysed car that doesn't have it yet, then re-scores each with that history."""
        with _lock:
            cars = _load()
        targets = [c["id"] for c in cars
                   if c.get("status") == "done" and c.get("id")
                   and not (c.get("history") or {}).get("summary")]
        if not targets:
            self._send_json({"ok": True, "queued": 0,
                             "note": "Every analysed car already has a history check."})
            return
        threading.Thread(target=_run_history_batch, args=(targets,), daemon=True).start()
        self._send_json({"ok": True, "queued": len(targets)})

    def _check_history(self, car_id):
        """Look up the car's history on Total Car Check by its plate (reading the plate first if
        we don't have it yet). Synchronous; returns the history to the caller."""
        with _lock:
            cars = _load()
            car = next((c for c in cars if c["id"] == car_id), None)
        if car is None:
            self._send_json({"error": "Not found"}, 404)
            return
        reg = str(car.get("reg") or "").strip()
        if not reg:
            # No plate yet — try to read it from the advert photos first.
            pr = plate_ocr.read_plate(car.get("url", ""))
            reg = str(pr.get("reg") or "").strip()
            _update_car(car_id, {
                "reg": reg,
                "reg_confidence": pr.get("reg_confidence", ""),
                "reg_note": pr.get("reg_note", ""),
            })
            if not reg:
                self._send_json({"ok": False, "reg": "",
                                 "note": "Couldn't read a plate from the advert (" +
                                         (pr.get("reg_note") or "not legible") +
                                         "), so there's nothing to look up."})
                return
        history = history_check.check_history(reg)
        _update_car(car_id, {"history": history})
        # Fold the history into the decision: re-run the analysis with it as authoritative facts,
        # so criteria_flags / fit / priority / reliability reflect mileage genuineness, tax, MOT.
        reevaluating = not history.get("error")
        if reevaluating:
            _update_car(car_id, {"status": "analyzing", "error": None})
            _start_analysis(car_id, car["url"])  # _run_analysis re-reads history from storage
        self._send_json({"ok": True, "reg": reg, "history": history, "reevaluating": reevaluating})

    def _patch_car(self, car_id):
        body = self._read_body()
        changes = {}
        if "priority" in body and body["priority"] in ("High", "Medium", "Low", "Skip"):
            changes["priority"] = body["priority"]
        if "notes" in body:
            changes["notes"] = str(body["notes"])
        if not changes:
            self._send_json({"error": "Nothing to update"}, 400)
            return
        car = _update_car(car_id, changes)
        if car is None:
            self._send_json({"error": "Not found"}, 404)
            return
        self._send_json(car)

    def _delete_car(self, car_id):
        with _lock:
            cars = _load()
            new = [c for c in cars if c["id"] != car_id]
            if len(new) == len(cars):
                self._send_json({"error": "Not found"}, 404)
                return
            _save(new)
        self._send_json({"ok": True})


def main():
    if not os.path.exists(CARS_PATH):
        _save([])
    server = ThreadingHTTPServer(("127.0.0.1", PORT), Handler)
    print("AutoShortlist running at http://localhost:%d  (Ctrl-C to stop)" % PORT)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nStopping.")
        server.shutdown()


if __name__ == "__main__":
    main()
