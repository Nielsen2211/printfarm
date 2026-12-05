// PrintFarm service worker. It only makes the phone app installable and shows a friendly page when
// PrintFarm cannot be reached. Everything else always comes fresh from the server (no stale app, no cached data).
const CACHE = "printfarm-offline-v1";
const OFFLINE = "/static/pwa/offline.html";

self.addEventListener("install", (e) => {
  e.waitUntil(caches.open(CACHE).then((c) => c.addAll([OFFLINE, "/static/pwa/icon-192.png"])).then(() => self.skipWaiting()));
});

self.addEventListener("activate", (e) => {
  e.waitUntil(caches.keys()
    .then((keys) => Promise.all(keys.filter((k) => k !== CACHE).map((k) => caches.delete(k))))
    .then(() => self.clients.claim()));
});

self.addEventListener("fetch", (e) => {
  if (e.request.mode !== "navigate") return;  // API calls, live updates and files go straight to the server
  e.respondWith(fetch(e.request).catch(() => caches.match(OFFLINE)));
});
