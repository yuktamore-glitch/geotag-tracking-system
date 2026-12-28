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
    sendPoints();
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

// ---------- outbox: Start day, visits and End day are saved on the phone first, then sent
// They hold photos, so they live in IndexedDB (localStorage is too small and only stores text).
const Outbox = {
  mem: [],            // used only when the browser refuses storage (private window)
  opened: null,

  db() {
    this.opened ??= new Promise((resolve, reject) => {
      const r = indexedDB.open("tracker", 1);
      r.onupgradeneeded = () => r.result.createObjectStore("actions", { keyPath: "id", autoIncrement: true });
      r.onsuccess = () => resolve(r.result);
      r.onerror = () => reject(r.error);
    });
    return this.opened;
  },
  async run(mode, work) {
    const tx = (await this.db()).transaction("actions", mode), req = work(tx.objectStore("actions"));
    return new Promise((resolve, reject) => {
      tx.oncomplete = () => resolve(req.result);
      tx.onerror = tx.onabort = () => reject(tx.error);
    });
  },
  async all() {       // only this login's own actions, oldest first
    let saved = [];
    try { saved = await this.run("readonly", (s) => s.getAll()); } catch (e) { /* storage refused */ }
    return [...saved, ...this.mem].filter((x) => x.user === USER);
  },
  async add(item) {   // true = safe on the phone, false = only kept while this page stays open
    try { await this.run("readwrite", (s) => s.add(item)); return true; }
    catch (e) { this.mem.push({ ...item, id: "m" + item.fields.event_id }); return false; }
  },
  async put(item) { if (!this.mem.includes(item)) await this.run("readwrite", (s) => s.put(item)); },
  async remove(item) {
    if (this.mem.includes(item)) this.mem.splice(this.mem.indexOf(item), 1);
    else await this.run("readwrite", (s) => s.delete(item.id));
  },
};
const NAMES = { start: "Start day", visit: "Visit", end: "End day" };
const URLS = { start: "/api/trip/start", visit: "/api/visit", end: "/api/trip/end" };

async function showOutbox() {
  const all = await Outbox.all(), failed = all.filter((x) => x.failed);
  $("waiting").textContent = all.length - failed.length;
  $("failed").hidden = !failed.length;
  $("failed-text").textContent = failed.map((x) => `${NAMES[x.kind]} (${new Date(x.at).toLocaleString()}): ${x.failed}`).join(" · ");
}

function post(url, options, seconds) {
  const stop = new AbortController(), timer = setTimeout(() => stop.abort(), seconds * 1000);
  return fetch(url, { method: "POST", signal: stop.signal, ...options }).finally(() => clearTimeout(timer));
}

// "sent", "refused" (the server will never accept it) or "later" (no internet, or the server is down)
async function sendAction(item) {
  const fd = new FormData();
  fd.append("user_id", USER);
  fd.append("age_ms", Math.max(Date.now() - item.at, 0));
  Object.entries(item.fields).forEach(([k, v]) => v != null && fd.append(k, v));
  if (item.photo) fd.append("photo", item.photo, item.photoName);
  let res, data;
  try {
    res = await post(URLS[item.kind], { body: fd }, 180);
    data = await res.json().catch(() => null);
  } catch (e) { return "later"; }
  if (res.ok && data) { item.answer = data; return "sent"; }
  if (res.status === 401) { location.href = "/login"; return "later"; }
  if (res.status === 409) { location.reload(); return "later"; }
  // a tunnel or host that is down also answers 4xx/5xx, but only our own app explains the error in JSON
  if (res.status === 413 || (res.status < 500 && data && data.error)) {
    item.failed = data?.error || "the photo is too large";
    return "refused";
  }
  return "later";
}

let sendingActions = null;
function sendActions() { return (sendingActions ??= sendAllActions().finally(() => (sendingActions = null))); }
async function sendAllActions() {
  let sent = 0;
  for (;;) {                                         // read again each time: a new one may have been added
    const item = (await Outbox.all()).find((x) => !x.failed);
    if (!item) break;
    if (item.kind === "end") await sendPoints();     // so the server knows the whole route
    const result = await sendAction(item);
    if (result === "later") {
      msg("No internet: saved on the phone, it will be sent later.", true);
      break;
    }
    if (result === "sent") {
      sent++;
      await Outbox.remove(item);
      msg(item.kind === "end" ? `Day ended. Distance: ${item.answer.distance_km.toFixed(2)} km`
        : `${NAMES[item.kind]} sent${item.fields.note ? ": " + item.fields.note : ""}.`);
    } else {
      await Outbox.put(item);
      msg(`${NAMES[item.kind]} was not accepted: ${item.failed}`, true);
    }
    await showOutbox();
  }
  if (sent) { await sendPoints(); refreshStatus(); }
}

