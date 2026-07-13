"""Research each dealer's reputation and car-finance-BROKER fundability in ONE Claude call.

The buyer pays via a finance broker (Zuto / CarFinance247). Those brokers arrange finance
through a panel of lenders, and the lender/broker has to be willing to fund a purchase from the
*seller*. Well-established dealers (franchised, or large independents with a real forecourt, a
registered limited company, a solid review footprint, often their own finance facilities) are
funded readily. Small untraceable "backstreet"/gravel-lot traders, sole traders working from a
home address, brand-new businesses, or dealers with poor/no reviews are often DECLINED — so a
great car from an unfundable dealer is useless to this buyer. This makes dealer fundability the
*primary* ranking criterion.

Unlike reliability.py this DOES use the web (WebSearch/WebFetch): reputation and fundability can
only be judged from a dealer's real-world footprint. Distinct dealers are deduplicated so we run
the fewest searches, and every dealer is rated on one consistent scale for ranking.

check_dealers(cars) -> {car_id: {"finance_score": int|"", "finance_broker": str, "finance_summary": str}}
"""

import json
import os
import subprocess

from analyze import _clamp_score, _extract_json_object

HERE = os.path.dirname(os.path.abspath(__file__))

PROMPT_TEMPLATE = """You are assessing UK used-car DEALERS for a buyer who pays using a car-\
finance BROKER (specifically Zuto and CarFinance247). These brokers arrange finance through a \
panel of lenders, and the lender/broker must be willing to fund a purchase from the SELLER. \
Established dealers - franchised main dealers, or large independents with a real forecourt, a \
registered limited company (findable on Companies House), a strong review presence (Google / \
AutoTrader / Trustpilot) and often their own finance facilities - are funded readily. Small, \
untraceable "backstreet" or gravel-lot traders, sole traders operating from a home address, \
very new businesses, and dealers with poor or no reviews are frequently DECLINED or make broker \
finance difficult.

For EACH dealer below:
1. Do ONE WebSearch on the dealer's name + town (look for their AutoTrader dealer page, Google/\
Trustpilot reviews, a real website, Companies House registration) to gauge how established and \
reputable they are.
2. Judge how likely a broker like Zuto / CarFinance247 would fund a purchase from them.

Give EACH dealer:
- "finance_score": integer 1-10 for finance-broker fundability:
  * 9-10 = clearly established, reputable, obviously finance-friendly dealer a broker funds easily
  * 7-8  = solid independent with a real forecourt and good reviews; should fund fine
  * 5-6  = independent that is probably fundable but thin footprint - verify with the broker
  * 3-4  = small trader, patchy/few reviews, funding genuinely uncertain
  * 1-2  = untraceable / backstreet / home-address trader; likely declined
- "finance_broker": one of "Likely", "Possible", "Unlikely", "Unknown" - likelihood Zuto / \
CarFinance247 will fund a purchase from them.
- "summary": one short sentence on the dealer's reputation and the funding verdict.

Be discriminating and SPREAD the scores. A dealer you can find no real trace of should score LOW \
(unfundable/unknown), NOT a middling default. Use exactly the ids given.

Output ONLY a single JSON object (no markdown, no commentary) mapping each dealer "id" to an \
object {{"finance_score": <int 1-10>, "finance_broker": "<Likely|Possible|Unlikely|Unknown>", \
"summary": "<one short sentence>"}}.

DEALERS:
{dealers}
"""


def _dealer_groups(cars):
    """Group cars by distinct dealer so each dealer is researched once.

    Returns an ordered dict: key -> {"id", "ids", "dealer", "location", "postcode"} where "id"
    is a synthetic id ("d0", "d1", ...) sent to Claude and "ids" are the car ids in that group.
    """
    groups = {}
    for c in cars:
        name = str(c.get("dealer") or "").strip()
        loc = str(c.get("location") or "").strip()
        pc = str(c.get("dealer_postcode") or "").strip()
        if name:
            key = (name.lower(), (pc or loc).lower())
        else:
            # No dealer name: keep it its own group so it can be flagged unknown.
            key = ("__unknown__", str(c.get("id")))
        g = groups.get(key)
        if g is None:
            g = {"ids": [], "dealer": name, "location": loc, "postcode": pc}
            groups[key] = g
        g["ids"].append(c.get("id"))
    # assign synthetic ids in insertion order
    for i, g in enumerate(groups.values()):
        g["id"] = "d%d" % i
    return groups


def check_dealers(cars):
    """Return {car_id: {"finance_score", "finance_broker", "finance_summary"}}.

    Raises RuntimeError on failure (mirrors reliability.score_cars).
    """
    cars = [c for c in cars if c.get("id") and c.get("status") == "done"]
    if not cars:
        return {}

    groups = _dealer_groups(cars)
    dealers = [
        {
            "id": g["id"],
            "dealer": g["dealer"] or "(dealer name not recorded)",
            "location": g["location"],
            "postcode": g["postcode"],
        }
        for g in groups.values()
    ]
    prompt = PROMPT_TEMPLATE.format(
        dealers=json.dumps(dealers, ensure_ascii=False, indent=2)
    )
    cmd = [
        "claude", "-p", prompt,
        "--output-format", "json",
        "--allowedTools", "WebSearch,WebFetch",
    ]
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=300, cwd=HERE)
    except FileNotFoundError:
        raise RuntimeError("claude CLI not found on PATH")
    except subprocess.TimeoutExpired:
        raise RuntimeError("Dealer reputation check timed out (claude took >5 min)")

    if proc.returncode != 0:
        msg = (proc.stderr or proc.stdout or "unknown error").strip()
        try:
            env = json.loads((proc.stdout or "").strip())
            if isinstance(env, dict) and env.get("result"):
                if env.get("api_error_status") == 429:
                    raise RuntimeError("Claude usage limit reached — " + str(env["result"]).strip())
                msg = str(env["result"]).strip()
        except json.JSONDecodeError:
            pass
        raise RuntimeError("claude error: " + msg[:300])

    model_text = proc.stdout.strip()
    try:
        env = json.loads(model_text)
        if isinstance(env, dict):
            if env.get("is_error"):
                raise RuntimeError(str(env.get("result", "claude reported an error"))[:300])
            model_text = env.get("result", model_text)
    except json.JSONDecodeError:
        pass

    data = _extract_json_object(model_text)
    if not isinstance(data, dict):
        raise RuntimeError("Could not parse dealer JSON from Claude output")

    # Map the per-dealer answers back out to every car sharing that dealer.
    by_did = {}
    for did, val in data.items():
        if isinstance(val, dict):
            by_did[str(did)] = val

    result = {}
    for g in groups.values():
        val = by_did.get(g["id"], {})
        broker = str(val.get("finance_broker") or "").strip()
        if broker not in ("Likely", "Possible", "Unlikely", "Unknown"):
            broker = "Unknown"
        entry = {
            "finance_score": _clamp_score(val.get("finance_score")),
            "finance_broker": broker,
            "finance_summary": str(val.get("summary") or ""),
        }
        for cid in g["ids"]:
            result[str(cid)] = dict(entry)
    return result


if __name__ == "__main__":
    path = os.path.join(HERE, "cars.json")
    with open(path, "r", encoding="utf-8") as f:
        cars = json.load(f)
    print(json.dumps(check_dealers(cars), indent=2))
