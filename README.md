# AutoShortlist

A tiny **local** web app for shortlisting used cars on top of Autotrader. Paste an Autotrader
car link and your local `claude` CLI runs in the background to fetch the listing, research the
engine's known problems, and score the car against your buying criteria. Everything is shown on
one sortable dashboard.

No dependencies — pure Python standard library + vanilla HTML/JS. Nothing is installed or
deployed; it runs on `localhost` only.

## Requirements
- Python 3 (tested on 3.8).
- The `claude` CLI installed and logged in (the app calls `claude -p` in the background).

## Run
```bash
cd "/mnt/c/Users/Ankit Singh/Desktop/Cars/car-tracker"
python3 server.py
```
Then open **http://localhost:8000**.

Paste an Autotrader `car-details` link and click **Add car**. The row appears immediately with a
spinner; the first analysis takes ~30–90 seconds while Claude fetches the page and runs a couple
of web searches. The row then fills in with year, mileage, engine, "things to watch out for",
any criteria violations, a one-line fit verdict, and a suggested priority.

- **Priority** dropdown and the **notes** box are yours to edit; changes are saved instantly.
- The table sorts by priority (High → Skip), then by distance.
- **↻** re-runs the analysis, **🗑** removes the car, **advert ↗** opens the original listing.

## Map
Above the table, a map shows every seller as a pin (plus a 🏠 pin for HP12 3BG). Pins are
coloured by the best priority among the cars at that dealer; **hover a pin** to see all the
cars in your list available there (year, model, price, mileage, priority). Cars at the same
dealer share one pin.

Seller locations are geocoded on the server with no API key: the dealer's UK postcode (pulled
from the listing by Claude) is resolved via **postcodes.io**, falling back to **Nominatim**
(OpenStreetMap) for town-only addresses. Coordinates are cached in `cars.json`, so each seller
is looked up once. The map tiles and the Leaflet library load from a CDN, so the map needs
internet in the browser (your other lookups already do).

## Your criteria
Edit **`criteria.md`** to change how cars are judged (budget, fuel, age, mileage, navigation,
distance, priority rules). It's fed to Claude on every analysis, so updates take effect on the
next "Add" or re-analyze.

## Files
| File | Purpose |
|------|---------|
| `server.py` | Stdlib HTTP server: serves the dashboard + JSON API, runs background jobs. |
| `analyze.py` | Builds the prompt, runs `claude -p`, parses the JSON result. |
| `criteria.md` | Your editable buying criteria. |
| `cars.json` | Your saved shortlist (created on first run). |
| `static/` | The dashboard (`index.html`, `app.js`, `style.css`). |

## Notes
- Each **Add** / **re-analyze** uses your Claude session (one headless run with web searches).
- The background Claude process is restricted to the read-only web tools (`WebFetch`,
  `WebSearch`) — it cannot modify files on your machine.
- Single user, no login. Don't expose the port to the internet.
- Change the port with `PORT=9000 python3 server.py`.
