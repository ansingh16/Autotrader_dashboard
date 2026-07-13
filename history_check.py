"""Look up a car's history from Total Car Check (totalcarcheck.co.uk) by registration.

The free preview at /FreeCheck?regno=<REG> exposes: confirmed make/model/colour/year/fuel/engine,
tax status + date, MOT expiry, and a MILEAGE HISTORY (mileages seen on past adverts / MOT tests) —
which is the useful bit for spotting clocking. The full per-test MOT history (pass/fail/advisories)
is behind their free account login, so it is NOT available here; we flag that.

One `claude -p --allowedTools WebFetch` call does the extraction (robust to layout changes).

check_history(reg) -> dict (never raises)
"""

import json
import os
import re
import subprocess

from analyze import _extract_json_object

HERE = os.path.dirname(os.path.abspath(__file__))

PROMPT_TEMPLATE = """Use the WebFetch tool on this free UK vehicle-check results page and extract \
the vehicle's details:
{url}

Output ONLY a single JSON object (no markdown, no commentary) with these keys:
- "make", "model", "colour", "year", "fuel", "engine": strings ("" if not shown).
- "tax_status": string, e.g. "Taxed", "Untaxed", "SORN" or "Expired".
- "tax_date": string - the tax due/expiry date shown ("" if none).
- "mot_status": string, e.g. "Valid", "Expired" or "No MOT".
- "mot_expiry": string - the MOT expiry date shown ("" if none).
- "mileage_history": array of objects {{"date": "<as shown>", "mileage": "<number as shown>"}} \
for each mileage record on the page, oldest or newest order as shown ("[]" if none).
- "mileage_consistent": boolean - true if the mileages only ever increase over time (no drop \
that would suggest clocking), false if any later record is LOWER than an earlier one.
- "mot_history_available": boolean - true only if the actual per-test MOT history \
(individual test dates with pass/fail and advisories) is shown; false if the page only shows an \
MOT expiry date or asks you to register/log in to see full MOT history.
- "flags": array of short warning strings for anything a buyer should note (e.g. "Tax expired", \
"SORN", "Possible mileage discrepancy", "MOT due soon"). Empty array if nothing notable.
- "summary": one short sentence summarising tax, MOT and mileage.

If the page shows no vehicle for this registration, return {{"summary": "No vehicle found", \
"flags": ["No record found for this registration"]}} with empty/false values elsewhere.
"""


def _freecheck_url(reg):
    compact = re.sub(r"\s+", "", str(reg or "")).upper()
    return "https://totalcarcheck.co.uk/FreeCheck?regno=" + compact


def _empty(note, url=""):
    return {
        "make": "", "model": "", "colour": "", "year": "", "fuel": "", "engine": "",
        "tax_status": "", "tax_date": "", "mot_status": "", "mot_expiry": "",
        "mileage_history": [], "mileage_consistent": None, "mot_history_available": False,
        "flags": [], "summary": note, "url": url, "error": note,
    }


def check_history(reg):
    """Return a history dict for the registration from Total Car Check. Never raises."""
    reg = str(reg or "").strip()
    if not reg:
        return _empty("No registration to look up")
    url = _freecheck_url(reg)
    prompt = PROMPT_TEMPLATE.format(url=url)
    cmd = ["claude", "-p", prompt, "--output-format", "json", "--allowedTools", "WebFetch"]
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=180, cwd=HERE)
    except FileNotFoundError:
        return _empty("claude CLI not found on PATH", url)
    except subprocess.TimeoutExpired:
        return _empty("History lookup timed out", url)

    if proc.returncode != 0:
        msg = (proc.stderr or proc.stdout or "unknown error").strip()
        try:
            env = json.loads((proc.stdout or "").strip())
            if isinstance(env, dict) and env.get("result"):
                if env.get("api_error_status") == 429:
                    return _empty("Claude usage limit reached", url)
                msg = str(env["result"]).strip()
        except json.JSONDecodeError:
            pass
        return _empty("claude error: " + msg[:200], url)

    model_text = proc.stdout.strip()
    try:
        env = json.loads(model_text)
        if isinstance(env, dict):
            if env.get("is_error"):
                return _empty(str(env.get("result", "claude reported an error"))[:200], url)
            model_text = env.get("result", model_text)
    except json.JSONDecodeError:
        pass

    data = _extract_json_object(model_text)
    if not isinstance(data, dict):
        return _empty("Could not parse history result", url)

    def _s(k):
        v = data.get(k, "")
        return "" if v is None else str(v)

    mh = data.get("mileage_history")
    mileage_history = []
    if isinstance(mh, list):
        for item in mh:
            if isinstance(item, dict):
                mileage_history.append({
                    "date": str(item.get("date", "")),
                    "mileage": str(item.get("mileage", "")),
                })

    flags = data.get("flags")
    flags = [str(x) for x in flags] if isinstance(flags, list) else []
    # Server-side clocking flag (don't rely solely on the model): compare numeric mileages in the
    # order given and also reversed, and flag if the sequence is non-monotonic either way.
    nums = []
    for m in mileage_history:
        d = re.sub(r"[^\d]", "", m["mileage"])
        if d:
            nums.append(int(d))
    if len(nums) >= 2:
        inc = all(nums[i] <= nums[i + 1] for i in range(len(nums) - 1))
        dec = all(nums[i] >= nums[i + 1] for i in range(len(nums) - 1))
        if not inc and not dec:
            msg = "Possible mileage discrepancy — check MOT history"
            if not any("mileage" in f.lower() for f in flags):
                flags.append(msg)

    result = {
        "make": _s("make"), "model": _s("model"), "colour": _s("colour"),
        "year": _s("year"), "fuel": _s("fuel"), "engine": _s("engine"),
        "tax_status": _s("tax_status"), "tax_date": _s("tax_date"),
        "mot_status": _s("mot_status"), "mot_expiry": _s("mot_expiry"),
        "mileage_history": mileage_history,
        "mileage_consistent": data.get("mileage_consistent"),
        "mot_history_available": bool(data.get("mot_history_available")),
        "flags": flags,
        "summary": _s("summary") or "History retrieved",
        "url": url,
        "error": None,
    }
    return result


if __name__ == "__main__":
    import sys
    if len(sys.argv) < 2:
        print("usage: python3 history_check.py <registration>")
        sys.exit(1)
    print(json.dumps(check_history(sys.argv[1]), indent=2))
