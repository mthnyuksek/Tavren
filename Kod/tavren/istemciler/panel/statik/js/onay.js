// Onay soruları: asistan "onay" seviyesindeki bir işlemi (komut, onaylı web...) yapmadan önce sorar.
// Hangi sekmede olursan ol ekranın altında kart olarak çıkar; başka cihazda cevaplanırsa burada kapanır.

import { gonder, olaylar } from "./api.js";
import { el, bildir } from "./araclar.js";
import { asistanAdi } from "./asistan.js";
import { cev, sunucudan } from "./dil.js";

const kartlar = new Map();
let kutu = null;

function kutuyuHazirla() {
  if (!kutu) {
    kutu = el("div", { sinif: "onay-kutusu", role: "alertdialog", "aria-live": "assertive" });
    document.body.append(kutu);
  }
  return kutu;
}

async function karar(kimlik, onay) {
  try {
    await gonder(`/api/onaylar/${kimlik}`, { onay });
  } catch (e) {
    bildir(e.message, true);
  }
  kapat(kimlik);
}

function goster(o) {
  if (kartlar.has(o.kimlik)) return;
  const kart = el("div", { sinif: "kart onay-karti" },
    el("div", { sinif: "satir arali" }, el("strong", {}, cev`${asistanAdi()} izin istiyor`), el("span", { sinif: "cip" }, o.arac)),
    el("p", {}, sunucudan(o.ozet)),
    o.ayrinti && o.ayrinti !== o.ozet ? el("pre", { style: "white-space: pre-wrap; max-height: 40vh; overflow:auto" }, o.ayrinti) : null,
    el("div", { sinif: "satir", style: "justify-content:flex-end" },
      el("button", { sinif: "dugme tehlike", onclick: () => karar(o.kimlik, false) }, cev("Reddet")),
      el("button", { sinif: "dugme birincil", onclick: () => karar(o.kimlik, true) }, cev("Onayla"))));
  kartlar.set(o.kimlik, kart);
  kutuyuHazirla().append(kart);
  try { navigator.vibrate?.(80); } catch { /* yok */ }
}

function kapat(kimlik) {
  kartlar.get(kimlik)?.remove();
  kartlar.delete(kimlik);
}

export function onaylariBaslat() {
  olaylar.addEventListener("akis:onay", (e) => goster(e.detail));
  olaylar.addEventListener("akis:onay_kapandi", (e) => kapat(e.detail.kimlik));
  olaylar.addEventListener("akis:merhaba", (e) => {
    const acik = new Set((e.detail.onaylar || []).map((o) => o.kimlik));
    for (const k of [...kartlar.keys()]) if (!acik.has(k)) kapat(k);
    for (const o of e.detail.onaylar || []) goster(o);
  });
}
