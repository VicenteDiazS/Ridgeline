const CACHE_NAME = "ridgeline-console-v516";
// Bump this version when model or texture assets change.
const MODEL_CACHE_NAME = "ridgeline-models-v1";
const CACHE_PREFIX = "ridgeline-console-";
const PAGE_WAIT_MS = 2500;
const REFRESH_WAIT_MS = 5000;
const SCOPE = new URL(self.registration.scope);
let bypassUntil = 0;
const CORE_ASSETS = [
  "./trunk-access.css",
  "./trunk.html",
  "./trunk-studio.js",
  "./",
  "./index.html",
  "./obd2-live.html",
  "./start.html",
  "./manual.html",
  "./manual-manifest.json",
  "./manual-progress.html",
  "./manual.css",
  "./manual.js",
  "./drive-map.html",
  "./hood.html",
  "./cabin.html",
  "./cargo.html",
  "./rear-hitch.html",
  "./maintenance.html",
  "./diagnostics.html",
  "./garage.html",
  "./engine.html",
  "./tires.html",
  "./nfc.html",
  "./nfc-landing.html",
  "./ar-lab.html",
  "./photo-atlas.html",
  "./quick-sheet.html",
  "./anton.html",
  "./ask-anton.html",
  "./styles.css",
  "./home-obd.js",
  "./script.js",
  "./engine-viewer.js",
  "./engine-part-data.js",
  "./wheel-viewer.js",
  "./nfc.js",
  "./nfc-landing.js",
  "./nfc-data.js",
  "./fuse-interactive.js",
  "./ar-viewer.js",
  "./pinout-interactive.js",
  "./photo-atlas.js",
  "./shared-ui.js",
  "./owner-auth.js",
  "./visitor-log.js",
  "./reset-password.html",
  "./offline-routes.js",
  "./ask-anton.js",
  "./quick-sheet.js",
  "./diagnostics.js",
  "./model-gallery.js",
  "./drive-map.js",
  "./search-data.js",
  "./garage.js",
  "./garage-data.js",
  "./maintenance.js",
  "./section-tools.js",
  "./agent-status.js",
  "./anton-console.js",
  "./manifest.json",
  "./favicon.svg",
  "./favicon-32x32.png",
  "./assets/icons/ridgeline-icon-180.png",
  "./assets/icons/ridgeline-icon-192.png",
  "./assets/icons/ridgeline-icon-512.png",
  "./vendor/three/three.module.js",
  "./vendor/three/examples/jsm/controls/OrbitControls.js",
  "./vendor/three/examples/jsm/loaders/GLTFLoader.js",
  "./vendor/three/examples/jsm/loaders/FBXLoader.js",
  "./vendor/three/examples/jsm/environments/RoomEnvironment.js",
  "./vendor/three/examples/jsm/geometries/RoundedBoxGeometry.js",
  "./vendor/three/examples/jsm/utils/BufferGeometryUtils.js",
  "./vendor/three/examples/jsm/utils/TextureUtils.js",
  "./vendor/three/examples/jsm/utils/WorkerPool.js",
  "./vendor/three/examples/jsm/curves/NURBSCurve.js",
  "./vendor/three/examples/jsm/curves/NURBSUtils.js",
  "./vendor/three/examples/jsm/libs/fflate.module.js",
  "./vendor/model-viewer/model-viewer.min.js"
];

const CORE_URLS = new Set(CORE_ASSETS.map((path) => new URL(path, SCOPE).href));

function isModel(url) {
  return /\.(glb|fbx)$/.test(url.pathname) || url.pathname.includes("/textures/");
}

function isDocument(request, url) {
  return request.mode === "navigate" || request.destination === "document" ||
    url.pathname.endsWith(".html") || url.pathname === SCOPE.pathname;
}

function canSave(response) {
  return response.ok && response.status !== 206 && response.type !== "opaque";
}

function shellKey(url) {
  const clean = new URL(url);
  clean.search = "";
  clean.hash = "";
  return clean.href;
}

self.addEventListener("install", (event) => {
  event.waitUntil(
    caches.open(CACHE_NAME).then((cache) => cache.addAll(CORE_ASSETS)).then(() => self.skipWaiting())
  );
});

self.addEventListener("activate", (event) => {
  event.waitUntil(
    caches.keys().then((keys) => Promise.all(
      keys.filter((key) => key.startsWith(CACHE_PREFIX) && key !== CACHE_NAME)
        .map((key) => caches.delete(key))
    )).then(() => self.clients.claim())
  );
});

self.addEventListener("message", (event) => {
  if (event.data?.type === "RIDGELINE_BYPASS_NEXT_NAV") {
    bypassUntil = Date.now() + 12000;
  }
  if (event.data?.type === "RIDGELINE_SKIP_WAITING") {
    event.waitUntil(self.skipWaiting());
  }
});

