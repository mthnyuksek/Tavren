// Masa Oyunları sekmesi (v0.29). Adresler: #mod_masa_oyunlari (oyun listesi), …/tur/<tür> (yeni oyun + geçmiş),
// …/oyun/<kimlik> (tahta + oyunun sohbeti). Veri yalnızca modun kendi araçlarıyla (v.arac → masa_*) okunur/yazılır;
// kuralları sunucu denetler, burası yalnızca sunucunun verdiği yasal hamleleri oynatır.
// Telefonda sohbet solda gizli çekmece: sağa kaydırınca ya da düğmeyle açılır, sola kaydırınca / dışarı dokununca
// kapanır (tahtada başlayan dokunma bu harekete sayılmaz). Geniş ekranda sohbet yan panelde hep açık.
// Yeni tahta biçimi gerektiren oyun eklenirse `durum.tahta_turu`ne göre ikinci bir çizici eklenir.
import { cev, sunucudan, YEREL } from "/js/dil.js";

const ADRES = "#mod_masa_oyunlari";
const GENIS_SORGU = "(min-width: 900px)";
// ︎: telefonlar piyonu renkli emoji olarak çizmesin
const TAS = Object.fromEntries(Object.entries({ k: "♚", q: "♛", r: "♜", b: "♝", n: "♞", p: "♟" }).map(([a, s]) => [a, s + "︎"]));
const TAS_ADI = { k: cev("şah"), q: cev("vezir"), r: cev("kale"), b: cev("fil"), n: cev("at"), p: cev("piyon") };

