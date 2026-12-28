// Dosyalar (v0.11): kasanın Alan/ (senin) ve Asistan_Alani/ (asistanın) klasörleri. Gezin, indir, Alan'a yükle.
// Asistan alanına yalnızca asistan yazar; buradan yalnızca okunur/indirilir.

import { al, ApiHatasi } from "../api.js";
import { el, gun, saat, bildir } from "../araclar.js";
import { asistanAdi, adEk } from "../asistan.js";
import { cev, sunucudan } from "../dil.js";

const KOKLER = [["alan", () => cev("Alan")], ["asistan", () => cev("Asistan alanı")]];
const GOSTERILEBILIR = /\.(png|jpe?g|gif|webp|pdf|txt|md|log|csv|json|toml|ya?ml|py|js|css|ini)$/i;

let kok = null;
let secili = "alan";
let yollar = { alan: "", asistan: "" }; // her kökte en son bakılan klasör

const IKON_KLASOR = '<svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linejoin="round" aria-hidden="true"><path d="M3 7a2 2 0 0 1 2-2h4l2 2h8a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z"/></svg>';
const IKON_DOSYA = '<svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linejoin="round" aria-hidden="true"><path d="M7 3h7l5 5v11a2 2 0 0 1-2 2H7a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2z"/><path d="M14 3v5h5"/></svg>';

function boyut(b) {
  if (b === null || b === undefined) return "";
  if (b < 1024) return `${b} B`;
  if (b < 1024 * 1024) return `${(b / 1024).toFixed(b < 10240 ? 1 : 0)} KB`;
  return `${(b / 1024 / 1024).toFixed(1)} MB`;
}

const adres = (yol, ek = "") =>
  `/api/dosyalar/indir?kok=${secili}&yol=${encodeURIComponent(yol)}${ek}`;

function satir(o) {
  if (o.klasor) {
    return el("li", { sinif: "dosya-satiri" },
      el("button", { sinif: "dosya-ad", type: "button", onclick: () => git(o.yol) },
        el("span", { sinif: "dosya-ikon", html: IKON_KLASOR }), el("span", {}, o.ad)),
      el("span", { sinif: "soluk kucuk-yazi" }, ""));
  }
  const bilgi = `${boyut(o.boyut)} · ${gun(o.degisme)} ${saat(o.degisme)}`;
  return el("li", { sinif: "dosya-satiri" },
    el("a", { sinif: "dosya-ad", href: adres(o.yol), download: o.ad, title: cev("İndir") },
      el("span", { sinif: "dosya-ikon", html: IKON_DOSYA }), el("span", {}, o.ad)),
    el("span", { sinif: "satir dosya-islem" },
      el("span", { sinif: "soluk kucuk-yazi" }, bilgi),
      GOSTERILEBILIR.test(o.ad)
        ? el("a", { sinif: "dugme hayalet kucuk", href: adres(o.yol, "&goster=1"), target: "_blank", rel: "noopener" }, cev("Aç"))
        : null,
      el("a", { sinif: "dugme hayalet kucuk", href: adres(o.yol), download: o.ad }, cev("İndir"))));
}

function yolCubugu(yol) {
  const parcalar = yol ? yol.split("/") : [];
  const ogeler = [el("button", { sinif: "dugme hayalet kucuk", type: "button", onclick: () => git("") },
    KOKLER.find(([k]) => k === secili)[1]())];
  parcalar.forEach((p, i) => {
    ogeler.push(el("span", { sinif: "soluk" }, "/"));
    const hedef = parcalar.slice(0, i + 1).join("/");
    ogeler.push(el("button", { sinif: "dugme hayalet kucuk", type: "button", onclick: () => git(hedef) }, p));
  });
  return el("div", { sinif: "satir yol-cubugu" }, ogeler);
}

async function yukle(dosyaListesi) {
  const dosyalar = [...dosyaListesi];
  if (!dosyalar.length) return;
  for (const [i, d] of dosyalar.entries()) {
    bildir(cev`Yükleniyor (${i + 1}/${dosyalar.length}): ${d.name}`);
    try {
      const c = await fetch(`/api/dosyalar/yukle?kok=alan&yol=${encodeURIComponent(yollar.alan)}&ad=${encodeURIComponent(d.name)}`,
        { method: "POST", credentials: "same-origin", headers: { "Content-Type": "application/octet-stream" }, body: d });
      const v = await c.json().catch(() => ({}));
      if (!c.ok) throw new ApiHatasi(sunucudan(v.hata) || (c.status === 413 ? cev("Dosya çok büyük.") : c.statusText), c.status, v.kod);
      if (v.ad !== d.name) bildir(cev`Aynı adda dosya vardı, "${v.ad}" olarak kaydedildi.`);
    } catch (e) {
      bildir(`${d.name}: ${e.message || e}`, true);
      await yenile();
      return;
    }
  }
  bildir(dosyalar.length === 1 ? cev("Yüklendi.") : cev`${dosyalar.length} dosya yüklendi.`);
  await yenile();
}

function yuklemeAlani() {
  const girdi = el("input", { type: "file", multiple: true, hidden: true, onchange: (e) => { yukle(e.target.files); e.target.value = ""; } });
  return el("div", { sinif: "satir" }, girdi,
    el("button", { sinif: "dugme birincil", type: "button", onclick: () => girdi.click() }, cev("Dosya yükle")),
    el("span", { sinif: "soluk kucuk-yazi" }, cev("ya da dosyaları bu kutuya sürükle")));
}

async function git(yol) {
  yollar[secili] = yol;
  await yenile();
}

async function yenile() {
  if (!kok) return;
  let v;
  try {
    v = await al(`/api/dosyalar?kok=${secili}&yol=${encodeURIComponent(yollar[secili])}`);
  } catch (e) {
    if (e.durum === 404 && yollar[secili]) { yollar[secili] = ""; return yenile(); } // klasör silinmiş
    throw e;
  }
  yollar[secili] = v.yol;
  const sekmeler = el("div", { sinif: "satir dosya-sekmeleri" }, KOKLER.map(([k, ad]) =>
    el("button", { sinif: "dugme" + (k === secili ? " birincil" : ""), type: "button",
      onclick: () => { secili = k; yenile(); } }, ad())));
  const aciklama = secili === "alan"
    ? cev`Senin klasörün. Buraya yüklediğin dosyaları ${asistanAdi()} okuyabilir.`
    : cev`${adEk("ilgi")} kendi klasörü (günlük, notlar, skill'ler). Buraya yalnızca o yazar; sen indirebilirsin.`;
  const kart = el("div", { sinif: "kart dosya-karti" },
    yolCubugu(v.yol),
    v.yuklenebilir ? yuklemeAlani() : null,
    v.ogeler.length ? el("ul", { sinif: "liste dosya-listesi" }, v.ogeler.map(satir))
      : el("p", { sinif: "soluk" }, cev("Bu klasör boş.")));
  if (v.yuklenebilir) {
    kart.addEventListener("dragover", (e) => { e.preventDefault(); kart.classList.add("surukleniyor"); });
    kart.addEventListener("dragleave", () => kart.classList.remove("surukleniyor"));
    kart.addEventListener("drop", (e) => { e.preventDefault(); kart.classList.remove("surukleniyor"); yukle(e.dataTransfer.files); });
  }
  kok.replaceChildren(el("h2", {}, cev("Dosyalar")), el("p", { sinif: "soluk" }, aciklama), sekmeler, kart);
}

export default {
  baslik: cev("Dosyalar"),
  async ac(k) {
    kok = k;
    await yenile();
  },
  kapat() { kok = null; },
};
