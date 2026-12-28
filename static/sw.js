// Service worker: keeps a copy of the tracker page, so it opens without internet.
// Newest version first; the copy is used only when the server can't be reached. Data (/api/...) is never touched.

const CACHE = "tracker";
const FILES = ["/track", "/static/style.css", "/static/motion.js", "/static/track.js", "/static/manifest.json", "/static/icon-192.png"];

async function fresh(path, request) {
  const stop = new AbortController(), timer = setTimeout(() => stop.abort(), 8000);
  try {
    const res = await fetch(request || path, { signal: stop.signal });
    // a redirect means "log in first": never keep that as the tracker page
    if (res.ok && !res.redirected) await (await caches.open(CACHE)).put(path, res.clone());
    return res;
  } finally { clearTimeout(timer); }
}

self.addEventListener("install", (e) => {
  self.skipWaiting();
  e.waitUntil(Promise.allSettled(FILES.map((f) => fresh(f))));
});
self.addEventListener("activate", (e) => e.waitUntil(self.clients.claim()));

self.addEventListener("fetch", (e) => {
  const url = new URL(e.request.url);
  if (e.request.method !== "GET" || url.origin !== location.origin) return;
  if (url.pathname === "/logout") return e.waitUntil(caches.delete(CACHE));   // the next person gets their own page
  if (!FILES.includes(url.pathname)) return;
  e.respondWith((async () => {
    let res;
    try { res = await fresh(url.pathname, e.request); } catch (err) { /* no internet */ }
    if (res && res.status < 400) return res;            // includes the redirect to the login page
    return (await caches.match(url.pathname)) || res || Response.error();
  })());
});
