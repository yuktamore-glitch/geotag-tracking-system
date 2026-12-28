// Field tracker: runs on the worker's phone.
// Start day (photo) -> sends GPS every few seconds -> visits (photo + note) -> End day (photo).

const SEND_EVERY_MS = 30000;   // send at least every 30 s, even when standing still
const SEND_AFTER_M = 25;       // ...or as soon as we have moved 25 m
const $ = (id) => document.getElementById(id);

const USER = document.body.dataset.user;      // who is logged in (the server decides the vehicle)
const QUEUE_KEY = "queue:" + USER;            // each login has its own queue on a shared phone

// points saved by the version without logins: keep them if they were for this same vehicle
if (localStorage.getItem("queue") && localStorage.getItem("device") === document.body.dataset.device) {
  if (!localStorage.getItem(QUEUE_KEY)) localStorage.setItem(QUEUE_KEY, localStorage.getItem("queue"));
  localStorage.removeItem("queue");
}

const state = {
  queue: JSON.parse(localStorage.getItem(QUEUE_KEY) || "[]"),
  watchId: null,
  last: null,          // latest GPS fix
  lastSent: null,      // last fix put in the queue
  startedAt: null,
  wakeLock: null,
  battery: null,
};

function msg(text, bad = false) {
  $("msg").textContent = text;
  $("msg").className = "hint" + (bad ? " err" : "");
}

function distM(a, b) {
  const R = 6371000, r = Math.PI / 180;
  const dLat = (b.lat - a.lat) * r, dLon = (b.lon - a.lon) * r;
  const h = Math.sin(dLat / 2) ** 2 + Math.cos(a.lat * r) * Math.cos(b.lat * r) * Math.sin(dLon / 2) ** 2;
  return 2 * R * Math.asin(Math.sqrt(h));
}

function saveQueue() {
  localStorage.setItem(QUEUE_KEY, JSON.stringify(state.queue));
  $("queue").textContent = state.queue.length;
}

// ---------- GPS
function getFix() {
  return new Promise((resolve, reject) =>
    navigator.geolocation.getCurrentPosition(resolve, reject, { enableHighAccuracy: true, timeout: 30000, maximumAge: 10000 }));
}

function toPoint(pos) {
  const c = pos.coords;
  return {
    lat: c.latitude, lon: c.longitude, accuracy: c.accuracy,
    speed: c.speed, heading: c.heading, altitude: c.altitude,
    battery: state.battery ? Math.round(state.battery.level * 100) : null,
    ts: pos.timestamp,
  };
}

function onFix(pos) {
  const p = toPoint(pos);
  state.last = p;
  $("acc").textContent = Math.round(p.accuracy);
  $("speed").textContent = p.speed != null ? (p.speed * 3.6).toFixed(0) : "–";
  const due = !state.lastSent || p.ts - state.lastSent.ts >= SEND_EVERY_MS || distM(state.lastSent, p) >= SEND_AFTER_M;
  if (due) {
    state.lastSent = p;
    Object.assign(p, Motion.take());
    state.queue.push(p);
    saveQueue();
    flush();
  }
}

function startWatching() {
  if (state.watchId != null) return;
  Motion.take();      // forget what happened before the day started
  state.watchId = navigator.geolocation.watchPosition(onFix,
    (e) => msg("GPS problem: " + e.message + ". Turn on location for this site.", true),
    { enableHighAccuracy: true, maximumAge: 0, timeout: 60000 });
  keepScreenOn();
}

function stopWatching() {
  if (state.watchId != null) navigator.geolocation.clearWatch(state.watchId);
  state.watchId = null;
  if (state.wakeLock) state.wakeLock.release().catch(() => {});
  state.wakeLock = null;
}

// ---------- upload (with offline queue)
let flushing = false;
async function flush() {
  if (flushing || !state.queue.length) return;
  flushing = true;
  try {
    const batch = state.queue.slice(0, 200);
    const res = await fetch("/api/location", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ user_id: USER, points: batch }),
    });
    if (res.status === 401) { location.href = "/login"; return; }
    if (res.status === 409) { location.reload(); return; }   // someone else logged in on this phone
    if (res.ok) {
      state.queue.splice(0, batch.length);
      saveQueue();
      msg("Live: last sent " + new Date().toLocaleTimeString());
    }
  } catch (e) {
    msg("No internet: points are saved on the phone and will be sent later.", true);
  } finally {
    flushing = false;
  }
}
setInterval(flush, 15000);
window.addEventListener("online", flush);

