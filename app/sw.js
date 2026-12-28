// Service worker: keeps the app shell available without a network.
// Trip plans, map tiles, and address search always need the network.
const CACHE = "blr-shell-v1";
const SHELL = [
  "./",
  "index.html",
  "style.css",
  "app.js",
  "places.js",
  "config.js",
  "manifest.webmanifest",
  "data/beltline.geojson",
  "data/places.json",
  "vendor/maplibre-gl.js",
  "vendor/maplibre-gl.css",
  "icons/icon.svg",
  "icons/icon-192.png",
  "icons/icon-512.png",
];

self.addEventListener("install", (event) => {
  event.waitUntil(caches.open(CACHE).then((cache) => cache.addAll(SHELL)).then(() => self.skipWaiting()));
});

self.addEventListener("activate", (event) => {
  event.waitUntil(
    caches.keys()
      .then((keys) => Promise.all(keys.filter((k) => k !== CACHE).map((k) => caches.delete(k))))
      .then(() => self.clients.claim()),
  );
});

self.addEventListener("fetch", (event) => {
  const url = new URL(event.request.url);
  if (event.request.method !== "GET" || url.origin !== self.location.origin || url.pathname.includes("/otp/")) {
    return;
  }
  // Network first, so that a new version of the app shows at once. The cache
  // is the answer only when the network fails.
  event.respondWith(
    fetch(event.request)
      .then((response) => {
        const copy = response.clone();
        caches.open(CACHE).then((cache) => cache.put(event.request, copy));
        return response;
      })
      .catch(() => caches.match(event.request, { ignoreSearch: true })),
  );
});
