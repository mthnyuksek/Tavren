// Sohbet: tek sonsuz konuşma. Geçmiş sayfa sayfa yüklenir; yeni mesajlar ve akan cevap canlı akıştan gelir
// (aynı anda açık diğer cihazlar ve terminalden yazılanlar da buraya düşer).

import { al, gonder, yaz, olaylar, ApiHatasi, acilisVerisi } from "../api.js";
import { el, markdown, saat, gun, bildir, pencereAc } from "../araclar.js";
import { asistanAdi, adEk } from "../asistan.js";
import { Arama, aramaDestekleniyor } from "../arama.js";
import { mikrofonAc, MikrofonHatasi } from "../mikrofon.js";
import { aramaPenceresi } from "../mesaj_arama.js";
import { cev, sunucudan } from "../dil.js";

const SAYFA = 50;
// Aramadan mesaja gitme: yüklü olmayan ve son bu kadar mesajdan eski olan, sohbet yerine çevresiyle pencerede gösterilir.
const ATLAMA_SINIRI = 1000;
const ATLAMA_PARTISI = 500;   // /api/mesajlar tek istekte en fazla bu kadar verir
const VURGU_MS = 4000;
const KANAL_ADI = { cli: cev("terminal"), panel: cev("panel"), telegram: "telegram", ses: cev("ses"), zamanlayici: cev("zamanlayıcı"), uyandirma: cev("uyandırma"), arama: cev("📞 arama") };
const ARAC_NOTU = {
  hafizada_ara: cev("hafızaya bakıyor"), bolumu_oku: cev("eski bir konuşmayı okuyor"), konusmalari_listele: cev("konuşmalara bakıyor"),
  etiketleri_listele: cev("etiketlere bakıyor"), WebSearch: cev("internette arıyor"), WebFetch: cev("bir sayfayı okuyor"),
  dosya_listele: cev("klasöre bakıyor"), dosya_oku: cev("dosya okuyor"), dosyada_ara: cev("dosyalarda arıyor"), dosya_yaz: cev("dosya yazıyor"),
  komut_calistir: cev("komut çalıştırmak istiyor"), eksik_bildir: cev("eksik not ediyor"), sesli_gonder: cev("sesli mesaj hazırlıyor"),
  gorev_kur: cev("hatırlatma kuruyor"), gorevleri_listele: cev("görevlere bakıyor"), gorev_iptal: cev("görevi iptal ediyor"),
  skill_oku: cev("skill okuyor"), mod_oku: cev("mod okuyor"),
};
const AZAMI_KAYIT_SN = 120;
const SVG = (yol) => `<svg viewBox="0 0 24 24" width="20" height="20" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${yol}</svg>`;
const IKON = {
  gonder: SVG('<path d="M12 19V5M5.5 11.5 12 5l6.5 6.5"/>'),
  bekle: SVG('<circle cx="6" cy="12" r="1.3" fill="currentColor"/><circle cx="12" cy="12" r="1.3" fill="currentColor"/><circle cx="18" cy="12" r="1.3" fill="currentColor"/>'),
  mikrofon: SVG('<rect x="9" y="3" width="6" height="11" rx="3"/><path d="M5.5 11a6.5 6.5 0 0 0 13 0M12 17.5V21"/>'),
  dur: SVG('<rect x="7" y="7" width="10" height="10" rx="2" fill="currentColor"/>'),
  telefon: SVG('<path d="M5 4h4l2 5-2.5 1.5a11 11 0 0 0 5 5L15 13l5 2v4a2 2 0 0 1-2 2A16 16 0 0 1 3 6a2 2 0 0 1 2-2"/>'),
  ek: SVG('<path d="m21 11.5-8.6 8.6a5.5 5.5 0 0 1-7.8-7.8l8.6-8.6a3.7 3.7 0 0 1 5.2 5.2l-8.6 8.6a1.8 1.8 0 0 1-2.6-2.6l7.9-7.9"/>'),
};
const boyutMetni = (b) => b >= 1048576 ? (b / 1048576).toFixed(1) + " MB" : b >= 1024 ? Math.round(b / 1024) + " KB" : b + cev(" bayt");
const indirmeAdresi = (yol) => `/api/dosyalar/indir?kok=alan&yol=${encodeURIComponent(yol.replace(/^Alan\//, ""))}`;
// v0.15.2: görseller sohbette resim olarak görünür (modele yine yalnızca yol gider; asistan gorsel_oku ile bakar).
const gorselMi = (ad) => /\.(png|jpe?g|gif|webp)$/i.test(ad || "");
const GORSEL_AZAMI_KENAR = 2560;       // bundan büyük fotoğraf yüklenmeden küçültülür
const GORSEL_KUCULTME_BAYT = 4 * 1024 * 1024;

function ekGorunumu(d) {
  if (!gorselMi(d.ad)) {
    return el("a", { sinif: "ek-cipi", href: indirmeAdresi(d.yol), target: "_blank", rel: "noopener", title: d.yol },
      "📄 " + d.ad + " · " + boyutMetni(d.boyut || 0));
  }
  const adres = indirmeAdresi(d.yol) + "&goster=1";
  return el("a", { sinif: "ek-gorsel", href: adres, target: "_blank", rel: "noopener", title: `${d.ad} · ${boyutMetni(d.boyut || 0)}` },
    el("img", { src: adres, alt: d.ad, loading: "lazy" }));
}

