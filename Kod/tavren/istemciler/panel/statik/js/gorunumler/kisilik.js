// Kişilik: kaydırıcılar, seçenekler, serbest metin + oluşan sistem promptunun önizlemesi.

import { al, yaz, sil } from "../api.js";
import { el, dene, onayla } from "../araclar.js";
import { adEk, asistanAdi, asistanAdiAyarla, asistanFotoAyarla } from "../asistan.js";
import { cev, sunucudan } from "../dil.js";

const SECENEK_ADLARI = {
  isim: cev("Adımla"), yok: cev("Hitapsız"), ozel: cev("Özel hitap"),
  turkce: cev("Türkçe"), ingilizce: cev("İngilizce"), kullaniciya_uy: cev("Ben hangi dilde yazarsam"),
  kuru: cev("Kuru"), esprili: cev("Esprili"), igneleyici: cev("İğneleyici"),
  kapali: cev("Kapalı"), az: cev("Az"), serbest: cev("Serbest"),
  dogal: cev("Doğal (insan gibi)"), standart: cev("Standart"),
};

function alanCiz(a, degerler) {
  let girdi;
  const guncelle = (v) => { degerler[a.ad] = v; };
  if (a.tur === "kaydirici") {
    const gosterge = el("span", { sinif: "cip vurgu" }, a.deger);
    girdi = el("input", { type: "range", min: "0", max: "10", step: "1", value: a.deger,
      oninput: (e) => { gosterge.textContent = e.target.value; guncelle(Number(e.target.value)); } });
    return sarmala(a, girdi, gosterge);
  }
  if (a.tur === "secenek") {
    girdi = el("select", { onchange: (e) => guncelle(e.target.value) },
      a.secenekler.map((s) => el("option", { value: s, selected: s === a.deger }, SECENEK_ADLARI[s] || s)));
  } else if (a.tur === "uzun_metin") {
    girdi = el("textarea", { rows: "7", oninput: (e) => guncelle(e.target.value) });
    girdi.value = a.deger;
  } else {
    girdi = el("input", { type: "text", value: a.deger, oninput: (e) => guncelle(e.target.value) });
  }
  return sarmala(a, girdi);
}

function sarmala(a, girdi, ek) {
  const sifirla = a.degisti
    ? el("button", { sinif: "dugme hayalet kucuk", type: "button", title: cev("Varsayılana döndür"),
        onclick: () => dene(async () => { await sil(`/api/kisilik/${a.ad}`); await yenile(); }, cev("Varsayılana döndü")) }, "↺")
    : null;
  return el("label", { sinif: "alan" },
    el("div", { sinif: "ad" }, el("span", {}, sunucudan(a.ad.replaceAll("_", " ")), a.degisti ? el("span", { sinif: "degisti" }, cev("  • değişti")) : null),
      el("span", { sinif: "satir" }, ek, sifirla)),
    el("div", { sinif: "aciklama" }, sunucudan(a.aciklama)), girdi);
}

let kok = null;

// --- profil fotoğrafı (v0.10.5): seçilen resim ortadan kare kırpılır, FOTO_PIKSEL'e küçültülür, öyle yüklenir.
const FOTO_PIKSEL = 512;

function resimYukle(dosya) {
  return new Promise((coz, reddet) => {
    const url = URL.createObjectURL(dosya);
    const r = new Image();
    r.onload = () => { URL.revokeObjectURL(url); coz(r); };
    r.onerror = () => { URL.revokeObjectURL(url); reddet(new Error(cev("Bu dosya resim olarak açılamadı."))); };
    r.src = url;
  });
}

