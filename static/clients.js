// Clients: click the map to place one; circles are the geofences.

const map = makeMap(), layer = L.layerGroup().addTo(map);
let place = null, preview = null, fitted = false;

function status(text, bad) { $("status").textContent = text; $("status").className = bad ? "err" : "ok"; }
function draw() {
  if (preview) preview.remove();
  if (place) preview = L.circle(place, { radius: Number($("radius").value) || 150, color: "#f47230", dashArray: "6 6" }).addTo(map);
}
map.on("click", (e) => { place = e.latlng; $("place").textContent = `Place: ${place.lat.toFixed(5)}, ${place.lng.toFixed(5)}`; draw(); });
$("radius").oninput = draw;

async function load() {
  const all = await getJSON("/api/clients");
  layer.clearLayers();
  all.forEach((c) => L.circle([c.lat, c.lon], { radius: c.radius_m, color: "#1f6feb" }).bindTooltip(esc(c.name)).addTo(layer));
  $("list").innerHTML = all.map((c) => `<div class="vcard" data-id="${c.id}" data-lat="${c.lat}" data-lon="${c.lon}"><div class="vtop"><b>${esc(c.name)}</b>
    <button class="danger" data-name="${esc(c.name)}">Delete</button></div>
    <div class="vrow"><span>${c.last ? `Last visit ${esc(c.last.arrive.slice(0, 16).replace("T", " "))}, ${dur(c.last.duration_s)}` : "No visit in the last 30 days"}</span></div>
    ${c.last ? `<div class="vrow"><span>${esc(c.last.device)}</span></div>` : ""}</div>`).join("") || `<p class="hint">No clients yet.</p>`;
  if (all.length && !fitted) { map.fitBounds(all.map((c) => [c.lat, c.lon]), { padding: [60, 60], maxZoom: 15 }); fitted = true; }
}
$("add").onsubmit = async (e) => {
  e.preventDefault();
  if (!place) return status("Click the map to choose the place first.", true);
  const r = await fetch("/api/clients", { method: "POST", headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ name: $("name").value, radius_m: $("radius").value, lat: place.lat, lon: place.lng }) });
  if (!r.ok) return status((await r.json()).error, true);
  status("Added " + $("name").value);
  $("name").value = ""; place = null; $("place").textContent = "Click the map to choose the place.";
  if (preview) preview.remove();
  load();
};
$("list").onclick = async (e) => {
  const card = e.target.closest(".vcard");
  if (!card) return;
  if (!e.target.dataset.name) return map.setView([card.dataset.lat, card.dataset.lon], 16);
  if (!confirm(`Delete ${e.target.dataset.name}? Its automatic visit times disappear from the reports.`)) return;
  await fetch("/api/clients/" + card.dataset.id, { method: "DELETE" });
  load();
};
load();
