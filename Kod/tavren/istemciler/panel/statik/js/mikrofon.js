// Mikrofon izni (v0.14.1). Web uygulamasında manifestte izin olmaz: tarayıcı izni getUserMedia çağrılınca sorar.
// Sormuyorsa iki yaygın neden var: bağlantı güvenli değil (http://192.168... ile açılmış, ana ekrana öyle
// eklenmiş) ya da izin daha önce reddedilmiş. Düğmeler hiçbir zaman sessizce kapanmaz; sorun ve çözümü pencerede.

import { al } from "./api.js";
import { el, pencereAc } from "./araclar.js";
import { cev } from "./dil.js";

export class MikrofonHatasi extends Error {}

const android = /Android/i.test(navigator.userAgent);
const ios = /iPhone|iPad|iPod/i.test(navigator.userAgent) || (navigator.platform === "MacIntel" && navigator.maxTouchPoints > 1);
const uygulamada = window.matchMedia?.("(display-mode: standalone)").matches || navigator.standalone === true;

async function httpsAdresi() {
  const t = await al("/api/tunel").catch(() => null);
  return t?.acik && t.adres ? t.adres : null;
}

function izinAdimlari() {
  if (ios) {
    return [cev("iPhone Ayarlar → Safari → Mikrofon → \"Sor\" ya da \"İzin Ver\"."),
            cev("Safari'de adres çubuğundaki aA → Web Sitesi Ayarları → Mikrofon → İzin Ver."),
            cev("Ana ekrandaki uygulamayı kapatıp yeniden aç, sonra tekrar dene.")];
  }
  if (android) {
    return [uygulamada ? cev("Ana ekrandaki simgeye uzun bas → Uygulama bilgisi → İzinler → Mikrofon → İzin ver.")
                       : cev("Adres çubuğundaki ayar simgesi (kilit) → İzinler → Mikrofon → İzin ver."),
            cev("Olmazsa: Chrome → ⋮ → Ayarlar → Site ayarları → Mikrofon → bu adresi bul → İzin ver."),
            cev("Telefonun Ayarlar → Uygulamalar → Chrome → İzinler → Mikrofon da açık olmalı."),
            cev("Sonra uygulamayı kapatıp yeniden aç.")];
  }
  return [cev("Adres çubuğunun solundaki simge (kilit/ayar) → Mikrofon → İzin ver, sonra sayfayı yenile."),
          cev("İşletim sisteminin gizlilik ayarlarında tarayıcının mikrofon izni açık olmalı.")];
}

function pencere(baslik, ...parcalar) {
  pencereAc(baslik, el("div", { sinif: "mikrofon-yardim" }, ...parcalar));
}

const liste = (maddeler) => el("ol", {}, ...maddeler.map((m) => el("li", {}, m)));

// Güvensiz bağlantı ya da API yok: kullanıcıya nasıl düzelteceğini göster. Sorun yoksa false.
export async function mikrofonEngeliGoster() {
  if (window.isSecureContext && navigator.mediaDevices?.getUserMedia) return false;
  if (!window.isSecureContext) {
    const adres = await httpsAdresi();
    pencere(cev("Mikrofon bu adreste kullanılamıyor"),
      el("p", {}, cev`Uygulama güvenli olmayan bir adresten (${location.origin}) açılmış. Tarayıcılar mikrofonu yalnızca https ya da bu bilgisayardaki localhost için verir; o yüzden izin hiç sorulmuyor.`),
      adres
        ? el("p", {}, cev("Şu adresten aç: "), el("a", { href: adres, target: "_blank", rel: "noopener" }, adres))
        : el("p", {}, cev("Telefondan kullanmak için Tailscale https tünelini aç (bilgisayarda: asistan tunel ac) ve o adresten gir.")),
      uygulamada || android || ios
        ? el("p", { sinif: "soluk" }, cev("Uygulamayı ana ekrana bu adresle eklediysen eskisini kaldırıp https adresini açtıktan sonra yeniden ekle."))
        : null);
  } else {
    pencere(cev("Mikrofon desteklenmiyor"), el("p", {}, cev("Bu tarayıcı mikrofon erişimi vermiyor. Güncel Chrome, Edge ya da Safari ile dene.")));
  }
  return true;
}

// Mikrofonu açar; olmazsa nedenini ve çözümünü pencerede gösterip MikrofonHatasi fırlatır.
export async function mikrofonAc(ses = true) {
  if (await mikrofonEngeliGoster()) throw new MikrofonHatasi(cev("güvensiz bağlantı"));
  try {
    return await navigator.mediaDevices.getUserMedia({ audio: ses });
  } catch (e) {
    const ad = e?.name || "";
    if (ad === "NotAllowedError" || ad === "SecurityError" || ad === "PermissionDeniedError") {
      let durum = "";
      try { durum = (await navigator.permissions?.query({ name: "microphone" }))?.state || ""; } catch { /* desteklenmiyor */ }
      pencere(cev("Mikrofon izni kapalı"),
        el("p", {}, durum === "denied"
          ? cev("Bu adres için mikrofon izni daha önce reddedilmiş; tarayıcı artık sormuyor. Şöyle açabilirsin:")
          : cev("Tarayıcı mikrofon izni vermedi. Soru çıkmadıysa izin büyük ihtimalle daha önce reddedildi. Şöyle açabilirsin:")),
        liste(izinAdimlari()));
    } else if (ad === "NotFoundError" || ad === "OverconstrainedError") {
      pencere(cev("Mikrofon bulunamadı"), el("p", {}, cev("Bu cihazda kullanılabilir bir mikrofon görünmüyor.")));
    } else if (ad === "NotReadableError" || ad === "AbortError") {
      pencere(cev("Mikrofon açılamadı"), el("p", {}, cev("Mikrofon başka bir uygulamada (arama, ses kaydı) kullanılıyor olabilir. Onu kapatıp tekrar dene.")));
    } else {
      pencere(cev("Mikrofon açılamadı"), el("p", {}, String(e?.message || e)));
    }
    throw new MikrofonHatasi(ad || "mikrofon");
  }
}
