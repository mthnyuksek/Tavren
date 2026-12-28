// Hafıza: olgular (düzelt/sil), konuşmalar (bölümler + döküm), etiketler (adlandır/birleştir/sil),
// arama, skiller (v0.10: oluştur/düzenle/sil + değişiklik geçmişi), asistanın eksikler listesi ve
// v0.15: sesli aramaların listesi + dökümü (hafızaya girmez; ses.arama_dokum_gun gün tutulur).

import { al, yaz, sil, gonder, api } from "../api.js";
import { el, markdown, saat, gun, dene, onayla, pencereAc, pencereKapat, bildir } from "../araclar.js";
import { asistanAdi, adEk } from "../asistan.js";
import { cev, dil, sunucudan } from "../dil.js";

const OLGU_TURLERI = ["tercih", "karar", "tarih", "kisi", "gorev", "bilgi"];
let kok = null;
let icerik = null;

// ------------------------------------------------------------------ olgular
async function olgular() {
  const v = await al("/api/olgular");
  if (!v.olgular.length) return el("p", { sinif: "soluk" }, cev`Henüz olgu yok. Konuşma bölümleri kapandıkça ${asistanAdi()} öğrendiklerini buraya yazar.`);
  return el("div", {},
    el("p", { sinif: "soluk kucuk-yazi" }, cev`${adEk("ilgi")} senin hakkında bildikleri. Profil = kalıcı olanlar. Yanlışsa düzelt ya da sil.`),
    el("ul", { sinif: "liste" }, v.olgular.map(olguSatiri)),
    arsivBolumu());
}

// v0.18: hafıza bakımının arşive aldıkları ve birleştirdikleri (prompta girmez, hafizada_ara ile bulunur).
function arsivBolumu() {
  const ic = el("div", {}, el("p", { sinif: "soluk" }, cev("Yükleniyor…")));
  const kutu = el("details", { sinif: "kart", style: "margin-top:1em" }, el("summary", {}, cev("Arşiv (eski / birleşmiş olgular)")), ic);
  let yuklendi = false;
  kutu.addEventListener("toggle", async () => {
    if (!kutu.open || yuklendi) return;
    yuklendi = true;
    const v = await dene(() => al("/api/olgular?durum=arsiv"));
    if (!v) return;
    ic.replaceChildren(v.olgular.length
      ? el("ul", { sinif: "liste" }, v.olgular.map((o) => {
        const li = el("li", {}, el("div", { sinif: "satir arali" },
          el("div", { style: "flex:1; min-width:200px" }, o.metin,
            el("div", { sinif: "satir kucuk-yazi soluk", style: "margin-top:4px" },
              el("span", { sinif: "cip" }, o.durum === "birlesti" ? cev`birleşti → #${o.birlesen_id}` : cev("arşiv")),
              o.arsiv_sebebi ? el("span", {}, o.arsiv_sebebi) : null, gun(o.zaman))),
          el("button", { sinif: "dugme hayalet kucuk", onclick: () => dene(async () => { await gonder(`/api/olgular/${o.id}/geri`); li.remove(); }, cev("Listeye geri döndü")) }, cev("Geri getir"))));
        return li;
      }))
      : el("p", { sinif: "soluk" }, cev("Arşiv boş.")));
  });
  return kutu;
}

