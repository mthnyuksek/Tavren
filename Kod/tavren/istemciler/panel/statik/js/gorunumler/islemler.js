// İşlemler (v0.10.2): asistanın çalıştırmaları (dosya / komut / web / araçlar), cevapları ve arka plan hafıza işleri
// tek akışta, token bilgisiyle. Üstte dönem özeti: ne kadar harcandı, ne kadarı önbellekten, nerede tasarruf edilir.

import { al } from "../api.js";
import { el, gun, saat } from "../araclar.js";
import { asistanAdi, adEk } from "../asistan.js";
import { cev, sunucudan, YEREL } from "../dil.js";

const DURUM = {
  serbest: [cev("serbest"), ""], yerlesik: [cev("serbest"), ""], onaylandi: [cev("onaylandı"), "vurgu"],
  reddedildi: [cev("reddedildi"), "tehlike"], kapali: [cev("kapalı"), "tehlike"], hata: [cev("hata"), "tehlike"],
};
const FILTRELER = [["hepsi", cev("Hepsi")], ["calistirma", cev("Çalıştırmalar")], ["mesaj", cev("Mesajlar")], ["arka_plan", cev("Arka plan")]];
const DONEMLER = [[1, cev("Bugün")], [7, cev("7 gün")], [30, cev("30 gün")]];
const HAFIZA_ISI = { ozet: cev("bölüm özeti"), etiket: cev("etiketleme"), katlama: cev("uzun özete katlama"), masa_oyunlari: cev("masa oyunu notu") };
const KANAL = { panel: cev("panel"), telegram: "Telegram", cli: cev("terminal"), zamanlayici: cev("zamanlanmış görev"), uyandirma: cev("uyandırma"), oyun: cev("masa oyunu") };
const FILTRE_ANAHTARI = "asistan-islemler-filtre";

let kok = null;
let filtre = "hepsi";
let donem = 7;

const sayi = (n) => Number(n || 0).toLocaleString(YEREL);
const yuzde = (x) => Number(x || 0).toLocaleString(YEREL, { style: "percent", maximumFractionDigits: 0 });
const ne_zaman = (z) => `${gun(z)} ${saat(z)}`;

function tokenCipi(k) {
  return el("span", { sinif: "cip", title: cev`yeni ${sayi(k.girdi)} · önbellekten ${sayi(k.onbellek_okuma)} · önbelleğe yazılan ${sayi(k.onbellek_yazma)}` },
    cev`girdi ${sayi(k.toplam_girdi)} · önbellek ${yuzde(k.onbellek_orani)} · çıktı ${sayi(k.cikti)}`);
}

function adimTablosu(k) {
  if (!k.adimlar?.length) return null;
  return el("table", { sinif: "tablo kucuk-yazi", style: "margin-top:6px" },
    el("tr", {}, ...[cev("adım"), cev("araç istedi"), cev("yeni girdi"), cev("önbellekten"), cev("önbelleğe yazılan"), cev("çıktı")].map((b) => el("th", {}, b))),
    k.adimlar.map((a, n) => el("tr", {},
      el("td", {}, String(n + 1)), el("td", {}, a.araclar.join(", ") || "-"), el("td", {}, sayi(a.girdi)),
      el("td", {}, sayi(a.onbellek_okuma)), el("td", {}, sayi(a.onbellek_yazma)), el("td", {}, sayi(a.cikti)))));
}

function mesajSatiri(k) {
  const arka = k.tur === "arka_plan";
  const baslik = arka ? cev`Hafıza: ${HAFIZA_ISI[k.ayrinti] || k.ayrinti || cev("arka plan işi")}` : cev`${asistanAdi()} cevabı`;
  const adim = k.adimlar?.length > 1 ? cev` · ${k.adimlar.length} adım` : "";
  return el("li", {},
    el("div", { sinif: "satir arali" },
      el("span", {}, el("strong", {}, baslik), " ", el("span", { sinif: "cip" + (arka ? "" : " vurgu") }, arka ? cev("arka plan") : cev("mesaj")), " ",
        el("span", { sinif: "soluk kucuk-yazi" }, [k.model, KANAL[k.kanal]].filter(Boolean).join(" · ") + adim)),
      el("span", { sinif: "soluk kucuk-yazi" }, ne_zaman(k.zaman))),
    el("div", { style: "margin-top:4px" }, tokenCipi(k), k.dusunme ? el("span", { sinif: "soluk kucuk-yazi" }, cev` düşünme ${sayi(k.dusunme)}`) : null),
    k.metin ? el("div", { sinif: "soluk kucuk-yazi", style: "margin-top:4px" }, k.metin.slice(0, 200) + (k.metin.length > 200 ? "…" : "")) : null,
    k.adimlar?.length > 1 ? el("details", {}, el("summary", { sinif: "soluk kucuk-yazi" }, cev("adım adım")), adimTablosu(k)) : null);
}