const STIL = `
.mo-liste { display: flex; flex-direction: column; gap: 10px; max-width: 640px; }
.mo-kart { display: flex; align-items: center; gap: 12px; padding: 14px 16px; border: 1px solid var(--cizgi); border-radius: 16px;
  background: var(--yuzey); color: inherit; text-decoration: none; min-height: 64px; }
.mo-kart:hover { border-color: var(--cizgi-guclu); background: var(--yuzey-2); }
.mo-kart > div { flex: 1; min-width: 0; display: flex; flex-direction: column; gap: 2px; }
.mo-kart .mo-sim { font-size: 2em; line-height: 1; }
.mo-geri { display: inline-flex; align-items: center; min-height: 40px; text-decoration: none; }
.mo-yeni-dugme { width: 100%; max-width: 640px; min-height: 48px; }
.mo-renkler { display: grid; grid-template-columns: repeat(3, 1fr); gap: 8px; max-width: 640px; margin-top: 10px; }
.mo-renkler .dugme { min-height: 56px; flex-direction: column; gap: 0; padding: 6px 4px; }
.mo-renkler .mo-sim { font-size: 1.7em; line-height: 1.2; }
.mo-renkler .mo-sim.beyaz { color: #fff; text-shadow: 0 0 1px #000, 0 0 2px #000; }
.mo-renkler .mo-sim.siyah { color: #111; text-shadow: 0 0 1px #fff, 0 0 3px rgba(255, 255, 255, .8); }
.mo-nokta { display: inline-block; width: 9px; height: 9px; border-radius: 50%; background: var(--tehlike); flex: none; }
.mo-nokta[hidden] { display: none; }

.icerik.mo-tam { padding: 0; display: flex; flex-direction: column; overflow: hidden; }
.mo-oyun { position: relative; flex: 1; min-height: 0; display: flex; overflow: hidden; touch-action: pan-y; }
.mo-alan { flex: 1; min-width: 0; overflow-y: auto; overflow-x: hidden; padding: 8px 12px 18px; display: flex;
  flex-direction: column; align-items: center; gap: 8px; --mo-genislik: 560px; }
.mo-alan > * { width: 100%; max-width: var(--mo-genislik); flex: none; }
.mo-ust { display: flex; align-items: center; gap: 8px; }
.mo-ust .mo-geri { min-width: 36px; justify-content: center; font-size: 1.6em; }
.mo-baslik { flex: 1; min-width: 0; display: flex; flex-direction: column; line-height: 1.3; }
.mo-baslik strong, .mo-baslik span { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.mo-sohbet-dugme { position: relative; min-height: 40px; }
.mo-sohbet-dugme .mo-nokta { position: absolute; top: -3px; right: -3px; box-shadow: 0 0 0 2px var(--arka); }
.mo-durum { display: flex; align-items: center; justify-content: space-between; gap: 8px; min-height: 28px; font-weight: 600; }
.mo-durum.mo-bekliyor > span { animation: nabiz 1.4s ease-in-out infinite; }
.mo-cubuk { display: flex; flex-wrap: wrap; align-items: center; gap: 8px; padding: 10px 12px; border-radius: 12px;
  border: 1px solid var(--uyari); background: color-mix(in srgb, var(--uyari) 10%, var(--yuzey)); }
.mo-cubuk span { flex: 1 1 160px; min-width: 0; overflow-wrap: anywhere; }
.mo-cubuk.mo-sorun { border-color: var(--tehlike); background: color-mix(in srgb, var(--tehlike) 10%, var(--yuzey)); }
.mo-cubuk .dugme { min-height: 40px; }
.mo-tahta-sar { position: relative; }
.mo-tahta { display: grid; grid-template-columns: repeat(8, minmax(0, 1fr)); grid-template-rows: repeat(8, minmax(0, 1fr));
  width: 100%; aspect-ratio: 1; container-type: inline-size; border-radius: 8px; overflow: hidden; touch-action: none;
  user-select: none; -webkit-user-select: none; -webkit-touch-callout: none; }
.mo-kare { position: relative; display: flex; align-items: center; justify-content: center; min-width: 0; min-height: 0; background: #e8d6b0; }
.mo-kare.koyu { background: #a87b58; }
.mo-kare.son { box-shadow: inset 0 0 0 100px rgba(250, 205, 20, .42); }
.mo-kare.secili { box-shadow: inset 0 0 0 100px rgba(70, 110, 245, .5); }
.mo-kare.sah { background-image: radial-gradient(circle, rgba(230, 30, 30, .95) 18%, rgba(230, 30, 30, 0) 72%); }
.mo-kare.hedef { cursor: pointer; }
.mo-kare.hedef::after { content: ""; position: absolute; width: 30%; height: 30%; border-radius: 50%; background: rgba(20, 30, 20, .32); pointer-events: none; }
.mo-kare.hedef.dolu::after { width: 86%; height: 86%; background: none; border: .75cqw solid rgba(20, 30, 20, .42); }
.mo-tas, .mo-hayalet { font-family: "Segoe UI Symbol", "Noto Sans Symbols 2", "Noto Sans Symbols", "Apple Symbols", "DejaVu Sans", sans-serif; line-height: 1; }
.mo-tas { font-size: 9.6cqw; pointer-events: none; position: relative; z-index: 1; }
.mo-tas.beyaz, .mo-hayalet.beyaz { color: #fff; text-shadow: 0 0 1px #000, 0 0 1px #000, 0 0 2px #000, 0 1px 2px rgba(0, 0, 0, .6); }
.mo-tas.siyah, .mo-hayalet.siyah { color: #111; text-shadow: 0 0 1px rgba(255, 255, 255, .45); }
.mo-koor { position: absolute; font-size: 2.4cqw; font-weight: 700; color: #7a5638; pointer-events: none; line-height: 1; }
.mo-kare.koyu .mo-koor { color: #f0e2c4; }
.mo-koor.sira { top: .5cqw; left: .6cqw; }
.mo-koor.dikey { bottom: .5cqw; right: .6cqw; }
.mo-hayalet { position: fixed; z-index: 40; pointer-events: none; transform: translate(-50%, -75%); }
.mo-terfi { position: absolute; inset: 0; z-index: 2; display: flex; align-items: center; justify-content: center; background: rgba(0, 0, 0, .55); border-radius: 8px; }
.mo-terfi[hidden] { display: none; }
.mo-terfi-kutu { display: flex; flex-wrap: wrap; justify-content: center; gap: 8px; max-width: 92%; padding: 12px; border-radius: 14px; background: var(--yuzey-2); }
.mo-terfi-kutu button.mo-tas-sec { width: 56px; height: 56px; font-size: 2.2em; border-radius: 10px; border: 0; background: #a87b58; cursor: pointer; }
.mo-terfi-kutu .dugme { width: 100%; min-height: 40px; }
.mo-gezgin { display: grid; grid-template-columns: repeat(4, 1fr); gap: 6px; }
.mo-gezgin .dugme { min-height: 40px; padding: 0; }
.mo-hamleler { display: flex; gap: 6px; overflow-x: auto; padding-bottom: 4px; touch-action: pan-x pan-y; }
.mo-tur { display: flex; align-items: center; gap: 2px; flex: none; padding: 2px 4px; border-radius: 9px; background: var(--yuzey); }
.mo-tur b { font-weight: 500; color: var(--soluk); font-size: .82em; }
.mo-tur button { font: inherit; font-size: .9em; border: 0; background: none; color: inherit; padding: 4px 5px; min-height: 32px; border-radius: 7px; cursor: pointer; }
.mo-tur button.etkin { background: var(--vurgu); color: #fff; }
.mo-eylemler { display: flex; gap: 8px; }
.mo-eylemler .dugme { flex: 1; min-height: 44px; white-space: normal; }
.mo-kurallar { white-space: pre-line; font-size: .9em; color: var(--soluk); }
.mo-kurallar summary { cursor: pointer; min-height: 32px; }

.mo-sohbet { position: absolute; top: 0; bottom: 0; left: 0; z-index: 4; width: min(86%, 340px); display: flex; flex-direction: column;
  background: var(--arka-2); border-right: 1px solid var(--cizgi-guclu); transform: translateX(-102%); visibility: hidden;
  transition: transform .22s ease, visibility 0s .22s; }
.mo-oyun.mo-acik .mo-sohbet { transform: none; visibility: visible; transition: transform .22s ease; box-shadow: var(--golge); }
.mo-perde { position: absolute; inset: 0; z-index: 3; background: rgba(2, 3, 5, .55); opacity: 0; pointer-events: none; transition: opacity .22s; }
.mo-oyun.mo-acik .mo-perde { opacity: 1; pointer-events: auto; }
.mo-kenar { position: absolute; left: 0; top: 38%; z-index: 2; width: 12px; height: 56px; padding: 0; border: 0; border-radius: 0 10px 10px 0;
  background: var(--yuzey-3); display: flex; align-items: center; justify-content: center; cursor: pointer; }
.mo-kenar[hidden] { display: none; }
.mo-sohbet-ust { display: flex; align-items: center; justify-content: space-between; gap: 8px; padding: 8px 8px 8px 12px; border-bottom: 1px solid var(--cizgi); }
.mo-sohbet-ust .dugme { min-width: 40px; min-height: 40px; }
.mo-mesajlar { flex: 1; min-height: 0; overflow-y: auto; overscroll-behavior: contain; padding: 10px 12px; display: flex; flex-direction: column; gap: 8px; }
.mo-m { max-width: 92%; padding: 7px 11px; border-radius: 14px; overflow-wrap: anywhere; }
.mo-m p { margin: 0; } .mo-m p + p { margin-top: .5em; }
.mo-m.kullanici { align-self: flex-end; background: var(--balon-ben); color: var(--balon-ben-metin); white-space: pre-wrap; }
.mo-m.asistan { align-self: flex-start; background: var(--yuzey-2); }
.mo-m.sistem { align-self: center; text-align: center; font-size: .82em; color: var(--soluk); padding: 0 8px; }
.mo-yaziyor { align-self: flex-start; font-size: .86em; color: var(--soluk); }
.mo-form { display: flex; gap: 8px; padding: 8px; border-top: 1px solid var(--cizgi); align-items: flex-end; }
.mo-form textarea { flex: 1; min-width: 0; resize: none; height: 44px; min-height: 44px; max-height: 120px; font-size: 16px; line-height: 1.4; }
.mo-form .dugme { min-height: 44px; }
.mo-salt { margin: 0; padding: 10px 12px; border-top: 1px solid var(--cizgi); font-size: .86em; color: var(--soluk); }

@media (min-width: 900px) {
  .mo-sohbet { position: static; flex: none; width: 320px; transform: none; visibility: visible; transition: none; }
  .mo-oyun.mo-acik .mo-sohbet { box-shadow: none; }
  .mo-perde, .mo-kenar, .mo-sohbet-dugme, .mo-sohbet-kapat { display: none !important; }
  .mo-alan { padding-top: 18px; --mo-genislik: clamp(360px, calc(100vh - 240px), 640px); }
}
`;