async function kareKirp(dosya) {
  const r = await resimYukle(dosya);
  const kenar = Math.min(r.naturalWidth, r.naturalHeight);
  const boyut = Math.min(FOTO_PIKSEL, kenar);
  const tuval = Object.assign(document.createElement("canvas"), { width: boyut, height: boyut });
  tuval.getContext("2d").drawImage(r, (r.naturalWidth - kenar) / 2, (r.naturalHeight - kenar) / 2, kenar, kenar, 0, 0, boyut, boyut);
  const tur = dosya.type === "image/png" ? "image/png" : "image/jpeg"; // PNG saydamlığı korunsun
  const blob = await new Promise((coz) => tuval.toBlob(coz, tur, 0.88));
  if (!blob) throw new Error(cev("Resim hazırlanamadı."));
  const veri = await new Promise((coz, reddet) => {
    const o = new FileReader();
    o.onload = () => coz(String(o.result).split(",", 2)[1] || "");
    o.onerror = () => reddet(new Error(cev("Resim okunamadı.")));
    o.readAsDataURL(blob);
  });
  return veri;
}

function fotoKarti(foto) {
  const secici = el("input", { type: "file", accept: "image/png,image/jpeg,image/webp", hidden: "",
    onchange: (e) => {
      const dosya = e.target.files?.[0];
      e.target.value = "";
      if (!dosya) return;
      dene(async () => {
        const v = await yaz("/api/kisilik/foto", { veri: await kareKirp(dosya) });
        asistanFotoAyarla(v.foto);
        await yenile();
      }, cev("Profil fotoğrafı güncellendi"));
    } });
  const resim = el("span", { sinif: "marka-isareti profil-foto iri", role: "img", "aria-label": cev`${adEk("ilgi")} profil fotoğrafı` });
  return el("div", { sinif: "kart satir profil-karti" }, resim,
    el("div", { sinif: "yigin" },
      el("strong", {}, asistanAdi()),
      el("span", { sinif: "soluk" }, foto ? cev("Sohbette adının yanında bu fotoğraf görünür.") : cev("Fotoğraf yok; sohbette uygulama işareti görünür.")),
      el("div", { sinif: "satir" },
        el("button", { sinif: "dugme", type: "button", onclick: () => secici.click() }, foto ? cev("Değiştir") : cev("Fotoğraf seç")),
        foto ? el("button", { sinif: "dugme hayalet", type: "button",
          onclick: () => dene(async () => { await sil("/api/kisilik/foto"); asistanFotoAyarla(null); await yenile(); }, cev("Fotoğraf kaldırıldı")) },
          cev("Kaldır")) : null,
        secici)));
}

async function yenile() {
  const v = await al("/api/kisilik");
  asistanAdiAyarla(v.alanlar.find((a) => a.ad === "ad")?.deger); // ad değiştiyse kabuk hemen güncellensin
  if ("foto" in v) asistanFotoAyarla(v.foto);
  const degerler = {};
  const form = el("form", { sinif: "kart yigin", onsubmit: async (e) => {
    e.preventDefault();
    if (!Object.keys(degerler).length) return;
    await dene(async () => { await yaz("/api/kisilik", { alanlar: degerler }); await yenile(); }, cev("Kaydedildi. Bir sonraki mesajdan itibaren yeni kişilik geçerli."));
  } }, v.alanlar.map((a) => alanCiz(a, degerler)),
  el("div", { sinif: "satir arali" },
    el("button", { sinif: "dugme tehlike", type: "button", onclick: () => onayla(cev("Tüm kişilik varsayılana dönsün mü?")) &&
      dene(async () => { await sil("/api/kisilik"); await yenile(); }, cev("Tüm kişilik varsayılana döndü")) }, cev("Tümünü sıfırla")),
    el("button", { sinif: "dugme birincil", type: "submit" }, cev("Kaydet"))));

  const onizleme = el("details", { sinif: "kart" }, el("summary", {}, cev("Oluşan sistem promptu (kişilik kısmı)")),
    el("pre", { style: "white-space: pre-wrap" }, v.onizleme));
  kok.replaceChildren(el("h2", {}, cev("Kişilik")),
    el("p", { sinif: "soluk" }, cev`${adEk("ilgi")} nasıl konuştuğu. Kasada yalnızca varsayılandan farklı değerler saklanır.`),
    fotoKarti(v.foto), form, onizleme);
}

export default {
  baslik: cev("Kişilik"),
  async ac(k) { kok = k; await yenile(); },
  kapat() { kok = null; },
};
