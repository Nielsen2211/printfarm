// PrintFarm service worker. It makes the phone app installable, shows PrintFarm's messages (Web Push) and a friendly page when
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

// Messages from PrintFarm (Web Push, see app/notify/webpush.py): {title, body, url, tag, urgent}
self.addEventListener("push", (e) => {
  let m = {};
  try { m = e.data ? e.data.json() : {}; } catch { m = { body: e.data?.text() }; }
  e.waitUntil(self.registration.showNotification(m.title || "PrintFarm", {
    body: m.body || "", tag: m.tag || undefined, renotify: !!m.tag, requireInteraction: !!m.urgent,
    icon: "/static/pwa/icon-192.png", badge: "/static/pwa/icon-192.png", data: { url: m.url || "/" },
  }));
});

self.addEventListener("notificationclick", (e) => {
  e.notification.close();
  const url = new URL(e.notification.data?.url || "/", self.location.origin);
  const target = self.location.origin + url.pathname + url.search + url.hash;  // always this PrintFarm
  e.waitUntil(self.clients.matchAll({ type: "window", includeUncontrolled: true }).then((wins) => {
    const same = wins.find((w) => new URL(w.url).pathname === new URL(target).pathname);
    if (same) return same.navigate(target).then((w) => (w || same).focus()).catch(() => same.focus());
    return self.clients.openWindow(target);
  }));
});