let sendingPoints = null;
function sendPoints() { return (sendingPoints ??= sendAllPoints().finally(() => (sendingPoints = null))); }
async function sendAllPoints() {
  if ((await Outbox.all()).some((x) => x.kind === "start" && !x.failed)) return;   // the trip must exist first
  while (state.queue.length) {
    const batch = state.queue.slice(0, 200);
    try {
      const res = await post("/api/location", {
        headers: { "Content-Type": "application/json" }, body: JSON.stringify({ user_id: USER, points: batch }),
      }, 60);
      if (res.status === 401) { location.href = "/login"; return; }
      if (res.status === 409) { location.reload(); return; }   // someone else logged in on this phone
      if (!res.ok) return;
    } catch (e) {
      msg("No internet: points are saved on the phone and will be sent later.", true);
      return;
    }
    state.queue.splice(0, batch.length);
    saveQueue();
    $("sent-at").textContent = new Date().toLocaleTimeString();
    if ($("msg").classList.contains("err")) msg("Working again: sent " + $("sent-at").textContent);   // clear an old warning
  }
}

async function flush() { await sendActions(); await sendPoints(); }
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

// Save one tap (with its photo, position and time) on the phone, then try to send it.
async function record(kind, photo, note) {
  const at = Date.now(), age = state.last ? at - state.last.ts : Infinity;
  let fix = state.last;
  if (age > 15000) {                    // while tracking, the latest fix is usually only seconds old
    msg("Getting GPS position...");
    try { fix = toPoint(await getFix()); }
    catch (e) { if (age > 120000) throw e; }                   // else a fix from the last 2 minutes will do
  }
  state.last = fix;
  const fields = { lat: fix.lat, lon: fix.lon, accuracy: fix.accuracy, note,
    event_id: Array.from(crypto.getRandomValues(new Uint8Array(12)), (b) => b.toString(16).padStart(2, "0")).join("") };
  const copy = photo && new Blob([await photo.arrayBuffer()], { type: photo.type });   // the camera's file may disappear
  const safe = await Outbox.add({ user: USER, kind, at, fields, photo: copy, photoName: photo?.name || "photo.jpg" });
  msg(safe ? "Saved on the phone. Sending..." : "Sending... keep this page open, this browser can't save offline.", !safe);
  await showOutbox();
  return at;
}

// ---------- buttons
const DUTY_KEY = "duty:" + USER;        // when the day started, so a page opened without internet knows it
function setOnDuty(startedAt) {
  const on = startedAt != null;
  state.startedAt = on ? new Date(startedAt) : null;
  if (on) localStorage.setItem(DUTY_KEY, +state.startedAt); else localStorage.removeItem(DUTY_KEY);
  $("start-btn").hidden = on;
  $("end-btn").hidden = !on;
  $("visit-btn").hidden = !on;
  $("state").textContent = on ? "ON DUTY · tracking live" : "Not on duty";
  $("state").className = on ? "state-on" : "state-off";
  if (on) startWatching(); else stopWatching();
}

let busy = false;
function button(id, work) {             // one tap at a time, so a double tap can't record twice
  $(id).onclick = async () => {
    if (busy) return;
    busy = true;
    try { await work(); }
    catch (e) { msg("Could not save: " + e.message, true); }
    finally { busy = false; }
  };
}

button("start-btn", async () => {
  const photo = await takePhoto();
  if (!photo) return msg("A start photo is needed to begin the day.", true);
  navigator.storage?.persist?.();       // ask the browser not to clear unsent photos
  setOnDuty(await record("start", photo));
  flush();
});

button("visit-btn", async () => {
  const note = prompt("Who / where did you visit? (shop, client name)");
  if (note === null) return;
  await record("visit", await takePhoto(), note);
  flush();
});

button("end-btn", async () => {
  if (!confirm("End the day now?")) return;
  const photo = await takePhoto();
  if (!photo) return msg("An end photo is needed to finish the day.", true);
  await record("end", photo);
  setOnDuty(null);
  flush();
});

$("retry-btn").onclick = async () => {
  for (const item of (await Outbox.all()).filter((x) => x.failed)) { delete item.failed; await Outbox.put(item); }
  await showOutbox();
  flush();
};

$("logout").onclick = async (e) => {
  e.preventDefault();
  const left = state.queue.length + (await Outbox.all()).length;
  if (!left || confirm(`${left} item(s) have not been sent yet. They stay on this phone until you log in here again. Log out?`)) location.href = "/logout";
};

// ---------- status from server (km today, resume after reload)
async function refreshStatus() {
  try {
    const before = state.startedAt, waiting = (await Outbox.all()).some((x) => !x.failed);
    const s = await fetch("/api/trip/status").then((r) => r.json());
    $("km").textContent = s.today_km.toFixed(2);
    // the phone knows better while something is unsent or was tapped during this request
    if (waiting || busy || before !== state.startedAt || (await Outbox.all()).some((x) => !x.failed)) return;
    if (s.trip && !state.startedAt) {            // trip still open -> carry on tracking
      setOnDuty(s.trip.started_at);
      msg("Resumed today's trip.");
    } else if (!s.trip && state.startedAt) {     // closed or refused on the server
      setOnDuty(null);
      msg("The server says no day is running. Tap Start day to begin.", true);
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
if ("serviceWorker" in navigator) navigator.serviceWorker.register("/sw.js").catch(() => {});   // opens without internet
saveQueue();
showOutbox();
if (localStorage.getItem(DUTY_KEY)) setOnDuty(+localStorage.getItem(DUTY_KEY));
flush().then(refreshStatus);
