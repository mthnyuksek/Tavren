// Arayüzün dili. Kaynak metin Türkçedir ve kendi anahtarıdır: cev("Kaydet") Türkçede "Kaydet", öbür
// dillerde kataloğundaki (diller/en.js, de.js ...) karşılığıdır. Çevirisi olmayan metin Türkçe görünür; bunu bir test
// yakalar (tests/test_dil.py). Yalnızca kullanılan dilin katalogları yüklenir.
//
// Dil sayfa açılırken bir kez belirlenir (modüllerin sabitleri de cev() kullanabilsin); değişiklik cihazda saklanır,
// sayfa yeniden açılır. Modele giden metinler ve asistanın konuştuğu dil buna bağlı DEĞİLDİR.

const ANAHTAR = "asistan-dil";
const BILDIRIM_ONBELLEGI = "asistan-bildirim-dili";  // sw.js ile aynı ad
export const DILLER = { tr: "Türkçe", en: "English", de: "Deutsch", pt: "Português (Brasil)", zh: "简体中文" };
const BILGI = {
  tr: { yerel: "tr-TR", etiket: "tr" }, en: { yerel: "en-GB", etiket: "en" }, de: { yerel: "de-DE", etiket: "de" },
  pt: { yerel: "pt-BR", etiket: "pt-BR" }, zh: { yerel: "zh-CN", etiket: "zh-CN" },
};

const bilinen = (kod) => {
  const kisa = String(kod ?? "").toLowerCase().split(/[-_]/)[0];
  return Object.hasOwn(DILLER, kisa) ? kisa : null;
};

/** Bu cihazda seçilen dil: DILLER'den bir kod ya da "" (cihazın dili). */
export function secilenDil() {
  try { return bilinen(localStorage.getItem(ANAHTAR)) ?? ""; } catch { return ""; }
}

/** Seçimi saklar; geçerli olması için sayfa yeniden açılmalı. */
export function dilSec(kod) {
  try {
    if (bilinen(kod)) localStorage.setItem(ANAHTAR, bilinen(kod));
    else localStorage.removeItem(ANAHTAR);
  } catch { /* depolama kapalı: cihazın dili kalır */ }
}

const cihazDili = () => (globalThis.document ? navigator.languages?.[0] ?? navigator.language : "") || "";

/** Seçilen dil; seçilmemişse cihazınki, o da beşinden biri değilse İngilizce. */
export const dil = secilenDil() || (cihazDili() ? bilinen(cihazDili()) ?? "en" : "tr");

/** Tarih, sayı ve küçük harf için. */
export const YEREL = dil !== "tr" && bilinen(cihazDili()) === dil ? cihazDili() : BILGI[dil].yerel;

if (globalThis.document?.documentElement) document.documentElement.lang = BILGI[dil].etiket;

async function yukle() {
  if (dil === "tr") return [{}, {}];
  try {
    const gelen = await Promise.all([import(`./diller/${dil}.js`), import(`./diller/sunucu_${dil}.js`)]);
    return gelen.map((d) => d.default);
  } catch (e) {  // dosya gelmediyse sayfa yine açılır, Türkçe
    console.error("Çeviriler yüklenemedi", e);
    return [{}, {}];
  }
}

const [METINLER, SUNUCU] = await yukle();

/** Yazılanı karşılaştırmak için küçük harf. */
export const kucuk = (metin) => String(metin).toLocaleLowerCase(YEREL);

const doldur = (metin, degerler) =>
  metin.replace(/\{(\d+)\}/g, (hepsi, no) => (no < degerler.length ? String(degerler[no]) : hepsi));

/** Metnin seçilen dildeki hâli: cev("Kaydet") ya da cev`Olgu ${id}` (anahtarı "Olgu {0}").
    İki ayrı çeviri isteyen sözcük anlamını çizgiden sonra taşır: "Aç|calistir"; çizgi hiç görünmez.
    {bir, cok} yazılmış çeviri ilk değere göre seçilir. */
