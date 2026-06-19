"""AutoShortlist - a tiny local web app to track used-car listings on top of Autotrader.

Run:  python3 server.py   (then open http://localhost:8000)

Standard-library only. Serves the static dashboard and a small JSON API, and drives the
local `claude` CLI in a background thread to analyse each car added by URL.
"""

import json
import os
import re
import threading
import uuid
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse

import analyze
import export_xlsx
import geocode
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


# ----------------------------------------------------------------------------- advert id
def _advert_id(url):
    m = re.search(r"/car-details/(\d+)", url)
    return m.group(1) if m else "x-" + uuid.uuid4().hex[:10]


def _is_autotrader(url):
    try:
        host = urlparse(url).netloc.lower()
    except ValueError:
        return False
    return "autotrader.co.uk" in host


# ----------------------------------------------------------------------------- background job
def _run_analysis(car_id, url, relaxed=None):
    result = analyze.analyze_url(url, relaxed=relaxed)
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
            self._send_json({"ok": True, "fields": analyze.FIELDS, "has_geocode": True, "export": True})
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
        m = re.match(r"^/api/cars/([^/]+)/reanalyze$", path)
        if m:
            self._reanalyze(m.group(1))
            return
        m = re.match(r"^/api/cars/([^/]+)/geocode$", path)
        if m:
            self._geocode(m.group(1))
            return
        m = re.match(r"^/api/cars/([^/]+)/relax$", path)
        if m:
            self._relax(m.group(1))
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
        if not _is_autotrader(url):
            self._send_json({"error": "That doesn't look like an autotrader.co.uk URL"}, 400)
            return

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
            cars.append(car)
            _save(cars)

        _start_analysis(car_id, url)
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