function calistirmaSatiri(i) {
  const [ad, sinif] = DURUM[i.durum] || [i.durum, ""];
  const girdi = Object.entries(i.girdi || {}).map(([k, v]) => `${k}: ${String(v).slice(0, 300)}`).join("\n");
  return el("li", {},
    el("div", { sinif: "satir arali" },
      el("span", {}, el("strong", {}, i.arac), " ", el("span", { sinif: "cip " + sinif }, ad),
        i.tahmini_token != null ? el("span", { sinif: "cip", title: cev`Sonucun ${adEk("ilgi")} bağlamına eklediği yaklaşık token` }, cev` ~${sayi(i.tahmini_token)} token`) : null),
      el("span", { sinif: "soluk kucuk-yazi" }, ne_zaman(i.zaman) + (i.sure_ms != null ? cev` · ${i.sure_ms} ms` : ""))),
    girdi ? el("pre", { sinif: "kucuk-yazi", style: "white-space: pre-wrap; margin: 6px 0 0" }, girdi) : null,
    i.sonuc ? el("details", {}, el("summary", { sinif: "soluk kucuk-yazi" }, cev("sonuç")),
      el("pre", { sinif: "kucuk-yazi", style: "white-space: pre-wrap" }, i.sonuc)) : null);
}

// v0.17.1: konuşma sürerken önbellek okuma oranı (sıcak turlar); düşükse süreç her mesajda yeniden başlıyordur
function saglikKarti(s) {
  if (!s || !s.tur) return null;
  const durum = !s.yeterli ? [cev("henüz az tur"), ""] : s.uyari ? [cev("düşük"), "tehlike"] : [cev("iyi"), "vurgu"];
  return el("div", { sinif: "kart" },
    el("div", { sinif: "satir arali" }, el("h3", {}, cev("Önbellek sağlığı")), el("span", { sinif: "cip " + durum[1] }, durum[0])),
    el("p", {}, cev`Son ${s.tur} sıcak turda önbellekten okunan: `, el("strong", {}, yuzde(s.oran)),
      s.esik ? cev` (beklenen ${yuzde(s.esik)}+)` : "", cev` · süreç ${s.yeniden_baslama} turda baştan yazıldı.`),
    s.uyari ? el("p", { sinif: "hata-metni" }, sunucudan(s.mesaj)) : null,
    el("p", { sinif: "soluk kucuk-yazi" }, cev("Sıcak tur: önceki mesajdan kısa süre sonra gelen tur (uzun aradan sonraki ilk mesajın her şeyi yeniden yazması normaldir, sayılmaz). Eşik: Ayarlar → Hafıza → okuma_uyari_orani.")));
}

