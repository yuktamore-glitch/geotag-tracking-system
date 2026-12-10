// Geotag Tracking System - front end (Leaflet map + API calls)

const map = L.map("map").setView([20.5937, 78.9629], 5); // India
L.tileLayer("https://tile.openstreetmap.org/{z}/{x}/{y}.png", {
  referrerPolicy: "strict-origin-when-cross-origin",  // see common.js
  maxZoom: 19,
  attribution: "&copy; OpenStreetMap contributors",
}).addTo(map);

const layer = L.layerGroup().addTo(map);
const COLORS = ["#1f6feb", "#e8590c", "#2f9e44", "#ae3ec9", "#c92a2a", "#0c8599", "#f08c00"];
const deviceColor = {};
const markers = {};
let autoTimer = null;

const $ = (id) => document.getElementById(id);
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);

function colorFor(device) {
  if (!deviceColor[device]) deviceColor[device] = COLORS[Object.keys(deviceColor).length % COLORS.length];
  return deviceColor[device];
}

function status(msg, kind = "ok") {
  const el = $("status");
  el.textContent = msg;
  el.className = kind;
}

function fmtTime(iso) {
  return iso ? iso.replace("T", " ") : "";
}

async function loadPoints(fit = false) {
  const filter = $("filter").value;
  const [points, stats] = await Promise.all([
    fetch("/api/points" + (filter ? "?device=" + encodeURIComponent(filter) : "")).then((r) => r.json()),
    fetch("/api/stats").then((r) => r.json()),
  ]);

  // device dropdowns
  const devices = stats.map((s) => s.device);
  $("device-list").innerHTML = devices.map((d) => `<option value="${esc(d)}">`).join("");
  $("filter").innerHTML = `<option value="">All devices</option>` +
    devices.map((d) => `<option ${d === filter ? "selected" : ""} value="${esc(d)}">${esc(d)}</option>`).join("");

  $("stats").innerHTML = stats
    .filter((s) => !filter || s.device === filter)
    .map((s) => `<div><span style="color:${colorFor(s.device)}">&#9679;</span> <b style="flex:1;margin-left:6px">${esc(s.device)}</b>
                 <span>${s.points} pts &middot; ${s.distance_km.toFixed(2)} km</span></div>`).join("") ||
    `<p class="hint">No points yet.</p>`;

  // map
  layer.clearLayers();
  const byDevice = {};
  points.forEach((p) => {
    const c = colorFor(p.device);
    const m = L.circleMarker([p.lat, p.lon], { radius: 8, color: "#fff", weight: 2, fillColor: c, fillOpacity: 0.95 });
    const img = p.filename ? `<img src="/uploads/${encodeURIComponent(p.filename)}" alt="">` : "";
    m.bindPopup(`<div class="popup">${img}<b>${esc(p.label)}</b><br>
      ${p.source === "photo" ? "Photo geotag" : "Check-in"} &middot; ${esc(p.device)}<br>
      ${p.lat.toFixed(6)}, ${p.lon.toFixed(6)}${p.altitude != null ? ` &middot; ${p.altitude.toFixed(0)} m` : ""}<br>
      <small>${esc(fmtTime(p.recorded_at))}</small></div>`);
    m.addTo(layer);
    markers[p.id] = m;
    (byDevice[p.device] ||= []).push([p.lat, p.lon]);
  });
  if ($("show-track").checked) {
    Object.entries(byDevice).forEach(([d, pts]) => {
      if (pts.length > 1) L.polyline(pts, { color: colorFor(d), weight: 3, opacity: 0.7, dashArray: "6 6" }).addTo(layer);
    });
  }
  if (fit && points.length) map.fitBounds(points.map((p) => [p.lat, p.lon]), { padding: [40, 40], maxZoom: 16 });

  // list (newest first)
  $("count").textContent = `(${points.length})`;
  $("points").innerHTML = points.slice().reverse().map((p) => `
    <li data-id="${p.id}">
      ${p.filename ? `<img src="/uploads/${encodeURIComponent(p.filename)}" alt="">` : `<span class="dot">&#128205;</span>`}
      <div class="meta"><b>${esc(p.label)}</b><span>${esc(p.device)} &middot; ${esc(fmtTime(p.recorded_at))}</span></div>
      <button class="danger" data-del="${p.id}" title="Delete">&#10005;</button>
    </li>`).join("");
}

$("points").addEventListener("click", async (e) => {
  const del = e.target.closest("[data-del]");
  if (del) {
    e.stopPropagation();
    if (!confirm("Delete this point?")) return;
    await fetch("/api/points/" + del.dataset.del, { method: "DELETE" });
    status("Point deleted.");
    return loadPoints();
  }
  const li = e.target.closest("li");
  if (li && markers[li.dataset.id]) {
    const m = markers[li.dataset.id];
    map.setView(m.getLatLng(), Math.max(map.getZoom(), 16));
    m.openPopup();
  }
});

$("upload-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  const files = $("photos").files;
  if (!files.length) return status("Choose one or more photos first.", "err");
  const fd = new FormData();
  [...files].forEach((f) => fd.append("photos", f));
  fd.append("device", $("device").value);
  status("Uploading...");
  const res = await fetch("/api/upload", { method: "POST", body: fd }).then((r) => r.json());
  let msg = `Pinned ${res.saved.length} photo(s).`;
  if (res.skipped.length) msg += ` Skipped ${res.skipped.length}: ` + res.skipped.map((s) => `${s.file} (${s.reason})`).join(", ");
  status(msg, res.saved.length ? "ok" : "err");
  $("photos").value = "";
  loadPoints(true);
});

async function saveCheckin(lat, lon, accuracy, label) {
  const res = await fetch("/api/checkin", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ lat, lon, accuracy, device: $("device").value, label: label || $("label").value || "Check-in" }),
  });
  if (!res.ok) return status((await res.json()).error || "Could not save.", "err");
  status(`Saved ${lat.toFixed(5)}, ${lon.toFixed(5)}`);
  loadPoints();
}

function checkInHere() {
  if (!navigator.geolocation) return status("This browser cannot share its location.", "err");
  status("Getting your location...");
  navigator.geolocation.getCurrentPosition(
    (pos) => {
      saveCheckin(pos.coords.latitude, pos.coords.longitude, pos.coords.accuracy);
      map.setView([pos.coords.latitude, pos.coords.longitude], 16);
    },
    (err) => status("Location error: " + err.message, "err"),
    { enableHighAccuracy: true, timeout: 15000 }
  );
}

$("checkin-btn").addEventListener("click", checkInHere);
$("auto").addEventListener("change", (e) => {
  clearInterval(autoTimer);
  if (e.target.checked) { checkInHere(); autoTimer = setInterval(checkInHere, 30000); }
});

map.on("click", (e) => {
  const label = prompt(`Add a point at ${e.latlng.lat.toFixed(5)}, ${e.latlng.lng.toFixed(5)}?\nNote:`, "Manual point");
  if (label !== null) saveCheckin(e.latlng.lat, e.latlng.lng, null, label);
});

$("filter").addEventListener("change", () => loadPoints(true));
$("show-track").addEventListener("change", () => loadPoints());

loadPoints(true);