function olguSatiri(o) {
  const li = el("li");
  const goster = () => li.replaceChildren(el("div", { sinif: "satir arali" },
    el("div", { style: "flex:1; min-width: 200px" }, o.metin,
      el("div", { sinif: "satir kucuk-yazi soluk", style: "margin-top:4px" },
        el("span", { sinif: "cip" + (o.kalici ? " vurgu" : "") }, o.kalici ? cev("profil") : cev("geçici")),
        el("span", { sinif: "cip" }, sunucudan(o.tur)),
        o.kanal ? el("span", { sinif: "cip", title: cev`${asistanAdi()} kendisi not aldı` }, o.kanal === "arama" ? cev("📞 aramada not aldı") : o.kanal === "oyun" ? cev("🎲 oyundan") : cev("not aldı")) : null,
        gun(o.zaman))),
    el("div", { sinif: "satir" },
      el("button", { sinif: "dugme hayalet kucuk", onclick: duzenle }, cev("Düzelt")),
      el("button", { sinif: "dugme hayalet kucuk tehlike", onclick: () => onayla(cev("Bu olgu silinsin mi?")) &&
        dene(async () => { await sil(`/api/olgular/${o.id}`); li.remove(); }, cev("Silindi")) }, cev("Sil")))));
  const duzenle = () => {
    const metin = el("textarea", { rows: "2" }); metin.value = o.metin;
    const tur = el("select", {}, OLGU_TURLERI.map((t) => el("option", { value: t, selected: t === o.tur }, sunucudan(t))));
    const kalici = el("input", { type: "checkbox", checked: o.kalici });
    li.replaceChildren(el("div", { sinif: "yigin" }, metin,
      el("div", { sinif: "satir arali" },
        el("label", { sinif: "satir" }, tur, kalici, cev("profil (kalıcı)")),
        el("div", { sinif: "satir" },
          el("button", { sinif: "dugme hayalet", onclick: goster }, cev("Vazgeç")),
          el("button", { sinif: "dugme birincil", onclick: () => dene(async () => {
            await yaz(`/api/olgular/${o.id}`, { metin: metin.value, tur: tur.value, kalici: kalici.checked });
            Object.assign(o, { metin: metin.value.trim(), tur: tur.value, kalici: kalici.checked });
            goster();
          }, cev("Kaydedildi")) }, cev("Kaydet"))))));
  };
  goster();
  return li;
}

// ------------------------------------------------------------------ konuşmalar
/** Bölümün zaman aralığı: sunucu Türkçe yazar, öbür dillerde ham zamanlardan. */
function aralik(b) {
  if (dil === "tr") return b.aralik;
  const [bas, son] = [b.baslangic, b.bitis];
  return gun(bas) === gun(son) ? `${gun(bas)}, ${saat(bas)}–${saat(son)}` : `${gun(bas)}, ${saat(bas)} – ${gun(son)}, ${saat(son)}`;
}

function bolumSatiri(b, ek = null) {
  return el("li", {},
    el("div", { sinif: "satir arali" },
      el("strong", {}, aralik(b)),
      el("span", { sinif: "satir" }, b.durum === "acik" ? el("span", { sinif: "cip vurgu" }, cev("sürüyor")) : null,
        el("button", { sinif: "dugme hayalet kucuk", onclick: () => dokum(b.id) }, cev("Oku")))),
    b.etiketler.length ? el("div", { sinif: "satir", style: "margin:4px 0" }, b.etiketler.map((t) => el("span", { sinif: "cip" }, t))) : null,
    el("div", { sinif: "soluk kucuk-yazi" }, b.ozet || (b.durum === "acik" ? cev("Bölüm sürüyor.") : cev("Henüz özetlenmedi."))),
    ek);
}

async function dokum(no) {
  const v = await dene(() => al(`/api/bolumler/${no}`));
  if (!v) return;
  const kutu = el("div", { sinif: "yigin" },
    v.etiketler.length ? el("div", { sinif: "satir" }, v.etiketler.map((t) => el("span", { sinif: "cip" }, t))) : null,
    v.ozet ? el("div", { sinif: "kart soluk" }, v.ozet) : null,
    el("div", { sinif: "mesajlar", style: "overflow:visible" }, v.mesajlar.map((m) =>
      el("div", { sinif: "balon " + (m.rol === "kullanici" ? "ben" : "o") },
        el("div", { html: markdown(m.icerik) }), el("div", { sinif: "ust-bilgi" }, saat(m.zaman))))));
  pencereAc(cev`Bölüm ${v.id} · ${aralik(v)}`, kutu);
}