export function cev(kaynak, ...degerler) {
  const anahtar = typeof kaynak === "string" ? kaynak : kaynak.reduce((m, parca, i) => `${m}{${i - 1}}${parca}`);
  let metin = anahtar.replace(/\|[a-z_]+$/, "");
  if (Object.hasOwn(METINLER, anahtar)) {
    const bulunan = METINLER[anahtar];
    metin = typeof bulunan === "string" ? bulunan : Number(degerler[0]) === 1 ? bulunan.bir : bulunan.cok;
  }
  return doldur(metin, degerler);
}

let kaliplar = null;

function sunucuKaliplari() {
  kaliplar ??= Object.entries(SUNUCU)
    .filter(([k]) => /\{\d+\}/.test(k))
    .map(([k, ceviri]) => {
      const yerler = [];
      const kaynak = k.split(/(\{\d+\})/).map((parca) => {
        if (!/^\{\d+\}$/.test(parca)) return parca.replace(/[\\^$.*+?()[\]{}|]/g, "\\$&");
        yerler.push(parca);
        return "([^]*?)";
      });
      return { bicim: new RegExp(`^${kaynak.join("")}$`), yerler, ceviri, sabit: k.replace(/\{\d+\}/g, "").length };
    })
    .sort((a, b) => b.sabit - a.sabit);  // kendi sözü en çok olan önce: öbürleri de uyabilir
  return kaliplar;
}

/** Sunucunun kullanıcı için yazdığı metin (ayar açıklaması, hata, mod adı) seçilen dilde. Yalnızca böyle alanlar
    için: kişinin ya da modelin yazdığı buraya verilmez. Bilinmeyen metin olduğu gibi görünür. */
export function sunucudan(metin) {
  if (dil === "tr" || typeof metin !== "string" || !metin) return metin;
  if (Object.hasOwn(SUNUCU, metin)) return SUNUCU[metin];
  // araç hatası, uyarı ve toplu onay "(2/5) ": öneki ayrı, kendi metni ayrı çevrilir
  const on = /^(Hata: |⚠️ |🧩 |\(\d+\/\d+\) )([^]+)$/.exec(metin);
  if (on) return (on[1] === "Hata: " ? cev("Hata: ") : on[1]) + sunucudan(on[2]);
  for (const { bicim, yerler, ceviri } of sunucuKaliplari()) {
    const bulunan = bicim.exec(metin);
    if (!bulunan) continue;
    return ceviri.replace(/\{\d+\}/g, (y) => {
      const deger = yerler.includes(y) ? bulunan[yerler.indexOf(y) + 1] : y;
      return deger.includes(" ") ? sunucudan(deger) : deger;  // hata içinde hata: "Hafıza modeli çalışmadı: {0}"
    });
  }
  return metin;
}

/** Kapalı sayfada gelen telefon bildirimini sw.js çevirir; o bu modülü yükleyemez, sözlüğü önbellekten okur. */
export async function bildirimSozluguSakla() {
  if (dil === "tr") { await caches.delete(BILDIRIM_ONBELLEGI); return; }
  const kaliplar = sunucuKaliplari().map((k) => [k.bicim.source, k.yerler, k.ceviri]);
  await (await caches.open(BILDIRIM_ONBELLEGI)).put("/_dil", Response.json({ metinler: SUNUCU, kaliplar }));
}

/** HTML dosyasında yazılı metinler: data-cev="metin title" yazan öğenin yazısı ve title'ı çevrilir. */
export function sayfayiCevir() {
  if (dil === "tr") return;
  for (const e of document.querySelectorAll("[data-cev]")) {
    for (const a of e.dataset.cev.split(" ")) {
      if (a === "metin") e.textContent = cev(e.textContent);
      else e.setAttribute(a, cev(e.getAttribute(a)));
    }
  }
}
