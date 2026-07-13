"use strict";

const PRIORITY_ORDER = { High: 0, Medium: 1, Low: 2, Skip: 3 };
const PRIORITIES = ["High", "Medium", "Low", "Skip"];
const PRIORITY_COLOR = { High: "#16a34a", Medium: "#d97706", Low: "#6b7280", Skip: "#dc2626" };
const HOME = { lat: 51.635081, lng: -0.771682, label: "Home — HP12 3BG" };

const $ = (sel) => document.querySelector(sel);
const rowsEl = $("#rows");
const emptyEl = $("#empty");
const urlEl = $("#url");
const addBtn = $("#add");
const msgEl = $("#msg");

// When present, this file is a standalone read-only share snapshot (data baked in,
// no server). app.js then skips all fetching/polling and renders the embedded data.
const SHARED = typeof window.SHARED_CARS !== "undefined";

let pollTimer = null;
let carsById = {};   // id -> car, for row-action handlers that need the full record
let currentCars = [];        // last rendered car list, for re-rendering on expand/collapse
const expanded = new Set();  // ids of rows the user has expanded (collapsed is the default)

function esc(s) {
  return String(s == null ? "" : s)
    .replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

function showMsg(text, isErr) {
  msgEl.textContent = text || "";
  msgEl.className = "msg" + (isErr ? " err" : "");
}

async function api(method, path, body) {
  const opts = { method, headers: {} };
  if (body !== undefined) {
    opts.headers["Content-Type"] = "application/json";
    opts.body = JSON.stringify(body);
  }
  const res = await fetch(path, opts);
  let data = null;
  try { data = await res.json(); } catch (e) { /* no body */ }
  if (!res.ok) {
    throw new Error((data && data.error) || ("Request failed (" + res.status + ")"));
  }
  return data;
}

function distanceMiles(car) {
  const m = String(car.distance || "").match(/[\d.]+/);
  return m ? parseFloat(m[0]) : Infinity;
}

// reliability score (1-10): higher = more reliable. null when not scored yet.
function relScore(car) {
  const n = parseFloat(car.reliability_score);
  return Number.isFinite(n) ? n : null;
}

function relColor(n) {
  if (n == null) return "#6b7280";
  if (n >= 8) return "#16a34a";   // green  — very reliable
  if (n >= 6) return "#65a30d";   // lime
  if (n >= 4) return "#d97706";   // amber  — watch items
  return "#dc2626";               // red    — known serious issues
}

function relCell(car) {
  const n = relScore(car);
  if (n == null) return '<span class="muted">—</span>';
  const c = relColor(n);
  const title = esc(car.reliability_summary || "");
  return '<span class="relscore" style="color:' + c + ';border-color:' + c + '66" title="' +
    title + '">' + n + '<span class="rel-out">/10</span></span>' +
    (car.reliability_summary
      ? '<div class="rel-note" title="' + title + '">' + esc(car.reliability_summary) + "</div>"
      : "");
}

// finance-broker fundability of the dealer (1-10): higher = more likely Zuto/CarFinance247
// will fund a purchase from them. null when not checked yet.
function finScore(car) {
  const n = parseFloat(car.finance_score);
  return Number.isFinite(n) ? n : null;
}

const BROKER_COLOR = {
  Likely: "#16a34a", Possible: "#65a30d", Unlikely: "#dc2626", Unknown: "#6b7280",
};

function finColor(n) {
  if (n == null) return "#6b7280";
  if (n >= 8) return "#16a34a";   // green  — clearly fundable
  if (n >= 6) return "#65a30d";   // lime   — should be fundable
  if (n >= 4) return "#d97706";   // amber  — uncertain
  return "#dc2626";               // red    — likely declined / untraceable
}

function finCell(car) {
  const n = finScore(car);
  const src = car.finance_source || "";
  const srcTag = src
    ? '<div class="rel-note muted" title="Listing source">via ' + esc(src) + "</div>"
    : "";
  // Not scored yet (e.g. an Autotrader car before the dealer check): show source + a hint.
  if (n == null) {
    return '<span class="muted">—</span>' + srcTag +
      (src ? '<div class="rel-note muted">needs 🏦 check</div>' : "");
  }
  const c = finColor(n);
  const broker = car.finance_broker || "";
  const title = esc(car.finance_summary || "");
  return '<span class="relscore" style="color:' + c + ';border-color:' + c + '66" title="' +
    title + '">' + n + '<span class="rel-out">/10</span></span>' +
    (broker
      ? '<div class="rel-note" style="color:' + (BROKER_COLOR[broker] || "#6b7280") +
        '" title="' + title + '">' + esc(broker) + "</div>"
      : "") +
    srcTag +
    (car.finance_summary
      ? '<div class="rel-note" title="' + title + '">' + esc(car.finance_summary) + "</div>"
      : "");
}

// Default ranking is by dealer finance-fundability first (the primary criterion — no point
// ranking a car you can't get funded), then reliability, then Claude's fit priority, then distance.
function sortCars(cars) {
  return cars.slice().sort((a, b) => {
    const fa = finScore(a), fb = finScore(b);
    const ea = fa == null ? -1 : fa;
    const eb = fb == null ? -1 : fb;
    if (ea !== eb) return eb - ea;
    const va = relScore(a), vb = relScore(b);
    const ra = va == null ? -1 : va;
    const rb = vb == null ? -1 : vb;
    if (ra !== rb) return rb - ra;
    const pa = PRIORITY_ORDER[a.priority] ?? 9;
    const pb = PRIORITY_ORDER[b.priority] ?? 9;
    if (pa !== pb) return pa - pb;
    return distanceMiles(a) - distanceMiles(b);
  });
}

function listHTML(items, cls) {
  if (!items || !items.length) return '<span class="muted">—</span>';
  return '<ul class="' + cls + '">' +
    items.map((x) => "<li>" + esc(x) + "</li>").join("") + "</ul>";
}

// Compact Total Car Check summary (tax / MOT / mileage) shown in the Fit column.
function historyHTML(car) {
  const h = car.history;
  if (!h || (typeof h === "object" && !Object.keys(h).length)) return "";
  if (h.error && !h.tax_status && !(h.mileage_history || []).length) {
    return '<div class="hist muted" style="margin-top:6px" title="' + esc(h.error) + '">🧾 ' +
      esc(h.summary || h.error) +
      (h.url ? ' · <a class="link" href="' + esc(h.url) + '" target="_blank" rel="noopener">check ↗</a>' : "") +
      "</div>";
  }
  const bits = [];
  if (h.tax_status) bits.push("Tax: " + esc(h.tax_status) + (h.tax_date ? " " + esc(h.tax_date) : ""));
  if (h.mot_status || h.mot_expiry)
    bits.push("MOT: " + esc([h.mot_status, h.mot_expiry].filter(Boolean).join(" ")));
  const mh = h.mileage_history || [];
  const milesTip = mh.map((m) => esc(m.date) + ": " + esc(m.mileage)).join("\n");
  const mileLine = mh.length
    ? '<div style="font-size:11px" title="' + milesTip + '">Mileage ' +
      (h.mileage_consistent === false ? '<span style="color:#dc2626">⚠ check</span>'
        : '<span style="color:#16a34a">✓ consistent</span>') +
      " (" + mh.length + " record" + (mh.length === 1 ? "" : "s") + ")</div>"
    : "";
  const flags = (h.flags || []).map(
    (f) => '<div style="color:#dc2626;font-size:11px">⚠ ' + esc(f) + "</div>").join("");
  const motFull = h.mot_history_available ? ""
    : '<div class="muted" style="font-size:11px">full MOT history needs a free Total Car Check login</div>';
  const link = h.url
    ? '<a class="link" href="' + esc(h.url) + '" target="_blank" rel="noopener">Total Car Check ↗</a>'
    : "";
  return '<div class="hist" style="margin-top:6px;border-top:1px dashed #d1d5db;padding-top:5px">' +
    "🧾 " + bits.join(" · ") + "</div>" + mileLine + flags + motFull +
    (link ? "<div>" + link + "</div>" : "");
}

// Compact finance badge for the summary row (score + broker + source; full note goes to detail).
function finCellCompact(car) {
  const n = finScore(car);
  const src = car.finance_source
    ? '<div class="rel-note muted" title="Listing source">via ' + esc(car.finance_source) + "</div>" : "";
  if (n == null) {
    return '<span class="muted">—</span>' + src +
      (car.finance_source ? '<div class="rel-note muted">needs 🏦</div>' : "");
  }
  const c = finColor(n);
  const broker = car.finance_broker || "";
  return '<span class="relscore" style="color:' + c + ';border-color:' + c + '66" title="' +
    esc(car.finance_summary || "") + '">' + n + '<span class="rel-out">/10</span></span>' +
    (broker ? '<div class="rel-note" style="color:' + (BROKER_COLOR[broker] || "#6b7280") + '">' +
      esc(broker) + "</div>" : "") + src;
}

// Compact reliability badge + a red "N issues" badge when the car has criteria flags.
function relCellCompact(car) {
  const n = relScore(car);
  const badge = n == null ? '<span class="muted">—</span>'
    : '<span class="relscore" style="color:' + relColor(n) + ";border-color:" + relColor(n) +
      '66" title="' + esc(car.reliability_summary || "") + '">' + n + '<span class="rel-out">/10</span></span>';
  const flags = car.criteria_flags || [];
  const issue = flags.length
    ? '<div class="issue-badge" title="' + esc(flags.join(" • ")) + '">⚠ ' + flags.length +
      " issue" + (flags.length === 1 ? "" : "s") + "</div>" : "";
  return badge + issue;
}

// One-line history summary for the summary row; turns red if history flagged something.
function historySummaryCell(car) {
  const h = car.history;
  if (!h || !Object.keys(h).length || (!h.summary && !h.error))
    return '<span class="muted" style="font-size:11px">not checked</span>';
  const s = h.summary || h.error || "";
  const hasIssue = (h.flags || []).length || h.mileage_consistent === false;
  return '<div class="hist-sum' + (hasIssue ? " hist-issue" : "") + '" title="' + esc(s) + '">🧾 ' +
    esc(s) + "</div>";
}

function regBadge(car) {
  if (!car.reg) return "";
  return '<div class="reg-plate" title="' + esc(car.reg_note || "read from advert photo") + '">' +
    esc(car.reg) +
    (car.reg_confidence === "low" ? '<span style="font-weight:400;font-size:11px"> ?</span>' : "") +
    "</div>";
}

function carNameCell(car) {
  return '<div class="car-name">' + esc([car.make, car.model].filter(Boolean).join(" ") || "Car") +
    "</div>" +
    (car.trim ? '<div class="car-trim">' + esc(car.trim) + "</div>" : "") +
    regBadge(car) +
    (car.status === "error"
      ? '<div class="row-warn" title="' + esc(car.error || "") +
        '">⚠ last re-analyze failed — ↻ to retry.</div>' : "") +
    (car.known_facts
      ? '<div class="facts-flag" title="' + esc("Your confirmed info:\n" + car.known_facts) +
        '">✎ your info</div>' : "");
}

function dfield(label, valueHTML) {
  if (!valueHTML) return "";
  return '<div class="dfield"><div class="dlabel">' + esc(label) + "</div><div>" + valueHTML + "</div></div>";
}

// The expanded detail block: everything that isn't in the compact summary row.
function detailHTML(car) {
  const dest = car.dealer_postcode || car.dealer_address || car.location ||
    [car.dealer, "UK"].filter(Boolean).join(", ");
  const dirLink = dest
    ? ' <a class="link" href="https://www.google.com/maps/dir/?api=1&origin=' +
      encodeURIComponent("HP12 3BG") + "&destination=" + encodeURIComponent(dest) +
      '" target="_blank" rel="noopener">🧭 directions ↗</a>' : "";
  const nav = [];
  if (car.android_auto && car.android_auto !== "No" && car.android_auto !== "Unknown")
    nav.push("Android Auto");
  if (car.sat_nav && car.sat_nav !== "No" && car.sat_nav !== "Unknown") nav.push("Sat-nav");
  const navText = nav.length ? nav.join(" + ")
    : (car.android_auto === "Unknown" && car.sat_nav === "Unknown" ? "?" : "None");

  const engineVal = esc(car.engine || "—") + (car.fuel ? " · " + esc(car.fuel) : "") +
    (car.transmission ? " · " + esc(car.transmission) : "");
  const dealerVal = esc(car.dealer || "—") +
    '<div class="muted">' + esc([car.location, car.distance].filter(Boolean).join(" · ")) +
    (car.dealer_rating ? " · " + esc(car.dealer_rating) + "★" : "") + "</div>" + dirLink;

  let html = '<div class="detail">';
  html += dfield("Engine", engineVal);
  html += dfield("Dealer", dealerVal);
  html += dfield("Navigation", esc(navText));
  if (car.finance_summary) html += dfield("Finance note", esc(car.finance_summary));
  if (car.reliability_summary) html += dfield("Reliability note", esc(car.reliability_summary));
  html += dfield("Watch out for", listHTML(car.watch_out, "watch"));
  if ((car.criteria_flags || []).length) html += dfield("Issues / flags", listHTML(car.criteria_flags, "flags"));
  if (car.fit_summary) html += dfield("Verdict", '<span class="fit">' + esc(car.fit_summary) + "</span>");
  html += dfield("Vehicle history", historyHTML(car) || '<span class="muted">not checked — use 🧾 below</span>');
  html += "</div>";

  html += '<textarea class="notes" data-act="notes" placeholder="notes…">' + esc(car.notes || "") + "</textarea>";
  html += '<div class="detail-actions">' +
    '<a class="link" href="' + esc(car.url) + '" target="_blank" rel="noopener">advert ↗</a>' +
    (typeof car.lat !== "number" && (car.dealer_postcode || car.dealer_address || car.location)
      ? '<button class="iconbtn" data-act="geocode" title="Locate on map">📍</button>' : "") +
    ((car.criteria_flags || []).length
      ? '<button class="iconbtn" data-act="relax" title="Re-evaluate, relaxing the failed criteria">⚖</button>' : "") +
    '<button class="iconbtn" data-act="checklist" title="Download a viewing checklist (.md)">📋</button>' +
    '<button class="iconbtn" data-act="plate" title="Read the number plate from the advert photos">🔖</button>' +
    '<button class="iconbtn" data-act="history" title="Look up MOT/tax/mileage on Total Car Check">🧾</button>' +
    '<button class="iconbtn" data-act="facts" title="Add info you confirmed and re-evaluate">✎</button>' +
    '<button class="iconbtn" data-act="reanalyze" title="Re-analyze">↻</button>' +
    '<button class="iconbtn" data-act="delete" title="Remove">🗑</button></div>';
  return html;
}

// Returns a fragment: a compact summary row, plus a detail row when the car is expanded.
function renderRow(car) {
  const frag = document.createDocumentFragment();

  if (car.status === "analyzing") {
    const tr = document.createElement("tr");
    tr.className = "sum-row";
    tr.dataset.id = car.id;
    tr.innerHTML =
      '<td class="caret-cell"></td>' +
      '<td class="muted">—</td>' +
      '<td class="muted">—</td>' +
      '<td><span class="spinner"></span></td>' +
      '<td colspan="4" class="muted">Analyzing… fetching the listing, reading the plate & vehicle ' +
      'history, and researching the engine (a minute or two). ' +
      '<a class="link" href="' + esc(car.url) + '" target="_blank" rel="noopener">view advert</a> ' +
      '<button class="iconbtn" data-act="delete" title="Remove">🗑</button></td>';
    frag.appendChild(tr);
    return frag;
  }

  const hasData = !!(car.make || car.model || car.year || car.price);
  if (car.status === "error" && !hasData) {
    const tr = document.createElement("tr");
    tr.className = "sum-row";
    tr.dataset.id = car.id;
    tr.innerHTML =
      '<td class="caret-cell"></td>' +
      '<td class="muted">—</td>' +
      '<td class="status-error">error</td>' +
      '<td colspan="5" class="status-error">' + esc(car.error || "Analysis failed") +
      ' &nbsp; <a class="link" href="' + esc(car.url) + '" target="_blank" rel="noopener">view advert</a> ' +
      '<button class="iconbtn" data-act="reanalyze" title="Retry">↻</button>' +
      '<button class="iconbtn" data-act="delete" title="Remove">🗑</button></td>';
    frag.appendChild(tr);
    return frag;
  }

  const isOpen = expanded.has(car.id);
  const prioritySel = '<select class="priority ' + esc(car.priority) + '" data-act="priority">' +
    PRIORITIES.map((p) => '<option value="' + p + '"' + (p === car.priority ? " selected" : "") +
      ">" + p + "</option>").join("") + "</select>";
  const relaxedBadge = car.relaxed
    ? '<div class="relaxed-flag" title="' + esc("Re-evaluated with these criteria relaxed: " +
      (car.relaxed_flags || []).join("; ")) + '">⚖ relaxed</div>' : "";

  const sum = document.createElement("tr");
  sum.className = "sum-row" + (isOpen ? " open" : "");
  sum.dataset.id = car.id;
  sum.innerHTML =
    '<td class="caret-cell"><button class="iconbtn caret" data-act="toggle" title="Expand / collapse">' +
      (isOpen ? "▾" : "▸") + "</button></td>" +
    '<td class="fin-cell">' + finCellCompact(car) + "</td>" +
    '<td class="rel-cell">' + relCellCompact(car) + "</td>" +
    "<td>" + prioritySel + relaxedBadge + "</td>" +
    "<td>" + carNameCell(car) + "</td>" +
    "<td>" + esc(car.year || "—") +
      (car.mileage ? '<div class="muted">' + esc(car.mileage) + "</div>" : "") + "</td>" +
    "<td>" + esc(car.price || "—") + "</td>" +
    "<td>" + historySummaryCell(car) + "</td>";
  frag.appendChild(sum);

  if (isOpen) {
    const det = document.createElement("tr");
    det.className = "detail-row";
    det.dataset.id = car.id;
    det.innerHTML = '<td class="caret-cell"></td><td colspan="7">' + detailHTML(car) + "</td>";
    frag.appendChild(det);
  }
  return frag;
}

function render(cars) {
  currentCars = cars;
  rowsEl.innerHTML = "";
  carsById = {};
  for (const c of cars) carsById[c.id] = c;
  emptyEl.style.display = cars.length ? "none" : "block";
  const card = document.querySelector(".tablecard");
  if (card) card.style.display = cars.length ? "block" : "none";
  for (const car of sortCars(cars)) rowsEl.appendChild(renderRow(car));
  renderMap(cars);
}

// Re-render rows only (used when expanding/collapsing, so we don't refetch or redraw the map).
function rerenderRows() {
  rowsEl.innerHTML = "";
  for (const car of sortCars(currentCars)) rowsEl.appendChild(renderRow(car));
}

function setAllExpanded(open) {
  expanded.clear();
  if (open) for (const c of currentCars) if (c.status === "done" || c.status === "error") expanded.add(c.id);
  rerenderRows();
}

// ----------------------------------------------------------------- map
let map = null;
let markerLayer = null;
let tileLayer = null;
let routeLine = null;
let hoverKey = null;            // dealer key whose route is currently drawn (clicked)
const routeCache = {};          // dealer key -> { coords, miles, mins }

function clearRoute() {
  hoverKey = null;
  if (routeLine && map) { map.removeLayer(routeLine); routeLine = null; }
}

// On hover, fetch the actual driving route home -> dealer (OSRM public router,
// no API key) and draw it, with road distance + time added to the tooltip.
async function showRoute(marker, g) {
  const key = g.lat.toFixed(5) + "," + g.lng.toFixed(5);
  hoverKey = key;
  if (routeLine && map) { map.removeLayer(routeLine); routeLine = null; }

  let route = routeCache[key];
  if (!route) {
    try {
      const url = "https://router.project-osrm.org/route/v1/driving/" +
        HOME.lng + "," + HOME.lat + ";" + g.lng + "," + g.lat +
        "?overview=full&geometries=geojson";
      const res = await fetch(url);
      const data = await res.json();
      if (data && data.routes && data.routes[0]) {
        const r = data.routes[0];
        route = {
          coords: r.geometry.coordinates.map((c) => [c[1], c[0]]),  // [lng,lat] -> [lat,lng]
          miles: r.distance / 1609.34,
          mins: Math.round(r.duration / 60),
        };
        routeCache[key] = route;
      }
    } catch (e) { /* offline / OSRM unavailable: skip the line silently */ }
  }
  if (!route || hoverKey !== key) return;   // cursor moved away while loading

  routeLine = L.polyline(route.coords, {
    color: "#7c83ff", weight: 4, opacity: 0.9,
  }).addTo(map);
  routeLine.bringToFront();

  const hrs = Math.floor(route.mins / 60);
  const time = hrs ? hrs + "h " + (route.mins % 60) + "m" : route.mins + " min";
  const info = '<div class="muted" style="margin-top:6px">🚗 ' +
    route.miles.toFixed(1) + " mi · " + time + " by road from home</div>";
  marker.setTooltipContent(marker._tipBase.replace(/<\/div>\s*$/, info + "</div>"));
}

const TILES = {
  voyager: "https://{s}.basemaps.cartocdn.com/rastertiles/voyager/{z}/{x}/{y}{r}.png",
  dark: "https://{s}.basemaps.cartocdn.com/dark_all/{z}/{x}/{y}{r}.png",
};

function setTiles(name) {
  if (!map) return;
  if (tileLayer) map.removeLayer(tileLayer);
  tileLayer = L.tileLayer(TILES[name] || TILES.voyager, {
    attribution: "&copy; OpenStreetMap &copy; CARTO",
    subdomains: "abcd",
    maxZoom: 20,
  }).addTo(map);
  tileLayer.bringToBack();
}

function initMap() {
  if (typeof L === "undefined" || map) return;
  map = L.map("map", { zoomControl: true }).setView([HOME.lat, HOME.lng], 9);
  setTiles("voyager");
  markerLayer = L.layerGroup().addTo(map);
  L.circleMarker([HOME.lat, HOME.lng], {
    radius: 8, color: "#fff", weight: 3, fillColor: "#6366f1", fillOpacity: 1,
  }).addTo(map).bindTooltip("🏠 " + HOME.label, { direction: "top" });

  document.querySelectorAll(".seg-btn").forEach((btn) => {
    btn.addEventListener("click", () => {
      document.querySelectorAll(".seg-btn").forEach((b) => b.classList.remove("active"));
      btn.classList.add("active");
      setTiles(btn.dataset.tiles);
    });
  });
}

function renderMap(cars) {
  initMap();
  const noteEl = document.getElementById("map-note");
  if (!map || !markerLayer) {
    if (noteEl) noteEl.textContent = "Map unavailable (could not load Leaflet).";
    return;
  }
  markerLayer.clearLayers();
  clearRoute();

  // group done+geocoded cars by dealer location
  const groups = {};
  let mappable = 0;
  let pending = 0;
  const unlocated = [];
  for (const c of cars) {
    if (c.status === "analyzing") { pending++; continue; }
    if (typeof c.lat !== "number" || typeof c.lng !== "number") {
      const carHasData = !!(c.make || c.model || c.year);
      if (c.status === "done" || (c.status === "error" && carHasData)) {
        unlocated.push({
          name: [c.year, c.make, c.model].filter(Boolean).join(" ") || c.dealer || "a car",
          hasAddr: !!(c.dealer_postcode || c.dealer_address || c.location),
        });
      }
      continue;
    }
    const key = (c.dealer || "?") + "|" + c.lat.toFixed(4) + "," + c.lng.toFixed(4);
    if (!groups[key]) {
      groups[key] = { dealer: c.dealer, location: c.location, lat: c.lat, lng: c.lng, cars: [] };
    }
    groups[key].cars.push(c);
    mappable++;
  }

  const pts = [[HOME.lat, HOME.lng]];
  for (const key in groups) {
    const g = groups[key];
    const bestRank = g.cars.reduce((m, c) => Math.min(m, PRIORITY_ORDER[c.priority] ?? 9), 9);
    const color = PRIORITY_COLOR[PRIORITIES[bestRank]] || "#6b7280";
    const items = g.cars.map((c) =>
      '<li><span class="dot" style="background:' + (PRIORITY_COLOR[c.priority] || "#6b7280") + '"></span>' +
      esc([c.year, c.model, c.trim].filter(Boolean).join(" ") || c.make || "Car") +
      (c.price ? " — " + esc(c.price) : "") +
      (c.mileage ? " · " + esc(c.mileage) : "") +
      (relScore(c) != null ? " · ⚙" + relScore(c) + "/10" : "") +
      " · " + esc(c.priority) + "</li>"
    ).join("");
    const tip =
      '<div class="maptip"><strong>' + esc(g.dealer || "Dealer") + "</strong>" +
      (g.location ? '<div class="muted">' + esc(g.location) + "</div>" : "") +
      "<ul>" + items + "</ul></div>";
    const marker = L.circleMarker([g.lat, g.lng], {
      radius: 9, color: "#fff", weight: 2, fillColor: color, fillOpacity: 0.95,
    }).addTo(markerLayer).bindTooltip(tip, { direction: "top", opacity: 1 });
    marker._tipBase = tip;
    marker.on("click", () => {
      const key = g.lat.toFixed(5) + "," + g.lng.toFixed(5);
      if (hoverKey === key && routeLine) clearRoute();   // click again to hide
      else showRoute(marker, g);
    });
    pts.push([g.lat, g.lng]);
  }

  if (pts.length > 1) {
    try { map.fitBounds(pts, { padding: [40, 40], maxZoom: 12 }); } catch (e) { /* ignore */ }
  }

  if (noteEl) {
    const bits = [mappable + " car" + (mappable === 1 ? "" : "s") + " on map"];
    if (pending) bits.push(pending + " still analyzing");
    let html = esc(bits.join(" · ")) +
      ". Hover a pin for the cars there; click it to draw the driving route home (click again to hide).";
    if (unlocated.length) {
      const names = esc(unlocated.map((u) => u.name).join(", "));
      const anyNoAddr = unlocated.some((u) => !u.hasAddr);
      const advice = anyNoAddr
        ? " — no stored address (old server build): restart the server, then re-analyze (↻) it."
        : " — click 📍 on its row to retry locating it.";
      html += ' <span class="warn">⚠ ' + unlocated.length + " couldn't be located (" +
        names + ")" + advice + "</span>";
    }
    noteEl.innerHTML = html;
  }
}

async function refresh() {
  if (SHARED) { render(window.SHARED_CARS); return; }
  let cars;
  try {
    cars = await api("GET", "/api/cars");
  } catch (e) {
    showMsg(e.message, true);
    return;
  }
  render(cars);
  const anyAnalyzing = cars.some((c) => c.status === "analyzing");
  if (anyAnalyzing && !pollTimer) {
    pollTimer = setInterval(refresh, 3000);
  } else if (!anyAnalyzing && pollTimer) {
    clearInterval(pollTimer);
    pollTimer = null;
  }
}

async function addCar() {
  if (SHARED) return;
  const url = urlEl.value.trim();
  if (!url) { showMsg("Paste a listing link (Autotrader, AA Cars, heycar, cinch, Motors, Motorpoint, Zuto).", true); return; }
  addBtn.disabled = true;
  showMsg("Adding…");
  try {
    await api("POST", "/api/cars", { url });
    urlEl.value = "";
    showMsg("Added — analyzing in the background.");
    await refresh();
  } catch (e) {
    showMsg(e.message, true);
  } finally {
    addBtn.disabled = false;
  }
}

// event delegation for row actions
rowsEl.addEventListener("click", async (ev) => {
  const btn = ev.target.closest("[data-act]");
  if (!btn) return;
  const tr = ev.target.closest("tr");
  const id = tr && tr.dataset.id;
  if (!id) return;
  const act = btn.dataset.act;
  try {
    if (act === "toggle") {
      if (expanded.has(id)) expanded.delete(id); else expanded.add(id);
      rerenderRows();
      return;
    } else if (act === "delete") {
      if (!confirm("Remove this car from your list?")) return;
      await api("DELETE", "/api/cars/" + id);
      await refresh();
    } else if (act === "reanalyze") {
      await api("POST", "/api/cars/" + id + "/reanalyze");
      await refresh();
    } else if (act === "relax") {
      showMsg("Re-evaluating with the failed criteria relaxed…");
      await api("POST", "/api/cars/" + id + "/relax");
      await refresh();
    } else if (act === "checklist") {
      openChecklist(carsById[id]);
      return;
    } else if (act === "facts") {
      const car = carsById[id] || {};
      const facts = window.prompt(
        "Add info you've CONFIRMED for this car (e.g. from calling the dealer or a viewing).\n" +
        "It overrides the listing's blanks/Unknowns and the car is re-evaluated (priority, " +
        "flags and reliability).\n" +
        "Separate multiple facts with ';'. Examples:\n" +
        "  Android Auto: Yes (confirmed) ; Full service history ; Cambelt done at 40k\n\n" +
        "Edit or clear below, then OK:",
        car.known_facts || "");
      if (facts === null) return;            // cancelled
      showMsg("Re-evaluating with your confirmed info…");
      await api("POST", "/api/cars/" + id + "/facts", { facts: facts });
      await refresh();
    } else if (act === "geocode") {
      showMsg("Locating dealer…");
      await api("POST", "/api/cars/" + id + "/geocode");
      setTimeout(refresh, 1500);
      setTimeout(() => { refresh(); showMsg(""); }, 4500);
    } else if (act === "plate") {
      showMsg("Reading the number plate from the advert photos (~15–30s)…");
      const r = await api("POST", "/api/cars/" + id + "/plate");
      if (r && r.reg) {
        showMsg("Plate: " + r.reg + (r.reg_confidence === "low" ? " (low confidence — verify)" : ""));
      } else {
        showMsg("No plate read — " + ((r && r.reg_note) || "not legible in the photos"));
      }
      await refresh();
    } else if (act === "history") {
      showMsg("Reading the plate (if needed), checking Total Car Check, then re-evaluating…");
      const r = await api("POST", "/api/cars/" + id + "/history");
      if (r && r.ok && r.history) {
        showMsg((r.reg ? r.reg + " — " : "") + (r.history.summary || "History retrieved") +
          (r.reevaluating ? " · re-scoring with this info…" : ""));
      } else {
        showMsg((r && r.note) || "Couldn't look up history.");
      }
      await refresh();
    }
  } catch (e) {
    showMsg(e.message, true);
  }
});

rowsEl.addEventListener("change", async (ev) => {
  const el = ev.target;
  if (!el.dataset || el.dataset.act !== "priority") return;
  const tr = el.closest("tr");
  const id = tr && tr.dataset.id;
  if (!id) return;
  try {
    await api("PATCH", "/api/cars/" + id, { priority: el.value });
    await refresh();
  } catch (e) {
    showMsg(e.message, true);
  }
});

rowsEl.addEventListener("blur", async (ev) => {
  const el = ev.target;
  if (!el.dataset || el.dataset.act !== "notes") return;
  const tr = el.closest("tr");
  const id = tr && tr.dataset.id;
  if (!id) return;
  try {
    await api("PATCH", "/api/cars/" + id, { notes: el.value });
  } catch (e) {
    showMsg(e.message, true);
  }
}, true);

addBtn.addEventListener("click", addCar);
urlEl.addEventListener("keydown", (e) => { if (e.key === "Enter") addCar(); });

// Clicking anywhere on a collapsed summary row (except an interactive control) toggles it.
rowsEl.addEventListener("click", (ev) => {
  if (ev.target.closest("[data-act], a, select, textarea, button")) return;
  const tr = ev.target.closest("tr.sum-row");
  const id = tr && tr.dataset.id;
  if (!id || !carsById[id]) return;
  if (expanded.has(id)) expanded.delete(id); else expanded.add(id);
  rerenderRows();
});

const expandAllBtn = $("#expand-all");
if (expandAllBtn) expandAllBtn.addEventListener("click", () => setAllExpanded(true));
const collapseAllBtn = $("#collapse-all");
if (collapseAllBtn) collapseAllBtn.addEventListener("click", () => setAllExpanded(false));

const exportBtn = $("#export");
if (exportBtn) exportBtn.addEventListener("click", () => { window.location = "/api/export.xlsx"; });

const shareBtn = $("#share");
if (shareBtn) shareBtn.addEventListener("click", () => { window.location = "/api/share.html"; });

const scoreRelBtn = $("#score-rel");
if (scoreRelBtn) scoreRelBtn.addEventListener("click", async () => {
  if (SHARED) return;
  scoreRelBtn.disabled = true;
  showMsg("Scoring every car for reliability (one Claude call, ~20–40s)…");
  try {
    const r = await api("POST", "/api/reliability");
    const n = (r && r.scored) || 0;
    showMsg("Reliability scored for " + n + " car" + (n === 1 ? "" : "s") +
      " — list now ranked by finance-fundability, then reliability.");
    await refresh();
  } catch (e) {
    showMsg(e.message, true);
  } finally {
    scoreRelBtn.disabled = false;
  }
});

const historyAllBtn = $("#history-all");
if (historyAllBtn) historyAllBtn.addEventListener("click", async () => {
  if (SHARED) return;
  historyAllBtn.disabled = true;
  try {
    const r = await api("POST", "/api/history-all");
    const n = (r && r.queued) || 0;
    if (n === 0) {
      showMsg((r && r.note) || "Nothing to check.");
    } else {
      showMsg("Checking history for " + n + " car" + (n === 1 ? "" : "s") +
        " in the background (plate → Total Car Check → re-score). This runs one at a time and " +
        "can take a while — rows will update as each finishes.");
      await refresh();  // rows flip to 'analyzing'; polling then tracks progress
    }
  } catch (e) {
    showMsg(e.message, true);
  } finally {
    historyAllBtn.disabled = false;
  }
});

const checkDealersBtn = $("#check-dealers");
if (checkDealersBtn) checkDealersBtn.addEventListener("click", async () => {
  if (SHARED) return;
  checkDealersBtn.disabled = true;
  showMsg("Researching every dealer's reputation + finance-broker (Zuto/CarFinance247) " +
    "fundability (one web-enabled Claude call, ~1–4 min)…");
  try {
    const r = await api("POST", "/api/dealercheck");
    const n = (r && r.checked) || 0;
    showMsg("Dealer fundability checked for " + n + " car" + (n === 1 ? "" : "s") +
      " — list now ranked by finance-fundability first.");
    await refresh();
  } catch (e) {
    showMsg(e.message, true);
  } finally {
    checkDealersBtn.disabled = false;
  }
});

// ----------------------------------------------------------------- viewing checklist
function isUnknown(v) {
  return !String(v || "").trim() || /^(unknown|n\/?a)$|not stated|unconfirmed/i.test(String(v));
}

// Build a car-specific viewing checklist as Markdown (engine watch-items, the unmet/unknown
// criteria, plus standard used-car inspection + test-drive steps). Pure client-side, no Claude.
// Uses `- [ ]` task syntax so it pastes into Notes / any markdown app as a tickable list.
function buildChecklistMd(car) {
  const title = [car.year, car.make, car.model, car.trim].filter(Boolean).join(" ") || "Car";
  const hasNav = car.android_auto === "Yes" || car.sat_nav === "Yes";

  // 1. Confirm-before-you-go — driven by this car's gaps
  const before = [];
  if (!hasNav)
    before.push("Confirm navigation: built-in sat-nav OR Android Auto/CarPlay (a hard requirement).");
  if (isUnknown(car.service_history))
    before.push("Ask for proof of FULL service history — stamps, dates and mileages; when was the last service?");
  if (isUnknown(car.owners))
    before.push("Confirm number of previous owners.");
  if (isUnknown(car.warranty))
    before.push("Confirm what warranty is included, how long, and what it covers (parts & labour).");
  (car.criteria_flags || []).forEach((f) => before.push("Resolve criteria flag: " + f));
  if (car.known_facts)
    before.push("Re-verify in person the info you were told: " + car.known_facts);

  // 2. Engine & mechanical — the car/engine-specific watch-out list
  const engineLead = [
    "Arrive with the engine COLD — start it yourself and listen for rattle on cold start " +
      "(timing chain / wet belt) and watch for blue/white smoke.",
    "Check oil level & condition (no mayonnaise under the filler cap), coolant level and colour.",
    "No warning lights remain lit after start-up (engine management, airbag, ABS).",
  ];
  const engine = engineLead.concat((car.watch_out || []).slice());

  // 3. Documents & history
  const docs = [
    "V5C logbook present; registered keeper details and VIN match the car (windscreen + door VIN).",
    "Recorded number of owners matches the V5C.",
    "Check the full MOT history online (gov.uk) — note past advisories/failures and current expiry.",
    "Run an HPI/finance/write-off check: no outstanding finance, not Cat S/N/insurance loss, not stolen.",
    "Two keys, service book / digital service records, handbook, and the locking wheel-nut key.",
  ];

  // 4. Test drive
  const drive = [
    "Drive a proper mix of roads (incl. a faster A-road) — not just around the forecourt.",
    /man/i.test(car.transmission || "")
      ? "Manual: clutch bites cleanly (not too high / slipping); all gears + reverse select smoothly."
      : "Gearbox: smooth shifts, no shudder, hesitation or flaring.",
    "Brakes pull up straight with no vibration or squeal; handbrake holds on a slope.",
    "Steering self-centres, no pulling, no knocks/clunks over bumps (suspension).",
    "All electrics: windows, A/C blows cold, lights, parking sensors/camera, infotainment — " +
      "and pair your phone to test " + (hasNav ? "the nav / Android Auto" : "Android Auto/CarPlay") + ".",
  ];

  // 5. Bodywork & tyres
  const body = [
    "Walk around in daylight: even panel gaps, matching paint (overspray/orange-peel = past repair).",
    "Check for rust and corrosion, especially wheel arches, sills and under the boot floor.",
    "All four tyres: legal/healthy tread (>3mm ideal), matching reputable brands, no cracks/bulges.",
    "Alloys for kerb damage; look under the car for oil/coolant leaks.",
  ];

  // 6. The deal
  const deal = [
    "Negotiate on the " + (car.price || "price") + " — use any advisories or issues you find as leverage.",
    "Confirm the TOTAL drive-away price: any admin, delivery or 'prep' fees on top?",
    "Get any promises (cambelt change, service, repairs) in writing before paying anything.",
    "Don't pay a holding deposit until you've seen it; consider an independent / AA / RAC inspection.",
  ];

  const sec = (h, items) =>
    items.length ? "\n## " + h + "\n" + items.map((t) => "- [ ] " + t).join("\n") + "\n" : "";

  const facts = [];
  if (relScore(car) != null) facts.push("**Reliability " + relScore(car) + "/10**");
  if (car.price) facts.push("**" + car.price + "**");
  const meta = [car.mileage, car.engine, car.fuel, car.transmission].filter(Boolean).join(" · ");
  const dealerLine = [car.dealer, car.location, car.distance].filter(Boolean).join(" · ");

  let md = "# Viewing checklist — " + title + "\n";
  if (facts.length) md += "\n" + facts.join(" · ") + "\n";
  if (meta) md += meta + "\n";
  if (dealerLine) md += dealerLine + "\n";
  if (car.url) md += "[View the advert](" + car.url + ")\n";
  if (car.fit_summary) md += "\n> " + car.fit_summary + "\n";
  md += sec("① Confirm before you go / on arrival", before);
  md += sec("② Engine & mechanical (specific to this car)", engine);
  md += sec("③ Documents & history", docs);
  md += sec("④ Test drive", drive);
  md += sec("⑤ Bodywork, tyres & underneath", body);
  md += sec("⑥ The deal", deal);
  return md;
}

function slugify(s) {
  return String(s || "car").toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-+|-+$/g, "") || "car";
}

