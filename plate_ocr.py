"""Read a car's number plate from its advert photos using a local vision Claude call.

WebFetch (used by analyze.py) reads a page's *text*, not its image pixels, so it cannot read a
number plate. Instead we:
  1. pull the gallery image URLs out of the listing HTML server-side (no Claude call),
  2. download a few of them to a temp dir,
  3. run ONE `claude -p --allowedTools Read` call that *views* the photos and returns the UK
     registration if it is legible.

Many dealers blur/obscure plates, so an empty result is normal and expected. Currently only
Autotrader-hosted photos (m.atcdn.co.uk) are supported; other marketplaces return an empty result
with a note.

read_plate(listing_url) -> {"reg": str, "reg_confidence": "high|low|", "reg_note": str}
"""

import json
import os
import re
import subprocess
import tempfile
import urllib.request

from analyze import _extract_json_object

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/120 Safari/537.36")
REFERER = "https://www.autotrader.co.uk/"

# Rough current-format UK plate, e.g. "CF19 NNT" (AA00 AAA). Older formats vary; this just
# drives the confidence flag, it does not reject a read.
_UK_PLATE = re.compile(r"^[A-Z]{2}[0-9]{2}\s?[A-Z]{3}$")

PLATE_PROMPT = (
    "The files listed below are photos from ONE used-car advert (front, rear and side views of "
    "the same car). Use the Read tool to view each one. Read the car's UK number plate if it is "
    "legible in any photo (usually the front or rear plate). UK plates look like 'AB12 CDE'. If "
    "the plate is blurred, pixelated, digitally covered, cropped out or otherwise not legible in "
    "every photo, treat it as NOT found (do NOT guess).\n"
    "Reply with ONLY a JSON object (no prose): "
    "{\"reg\": \"<the plate, or empty string>\", \"confidence\": \"high|low\", "
    "\"note\": \"<short note e.g. 'rear plate clear' or 'plates blurred'>\"}.\n"
    "Files (in the current directory):\n"
)


def _gallery_image_urls(listing_url):
    """Return this listing's own gallery image URLs (Autotrader/atcdn), largeish size."""
    try:
        req = urllib.request.Request(listing_url, headers={"User-Agent": UA})
        with urllib.request.urlopen(req, timeout=25) as r:
            html = r.read().decode("utf-8", "replace")
    except Exception:
        return []
    found = re.findall(r"https://m\.atcdn\.co\.uk/a/media/w(\d+)/([a-f0-9]{16,})\.jpg", html)
    # The car's own gallery images are offered at small lazy-load sizes (w340/w480); unrelated
    # thumbnails for other cars on the page only appear at w600+. Prefer the small-size hashes.
    ordered = []
    seen = set()
    for w, h in found:
        if int(w) <= 480 and h not in seen:
            seen.add(h)
            ordered.append(h)
    if not ordered:  # markup changed: fall back to first unique hashes in document order
        for w, h in found:
            if h not in seen:
                seen.add(h)
                ordered.append(h)
    return ["https://m.atcdn.co.uk/a/media/w800/%s.jpg" % h for h in ordered]


def _download(urls, dest, limit=7):
    paths = []
    for i, u in enumerate(urls[:limit]):
        p = os.path.join(dest, "img%02d.jpg" % i)
        try:
            req = urllib.request.Request(u, headers={"User-Agent": UA, "Referer": REFERER})
            with urllib.request.urlopen(req, timeout=25) as r:
                data = r.read()
            if len(data) < 2000:  # empty/placeholder
                continue
            with open(p, "wb") as f:
                f.write(data)
            paths.append(os.path.basename(p))
        except Exception:
            continue
    return paths


def _empty(note):
    return {"reg": "", "reg_confidence": "", "reg_note": note}


def read_plate(listing_url):
    """Read the number plate from the advert photos. Never raises; returns a result dict."""
    urls = _gallery_image_urls(listing_url)
    if not urls:
        return _empty("No advert photos found (plate reading currently supports Autotrader/Zuto "
                      "listings only).")

    with tempfile.TemporaryDirectory(prefix="plate_") as dest:
        files = _download(urls, dest)
        if not files:
            return _empty("Could not download the advert photos.")
        prompt = PLATE_PROMPT + "\n".join("- " + f for f in files)
        cmd = ["claude", "-p", prompt, "--output-format", "json", "--allowedTools", "Read"]
        try:
            proc = subprocess.run(cmd, capture_output=True, text=True, timeout=180, cwd=dest)
        except FileNotFoundError:
            return _empty("claude CLI not found on PATH")
        except subprocess.TimeoutExpired:
            return _empty("Plate reading timed out")

    if proc.returncode != 0:
        msg = (proc.stderr or proc.stdout or "unknown error").strip()
        try:
            env = json.loads((proc.stdout or "").strip())
            if isinstance(env, dict) and env.get("result"):
                if env.get("api_error_status") == 429:
                    return _empty("Claude usage limit reached")
                msg = str(env["result"]).strip()
        except json.JSONDecodeError:
            pass
        return _empty("claude error: " + msg[:200])

    model_text = proc.stdout.strip()
    try:
        env = json.loads(model_text)
        if isinstance(env, dict):
            if env.get("is_error"):
                return _empty(str(env.get("result", "claude reported an error"))[:200])
            model_text = env.get("result", model_text)
    except json.JSONDecodeError:
        pass

    data = _extract_json_object(model_text)
    if not isinstance(data, dict):
        return _empty("Could not parse plate result")

    reg = re.sub(r"\s+", " ", str(data.get("reg") or "").strip().upper())
    if reg in ("NONE", "N/A", "UNKNOWN"):
        reg = ""
    note = str(data.get("note") or "").strip()
    conf = str(data.get("confidence") or "").strip().lower()
    if reg:
        # Normalise to "AA00 AAA" spacing when it matches the common format.
        compact = reg.replace(" ", "")
        if re.match(r"^[A-Z]{2}[0-9]{2}[A-Z]{3}$", compact):
            reg = compact[:4] + " " + compact[4:]
        if conf not in ("high", "low"):
            conf = "high" if _UK_PLATE.match(reg) else "low"
        return {"reg": reg, "reg_confidence": conf, "reg_note": note or "read from advert photo"}
    return _empty(note or "No legible plate in the photos (likely blurred).")


if __name__ == "__main__":
    import sys
    if len(sys.argv) < 2:
        print("usage: python3 plate_ocr.py <listing-url>")
        sys.exit(1)
    print(json.dumps(read_plate(sys.argv[1]), indent=2))
