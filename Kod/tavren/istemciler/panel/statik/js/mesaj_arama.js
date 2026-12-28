// Sohbette mesaj araması: kelime yaz → tarih, yazan ve eşleşen parça. Sonuca dokununca `git(id)` sohbette o mesaja
// götürür; götüremezse (çok eski) mesaj çevresiyle birlikte tam metin olarak aynı pencerede gösterilir.
// (`arama.js` sesli aramadır; bu dosyayla ilgisi yok.)

import { al } from "./api.js";
import { el, markdown, saat, gun, pencereAc, pencereKapat } from "./araclar.js";
import { asistanAdi } from "./asistan.js";
import { cev } from "./dil.js";

const SAYFA = 20;
const BEKLEME_MS = 300; // yazarken her tuşta istek gitmesin
const EN_AZ = 2;

let sonSorgu = ""; // pencere yeniden açılınca kaldığı yerden

const kim = (rol) => (rol === "kullanici" ? cev("Sen") : asistanAdi());

export function aramaPenceresi({ git }) {
  let sira = 0;          // geç gelen eski cevap yenisinin üstüne yazmasın
  let zamanlayici = null;
  let sorgu = "";
  let enEski = null;

  const girdi = el("input", { type: "search", sinif: "mesaj-arama-girdi", placeholder: cev("Mesajlarda ara…"),
    "aria-label": cev("Mesajlarda ara"), enterkeyhint: "search", autocomplete: "off", maxlength: "200" });
  const bilgi = el("p", { sinif: "soluk kucuk-yazi", role: "status", "aria-live": "polite" });
  const sonuclar = el("ul", { sinif: "liste" });
  const dahaDugmesi = el("button", { sinif: "dugme hayalet kucuk", type: "button", hidden: "",
    onclick: () => ara(true) }, cev("Daha eski sonuçlar"));
  const liste = el("div", {}, bilgi, sonuclar, dahaDugmesi);
  const baglam = el("div", { hidden: "" });
  const form = el("form", { sinif: "mesaj-arama-formu", role: "search",
    onsubmit: (e) => { e.preventDefault(); clearTimeout(zamanlayici); girdi.blur(); ara(); } }, girdi);
  const kok = el("div", { sinif: "mesaj-arama" }, form, liste, baglam);

  const listeyeDon = () => { baglam.hidden = true; baglam.replaceChildren(); form.hidden = false; liste.hidden = false; };

  async function ara(devam = false) {
    if (!devam) { sorgu = girdi.value.trim(); sonSorgu = sorgu; enEski = null; }
    const benim = ++sira;
    listeyeDon();
    dahaDugmesi.hidden = true;
    if (!sorgu.split(/\s+/).some((k) => k.length >= EN_AZ)) {
      sonuclar.replaceChildren();
      bilgi.textContent = cev`En az ${EN_AZ} harf yaz. Büyük/küçük ve Türkçe harf farkı gözetilmez.`;
      return;
    }
    bilgi.textContent = cev("aranıyor…");
    let v;
    try {
      v = await al(`/api/mesajlar/ara?q=${encodeURIComponent(sorgu)}&adet=${SAYFA}${devam && enEski ? `&once=${enEski}` : ""}`);
    } catch (e) {
      if (benim !== sira) return;
      if (!devam) sonuclar.replaceChildren();
      bilgi.textContent = cev("Aranamadı: ") + e.message;
      dahaDugmesi.hidden = !devam;
      return;
    }
    if (benim !== sira) return;
    const satirlar = v.sonuclar.map(satir);
    if (devam) sonuclar.append(...satirlar); else sonuclar.replaceChildren(...satirlar);
    if (v.sonuclar.length) enEski = v.sonuclar[v.sonuclar.length - 1].id;
    dahaDugmesi.hidden = !v.daha_var;
    const n = sonuclar.children.length;
    bilgi.textContent = n ? cev`${n}${v.daha_var ? "+" : ""} sonuç, yeniden eskiye` : cev("Eşleşen mesaj yok.");
  }

  function satir(s) {
    return el("li", {}, el("button", { sinif: "arama-sonucu", type: "button", onclick: (e) => sec(s.id, e.currentTarget) },
      el("span", { sinif: "soluk kucuk-yazi" }, `${kim(s.rol)} · ${gun(s.zaman)} ${saat(s.zaman)}`),
      el("span", { sinif: "arama-parcasi" }, s.parca.map(([metin, eslesti]) => (eslesti ? el("mark", {}, metin) : metin)))));
  }

  async function sec(id, dugme) {
    dugme.disabled = true;
    bilgi.textContent = cev("mesaja gidiliyor…");
    try {
      const sonuc = await git(id);
      if (!kok.isConnected) return;          // bu arada pencereye başka şey açıldı
      if (sonuc.gidildi) pencereKapat(); else baglamGoster(id, sonuc.cevre);
    } catch (e) {
      bilgi.textContent = cev("Mesaj açılamadı: ") + e.message;
    } finally {
      dugme.disabled = false;
    }
  }

  function baglamGoster(id, mesajlar) {
    form.hidden = true;
    liste.hidden = true;
    baglam.hidden = false;
    const ogeler = mesajlar.map((m) => el("li", { sinif: m.id === id ? "secili" : "" },
      el("div", { sinif: "soluk kucuk-yazi" }, `${kim(m.rol)} · ${gun(m.zaman)} ${saat(m.zaman)}`),
      el("div", { sinif: "baglam-metni", html: markdown(m.icerik || (m.ek?.dosyalar || []).map((d) => "📄 " + d.ad).join(", ")) })));
    baglam.replaceChildren(
      el("div", { sinif: "mesaj-arama-formu" }, el("button", { sinif: "dugme hayalet kucuk", type: "button", onclick: () => {
        listeyeDon();
        bilgi.textContent = cev`${sonuclar.children.length} sonuç`;
      } }, cev("← Sonuçlara dön"))),
      el("p", { sinif: "soluk kucuk-yazi" }, cev("Bu mesaj çok eski; sohbette kaydırmak yerine çevresiyle birlikte burada.")),
      el("ul", { sinif: "liste" }, ogeler));
    baglam.querySelector(".secili")?.scrollIntoView({ block: "center" });
  }

  girdi.addEventListener("input", () => { clearTimeout(zamanlayici); zamanlayici = setTimeout(() => ara(), BEKLEME_MS); });
  girdi.value = sonSorgu;
  pencereAc(cev("🔍 Mesajlarda ara"), kok);
  if (sonSorgu) ara();
  else { bilgi.textContent = cev`En az ${EN_AZ} harf yaz. Büyük/küçük ve Türkçe harf farkı gözetilmez.`; }
  girdi.focus();
}