// Büyük fotoğrafı tarayıcıda küçült (JPEG); küçükse ya da küçültülemezse dosyanın kendisi döner.
async function gorselHazirla(f) {
  if (!/^image\/(jpeg|png|webp)$/.test(f.type)) return f;
  try {
    const bmp = await createImageBitmap(f);
    const kenar = Math.max(bmp.width, bmp.height);
    if (kenar <= GORSEL_AZAMI_KENAR && f.size <= GORSEL_KUCULTME_BAYT) { bmp.close?.(); return f; }
    const oran = Math.min(1, GORSEL_AZAMI_KENAR / kenar);
    const c = document.createElement("canvas");
    c.width = Math.round(bmp.width * oran); c.height = Math.round(bmp.height * oran);
    c.getContext("2d").drawImage(bmp, 0, 0, c.width, c.height);
    bmp.close?.();
    const blob = await new Promise((coz) => c.toBlob(coz, "image/jpeg", 0.88));
    if (!blob || blob.size >= f.size) return f;
    return new File([blob], f.name.replace(/\.[^.]+$/, "") + ".jpg", { type: "image/jpeg" });
  } catch { return f; }
}

let durum = null; // açıkken görünüm durumu

function oynatici(url) {
  const a = el("audio", { controls: "", preload: "none", src: url });
  if (durum?.otomatikCal === url) { // bu cihazdan istenen sesli cevap: kendiliğinden çal (tarayıcı izin verirse)
    durum.otomatikCal = null;
    a.preload = "auto";
    a.play().catch(() => {});
  }
  return a;
}

function balon(m) {
  // Görev/uyandırma talimatı (prompt) sohbette gösterilmez: yalnızca kısa etiket + ⋯ → "Promptu göster" (v0.24.1).
  if (m.kanal === "zamanlayici" && m.rol === "kullanici") { // asistanın kendine bıraktığı görevin zamanı geldi
    return gorevNotu(m, cev`⏱ ${saat(m.zaman)} · zamanlanmış görev`);
  }
  if (m.kanal === "uyandirma" && m.rol === "kullanici") { // v0.19: bir mod ya da script asistanı uyandırdı
    return gorevNotu(m, cev`🔔 ${saat(m.zaman)} · uyandırma (${m.ek?.kaynak || "?"})`);
  }
  if (m.kanal === "zamanlayici" && m.ek?.tur === "hatirlatma") {
    return el("div", { sinif: "balon o hatirlatma", "data-id": m.id },
      el("div", { html: markdown(m.icerik) }), el("div", { sinif: "ust-bilgi" }, cev`⏰ hatırlatma · ${saat(m.zaman)}`));
  }
  if (m.ek?.tur === "arama_izi") { // v0.15: aramanın sohbetteki izi
    return el("div", { sinif: "balon o arama-izi", "data-id": m.id },
      el("div", { html: markdown(m.icerik) }), el("div", { sinif: "ust-bilgi" }, cev`${saat(m.zaman)} · arama bitti`));
  }
  const ben = m.rol === "kullanici";
  const kanal = m.kanal && m.kanal !== "panel" ? ` · ${KANAL_ADI[m.kanal] || m.kanal}` : "";
  const sesli = m.ek?.sesli ? " · 🎤" : "";
  const ekler = (m.ek?.dosyalar || []).map(ekGorunumu);
  return el("div", { sinif: "balon " + (ben ? "ben" : "o") + (m.kanal === "arama" ? " aramada" : ""), "data-id": m.id },
    m.icerik ? el("div", { html: markdown(m.icerik) }) : null,
    ekler.length ? el("div", { sinif: "ek-listesi" }, ...ekler) : null,
    ...(m.sesler || []).map(oynatici),
    el("div", { sinif: "ust-bilgi" }, (m.favori ? "★ " : "") + saat(m.zaman) + kanal + sesli),
    el("button", { sinif: "mesaj-menu-dugmesi", type: "button", title: cev("Mesaj seçenekleri"), "aria-label": cev("Mesaj seçenekleri"),
      onclick: (e) => { e.stopPropagation(); menuAc(m, e.currentTarget); } }, "⋯"));
}

function gorevNotu(m, etiket) {
  return el("div", { sinif: "sistem-notu gorev-notu", "data-id": m.id },
    el("span", {}, etiket),
    el("button", { sinif: "mesaj-menu-dugmesi", type: "button", title: cev("Mesaj seçenekleri"), "aria-label": cev("Mesaj seçenekleri"),
      onclick: (e) => { e.stopPropagation(); menuAc(m, e.currentTarget, true); } }, "⋯"));
}

// Prompt metni düz yazı olarak (textContent, HTML yorumlanmaz) ortak pencerede; ✕ ve Esc kapatır (app.js).
function promptGoster(m) {
  const tur = m.kanal === "uyandirma" ? cev`Uyandırma promptu (${m.ek?.kaynak || "?"})` : cev("Zamanlanmış görev promptu");
  pencereAc(`${tur} · ${gun(m.zaman)} ${saat(m.zaman)}`, el("pre", { sinif: "prompt-metni" }, m.icerik || cev("(boş)")));
}

// --- mesaj menüsü (v0.13.2): favori + kopyala; görev/uyandırma notunda (v0.24.1): promptu göster + kopyala
function menuKapat() {
  document.querySelector(".mesaj-menu")?.remove();
}

function menuAc(m, dugme, gorev = false) {
  const acikti = dugme.parentElement.querySelector(".mesaj-menu");
  menuKapat();
  if (acikti) return;
  const kopyalaDugmesi = el("button", { type: "button", role: "menuitem", onclick: () => { menuKapat(); kopyala(m.icerik); } },
    gorev ? cev("⧉ Promptu kopyala") : cev("⧉ Kopyala"));
  const menu = gorev
    ? el("div", { sinif: "mesaj-menu", role: "menu" },
      el("button", { type: "button", role: "menuitem", onclick: () => { menuKapat(); promptGoster(m); } }, cev("📄 Promptu göster")),
      kopyalaDugmesi)
    : el("div", { sinif: "mesaj-menu", role: "menu" },
      el("button", { type: "button", role: "menuitem", onclick: () => { menuKapat(); favoriDegistir(m); } },
        m.favori ? cev("☆ Favorilerden çıkar") : cev("★ Favorilere ekle")),
      kopyalaDugmesi);
  dugme.parentElement.append(menu);
}

