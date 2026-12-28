// Ayarlar (v0.16 yeni görünüm): solda (telefonda ayrı sayfa) gruplu kategori menüsü, sağda kategori sayfası.
// Kategoriler ayar şemasından gelir (her ayarın yanında "varsayılana döndür"); bazı kategorilerin üstünde özel bölüm
// vardır (UST), bazıları tamamen özeldir (OZEL: Erişim, Kasa, Durum). Üstteki kutu tüm ayarlarda arar.
// Arayüz: sekmelerin bilgisayarda ve telefonda çubukta mı ⋯ menüsünde mi duracağı (arayuz.* ayarları).

import { al, yaz, sil, gonder, olaylar } from "../api.js";
import { el, dene, onayla, bildir, gun, saat, pencereAc, pencereKapat } from "../araclar.js";
import * as bildirimMod from "../bildirim.js";
import { telefonBolumu } from "../telefon.js";
import { asistanAdi } from "../asistan.js";
import { IKONLAR, ikon, ikonAdi, tumSekmeler, duzenle, TELEFON_AZAMI, TELEFON_SORGUSU } from "../sekme_bilgisi.js";
import { cev, sunucudan, kucuk, YEREL, DILLER, dilSec, secilenDil } from "../dil.js";

let kok = null;
let menuKutusu = null;
let sayfa = null;
let veri = null;
let aramaKutusu = null;
let etkinKategori = null;

// Kategori bilgisi: ikon, kısa açıklama, grup. Şemada olup burada olmayan kategori "Diğer" grubuna düşer.
const KATEGORI = {
  "Modeller": { ikon: "cip", ipucu: cev("Sohbet ve hafıza modelleri"), grup: cev("Asistan") },
  "Hafıza": { ikon: "hafiza", ipucu: cev("Özetleme, hatırlama, eşikler"), grup: cev("Asistan") },
  "Skiller": { ikon: "kitap", ipucu: cev("Talimat dosyaları"), grup: cev("Asistan") },
  "Araçlar": { ikon: "arac", ipucu: cev("Dosya, web ve komut araçları"), grup: cev("Asistan") },
  "İzinler": { ikon: "kalkan", ipucu: cev("Serbest, onaylı ya da kapalı işlemler"), grup: cev("Asistan") },
  "Görevler": { ikon: "gorevler", ipucu: cev("Hatırlatmalar ve zamanlanmış işler"), grup: cev("Asistan") },
  "Uyandırma": { ikon: "zil", ipucu: cev("Modların ve scriptlerin asistanı çalıştırması"), grup: cev("Asistan") },
  "Ses": { ikon: "ses", ipucu: cev("Ses tanıma, sesli cevap, arama"), grup: cev("İletişim") },
  "Bildirimler": { ikon: "zil", ipucu: cev("Telefona ve tarayıcıya bildirim"), grup: cev("İletişim") },
  "Telegram": { ikon: "ucak", ipucu: cev("Telegram botu"), grup: cev("İletişim") },
  "Arayüz": { ikon: "ekran", ipucu: cev("Sekmelerin yeri ve sırası"), grup: cev("Uygulama") },
  "Modlar": { ikon: "mod", ipucu: cev("Ek yetenek paketleri"), grup: cev("Uygulama") },
  "Panel": { ikon: "kaydirici", ipucu: cev("Adres, port, oturum süresi"), grup: cev("Uygulama") },
  "Erişim": { ikon: "anahtar", ipucu: cev("Telefondan bağlan, şifre, cihazlar"), grup: cev("Uygulama") },
  "Kasa": { ikon: "kutu", ipucu: cev("Kasayı sıfırla"), grup: cev("Sistem") },
  "Durum": { ikon: "bilgi", ipucu: cev("Sürüm ve çalışma bilgisi"), grup: cev("Sistem") },
};
const GRUPLAR = [cev("Asistan"), cev("İletişim"), cev("Uygulama"), cev("Sistem"), cev("Diğer")];
const GIZLI_ONEK = ["arayuz."];  // kendi düzenleyicisi olan ayarlar ham satır olarak gösterilmez
const bilgi = (ad) => KATEGORI[ad] || { ikon: "kaydirici", ipucu: "", grup: cev("Diğer") };
// Mod ayarının açıklaması "[Mod adı] ..." diye gelir; ikisi ayrı çevrilir.
const aciklama = (a) => {
  const [, mod, metin] = /^\[([^\]]+)\] ([^]*)$/.exec(a.aciklama) || [];
  return mod ? `[${sunucudan(mod)}] ${sunucudan(metin)}` : sunucudan(a.aciklama);
};
const telefonda = () => window.matchMedia(TELEFON_SORGUSU).matches;
const ikonKutusu = (ad, sinif = "") => el("span", { sinif: "ikon-kutusu " + sinif, html: ikonAdi(bilgi(ad).ikon) });

// Tarayıcı kimliğinden kısa cihaz adı (v0.19.2): "Android telefon · Chrome" gibi; tam metin düğmenin ipucunda.
function cihazAdi(ua) {
  if (!ua) return cev("(bilinmeyen cihaz)");
  const sistem = /iPhone/.test(ua) ? "iPhone" : /iPad/.test(ua) ? "iPad" : /Android/.test(ua) ? (/Mobile/.test(ua) ? cev("Android telefon") : cev("Android tablet"))
    : /Windows/.test(ua) ? "Windows" : /Mac OS X/.test(ua) ? "Mac" : /Linux/.test(ua) ? "Linux" : cev("Cihaz");
  const tarayici = /Edg\//.test(ua) ? "Edge" : /OPR\//.test(ua) ? "Opera" : /Firefox\//.test(ua) ? "Firefox"
    : /CriOS|Chrome\//.test(ua) ? "Chrome" : /Safari\//.test(ua) ? "Safari" : "";
  return tarayici ? `${sistem} · ${tarayici}` : sistem;
}

function ayarGirdisi(a) {
  const girdi = ayarGirdisiYap(a);
  if (a.kilitli) { girdi.disabled = true; for (const g of girdi.querySelectorAll("select, input, button")) g.disabled = true; }
  return girdi;
}

// ------------------------------------------------------------------ model seçici (bağlantı → model)
// Model adı elle yazılmaz. Liste sunucudan gelir (hangi bağlantı hazır, hangi modeller var). Son liste elde tutulur:
// seçici her zaman dolu çizilir, tazesi arkadan gelir ve yalnızca değişen yere dokunur (açık liste kapanmaz).
// Listede olmayan mevcut değer "şu anki ayar" olarak korunur.
let modelListesi = null;
let modelIstegi = 0;
let ilkModeller = null;
const modelDinleyicileri = new Set();

function modelleriTazele(kalan = 8) {
  const no = ++modelIstegi;  // yalnızca son istek geçerli (ayar bu arada değişmiş olabilir)
  const tekrar = () => setTimeout(() => { if (no === modelIstegi && kok) modelleriTazele(kalan - 1); }, 1200);
  return al("/api/modeller").then((d) => {
    if (no !== modelIstegi) return;
    modelListesi = d.baglantilar;
    for (const f of [...modelDinleyicileri]) f();
    if (kalan > 0 && modelListesi.some((b) => b.bekliyor)) tekrar();
  }).catch((e) => {
    if (no !== modelIstegi) return;
    for (const f of [...modelDinleyicileri]) f(e);
    if (kalan > 0) tekrar();
  });
}

// Seçenekler aynıysa öğelere dokunulmaz; yoksa yeniden yazılır ve seçili değer korunur.
function secenekleriYaz(kutu, secenekler) {
  const ayni = kutu.options.length === secenekler.length && secenekler.every(([v], i) => kutu.options[i].value === v);
  if (ayni) {
    secenekler.forEach(([, ad], i) => { if (kutu.options[i].textContent !== ad) kutu.options[i].textContent = ad; });
    return;
  }
  const onceki = kutu.value;
  kutu.replaceChildren(...secenekler.map(([v, ad]) => el("option", { value: v }, ad)));
  if (secenekler.some(([v]) => v === onceki)) kutu.value = onceki;
}

