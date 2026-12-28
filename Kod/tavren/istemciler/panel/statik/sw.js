// Tavren service worker: Web Push bildirimleri (v0.10.1).
// Bildirim: sunucu, panel önde açıkken zaten göndermez; yine de bu cihazda panel o an önde ve odaktaysa gösterilmez.

self.addEventListener("install", () => self.skipWaiting());
self.addEventListener("activate", (e) => e.waitUntil(self.clients.claim()));

// Sunucunun sabit bildirim metinleri seçilen dilde (sözlüğü js/dil.js saklar; yoksa Türkçe).
async function bildirimCevirici() {
  const kayit = await caches.match("/_dil", { cacheName: "asistan-bildirim-dili" }).catch(() => null);
  const s = kayit ? await kayit.json().catch(() => null) : null;
  return (metin) => {
    if (!s || !metin) return metin;
    if (Object.hasOwn(s.metinler, metin)) return s.metinler[metin];
    for (const [bicim, yerler, ceviri] of s.kaliplar) {
      const b = new RegExp(bicim).exec(metin);
      if (b) return ceviri.replace(/\{\d+\}/g, (y) => (yerler.includes(y) ? b[yerler.indexOf(y) + 1] : y));
    }
    return metin;
  };
}

self.addEventListener("push", (e) => {
  let v = {};
  try { v = e.data ? e.data.json() : {}; } catch { v = { govde: e.data ? e.data.text() : "" }; }
  e.waitUntil((async () => {
    const pencereler = await self.clients.matchAll({ type: "window", includeUncontrolled: true });
    if (v.tur !== "deneme" && pencereler.some((p) => p.visibilityState === "visible" && p.focused)) return;
    const cevir = await bildirimCevirici();
    // cevap ve hatırlatmanın gövdesi modelin ya da kişinin yazısıdır: çevrilmez
    const govde = ["onay", "skill", "mod", "deneme"].includes(v.tur) ? cevir(v.govde) : v.govde;
    const baslik = ["onay", "skill", "mod", "hatirlatma"].includes(v.tur) ? cevir(v.baslik) : v.baslik;
    await self.registration.showNotification(baslik || "Tavren", {
      body: govde || "",
      tag: v.etiket || "asistan",
      renotify: true,
      icon: "/ikon-192.png?v=2",
      badge: "/ikon-192.png?v=2",
      data: { url: v.url || "/" },
    });
  })());
});

self.addEventListener("notificationclick", (e) => {
  e.notification.close();
  const url = new URL(e.notification.data?.url || "/", self.location.origin).href;
  e.waitUntil((async () => {
    const pencereler = await self.clients.matchAll({ type: "window", includeUncontrolled: true });
    for (const p of pencereler) {
      if (new URL(p.url).origin === self.location.origin) {
        await p.focus();
        if ("navigate" in p) await p.navigate(url).catch(() => {});
        return;
      }
    }
    await self.clients.openWindow(url);
  })());
});
