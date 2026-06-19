"""Drive the local `claude` CLI headlessly to analyse one Autotrader car listing.

analyze_url(url) -> dict
    Returns a dict of the fields described in the plan, plus either
    {"status": "done", ...fields...} or {"status": "error", "error": "..."}.

The Claude subprocess is restricted to the read-only web tools (WebFetch, WebSearch)
so it can fetch the advert and research reliability, but cannot touch the filesystem.
"""

import json
import os
import subprocess

HERE = os.path.dirname(os.path.abspath(__file__))
CRITERIA_PATH = os.path.join(HERE, "criteria.md")

# Keys we expect Claude to return. The frontend renders these.
FIELDS = [
    "make", "model", "trim", "year", "mileage", "price", "fuel", "transmission",
    "engine", "owners", "service_history", "dealer", "location", "distance",
    "dealer_rating", "dealer_address", "dealer_postcode", "warranty",
    "android_auto", "sat_nav",
    "watch_out", "criteria_flags", "fit_summary", "priority",
]

PROMPT_TEMPLATE = """You are helping evaluate a single used car for a UK buyer. The buyer's \
criteria are at the end of this message.

Do the following:
1. Use the WebFetch tool on this Autotrader listing URL and extract the listing facts:
   {url}
2. Use the WebSearch tool (1-2 searches) on the exact "<year> <make> <model> <engine>" to find \
the common reliability problems / things to watch out for on this specific car and engine.
3. Compare the car against the buyer's criteria below and note any violations.
{relax}
Then output ONLY a single JSON object (no markdown, no code fences, no commentary before or \
after) with EXACTLY these keys:
- "make", "model", "trim", "year", "mileage", "price", "fuel", "transmission", "engine", \
"owners", "service_history", "dealer", "location", "distance", "dealer_rating", "warranty": \
strings (use "" or "Unknown" if not found; keep price/mileage as shown e.g. "£8,949", "55,092 miles").
- "dealer_address": string — the dealer's full street address INCLUDING postcode if shown \
anywhere on the listing (check the "Meet the seller" / "Get directions" / location section), \
else "".
- "dealer_postcode": string — the dealer's UK postcode (e.g. "NN8 4LG"). This is used to place \
the dealer on a map, so it matters: if the Autotrader listing does not clearly show it, do ONE \
extra WebSearch for the dealer's name + town to find their postcode. Use "" only if you truly \
cannot find it.
- "android_auto": string, one of "Yes", "No", or "Unknown".
- "sat_nav": string, one of "Yes", "No", or "Unknown" (built-in navigation).
- "watch_out": array of short strings — reliability items to check for this car/engine.
- "criteria_flags": array of short strings — each hard-criteria violation, e.g. "DIESEL - fails \
no-diesel rule" or "62,000 miles exceeds 60k cap". Empty array if it meets all hard criteria.
- "fit_summary": one sentence verdict on how well this car fits the buyer.
- "priority": one of "High", "Medium", "Low", "Skip" (follow the priority guidance in the criteria).

--- BUYER CRITERIA ---
{criteria}
"""


def _read_criteria():
    try:
        with open(CRITERIA_PATH, "r", encoding="utf-8") as f:
            return f.read()
    except OSError:
        return "(no criteria file found)"


def _extract_json_object(text):
    """Return the first balanced {...} JSON object found in text, parsed, or None."""
    start = text.find("{")
    while start != -1:
        depth = 0
        in_str = False
        esc = False
        for i in range(start, len(text)):
            ch = text[i]
            if in_str:
                if esc:
                    esc = False
                elif ch == "\\":
                    esc = True
                elif ch == '"':
                    in_str = False
            else:
                if ch == '"':
                    in_str = True
                elif ch == "{":
                    depth += 1
                elif ch == "}":
                    depth -= 1
                    if depth == 0:
                        candidate = text[start:i + 1]
                        try:
                            return json.loads(candidate)
                        except json.JSONDecodeError:
                            break  # try next '{'
        start = text.find("{", start + 1)
    return None


