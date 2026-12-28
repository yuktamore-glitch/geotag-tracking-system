// Live map for the manager: where is every vehicle right now?

const map = makeMap();
const markers = {};
const routes = {};
let selected = null;
let firstLoad = true;

const STATUS = {
  moving: { color: "#2f9e44", label: "Moving" },
  stopped: { color: "#f08c00", label: "Stopped" },
  offline: { color: "#868e96", label: "Offline" },
};

// move a marker smoothly to its new place instead of jumping
function glide(marker, to) {
  const from = marker.getLatLng(), t0 = performance.now();
  cancelAnimationFrame(marker._glide);
  if (document.hidden || matchMedia("(prefers-reduced-motion: reduce)").matches) return marker.setLatLng(to);
  const step = (now) => {
    const f = Math.min(Math.max((now - t0) / 1500, 0), 1);
    marker.setLatLng([from.lat + (to[0] - from.lat) * f, from.lng + (to[1] - from.lng) * f]);
    if (f < 1) marker._glide = requestAnimationFrame(step);
  };
  marker._glide = requestAnimationFrame(step);
}

async function refresh() {
  let data;
  try { data = await getJSON("/api/live"); } catch (e) { return; }
  $("updated").textContent = "last update " + hm(data.now) + ":" + data.now.slice(17, 19);
  const vs = data.vehicles.sort((a, b) => a.seconds_ago - b.seconds_ago);

  vs.forEach((v) => {
    const st = STATUS[v.status];
    const icon = pin(st.color, v.status === "moving" ? "🚗" : v.status === "stopped" ? "⏸" : "•", 32);
    const popup = `<b>${esc(v.device)}</b><br>${st.label}${v.status === "moving" ? ` · ${v.speed_kmh} km/h` : ""}<br>
      Last update: ${esc(v.last_seen.replace("T", " "))} (${ago(v.seconds_ago)})<br>
      Today: <b>${v.today_km.toFixed(2)} km</b>${v.battery != null ? ` · battery ${Math.round(v.battery)}%` : ""}<br>
      <a href="${gmaps(v.lat, v.lon)}" target="_blank">Open in Google Maps</a> ·
      <a href="/report?device=${encodeURIComponent(v.device)}">Today's report</a>`;
    if (!markers[v.device]) markers[v.device] = L.marker([v.lat, v.lon]).addTo(map);
    glide(markers[v.device], [v.lat, v.lon]);
    markers[v.device].setIcon(icon).bindPopup(popup);

    if (routes[v.device]) routes[v.device].setLatLngs(v.today_route);
    else routes[v.device] = L.polyline(v.today_route, { color: colorFor(v.device), weight: 4, opacity: 0.75 }).addTo(map);
  });

  $("vehicles").innerHTML = vs.length ? vs.map((v) => {
    const st = STATUS[v.status];
    return `<div class="vcard ${v.device === selected ? "sel" : ""}" data-device="${esc(v.device)}">
      <div class="vtop"><span class="swatch" style="background:${colorFor(v.device)}"></span><b>${esc(v.device)}</b>
        <span class="pill" style="background:${st.color}">${st.label}</span></div>
      <div class="vrow"><span>${v.on_duty ? "On duty since " + hm(v.trip_started_at) : "Off duty"}</span>
        <span>${ago(v.seconds_ago)}</span></div>
      <div class="vrow"><span><b>${v.today_km.toFixed(2)}</b> km today</span>
        <span>${v.status === "moving" ? v.speed_kmh + " km/h" : ""}${v.battery != null ? " 🔋" + Math.round(v.battery) + "%" : ""}</span></div>
    </div>`;
  }).join("") : `<p class="hint">No vehicle has sent a location yet. Open the <b>Tracker</b> page on a phone and tap Start day.</p>`;

  if (selected && markers[selected]) map.panTo(markers[selected].getLatLng());
  else if ((firstLoad || $("follow").checked) && vs.length) {
    const b = L.latLngBounds(vs.map((v) => [v.lat, v.lon]));
    vs.forEach((v) => v.today_route.length && b.extend(L.latLngBounds(v.today_route)));
    map.fitBounds(b, { padding: [50, 50], maxZoom: 16 });
  }
  firstLoad = false;
}

$("vehicles").addEventListener("click", (e) => {
  const card = e.target.closest(".vcard");
  if (!card) return;
  const d = card.dataset.device;
  selected = selected === d ? null : d;
  if (selected) {
    $("follow").checked = false;
    map.setView(markers[d].getLatLng(), 16);
    markers[d].openPopup();
  }
  refresh();
});

refresh();
setInterval(refresh, 10000);