async function konusmalar() {
  const v = await al("/api/bolumler?adet=100");
  return el("div", { sinif: "yigin" },
    el("div", { sinif: "satir arali" },
      el("span", { sinif: "soluk kucuk-yazi" }, cev("Sohbetin içeride ayrıldığı bölümler (yeniden eskiye).")),
      el("span", { sinif: "satir" },
        el("button", { sinif: "dugme kucuk", onclick: () => dene(() => gonder("/api/hafiza/isle"), cev("Bekleyen özetleme arka planda başlatıldı")) }, cev("Bekleyenleri özetle")),
        el("button", { sinif: "dugme kucuk", onclick: async () => {
          const s = await dene(() => gonder("/api/disa-aktar"));
          if (s) bildir(cev`Markdown'a aktarıldı: ${s.gun} gün, ${s.mesaj} mesaj → ${s.klasor}`);
        } }, cev("Markdown'a aktar")))),
    v.uzun_ozet ? el("details", { sinif: "kart" }, el("summary", {}, cev("Uzun vadeli özet")), el("p", {}, v.uzun_ozet)) : null,
    el("ul", { sinif: "liste" }, v.bolumler.map((b) => bolumSatiri(b))));
}

// ------------------------------------------------------------------ sesli aramalar (v0.15)
async function aramalar() {
  const v = await al("/api/aramalar");
  const bilgi = el("p", { sinif: "soluk kucuk-yazi" }, cev`Sesli aramalar sohbete yazılmaz ve özetlenmez; ${asistanAdi()} hatırlanacak şeyi kendisi not alır. `
    + (v.dokum_gun ? cev`Döküm ${v.dokum_gun} gün saklanır (Ayarlar → Ses → ses.arama_dokum_gun), hafızaya girmez.` : cev("Döküm saklanmıyor (ses.arama_dokum_gun = 0).")));
  if (!v.aramalar.length) return el("div", {}, bilgi, el("p", { sinif: "soluk" }, cev("Henüz arama yok.")));
  return el("div", {}, bilgi, el("ul", { sinif: "liste" }, v.aramalar.map((a) => el("li", {},
    el("div", { sinif: "satir arali" },
      el("strong", {}, `${gun(a.baslangic)} ${saat(a.baslangic)}${a.bitis ? "–" + saat(a.bitis) : ""}`),
      el("span", { sinif: "satir" }, a.bitis ? null : el("span", { sinif: "cip vurgu" }, cev("sürüyor")),
        el("span", { sinif: "soluk kucuk-yazi" }, cev`${a.soz_sayisi} söz`),
        a.soz_sayisi ? el("button", { sinif: "dugme hayalet kucuk", onclick: () => aramaDokumu(a) }, cev("Döküm")) : null))))));
}

async function aramaDokumu(a) {
  const v = await dene(() => al(`/api/aramalar/${a.id}`));
  if (!v) return;
  pencereAc(cev`📞 Arama · ${gun(a.baslangic)} ${saat(a.baslangic)}`, el("div", { sinif: "mesajlar", style: "overflow:visible" },
    v.dokum.map((m) => el("div", { sinif: "balon " + (m.rol === "kullanici" ? "ben" : "o") },
      el("div", { html: markdown(m.icerik) }), el("div", { sinif: "ust-bilgi" }, saat(m.zaman))))));
}

// ------------------------------------------------------------------ ses sözlüğü (v0.15.3)
async function sesSozlugu() {
  const v = await al("/api/ses/sozluk");
  const alan = el("textarea", { rows: "10", placeholder: cev("Her satıra bir isim ya da kelime (ör. Krayen)") });
  alan.value = v.kelimeler.join("\n");
  const ipucu = el("div", { sinif: "kart soluk kucuk-yazi" });
  const ipucuCiz = (liste) => ipucu.replaceChildren(el("strong", {}, cev("Ses tanımaya giden ipucu: ")),
    liste.length ? liste.join(", ") : (v.acik ? cev("boş") : cev("kapalı (Ayarlar → Ses → ses.ipucu)")));
  ipucuCiz(v.ipucu);
  return el("div", { sinif: "yigin" },
    el("p", { sinif: "soluk kucuk-yazi" }, cev`Sesli mesajda ve aramada isimler doğru yazılsın diye ses tanımaya (Whisper) ipucu verilir: önce senin ve ${adEk("ilgi")} adı, sonra bu liste, sonra hafızadaki sık geçen adlar (en fazla ${v.sinir} karakter). `
      + cev`${asistanAdi()} da yanlış duyduğu isimleri buraya ekleyebilir. Sıradan kelimeleri ekleme; önce yazılanlar önceliklidir.`),
    alan,
    el("div", { sinif: "satir arali" },
      el("span", { sinif: "soluk kucuk-yazi" }, cev("Dosya: ") + v.dosya),
      el("button", { sinif: "dugme birincil", onclick: () => dene(async () => {
        const s = await yaz("/api/ses/sozluk", { kelimeler: alan.value.split("\n") });
        alan.value = s.kelimeler.join("\n");
        ipucuCiz(s.ipucu);
      }, cev("Kaydedildi")) }, cev("Kaydet"))),
    ipucu);
}