// Download the checklist as a .md file (so it pastes into Notes as a tickable list).
function openChecklist(car) {
  if (!car) return;
  const md = buildChecklistMd(car);
  const fname = "checklist-" + slugify([car.make, car.model, car.year].filter(Boolean).join("-")) + ".md";
  const blob = new Blob([md], { type: "text/markdown;charset=utf-8" });
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = fname;
  document.body.appendChild(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
  showMsg("Checklist saved as " + fname + " — open it and paste into Notes.");
}

// Detect a stale (un-restarted) server: its build must expose geocoding + the address fields.
async function checkHealth() {
  if (SHARED) return;
  const banner = document.getElementById("banner");
  if (!banner) return;
  const stale =
    '⚠ The server is running an <strong>older build</strong> without map/geocoding support. ' +
    "Stop it (Ctrl-C in its terminal) and run <code>python3 server.py</code> again, then " +
    "re-analyze (↻) or re-add any car that won't locate. (Python changes need a restart; " +
    "refreshing the page only updates the UI.)";
  try {
    const h = await api("GET", "/api/health");
    const ok = h && Array.isArray(h.fields) && h.fields.includes("dealer_postcode") &&
      h.has_geocode && h.reliability && h.finance;
    banner.style.display = ok ? "none" : "block";
    if (!ok) banner.innerHTML = stale;
  } catch (e) {
    banner.style.display = "block";
    banner.innerHTML = stale;
  }
}

checkHealth();
refresh();