function modelSecici(a, kaydet) {
  const tam = a.model_secici.tur === "tam";  // değilse yalnızca Claude model adı (mod kendi claude sürecini açar)
  const bos = sunucudan(a.model_secici.bos);
  const deger = String(a.deger);
  const ayrac = deger.indexOf(":");
  const kayitliBaglanti = tam ? (ayrac > 0 ? deger.slice(0, ayrac) : "") : "claude_cli";
  const kayitliModel = tam ? (ayrac > 0 ? deger.slice(ayrac + 1) : deger) : deger;
  const baglantiSecimi = el("select", { "aria-label": cev`${a.anahtar} bağlantı`, "data-secim": "baglanti" });
  const modelSecimi = el("select", { "aria-label": cev`${a.anahtar} model`, "data-secim": "model" });
  const durum = el("p", { sinif: "kucuk-yazi model-durumu" });
  const kutu = el("div", { sinif: "model-secici" },
    el("div", { sinif: "model-secimleri" }, baglantiSecimi, modelSecimi), durum);
  baglantiSecimi.hidden = !tam;

  function baglantilariYaz() {
    const liste = modelListesi || [];
    const secenekler = liste.map((b) => [b.kimlik,
      b.hazir ? sunucudan(b.ad) : `${sunucudan(b.ad)} (${b.bekliyor ? cev("bakılıyor…") : cev("kurulum gerekli")})`]);
    if (bos) secenekler.unshift(["", bos]);
    else if (!kayitliBaglanti) secenekler.unshift(["", cev("Bağlantı seç…")]);
    if (kayitliBaglanti && !liste.some((b) => b.kimlik === kayitliBaglanti)) {
      secenekler.push([kayitliBaglanti, modelListesi ? cev`${kayitliBaglanti} (şu anki ayar)` : kayitliBaglanti]);
    }
    secenekleriYaz(baglantiSecimi, secenekler);
  }

  function modelleriYaz() {
    const kimlik = tam ? baglantiSecimi.value : "claude_cli";
    const b = (modelListesi || []).find((x) => x.kimlik === kimlik);
    const adlar = b?.modeller || [];
    const kayitli = kimlik === kayitliBaglanti ? kayitliModel : "";
    const secenekler = adlar.map((m) => [m.model, sunucudan(m.ad)]);
    if (!kayitli) secenekler.unshift(["", adlar.length ? cev("Model seç…") : b?.bekliyor ? cev("Bakılıyor…") : cev("Seçilecek model yok")]);
    else if (!adlar.some((m) => m.model === kayitli)) {
      secenekler.unshift([kayitli, modelListesi ? cev`${kayitli} (şu anki ayar)` : kayitli]);
    }
    secenekleriYaz(modelSecimi, secenekler);
    modelSecimi.hidden = tam && !kimlik;
    // Ana sohbet satırında ya da değiştirirken bağlantının ne olduğu; her yerde eksik olan şey.
    const anlat = tam && (a.anahtar === "modeller.sohbet" || kimlik !== kayitliBaglanti);
    const metin = !b ? "" : [anlat ? sunucudan(b.aciklama) : "", !b.hazir || kimlik !== kayitliBaglanti ? sunucudan(b.durum) : "",
      anlat && !b.arac && !b.aciklama.includes("araç") ? cev("Araç kullanamaz.") : "",
      kimlik !== kayitliBaglanti ? cev("Kaydetmek için modeli seç.") : ""].filter(Boolean).join(" ");
    durum.textContent = metin;
    durum.hidden = !metin;
    durum.classList.toggle("uyari", !!b && !b.hazir && !b.bekliyor);
  }

  baglantiSecimi.addEventListener("change", () => {
    if (baglantiSecimi.value === "") return kaydet("");  // yalnızca boş bırakılabilen ayarlarda bu seçenek var
    modelleriYaz();
    modelSecimi.value = baglantiSecimi.value === kayitliBaglanti ? kayitliModel : "";
  });
  modelSecimi.addEventListener("change", () => {
    const model = modelSecimi.value;
    if (model) kaydet(tam ? `${baglantiSecimi.value}:${model}` : model);
  });

  baglantilariYaz();
  baglantiSecimi.value = kayitliBaglanti;
  modelleriYaz();
  modelSecimi.value = kayitliModel;

  let gorundu = false;
  const dinle = (hata) => {
    if (kutu.isConnected) gorundu = true;
    else if (gorundu) return modelDinleyicileri.delete(dinle);  // sayfa yeniden çizildi
    if (hata) {
      if (!modelListesi) { durum.textContent = cev`Model listesi alınamadı: ${hata.message}`; durum.hidden = false; }
      return;
    }
    baglantilariYaz();
    modelleriYaz();
  };
  modelDinleyicileri.add(dinle);
  return kutu;
}

// ------------------------------------------------------------------ yol listesi (her klasör ayrı satır)
// Kayıt biçimi aynı kalır (';' ile ayrılmış metin). En altta hep boş bir satır durur; boşaltılan satır kendiliğinden
// silinir. Odak kaybolmasın diye kaydedince sayfa yeniden çizilmez, yalnızca ayarın alt bilgisi tazelenir.
// Kayda yalnızca yazımı bitmiş satırlar girer (data-deger): yarım yazılmış bir yol (ör. "C:\\") erişime açılmasın.
const yollaraBol = (metin) => String(metin).split(";").map((y) => y.trim().replace(/^"(.*)"$/, "$1").trim()).filter(Boolean);

function yolListesi(a) {
  const kutu = el("div", { sinif: "yol-listesi" });
  let kayitli = yollaraBol(a.deger).join(";");
  let sira = Promise.resolve();  // art arda kayıtlar birbirini geçmesin

  function kaydet() {
    const deger = [...kutu.querySelectorAll("input")].flatMap((g) => yollaraBol(g.dataset.deger)).join(";");
    if (deger === kayitli) return;
    kayitli = deger;
    sira = sira.then(() => dene(async () => {
      await yaz(`/api/ayarlar/${a.anahtar}`, { deger }).catch((e) => { kayitli = null; throw e; });
      veri = await al("/api/ayarlar");
      const yeni = veri.sekmeler.flatMap((s) => s.ayarlar).find((x) => x.anahtar === a.anahtar);
      const satir = kutu.closest(".ayar-satiri");
      if (!yeni || !satir) return;
      satir.classList.toggle("degisik", yeni.degisti);
      const eskiAlt = satir.querySelector(".ayar-alt");
      const kategori = eskiAlt.querySelector(".cip:not(.vurgu):not(.uyari)")?.textContent || null;
      eskiAlt.replaceWith(ayarSatiri(yeni, kategori).querySelector(".ayar-alt"));
    }, cev("Kaydedildi")));
  }

  function satirEkle(deger = "") {
    const girdi = el("input", { type: "text", value: deger, "aria-label": cev`${a.anahtar} klasör`,
      placeholder: cev("Klasör yolu ekle"), autocomplete: "off", spellcheck: "false" });
    girdi.dataset.deger = deger;
    const silDugmesi = el("button", { sinif: "dugme hayalet kucuk yol-sil", type: "button", title: cev("Bu satırı sil"),
      "aria-label": cev("Bu satırı sil"), onmousedown: (e) => e.preventDefault(),  // odak ve satırlar tıklarken kaymasın
      onclick: () => { satir.dataset.silindi = "1"; satir.remove(); kaydet(); } }, "✕");
    const satir = el("div", { sinif: "yol-satiri" }, girdi, silDugmesi);
    const sonMu = () => satir === kutu.lastElementChild;
    silDugmesi.classList.toggle("bos", !deger);
    girdi.addEventListener("input", () => {
      if (!sonMu() || !girdi.value.trim()) return;
      silDugmesi.classList.remove("bos");
      satirEkle();
    });
    const bitir = () => {
      if (!girdi.value.trim() && !sonMu()) { satir.dataset.silindi = "1"; satir.remove(); }
      else if (yollaraBol(girdi.value).length > 1) {  // "a;b" yapıştırıldı: ayrı satırlara
        const [ilk, ...kalan] = yollaraBol(girdi.value);
        girdi.value = ilk;
        let onceki = satir;
        for (const y of kalan) { satirEkle(y); onceki.after(kutu.lastElementChild); onceki = onceki.nextElementSibling; }
      }
      girdi.dataset.deger = girdi.value;
      kaydet();
    };
    // Pencere odağı gidince (yolu başka yerden kopyalarken) satıra dokunulmaz.
    girdi.addEventListener("blur", () => { if (document.activeElement !== girdi && !satir.dataset.silindi) bitir(); });
    girdi.addEventListener("keydown", (e) => {
      if (e.key !== "Enter") return;
      e.preventDefault();
      const sonraki = satir.nextElementSibling?.querySelector("input");
      if (sonraki) sonraki.focus();  // blur kaydeder
      else bitir();
    });
    kutu.append(satir);
  }

  for (const y of yollaraBol(a.deger)) satirEkle(y);
  satirEkle();
  return kutu;
}

function ayarGirdisiYap(a) {
  const kaydet = (deger) => dene(async () => {
    await yaz(`/api/ayarlar/${a.anahtar}`, { deger });
    modelleriTazele();
    await yenile();
  }, a.yeniden_acilis ? cev("Kaydedildi. Panel yeniden açılınca geçerli olur.") : cev("Kaydedildi"));
  if (a.model_secici) return modelSecici(a, kaydet);  // eski sunucu göndermez: aşağıdaki metin kutusu
  if (a.yollar) return yolListesi(a);
  if (a.tur === "bool") {
    return el("input", { type: "checkbox", sinif: "anahtar-dugme", role: "switch", checked: a.deger,
      "aria-label": a.anahtar, onchange: (e) => kaydet(e.target.checked) });
  }
  if (a.secenekler) {
    return el("select", { onchange: (e) => kaydet(e.target.value), "aria-label": a.anahtar },
      a.secenekler.map((s) => el("option", { value: s, selected: s === a.deger }, sunucudan(s))));
  }
  const sayi = a.tur === "int" || a.tur === "float";
  return el("input", {
    type: sayi ? "number" : "text", value: a.deger, min: a.min ?? undefined, max: a.max ?? undefined,
    step: a.tur === "float" ? "any" : undefined, "aria-label": a.anahtar, inputmode: sayi ? "decimal" : undefined,
    onchange: (e) => kaydet(sayi ? (a.tur === "int" ? parseInt(e.target.value, 10) : parseFloat(e.target.value)) : e.target.value),
  });
}

// Bir ayar: açıklama ana metin, anahtar küçük; açık/kapalı, seçim ve sayı sağda; metin alanı altta tam genişlik.
function ayarSatiri(a, kategori = null) {
  const genis = !!a.model_secici || !!a.yollar || !(a.tur === "bool" || a.secenekler || a.tur === "int" || a.tur === "float");
  const sifirla = a.degisti && !a.kilitli
    ? el("button", { sinif: "dugme hayalet kucuk", type: "button", title: cev`Varsayılan: ${a.varsayilan === "" ? cev("(boş)") : a.varsayilan}`,
      onclick: (e) => { e.preventDefault(); dene(async () => { await sil(`/api/ayarlar/${a.anahtar}`); modelleriTazele(); await yenile(); }, cev("Varsayılana döndü")); } },
      cev("↺ varsayılan"))
    : null;
  return el("div", { sinif: "ayar-satiri" + (genis ? " genis" : "") + (a.degisti ? " degisik" : "") },
    el("div", { sinif: "ayar-metin" },
      el("div", { sinif: "ayar-aciklama" }, aciklama(a)),
      el("div", { sinif: "ayar-alt" },
        kategori ? el("span", { sinif: "cip" }, sunucudan(kategori)) : null,
        el("code", {}, a.anahtar),
        a.kilitli ? el("span", { sinif: "cip uyari" }, cev("kısıtlı modda kilitli")) : a.degisti ? el("span", { sinif: "cip vurgu" }, cev("değişti")) : null,
        sifirla)),
    el("div", { sinif: "ayar-girdi" }, ayarGirdisi(a)));
}