function offlineDocument() {
  return new Response(`<!doctype html><html lang="en"><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Ridgeline offline</title>
<style>body{background:#071019;color:#e8f5ff;font:1.05rem system-ui;margin:3rem auto;max-width:36rem;padding:0 1rem}a{color:#86dcff}li{margin:1em 0}</style>
<h1>This page isn't available offline</h1>
<p>Reconnect and open it once to save it. These Ridgeline tools are already included in your offline pack:</p>
<ul><li><a href="${new URL("index.html", SCOPE)}">Truck viewer</a></li>
<li><a href="${new URL("quick-sheet.html#roadside-action-stack", SCOPE)}">Roadside quick sheet</a></li>
<li><a href="${new URL("garage.html", SCOPE)}">Garage records on this device</a></li></ul></html>`, {
    status: 503,
    headers: { "Content-Type": "text/html; charset=utf-8", "Cache-Control": "no-store" }
  });
}

async function refreshShell(request, key, { document, explicit, canonical }) {
  const cache = await caches.open(CACHE_NAME).catch(() => null);
  const saved = cache ? await cache.match(key).catch(() => undefined) : undefined;
  // Normal opens use the installed pack immediately. The worker update
  // installs the next pack as a unit; the in-app refresh can still go live.
  if (saved && !explicit) return { response: saved };
  const controller = new AbortController();
  // Only cap the wait when we have something to show, or can show a useful
  // offline document. Let a first-time script/asset download finish normally.
  let timer;
  try {
    const network = fetch(request, {
      cache: explicit ? "no-store" : "no-cache",
      signal: controller.signal
    });
    // Some browser navigation fetches don't reject promptly when aborted.
    const response = (saved || request.mode === "navigate") ? await Promise.race([
      network,
      new Promise((_, reject) => {
        timer = setTimeout(() => {
          controller.abort();
          reject(new Error("Offline fallback deadline"));
        }, explicit ? REFRESH_WAIT_MS : PAGE_WAIT_MS);
      })
    ]) : await network;
    if (!response.ok && saved &&
        (response.status >= 500 || response.status === 408 || response.status === 429)) {
      return { response: saved };
    }
    // Query-dependent documents may be cached only under their exact URL.
    // Known static pages can fall back to their precached, query-free HTML.
    if (cache && canSave(response) && (document || CORE_URLS.has(canonical))) {
      return { response, write: cache.put(key, response.clone()).catch(() => {}) };
    }
    return { response };
  } catch {
    if (saved) return { response: saved };
    if (cache && document && key !== canonical) {
      const shell = await cache.match(canonical).catch(() => undefined);
      if (shell) return { response: shell };
    }
    return { response: request.mode === "navigate" ? offlineDocument() : Response.error() };
  } finally {
    clearTimeout(timer);
  }
}

async function cachedModel(request) {
  const cache = await caches.open(MODEL_CACHE_NAME).catch(() => null);
  const cached = cache ? await cache.match(request).catch(() => undefined) : undefined;
  if (cached) return { response: cached };
  const response = await fetch(request);
  if (cache && canSave(response) && !request.headers.has("Range")) {
    return { response, write: cache.put(request, response.clone()).catch(() => {}) };
  }
  return { response };
}

function respondWithCacheWrite(event, task) {
  // Register the lifetime extension during the dispatch, not after an await.
  event.respondWith(task.then(({ response }) => response));
  event.waitUntil(task.then(({ write }) => write).catch(() => {}));
}

self.addEventListener("fetch", (event) => {
  const request = event.request;
  const url = new URL(request.url);
  // Leave Supabase, credentials-bearing calls, and other origins out of Cache Storage.
  if (request.method !== "GET" || url.origin !== SCOPE.origin ||
      !url.pathname.startsWith(SCOPE.pathname) || request.headers.has("Authorization")) return;
  if (url.pathname.endsWith("/agent-last-run.json")) return;

  if (isModel(url)) {
    // The home viewer validates and saves its own full download.
    if (request.headers.get("X-Ridgeline-Model-Download") === "page") return;
    respondWithCacheWrite(event, cachedModel(request));
    return;
  }

  const canonical = shellKey(url);
  const document = isDocument(request, url);
  const explicit = Date.now() < bypassUntil ||
    url.searchParams.has("__live") || url.searchParams.has("__nocache");

  if (document || CORE_URLS.has(canonical)) {
    const key = document && !CORE_URLS.has(canonical) ? url.href : canonical;
    respondWithCacheWrite(event, refreshShell(request, key, { document, explicit, canonical }));
  }
});
