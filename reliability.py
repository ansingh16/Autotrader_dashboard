"""Re-score the whole shortlist for engine + overall mechanical reliability in ONE Claude call.

Unlike analyze.py this does NOT touch the web. It reasons from the facts already stored for
each car (year/make/model/engine/mileage and the "watch_out" list that the original analysis
produced) and returns a 1-10 reliability score per car. Doing all cars in a single prompt means
they're rated on one consistent scale (better for ranking) and it costs just one cheap session,
which matters given the usage limits.

score_cars(cars) -> {car_id: {"score": int|"" , "summary": str}}
"""

import json
import os
import subprocess

from analyze import _clamp_score, _extract_json_object

HERE = os.path.dirname(os.path.abspath(__file__))

PROMPT_TEMPLATE = """You are rating the mechanical reliability of a list of used cars a UK buyer \
is considering. The buyer drives mostly longer MOTORWAY/HIGHWAY trips at sustained speed and a \
HIGHER annual mileage - the engine reaches and holds full operating temperature, any DPF/GPF \
regenerates properly, and there is little cold-start/short-trip stress (so carbon build-up, GPF \
clogging and oil dilution are much LESS of a concern). Instead weight what sustained high-speed, \
high-mileage use stresses: turbo and cooling-system heat under sustained load, cumulative wear \
from accruing miles quickly, gearing/refinement at speed, and timing-chain/wet-belt wear by mileage.

For EACH car below, give an integer "score" from 1 to 10 for its engine + overall drivetrain \
reliability, judged by the engine family's known real-world weaknesses, the specific \
"watch_out" items listed, and the mileage:
- 10 = exceptionally reliable / bulletproof engine, no significant common failures
- 7-8 = generally dependable with minor/maintenance-related watch items
- 5-6 = average; some known issues that matter with this usage
- 3-4 = notable, common, potentially expensive failures
- 1-2 = serious widespread engine/drivetrain problems
Be discriminating and spread the scores out - do NOT cluster everything at 7-8. Judge each engine \
on its durability under SUSTAINED MOTORWAY use: well-built turbocharged units that thrive on \
steady cruising are fine here (do NOT penalise forced induction per se), while small \
naturally-aspirated city engines working hard at constant high speed, and any wet-belt or \
timing-chain-risk or high-mileage-worn engine, should rank lower.

Output ONLY a single JSON object (no markdown, no commentary) mapping each car's "id" to an \
object {{"score": <int 1-10>, "summary": "<one short sentence on the key engine/drivetrain risk \
or strength>"}}. Use exactly the ids given.

CARS:
{cars}
"""


def _compact(cars):
    out = []
    for c in cars:
        out.append({
            "id": c.get("id"),
            "car": " ".join(s for s in [
                str(c.get("year") or ""), str(c.get("make") or ""),
                str(c.get("model") or ""), str(c.get("trim") or ""),
            ] if s).strip(),
            "engine": c.get("engine", ""),
            "fuel": c.get("fuel", ""),
            "transmission": c.get("transmission", ""),
            "mileage": c.get("mileage", ""),
            "watch_out": c.get("watch_out", []),
        })
    return out


def score_cars(cars):
    """Return {id: {"score", "summary"}} for the given cars, or raise RuntimeError on failure."""
    cars = [c for c in cars if c.get("id") and c.get("status") == "done"]
    if not cars:
        return {}
    prompt = PROMPT_TEMPLATE.format(
        cars=json.dumps(_compact(cars), ensure_ascii=False, indent=2)
    )
    cmd = ["claude", "-p", prompt, "--output-format", "json"]
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=240, cwd=HERE)
    except FileNotFoundError:
        raise RuntimeError("claude CLI not found on PATH")
    except subprocess.TimeoutExpired:
        raise RuntimeError("Reliability scoring timed out")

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
        raise RuntimeError("Could not parse reliability JSON from Claude output")

    result = {}
    for cid, val in data.items():
        if isinstance(val, dict):
            result[str(cid)] = {
                "score": _clamp_score(val.get("score")),
                "summary": str(val.get("summary") or ""),
            }
        else:  # tolerate a bare number
            result[str(cid)] = {"score": _clamp_score(val), "summary": ""}
    return result


if __name__ == "__main__":
    path = os.path.join(HERE, "cars.json")
    with open(path, "r", encoding="utf-8") as f:
        cars = json.load(f)
    print(json.dumps(score_cars(cars), indent=2))
