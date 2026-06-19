"""Produce a single self-contained dashboard.html that anyone can open in a browser
with no server, no Claude, and no install.

The car data is baked into the file and the editing controls are switched off (a
read-only "share" view). The table works fully offline since the data is embedded;
the map tiles and driving routes still load from their CDNs (CARTO + OSRM), so the
map needs an internet connection — the table does not.

Usage as a script:  python3 share.py > dashboard.html
"""

import json
import os

HERE = os.path.dirname(os.path.abspath(__file__))
STATIC = os.path.join(HERE, "static")


def _read(name):
    with open(os.path.join(STATIC, name), "r", encoding="utf-8") as f:
        return f.read()


def build_html(cars):
    """Return a standalone HTML document (str) with data + assets inlined."""
    html = _read("index.html")
    css = _read("style.css")
    js = _read("app.js")

    # Mark the body so the stylesheet hides every editing control (read-only view).
    html = html.replace("<body>", '<body class="shared">', 1)

    # Inline the stylesheet (so the file needs no /static server).
    html = html.replace(
        '<link rel="stylesheet" href="/static/style.css" />',
        "<style>\n" + css + "\n</style>",
        1,
    )

    # Embed the data, then inline app.js. The data must be defined before app.js runs;
    # app.js detects window.SHARED_CARS and renders read-only without any fetch/poll.
    # Escape "</" inside the JSON so a stray value can't close the <script> early.
    payload = json.dumps(cars, ensure_ascii=False).replace("</", "<\\/")
    inline = "<script>window.SHARED_CARS = " + payload + ";</script>\n<script>\n" + js + "\n</script>"
    html = html.replace('<script src="/static/app.js"></script>', inline, 1)

    return html


if __name__ == "__main__":
    import sys

    cars_path = os.path.join(HERE, "cars.json")
    try:
        with open(cars_path, "r", encoding="utf-8") as f:
            cars = json.load(f)
    except (OSError, json.JSONDecodeError):
        cars = []
    sys.stdout.write(build_html(cars))