let nesil = 0;          // sekme her açılışta artar: eski ekranın geç gelen cevabı yenisine yazmasın
let kapanis = [];       // ekran kapanırken çalışacaklar (zamanlayıcı, pencere dinleyicileri)

function temizle() {
  for (const f of kapanis.splice(0)) { try { f(); } catch { /* kapanırken hata önemsiz */ } }
}

function dinle(hedef, olay, fn, secenek) {
  hedef.addEventListener(olay, fn, secenek);
  kapanis.push(() => hedef.removeEventListener(olay, fn, secenek));
}

const tarih = (iso) => new Date(iso).toLocaleString(YEREL, { day: "numeric", month: "long", hour: "2-digit", minute: "2-digit" });
const sonucAdi = (s) => (s.kazandin === null ? cev("Berabere") : s.kazandin ? cev("Kazandın") : cev("Kaybettin"));

function dizilim(fen) {
  const kareler = {};
  fen.split("/").forEach((sira, i) => {
    let d = 0;
    for (const c of sira) {
      if (c >= "1" && c <= "8") d += Number(c);
      else { kareler["abcdefgh"[d] + (8 - i)] = c; d++; }
    }
  });
  return kareler;
}

export default {
  async ac(kok, v) {
    temizle();
    const benim = ++nesil;
    const { el } = v;
    const [bolum, deger] = location.hash.slice(1).split("/").slice(1);
    const cagir = async (ad, girdi = {}) => {
      try { return JSON.parse(await v.arac(ad, girdi)); }
      catch (e) { throw new Error(String(e.message || e).replace(/^Hata:\s*/, "")); }
    };
    const govde = el("div", {});
    kok.append(el("style", {}, STIL), govde);
    const guncel = () => benim === nesil;
    const hata = (e) => {
      if (!guncel()) return;
      govde.replaceChildren(el("h2", {}, cev("Oyunlar")), el("div", { sinif: "kart" },
        el("p", { sinif: "hata-metni" }, e.message),
        el("p", { sinif: "soluk kucuk-yazi" }, cev("Mod açık ve paketi kurulu olmalı: Ayarlar → Modlar → Masa Oyunları (Onayla, gerekiyorsa Kur).")),
        el("a", { href: ADRES, sinif: "dugme" }, cev("Oyun listesine dön"))));
    };
    try {
      if (bolum === "oyun" && deger) await oyunEkrani({ kok, v, el, cagir, guncel, govde }, deger);
      else if (bolum === "tur" && deger) await turEkrani({ v, el, cagir, guncel, govde }, deger);
      else await listeEkrani({ el, cagir, guncel, govde });
    } catch (e) { kok.classList.remove("mo-tam"); hata(e); }
  },
  kapat() {
    nesil++;
    temizle();
    document.getElementById("icerik")?.classList.remove("mo-tam");
  },
};