async function favoriDegistir(m) {
  const yeni = !m.favori;
  try {
    await yaz(`/api/mesajlar/${m.id}/favori`, { favori: yeni });
    favoriIsle(m.id, yeni);
    bildir(yeni ? cev("Favorilere eklendi") : cev("Favorilerden çıkarıldı"));
  } catch (e) {
    bildir(e.message, true);
  }
}

function favoriIsle(id, favori) {
  const m = durum?.liste.find((x) => x.id === id);
  if (!m || m.favori === favori) return;
  m.favori = favori;
  const eski = durum.kutu.querySelector(`.balon[data-id="${id}"]`);
  if (eski) eski.replaceWith(balon(m));
  vurguyuUygula();
}

// --- mesaj araması (mesaj_arama.js): sonuca dokununca o mesaja git, gerekirse eski mesajları yükle.
function vurguyuUygula() {
  if (!durum?.vurgu) return null;
  const hedef = durum.kutu.querySelector(`[data-id="${durum.vurgu}"]`);
  hedef?.classList.add("vurgulu");
  return hedef;
}

// Döner: {gidildi: true} ya da {gidildi: false, cevre: [mesajlar]} (sohbette gidilemiyor).
async function mesajaGit(id) {
  const d = durum;
  if (!d?.hazir) throw new Error(cev("Sohbet yükleniyor, birazdan tekrar dene."));
  const yuklu = () => d.liste.some((m) => m.id === id);
  if (!yuklu()) {
    const c = await al(`/api/mesajlar/${id}/cevre`);
    if (durum !== d || c.uzaklik > ATLAMA_SINIRI) return { gidildi: false, cevre: c.mesajlar };
    while (d.yukleniyor) await new Promise((coz) => setTimeout(coz, 50)); // yukarı kaydırma yüklemesiyle çakışmasın
    d.yukleniyor = true;
    try {
      while (durum === d && !yuklu() && d.dahaVar && d.liste.length && d.liste[0].id > id) {
        const v = await al(`/api/mesajlar?once=${d.liste[0].id}&adet=${ATLAMA_PARTISI}`);
        if (!v.mesajlar.length) break;
        d.liste = [...v.mesajlar, ...d.liste];
        d.dahaVar = v.daha_var;
      }
    } finally {
      d.yukleniyor = false;
      if (durum === d) ciz(); // yarıda hata olsa da yüklenenler ekranda ve listede aynı olsun
    }
    if (durum !== d || !yuklu()) return { gidildi: false, cevre: c.mesajlar };
  }
  d.kutu.querySelector(".vurgulu")?.classList.remove("vurgulu");
  d.vurgu = id;
  const hedef = vurguyuUygula();
  // Ekrandan uzun mesaj ortalanırsa başı görünmez.
  hedef?.scrollIntoView({ block: hedef.offsetHeight > d.kutu.clientHeight ? "start" : "center" });
  clearTimeout(d.vurguZamani);
  d.vurguZamani = setTimeout(() => {
    d.vurgu = null;
    d.kutu.querySelector(".vurgulu")?.classList.remove("vurgulu");
  }, VURGU_MS);
  return { gidildi: true };
}

async function kopyala(metin) {
  try {
    if (navigator.clipboard && window.isSecureContext) {
      await navigator.clipboard.writeText(metin);
    } else { // http üzerinden (ör. aynı Wi-Fi) Clipboard API yok: eski yol
      const t = el("textarea", { style: "position:fixed;opacity:0" });
      t.value = metin;
      document.body.append(t);
      t.select();
      document.execCommand("copy");
      t.remove();
    }
    bildir(cev("Kopyalandı"));
  } catch (e) {
    bildir(cev("Kopyalanamadı: ") + (e.message || e), true);
  }
}

async function favorileriGoster() {
  const v = await al("/api/favoriler").catch((e) => { bildir(e.message, true); return null; });
  if (!v) return;
  const icerik = v.mesajlar.length
    ? el("ul", { sinif: "liste" }, v.mesajlar.map((m) => el("li", {},
      el("div", { sinif: "soluk kucuk-yazi" }, `${m.rol === "kullanici" ? cev("Sen") : asistanAdi()} · ${gun(m.zaman)} ${saat(m.zaman)}`),
      el("div", { html: markdown(m.icerik || (m.ek?.dosyalar || []).map((d) => "📄 " + d.ad).join(", ")) }),
      el("div", { sinif: "satir" },
        el("button", { sinif: "dugme kucuk", type: "button", onclick: () => kopyala(m.icerik) }, cev("Kopyala")),
        el("button", { sinif: "dugme hayalet kucuk", type: "button", onclick: async (e) => {
          const li = e.currentTarget.closest("li");
          try {
            await yaz(`/api/mesajlar/${m.id}/favori`, { favori: false });
            favoriIsle(m.id, false);
            li.remove();
          } catch (h) { bildir(h.message, true); }
        } }, cev("Çıkar"))))))
    : el("p", { sinif: "soluk" }, cev("Henüz favori yok. Bir mesajın yanındaki ⋯ menüsünden ekleyebilirsin."));
  pencereAc(cev("★ Favoriler"), icerik);
}

