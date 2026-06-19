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

function sortCars(cars) {
  return cars.slice().sort((a, b) => {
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

function renderRow(car) {
  const tr = document.createElement("tr");
  tr.dataset.id = car.id;

  if (car.status === "analyzing") {
    tr.innerHTML =
      '<td><span class="spinner"></span></td>' +
      '<td colspan="9" class="muted">Analyzing… fetching the listing and researching the engine ' +
      '(this can take up to a minute). <a class="link" href="' + esc(car.url) +
      '" target="_blank" rel="noopener">view advert</a></td>' +
      '<td class="row-actions"><button class="iconbtn" data-act="delete" title="Remove">🗑</button></td>';
    return tr;
  }

  const hasData = !!(car.make || car.model || car.year || car.price);

  // Only show a bare error row when the analysis failed before producing any data.
  // If we already have a saved analysis (e.g. a later re-analyze hit a usage limit),
  // show the data and surface the failure as a small inline warning instead.
  if (car.status === "error" && !hasData) {
    tr.innerHTML =
      '<td class="status-error">error</td>' +
      '<td colspan="9" class="status-error">' + esc(car.error || "Analysis failed") +
      ' &nbsp; <a class="link" href="' + esc(car.url) + '" target="_blank" rel="noopener">view advert</a></td>' +
      '<td class="row-actions">' +
      '<button class="iconbtn" data-act="reanalyze" title="Retry">↻</button>' +
      '<button class="iconbtn" data-act="delete" title="Remove">🗑</button></td>';
    return tr;
  }

  // done, or error-with-saved-data
  const dest = car.dealer_postcode || car.dealer_address || car.location ||
    [car.dealer, "UK"].filter(Boolean).join(", ");
  const dirLink = dest
    ? '<a class="link" href="https://www.google.com/maps/dir/?api=1&origin=' +
      encodeURIComponent("HP12 3BG") + "&destination=" + encodeURIComponent(dest) +
      '" target="_blank" rel="noopener">🧭 directions ↗</a><br>'
    : "";

  const prioritySel =
    '<select class="priority ' + esc(car.priority) + '" data-act="priority">' +
    PRIORITIES.map((p) =>
      '<option value="' + p + '"' + (p === car.priority ? " selected" : "") + ">" + p + "</option>"
    ).join("") + "</select>";

  const relaxedBadge = car.relaxed
    ? '<div class="relaxed-flag" title="' +
      esc("Re-evaluated with these criteria relaxed: " + (car.relaxed_flags || []).join("; ")) +
      '">⚖ relaxed</div>'
    : "";

  const nav = [];
  if (car.android_auto && car.android_auto !== "No" && car.android_auto !== "Unknown")
    nav.push("Android Auto");
  if (car.sat_nav && car.sat_nav !== "No" && car.sat_nav !== "Unknown")
    nav.push("Sat-nav");
  const navText = nav.length ? nav.join(" + ")
    : (car.android_auto === "Unknown" && car.sat_nav === "Unknown" ? "?" : "None");

  tr.innerHTML =
    "<td>" + prioritySel + relaxedBadge + "</td>" +
    '<td><div class="car-name">' + esc([car.make, car.model].filter(Boolean).join(" ") || "Car") +
      '</div><div class="car-trim">' + esc(car.trim || "") + "</div>" +
      (car.status === "error"
        ? '<div class="row-warn" title="' + esc(car.error || "") +
          '">⚠ last re-analyze failed — showing saved data. ↻ to retry.</div>'
        : "") +
      '<textarea class="notes" data-act="notes" placeholder="notes…">' + esc(car.notes || "") +
      "</textarea></td>" +
    "<td>" + esc(car.year || "—") + "</td>" +
    "<td>" + esc(car.mileage || "—") + "</td>" +
    "<td>" + esc(car.engine || "—") +
      (car.fuel ? '<div class="muted">' + esc(car.fuel) + "</div>" : "") + "</td>" +
    "<td>" + esc(car.price || "—") + "</td>" +
    '<td>' + esc(car.dealer || "—") +
      '<div class="muted">' + esc([car.location, car.distance].filter(Boolean).join(" · ")) +
      (car.dealer_rating ? " · " + esc(car.dealer_rating) + "★" : "") + "</div></td>" +
    "<td>" + esc(navText) + "</td>" +
    "<td>" + listHTML(car.watch_out, "watch") + "</td>" +
    "<td>" + listHTML(car.criteria_flags, "flags") +
      (car.fit_summary ? '<div class="fit">' + esc(car.fit_summary) + "</div>" : "") + "</td>" +
    '<td class="row-actions">' +
      '<a class="link" href="' + esc(car.url) + '" target="_blank" rel="noopener">advert ↗</a><br>' +
      dirLink +
      (typeof car.lat !== "number" && (car.dealer_postcode || car.dealer_address || car.location)
        ? '<button class="iconbtn" data-act="geocode" title="Locate on map">📍</button>' : "") +
      (car.criteria_flags && car.criteria_flags.length
        ? '<button class="iconbtn" data-act="relax" title="Re-evaluate, relaxing the failed criteria">⚖</button>'
        : "") +
      '<button class="iconbtn" data-act="reanalyze" title="Re-analyze">↻</button>' +
      '<button class="iconbtn" data-act="delete" title="Remove">🗑</button></td>';
  return tr;
}

function render(cars) {
  rowsEl.innerHTML = "";
  emptyEl.style.display = cars.length ? "none" : "block";
  const card = document.querySelector(".tablecard");
  if (card) card.style.display = cars.length ? "block" : "none";
  for (const car of sortCars(cars)) rowsEl.appendChild(renderRow(car));
  renderMap(cars);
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
  if (!url) { showMsg("Paste an Autotrader link first.", true); return; }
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
    if (act === "delete") {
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
    } else if (act === "geocode") {
      showMsg("Locating dealer…");
      await api("POST", "/api/cars/" + id + "/geocode");
      setTimeout(refresh, 1500);
      setTimeout(() => { refresh(); showMsg(""); }, 4500);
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

const exportBtn = $("#export");
if (exportBtn) exportBtn.addEventListener("click", () => { window.location = "/api/export.xlsx"; });

const shareBtn = $("#share");
if (shareBtn) shareBtn.addEventListener("click", () => { window.location = "/api/share.html"; });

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
    const ok = h && Array.isArray(h.fields) && h.fields.includes("dealer_postcode") && h.has_geocode;
    banner.style.display = ok ? "none" : "block";
    if (!ok) banner.innerHTML = stale;
  } catch (e) {
    banner.style.display = "block";
    banner.innerHTML = stale;
  }
}

checkHealth();
refresh();