function ozetKarti(o) {
  const t = o.toplam;
  const turAdi = (ad) => ad === "sohbet" ? cev("sohbet") : cev`hafıza · ${HAFIZA_ISI[ad.split(":")[1]] || ad.split(":")[1]}`;
  const donemDugmeleri = el("div", { sinif: "satir" }, DONEMLER.map(([g, ad]) =>
    el("button", { sinif: "dugme kucuk" + (g === donem ? " birincil" : " hayalet"), onclick: () => { donem = g; ciz(); } }, ad)));
  if (!t.adet) {
    return el("div", { sinif: "kart" }, el("div", { sinif: "satir arali" }, el("h3", {}, cev("Token kullanımı")), donemDugmeleri),
      el("p", { sinif: "soluk" }, cev("Bu dönemde token kaydı yok.")));
  }
  return el("div", { sinif: "kart yigin" },
    el("div", { sinif: "satir arali" }, el("h3", {}, cev("Token kullanımı")), donemDugmeleri),
    el("table", { sinif: "tablo" },
      el("tr", {}, el("td", {}, cev("toplam girdi")), el("td", {}, cev`${sayi(t.toplam_girdi)} token`)),
      el("tr", {}, el("td", {}, cev("· önbellekten okunan")), el("td", {}, `${sayi(t.onbellek_okuma)} (${yuzde(t.onbellek_orani)})`)),
      el("tr", {}, el("td", {}, cev("· önbelleğe yazılan")), el("td", {}, sayi(t.onbellek_yazma))),
      el("tr", {}, el("td", {}, cev("· yeni girdi")), el("td", {}, sayi(t.girdi))),
      el("tr", {}, el("td", {}, cev("çıktı")), el("td", {}, `${sayi(t.cikti)}` + (t.dusunme ? cev` (düşünme ${sayi(t.dusunme)})` : ""))),
      el("tr", {}, el("td", {}, cev("model çağrısı")), el("td", {}, cev`${sayi(t.adet)} kayıt · ${sayi(t.adim)} adım`)),
      o.sohbet_ortalama_girdi ? el("tr", {}, el("td", {}, cev("cevap başına ortalama girdi")), el("td", {}, sayi(o.sohbet_ortalama_girdi))) : null,
      t.maliyet_usd ? el("tr", {}, el("td", {}, cev("liste fiyatı karşılığı")), el("td", {}, cev`~$${t.maliyet_usd.toFixed(2)} (abonelikte ayrıca ödenmez)`)) : null),
    el("details", { open: true }, el("summary", {}, cev("Nereye gidiyor")),
      el("table", { sinif: "tablo kucuk-yazi" },
        el("tr", {}, ...[cev("tür"), cev("kez"), cev("girdi"), cev("önbellek"), cev("çıktı")].map((b) => el("th", {}, b))),
        Object.entries(o.turler).map(([ad, x]) => el("tr", {}, el("td", {}, turAdi(ad)), el("td", {}, sayi(x.adet)),
          el("td", {}, sayi(x.toplam_girdi)), el("td", {}, yuzde(x.onbellek_orani)), el("td", {}, sayi(x.cikti))))),
      o.araclar.length ? el("div", { style: "margin-top:8px" }, el("div", { sinif: "soluk kucuk-yazi" }, cev("Bağlama en çok ekleyen araç sonuçları (tahmini):")),
        el("table", { sinif: "tablo kucuk-yazi" },
          el("tr", {}, ...[cev("araç"), cev("kez"), cev("toplam"), cev("en büyük")].map((b) => el("th", {}, b))),
          o.araclar.map((a) => el("tr", {}, el("td", {}, a.arac), el("td", {}, sayi(a.adet)), el("td", {}, `~${sayi(a.toplam)}`), el("td", {}, `~${sayi(a.en_buyuk)}`))))) : null,
      o.en_buyuk_cevaplar.length ? el("div", { style: "margin-top:8px" }, el("div", { sinif: "soluk kucuk-yazi" }, cev("En çok token harcayan cevaplar:")),
        el("ul", { sinif: "liste" }, o.en_buyuk_cevaplar.map((k) => el("li", { sinif: "kucuk-yazi" }, `${ne_zaman(k.zaman)} · `, tokenCipi(k),
          k.adimlar?.length > 1 ? cev` · ${k.adimlar.length} adım` : "")))) : null,
      el("p", { sinif: "soluk kucuk-yazi" },
        cev("İpucu: önbellekten okunan token yeni girdiden çok daha ucuz sayılır; önbellek oranı yüksek olmalı. Oranın düştüğü yerler genelde Claude sürecinin yeniden başladığı ya da sistem promptunun değiştiği anlardır. Büyük araç sonuçları (uzun dosya, geniş arama) sonraki her adımda yeniden okunur."))));
}

async function ciz() {
  if (!kok) return;
  const [v, o] = await Promise.all([al(`/api/islemler?adet=200&tur=${filtre}`), al(`/api/kullanim?gun=${donem}`)]);
  try { localStorage.setItem(FILTRE_ANAHTARI, filtre); } catch { /* özel pencere */ }
  const filtreDugmeleri = el("div", { sinif: "alt-sekmeler" }, FILTRELER.map(([ad, baslik]) =>
    el("button", { "data-ad": ad, sinif: ad === filtre ? "etkin" : "", onclick: () => { filtre = ad; ciz(); } }, baslik)));
  kok.replaceChildren(...[
    el("h2", {}, cev("İşlemler")),
    el("p", { sinif: "soluk" }, cev`${adEk("ilgi")} çalıştırmaları, cevapları ve arka plan hafıza işleri; her birinin harcadığı token. İzinleri Ayarlar → İzinler'den değiştirebilirsin.`),
    saglikKarti(o.onbellek_sagligi),
    ozetKarti(o),
    filtreDugmeleri,
    el("div", { sinif: "kart" }, v.islemler.length
      ? el("ul", { sinif: "liste" }, v.islemler.map((x) => x.tur === "calistirma" ? calistirmaSatiri(x) : mesajSatiri(x)))
      : el("p", { sinif: "soluk" }, cev("Henüz kayıt yok."))),
  ]);
}

export default {
  baslik: cev("İşlemler"),
  async ac(k) {
    kok = k;
    try { filtre = localStorage.getItem(FILTRE_ANAHTARI) || "hepsi"; } catch { filtre = "hepsi"; }
    if (!FILTRELER.some(([a]) => a === filtre)) filtre = "hepsi";
    await ciz();
  },
  kapat() { kok = null; },
};