// --- sohbete dosya ekleme (v0.13.2): dosya Alan/Sohbet_Ekleri/'ne iner, mesajla yalnızca yolu gider.
function ekleriCiz() {
  const { bekleyenEkler, ekKutusu } = durum;
  ekKutusu.hidden = !bekleyenEkler.length;
  ekKutusu.replaceChildren(...bekleyenEkler.map((d, i) => el("span", { sinif: "ek-cipi" + (d.yukleniyor ? " yukleniyor" : "") },
    d.onizleme ? el("img", { sinif: "ek-onizleme", src: d.onizleme, alt: "" }) : null,
    (d.yukleniyor ? "⏳ " : d.onizleme ? "" : "📄 ") + d.ad + (d.boyut ? " · " + boyutMetni(d.boyut) : ""),
    d.yukleniyor ? null : el("button", { type: "button", title: cev("Kaldır"), "aria-label": cev("Eki kaldır"),
      onclick: () => { durum.bekleyenEkler.splice(i, 1); ekleriCiz(); } }, "×"))));
}

async function dosyaEkle(liste) {
  for (const f of [...liste]) {
    if (!durum) return;
    const kayit = { ad: f.name, yukleniyor: true, onizleme: gorselMi(f.name) ? URL.createObjectURL(f) : null };
    durum.bekleyenEkler.push(kayit);
    ekleriCiz();
    try {
      const gonderilen = gorselMi(f.name) ? await gorselHazirla(f) : f;
      const c = await fetch(`/api/sohbet/ek?ad=${encodeURIComponent(gonderilen.name)}`,
        { method: "POST", credentials: "same-origin", headers: { "Content-Type": "application/octet-stream" }, body: gonderilen });
      const v = await c.json().catch(() => ({}));
      if (!c.ok) throw new ApiHatasi(sunucudan(v.hata) || (c.status === 413 ? cev("Dosya çok büyük.") : c.statusText), c.status, v.kod);
      Object.assign(kayit, { ad: v.ad, yol: v.yol, boyut: v.boyut, yukleniyor: false });
    } catch (e) {
      if (!durum) return;
      durum.bekleyenEkler = durum.bekleyenEkler.filter((x) => x !== kayit);
      bildir(`${f.name}: ${e.message || e}`, true);
    }
    if (durum) ekleriCiz();
  }
}

function ciz() {
  const { kutu, liste } = durum;
  const parcalar = [];
  if (durum.dahaVar) parcalar.push(el("div", { sinif: "sistem-notu" }, cev("yukarı kaydır: daha eski mesajlar")));
  if (!liste.length && !durum.akan && !bekleyenGonderiler.length) {
    parcalar.push(el("div", { sinif: "bos-sohbet" }, el("span", { sinif: "marka-isareti" }),
      el("h3", {}, cev("Merhaba")),
      el("p", { sinif: "soluk" }, cev("Ne istersen yaz. Hatırlatma kurabilirim, internette bakabilirim, notlarına göz atabilirim."))));
  }
  let onceki = null;
  for (const m of liste) {
    const g = gun(m.zaman);
    if (g !== onceki) parcalar.push(el("div", { sinif: "gun-ayraci" }, g));
    onceki = g;
    parcalar.push(balon(m));
  }
  kutu.replaceChildren(...parcalar, ...bekleyenGonderiler.map((g) => g.el));
  if (durum.akan) kutu.append(durum.akan);
  vurguyuUygula();
}

function sonaEkle(m) {
  if (!durum?.hazir || durum.liste.some((x) => x.id === m.id)) return; // ilk yükleme bitince yetis() toplar
  const onaylanan = iyimserOnayla(m);
  if (durum.liste.length && m.id < durum.enYeni) {
    onaylanan?.el.remove();
    // Ekrandakilerden eski bir mesaj: en alta değil, yerine koy (ekrandaki aralığın dışındaysa sayfalama getirir).
    if (m.id < durum.liste[0].id) return;
    durum.liste.push(m);
    durum.liste.sort((a, b) => a.id - b.id);
    ciz();
    return;
  }
  const enAlttaydi = altta();
  durum.kutu.querySelector(".bos-sohbet")?.remove();
  const son = durum.liste[durum.liste.length - 1];
  durum.liste.push(m);
  durum.enYeni = Math.max(durum.enYeni, m.id);
  // Henüz onaylanmamış gönderiler ve akan cevap en altta kalır; onaylanan mesaj iyimser balonun yerine geçer.
  const hedef = [onaylanan?.el, bekleyenGonderiler[0]?.el, durum.akan].find((x) => x?.isConnected) || null;
  if (!son || gun(son.zaman) !== gun(m.zaman)) durum.kutu.insertBefore(el("div", { sinif: "gun-ayraci" }, gun(m.zaman)), hedef);
  durum.kutu.insertBefore(balon(m), hedef);
  onaylanan?.el.remove();
  if (enAlttaydi || m.rol === "kullanici") asagiKaydir();
}

const altta = () => {
  const k = durum.kutu;
  return k.scrollHeight - k.scrollTop - k.clientHeight < 80;
};
const asagiKaydir = () => requestAnimationFrame(() => { if (durum) durum.kutu.scrollTop = durum.kutu.scrollHeight; });

function akanBalon() {
  if (!durum.akan) {
    durum.akanMetin = "";
    durum.akanIcerik = el("div");
    durum.akan = el("div", { sinif: "balon o akiyor" }, durum.akanIcerik);
    durum.kutu.append(durum.akan);
  }
  return durum.akan;
}

function akaniBitir() {
  if (durum.akan) durum.akan.remove();
  durum.akan = null;
  durum.akanMetin = "";
}

function not(metin, hata = false) {
  const enAlttaydi = altta();
  const n = el("div", { sinif: "sistem-notu" + (hata ? " hata" : "") }, metin);
  durum.kutu.insertBefore(n, durum.akan && durum.akan.isConnected ? durum.akan : null);
  if (enAlttaydi) asagiKaydir();
}