// ------------------------------------------------------------------ etiketler
async function etiketler() {
  const v = await al("/api/etiketler");
  if (!v.etiketler.length) return el("p", { sinif: "soluk" }, cev("Henüz etiket yok."));
  const secenekler = (haric) => v.etiketler.filter((e) => e.id !== haric).map((e) => el("option", { value: e.id }, e.gorunen));
  return el("div", {},
    el("p", { sinif: "soluk kucuk-yazi" }, cev("Aynı şey için iki etiket olmuşsa birleştir; eski ad takma ad olarak kalır, arama ikisini de bulur.")),
    el("ul", { sinif: "liste" }, v.etiketler.map((e) => {
      const li = el("li");
      const ad = el("input", { type: "text", value: e.ad, style: "max-width: 220px" });
      const hedef = el("select", { style: "max-width: 220px" }, el("option", { value: "" }, cev("birleştir…")), secenekler(e.id));
      li.append(el("div", { sinif: "satir arali" },
        el("div", {}, el("strong", {}, e.gorunen), " ", el("span", { sinif: "soluk kucuk-yazi" }, cev`${e.bolum_sayisi} konuşma`),
          e.takma_adlar.length ? el("div", { sinif: "soluk kucuk-yazi" }, cev("takma adlar: ") + e.takma_adlar.join(", ")) : null),
        el("div", { sinif: "satir" }, ad,
          el("button", { sinif: "dugme kucuk", onclick: () => dene(async () => { await yaz(`/api/etiketler/${e.id}`, { ad: ad.value }); await sekmeAc("etiketler"); }, cev("Yeniden adlandırıldı")) }, cev("Adlandır")),
          hedef,
          el("button", { sinif: "dugme kucuk", onclick: () => hedef.value && onayla(cev`${e.gorunen} etiketi seçilenle birleştirilsin mi?`) &&
            dene(async () => { await gonder(`/api/etiketler/${e.id}/birlestir`, { hedef: Number(hedef.value) }); await sekmeAc("etiketler"); }, cev("Birleştirildi")) }, cev("Birleştir")),
          el("button", { sinif: "dugme hayalet kucuk tehlike", onclick: () => onayla(cev`${e.gorunen} silinsin mi? Konuşmalar silinmez, yalnızca etiket.`) &&
            dene(async () => { await sil(`/api/etiketler/${e.id}`); li.remove(); }, cev("Silindi")) }, cev("Sil")))));
      return li;
    })));
}

// ------------------------------------------------------------------ arama
async function arama() {
  const etiket = el("input", { type: "text", placeholder: cev("etiket (ör. martı, kisi:Elif)") });
  const metin = el("input", { type: "text", placeholder: cev("kelime") });
  const bas = el("input", { type: "date", title: cev("başlangıç") });
  const bit = el("input", { type: "date", title: cev("bitiş") });
  const sonuc = el("div");
  const ara = async (e) => {
    e.preventDefault();
    const q = new URLSearchParams();
    for (const [a, g] of [["etiket", etiket], ["metin", metin], ["bas", bas], ["bit", bit]]) if (g.value) q.set(a, g.value);
    const v = await dene(() => al("/api/ara?" + q));
    if (!v) return;
    const olgular = (v.olgular || []).length
      ? el("div", { sinif: "kart" }, el("h4", {}, cev("Olgular")), el("ul", { sinif: "liste" }, v.olgular.map((o) => el("li", { sinif: "kucuk-yazi" },
        o.metin, " ", el("span", { sinif: "soluk" }, `(#${o.id} · ${gun(o.zaman)}${o.durum === "aktif" ? "" : " · " + (o.durum === "birlesti" ? cev("birleşti") : o.durum === "arsiv" ? cev("arşiv") : o.durum)})`)))))
      : null;
    sonuc.replaceChildren(olgular || "", v.sonuclar.length
      ? el("ul", { sinif: "liste" }, v.sonuclar.map((b) => bolumSatiri(b, b.eslesen.length
        ? el("div", { sinif: "kucuk-yazi", style: "margin-top:6px" }, b.eslesen.map((m) => el("div", {}, `[${saat(m.zaman)}] ${m.icerik.slice(0, 240)}`)))
        : null)))
      : el("p", { sinif: "soluk" }, cev("Eşleşen konuşma yok.")));
  };
  return el("div", { sinif: "yigin" },
    el("form", { sinif: "yigin", onsubmit: ara },
      el("div", { sinif: "satir" }, etiket, metin),
      el("div", { sinif: "satir" }, bas, bit, el("button", { sinif: "dugme birincil", type: "submit" }, cev("Ara")))),
    sonuc);
}

