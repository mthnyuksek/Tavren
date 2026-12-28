// Panel kabuğu: sekmeler (görünüm modülleri + mod sekmeleri), giriş, tema, bağlantı durumu.
// Yeni çekirdek sekme: js/gorunumler/ altına { baslik, ac(kok), kapat?() } döndüren bir modül yaz, aşağıdaki
// CEKIRDEK_GORUNUMLER'e ve sekme_bilgisi.js CEKIRDEK listesine ekle.
// v0.16: hangi sekmenin çubukta, hangisinin ⋯ menüsünde duracağı bilgisayar ve telefon için ayrı ayarlanır
// (arayuz.masaustu_sekmeleri / arayuz.telefon_sekmeleri; Ayarlar → Arayüz). Modlar kendi sekmesini getirebilir.

import { al, gonder, akisiBaslat, akisiDurdur, olaylar, acilisVerisi } from "./api.js";
import { el, pencereKapat, bildir } from "./araclar.js";
import { gorunurlukBaslat } from "./bildirim.js";
import { onaylariBaslat } from "./onay.js";
import { gecisBaslat } from "./kasa_gecisi.js";
import { asistanAdi, asistanAdiAyarla, asistanFotoAyarla } from "./asistan.js";
import { IKONLAR, ikon, ikonAdi, tumSekmeler, duzenle, TELEFON_SORGUSU } from "./sekme_bilgisi.js";
import { mdEleman } from "./markdown.js";
import { sekmeYardimcilari } from "./sekme_yardimcilari.js";
import sohbet from "./gorunumler/sohbet.js";
import kisilik from "./gorunumler/kisilik.js";
import hafiza from "./gorunumler/hafiza.js";
import ayarlar from "./gorunumler/ayarlar.js";
import islemler from "./gorunumler/islemler.js";
import gorevler from "./gorunumler/gorevler.js";
import dosyalar from "./gorunumler/dosyalar.js";
import { cev, sunucudan, sayfayiCevir } from "./dil.js";

const CEKIRDEK_GORUNUMLER = { sohbet, gorevler, dosyalar, kisilik, hafiza, islemler, ayarlar };
let GORUNUMLER = { ...CEKIRDEK_GORUNUMLER };
const VARSAYILAN = "sohbet";

const kok = document.getElementById("icerik");
const nav = document.getElementById("sekmeler");
const ustBaslik = document.getElementById("ust-baslik");
const telefonSorgusu = window.matchMedia(TELEFON_SORGUSU);
let etkin = null;
sayfayiCevir();
let arayuz = { mod_sekmeleri: [], masaustu: null, telefon: null };

// --- mod sekmesi (v0.16): modun sekme.js'i (ES modülü) yalnızca mod açık ve kodu onaylıyken sunulur.
// Sekmeye verilen yardımcılar (v): el, al, gonder, bildir, asistanAdi, arac(ad, girdi) — yalnızca kendi modunun araçları.
// v0.20: markdown(metin), yukle(dosya, {klasor}), bekle(kosul, {ms}), isBekle(kimlik), taslak, metinKutusu, dosyaSecici
// (sekme_yardimcilari.js). Eski sekmeler bunları kullanmadan aynen çalışır.
function modGorunumu(t) {
  let modul = null;
  const hataGoster = (k, metin) => k.replaceChildren(el("h2", {}, t.baslik),
    el("div", { sinif: "kart" }, el("p", { sinif: "hata-metni" }, metin),
      el("p", { sinif: "soluk kucuk-yazi" }, cev("Mod sekmesi yüklenemedi. Ayarlar → Modlar'dan modun açık ve onaylı olduğuna bak."))));
  return {
    baslik: t.baslik,
    async ac(k) {
      try {
        modul = (await import(`/api/modlar/${t.mod}/sekme.js?s=${t.surum}`)).default;
        if (!modul?.ac) throw new Error("sekme.js 'export default { ac(kok, v) }' tanımlamıyor.");
      } catch (e) { return hataGoster(k, e.message); }
      const v = {
        el, al, gonder, bildir, asistanAdi,
        markdown: mdEleman,
        ...sekmeYardimcilari(t.mod),
        async arac(ad, girdi = {}) {
          const s = await gonder(`/api/modlar/${t.mod}/arac/${ad}`, { girdi });
          if (s.hata) throw new Error(sunucudan(s.sonuc));
          return s.sonuc;
        },
      };
      try { await modul.ac(k, v); } catch (e) { hataGoster(k, e.message); }
    },
    kapat() { try { modul?.kapat?.(); } catch { /* mod sekmesi kapanırken hata verse de geç */ } },
  };
}

const cihaz = () => (telefonSorgusu.matches ? "telefon" : "masaustu");