const blok = (baslik, ...icerik) => el("section", { sinif: "kart ayar-blok" }, baslik ? el("h3", {}, baslik) : null, ...icerik);

async function erisimBolumu() {
  const e = await al("/api/erisim");
  if (e.kapi) {  // v0.21: tek kapıdan girildi; parola ve oturumlar kapıda (yönetim paneli)
    return el("div", { sinif: "yigin" }, el("h3", {}, cev("Kapı hesabı")),
      el("p", { sinif: "soluk kucuk-yazi" }, cev`Kapıdan "${e.kapi}" hesabıyla girdin. Parolayı panelin çalıştığı bilgisayardaki yönetim paneli değiştirir.`),
      el("button", { sinif: "dugme", onclick: () => dene(async () => { await gonder("/api/cikis"); location.href = "/kapi/giris"; }) }, cev("Bu cihazda çıkış yap")));
  }
  if (veri.salt_okunur) {  // kısıtlı modda uzaktan: şifre/oturum değiştiremez, yalnızca kendi çıkışı
    return el("div", { sinif: "yigin" }, el("h3", {}, cev("Bu cihaz")),
      el("button", { sinif: "dugme", onclick: () => dene(async () => { await gonder("/api/cikis"); location.reload(); }) }, cev("Bu cihazda çıkış yap")));
  }
  const yeni = el("input", { type: "password", placeholder: cev("yeni şifre (en az 8 karakter)"), autocomplete: "new-password" });
  const tekrar = el("input", { type: "password", placeholder: cev("yeni şifre tekrar"), autocomplete: "new-password" });
  const eski = e.sifre_var ? el("input", { type: "password", placeholder: cev("mevcut şifre"), autocomplete: "current-password" }) : null;
  const sifreFormu = el("form", { sinif: "yigin", onsubmit: (ev) => {
    ev.preventDefault();
    if (yeni.value !== tekrar.value) return bildir(cev("Şifreler aynı değil."), true);
    dene(async () => { await gonder("/api/sifre", { yeni: yeni.value, eski: eski?.value }); await sekmeAc("Erişim"); },
      cev("Şifre kaydedildi. Diğer cihazlar yeniden giriş yapacak."));
  } }, eski, yeni, tekrar, el("button", { sinif: "dugme birincil", type: "submit" }, e.sifre_var ? cev("Şifreyi değiştir") : cev("Şifre belirle")));

  const parcalar = [
    telefonBolumu(() => sekmeAc("Erişim")),
    el("h3", {}, cev("Panel şifresi")),
    el("p", { sinif: "soluk kucuk-yazi" }, e.hesapli === false
      ? cev("Bu kasanın hesabı yok: panel, şifre olsa da yalnızca bu bilgisayardan açılır. Şifre koyarsan burada da sorulur.")
      : e.sifre_var
      ? cev("Şifre var: her cihaz (bu bilgisayar dahil) giriş yapar. Uzaktan erişime hazır.")
      : cev("Şifre yok: panel yalnızca bu bilgisayardan açılır. Telefondan ya da başka bir ağdan erişmek için önce şifre belirle.")),
    e.yerel || e.sifre_var ? sifreFormu : el("p", { sinif: "soluk" }, cev("İlk şifre yalnızca panelin çalıştığı bilgisayardan belirlenebilir.")),
  ];
  if (e.sifre_var) {
    const o = await al("/api/oturumlar").catch(() => ({ oturumlar: [] }));
    parcalar.push(el("h3", { style: "margin-top:1.2em" }, cev("Giriş yapmış cihazlar")),
      el("ul", { sinif: "liste" }, o.oturumlar.map((s) => el("li", { sinif: "kucuk-yazi satir", style: "justify-content:space-between;align-items:center" },
        el("div", {},
          el("div", {}, cihazAdi(s.cihaz) + (s.bu ? cev(" · bu cihaz") : "")),
          el("div", { sinif: "soluk" }, cev("son: ") + new Date(s.son * 1000).toLocaleString(YEREL) +
            cev(" · giriş: ") + new Date(s.olusturma * 1000).toLocaleString(YEREL))),
        s.bu ? null : el("button", { sinif: "dugme kucuk", title: s.cihaz || "", onclick: () =>
          dene(async () => { await sil(`/api/oturumlar/${s.kimlik}`); yenile(); }) }, cev("Çıkış"))))),
      el("div", { sinif: "satir" },
        el("button", { sinif: "dugme", onclick: () => dene(async () => { await gonder("/api/cikis"); location.reload(); }) }, cev("Bu cihazda çıkış yap")),
        o.oturumlar.length > 1 ? el("button", { sinif: "dugme", onclick: () => onayla(cev("Bu cihaz dışındaki tüm oturumlar kapansın mı?")) &&
          dene(async () => { await sil("/api/oturumlar?digerleri=1"); yenile(); }) }, cev("Diğer cihazlardan çıkış")) : null,
        el("button", { sinif: "dugme tehlike", onclick: () => onayla(cev("Tüm cihazların oturumu kapansın mı? (bu cihaz dahil)")) &&
          dene(async () => { await sil("/api/oturumlar"); location.reload(); }) }, cev("Tüm cihazlardan çıkış"))));
  }
  const t = await al("/api/tunel").catch(() => null);
  const tunelSatiri = !t?.kurulu
    ? el("p", { sinif: "soluk kucuk-yazi" }, cev("Tailscale bu bilgisayarda kurulu değil."))
    : el("table", { sinif: "tablo" },
      el("tr", {}, el("td", {}, "Tailscale"), el("td", {}, t.giris ? el("span", { sinif: "cip basari" }, cev("bağlı")) : el("span", { sinif: "cip uyari" }, sunucudan(t.durum) || cev("bağlı değil")))),
      el("tr", {}, el("td", {}, cev("tünel")), el("td", {}, t.acik ? el("span", { sinif: "cip basari" }, cev("açık")) : el("span", { sinif: "cip" }, cev("kapalı")))),
      t.adres ? el("tr", {}, el("td", {}, cev("adres")), el("td", {}, t.acik ? el("a", { href: t.adres, target: "_blank", rel: "noopener" }, t.adres) : t.adres)) : null);
  parcalar.push(el("h3", { style: "margin-top:1.2em" }, cev("İnternetten erişim (Tailscale)")), tunelSatiri,
    el("p", { sinif: "soluk kucuk-yazi" },
      cev("Sabit adresle her yerden açmak için panelin çalıştığı bilgisayarda: 'asistan tunel ac' (önce panel şifresi gerekir). Kapatmak: 'asistan tunel kapat'.")));
  return el("div", { sinif: "yigin" }, ...parcalar);
}

async function durumBolumu() {
  const d = await al("/api/durum");
  return el("table", { sinif: "tablo" }, Object.entries(d).map(([a, v]) => el("tr", {}, el("td", {}, sunucudan(a.replaceAll("_", " "))), el("td", {}, String(v).split("\n").map(sunucudan).join("\n")))));
}

// Seçili modelin uyarıları (ör. ücretsiz Gemini anahtarı, araçsız model); yoksa bölüm çizilmez.
function modelUyarilari() {
  const liste = veri.model_uyarilari || [];
  return liste.length ? el("div", { sinif: "model-uyarisi" }, liste.map((s) => el("p", {}, "⚠ " + sunucudan(s)))) : null;
}

async function telegramDurumu() {
  const t = await al("/api/telegram");
  const parcalar = [el("h3", {}, cev("Bağlantı"))];
  if (!t.kayitli || !t.izinliler.length) {
    parcalar.push(el("p", { sinif: "soluk kucuk-yazi" },
      cev("Telegram bağlı değil. Bağlamak için panelin çalıştığı bilgisayarda paneli kapat ve terminalde 'asistan telegram baglan' çalıştır: BotFather'dan aldığın token'ı sorar, sonra bota /start yazmanı bekler.")));
  } else {
    const durum = t.calisiyor ? (t.hata ? cev("hata: ") + sunucudan(t.hata) : cev("çalışıyor")) : (t.etkin ? cev("çalışmıyor (panel yeniden açılınca başlar)") : cev("kapalı (telegram.etkin)"));
    parcalar.push(el("table", { sinif: "tablo" },
      el("tr", {}, el("td", {}, cev("bot")), el("td", {}, "@" + t.bot)),
      el("tr", {}, el("td", {}, cev("durum")), el("td", {}, durum)),
      el("tr", {}, el("td", {}, cev("izinli")), el("td", {}, t.izinliler.map((k) => `${k.ad} (${k.id})`).join(", ")))),
      el("p", { sinif: "soluk kucuk-yazi" }, cev("Kişi eklemek: 'asistan telegram baglan' (aynı token, boş geç). Çıkarmak: 'asistan telegram kaldir --kimlik <no>'.")));
  }
  return parcalar;
}

async function sesDurumu() {
  const s = await al("/api/ses");
  const satir = (ad, b, ek) => el("tr", {}, el("td", {}, ad), el("td", {}, b.hazir ? cev("hazır · ") + ek : cev("yok: ") + sunucudan(b.neden)));
  return [
    el("h3", {}, cev("Durum")),
    el("table", { sinif: "tablo" },
      satir(cev("duyma"), s.duyma, `${s.duyma.model} (${s.duyma.cihaz})`),
      satir(cev("konuşma"), s.konusma, s.konusma.ses || "-"),
      el("tr", {}, el("td", {}, cev("kasadaki sesler")), el("td", {}, s.konusma.sesler.join(", ") || cev("yok")))),
    el("p", { sinif: "soluk kucuk-yazi" },
      cev`Kurulum: Kod klasöründe '.venv\\Scripts\\pip install -e .[ses]', sonra 'asistan ses kur'. ${asistanAdi()} her zaman yazıyla cevap verir; sesli cevabı yalnızca sen isteyince gönderir.`),
  ];
}

