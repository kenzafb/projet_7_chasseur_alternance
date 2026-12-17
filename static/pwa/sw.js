/* ============================================================================
   sw.js — service worker du Chasseur (automatisation)
   Notifications seulement : aucun cache, aucune requête interceptée (pas de
   « fetch ») ; les données ne sont jamais gardées hors ligne. Servi à /sw.js
   pour couvrir tout le site (portée « / »).
   ============================================================================ */

self.addEventListener("install", () => self.skipWaiting());
self.addEventListener("activate", e => e.waitUntil(self.clients.claim()));

/* Seulement une page du Chasseur, jamais une autre adresse */
function cibleSure(url) {
  try {
    const u = new URL(url || "/", self.location.origin);
    return u.origin === self.location.origin ? u.href : self.location.origin + "/";
  } catch (_) {
    return self.location.origin + "/";
  }
}

self.addEventListener("push", e => {
  let d = {};
  try { d = e.data ? e.data.json() : {}; } catch (_) { d = {}; }
  // iOS exige qu'un push affiche toujours une notification
  e.waitUntil(self.registration.showNotification(d.titre || "Chasseur", {
    body: d.texte || "",
    tag: d.etiquette || undefined,
    icon: "/static/icones/icone-192.png",
    badge: "/static/icones/icone-96.png",
    data: { url: cibleSure(d.url) },
  }));
});

self.addEventListener("notificationclick", e => {
  e.notification.close();
  const cible = cibleSure(e.notification.data && e.notification.data.url);
  e.waitUntil((async () => {
    const fenetres = await self.clients.matchAll({ type: "window", includeUncontrolled: true });
    for (const f of fenetres) {
      if (new URL(f.url).origin !== self.location.origin) continue;
      if ("navigate" in f) {
        try { await f.navigate(cible); } catch (_) { /* page non contrôlée : focus seul */ }
      }
      if ("focus" in f) return f.focus();
    }
    return self.clients.openWindow(cible);
  })());
});

/* Abonnement renouvelé par le navigateur : le nouveau est enregistré
   (même origine, cookie de session compris) */
self.addEventListener("pushsubscriptionchange", e => {
  e.waitUntil((async () => {
    const options = e.oldSubscription && e.oldSubscription.options;
    if (!options) return;
    const nouveau = await self.registration.pushManager.subscribe(options);
    await fetch("/api/notifications/abonnement", {
      method: "POST", credentials: "same-origin",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ ...nouveau.toJSON(), installee: true }),
    });
  })());
});