function sekmeBag(s) {
  const a = document.createElement("a");
  a.href = "#" + s.kimlik;
  a.dataset.ad = s.kimlik;
  a.innerHTML = ikonAdi(s.ikon) + `<span>${s.baslik.replace(/[<&>"]/g, "")}</span>`;
  return a;
}

// --- ⋯ menüsü: telefonda alttan açılan sayfa, bilgisayarda yan menünün yanında küçük kart
let menu = null;
function menuKapat() {
  menu?.remove();
  menu = null;
  nav.querySelector(".diger-dugmesi")?.setAttribute("aria-expanded", "false");
}
function menuAc(diger, dugme) {
  if (menu) return menuKapat();
  const etkinAd = document.body.dataset.gorunum;
  menu = el("div", { sinif: "diger-perde", onclick: (e) => { if (e.target === menu) menuKapat(); } },
    el("div", { sinif: "diger-menu", role: "menu" },
      el("div", { sinif: "diger-menu-ust" }, el("span", {}, cev("Diğer sekmeler")),
        el("a", { href: "#ayarlar/Arayüz", sinif: "kucuk-yazi", onclick: menuKapat }, cev("Düzenle"))),
      el("div", { sinif: "diger-izgara" }, diger.map((s) => {
        const a = sekmeBag(s);
        a.setAttribute("role", "menuitem");
        a.classList.toggle("etkin", s.kimlik === etkinAd);
        a.addEventListener("click", menuKapat);
        return a;
      }))));
  // bilgisayarda kart düğmenin hizasında açılır (ekrandan taşmadan)
  const r = dugme.getBoundingClientRect();
  menu.style.setProperty("--menu-ust", Math.max(12, Math.min(r.top - 8, window.innerHeight - 380)) + "px");
  document.body.append(menu);
  dugme.setAttribute("aria-expanded", "true");
  menu.querySelector("a")?.focus({ preventScroll: true });
}
document.addEventListener("keydown", (e) => { if (e.key === "Escape") menuKapat(); });

function sekmeleriCiz() {
  menuKapat();
  const hepsi = tumSekmeler(arayuz.mod_sekmeleri);
  GORUNUMLER = { ...CEKIRDEK_GORUNUMLER };
  for (const s of hepsi) if (s.mod) GORUNUMLER[s.kimlik] = modGorunumu(s);
  const c = cihaz();
  const liste = arayuz[c] || hepsi.map((s) => s.kimlik);
  const { cubuk, diger } = duzenle(hepsi, liste, c);
  const ogeler = cubuk.map(sekmeBag);
  if (diger.length) {
    const d = el("button", { type: "button", sinif: "diger-dugmesi", "aria-haspopup": "menu", "aria-expanded": "false",
      title: cev("Diğer sekmeler"), onclick: (e) => menuAc(diger, e.currentTarget) });
    d.innerHTML = ikon(IKONLAR.diger) + `<span>${cev("Diğer")}</span>`;
    d.dataset.diger = diger.map((s) => s.kimlik).join(" ");
    ogeler.push(d);
  }
  nav.replaceChildren(...ogeler);
  isaretle();
}

function isaretle() {
  const ad = document.body.dataset.gorunum;
  for (const a of nav.querySelectorAll("a")) a.classList.toggle("etkin", a.dataset.ad === ad);
  const d = nav.querySelector(".diger-dugmesi");
  d?.classList.toggle("etkin", (d.dataset.diger || "").split(" ").includes(ad));
}

async function arayuzYukle() {
  const v = acilisVerisi("arayuz") || await al("/api/arayuz").catch(() => null);
  if (v) arayuz = v;
  sekmeleriCiz();
}
// Ayarlar → Arayüz kaydedince ya da bir mod açılıp kapanınca
olaylar.addEventListener("arayuz-degisti", async () => {
  await arayuzYukle();
  const ad = location.hash.slice(1).split("/")[0];
  if (ad && !GORUNUMLER[ad]) location.hash = "#" + VARSAYILAN;
});
telefonSorgusu.addEventListener("change", sekmeleriCiz);

// --- ekran klavyesi: telefonda klavye sayfayı kısaltır (index.html: interactive-widget=resizes-content) ve alt sekme
// çubuğu yazma kutusuyla klavyenin arasında yer kaplar; açıkken gizlenir. Klavye = bir yazı alanı odaktayken sayfanın
// belirgin kısalması (adres çubuğunun oynaması bu kadar büyük değildir). Kapanınca odak yazıda kalsa da çubuk döner.
const YAZI_ALANI = "textarea, input:not([type=checkbox], [type=radio], [type=range], [type=file], [type=button], [type=submit], [type=color])";
let tamBoy = 0, sonEn = 0;
function klavyeDenetle() {
  if (window.innerWidth !== sonEn) { sonEn = window.innerWidth; tamBoy = 0; } // ekran döndü
  tamBoy = Math.max(tamBoy, window.innerHeight);
  document.body.classList.toggle("klavye-acik",
    tamBoy - window.innerHeight > 150 && !!document.activeElement?.matches?.(YAZI_ALANI));
}
window.addEventListener("resize", klavyeDenetle);
document.addEventListener("focusin", klavyeDenetle);
klavyeDenetle();