async function bildirimDurumu() {
  const b = await al("/api/bildirim");
  const parcalar = [el("h3", {}, cev("Bu cihaz"))];
  if (!b.kurulu) {
    parcalar.push(el("p", { sinif: "soluk kucuk-yazi" }, sunucudan(b.neden)));
  } else if (!bildirimMod.destekleniyor()) {
    parcalar.push(el("p", { sinif: "soluk kucuk-yazi" }, bildirimMod.ios() && !bildirimMod.anaEkranda()
      ? cev("iPhone/iPad'de bildirim için: Safari'de Paylaş → Ana Ekrana Ekle, sonra paneli ana ekrandaki Tavren simgesinden aç ve buraya dön.")
      : cev("Bu tarayıcı Web Push desteklemiyor ya da bağlantı güvenli değil (https ya da bu bilgisayardan localhost gerekir).")));
  } else {
    const abonelik = await bildirimMod.mevcutAbonelik().catch(() => null);
    const kayitli = abonelik && b.abonelikler.some((a) => a.cihaz === bildirimMod.cihazKimligi());
    parcalar.push(el("div", { sinif: "satir arali" },
      el("span", {}, kayitli ? cev("Bu cihazda bildirimler açık.") : cev("Bu cihazda bildirim kapalı.")),
      el("span", { sinif: "satir" },
        kayitli
          ? el("button", { sinif: "dugme kucuk", onclick: () => dene(async () => { await bildirimMod.kapat(); await sekmeAc("Bildirimler"); }, cev("Bu cihazda kapatıldı")) }, cev("Kapat|mod"))
          : el("button", { sinif: "dugme birincil kucuk", onclick: () => dene(async () => { await bildirimMod.ac(); await sekmeAc("Bildirimler"); }, cev("Bildirimler açıldı")) }, cev("Bu cihazda aç")))));
  }
  if (b.kurulu) {
    parcalar.push(el("h3", { style: "margin-top:1.2em" }, cev`Bildirim alan cihazlar (${b.abonelikler.length})`));
    parcalar.push(b.abonelikler.length
      ? el("ul", { sinif: "liste" }, b.abonelikler.map((a) => el("li", {}, el("div", { sinif: "satir arali" },
        el("div", {}, el("strong", {}, a.ad || cev("cihaz")),
          a.cihaz === bildirimMod.cihazKimligi() ? el("span", { sinif: "cip vurgu", style: "margin-left:6px" }, cev("bu cihaz")) : null,
          el("div", { sinif: "soluk kucuk-yazi" }, cev`${a.servis} · eklendi ${gun(a.olusturma)}`
            + (a.son_basari ? cev` · son gönderim ${gun(a.son_basari)} ${saat(a.son_basari)}` : "")
            + (a.son_hata ? cev` · son hata: ${sunucudan(a.son_hata)}` : ""))),
        el("button", { sinif: "dugme hayalet kucuk tehlike", onclick: () => dene(async () => { await sil(`/api/bildirim/abone/${a.id}`); await sekmeAc("Bildirimler"); }, cev("Kaldırıldı")) }, cev("Kaldır"))))))
      : el("p", { sinif: "soluk kucuk-yazi" }, cev("Henüz yok. Telefonda paneli açıp burada \"Bu cihazda aç\"a bas.")));
    if (b.abonelikler.length) {
      parcalar.push(el("button", { sinif: "dugme kucuk", onclick: async () => {
        const s = await dene(() => gonder("/api/bildirim/dene"));
        if (s) bildir(cev`Deneme bildirimi: ${s.gonderilen} / ${s.abonelik} cihaza gönderildi`);
      } }, cev("Deneme bildirimi gönder")));
    }
    parcalar.push(el("p", { sinif: "soluk kucuk-yazi" },
      cev("Bildirimler yalnızca panel (asistan panel) açıkken gider. Panel bir cihazda önünde açıkken bildirim gelmez (bildirim.onde_iken). İçerik uçtan uca şifreli gider; Apple/Google push sunucuları metni okuyamaz.")));
  }
  return parcalar;
}

// Asistanın yazdığı mod: kodu çalıştırılmadan önce burada incelenir. Onay, incelenen kodun özetine bağlı.
async function modKodunuGoster(m) {
  const k = await al(`/api/modlar/${m.ad}/kod`);
  const kutu = el("div", { sinif: "yigin" },
    el("p", { sinif: "soluk kucuk-yazi" },
      (k.asistan_yazdi ? cev`${asistanAdi()} bu modu kendisi yazdı. `
        : k.kaynak === "asistan" ? cev("Bu mod kasaya elle eklenmiş (Sistem/Modlar/). ")
        : cev("Bu mod uygulamayla geliyor ama bu kasada açılmadan önce kodunu incelemeni istiyor. "))
      + cev("Onaylarsan bu kod bilgisayarında senin yetkinle çalışır; ne yaptığından emin değilsen onaylama. Kod güncellenirse onay düşer, yeniden incelersin. ")
      + (k.bagimliliklar.length ? cev`Kurulacak paketler: ${k.bagimliliklar.join(", ")}.` : cev("Ek paket yok."))),
    el("h4", {}, "mod.toml"), el("pre", { sinif: "kod-blogu" }, k.mod_toml),
    k.araclar_py ? el("h4", {}, "araclar.py") : null, k.araclar_py ? el("pre", { sinif: "kod-blogu" }, k.araclar_py) : null,
    k.sekme_js ? el("h4", {}, cev("sekme.js (panel sekmesi; tarayıcıda senin oturumunla çalışır)")) : null,
    k.sekme_js ? el("pre", { sinif: "kod-blogu" }, k.sekme_js) : null,
    Object.entries(k.skiller || {}).map(([ad, metin]) => [el("h4", {}, cev`skiller/${ad} (asistana verilen talimat)`), el("pre", { sinif: "kod-blogu" }, metin)]),
    el("div", { sinif: "satir" },
      k.onayli ? el("span", { sinif: "cip vurgu" }, cev("onaylı"))
        : k.misafir && k.asistan_yazdi ? el("span", { sinif: "cip uyari" }, cev("kısıtlı modda yalnızca panelin bilgisayarından onaylanır"))
        : el("button", { sinif: "dugme birincil", type: "button", onclick: async () => {
          if (await dene(() => gonder(`/api/modlar/${m.ad}/onayla`, { ozet: k.ozet }), cev`${sunucudan(m.baslik)} onaylandı ve açıldı`) !== undefined) {
            pencereKapat();
            olaylar.dispatchEvent(new Event("arayuz-degisti"));
            await sekmeAc("Modlar");
          }
        } }, cev("Onayla ve aç")),
      k.kaynak !== "asistan" || k.misafir ? null : el("button", { sinif: "dugme tehlike", type: "button", onclick: async () => {
        if (!onayla(cev`${sunucudan(m.baslik)} modu silinsin mi? (yedeğe taşınır)`)) return;
        if (await dene(() => sil(`/api/modlar/${m.ad}`), cev("Silindi")) !== undefined) {
          pencereKapat();
          olaylar.dispatchEvent(new Event("arayuz-degisti"));
          await yenile();  // modun ayarları da listeden kalksın
        }
      } }, cev("Sil")),
      el("span", { sinif: "soluk kucuk-yazi" }, cev("özet |kod") + k.ozet.slice(0, 12))));
  pencereAc(cev`${sunucudan(m.baslik)} — kod`, kutu);
}

async function modlarDurumu() {
  const v = await al("/api/modlar");
  const kart = (m) => {
    const hal = !m.onayli ? cev("onay bekliyor") : m.kurulu ? (m.acik ? cev("açık") : cev("kapalı")) : cev("kurulum gerekli");
    const kasanin = m.kaynak === "asistan";  // Sistem/Modlar/: asistan yazdı ya da elle eklendi
    const incelenir = kasanin || m.onay_gerekli;
    return el("li", {},
      el("div", { sinif: "satir arali" },
        el("span", {}, el("strong", {}, sunucudan(m.baslik)), " ",
          el("span", { sinif: "cip" + (m.acik && m.kurulu ? " vurgu" : "") }, hal), " ",
          m.sekme ? el("span", { sinif: "cip", title: cev("Bu mod panelde kendi sekmesini getirir (Ayarlar → Arayüz)") }, cev("sekme: ") + sunucudan(m.sekme.baslik)) : null, " ",
          el("span", { sinif: "soluk kucuk-yazi" }, `${m.ad} · v${m.surum}${m.asistan_yazdi ? cev` · ${asistanAdi()} yazdı` : kasanin ? cev(" · kasaya eklendi") : ""}${m.araclar.length ? " · " + m.araclar.join(", ") : ""}`)),
        el("span", { sinif: "satir" },
          incelenir ? el("button", { sinif: "dugme" + (m.onayli ? "" : " birincil") + " kucuk", type: "button",
            onclick: () => dene(() => modKodunuGoster(m)) }, m.onayli ? cev("Kodu gör") : cev("Kodu incele")) : null,
          m.kurulu || !m.onayli ? null : el("button", { sinif: "dugme birincil kucuk", type: "button", onclick: async (e) => {
            e.target.disabled = true;
            e.target.textContent = cev("Kuruluyor…");
            const s = await dene(() => gonder(`/api/modlar/${m.ad}/kur`), cev`${sunucudan(m.baslik)} kuruldu ve açıldı`);
            if (s === undefined) e.target.disabled = false;
            await sekmeAc("Modlar");
          } }, cev("Kur|mod")),
          !m.onayli ? null : el("button", { sinif: "dugme kucuk", type: "button", onclick: () => dene(async () => {
            await gonder(`/api/modlar/${m.ad}`, { acik: !m.acik });
            olaylar.dispatchEvent(new Event("arayuz-degisti"));
            await yenile();
          }, m.acik ? cev("Kapatıldı") : cev("Açıldı")) }, m.acik ? cev("Kapat|mod") : cev("Aç|mod")))),
      el("div", { sinif: "soluk", style: "margin-top: 4px" }, sunucudan(m.aciklama)),
      m.eksik.length ? el("div", { sinif: "soluk kucuk-yazi" }, cev("Eksik bağımlılık: ") + m.eksik.join(", ")) : null);
  };
  return [
    el("h3", {}, cev("Mod listesi")),
    el("p", { sinif: "soluk kucuk-yazi" },
      cev`Bağımlılık getiren yetenekler mod olarak gelir. Kur, gerekli Python paketini bu bilgisayara indirir (internet gerekir, birkaç dakika sürebilir). Açık ve kurulu modların araçlarını ${asistanAdi()} bir sonraki mesajdan itibaren kullanır. Kasanın Sistem/Modlar/ klasörüne elle koyduğun modlar da burada görünür; kodunu inceleyip onaylayınca çalışır. `
      + (v.asistan_yazabilir ? cev`${asistanAdi()} kendine mod da yazabilir; onun yazdığı mod sen kodu inceleyip onaylamadan çalışmaz.`
        : cev`${asistanAdi()} bu kasada yeni mod yazamaz${v.misafir ? cev(" (kısıtlı mod)") : ""}; buradaki modları kullanabilirsin.`)),
    v.misafir ? null : modEkleKutusu(),
    v.modlar.length ? el("ul", { sinif: "liste" }, v.modlar.map(kart)) : el("p", { sinif: "soluk" }, cev("Mod yok.")),
  ];
}