async function eskileriYukle() {
  if (!durum || durum.yukleniyor || !durum.dahaVar || !durum.liste.length) return;
  durum.yukleniyor = true;
  const k = durum.kutu;
  const onceYukseklik = k.scrollHeight;
  try {
    const v = await al(`/api/mesajlar?once=${durum.liste[0].id}&adet=${SAYFA}`);
    durum.liste = [...v.mesajlar, ...durum.liste];
    durum.dahaVar = v.daha_var;
    ciz();
    k.scrollTop = k.scrollHeight - onceYukseklik;
  } finally {
    durum.yukleniyor = false;
  }
}

async function yetis() {
  // Bağlantı kopup geri geldiyse arada kaçanları al. İlk yükleme bitmeden çağrılırsa enYeni = 0 olur ve
  // arşivin EN ESKİ mesajları gelip en alta eklenirdi (telefonda görülen hata); o yüzden hazir şartı.
  if (!durum?.hazir) return;
  const v = await al(`/api/mesajlar?sonra=${durum.enYeni}&adet=500`).catch(() => null);
  for (const m of v?.mesajlar || []) sonaEkle(m);
}

function mesgulAyarla(mesgul) {
  durum.mesgul = mesgul;
  durum.gonderDugmesi.disabled = mesgul;
  durum.gonderDugmesi.innerHTML = mesgul ? IKON.bekle : IKON.gonder;
  durum.gonderDugmesi.title = mesgul ? cev`${asistanAdi()} yazıyor` : cev("Gönder");
  durum.ustDurum.textContent = mesgul ? cev("yazıyor…") : "";
  if (durum.mikrofon && !durum.kayit) durum.mikrofon.disabled = mesgul || durum.mikrofonKapali;
}

// --- sesli arama (v0.14): 📞 ile başlar; dinler, susunca gönderir, cevabı sesli okur. v0.15:
// arama ayrı oturum, konuşmalar sohbete yazılmaz; kapatınca sohbete tek bir iz (süre + alınan notlar) düşer.
const ARAMA_DURUMU = {
  basliyor: cev("bağlanıyor…"), dinliyor: cev("dinliyorum"), duyuyor: cev("duyuyorum…"), isleniyor: cev("anlamaya çalışıyorum…"),
  dusunuyor: cev("düşünüyor…"), konusuyor: cev("konuşuyor"),
};

async function aramaDurumu() {
  const s = await al("/api/arama").catch(() => null);
  if (!durum) return;
  durum.aramaAyar = s;
  const d = durum.aramaDugmesi;
  d.hidden = !s?.hazir || !aramaDestekleniyor(); // güvensiz bağlantıda da görünür ve basılabilir: basınca neden/çözüm penceresi (v0.14.1)
}

async function aramaBaslat() {
  if (durum.arama) return;
  const s = durum.aramaAyar || {};
  const cubuk = durum.aramaCubugu;
  const metin = el("span", { sinif: "arama-durum" }, ARAMA_DURUMU.basliyor);
  const isik = el("span", { sinif: "arama-isik", "aria-hidden": "true" });
  const sessiz = el("button", { sinif: "dugme hayalet kucuk", type: "button", onclick: () => {
    const a = durum?.arama; if (!a) return;
    a.sessizeAl(!a.sessiz);
    sessiz.textContent = a.sessiz ? cev("Sesi aç") : cev("Sessize al");
    cubuk.classList.toggle("sessiz", a.sessiz);
  } }, cev("Sessize al"));
  const kes = el("button", { sinif: "dugme hayalet kucuk", type: "button", hidden: "", onclick: () => durum?.arama?.kes() }, cev("Sözünü kes"));
  const kapat = el("button", { sinif: "dugme tehlike kucuk", type: "button", onclick: aramaBitir }, cev("Kapat"));
  cubuk.replaceChildren(isik, el("div", { sinif: "arama-metin" }, el("strong", {}, cev`${asistanAdi()} ile arama`), metin),
    el("div", { sinif: "arama-dugmeleri" }, sessiz, kes, kapat));
  cubuk.hidden = false;
  cubuk.dataset.durum = "basliyor";
  durum.aramaDugmesi.classList.add("aramada");
  const a = new Arama({
    sessizlikMs: s.sessizlik_ms, hassasiyet: s.hassasiyet,
    durumDegisti: (d, ek) => {
      cubuk.dataset.durum = d;
      const kisa = (t) => (t.length > 90 ? t.slice(0, 88) + "…" : t);
      metin.textContent = d === "dusunuyor" && ek ? cev`“${kisa(ek)}” · düşünüyor…`
        : d === "konusuyor" && ek ? kisa(ek) : (ARAMA_DURUMU[d] || "");
      kes.hidden = !(d === "konusuyor" || d === "dusunuyor");
    },
    seviye: (rms) => { isik.style.setProperty("--seviye", Math.min(1, rms * 12).toFixed(2)); },
    hata: (m) => bildir(m, true),
  });
  durum.arama = a;
  try {
    await a.baslat();
  } catch (e) {
    aramaBitir();
    if (!(e instanceof MikrofonHatasi)) bildir(cev("Arama başlatılamadı: ") + (e.message || e), true);
  }
}

function aramaBitir() {
  if (!durum) return;
  durum.arama?.kapat();
  durum.arama = null;
  durum.aramaCubugu.hidden = true;
  durum.aramaCubugu.replaceChildren();
  durum.aramaDugmesi.classList.remove("aramada");
}

