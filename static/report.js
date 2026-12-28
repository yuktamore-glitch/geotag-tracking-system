// Daily report: one vehicle, one day. Start -> route -> stops/visits -> end, with proof photos.

const map = makeMap();
const layer = L.layerGroup().addTo(map);
const params = new URLSearchParams(location.search);

function today() {
  const d = new Date();
  return new Date(d.getTime() - d.getTimezoneOffset() * 60000).toISOString().slice(0, 10);
}

async function init() {
  const devices = await getJSON("/api/devices");
  const want = params.get("device");
  $("device").innerHTML = devices.map((d) => `<option ${d === want ? "selected" : ""}>${esc(d)}</option>`).join("") ||
    `<option value="">No vehicles yet</option>`;
  $("date").value = params.get("date") || today();
  $("device").onchange = $("date").onchange = load;
  load();
}

function tile(value, label) { return `<div class="tile"><b>${value}</b><span>${label}</span></div>`; }
function photo(file) { return file ? `<img src="/uploads/${encodeURIComponent(file)}" alt="">` : ""; }

// minutes between the tap on the phone and its arrival here, 0 when it was sent straight away
function lateMin(v) {
  const m = v.received_at ? (new Date(v.received_at) - new Date(v.recorded_at)) / 60000 : 0;
  return m >= 2 ? Math.round(m) : 0;
}