// Mod ekleme: sürükle bırak ya da bilgisayardan seç (mod klasörü ya da zip). Eklenen mod onaylanana kadar çalışmaz.
function modEkleKutusu() {
  const zipGirdi = el("input", { type: "file", accept: ".zip,application/zip", hidden: true, onchange: (e) => {
    const [f] = e.target.files;
    if (f) modGonder(() => zipPaketi(f));
    e.target.value = "";
  } });
  const klasorGirdi = el("input", { type: "file", webkitdirectory: true, hidden: true, onchange: (e) => {
    const liste = [...e.target.files].map((f) => ({ yol: f.webkitRelativePath || f.name, dosya: f }));
    if (liste.length) modGonder(() => klasorPaketi(liste));
    e.target.value = "";
  } });
  const kutu = el("div", { sinif: "mod-ekle" },
    el("strong", {}, cev("Mod ekle")),
    el("div", { sinif: "soluk kucuk-yazi" }, cev("Mod klasörünü ya da zip dosyasını buraya sürükle ya da bilgisayardan seç. Eklenen mod, sen kodunu inceleyip onaylamadan çalışmaz.")),
    el("div", { sinif: "satir" },
      el("button", { sinif: "dugme kucuk", type: "button", onclick: () => klasorGirdi.click() }, cev("Klasör seç")),
      el("button", { sinif: "dugme kucuk", type: "button", onclick: () => zipGirdi.click() }, cev("Zip seç"))),
    zipGirdi, klasorGirdi);
  kutu.addEventListener("dragover", (e) => { e.preventDefault(); kutu.classList.add("surukleniyor"); });
  kutu.addEventListener("dragleave", (e) => { if (!kutu.contains(e.relatedTarget)) kutu.classList.remove("surukleniyor"); });
  kutu.addEventListener("drop", (e) => {
    e.preventDefault();
    kutu.classList.remove("surukleniyor");
    // girişler olay sırasında alınmalı: ilk await'ten sonra tarayıcı listeyi boşaltır
    const girisler = [...e.dataTransfer.items].map((o) => o.webkitGetAsEntry?.()).filter(Boolean);
    const dosyalar = [...e.dataTransfer.files];
    if (dosyalar.length === 1 && !girisler[0]?.isDirectory && dosyalar[0].name.toLowerCase().endsWith(".zip")) {
      modGonder(() => zipPaketi(dosyalar[0]));
    } else if (girisler.some((g) => g.isDirectory)) {
      modGonder(async () => klasorPaketi((await Promise.all(girisler.map(girisDosyalari))).flat()));
    } else bildir(cev("Bir mod klasörü ya da tek bir zip dosyası bırak."), true);
  });
  return kutu;
}

const MOD_PAKET_AZAMI = 6 * 1024 * 1024;
const modGurultusu = (yol) => /(^|\/)(__pycache__|\.git|__MACOSX|node_modules|\.venv)\//.test(yol);

const base64Oku = (dosya) => new Promise((tamam, hata) => {
  const o = new FileReader();
  o.onload = () => tamam(String(o.result).split(",")[1] || "");
  o.onerror = () => hata(new Error(cev("Dosya okunamadı: ") + dosya.name));
  o.readAsDataURL(dosya);
});

async function zipPaketi(dosya) {
  if (dosya.size > MOD_PAKET_AZAMI) throw new Error(cev("Zip çok büyük (en fazla 6 MB)."));
  return { zip: await base64Oku(dosya) };
}

async function klasorPaketi(liste) {
  liste = liste.filter((d) => !modGurultusu(d.yol));
  if (liste.length > 500 || liste.reduce((t, d) => t + d.dosya.size, 0) > MOD_PAKET_AZAMI) {
    throw new Error(cev("Klasör çok büyük: yalnızca modun kendi klasörünü seç (en fazla 6 MB)."));
  }
  return { dosyalar: await Promise.all(liste.map(async (d) => ({ yol: d.yol, veri: await base64Oku(d.dosya) }))) };
}