// --- mikrofon (v0.8): bas, konuş, tekrar bas. Kayıt sunucuda yazıya çevrilir, mesaj olarak gider.
async function mikrofonDurumu() {
  const m = durum.mikrofon;
  const s = await al("/api/ses").catch(() => null);
  if (!durum || !s?.duyma?.hazir) { m.hidden = true; return; }
  m.hidden = false; // güvensiz bağlantıda da basılabilir: basınca neden/çözüm penceresi (v0.14.1)
}

async function mikrofonaBas() {
  if (durum.kayit) { durum.kayit.stop(); return; }
  if (durum.mesgul) return;
  let akis;
  try {
    akis = await mikrofonAc();
  } catch (e) {
    return; // nedeni ve çözümü mikrofonAc pencerede gösterdi
  }
  if (!window.MediaRecorder) {
    akis.getTracks().forEach((t) => t.stop());
    bildir(cev("Bu tarayıcı ses kaydını desteklemiyor."), true);
    return;
  }
  const parcalar = [];
  const kayit = new MediaRecorder(akis);
  durum.kayit = kayit;
  kayit.ondataavailable = (e) => { if (e.data.size) parcalar.push(e.data); };
  kayit.onstop = async () => {
    akis.getTracks().forEach((t) => t.stop());
    clearTimeout(durum?.kayitSiniri);
    if (!durum) return;
    durum.kayit = null;
    durum.mikrofon.classList.remove("kayitta");
    durum.mikrofon.innerHTML = IKON.mikrofon;
    const blob = new Blob(parcalar, { type: kayit.mimeType });
    if (blob.size < 1000) { mesgulAyarla(false); return; } // yanlışlıkla dokunma
    mesgulAyarla(true);
    durum.mikrofon.disabled = true;
    not(cev("sesin yazıya çevriliyor…"));
    try {
      await gonder("/api/ses/mesaj", { ses: await base64(blob), tur: kayit.mimeType });
      durum.benGonderdim = true;
    } catch (e) {
      mesgulAyarla(false);
      bildir(e.message, true);
    }
  };
  kayit.start();
  durum.mikrofon.classList.add("kayitta");
  durum.mikrofon.innerHTML = IKON.dur;
  durum.mikrofon.title = cev("Bitir ve gönder");
  durum.kayitSiniri = setTimeout(() => kayit.state === "recording" && kayit.stop(), AZAMI_KAYIT_SN * 1000);
}

function base64(blob) {
  return new Promise((coz, reddet) => {
    const r = new FileReader();
    r.onload = () => coz(String(r.result).split(",", 2)[1] || "");
    r.onerror = () => reddet(new Error(cev("Ses okunamadı.")));
    r.readAsDataURL(blob);
  });
}

// --- iyimser gönderim (v0.24.2): mesaj sunucu beklenmeden sohbette görünür, kutu boşalır. Arşivdeki gerçek mesaj
// gelince iyimser balonun yerine geçer; gönderilemezse balon kalkar, metin ve ekler kutuya geri konur.
const ekAnahtari = (ekler) => (ekler || []).map((d) => d.yol).join("\n");

function iyimserBalon(g) {
  const ekler = g.ekler.map(ekGorunumu);
  return el("div", { sinif: "balon ben gonderiliyor" },
    g.metin ? el("div", { html: markdown(g.metin) }) : null,
    ekler.length ? el("div", { sinif: "ek-listesi" }, ...ekler) : null,
    el("div", { sinif: "ust-bilgi" }, cev`${saat(g.zaman)} · gönderiliyor…`));
}

// Gelen arşiv mesajı bekleyen bir gönderinin kendisiyse onu listeden düşer ve döndürür (balonu çağıran kaldırır).
function iyimserOnayla(m) {
  if (m.rol !== "kullanici" || m.kanal !== "panel") return null;
  const i = bekleyenGonderiler.findIndex((g) => m.id > g.oncekiId && (m.icerik || "").trim() === g.metin
    && ekAnahtari(m.ek?.dosyalar) === ekAnahtari(g.ekler));
  if (i < 0) return null;
  const [g] = bekleyenGonderiler.splice(i, 1);
  g.onaylandi = true;
  return g;
}

// Kutuya bu arada yazılan ve eklenen silinmez: geri gelen metin onun üstüne, ekler önüne konur.
function geriKoy(hamMetin, ekler) {
  const birlestir = (yeni) => [hamMetin, yeni].filter((x) => x.trim()).join("\n");
  if (!durum) { // sekme kapalı: Sohbet yeniden açılınca kutuda olur
    yazilanTaslak = birlestir(yazilanTaslak);
    taslakEkler = [...ekler, ...taslakEkler];
    return;
  }
  durum.girdi.value = birlestir(durum.girdi.value);
  durum.bekleyenEkler = [...ekler, ...durum.bekleyenEkler];
  ekleriCiz();
  boyutla();
}

