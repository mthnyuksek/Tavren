// Web Push (v0.10.1): bu cihazda bildirimi aç/kapat + panelin "önde mi" bilgisini sunucuya bildir.
// Sunucu, panel bir cihazda önde açıkken bildirim göndermez (Ayarlar → Bildirimler → bildirim.onde_iken).

import { al, gonder, api } from "./api.js";
import { bildirimSozluguSakla, cev, sunucudan } from "./dil.js";

const CIHAZ_ANAHTARI = "asistan-cihaz";
const NABIZ_MS = 30000;

// Cihaz kimliği: yalnızca bu tarayıcıyı ayırt etmek için rastgele (kişisel bilgi yok).
export function cihazKimligi() {
  try {
    let k = localStorage.getItem(CIHAZ_ANAHTARI);
    if (!k) {
      k = (crypto.randomUUID ? crypto.randomUUID() : String(Math.random()).slice(2) + Date.now());
      localStorage.setItem(CIHAZ_ANAHTARI, k);
    }
    return k;
  } catch {
    return cihazYedek ||= String(Math.random()).slice(2);
  }
}
let cihazYedek = null;

export const destekleniyor = () => "serviceWorker" in navigator && "PushManager" in window && "Notification" in window;
export const ios = () => /iphone|ipad|ipod/i.test(navigator.userAgent) || (navigator.platform === "MacIntel" && navigator.maxTouchPoints > 1);
export const anaEkranda = () => window.matchMedia?.("(display-mode: standalone)").matches || navigator.standalone === true;

function cihazAdi() {
  const ua = navigator.userAgent;
  const sistem = /iphone/i.test(ua) ? "iPhone" : /ipad/i.test(ua) ? "iPad" : /android/i.test(ua) ? "Android"
    : /windows/i.test(ua) ? "Windows" : /mac/i.test(ua) ? "Mac" : /linux/i.test(ua) ? "Linux" : cev("Cihaz");
  const tarayici = /edg\//i.test(ua) ? "Edge" : /firefox|fxios/i.test(ua) ? "Firefox" : /crios|chrome/i.test(ua) ? "Chrome"
    : /safari/i.test(ua) ? "Safari" : cev("tarayıcı");
  return `${sistem} · ${tarayici}${anaEkranda() ? cev(" (ana ekran)") : ""}`;
}

function anahtarBaytlari(b64) {
  const s = (b64 + "=".repeat((4 - (b64.length % 4)) % 4)).replace(/-/g, "+").replace(/_/g, "/");
  return Uint8Array.from(atob(s), (c) => c.charCodeAt(0));
}

export async function kayit() {
  if (!destekleniyor()) return null;
  await bildirimSozluguSakla().catch(() => {});  // kapalı sayfada gelen bildirim de seçilen dilde
  return navigator.serviceWorker.register("/sw.js", { scope: "/" });
}

// Tarayıcının push servisi cevap vermezse (ör. başsız tarayıcı, servis erişilemez) sayfa takılmasın.
const sinirli = (soz, ms = 3000) => Promise.race([soz, new Promise((_, red) => setTimeout(() => red(new Error(cev("Tarayıcının bildirim servisi cevap vermedi."))), ms))]);

// Bu cihazın aboneliği (varsa).
export async function mevcutAbonelik() {
  if (!destekleniyor()) return null;
  const k = await sinirli(navigator.serviceWorker.getRegistration("/"));
  return k ? sinirli(k.pushManager.getSubscription()) : null;
}

export async function ac() {
  if (!destekleniyor()) throw new Error(cev("Bu tarayıcı bildirim desteklemiyor."));
  if (ios() && !anaEkranda()) throw new Error(cev("iPhone'da önce Paylaş → Ana Ekrana Ekle, sonra paneli ana ekrandaki simgeden açıp burada tekrar dene."));
  const durum = await al("/api/bildirim");
  if (!durum.kurulu) throw new Error(sunucudan(durum.neden));
  const izin = await Notification.requestPermission();
  if (izin !== "granted") throw new Error(cev("Bildirim izni verilmedi (tarayıcı/telefon ayarlarından açılabilir)."));
  const k = await kayit();
  await sinirli(navigator.serviceWorker.ready, 10000);
  let abonelik = await sinirli(k.pushManager.getSubscription());
  // Sunucunun anahtarı değiştiyse (ör. kasa yeniden kuruldu) eski abonelik çalışmaz: yenile.
  if (abonelik && abonelik.options?.applicationServerKey) {
    const eski = new Uint8Array(abonelik.options.applicationServerKey);
    const yeni = anahtarBaytlari(durum.acik_anahtar);
    if (eski.length !== yeni.length || eski.some((b, i) => b !== yeni[i])) { await abonelik.unsubscribe(); abonelik = null; }
  }
  abonelik ||= await sinirli(k.pushManager.subscribe({ userVisibleOnly: true, applicationServerKey: anahtarBaytlari(durum.acik_anahtar) }), 20000);
  await gonder("/api/bildirim/abone", { abonelik: abonelik.toJSON(), cihaz: cihazKimligi(), ad: cihazAdi() });
}

export async function kapat() {
  const abonelik = await mevcutAbonelik();
  if (!abonelik) return;
  await api("/api/bildirim/abone", { yontem: "DELETE", govde: { endpoint: abonelik.endpoint } }).catch(() => {});
  await abonelik.unsubscribe();
}

// --- görünürlük nabzı: "panel bu cihazda önde mi"
let nabiz = null;
function gorunurlukGonder() {
  const gorunur = document.visibilityState === "visible";
  fetch("/api/bildirim/gorunurluk", {
    method: "POST", credentials: "same-origin", keepalive: true,
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ cihaz: cihazKimligi(), gorunur }),
  }).catch(() => {});
}

export function gorunurlukBaslat() {
  if (nabiz) return;
  gorunurlukGonder();
  nabiz = setInterval(() => { if (document.visibilityState === "visible") gorunurlukGonder(); }, NABIZ_MS);
  document.addEventListener("visibilitychange", gorunurlukGonder);
  window.addEventListener("pagehide", () => {
    navigator.sendBeacon?.("/api/bildirim/gorunurluk",
      new Blob([JSON.stringify({ cihaz: cihazKimligi(), gorunur: false })], { type: "application/json" }));
  });
  // Abonelik varsa service worker güncel kalsın (bildirime dokununca panel açılır).
  kayit()?.catch(() => {});
}