async function girisDosyalari(giris) {
  const yol = giris.fullPath.replace(/^\//, "");
  if (modGurultusu(yol + "/")) return [];
  if (giris.isFile) return [{ yol, dosya: await new Promise((t, h) => giris.file(t, h)) }];
  const okuyucu = giris.createReader();
  const sonuc = [];
  // readEntries parça parça verir (en fazla 100); boş dönene kadar iste
  for (let parca; (parca = await new Promise((t, h) => okuyucu.readEntries(t, h))).length;) {
    for (const g of parca) sonuc.push(...await girisDosyalari(g));
    if (sonuc.length > 500) throw new Error(cev("Klasörde çok fazla dosya var: yalnızca modun kendi klasörünü seç."));
  }
  return sonuc;
}

async function modGonder(paketYap) {
  await dene(async () => {
    const paket = await paketYap();
    let s;
    try {
      s = await gonder("/api/mod-ekle", paket);
    } catch (e) {
      if (e.durum === 404) throw new Error(cev("Mod ekleme için önce Tavren'i kapatıp yeniden aç (güncelleme yeni kuruldu)."));
      if (e.kod !== "mod_var") throw e;
      if (!onayla(e.message + cev("\n\nDeğiştirilsin mi? Yeni hâli onaylanana kadar mod çalışmaz."))) return;
      s = await gonder("/api/mod-ekle", { ...paket, degistir: true });
    }
    bildir(cev`${sunucudan(s.mod.baslik)} eklendi, onayını bekliyor.`
      + (s.atlanan.length ? cev` Alınmayan dosyalar: ${s.atlanan.slice(0, 5).join(", ")}${s.atlanan.length > 5 ? "…" : ""}` : ""));
    olaylar.dispatchEvent(new Event("arayuz-degisti"));
    await yenile();  // yeni modun ayarları da listeye gelsin
    await modKodunuGoster(s.mod);
  });
}

// Kasa (v0.13.1): sıfırlama. Yazarak onay ister; önce yedek alınır.
async function kasaBolumu() {
  const girdi = el("input", { type: "text", placeholder: "SIFIRLA", autocomplete: "off", spellcheck: "false" });
  const dugme = el("button", { sinif: "dugme tehlike", type: "button", disabled: true }, cev("Kasayı sıfırla"));
  girdi.addEventListener("input", () => { dugme.disabled = girdi.value.trim() !== "SIFIRLA"; });
  const sonucKutusu = el("div", {});
  dugme.addEventListener("click", async () => {
    if (!onayla(cev("Kasa sıfırlansın mı? Sohbet ve hafıza silinecek (önce yedek alınır)."))) return;
    dugme.disabled = true;
    dugme.textContent = cev("Yedek alınıyor ve sıfırlanıyor…");
    const s = await dene(() => gonder("/api/kasa/sifirla", { onay: "SIFIRLA" }));
    dugme.textContent = cev("Kasayı sıfırla");
    if (!s) { dugme.disabled = false; return; }
    sonucKutusu.replaceChildren(el("div", { sinif: "kart" },
      el("strong", {}, cev("Sıfırlandı.")), el("div", { sinif: "kucuk-yazi", style: "overflow-wrap:anywhere" }, cev("Yedek: ") + s.yedek),
      s.hatalar.length ? el("div", { sinif: "hata-metni kucuk-yazi" }, cev("Silinemeyenler: ") + s.hatalar.map(sunucudan).join("; ")) : null));
  });
  return el("div", { sinif: "yigin" },
    el("h3", {}, cev("Kasayı sıfırla")),
    el("p", {}, cev("Kasayı ilk günkü hâline döndürür. Önce kasanın tam yedeği alınır (Sistem/Yedekler/sifirlama_<tarih>.zip), sonra:")),
    el("ul", {},
      el("li", {}, el("strong", {}, cev("Silinir: ")), cev("tüm sohbet ve hafıza (özetler, olgular, etiketler), görevler, işlem ve token kayıtları, skill'ler ve geçmişi, Alan/ ve Asistan_Alani/ içeriği, sesli mesaj dosyaları, asistanın yazdığı modlar, kişilik ve profil fotoğrafı, diğer ayarlar.")),
      el("li", {}, el("strong", {}, cev("Kalır: ")), cev("port ve tünel gibi panel ayarları, panel şifresi ve oturumlar, Telegram bağlantısı, bildirim ayarları ve kayıtlı cihazlar, kısıtlı mod, sesler, yedekler."))),
    el("p", { sinif: "soluk kucuk-yazi" }, cev`Devam etmek için kutuya SIFIRLA yaz. ${asistanAdi()} o sırada cevap yazıyorsa bitmesini bekle. Açık tüm cihazlarda sayfa yenilenir.`),
    el("div", { sinif: "satir" }, girdi, dugme),
    sonucKutusu);
}

// ------------------------------------------------------------------ Arayüz: dil (yalnızca bu cihazda)
function dilSecimi() {
  const secim = el("select", { "aria-label": "Dil · Language", "data-secim": "dil", onchange: () => {
    dilSec(secim.value);
    location.reload();
  } }, el("option", { value: "" }, cev("Cihazın dili")),
  Object.entries(DILLER).map(([kod, ad]) => el("option", { value: kod, lang: kod }, ad)));
  secim.value = secilenDil();
  return el("div", { sinif: "tasarim-secimi" }, secim,
    el("p", { sinif: "soluk kucuk-yazi" }, cev`Yalnızca bu cihazdaki ekranı değiştirir. ${asistanAdi()} hangi dilde konuşacağını Kişilik → dil alanından alır.`));
}

// ------------------------------------------------------------------ Arayüz: eski / yeni görünüm
// Kaydedince sayfa baştan yüklenir (yeni görünümü sunucu ekler); ?arayuz=eski adresten temizlenir.
function tasarimSecimi(secili) {
  const sec = (deger) => dene(async () => {
    await yaz("/api/ayarlar/arayuz.tasarim", { deger });
    history.replaceState(null, "", location.pathname + location.hash);
    location.reload();
  });
  return el("div", { sinif: "tasarim-secimi" },
    el("div", { sinif: "bolumlu-secim", role: "group", "aria-label": cev("Arayüz") },
      [["eski", cev("Eski")], ["yeni", cev("Yeni")]].map(([k, ad]) => el("button", { type: "button", "data-tasarim": k,
        sinif: k === secili ? "etkin" : "", "aria-pressed": String(k === secili), onclick: () => sec(k) }, ad))),
    el("p", { sinif: "soluk kucuk-yazi" }, cev("Arayüz seçimi bu kasanın tüm cihazlarında geçerlidir. Yeni arayüz açılmazsa adresin sonuna ?arayuz=eski ekle.")));
}

// ------------------------------------------------------------------ Arayüz (v0.16): sekme düzeni
let duzenCihazi = null;  // düzenlenen cihaz: "telefon" | "masaustu" (ilk açılışta bu cihaz)
const DUZEN_AYARI = { telefon: "arayuz.telefon_sekmeleri", masaustu: "arayuz.masaustu_sekmeleri" };

async function arayuzBolumu() {
  const v = await al("/api/arayuz");
  const hepsi = tumSekmeler(v.mod_sekmeleri);
  duzenCihazi ||= telefonda() ? "telefon" : "masaustu";
  const kutu = el("div", { sinif: "yigin" });

  const kaydet = (liste) => dene(async () => {
    await yaz(`/api/ayarlar/${DUZEN_AYARI[duzenCihazi]}`, { deger: liste.join(";") });
    v[duzenCihazi] = liste;
    olaylar.dispatchEvent(new Event("arayuz-degisti"));
    ciz();
  });
  const varsayilan = () => dene(async () => {
    await sil(`/api/ayarlar/${DUZEN_AYARI[duzenCihazi]}`);
    Object.assign(v, await al("/api/arayuz"));
    olaylar.dispatchEvent(new Event("arayuz-degisti"));
    ciz();
  }, cev("Varsayılan düzene dönüldü"));

  function satir(s, dugmeler) {
    return el("li", { sinif: "duzen-satiri" },
      el("span", { sinif: "ikon-kutusu kucuk", html: ikonAdi(s.ikon) }),
      el("span", { sinif: "duzen-ad" }, s.baslik, s.mod ? el("span", { sinif: "cip", style: "margin-left:8px" }, cev("mod")) : null),
      el("span", { sinif: "satir duzen-dugmeleri" }, dugmeler));
  }
  const kucukDugme = (metin, baslik, is, kapali = false) =>
    el("button", { sinif: "dugme hayalet kucuk", type: "button", title: baslik, "aria-label": baslik, disabled: kapali, onclick: is }, metin);

  function ciz() {
    const telefon = duzenCihazi === "telefon";
    const { cubuk, diger } = duzenle(hepsi, v[duzenCihazi], duzenCihazi);
    const kimlikler = cubuk.map((s) => s.kimlik);
    const dolu = telefon && cubuk.length >= TELEFON_AZAMI;
    const tasi = (i, yon) => { const l = [...kimlikler]; [l[i], l[i + yon]] = [l[i + yon], l[i]]; kaydet(l); };

    const onizleme = el("div", { sinif: "onizleme " + duzenCihazi, "aria-hidden": "true" },
      el("div", { sinif: "onizleme-cubuk" },
        cubuk.map((s) => el("span", { sinif: "onizleme-oge", html: ikonAdi(s.ikon) + `<small>${s.baslik.replace(/[<&>"]/g, "")}</small>` })),
        diger.length ? el("span", { sinif: "onizleme-oge diger", html: ikon(IKONLAR.diger) + `<small>${cev("Diğer")}</small>` }) : null));

    kutu.replaceChildren(
      el("div", { sinif: "bolumlu-secim", role: "tablist" },
        [["telefon", cev("Telefon")], ["masaustu", cev("Bilgisayar")]].map(([k, ad]) =>
          el("button", { type: "button", role: "tab", "aria-selected": String(k === duzenCihazi), sinif: k === duzenCihazi ? "etkin" : "",
            onclick: () => { duzenCihazi = k; ciz(); } }, ad))),
      el("p", { sinif: "soluk kucuk-yazi" }, telefon
        ? cev`Telefonda alt çubukta en fazla ${TELEFON_AZAMI} sekme durur; diğerleri sağdaki ⋯ Diğer menüsünden açılır.`
        : cev("Bilgisayarda yan menüde görünen sekmeler. Diğerleri menünün altındaki ⋯ Diğer'den açılır.")),
      onizleme,
      el("h4", {}, telefon ? cev`Alt çubukta (${cubuk.length}/${TELEFON_AZAMI})` : cev`Yan menüde (${cubuk.length})`),
      cubuk.length
        ? el("ol", { sinif: "duzen-listesi" }, cubuk.map((s, i) => satir(s, [
          kucukDugme("↑", cev("Yukarı taşı"), () => tasi(i, -1), i === 0),
          kucukDugme("↓", cev("Aşağı taşı"), () => tasi(i, 1), i === cubuk.length - 1),
          kucukDugme(cev("⋯'e taşı"), cev("Diğer menüsüne taşı"), () => kaydet(kimlikler.filter((k) => k !== s.kimlik))),
        ])))
        : el("p", { sinif: "soluk kucuk-yazi" }, cev("Çubuk boş; tüm sekmeler ⋯ menüsünde.")),
      el("h4", {}, cev`⋯ Diğer menüsünde (${diger.length})`),
      diger.length
        ? el("ul", { sinif: "duzen-listesi" }, diger.map((s) => satir(s, [
          kucukDugme(cev("Çubuğa ekle"), dolu ? cev`Çubuk dolu (en fazla ${TELEFON_AZAMI})` : cev("Çubuğa ekle"),
            () => kaydet([...kimlikler, s.kimlik]), dolu),
        ])))
        : el("p", { sinif: "soluk kucuk-yazi" }, cev("Hepsi çubukta.")),
      el("div", { sinif: "satir arali" },
        el("span", { sinif: "soluk kucuk-yazi" }, cev("Modların sekmeleri açıldıklarında önce ⋯ menüsüne gelir.")),
        el("button", { sinif: "dugme kucuk", type: "button", onclick: varsayilan }, cev("Varsayılan düzen"))));
  }
  ciz();
  // eski sürümle açık kalmış sunucu "tasarim" göndermez: seçim gösterilmez
  return [el("h3", {}, "Dil · Language"), dilSecimi(),
    ...(v.tasarim ? [el("h3", {}, cev("Görünüm")), tasarimSecimi(v.tasarim)] : []), el("h3", {}, cev("Sekme düzeni")), kutu];
}

// ------------------------------------------------------------------ kategori menüsü + sayfa
// ------------------------------------------------------------------ hafıza (v0.18)
// Prompttaki hafızanın boyutu + hafıza bakımı: önizle (olgulara dokunmaz) → işaretlileri uygula (önce yedek) → geri al.
const kisaZaman = (iso) => new Date(iso).toLocaleString(YEREL, { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" });
const BAKIM_DURUM = { onizleme: [cev("önizleme"), "uyari"], uygulandi: [cev("uygulandı"), "basari"], geri_alindi: [cev("geri alındı"), ""], vazgecildi: [cev("vazgeçildi"), ""] };

function degisiklikListesi(k, secilebilir) {
  const v = k.uygulanan && k.durum !== "onizleme" ? k.uygulanan : k.oneri;
  const kutular = { birlestir: [], arsiv: [], kalicilik: [] };
  const kutu = (tur, deger, isaretli) => {
    if (!secilebilir) return null;
    const c = el("input", { type: "checkbox", checked: isaretli });
    kutular[tur].push([c, deger]);
    return c;
  };
  const tarih = (iso) => gun(iso);
  const parcalar = [];
  if (v.birlestir.length) {
    parcalar.push(el("h4", {}, cev`Birleşecekler (${v.birlestir.length})`),
      el("ul", { sinif: "liste" }, v.birlestir.map((g, i) => el("li", {},
        el("label", { sinif: "satir", style: "align-items:flex-start" }, kutu("birlestir", i, true),
          el("div", {}, el("strong", {}, (g.yeni ? `#${g.yeni} ` : "") + g.metin),
            g.kalici ? el("span", { sinif: "cip vurgu", style: "margin-left:6px" }, cev("profil")) : null,
            el("ul", { sinif: "kucuk-yazi soluk", style: "margin:4px 0 0 1em; padding:0" }, g.eski.map((e) =>
              el("li", {}, `#${e.id} · ${tarih(e.zaman)}${e.kalici ? cev(" · profil") : ""}: ${e.metin}`)))))))));
  }
  if (v.arsivle.length) {
    parcalar.push(el("h4", {}, cev`Arşive alınacaklar (${v.arsivle.length})`),
      el("p", { sinif: "soluk kucuk-yazi" }, cev("Silinmez: prompttaki listeden çıkar, hafizada_ara ile bulunur, Hafıza → Olgular → Arşiv'den geri getirilebilir.")),
      el("ul", { sinif: "liste" }, v.arsivle.map((a) => el("li", {},
        el("label", { sinif: "satir", style: "align-items:flex-start" }, kutu("arsiv", a.id, true),
          el("div", {}, `#${a.id}: ${a.metin}`,
            el("div", { sinif: "kucuk-yazi soluk" }, a.sebep + (a.yerine ? cev` · yerine #${a.yerine}` : ""))))))));
  }
  if (v.kalicilik_kaldir.length) {
    parcalar.push(el("h4", {}, cev("Profilden (kalıcılıktan) çıkarılsın mı?")),
      el("p", { sinif: "soluk kucuk-yazi" }, cev("Yalnızca işaretlediklerin uygulanır. Kalıcı olmayan olgu zamanla prompttan düşer.")),
      el("ul", { sinif: "liste" }, v.kalicilik_kaldir.map((x) => el("li", {},
        el("label", { sinif: "satir", style: "align-items:flex-start" }, kutu("kalicilik", x.id, false),
          el("div", {}, `#${x.id}: ${x.metin}`, x.sebep ? el("div", { sinif: "kucuk-yazi soluk" }, x.sebep) : null))))));
  }
  if (!parcalar.length) parcalar.push(el("p", { sinif: "soluk" }, cev("Değiştirilecek bir şey bulunmadı.")));
  if (v.atlanan) parcalar.push(el("p", { sinif: "soluk kucuk-yazi" }, cev`Öneriden sonra değişen ${v.atlanan} madde atlandı.`));
  const secim = () => ({
    birlestirme_haric: kutular.birlestir.filter(([c]) => !c.checked).map(([, d]) => d),
    arsiv_haric: kutular.arsiv.filter(([c]) => !c.checked).map(([, d]) => d),
    kalicilik: kutular.kalicilik.filter(([c]) => c.checked).map(([, d]) => d),
  });
  return { kok: el("div", { sinif: "yigin" }, ...parcalar), secim };
}

function bakimGoster(k) {
  const onizleme = k.durum === "onizleme";
  const liste = degisiklikListesi(k, onizleme);
  const dugmeler = onizleme
    ? el("div", { sinif: "satir arali" },
      el("button", { sinif: "dugme hayalet", onclick: () => dene(async () => { await sil(`/api/hafiza/bakim/${k.id}`); pencereKapat(); await kategoriAc("Hafıza"); }) }, cev("Vazgeç")),
      el("button", { sinif: "dugme birincil", onclick: () => dene(async () => {
        await gonder(`/api/hafiza/bakim/${k.id}/uygula`, liste.secim());
        pencereKapat();
        await kategoriAc("Hafıza");
      }, cev("Uygulandı. Geri almak için listedeki Geri al.")) }, cev("İşaretlileri uygula")))
    : el("div", { sinif: "satir" }, el("button", { sinif: "dugme", onclick: pencereKapat }, cev("Kapat")));
  pencereAc(cev`Hafıza bakımı #${k.id} · ${BAKIM_DURUM[k.durum][0]}`, el("div", { sinif: "yigin" },
    onizleme ? el("p", { sinif: "soluk kucuk-yazi" },
      cev("Bu bir önizleme, henüz hiçbir olgu değişmedi. İşaretini kaldırdığın madde uygulanmaz. Uygulamadan önce veritabanı yedeklenir (Sistem/Yedekler/hafiza).")) : null,
    k.yedek ? el("p", { sinif: "soluk kucuk-yazi" }, cev("Yedek: ") + k.yedek) : null,
    liste.kok, dugmeler));
}

async function hafizaBolumu() {
  const [d, b] = await Promise.all([al("/api/hafiza/durum"), al("/api/hafiza/bakim")]);
  const o = d.olgu, z = d.ozet;
  const tablo = el("table", { sinif: "tablo" },
    el("tr", {}, el("td", {}, cev("olgular")), el("td", {}, cev`${o.giren} / ${o.aktif} aktif olgu · ~${o.token} / ${o.butce} token` + (o.arsiv ? cev` · arşivde ${o.arsiv}` : ""))),
    el("tr", {}, el("td", {}, cev("konuşma özetleri")), el("td", {}, cev`${z.giren} / ${z.ozetli} bölüm · ~${z.token} / ${z.butce} token` + (z.disarida ? cev` · promptta olmayan ${z.disarida} eski bölüm` : ""))),
    d.uzun_ozet_token ? el("tr", {}, el("td", {}, cev("uzun vadeli özet")), el("td", {}, cev`~${d.uzun_ozet_token} token`)) : null,
    el("tr", {}, el("td", {}, cev("toplam")), el("td", {}, cev`~${d.toplam_token} token` + (d.gorunum_token !== undefined && d.gorunum_token !== d.toplam_token ? cev` (şu an sohbette: ~${d.gorunum_token})` : ""))));
  const bekleyen = b.bakimlar.find((k) => k.durum === "onizleme");
  const baslat = el("button", { sinif: "dugme birincil", onclick: async () => {
    baslat.disabled = true; baslat.textContent = cev("Hazırlanıyor… (yarım dakika sürebilir)");
    const k = await dene(() => gonder("/api/hafiza/bakim"));
    baslat.disabled = false; baslat.textContent = cev("Hafıza bakımı (önizle)");
    if (k) { bakimGoster(k); kategoriAc("Hafıza"); }
  } }, cev("Hafıza bakımı (önizle)"));
  const gecmis = b.bakimlar.length ? el("ul", { sinif: "liste" }, b.bakimlar.slice(0, 10).map((k) => el("li", {},
    el("div", { sinif: "satir arali" },
      el("div", {}, el("span", { sinif: "cip " + BAKIM_DURUM[k.durum][1] }, BAKIM_DURUM[k.durum][0]), " ",
        el("span", { sinif: "kucuk-yazi" }, `#${k.id} · ${kisaZaman(k.zaman)}${k.otomatik ? cev(" · otomatik") : ""} · ${sunucudan(k.ozet_metni)}`)),
      el("div", { sinif: "satir" },
        el("button", { sinif: "dugme hayalet kucuk", onclick: () => bakimGoster(k) }, k.durum === "onizleme" ? cev("Aç") : cev("Ayrıntı")),
        k.durum === "uygulandi" ? el("button", { sinif: "dugme hayalet kucuk tehlike", onclick: () => onayla(cev`Bakım #${k.id} geri alınsın mı? Birleşen olgular eski hâllerine, arşivlenenler listeye döner.`)
          && dene(async () => { const s = await gonder(`/api/hafiza/bakim/${k.id}/geri-al`); bildir(cev`Geri alındı: ${s.geri} değişiklik` + (s.atlanan ? cev`, ${s.atlanan} madde atlandı` : "")); await kategoriAc("Hafıza"); }) }, cev("Geri al")) : null))))) : null;
  return [
    el("h3", {}, cev("Prompttaki hafıza")),
    tablo,
    el("p", { sinif: "soluk kucuk-yazi" },
      cev`${asistanAdi()} her mesajda bunları görür. Sığmayan eski olgu ve özetleri hafizada_ara ile bulur. Değişiklikler sohbete ara verince prompta yansır (hafiza.tazeleme_bekleme_dk).`),
    el("h3", { style: "margin-top:1.2em" }, cev("Hafıza bakımı")),
    el("p", { sinif: "soluk kucuk-yazi" },
      cev("Hafıza modeli benzer olguları birleştirmeyi, eskiyenleri arşive almayı önerir. Önce önizleme gelir, sen uygulayana kadar hiçbir şey değişmez. ") +
      (b.otomatik ? cev("Otomatik bakım açık (hafiza.bakim_otomatik): arada kendiliğinden uygulanır.") : cev("Otomatik bakım kapalı (hafiza.bakim_otomatik)."))),
    el("div", { sinif: "satir" }, baslat, bekleyen ? el("button", { sinif: "dugme", onclick: () => bakimGoster(bekleyen) }, cev`Bekleyen önizleme #${bekleyen.id}`) : null),
    gecmis,
  ];
}

const OZEL = { "Erişim": erisimBolumu, "Kasa": kasaBolumu, "Durum": durumBolumu };
// Şemadan gelen ayarların üstüne eklenen bölüm (başlığıyla)
const UST = {
  "Modeller": [cev("Dikkat"), modelUyarilari],
  "Telegram": [cev("Bağlantı"), telegramDurumu], "Ses": [cev("Durum"), sesDurumu], "Bildirimler": [cev("Bu cihaz"), bildirimDurumu],
  "Modlar": [cev("Modlar"), modlarDurumu], "Arayüz": [cev("Sekme düzeni"), arayuzBolumu],
  "Hafıza": [cev("Prompttaki hafıza"), hafizaBolumu],
};
// Kısıtlı modda uzaktaki misafir (v0.13.2): değiştiremediği ayarlar sunucudan hiç gelmez; yalnızca
// değiştirebileceği bölümler görünür (bu cihazda bildirim, modlar, çıkış, durum).
const MISAFIR_OZEL = ["Erişim", "Durum"];
const MISAFIR_UST = ["Arayüz", "Bildirimler", "Modlar"];  // v0.19.3: misafir modları açıp kapatır, kurar

function kategoriAdlari() {
  if (!veri.salt_okunur) return [...veri.sekmeler.map((s) => s.ad), ...Object.keys(OZEL)];
  return [...MISAFIR_UST, ...veri.sekmeler.map((s) => s.ad).filter((ad) => !MISAFIR_UST.includes(ad)), ...MISAFIR_OZEL];
}

function menuCiz() {
  const adlar = kategoriAdlari();
  const gruplar = GRUPLAR.map((g) => [g, adlar.filter((ad) => bilgi(ad).grup === g)]).filter(([, l]) => l.length);
  menuKutusu.replaceChildren(...gruplar.map(([g, liste]) => el("div", { sinif: "ayar-menu-grup" },
    el("div", { sinif: "ayar-menu-baslik" }, g),
    el("div", { sinif: "ayar-menu-liste" }, liste.map((ad) => el("button", {
      type: "button", sinif: "ayar-menu-oge" + (ad === etkinKategori ? " etkin" : ""), "data-ad": ad,
      onclick: () => kategoriAc(ad, { gecmis: true }),
    }, ikonKutusu(ad), el("span", { sinif: "ayar-menu-metin" }, el("span", {}, sunucudan(ad)), bilgi(ad).ipucu ? el("small", {}, bilgi(ad).ipucu) : null),
    el("span", { sinif: "ok", html: ikon('<path d="m9 6 6 6-6 6"/>', 16) })))))));
}

function sayfaUst(ad) {
  return el("div", { sinif: "ayar-sayfa-ust" },
    el("button", { sinif: "dugme hayalet kucuk geri-dugmesi", type: "button", "aria-label": cev("Ayarlar'a dön"),
      onclick: menuyeDon, html: ikon('<path d="m15 6-6 6 6 6"/>', 18) + `<span>${cev("Ayarlar")}</span>` }),
    el("div", { sinif: "ayar-sayfa-baslik" }, ikonKutusu(ad, "buyuk"),
      el("div", {}, el("h2", {}, sunucudan(ad)), bilgi(ad).ipucu ? el("p", { sinif: "soluk" }, bilgi(ad).ipucu) : null)));
}

async function kategoriAc(ad, { gecmis = false } = {}) {
  etkinKategori = ad;
  if (aramaKutusu) aramaKutusu.value = "";
  for (const b of menuKutusu.querySelectorAll(".ayar-menu-oge")) b.classList.toggle("etkin", b.dataset.ad === ad);
  kok.dataset.sayfa = "kategori";
  const adres = "#ayarlar/" + encodeURIComponent(ad);
  // Telefonda menüden girilince geri hareketi menüye dönsün (hashchange görünümü yeniden çizer).
  if (gecmis && telefonda() && location.hash !== adres) history.pushState(null, "", adres);
  else history.replaceState(null, "", adres);
  try {
    let icerik;
    if (OZEL[ad]) {
      icerik = [blok(null, await OZEL[ad]())];
    } else {
      const sekme = veri.sekmeler.find((s) => s.ad === ad) || { ad, ayarlar: [] };
      const satirlar = sekme.ayarlar.filter((a) => !GIZLI_ONEK.some((o) => a.anahtar.startsWith(o)));
      icerik = [];
      // İlk açılışta seçici boş çizilip sonra dolmasın: liste yoldaysa kısa süre beklenir.
      if (!modelListesi && satirlar.some((a) => a.model_secici)) {
        await Promise.race([ilkModeller, new Promise((r) => setTimeout(r, 1000))]);
      }
      if (UST[ad]) {
        const [baslik, fn] = UST[ad];
        const parca = await fn();  // dizi: kendi başlığıyla gelir; tek düğüm: başlığı burada
        if (parca) icerik.push(Array.isArray(parca) ? blok(null, ...parca) : blok(baslik, parca));
      }
      if (satirlar.length) {
        const degisen = satirlar.filter((a) => a.degisti && !a.kilitli);
        icerik.push(blok(null,
          el("div", { sinif: "satir arali ayar-blok-ust" }, UST[ad] ? el("h3", {}, cev("Ayarlar")) : el("span"),
            degisen.length > 1 ? el("button", { sinif: "dugme hayalet kucuk", type: "button", onclick: () => onayla(cev`${sunucudan(ad)} içindeki ${degisen.length} değişiklik varsayılana dönsün mü?`)
              && dene(async () => { for (const a of degisen) await sil(`/api/ayarlar/${a.anahtar}`); modelleriTazele(); await yenile(); }, cev("Varsayılana döndü")) },
            cev`↺ ${degisen.length} değişikliği geri al`) : null),
          el("div", { sinif: "ayar-satirlari" }, satirlar.map((a) => ayarSatiri(a)))));
      }
      if (!icerik.length) icerik.push(blok(null, el("p", { sinif: "soluk" }, cev("Bu bölümde ayar yok."))));
    }
    if (etkinKategori !== ad) return;  // bu arada başka kategoriye geçildi
    sayfa.replaceChildren(sayfaUst(ad), ...icerik);
    basaAl(ad);
  } catch (e) {
    bildir(e.message, true);
  }
}

// Sayfa bilgisayarda kendi içinde kayar: başka bir şey gösterilince başa döner, aynı kategori yenilenince
// (ör. ayar kaydedilince) yerinde kalır.
function basaAl(ne) {
  if (sayfa.dataset.gosterilen !== ne) sayfa.scrollTop = 0;
  sayfa.dataset.gosterilen = ne;
}

// Geriye uyum: bölüm fonksiyonları kendi sekmesini yenilemek için bunu çağırır.
const sekmeAc = (ad) => kategoriAc(ad);

function menuyeDon() {
  etkinKategori = null;
  kok.dataset.sayfa = "menu";
  history.replaceState(null, "", "#ayarlar");
  for (const b of menuKutusu.querySelectorAll(".ayar-menu-oge")) b.classList.remove("etkin");
}

// Arama: tüm kategorilerde açıklama ya da anahtar eşleşen ayarlar.
function ara(metin) {
  const q = kucuk(metin.trim());
  if (q.length < 2) {
    if (etkinKategori) return kategoriAc(etkinKategori);
    if (telefonda()) return menuyeDon();
    return kategoriAc(kategoriAdlari()[0]);
  }
  kok.dataset.sayfa = "kategori";
  const bulunan = [];
  for (const s of veri.sekmeler) {
    for (const a of s.ayarlar) {
      if (GIZLI_ONEK.some((o) => a.anahtar.startsWith(o))) continue;
      if (kucuk([a.aciklama, aciklama(a), a.anahtar, s.ad, sunucudan(s.ad)].join(" ")).includes(q)) bulunan.push([a, s.ad]);
    }
  }
  const kategoriler = kategoriAdlari().filter((ad) => kucuk([ad, sunucudan(ad), bilgi(ad).ipucu].join(" ")).includes(q));
  sayfa.replaceChildren(
    el("div", { sinif: "ayar-sayfa-ust" },
      el("button", { sinif: "dugme hayalet kucuk geri-dugmesi", type: "button", onclick: () => { aramaKutusu.value = ""; ara(""); },
        html: ikon('<path d="m15 6-6 6 6 6"/>', 18) + `<span>${cev("Ayarlar")}</span>` }),
      el("div", { sinif: "ayar-sayfa-baslik" }, el("div", {}, el("h2", {}, `"${metin.trim()}"`),
        el("p", { sinif: "soluk" }, cev`${bulunan.length} ayar${kategoriler.length ? cev`, ${kategoriler.length} bölüm` : ""}`)))),
    kategoriler.length ? blok(cev("Bölümler"), el("div", { sinif: "satir" }, kategoriler.map((ad) =>
      el("button", { sinif: "dugme kucuk", type: "button", onclick: () => kategoriAc(ad, { gecmis: true }) }, sunucudan(ad))))) : null,
    bulunan.length
      ? blok(null, el("div", { sinif: "ayar-satirlari" }, bulunan.slice(0, 60).map(([a, kat]) => ayarSatiri(a, kat))))
      : blok(null, el("p", { sinif: "soluk" }, cev("Eşleşen ayar yok."))));
  basaAl("ara:" + q);
}

async function yenile() {
  veri = await al("/api/ayarlar");
  const q = aramaKutusu?.value || "";
  if (q.trim().length >= 2) return ara(q);
  await kategoriAc(etkinKategori || kategoriAdlari()[0]);
}

export default {
  baslik: cev("Ayarlar"),
  async ac(k) {
    kok = k;
    kok.classList.add("ayarlar-kok");
    ilkModeller = modelleriTazele();
    veri = await al("/api/ayarlar");
    etkinKategori = null;
    menuKutusu = el("nav", { sinif: "ayar-menu", "aria-label": cev("Ayar bölümleri") });
    sayfa = el("section", { sinif: "ayar-sayfa" });
    aramaKutusu = el("input", { type: "search", sinif: "ayar-arama", placeholder: cev("Ayarlarda ara"), "aria-label": cev("Ayarlarda ara"),
      oninput: (e) => ara(e.target.value) });
    kok.append(
      el("div", { sinif: "ayar-ust" }, el("h2", {}, cev("Ayarlar")),
        el("label", { sinif: "arama-alani" }, el("span", { html: ikon('<circle cx="11" cy="11" r="6.5"/><path d="m20 20-4.2-4.2"/>', 18) }), aramaKutusu)),
      el("div", { sinif: "ayar-duzen" }, menuKutusu, sayfa));
    menuCiz();
    const adlar = kategoriAdlari();
    const istenen = decodeURIComponent(location.hash.split("/")[1] || ""); // ör. #ayarlar/Bildirimler
    if (adlar.includes(istenen)) await kategoriAc(istenen);
    else if (telefonda()) menuyeDon();
    else await kategoriAc(adlar[0]);
  },
  kapat() { kok = null; },
};
