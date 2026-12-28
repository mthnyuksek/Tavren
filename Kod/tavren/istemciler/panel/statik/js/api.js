// Panel API istemcisi + canlı olay akışı. Tüm sunucu konuşması buradan geçer.
import { cev, sunucudan } from "./dil.js";

export class ApiHatasi extends Error {
  constructor(mesaj, durum, kod) { super(mesaj); this.durum = durum; this.kod = kod; }
}

// Uygulama geneli olaylar: "giris-gerekli", "akis:<olay>", "baglanti" ...
export const olaylar = new EventTarget();
const yay = (ad, detay) => olaylar.dispatchEvent(new CustomEvent(ad, { detail: detay }));

export async function api(yol, { yontem = "GET", govde } = {}) {
  const secenek = { method: yontem, credentials: "same-origin", headers: {} };
  if (govde !== undefined) {
    secenek.headers["Content-Type"] = "application/json";
    secenek.body = JSON.stringify(govde);
  }
  let cevap;
  try {
    cevap = await fetch(yol, secenek);
  } catch (e) {
    throw new ApiHatasi(cev("Sunucuya ulaşılamadı."), 0, "baglanti");
  }
  const veri = await cevap.json().catch(() => ({}));
  if (!cevap.ok) {
    if (cevap.status === 401 && veri.kod === "giris_gerekli") yay("giris-gerekli");
    if (cevap.status === 401 && veri.kod === "kapi_giris") { yay("kapi-giris"); location.href = "/kapi/giris"; }  // v0.21 tek kapı
    if (cevap.status === 403 && veri.kod === "sifre_gerekli") yay("giris-gerekli", { sifre_gerekli: true });
    throw new ApiHatasi(sunucudan(veri.hata) || cevap.statusText, cevap.status, veri.kod);
  }
  return veri;
}

export const al = (yol) => api(yol);

// Açılış verisi (v0.16.1): sunucu index.html'e gömer (erişim, durum, sekme düzeni, son mesajlar); her biri yalnızca
// bir kez kullanılır (sonrakiler taze istek). İnternetten erişimde birkaç bekleme turunu kaldırır.
export function acilisVerisi(ad) {
  const on = window.ASISTAN_ON;
  if (!on || !(ad in on)) return null;
  const v = on[ad];
  delete on[ad];
  return v;
}
export const gonder = (yol, govde) => api(yol, { yontem: "POST", govde: govde ?? {} });
export const yaz = (yol, govde) => api(yol, { yontem: "PUT", govde });
export const sil = (yol) => api(yol, { yontem: "DELETE" });

// --- canlı akış (SSE). Kopunca tarayıcı kendisi yeniden bağlanır.
let kaynak = null;
const AKIS_OLAYLARI = ["merhaba", "mesaj", "parca", "arac", "bitti", "hata", "bilgi", "durum", "onay", "onay_kapandi", "ses", "hatirlatma", "skill", "kasa_sifirlandi", "favori", "arama_ses", "arama_bitti", "arama_arac", "sessiz_is", "oturum_kapandi"];

export function akisiBaslat() {
  if (kaynak) return;
  kaynak = new EventSource("/api/akis");
  kaynak.onopen = () => yay("baglanti", { durum: "bagli" });
  kaynak.onerror = () => {
    yay("baglanti", { durum: "kopuk" });
    if (kaynak.readyState === EventSource.CLOSED) {
      kaynak = null;
      // Akış reddedildiyse oturum kapatılmış olabilir (olayı kaçıran cihaz): sor; 401 ise api() girişe yönlendirir.
      api("/api/erisim").then((d) => {
        if (d.giris_gerekli) yay("giris-gerekli");
        else setTimeout(akisiBaslat, 3000);
      }).catch((h) => { if (h.kod !== "kapi_giris") setTimeout(akisiBaslat, 3000); });
    }
  };
  for (const ad of AKIS_OLAYLARI) {
    kaynak.addEventListener(ad, (e) => yay("akis:" + ad, JSON.parse(e.data)));
  }
}

export function akisiDurdur() {
  if (kaynak) { kaynak.close(); kaynak = null; }
}
