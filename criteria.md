# Buying criteria

These criteria are fed to Claude when it analyses each car. Edit them to retune how the
"criteria_flags" and suggested "priority" are judged.

## PRIMARY criterion — dealer must be finance-broker fundable (most important)
- The buyer pays via a **car-finance broker (Zuto / CarFinance247)**, which arranges finance
  through a panel of lenders. The lender/broker must be willing to fund the purchase from **this
  specific seller**. A brilliant car from a dealer the broker won't fund is **useless** to this
  buyer, so **dealer fundability is the single most important factor** — it outranks everything
  below, including reliability.
- **Established, reputable dealers are fundable**: franchised main dealers, or large independents
  with a real forecourt, a registered limited company, a solid review footprint (Google /
  AutoTrader / Trustpilot) and often their own finance facilities.
- **Likely UNFUNDABLE / risky**: small untraceable "backstreet" or gravel-lot traders, sole
  traders working from a home address, brand-new businesses, and dealers with poor or no reviews.
  Flag these as "dealer may not be finance-broker fundable (Zuto/CarFinance247)" and push
  priority down hard, even if the car itself is great.

## Usage (how the car will be driven — affects reliability judgement)
- The car is used mainly for **longer motorway / highway trips at sustained speed**, NOT short
  city hops. The engine reaches and holds full operating temperature and any DPF/GPF regenerates
  properly, so short-trip problems (carbon build-up, GPF clogging, oil dilution, DPF blockage)
  are much less of a concern. Annual mileage is on the higher side. Weight reliability toward
  what motorway use stresses instead: sustained-load heat on turbo/cooling, cumulative high-speed
  wear, and refinement/gearing at speed. Motorway miles are "easier" miles, so high recorded
  mileage is less of a worry than it would be on a short-trip car.

## Hard requirements (a violation of any of these should be flagged and push priority down)
- **Budget:** £5,000–£10,000 (target around £9,000).
- **Fuel:** petrol or hybrid preferred. (The original no-diesel rule existed to avoid DPF
  problems from short trips; with mostly-motorway use a diesel's DPF would regenerate fine, so
  diesel is no longer an automatic dealbreaker — treat it as a soft note, not a hard violation.)
- **Age:** 2018 or newer.
- **Mileage:** 60,000 miles or fewer.
- **Seller:** trade/dealer only (no private sellers).
- **Navigation:** the car must offer navigation either via built-in sat-nav OR Android Auto.
  **Android Auto alone fully satisfies this** — if the car has Android Auto, do NOT require or
  flag the absence of built-in sat-nav (the buyer will navigate via Android Auto). Equally,
  built-in sat-nav alone satisfies it. Only flag navigation if NEITHER is present (or both are
  unconfirmed). Note: the buyer uses an Android phone, so Apple-CarPlay-only (with no built-in
  sat-nav and no Android Auto) does NOT satisfy this.

## Preferences (not hard, but factor into priority)
- Bigger than a VW Polo — family hatch / estate / small or compact SUV preferred.
- Near Northwood / High Wycombe (delivery postcode HP12 3BG, around HA6). Prefer dealers
  within ~30–40 miles for viewings; further is acceptable but less convenient.
- Lower mileage, fewer owners, full service history, and a longer/manufacturer-backed
  warranty are all positives.
- A trustworthy, established dealer (good rating, real web presence) is preferred over an
  untraceable independent.

## Vehicle history (from an official-data check — factor into the decision when present)
- **Mileage genuineness is important.** If the recorded mileage history rises consistently, treat
  the mileage as genuine (a positive). If it drops at any point, or the advert's mileage is well
  below a past record, flag a **possible mileage discrepancy / clocking** and push priority down.
- **Spec must match.** If the official record's make/model/engine/fuel/colour disagrees with the
  advert, flag a misdescription.
- **Tax & MOT** are minor points, not dealbreakers: expired tax or a soon-expiring MOT is a small
  cost / negotiation lever; a SORN record is worth questioning (why was it off the road?); a long
  MOT is a positive.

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
