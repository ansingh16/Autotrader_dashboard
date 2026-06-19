# Buying criteria

These criteria are fed to Claude when it analyses each car. Edit them to retune how the
"criteria_flags" and suggested "priority" are judged.

## Hard requirements (a violation of any of these should be flagged and push priority down)
- **Budget:** £5,000–£10,000 (target around £9,000).
- **Fuel:** petrol or hybrid ONLY. **No diesel** (low annual mileage + short trips = DPF problems).
- **Age:** 2018 or newer.
- **Mileage:** 60,000 miles or fewer.
- **Seller:** trade/dealer only (no private sellers).
- **Navigation:** the car must offer navigation either via built-in sat-nav OR Android Auto.
  Note: the buyer uses an Android phone, so Apple-CarPlay-only (with no built-in sat-nav)
  does NOT satisfy this on its own.

## Preferences (not hard, but factor into priority)
- Bigger than a VW Polo — family hatch / estate / small or compact SUV preferred.
- Near Northwood / High Wycombe (delivery postcode HP12 3BG, around HA6). Prefer dealers
  within ~30–40 miles for viewings; further is acceptable but less convenient.
- Lower mileage, fewer owners, full service history, and a longer/manufacturer-backed
  warranty are all positives.
- A trustworthy, established dealer (good rating, real web presence) is preferred over an
  untraceable independent.

## Engine reliability
- Prefer simple, proven engines. Flag known expensive failure modes for the specific
  engine/year (e.g. timing-chain or oil-consumption issues, wet-belt service needs, turbo
  problems) under "watch_out".

## Priority guidance
- **High** — meets all hard requirements, good fit on preferences, no major reliability red flags.
- **Medium** — meets hard requirements but has notable trade-offs (distance, weak warranty,
  engine watch items, patchy history).
- **Low** — meets the hard requirements only marginally, or has several trade-offs.
- **Skip** — violates a hard requirement (e.g. diesel, over 60k miles, no navigation route,
  private seller, out of budget).