async function gonderMesaj() {
  const hamMetin = durum.girdi.value;
  const metin = hamMetin.trim();
  if (durum.bekleyenEkler.some((d) => d.yukleniyor)) { bildir(cev("Dosya yüklenmesi bitsin, sonra gönder.")); return; }
  const ekler = durum.bekleyenEkler;
  if ((!metin && !ekler.length) || durum.mesgul) return;
  // Geçmiş yüklenmeden "bu mesajdan öncesi" bilinmez; eski aynı metinli bir mesaj onay sanılmasın.
  if (!durum.hazir) { bildir(cev("Sohbet yükleniyor, birazdan tekrar gönder.")); return; }
  const g = { metin, ekler, zaman: new Date().toISOString(), oncekiId: durum.enYeni, onaylandi: false };
  g.el = iyimserBalon(g);
  mesgulAyarla(true);
  durum.kutu.querySelector(".bos-sohbet")?.remove();
  durum.kutu.insertBefore(g.el, durum.akan?.isConnected ? durum.akan : null);
  bekleyenGonderiler.push(g);
  durum.girdi.value = "";
  yazilanTaslak = "";
  durum.bekleyenEkler = [];
  ekleriCiz();
  boyutla();
  asagiKaydir();
  try {
    await gonder("/api/mesaj", ekler.length ? { metin, ekler: ekler.map((d) => ({ yol: d.yol })) } : { metin });
    if (durum) durum.benGonderdim = true;
    g.el.querySelector(".ust-bilgi").textContent = saat(g.zaman); // kabul edildi; arşivden dönmesi cevap başlayınca
  } catch (e) {
    // Bağlantı cevap gelmeden koptu ama mesaj akıştan geldiyse sunucuya ulaşmıştır: geri alma.
    if (e.durum === 0 && g.onaylandi) return;
    const i = bekleyenGonderiler.indexOf(g);
    if (i >= 0) bekleyenGonderiler.splice(i, 1);
    g.el.remove();
    geriKoy(hamMetin, ekler);
    if (durum) {
      mesgulAyarla(durum.sunucuMesgul); // başka bir cevap sürüyorsa düğme meşgul kalsın
      if (!durum.liste.length && !bekleyenGonderiler.length) ciz();
    }
    bildir(cev`Gönderilemedi: ${e.message} Mesajın kutuya geri kondu.`, true);
  }
}

function boyutla() {
  const g = durum.girdi;
  g.style.height = "auto";
  g.style.height = Math.min(g.scrollHeight, window.innerHeight * 0.4) + "px";
}

// Sekme değişince yarım yazılmış mesajı korur (kapat() durumu sıfırlıyor).
let yazilanTaslak = "";
let taslakEkler = []; // sekme kapalıyken gönderilemeyen mesajın ekleri
const bekleyenGonderiler = []; // gönderilmiş, arşivden henüz dönmemiş mesajlar (sekme değişse de korunur)

const dinleyiciler = {
  "akis:mesaj": (e) => {
    if (e.detail.rol === "asistan") akaniBitir();
    sonaEkle(e.detail);
  },
  "akis:parca": (e) => {
    const enAlttaydi = altta();
    akanBalon();
    durum.akanMetin += e.detail.metin;
    durum.akanIcerik.innerHTML = markdown(durum.akanMetin);
    if (enAlttaydi) asagiKaydir();
  },
  "akis:arac": (e) => not((ARAC_NOTU[e.detail.ad] || cev`araç: ${e.detail.ad}`) + (e.detail.hedef ? `: ${e.detail.hedef}` : "")),
  "akis:onay": (e) => not(cev`izin bekliyor: ${sunucudan(e.detail.ozet)}`),
  "akis:bilgi": (e) => not(sunucudan(e.detail.mesaj)),
  // Ses cevap arşivlenince balonda oynatıcı olarak görünür; burada yalnızca bu cihaz istediyse çalınacağını işaretle.
  "akis:ses": (e) => { if (durum.benGonderdim) durum.otomatikCal = e.detail.url; },
  "akis:arama_bitti": (e) => {
    const n = e.detail.notlar?.length || 0;
    if (e.detail.soz || n) not(n ? cev`📞 arama bitti · ${n} not alındı` : cev("📞 arama bitti"));
  },
  "akis:hata": (e) => { akaniBitir(); not(cev("Hata: ") + sunucudan(e.detail.mesaj), true); },
  "akis:durum": (e) => {
    durum.sunucuMesgul = e.detail.mesgul;
    mesgulAyarla(e.detail.mesgul);
    if (e.detail.mesgul && e.detail.arama) durum.ustDurum.textContent = cev("📞 aramada konuşuyor…"); // v0.15: sohbete yazılmaz
    if (!e.detail.mesgul) { akaniBitir(); durum.benGonderdim = false; }
  },
  "akis:merhaba": (e) => { durum.sunucuMesgul = e.detail.mesgul; mesgulAyarla(e.detail.mesgul); if (e.detail.son_id > durum.enYeni) yetis(); },
  "akis:favori": (e) => favoriIsle(e.detail.id, e.detail.favori),
};
const disTiklama = (e) => { if (!e.target.closest?.(".mesaj-menu")) menuKapat(); };