async function load() {
  const device = $("device").value, date = $("date").value;
  if (!device) return;
  history.replaceState(null, "", `?device=${encodeURIComponent(device)}&date=${date}`);
  const q = `device=${encodeURIComponent(device)}&date=${date}`;
  $("csv").href = "/api/report.csv?" + q;
  $("gpx").href = "/api/report.gpx?" + q;

  const rep = await getJSON("/api/report?" + q);
  const s = rep.summary;
  const startPt = rep.visits.find((v) => v.source === "start");
  const endPt = [...rep.visits].reverse().find((v) => v.source === "end");
  const visits = rep.visits.filter((v) => v.source === "visit");

  const who = [...new Set(rep.trips.map((t) => t.recorded_by || "before accounts"))].join(", ");
  $("who").textContent = who ? "Recorded by: " + who : "";

  // ---- warnings for the manager
  const flags = [];
  if (!s.points_used) flags.push("No live GPS points this day, so the route can't be checked.");
  if (startPt && !endPt && rep.trips.some((t) => !t.ended_at)) flags.push("Trip still running: End day not tapped yet.");
  if (s.gaps.length) flags.push(`${s.gaps.length} tracking gap(s), ${dur(s.gaps.reduce((a, g) => a + g.duration_s, 0))} in total: the phone sent nothing.`);
  rep.visits.filter((v) => v.exif_gap_m > 500).forEach((v) =>
    flags.push(`${esc(v.label)}: the photo's own GPS tag is ${(v.exif_gap_m / 1000).toFixed(1)} km from where the phone was. It may be an old photo.`));
  const late = rep.visits.filter(lateMin);
  if (late.length) flags.push(`${late.length} photo(s) or visit(s) were saved offline and sent later. Their times come from the phone.`);
  if (s.points_dropped) flags.push(`${s.points_dropped} bad GPS reading(s) ignored (poor accuracy or impossible jumps).`);
  $("flags").innerHTML = flags.map((f) => `<div class="flag">⚠ ${f}</div>`).join("");

  // ---- trust interval with its reasons
  const MARK = { ok: "✓", bad: "!", unknown: "?" }, CLS = { ok: "good", bad: "bad", unknown: "warn" };
  $("trust").innerHTML = s.points_used ? `<h2>Trust</h2>${trustBar(rep.trust)}<ul class="reasons">` + rep.trust.reasons.map((r) =>
    `<li><b class="${CLS[r.result]}">${MARK[r.result]}</b><span>${esc(r.title)}<small>${esc(r.text)}</small></span></li>`).join("") + "</ul>" : "";
  $("trust").hidden = !s.points_used;

  // ---- numbers
  $("summary").innerHTML = [
    tile(s.distance_km.toFixed(2) + " km", "distance"),
    tile(s.start ? hm(s.start.t) + " → " + hm(s.end.t) : "–", "start → end"),
    tile(dur(s.duration_s), "on the road"),
    tile(dur(s.moving_s), "moving"),
    tile(dur(s.stopped_s), `stopped (${s.stops.length} stops)`),
    tile(visits.length, "visits logged"),
    tile(s.avg_kmh + " km/h", "avg moving speed"),
    tile(s.max_kmh + " km/h", "top speed"),
  ].join("");

  // ---- proof photos
  $("proof").innerHTML = [startPt, endPt].map((p, i) => `<figure>
      ${p && p.filename ? photo(p.filename) : `<div class="nophoto">No ${i ? "end" : "start"} photo</div>`}
      <figcaption><b>${i ? "End" : "Start"}</b> ${p ? hm(p.recorded_at) : ""}
      ${p ? `· <a href="${gmaps(p.lat, p.lon)}" target="_blank">map</a>` : ""}</figcaption></figure>`).join("");

  // ---- map
  layer.clearLayers();
  if (s.route.length) L.polyline(s.route, { color: "#1f6feb", weight: 4, opacity: 0.8 }).addTo(layer);
  // gaps: dashed red straight line, because we don't know the real path while the phone was silent
  s.gaps.forEach((g) => L.polyline([g.from, g.to], { color: "#c92a2a", weight: 4, dashArray: "4 10" })
    .bindPopup(`No signal ${hm(g.start)}–${hm(g.end)} (${dur(g.duration_s)})`).addTo(layer));
  if (s.start) L.marker([s.start.lat, s.start.lon], { icon: pin("#2f9e44", "S") }).bindPopup(`<b>Start</b> ${hm(s.start.t)}`).addTo(layer);
  if (s.end) L.marker([s.end.lat, s.end.lon], { icon: pin("#c92a2a", "E") }).bindPopup(`<b>End</b> ${hm(s.end.t)}`).addTo(layer);
  s.stops.forEach((st, i) => L.marker([st.lat, st.lon], { icon: pin("#f08c00", i + 1, 24) })
    .bindPopup(`<b>Stop ${i + 1}</b><br>${hm(st.start)} – ${hm(st.end)} (${dur(st.duration_s)})`).addTo(layer));
  rep.visits.forEach((v) => {
    const icon = v.source === "visit" ? pin("#ae3ec9", "🏪", 26) : v.source === "start" ? pin("#2f9e44", "📷", 26)
      : v.source === "end" ? pin("#c92a2a", "📷", 26) : pin("#0c8599", "📷", 26);
    L.marker([v.lat, v.lon], { icon }).bindPopup(`<div class="popup">${photo(v.filename)}<b>${esc(v.label)}</b><br>
      ${esc(v.recorded_at.replace("T", " "))}</div>`).addTo(layer);
  });
  const all = [...s.route, ...rep.visits.map((v) => [v.lat, v.lon])];
  if (all.length) map.fitBounds(all, { padding: [40, 40], maxZoom: 16 });

  // ---- timeline (everything in time order)
  const events = [];
  rep.visits.forEach((v) => events.push({ t: v.recorded_at, html: `${v.source === "visit" ? "🏪" : "📷"} ${esc(v.label)}${lateMin(v) ? ` <small>sent ${dur(lateMin(v) * 60)} later</small>` : ""}` }));
  rep.client_visits.forEach((v) => events.push({ t: v.arrive, html: `📌 At ${esc(v.client)}: ${dur(v.duration_s)} (until ${hm(v.leave)})` }));
  s.stops.forEach((st, i) => events.push({ t: st.start, html: `⏸ Stop ${i + 1}: ${dur(st.duration_s)} (until ${hm(st.end)})` }));
  s.gaps.forEach((g) => events.push({ t: g.start, html: `<span class="err">⚠ No signal for ${dur(g.duration_s)} (moved ${g.jump_km} km)</span>` }));
  events.sort((a, b) => a.t.localeCompare(b.t));
  $("timeline").innerHTML = events.map((e) => `<li><time>${hm(e.t)}</time>${e.html}</li>`).join("") ||
    `<li class="hint">Nothing recorded this day.</li>`;
}

init();