// ---------------------------------------------------------------- oyun listesi
async function listeEkrani({ el, cagir, guncel, govde }) {
  govde.replaceChildren(el("h2", {}, cev("Oyunlar")), el("p", { sinif: "soluk" }, cev("Yükleniyor…")));
  const veri = await cagir("masa_listele");
  if (!guncel()) return;
  govde.replaceChildren(el("h2", {}, cev("Oyunlar")), el("div", { sinif: "mo-liste" },
    veri.turler.map((t) => el("a", { sinif: "mo-kart", href: `${ADRES}/tur/${t.kimlik}`, "data-tur": t.kimlik },
      el("span", { sinif: "mo-sim", "aria-hidden": "true" }, t.kimlik === "marseille" ? TAS.n + TAS.n : TAS.n),
      el("div", {}, el("strong", {}, sunucudan(t.baslik)), el("span", { sinif: "soluk kucuk-yazi" }, sunucudan(t.ozet)),
        t.devam ? el("span", {}, el("span", { sinif: "cip vurgu" }, cev`${t.devam} oyun devam ediyor`)) : null),
      t.yeni_mesaj ? el("span", { sinif: "mo-nokta", title: cev("Okunmamış mesaj") }) : null))));
}

// ---------------------------------------------------------------- bir oyunun sayfası: yeni oyun + geçmiş
async function turEkrani({ v, el, cagir, guncel, govde }, tur) {
  govde.replaceChildren(el("p", { sinif: "soluk" }, cev("Yükleniyor…")));
  const veri = await cagir("masa_listele", { tur });
  if (!guncel()) return;
  const t = veri.turler.find((x) => x.kimlik === tur);
  if (!t) { location.hash = ADRES; return; }
  let mesgul = false;
  const basla = async (renk) => {
    if (mesgul) return;
    mesgul = true;
    try {
      const d = await cagir("masa_yeni", { tur, renk });
      if (guncel()) location.hash = `${ADRES}/oyun/${d.kimlik}`;
    } catch (e) { v.bildir(e.message, true); }
    mesgul = false;
  };
  const renkler = el("div", { sinif: "mo-renkler", hidden: true },
    [["beyaz", cev("Beyaz"), TAS.k], ["siyah", cev("Siyah"), TAS.k], ["rastgele", cev("Rastgele"), "🎲"]].map(([r, ad, sim]) =>
      el("button", { type: "button", sinif: "dugme", "data-renk": r, onclick: () => basla(r) },
        el("span", { sinif: "mo-sim " + r, "aria-hidden": "true" }, sim), ad)));
  const satir = (o) => el("a", { sinif: "mo-kart", href: `${ADRES}/oyun/${o.kimlik}` },
    el("div", {},
      el("strong", {}, tarih(o.olusturma)),
      el("span", { sinif: "soluk kucuk-yazi" }, cev`Sen ${sunucudan(o.kullanici_rengi)} · ${o.tur_sayisi} tur`),
      el("span", {}, o.sonuc
        ? el("span", { sinif: "cip" }, `${sonucAdi(o.sonuc)} · ${sunucudan(o.sonuc.neden_metni)}`)
        : el("span", { sinif: "cip vurgu" }, cev`devam ediyor · ${o.sira_sende ? cev("sıra sende") : cev`sıra ${veri.asistan}`}`))),
    o.yeni_mesaj ? el("span", { sinif: "mo-nokta", title: cev("Okunmamış mesaj") }) : null);
  govde.replaceChildren(
    el("a", { href: ADRES, sinif: "mo-geri" }, cev("‹ Oyunlar")),
    el("h2", {}, sunucudan(t.baslik)),
    el("button", { type: "button", sinif: "dugme birincil mo-yeni-dugme", onclick: () => { renkler.hidden = !renkler.hidden; } }, cev("Yeni oyun")),
    renkler,
    el("h3", { style: "margin-top:20px" }, cev("Geçmiş")),
    veri.gecmis.length ? el("div", { sinif: "mo-liste" }, veri.gecmis.map(satir))
      : el("p", { sinif: "soluk" }, cev("Henüz oyun yok.")),
    el("details", { sinif: "mo-kurallar", style: "margin-top:18px; max-width:640px" }, el("summary", {}, cev("Kurallar")), sunucudan(t.kurallar)));
}