export default {
  baslik: cev("Sohbet"),
  tam: true,
  async ac(kok) {
    const kutu = el("div", { sinif: "mesajlar", "aria-live": "polite" });
    const girdi = el("textarea", { placeholder: cev`${adEk("yonelme")} yaz…`, rows: "1", "aria-label": cev("Mesaj") });
    const gonderDugmesi = el("button", { sinif: "dugme birincil", onclick: gonderMesaj, title: cev("Gönder"), "aria-label": cev("Gönder"),
                                         html: IKON.gonder });
    const mikrofon = el("button", { sinif: "dugme hayalet mikrofon", onclick: () => mikrofonaBas(), title: cev("Konuşarak yaz"),
                                    "aria-label": cev("Mikrofon"), hidden: "", html: IKON.mikrofon });
    const aramaDugmesi = el("button", { sinif: "dugme hayalet arama-dugmesi", type: "button", hidden: "", title: cev("Sesli arama"),
                                        "aria-label": cev("Sesli arama"), html: IKON.telefon,
                                        onclick: () => (durum.arama ? aramaBitir() : aramaBaslat()) });
    const aramaCubugu = el("div", { sinif: "arama-cubugu", hidden: "", role: "status", "aria-live": "polite" });
    const dosyaGirdisi = el("input", { type: "file", multiple: true, hidden: true,
                                       onchange: (e) => { dosyaEkle(e.target.files); e.target.value = ""; } });
    const ekDugmesi = el("button", { sinif: "dugme hayalet", type: "button", title: cev("Dosya ekle"), "aria-label": cev("Dosya ekle"),
                                     onclick: () => dosyaGirdisi.click(), html: IKON.ek });
    const ekKutusu = el("div", { sinif: "ek-listesi bekleyen", hidden: "" });
    // WhatsApp gibi başlık (v0.10.5): profil fotoğrafı + ad + "yazıyor…". Telefonda üst çubuk bu işi görür, orada gizli.
    const ustDurum = el("span", { sinif: "sohbet-ust-durum" });
    const ust = el("div", { sinif: "sohbet-ust" }, el("span", { sinif: "marka-isareti profil-foto", "aria-hidden": "true" }),
      el("div", { sinif: "sohbet-ust-metin" }, el("strong", { "data-asistan-adi": "" }, asistanAdi()), ustDurum));
    const modelUyarisi = el("details", { sinif: "model-uyarisi", hidden: "" });  // ör. ücretsiz Gemini anahtarı
    kok.append(el("div", { sinif: "sohbet" }, ust, modelUyarisi, aramaCubugu, kutu,
      el("div", { sinif: "yazma" }, ekKutusu, el("div", { sinif: "yazma-kutu" }, ekDugmesi, dosyaGirdisi, girdi, mikrofon, aramaDugmesi, gonderDugmesi),
        el("div", { sinif: "yazma-ipucu" }, el("span", {}, cev("Enter gönderir · Shift+Enter yeni satır")),
          el("div", { sinif: "yazma-baglari" },
            el("button", { sinif: "bag-dugmesi", type: "button", onclick: () => aramaPenceresi({ git: mesajaGit }) }, cev("🔍 Mesajlarda ara")),
            el("button", { sinif: "bag-dugmesi", type: "button", onclick: favorileriGoster }, cev("★ Favoriler")))))));
    durum = { kutu, girdi, gonderDugmesi, mikrofon, ustDurum, ekKutusu, aramaDugmesi, aramaCubugu, arama: null, aramaAyar: null, liste: [], enYeni: 0, dahaVar: false, akan: null, mesgul: false, sunucuMesgul: false,
              hazir: false, kayit: null, mikrofonKapali: false, benGonderdim: false, otomatikCal: null, bekleyenEkler: [] };
    document.addEventListener("click", disTiklama);
    // Sohbet alanına sürükle-bırak da dosya ekler
    kutu.addEventListener("dragover", (e) => { if (e.dataTransfer?.types?.includes("Files")) e.preventDefault(); });
    kutu.addEventListener("drop", (e) => { if (e.dataTransfer?.files?.length) { e.preventDefault(); dosyaEkle(e.dataTransfer.files); } });
    mikrofonDurumu();
    aramaDurumu();
    if (yazilanTaslak) { girdi.value = yazilanTaslak; boyutla(); }
    if (taslakEkler.length) { durum.bekleyenEkler = taslakEkler; taslakEkler = []; ekleriCiz(); }

    const dokunmatik = window.matchMedia("(pointer: coarse)").matches;
    girdi.addEventListener("keydown", (e) => {
      if (e.key === "Enter" && !e.shiftKey && !dokunmatik && !e.isComposing) { e.preventDefault(); gonderMesaj(); }
    });
    girdi.addEventListener("input", boyutla);
    // Liste dipteyken alanı küçülürse (klavye açılır, yazma kutusu uzar) son mesaj görünür kalsın.
    let dipte = true;
    kutu.addEventListener("scroll", () => {
      dipte = kutu.scrollHeight - kutu.scrollTop - kutu.clientHeight < 80;
      if (kutu.scrollTop < 60) eskileriYukle();
    });
    new ResizeObserver(() => { if (dipte) kutu.scrollTop = kutu.scrollHeight; }).observe(kutu);
    for (const [ad, fn] of Object.entries(dinleyiciler)) olaylar.addEventListener(ad, fn);

    const durumSozu = al("/api/durum").catch(() => null);  // mesajlarla paralel
    const v = acilisVerisi("mesajlar") || await al(`/api/mesajlar?adet=${SAYFA}`);
    durum.liste = v.mesajlar;
    durum.dahaVar = v.daha_var;
    durum.enYeni = v.mesajlar.reduce((a, m) => Math.max(a, m.id), 0);
    durum.hazir = true;
    v.mesajlar.forEach(iyimserOnayla); // sekme kapalıyken arşive girmiş gönderiler
    ciz();
    asagiKaydir();
    yetis(); // yükleme sürerken gelen mesajlar
    const d = await durumSozu;
    if (d?.model_uyarisi) {
      // her uyarının ilk cümlesi hep görünür, ayrıntısı dokununca açılır
      const uyarilar = d.model_uyarisi.split("\n").map((s) => { const y = s.indexOf(". ") + 1 || s.length; return [s.slice(0, y), s.slice(y).trim()]; });
      modelUyarisi.append(el("summary", {}, "⚠ " + uyarilar.map(([ilk]) => ilk).join(" ")),
        uyarilar.filter(([, kalan]) => kalan).map(([, kalan]) => el("p", {}, kalan)));
      modelUyarisi.hidden = false;
    }
    if (d && durum) { durum.sunucuMesgul = d.mesgul; mesgulAyarla(d.mesgul); }
    if (!dokunmatik) girdi.focus();
  },
  kapat() {
    for (const [ad, fn] of Object.entries(dinleyiciler)) olaylar.removeEventListener(ad, fn);
    document.removeEventListener("click", disTiklama);
    if (durum?.girdi) yazilanTaslak = durum.girdi.value;
    if (durum?.kayit?.state === "recording") durum.kayit.stop();
    durum?.arama?.kapat();
    durum = null;
  },
};