// ------------------------------------------------------------------ skiller (v0.10)
const SKILL_ISLEM = { olustur: cev("oluşturuldu"), degistir: cev("değiştirildi"), sil: cev("silindi") };
const SKILL_KAYNAK = { asistan: () => asistanAdi(), panel: () => cev("sen (panel)"), cli: () => cev("sen (terminal)") };
const GORULEN_ANAHTAR = "asistan-skill-gorulen";
const metinKutusu = (metin) => el("pre", { style: "white-space:pre-wrap; max-height:60vh; overflow:auto" }, metin || "");

function gorulen() {
  try { return Number(localStorage.getItem(GORULEN_ANAHTAR) || 0); } catch { return 0; }
}

async function skiller() {
  const [v, g] = await Promise.all([al("/api/skiller"), al("/api/skiller/gecmis?adet=100")]);
  const sinir = v.uyari_siniri;
  const oran = Math.min(100, Math.round((100 * v.toplam_token) / sinir));
  const kutu = el("div", { sinif: "yigin" });
  const yenile = () => sekmeAc("skiller");

  const duzenleyici = (s = null) => {
    const ad = el("input", { type: "text", placeholder: cev("ad (ör. gunluk-yazma)"), value: s ? s.ad : "" });
    if (s) ad.disabled = true;
    const aciklama = el("textarea", { rows: "2", placeholder: cev("Şu durumda oku: ...") });
    aciklama.value = s ? s.aciklama : "";
    const sayac = el("span", { sinif: "soluk kucuk-yazi" });
    const say = () => { sayac.textContent = cev`${aciklama.value.length} / ${v.azami_aciklama} karakter`; };
    aciklama.addEventListener("input", say); say();
    const icerik = el("textarea", { rows: "16", placeholder: cev("Skill'in içeriği (Markdown, serbest uzunlukta)") });
    icerik.value = s ? s.icerik : "";
    pencereAc(s ? cev`Skill: ${s.ad}` : cev("Yeni skill"), el("div", { sinif: "yigin" },
      el("label", { sinif: "yigin" }, cev("Ad"), ad,
        el("span", { sinif: "soluk kucuk-yazi" }, cev("Küçük harf, rakam, - ve _ (Türkçe harf yok). Dosya adı olur."))),
      el("label", { sinif: "yigin" }, cev`Açıklama (her mesajda ${adEk("yonelme")} gider)`, aciklama, sayac),
      el("label", { sinif: "yigin" }, cev`İçerik (${asistanAdi()} gerektiğinde açar)`, icerik),
      el("div", { sinif: "satir arali" },
        el("span", { sinif: "soluk kucuk-yazi" }, s ? cev("Kaydedince eski hâli yedeklenir.") : ""),
        el("button", { sinif: "dugme birincil", onclick: () => dene(async () => {
          const c = await yaz(`/api/skiller/${encodeURIComponent(ad.value.trim())}`, { aciklama: aciklama.value, icerik: icerik.value });
          pencereKapat();
          if (c.uyari) bildir(sunucudan(c.uyari), true);
          await yenile();
        }, cev("Kaydedildi")) }, cev("Kaydet")))));
  };

  const yerlesikGoster = async (ad) => {
    const s = await dene(() => al(`/api/skiller/${ad}`));
    if (s) pencereAc(cev`Skill: ${s.ad} (yerleşik)`, el("div", { sinif: "yigin" },
      el("p", { sinif: "soluk kucuk-yazi" }, cev("Uygulamayla gelir, her sürümde güncellenir; silinmez ve değiştirilmez. ") + s.aciklama),
      el("pre", { sinif: "kod-blogu", style: "white-space:pre-wrap" }, s.icerik)));
  };

  const ac = async (ad) => {
    const s = await dene(() => al(`/api/skiller/${ad}`));
    if (s) duzenleyici(s);
  };

  kutu.append(...[
    el("div", { sinif: "satir arali" },
      el("span", { sinif: "soluk kucuk-yazi" },
        cev`Skill, ${adEk("ilgi")} belli bir durumda nasıl davranacağını anlatan dosya. Her mesajda yalnızca ad ve açıklama gider; içeriği ${asistanAdi()} gerektiğinde açar.`),
      el("button", { sinif: "dugme birincil kucuk", onclick: () => duzenleyici() }, cev("Yeni skill"))),
    v.etkin ? null : el("div", { sinif: "kart" }, cev("Skill hafızası kapalı (Ayarlar → Skiller → skiller.etkin).")),
    el("div", {},
      el("div", { sinif: "satir arali kucuk-yazi" },
        el("span", {}, cev`Açıklamaların toplamı: ~${v.toplam_token} token`),
        el("span", { sinif: "soluk" }, cev`uyarı sınırı ${sinir}`)),
      el("div", { style: "height:6px; border-radius:3px; background:var(--cizgi, #8884); overflow:hidden; margin-top:4px" },
        el("div", { style: `height:100%; width:${oran}%; background:${v.uyari ? "var(--tehlike, #d55)" : "var(--vurgu, #69c)"}` }))),
    v.uyari ? el("div", { sinif: "kart", style: "border-color: var(--tehlike, #d55)" }, "⚠ " + sunucudan(v.uyari)) : null,
    v.hatalilar.length ? el("div", { sinif: "kart" },
      el("strong", {}, cev`Okunamayan dosyalar (${asistanAdi()} bunları görmez):`),
      el("ul", {}, v.hatalilar.map((h) => el("li", {}, `${h.dosya}: ${sunucudan(h.neden)}`)))) : null,
    v.skiller.length
      ? el("ul", { sinif: "liste" }, v.skiller.map((s) => el("li", {},
        el("div", { sinif: "satir arali" },
          el("div", { style: "flex:1; min-width:200px" }, el("strong", {}, s.ad),
            s.yerlesik ? el("span", { sinif: "cip", style: "margin-left:6px", title: cev("Uygulamayla gelir; silinmez, değiştirilmez") }, cev("🔒 yerleşik")) : null,
            el("div", { sinif: "soluk kucuk-yazi" }, s.aciklama),
            el("div", { sinif: "soluk kucuk-yazi" }, cev`${s.boyut} bayt · ${s.degisti}`)),
          el("div", { sinif: "satir" },
            el("button", { sinif: "dugme hayalet kucuk", onclick: () => s.yerlesik ? yerlesikGoster(s.ad) : ac(s.ad) },
              s.yerlesik ? cev("Oku") : cev("Aç / düzenle")),
            s.yerlesik ? null : el("button", { sinif: "dugme hayalet kucuk tehlike", onclick: () =>
              onayla(cev`"${s.ad}" silinsin mi? Eski hâli yedek klasörüne gider, geçmişte görünür.`) &&
              dene(async () => { await sil(`/api/skiller/${s.ad}`); await yenile(); }, cev("Silindi (yedeklendi)")) }, cev("Sil")))))))
      : el("p", { sinif: "soluk" }, cev("Henüz skill yok.")),
    el("p", { sinif: "soluk kucuk-yazi", style: "overflow-wrap:anywhere" }, cev("Klasör: ") + v.klasor),
    el("h3", {}, cev("Geçmiş")),
    skillGecmisi(g.gecmis)].filter(Boolean)); // DOM append null'u "null" yazar
  return kutu;
}