async function goster() {
  menuKapat();
  const ad = location.hash.slice(1).split("/")[0] || VARSAYILAN;
  const gecerli = GORUNUMLER[ad] ? ad : VARSAYILAN;
  const gorunum = GORUNUMLER[gecerli];
  if (etkin?.kapat) etkin.kapat();
  etkin = gorunum;
  document.body.dataset.gorunum = gecerli;
  isaretle();
  ustBaslik.textContent = gorunum.baslik;
  kok.replaceChildren();
  kok.className = "icerik" + (gorunum.tam ? " tam" : "");
  await gorunum.ac(kok);
  window.ASISTAN_ON = null;  // açılış verisi yalnızca ilk görünüm için (sonra bayatlar)
}

// --- tema: sistem / koyu / açık (bu cihazda hatırlanır)
const TEMALAR = [null, "koyu", "acik"];
const TEMA_IKONU = {
  null: '<circle cx="12" cy="12" r="8"/><path d="M12 4a8 8 0 0 1 0 16z" fill="currentColor"/>',
  koyu: '<path d="M20 14.5A8 8 0 1 1 9.5 4a6.5 6.5 0 0 0 10.5 10.5z"/>',
  acik: '<circle cx="12" cy="12" r="4"/><path d="M12 2.5v2M12 19.5v2M2.5 12h2M19.5 12h2M5.3 5.3l1.4 1.4M17.3 17.3l1.4 1.4M5.3 18.7l1.4-1.4M17.3 6.7l1.4-1.4"/>',
};
const TEMA_ADI = { null: cev("Tema: sistem"), koyu: cev("Tema: koyu"), acik: cev("Tema: açık") };
function temaUygula(t) {
  if (t) document.documentElement.dataset.tema = t; else delete document.documentElement.dataset.tema;
  for (const d of document.querySelectorAll(".tema-dugmesi")) {
    d.innerHTML = ikon(TEMA_IKONU[t]);
    d.title = TEMA_ADI[t] + cev(" (değiştirmek için tıkla)");
  }
}
function temaOku() { try { return localStorage.getItem("asistan-tema"); } catch { return null; } }
for (const d of document.querySelectorAll(".tema-dugmesi")) {
  d.addEventListener("click", () => {
    const simdi = temaOku();
    const sonraki = TEMALAR[(TEMALAR.indexOf(simdi) + 1) % TEMALAR.length];
    try { sonraki ? localStorage.setItem("asistan-tema", sonraki) : localStorage.removeItem("asistan-tema"); } catch { /* yok */ }
    temaUygula(sonraki);
  });
}
temaUygula(temaOku());

// --- bağlantı noktası
function noktaAyarla(durum, baslik) {
  for (const n of document.querySelectorAll(".durum-noktasi")) { n.className = "nokta durum-noktasi " + durum; n.title = baslik; }
}
olaylar.addEventListener("baglanti", (e) => noktaAyarla(e.detail.durum, e.detail.durum === "bagli" ? cev("Bağlı") : cev("Bağlantı koptu")));
olaylar.addEventListener("akis:durum", (e) => noktaAyarla(e.detail.mesgul ? "mesgul" : "bagli", e.detail.mesgul ? cev`${asistanAdi()} yazıyor` : cev("Bağlı")));

// --- hatırlatma: her sekmede küçük bildirim; sekme arkadaysa (izin verildiyse) tarayıcı bildirimi
olaylar.addEventListener("akis:hatirlatma", (e) => {
  const metin = String(e.detail.metin || "");
  bildir("⏰ " + metin.slice(0, 160));
  try {
    if (document.hidden && "Notification" in window && Notification.permission === "granted") {
      new Notification(asistanAdi(), { body: metin.slice(0, 300), tag: "asistan-" + e.detail.gorev });
    }
  } catch { /* tarayıcı desteklemiyor */ }
});

// --- skill değişikliği (v0.10): asistan bir skill'i oluşturunca/değiştirince her sekmede görünür; sessiz değişiklik yok
const SKILL_ISLEM = { olustur: cev("oluşturdu"), degistir: cev("değiştirdi"), sil: cev("sildi") };
olaylar.addEventListener("akis:skill", (e) => {
  const d = e.detail;
  if (d.kaynak !== "asistan") return; // kullanıcının kendi değişikliği zaten önünde
  bildir(cev`🧩 ${asistanAdi()} "${d.ad}" skill'ini ${SKILL_ISLEM[d.islem] || d.islem}. Hafıza → Skiller → Geçmiş`);
});

