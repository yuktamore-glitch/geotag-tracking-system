// Small helpers shared by the live map and report pages.

const $ = (id) => document.getElementById(id);
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);
const COLORS = ["#1f6feb", "#e8590c", "#2f9e44", "#ae3ec9", "#c92a2a", "#0c8599", "#f08c00"];
const _colors = {};
function colorFor(name) {
  if (!_colors[name]) _colors[name] = COLORS[Object.keys(_colors).length % COLORS.length];
  return _colors[name];
}

function hm(iso) { return iso ? iso.slice(11, 16) : "–"; }
function dur(s) {
  s = Math.round(s || 0);
  const h = Math.floor(s / 3600), m = Math.floor((s % 3600) / 60);
  return h ? `${h}h ${String(m).padStart(2, "0")}m` : `${m} min`;
}
function ago(s) {
  if (s < 60) return `${s}s ago`;
  if (s < 3600) return `${Math.floor(s / 60)} min ago`;
  if (s < 86400) return `${Math.floor(s / 3600)} h ago`;
  return `${Math.floor(s / 86400)} days ago`;
}
function gmaps(lat, lon) { return `https://www.google.com/maps?q=${lat.toFixed(6)},${lon.toFixed(6)}`; }

function makeMap() {
  const map = L.map("map").setView([20.5937, 78.9629], 5);
  // OpenStreetMap refuses tiles when the browser hides which site is asking (some hosts and tunnels
  // send "Referrer-Policy: same-origin"), so each tile request sets its own policy.
  L.tileLayer("https://tile.openstreetmap.org/{z}/{x}/{y}.png", {
    maxZoom: 19, attribution: "&copy; OpenStreetMap contributors",
    referrerPolicy: "strict-origin-when-cross-origin",
  }).addTo(map);
  return map;
}

// Round pin with an emoji/text inside
function pin(color, text, size = 28) {
  return L.divIcon({
    className: "",
    html: `<div class="pin" style="background:${color};width:${size}px;height:${size}px">${text}</div>`,
    iconSize: [size, size], iconAnchor: [size / 2, size / 2], popupAnchor: [0, -size / 2],
  });
}

// ---------- trust interval (see trust.py)
const VERDICT = {
  verified: { icon: "✓", label: "Verified", cls: "good" },
  unclear: { icon: "?", label: "Unclear", cls: "warn" },
  suspicious: { icon: "!", label: "Suspicious", cls: "bad" },
};
function trustBar(t) {
  const lo = Math.round(t.low * 100), hi = Math.round(t.high * 100), v = VERDICT[t.verdict];
  return `<div class="tbar" title="Trust between ${lo}% and ${hi}%"><i class="${v.cls}" style="left:${lo}%;width:${Math.max(hi - lo, 1.5)}%"></i></div>
    <div class="vrow"><span class="verdict ${v.cls}"><b>${v.icon}</b> ${v.label}</span><span>${lo}–${hi}% · heard ${Math.round(t.coverage * 100)}% of the time</span></div>`;
}

async function getJSON(url) {
  const r = await fetch(url);
  if (r.status === 401) { location.href = "/login?next=" + encodeURIComponent(location.pathname); throw new Error("login"); }
  return r.json();
}