function skillGecmisi(gecmis) {
  if (!gecmis.length) return el("p", { sinif: "soluk" }, cev("Henüz değişiklik yok."));
  const once = gorulen();
  try { localStorage.setItem(GORULEN_ANAHTAR, String(gecmis[0].id)); } catch { /* özel pencere */ }
  return el("ul", { sinif: "liste" }, gecmis.map((d) => el("li", {},
    el("div", { sinif: "satir arali" },
      el("div", {},
        d.id > once && d.kaynak === "asistan" ? el("span", { sinif: "cip vurgu" }, cev("yeni")) : null, " ",
        el("strong", {}, d.ad), ` ${SKILL_ISLEM[d.islem] || d.islem}`,
        el("div", { sinif: "soluk kucuk-yazi", style: "overflow-wrap:anywhere" },
          `${gun(d.zaman)} ${saat(d.zaman)} · `,
          el("span", { sinif: "cip" + (d.kaynak === "asistan" ? " vurgu" : "") }, SKILL_KAYNAK[d.kaynak]?.() || d.kaynak),
          d.yedek ? cev` · yedek: ${d.yedek}` : "")),
      el("div", { sinif: "satir" },
        d.eski != null ? el("button", { sinif: "dugme hayalet kucuk", onclick: () => pencereAc(cev`${d.ad} · eski hâli`, metinKutusu(d.eski)) }, cev("Eski hâli")) : null,
        d.yeni != null ? el("button", { sinif: "dugme hayalet kucuk", onclick: () => pencereAc(cev`${d.ad} · yeni hâli`, metinKutusu(d.yeni)) }, cev("Yeni hâli")) : null)))));
}