// ---------- screen on + battery
async function keepScreenOn() {
  try { if ("wakeLock" in navigator && !state.wakeLock) state.wakeLock = await navigator.wakeLock.request("screen"); }
  catch (e) { /* not supported - user must keep screen on manually */ }
}
document.addEventListener("visibilitychange", () => {
  if (document.visibilityState === "visible" && state.watchId != null) { state.wakeLock = null; keepScreenOn(); flush(); }
});
if (navigator.getBattery) navigator.getBattery().then((b) => (state.battery = b));

// ---------- camera
function takePhoto() {
  return new Promise((resolve) => {
    const input = $("camera");
    input.value = "";
    input.onchange = () => resolve(input.files[0] || null);
    input.click();
  });
}

async function sendWithPhoto(url, photo, extra = {}) {
  msg("Getting GPS position...");
  const fix = toPoint(await getFix());
  state.last = fix;
  const fd = new FormData();
  fd.append("user_id", USER);
  Object.entries({ ...fix, ...extra }).forEach(([k, v]) => v != null && fd.append(k, v));
  if (photo) fd.append("photo", photo, photo.name || "photo.jpg");
  msg("Uploading...");
  const res = await fetch(url, { method: "POST", body: fd });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(data.error || "Server error " + res.status);
  return data;
}

// ---------- buttons
function setOnDuty(on) {
  $("start-btn").hidden = on;
  $("end-btn").hidden = !on;
  $("visit-btn").hidden = !on;
  $("state").textContent = on ? "ON DUTY · tracking live" : "Not on duty";
  $("state").className = on ? "state-on" : "state-off";
}

$("start-btn").onclick = async () => {
  const photo = await takePhoto();
  if (!photo) return msg("A start photo is needed to begin the day.", true);
  try {
    const r = await sendWithPhoto("/api/trip/start", photo);
    state.startedAt = new Date(r.started_at);
    setOnDuty(true);
    startWatching();
    msg("Day started. Keep this page open.");
  } catch (e) { msg("Could not start: " + e.message, true); }
};

$("visit-btn").onclick = async () => {
  const note = prompt("Who / where did you visit? (shop, client name)");
  if (note === null) return;
  const photo = await takePhoto();
  try {
    await sendWithPhoto("/api/visit", photo, { note });
    msg("Visit saved: " + note);
  } catch (e) { msg("Could not save visit: " + e.message, true); }
};

$("end-btn").onclick = async () => {
  if (!confirm("End the day now?")) return;
  const photo = await takePhoto();
  if (!photo) return msg("An end photo is needed to finish the day.", true);
  await flush();
  try {
    const r = await sendWithPhoto("/api/trip/end", photo);
    stopWatching();
    setOnDuty(false);
    state.startedAt = null;
    msg(`Day ended. Distance: ${r.distance_km.toFixed(2)} km`);
    refreshStatus();
  } catch (e) { msg("Could not end: " + e.message, true); }
};

// ---------- status from server (km today, resume after reload)
async function refreshStatus() {
  try {
    const s = await fetch("/api/trip/status").then((r) => r.json());
    $("km").textContent = s.today_km.toFixed(2);
    if (s.trip && state.watchId == null) {       // trip still open -> carry on tracking
      state.startedAt = new Date(s.trip.started_at);
      setOnDuty(true);
      startWatching();
      msg("Resumed today's trip.");
    }
  } catch (e) { /* offline */ }
}

setInterval(() => {
  if (!state.startedAt) return ($("elapsed").textContent = "0:00");
  const m = Math.floor((Date.now() - state.startedAt) / 60000);
  $("elapsed").textContent = `${Math.floor(m / 60)}:${String(m % 60).padStart(2, "0")}`;
}, 1000);
setInterval(refreshStatus, 60000);

if (!navigator.geolocation) msg("This browser cannot share location.", true);
else if (!window.isSecureContext) msg("Location only works on https:// (or localhost). Ask your manager for the https link.", true);
saveQueue();
refreshStatus();