// --- kasa sıfırlandı (v0.13.1): her açık cihaz baştan yüklensin (eski sohbet ekranda kalmasın)
olaylar.addEventListener("akis:kasa_sifirlandi", () => {
  bildir(cev("Kasa sıfırlandı; sayfa yenileniyor…"));
  setTimeout(() => location.reload(), 1500);
});

// Oturum sunucudan kapatıldı (oturumu_kapat): sayfadaki içerik kalmasın. Tek kapıdaysa kapıdan çıkış (site verisi de
// silinir); doğrudan panelde sayfa yenilenir, giriş ekranı gelir.
olaylar.addEventListener("akis:oturum_kapandi", async () => {
  akisiDurdur();
  document.body.hidden = true;
  const c = await fetch("/kapi/cikis", { method: "POST", credentials: "same-origin", redirect: "manual" }).catch(() => null);
  if (c?.type === "opaqueredirect") location.replace("/kapi/giris");
  else location.reload();
});

// --- giriş
const perde = document.getElementById("giris");
const form = document.getElementById("giris-formu");
const mesaj = document.getElementById("giris-mesaji");
const hata = document.getElementById("giris-hata");

function girisGoster(sifreVar) {
  akisiDurdur();
  perde.hidden = false;
  document.getElementById("giris-alanlari").hidden = !sifreVar;
  mesaj.textContent = sifreVar
    ? cev("Devam etmek için panel şifresini gir.")
    : cev("Bu cihazdan erişim kapalı. Önce panelin çalıştığı bilgisayarda bir panel şifresi belirle (Ayarlar → Erişim ya da: asistan panel sifre).");
  if (sifreVar) document.getElementById("giris-sifre").focus();
}

form.addEventListener("submit", async (e) => {
  e.preventDefault();
  hata.textContent = "";
  try {
    await gonder("/api/giris", { sifre: document.getElementById("giris-sifre").value });
    document.getElementById("giris-sifre").value = "";
    perde.hidden = true;
    basla();
  } catch (err) {
    hata.textContent = err.message;
  }
});

olaylar.addEventListener("giris-gerekli", async (e) => {
  if (!perde.hidden) return;
  if (e.detail?.sifre_gerekli) return girisGoster(false);
  const d = await al("/api/erisim").catch(() => ({ sifre_var: true }));
  girisGoster(d.sifre_var);
});

// --- pencere
document.getElementById("pencere-kapat").addEventListener("click", pencereKapat);
document.getElementById("pencere").addEventListener("click", (e) => { if (e.target.id === "pencere") pencereKapat(); });
document.addEventListener("keydown", (e) => { if (e.key === "Escape") pencereKapat(); });

// --- başlangıç
let basladi = false;
async function basla() {
  akisiBaslat();
  gecisBaslat();
  gorunurlukBaslat(); // panel önde mi: sunucu önde açıkken bildirim göndermez
  // Asistan adı görünümler çizilmeden gelsin (yazılarda geçiyor); durum alınamazsa yedek adla devam.
  // durum ve sekme düzeni birlikte (ikisi de açılışta gömülü gelmişse istek yok)
  const [d] = await Promise.all([acilisVerisi("durum") || al("/api/durum").catch(() => null), arayuzYukle()]);
  if (d) {
    document.getElementById("kisitli-isaret").hidden = !d.kisitlama?.etkin;
    if ("asistan_adi" in d) {
      asistanAdiAyarla(d.asistan_adi);
      asistanFotoAyarla(d.asistan_foto);
    } else {
      // Eski sürüm sunucu (panel güncellemeden önce açılmış): yeni arayüz dosyalarını sunar ama durumda ad yoktur.
      // Yedek "Asistan" adında kalmasın; ad Kişilik'ten okunur.
      const k = await al("/api/kisilik").catch(() => null);
      asistanAdiAyarla(k?.alanlar?.find((a) => a.ad === "ad")?.deger);
    }
  }
  if (!basladi) {
    basladi = true;
    window.addEventListener("hashchange", goster);
  }
  goster();
}

sekmeleriCiz();
onaylariBaslat();
let erisim = acilisVerisi("erisim");
// Sayfa başka bir uygulamadaki bağlantıdan açıldıysa tarayıcı ilk istekte çerezi göndermemiş olabilir:
// giriş ekranını göstermeden önce bir kez taze sor (v0.19.2; yoksa her seferinde yeni oturum açılıyordu).
if (!erisim || erisim.giris_gerekli) erisim = await al("/api/erisim").catch(() => erisim);
if (!erisim) {
  mesaj.textContent = cev("Sunucuya ulaşılamadı.");
  perde.hidden = false;
  document.getElementById("giris-alanlari").hidden = true;
} else if (erisim.giris_gerekli) {
  girisGoster(erisim.sifre_var);
} else {
  basla();
}