// ------------------------------------------------------------------ eksikler
async function eksikler() {
  const v = await al("/api/eksikler");
  return el("div", {},
    el("p", { sinif: "soluk kucuk-yazi" }, cev`${adEk("ilgi")} yapmak isteyip yetkisi ya da aracı olmadığı için yapamadığı şeyler. ${asistanAdi()} buraya kendisi yazar, giderilenleri kendisi siler; sen de silebilirsin.`),
    v.eksikler.length
      ? el("ul", { sinif: "liste" }, v.eksikler.slice().reverse().map((e) => el("li", {},
        el("button", { sinif: "dugme hayalet kucuk tehlike", style: "float:right", title: cev("Listeden kaldır"),
          onclick: (ev) => onayla(cev("Bu eksik listeden silinsin mi?")) && dene(async () => {
            await api("/api/eksikler", { yontem: "DELETE", govde: { zaman: e.zaman, ne: e.ne } });
            ev.target.closest("li").remove();
          }, cev("Silindi")) }, cev("Sil")),
        el("div", {}, e.ne), el("div", { sinif: "soluk kucuk-yazi" }, e.zaman + (e.neden ? " · " + e.neden : "")))))
      : el("p", { sinif: "soluk" }, cev("Şimdilik bir eksik bildirmedi.")),
    el("p", { sinif: "soluk kucuk-yazi" }, cev("Dosya: ") + v.dosya));
}

const ALT = { olgular: [cev("Olgular"), olgular], konusmalar: [cev("Konuşmalar"), konusmalar], etiketler: [cev("Etiketler"), etiketler],
  ara: [cev("Ara"), arama], aramalar: [cev("Aramalar"), aramalar], sozluk: [cev("Ses sözlüğü"), sesSozlugu], skiller: [cev("Skiller"), skiller], eksikler: [cev("Eksikler"), eksikler] };

async function sekmeAc(ad) {
  for (const b of kok.querySelectorAll(".alt-sekmeler button")) b.classList.toggle("etkin", b.dataset.ad === ad);
  history.replaceState(null, "", "#hafiza/" + ad);
  try {
    icerik.replaceChildren(await ALT[ad][1]());
  } catch (e) {
    bildir(e.message, true);
  }
}

export default {
  baslik: cev("Hafıza"),
  async ac(k) {
    kok = k;
    icerik = el("div", { sinif: "kart" });
    const sekmeler = el("div", { sinif: "alt-sekmeler" },
      Object.entries(ALT).map(([ad, [baslik]]) => el("button", { "data-ad": ad, onclick: () => sekmeAc(ad) }, baslik)));
    kok.append(el("h2", {}, cev("Hafıza")), sekmeler, icerik);
    const istenen = location.hash.split("/")[1];
    await sekmeAc(ALT[istenen] ? istenen : "olgular");
  },
  kapat() { kok = null; },
};
