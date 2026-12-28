// Dashboard: refreshes itself every 10 s, animates what changed and shows a toast for new events.

const seen = new Set();
let first = true;
const ICON = { start: "🟢", visit: "🏪", end: "🏁", client: "📌" };
const calm = matchMedia("(prefers-reduced-motion: reduce)").matches;

// count from the old number to the new one
function count(el, to, digits) {
  const from = Number(el.dataset.v || 0), t0 = performance.now();
  el.dataset.v = to;
  if (from === to || calm || document.hidden) { el.textContent = to.toFixed(digits); return; }
  const step = (now) => {
    const f = Math.min(Math.max((now - t0) / 700, 0), 1);
    if (Number(el.dataset.v) !== to) return;
    el.textContent = (from + (to - from) * (1 - (1 - f) ** 3)).toFixed(digits);
    if (f < 1) requestAnimationFrame(step);
  };
  requestAnimationFrame(step);
}

function tiles(d) {
  const v = d.vehicles;
  const list = [
    ["duty", "On duty now", v.filter((x) => x.on_duty).length, 0],
    ["moving", "Moving now", v.filter((x) => x.status === "moving").length, 0],
    ["km", "Km today", v.reduce((a, x) => a + x.today_km, 0), 1],
    ["visits", "Visits logged", d.visits, 0],
    ["reached", `Clients reached of ${d.clients}`, d.clients_reached, 0],
  ];
  if (!$("tiles").children.length) $("tiles").innerHTML = list.map(([id]) => `<div class="tile"><b id="k-${id}">0</b><span id="l-${id}"></span></div>`).join("");
  list.forEach(([id, label, value, digits]) => { $("l-" + id).textContent = label; count($("k-" + id), value, digits); });
}

function toast(text) {
  const el = document.createElement("div");
  el.className = "toast";
  el.textContent = text;
  $("toasts").append(el);
  setTimeout(() => el.remove(), 6000);
}

// one series, so no legend: the heading names it
function chart(days) {
  const W = Math.max($("chart").clientWidth, 300), H = 190, L = 34, B = 24, T = 16;
  const top = Math.max(...days.map((d) => d.km), 1);
  const unit = [1, 2, 5, 10, 20, 50, 100, 200, 500, 1000].find((u) => top / u <= 4) || 2000;
  const max = Math.ceil(top / unit) * unit, y = (v) => T + (H - T - B) * (1 - v / max);
  const slot = (W - L) / days.length, bw = Math.min(slot - 4, 30);
  let s = "";
  for (let v = 0; v <= max; v += unit) s += `<line x1="${L}" x2="${W}" y1="${y(v)}" y2="${y(v)}" class="${v ? "grid-line" : "axis-line"}"/><text x="${L - 6}" y="${y(v) + 4}" text-anchor="end">${v}</text>`;
  days.forEach((d, i) => {
    const x = L + slot * i + (slot - bw) / 2, h = y(0) - y(d.km), r = Math.min(4, h);
    const name = new Date(d.day + "T00:00").toLocaleDateString(undefined, { day: "numeric", month: "short" });
    if (h > 0) s += `<path class="bar" d="M${x},${y(0)}v${-(h - r)}q0,${-r} ${r},${-r}h${bw - 2 * r}q${r},0 ${r},${r}v${h - r}z"/>`;
    if (i === days.length - 1 && d.km) s += `<text x="${x + bw / 2}" y="${y(d.km) - 5}" text-anchor="middle" class="val">${d.km.toFixed(1)}</text>`;
    if (i % Math.ceil(56 / slot) === 0) s += `<text x="${x + bw / 2}" y="${H - 6}" text-anchor="middle">${name}</text>`;
    s += `<rect class="hit" x="${L + slot * i}" y="0" width="${slot}" height="${H}" data-tip="${name}: ${d.km.toFixed(1)} km"/>`;
  });
  $("chart").innerHTML = `<svg width="${W}" height="${H}" role="img" aria-label="Kilometres per day">${s}</svg><div class="tip" hidden></div>`;
  $("chart-table").innerHTML = "<tr><th>Day</th><th>Km</th></tr>" + days.map((d) => `<tr><td>${d.day}</td><td>${d.km.toFixed(2)}</td></tr>`).join("");
}
$("chart").addEventListener("pointermove", (e) => {
  const tip = $("chart").querySelector(".tip"), hit = e.target.closest(".hit");
  if (!tip) return;
  tip.hidden = !hit;
  if (!hit) return;
  tip.textContent = hit.dataset.tip;
  const box = $("chart").getBoundingClientRect();
  tip.style.left = Math.min(Math.max(e.clientX - box.left, 60), box.width - 60) + "px";
});
$("chart").addEventListener("pointerleave", () => { const t = $("chart").querySelector(".tip"); if (t) t.hidden = true; });

let last = "";
async function refresh() {
  let d;
  try { d = await getJSON("/api/dashboard"); } catch (e) { $("updated").textContent = "No connection, trying again…"; $("beat").classList.add("off"); return; }
  $("beat").classList.remove("off");
  $("updated").textContent = "Live · updated " + d.now.slice(11, 19);
  tiles(d);
  const working = d.vehicles.filter((v) => v.trust);
  $("trust").innerHTML = working.map((v) => `<a class="trow" href="/report?device=${encodeURIComponent(v.device)}">
    <div class="vtop"><b>${esc(v.device)}</b><span>${v.today_km.toFixed(1)} km</span></div>${trustBar(v.trust)}</a>`).join("") ||
    `<p class="hint">Nobody has started a day yet.</p>`;
  $("feed").innerHTML = d.events.map((e) => `<li class="${!first && !seen.has(e.id) ? "new" : ""}"><time>${hm(e.t)}</time><span>${ICON[e.kind]} ${esc(e.text)}<small>${esc(e.device)}</small></span></li>`).join("") ||
    `<li class="hint">Nothing yet today.</li>`;
  d.events.forEach((e) => {
    if (!first && !seen.has(e.id)) toast(`${ICON[e.kind]} ${e.device}: ${e.text}`);
    seen.add(e.id);
  });
  first = false;
  const key = JSON.stringify(d.days);
  if (key !== last) { chart(d.days); last = key; }
  window._days = d.days;
}
addEventListener("resize", () => window._days && chart(window._days));
refresh();
setInterval(() => { if (!document.hidden) refresh(); }, 10000);
document.addEventListener("visibilitychange", () => { if (!document.hidden) refresh(); });