def analyze_url(url, relaxed=None):
    """Run the Claude CLI on the URL and return a result dict.

    If `relaxed` is a non-empty list of criteria-flag strings, Claude is told to treat
    those specific hard criteria as soft trade-offs (not dealbreakers) when scoring
    priority, and the result is tagged relaxed=True.
    """
    relaxed = [str(f) for f in (relaxed or []) if str(f).strip()]
    relax_note = ""
    if relaxed:
        items = "\n".join("- " + f for f in relaxed)
        relax_note = (
            "\nIMPORTANT - RELAXED CRITERIA: the buyer has explicitly chosen to RELAX the "
            "following hard criteria for THIS car, treating them as soft preferences rather "
            "than dealbreakers:\n" + items + "\nDo NOT assign \"Skip\" or \"Low\" solely "
            "because of these. Still include them in \"criteria_flags\" so they stay visible, "
            "but judge \"priority\" and \"fit_summary\" as if these were acceptable trade-offs, "
            "and note in fit_summary that they were relaxed.\n"
        )
    prompt = PROMPT_TEMPLATE.format(url=url, criteria=_read_criteria(), relax=relax_note)
    cmd = [
        "claude", "-p", prompt,
        "--output-format", "json",
        "--allowedTools", "WebFetch,WebSearch",
    ]
    try:
        proc = subprocess.run(
            cmd, capture_output=True, text=True, timeout=300, cwd=HERE,
        )
    except FileNotFoundError:
        return {"status": "error", "error": "claude CLI not found on PATH"}
    except subprocess.TimeoutExpired:
        return {"status": "error", "error": "Analysis timed out (claude took >5 min)"}

    if proc.returncode != 0:
        # claude exited non-zero (commonly a usage/rate limit). Prefer the human-readable
        # message from the JSON envelope over the raw blob it prints.
        msg = (proc.stderr or proc.stdout or "unknown error").strip()
        try:
            env = json.loads((proc.stdout or "").strip())
            if isinstance(env, dict) and env.get("result"):
                clean = str(env["result"]).strip()
                if env.get("api_error_status") == 429:
                    return {"status": "error", "error": "Claude usage limit reached — " + clean}
                msg = clean
        except json.JSONDecodeError:
            pass
        return {"status": "error", "error": "claude error: " + msg[:500]}

    # The --output-format json envelope wraps the model's text in a "result" field.
    raw = proc.stdout.strip()
    model_text = raw
    try:
        envelope = json.loads(raw)
        if isinstance(envelope, dict):
            if envelope.get("is_error"):
                return {"status": "error", "error": str(envelope.get("result", "claude reported an error"))[:500]}
            model_text = envelope.get("result", raw)
    except json.JSONDecodeError:
        pass  # stdout wasn't the envelope; treat it as the text directly

    data = _extract_json_object(model_text)
    if data is None:
        return {"status": "error", "error": "Could not parse JSON from Claude output: " + model_text[:300]}

    # Normalise: keep only known fields, ensure lists/strings are the right type.
    result = {"status": "done", "error": None}
    for key in FIELDS:
        val = data.get(key, "")
        if key in ("watch_out", "criteria_flags"):
            if isinstance(val, str):
                val = [val] if val.strip() else []
            elif not isinstance(val, list):
                val = []
            val = [str(x) for x in val]
        else:
            val = "" if val is None else str(val)
        result[key] = val

    if result.get("priority") not in ("High", "Medium", "Low", "Skip"):
        result["priority"] = "Medium"
    # Tag whether this evaluation relaxed any criteria (clears on a normal re-analyze).
    result["relaxed"] = bool(relaxed)
    result["relaxed_flags"] = relaxed
    return result


if __name__ == "__main__":
    import sys
    if len(sys.argv) < 2:
        print("usage: python3 analyze.py <autotrader-url>")
        sys.exit(1)
    print(json.dumps(analyze_url(sys.argv[1]), indent=2))