// ---------------------------------------------------------------- oyun ekranı
async function oyunEkrani({ kok, v, el, cagir, guncel, govde }, kimlik) {
  govde.replaceChildren(el("p", { sinif: "soluk", style: "padding:16px" }, cev("Yükleniyor…")));
  let durum = await cagir("masa_durum", { kimlik });
  if (!guncel()) return;

  const genis = window.matchMedia(GENIS_SORGU);
  let bak = null;            // gezilen hamle (null = güncel konum, -1 = başlangıç)
  let secili = null;
  let gonderiliyor = false;
  let surukle = null;
  let zaman = null;
  let okunuyor = 0;
  let sohbetImza = "", hamleImza = "";

  // --- iskelet
  const mesajlar = el("div", { sinif: "mo-mesajlar", "aria-live": "polite" });
  const girdi = el("textarea", { rows: "1", maxlength: "1000", placeholder: cev("Mesaj yaz…"), "aria-label": cev("Oyun sohbetine mesaj") });
  const gonderDugmesi = el("button", { type: "submit", sinif: "dugme birincil" }, cev("Gönder"));
  const form = el("form", { sinif: "mo-form" }, girdi, gonderDugmesi);
  const salt = el("p", { sinif: "mo-salt" }, cev("Oyun bitti; sohbet yalnızca okunur."));
  const sohbet = el("aside", { sinif: "mo-sohbet", "aria-label": cev("Oyun sohbeti") },
    el("div", { sinif: "mo-sohbet-ust" }, el("strong", {}, cev("Oyun sohbeti")),
      el("button", { type: "button", sinif: "dugme hayalet mo-sohbet-kapat", "aria-label": cev("Sohbeti kapat"), onclick: () => cekmece(false) }, "✕")),
    mesajlar, form, salt);
  const perde = el("div", { sinif: "mo-perde", onclick: () => cekmece(false) });
  const kenar = el("button", { type: "button", sinif: "mo-kenar", "aria-label": cev("Yeni mesaj: sohbeti aç"), onclick: () => cekmece(true), hidden: true },
    el("span", { sinif: "mo-nokta" }));
  const dugmeNokta = el("span", { sinif: "mo-nokta", hidden: true });
  const altBaslik = el("span", { sinif: "soluk kucuk-yazi" });
  const ust = el("header", { sinif: "mo-ust" },
    el("a", { sinif: "mo-geri", href: `${ADRES}/tur/${durum.tur}`, "aria-label": cev("Geri") }, "‹"),
    el("div", { sinif: "mo-baslik" }, el("strong", {}, sunucudan(durum.baslik)), altBaslik),
    el("button", { type: "button", sinif: "dugme mo-sohbet-dugme", onclick: () => cekmece(true) }, cev("💬 Sohbet"), dugmeNokta));
  const durumSatiri = el("div", { sinif: "mo-durum", "aria-live": "polite" });
  const teklifCubugu = el("div", { sinif: "mo-cubuk", hidden: true });
  const hataCubugu = el("div", { sinif: "mo-cubuk mo-sorun", hidden: true, role: "alert" });
  const tahta = el("div", { sinif: "mo-tahta", role: "group", "aria-label": cev("Satranç tahtası") });
  const terfi = el("div", { sinif: "mo-terfi", hidden: true });
  const gezginDugmesi = (ad, sim, fn) => el("button", { type: "button", sinif: "dugme", "aria-label": ad, title: ad, onclick: fn }, sim);
  const ilk = gezginDugmesi(cev("Başa"), "⏮︎", () => git(-1));
  const onceki = gezginDugmesi(cev("Önceki hamle"), "◀︎", () => git((bak ?? durum.hamleler.length - 1) - 1));
  const sonraki = gezginDugmesi(cev("Sonraki hamle"), "▶︎", () => git((bak ?? durum.hamleler.length - 1) + 1));
  const sona = gezginDugmesi(cev("Güncel konum"), "⏭︎", () => git(null));
  const gezgin = el("div", { sinif: "mo-gezgin" }, ilk, onceki, sonraki, sona);
  const hamleler = el("div", { sinif: "mo-hamleler", "aria-label": cev("Hamleler") });
  const eylemler = el("div", { sinif: "mo-eylemler" });
  const kurallar = el("details", { sinif: "mo-kurallar" }, el("summary", {}, cev("Kurallar")), sunucudan(durum.kurallar));
  const alan = el("section", { sinif: "mo-alan" }, ust, durumSatiri, teklifCubugu, hataCubugu,
    el("div", { sinif: "mo-tahta-sar" }, tahta, terfi), gezgin, hamleler, eylemler, kurallar);
  const oyun = el("div", { sinif: "mo-oyun" }, sohbet, perde, kenar, alan);
  kok.classList.add("mo-tam");
  govde.style.display = "contents";
  govde.replaceChildren(oyun);

  const sohbetGorunur = () => genis.matches || oyun.classList.contains("mo-acik");
  const canli = () => bak === null;
  const oynayabilir = () => canli() && durum.sira_sende && !durum.sonuc && !gonderiliyor;
  const yasalMi = (kaynak, hedef) => durum.yasal.some((h) => h.kaynak === kaynak && h.hedef === hedef);

  function cekmece(ac) {
    oyun.classList.toggle("mo-acik", ac);
    if (!ac) girdi.blur();
    okunduDenetle();
    if (ac) requestAnimationFrame(() => { mesajlar.scrollTop = mesajlar.scrollHeight; });
  }

  function git(yer) {
    const n = durum.hamleler.length;
    bak = yer === null || yer >= n - 1 ? null : Math.max(-1, yer);
    secili = null;
    terfi.hidden = true;
    ciz();
  }

  // --- tahta
  const kareler = {};
  const yon = durum.kullanici_rengi === "beyaz";
  for (let s = 0; s < 8; s++) {
    for (let d = 0; d < 8; d++) {
      const dikey = yon ? d : 7 - d;
      const sira = yon ? 7 - s : s;
      const ad = "abcdefgh"[dikey] + (sira + 1);
      const tas = el("span", { sinif: "mo-tas" });
      const kare = el("div", { sinif: "mo-kare" + ((dikey + sira) % 2 === 0 ? " koyu" : ""), "data-kare": ad },
        d === 0 ? el("span", { sinif: "mo-koor sira" }, String(sira + 1)) : null,
        s === 7 ? el("span", { sinif: "mo-koor dikey" }, "abcdefgh"[dikey]) : null, tas);
      kareler[ad] = { kare, tas };
      tahta.append(kare);
    }
  }

  function tahtayiCiz() {
    const n = durum.hamleler.length;
    const hamle = canli() ? durum.hamleler[n - 1] : durum.hamleler[bak];
    const fen = canli() ? durum.tahta : bak < 0 ? durum.baslangic_tahtasi : durum.hamleler[bak].tahta;
    const taslar = dizilim(fen);
    const son = new Set();
    // güncel konumda son turun bütün hamleleri (Marseille'de iki), geçmişte yalnızca gezilen hamle
    for (const h of canli() ? durum.hamleler.filter((x) => hamle && x.tur === hamle.tur) : hamle ? [hamle] : []) {
      son.add(h.uci.slice(0, 2)); son.add(h.uci.slice(2, 4));
    }
    const hedefler = new Set(oynayabilir() && secili ? durum.yasal.filter((h) => h.kaynak === secili).map((h) => h.hedef) : []);
    for (const [ad, { kare, tas }] of Object.entries(kareler)) {
      const p = taslar[ad];
      tas.textContent = p ? TAS[p.toLowerCase()] : "";
      tas.className = "mo-tas" + (p ? (p === p.toUpperCase() ? " beyaz" : " siyah") : "");
      if (p) kare.setAttribute("data-tas", p); else kare.removeAttribute("data-tas");
      kare.setAttribute("aria-label", ad + (p ? ` ${p === p.toUpperCase() ? "beyaz" : "siyah"} ${TAS_ADI[p.toLowerCase()]}` : ""));
      kare.classList.toggle("son", son.has(ad));
      kare.classList.toggle("secili", ad === secili && oynayabilir());
      kare.classList.toggle("hedef", hedefler.has(ad));
      kare.classList.toggle("dolu", !!p);
      kare.classList.toggle("sah", hamle?.sah === ad);
    }
  }

  async function hamleGonder(uci) {
    if (gonderiliyor) return;
    gonderiliyor = true;
    secili = null;
    ciz();
    try { uygula(await cagir("masa_hamle", { kimlik, hamle: uci, adet: durum.hamleler.length })); }
    catch (e) { v.bildir(e.message, true); }
    gonderiliyor = false;
    if (!guncel()) return;
    ciz();
    yokla(300);
  }

  function hamleYap(kaynak, hedef) {
    const adaylar = durum.yasal.filter((h) => h.kaynak === kaynak && h.hedef === hedef);
    if (!adaylar.length) return;
    if (adaylar.length === 1) { hamleGonder(adaylar[0].uci); return; }
    const renk = durum.kullanici_rengi;
    terfi.replaceChildren(el("div", { sinif: "mo-terfi-kutu" },
      ["q", "r", "b", "n"].map((t) => el("button", { type: "button", sinif: "mo-tas-sec", "data-terfi": t, "aria-label": TAS_ADI[t],
        onclick: () => { terfi.hidden = true; hamleGonder(adaylar.find((h) => h.terfi === t).uci); } },
      el("span", { sinif: "mo-hayalet " + renk, style: "position:static; transform:none" }, TAS[t]))),
      el("button", { type: "button", sinif: "dugme", onclick: () => { terfi.hidden = true; secili = null; ciz(); } }, cev("Vazgeç"))));
    terfi.hidden = false;
  }

  function surukleBitir() {
    surukle?.hayalet?.remove();
    surukle = null;
  }
  kapanis.push(surukleBitir);

  tahta.addEventListener("pointerdown", (e) => {
    if (!oynayabilir() || e.button > 0 || surukle) return;
    const ad = e.target.closest(".mo-kare")?.dataset.kare;
    if (!ad) return;
    e.preventDefault();
    if (secili && secili !== ad && yasalMi(secili, ad)) { const k = secili; secili = null; tahtayiCiz(); hamleYap(k, ad); return; }
    if (!durum.yasal.some((h) => h.kaynak === ad)) { secili = null; tahtayiCiz(); return; }
    surukle = { ad, x: e.clientX, y: e.clientY, onceden: secili === ad, hayalet: null, no: e.pointerId };
    secili = ad;
    tahtayiCiz();
  });
  dinle(window, "pointermove", (e) => {
    if (!surukle || e.pointerId !== surukle.no) return;
    if (!surukle.hayalet) {
      if (Math.hypot(e.clientX - surukle.x, e.clientY - surukle.y) < 8) return;
      const tas = kareler[surukle.ad].tas;
      surukle.hayalet = el("span", { sinif: "mo-hayalet " + (tas.classList.contains("beyaz") ? "beyaz" : "siyah"),
        style: `font-size:${tahta.clientWidth / 7}px` }, tas.textContent);
      document.body.append(surukle.hayalet);
    }
    surukle.hayalet.style.left = e.clientX + "px";
    surukle.hayalet.style.top = e.clientY + "px";
  });
  dinle(window, "pointerup", (e) => {
    if (!surukle || e.pointerId !== surukle.no) return;
    const s = surukle;
    surukleBitir();
    if (s.hayalet) {
      const hedef = document.elementFromPoint(e.clientX, e.clientY)?.closest(".mo-kare")?.dataset.kare;
      if (hedef && oynayabilir() && yasalMi(s.ad, hedef)) { secili = null; tahtayiCiz(); hamleYap(s.ad, hedef); }
    } else if (s.onceden) { secili = null; tahtayiCiz(); }
  });
  dinle(window, "pointercancel", (e) => { if (surukle && e.pointerId === surukle.no) surukleBitir(); });

  // --- sohbet
  function sohbetiCiz() {
    const yaziyor = durum.dusunuyor && durum.sohbet.at(-1)?.kim === "kullanici";
    const imza = `${durum.sohbet.at(-1)?.no || 0}:${yaziyor}`;
    if (imza !== sohbetImza) {
      const altta = !sohbetImza || mesajlar.scrollHeight - mesajlar.scrollTop - mesajlar.clientHeight < 80;
      sohbetImza = imza;
      mesajlar.replaceChildren(...durum.sohbet.map((m) => el("div", { sinif: "mo-m " + m.kim },
        m.kim === "asistan" ? v.markdown(m.metin) : m.metin)));
      if (!durum.sohbet.length) mesajlar.append(el("p", { sinif: "soluk kucuk-yazi" },
        durum.sonuc ? cev("Bu oyunda yazışılmadı.") : cev`${durum.asistan} ile bu oyuna özel sohbet. Ana sohbete karışmaz.`));
      if (yaziyor) mesajlar.append(el("div", { sinif: "mo-yaziyor" }, cev`${durum.asistan} yazıyor…`));
      if (altta || durum.sohbet.at(-1)?.kim === "kullanici") mesajlar.scrollTop = mesajlar.scrollHeight;
    }
    form.hidden = !!durum.sonuc;
    salt.hidden = !durum.sonuc;
  }

  function okunduDenetle() {
    const son = Math.max(0, ...durum.sohbet.filter((m) => m.kim === "asistan").map((m) => m.no));
    const yeni = son > durum.okunan;
    const gorunur = sohbetGorunur() && !document.hidden;
    dugmeNokta.hidden = !yeni || gorunur;
    kenar.hidden = !yeni || gorunur;
    if (yeni && gorunur && son > okunuyor) {
      okunuyor = son;
      durum.okunan = son;
      cagir("masa_okundu", { kimlik, no: son }).catch(() => { okunuyor = 0; });
    }
  }

  const boyutla = () => {  // yazdıkça uzar (en fazla CSS'teki sınır kadar)
    girdi.style.height = "44px";
    if (girdi.value) girdi.style.height = girdi.scrollHeight + 2 + "px";
  };
  girdi.addEventListener("input", boyutla);

  form.addEventListener("submit", async (e) => {
    e.preventDefault();
    const metin = girdi.value.trim();
    if (!metin || gonderDugmesi.disabled) return;
    gonderDugmesi.disabled = true;
    try {
      const yeni = await cagir("masa_mesaj", { kimlik, metin });
      girdi.value = "";
      boyutla();
      uygula(yeni);
      yokla(1200);
    } catch (err) { v.bildir(err.message, true); }
    gonderDugmesi.disabled = false;
  });
  girdi.addEventListener("keydown", (e) => {
    if (e.key === "Enter" && !e.shiftKey && !e.isComposing) { e.preventDefault(); form.requestSubmit(); }
  });

  // --- durum, çubuklar, hamle listesi
  async function eylem(ad, girdiler = {}) {
    try { uygula(await cagir(ad, { kimlik, ...girdiler })); yokla(800); }
    catch (e) { v.bildir(e.message, true); }
  }

  function durumuCiz() {
    const n = durum.hamleler.length;
    const s = durum.sonuc;
    altBaslik.textContent = cev`Sen ${sunucudan(durum.kullanici_rengi)} · rakip ${durum.asistan}`;
    let metin;
    if (!canli()) metin = bak < 0 ? cev("Başlangıç konumu") : cev`Hamle ${bak + 1}/${n}: ${durum.hamleler[bak].san}`;
    else if (s) metin = `${sonucAdi(s)} · ${sunucudan(s.neden_metni)}`;
    else if (durum.sira_sende) {
      metin = cev("Sıra sende");
      if (durum.tur_uzunlugu === 2) metin += durum.yapilan ? cev(" · ikinci hamleni yap") : cev(" · bu turda 2 hamle");
    } else metin = durum.dusunuyor ? cev`${durum.asistan} düşünüyor…` : cev`Sıra: ${durum.asistan}`;
    if (canli() && !s && durum.hamleler[n - 1]?.sah) metin += cev(" · Şah!");
    durumSatiri.replaceChildren(el("span", {}, metin),
      canli() ? "" : el("button", { type: "button", sinif: "dugme kucuk", onclick: () => git(null) }, cev("Güncele dön")));
    durumSatiri.classList.toggle("mo-bekliyor", canli() && !s && !durum.sira_sende && durum.dusunuyor);

    const teklif = s ? null : durum.teklif;
    teklifCubugu.hidden = !teklif;
    if (teklifCubugu.dataset.teklif !== String(teklif)) {
      teklifCubugu.dataset.teklif = String(teklif);
      teklifCubugu.replaceChildren(...(teklif === "asistan" ? [
        el("span", {}, cev`${durum.asistan} beraberlik teklif ediyor.`),
        el("button", { type: "button", sinif: "dugme birincil", "data-eylem": "kabul", onclick: () => eylem("masa_beraberlik", { eylem: "kabul" }) }, cev("Kabul et")),
        el("button", { type: "button", sinif: "dugme", "data-eylem": "ret", onclick: () => eylem("masa_beraberlik", { eylem: "ret" }) }, cev("Reddet"))]
        : [el("span", {}, cev("Beraberlik teklifin iletildi, cevap bekleniyor."))]));
    }
    hataCubugu.hidden = !durum.hata;
    if (hataCubugu.dataset.hata !== String(durum.hata)) {
      hataCubugu.dataset.hata = String(durum.hata);
      hataCubugu.replaceChildren(el("span", {}, sunucudan(durum.hata) || ""),
        el("button", { type: "button", sinif: "dugme", "data-eylem": "tekrar", onclick: () => eylem("masa_tekrar") }, cev("Tekrar dene")));
    }

    const imza = `${!!s}:${durum.teklif}`;
    if (eylemler.dataset.imza !== imza) {
      eylemler.dataset.imza = imza;
      eylemler.replaceChildren(...(s
        ? [el("a", { href: `${ADRES}/tur/${durum.tur}`, sinif: "dugme" }, cev("Yeni oyun / geçmiş"))]
        : [el("button", { type: "button", sinif: "dugme", "data-eylem": "teklif", disabled: !!durum.teklif,
          onclick: () => eylem("masa_beraberlik", { eylem: "teklif" }) }, cev("½ Beraberlik teklif et")),
        el("button", { type: "button", sinif: "dugme tehlike", "data-eylem": "pes",
          onclick: () => window.confirm(cev("Pes etmek istediğine emin misin?")) && eylem("masa_pes") }, cev("🏳 Pes et"))]));
    }
    ilk.disabled = onceki.disabled = !n || bak === -1;
    sonraki.disabled = sona.disabled = canli();
  }

  function hamleleriCiz() {
    const n = durum.hamleler.length;
    const imza = `${n}:${bak}`;
    if (imza === hamleImza) return;
    hamleImza = imza;
    const turlar = [];
    durum.hamleler.forEach((h, i) => {
      if (turlar.at(-1)?.tur !== h.tur) turlar.push({ tur: h.tur, hamleler: [] });
      turlar.at(-1).hamleler.push([h, i]);
    });
    const etkin = bak ?? n - 1;
    hamleler.replaceChildren(...turlar.map((t) => el("div", { sinif: "mo-tur" },
      el("b", {}, `${Math.ceil(t.tur / 2)}${t.tur % 2 ? "." : "…"}`),
      t.hamleler.map(([h, i]) => el("button", { type: "button", sinif: i === etkin ? "etkin" : "", onclick: () => git(i) }, h.san)))));
    hamleler.hidden = !n;
    requestAnimationFrame(() => {  // yalnızca şeridi kaydır (sayfayı oynatma)
      const d = hamleler.querySelector(".etkin");
      if (!d) { hamleler.scrollLeft = 0; return; }
      const r = d.getBoundingClientRect(), k = hamleler.getBoundingClientRect();
      if (r.left < k.left || r.right > k.right) hamleler.scrollLeft += r.left - k.left - k.width / 2;
    });
  }

  function ciz() {
    if (!guncel()) return;
    tahtayiCiz();
    durumuCiz();
    hamleleriCiz();
    sohbetiCiz();
    okunduDenetle();
  }

  function uygula(yeni) {
    if (!guncel() || yeni.degisim < durum.degisim) return;  // geç gelen eski cevap
    const degisti = yeni.hamleler.length !== durum.hamleler.length || !!yeni.sonuc !== !!durum.sonuc;
    yeni.okunan = Math.max(yeni.okunan, okunuyor);
    durum = yeni;
    if (degisti) { secili = null; terfi.hidden = true; surukleBitir(); }
    ciz();
  }

  // --- yoklama: asistan düşünürken sık, beklerken seyrek; bitmiş oyunda durur
  function yokla(sonra) {
    clearTimeout(zaman);
    if (!guncel()) return;
    const ms = sonra ?? (durum.dusunuyor ? 1500 : 8000);
    if (sonra === undefined && durum.sonuc) return;
    zaman = setTimeout(async () => {
      if (!document.hidden && !gonderiliyor) {
        try { uygula(await cagir("masa_durum", { kimlik })); }
        catch { /* bağlantı kopuk: sonraki yoklamada */ }
      }
      yokla();
    }, ms);
  }
  kapanis.push(() => clearTimeout(zaman));
  dinle(document, "visibilitychange", () => { if (!document.hidden) { okunduDenetle(); yokla(100); } });
  dinle(genis, "change", () => { oyun.classList.remove("mo-acik"); okunduDenetle(); });

  // --- sağa/sola kaydırma: yalnızca yatay baskın hareket; tahtada, yazı alanında ve hamle şeridinde başlayan sayılmaz
  let dokunus = null;
  oyun.addEventListener("touchstart", (e) => {
    dokunus = null;
    if (genis.matches || e.touches.length !== 1 || e.target.closest(".mo-tahta-sar, textarea, input, .mo-hamleler")) return;
    dokunus = { x: e.touches[0].clientX, y: e.touches[0].clientY };
  }, { passive: true });
  oyun.addEventListener("touchend", (e) => {
    if (!dokunus || !e.changedTouches.length) return;
    const dx = e.changedTouches[0].clientX - dokunus.x;
    const dy = e.changedTouches[0].clientY - dokunus.y;
    dokunus = null;
    if (Math.abs(dx) < 60 || Math.abs(dx) < 1.6 * Math.abs(dy)) return;
    const acik = oyun.classList.contains("mo-acik");
    if (dx > 0 && !acik) cekmece(true);
    else if (dx < 0 && acik) cekmece(false);
  }, { passive: true });
  oyun.addEventListener("touchcancel", () => { dokunus = null; }, { passive: true });

  dinle(document, "keydown", (e) => {
    if (e.key === "Escape") { cekmece(false); return; }
    if (e.target.closest?.("input, textarea, select")) return;
    if (e.key === "ArrowLeft") onceki.click();
    else if (e.key === "ArrowRight") sonraki.click();
  });

  ciz();
  yokla();
}
