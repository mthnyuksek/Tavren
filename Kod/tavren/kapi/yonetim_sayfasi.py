"""Yönetim panelinin sayfası: HTML, stil ve betik. Sunucu tarafı `yonetim.py`de.

Ekranlar adresin # kısmından seçilir: kasalar, kasa/<anahtar>, yeni, ekle, ayarlar. Sayfa DOM ile kurulur (innerHTML yok);
CSP satır içi stil ve betiğe izin vermez. Ekrandaki her metin cev() / sunucudan() içinden geçer (kapi/diller/).
"""

SAYFA = """<!doctype html><html lang="tr"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><meta name="robots" content="noindex">
<meta name="referrer" content="no-referrer">
<meta name="csrf" content="{{CSRF}}"><title>Tavren · Yönetim paneli</title>
<link rel="icon" type="image/png" sizes="192x192" href="/ikon-192.png?v=2">
<link rel="stylesheet" href="/yonetim.css"><script type="module" src="/yonetim.js"></script></head>
<body class="{{SINIF}}"><div id="kok"></div><dialog id="dlg" aria-labelledby="dlg-b"></dialog><div id="ms" role="status"></div>
</body></html>"""

STIL = """:root{--zemin:#f3f4f8;--yuzey:#fff;--ic:#f6f7fa;--metin:#0c1433;--soluk:#5b6480;--cizgi:#dfe2eb;--cizgi2:#c3c9d9;
--ana:#0c1a4b;--ana-y:#fff;--kehribar:#ffa91f;--goz:#0c1433;--agiz:#0c1433;--iyi:#1b7441;--kotu:#b3261e;--kotu-z:#fdeeec;--uyari:#8a5200;--uyari-z:#fff5e0;--kapali:#c9cedb;--topuz:#fff;--golge:0 18px 50px #0c143333;color-scheme:light}
@media (prefers-color-scheme:dark){:root{--zemin:#080d20;--yuzey:#111831;--ic:#182040;--metin:#eceffa;--soluk:#a0a9c6;--cizgi:#242d4e;--cizgi2:#3a456d;
--ana:#ffb133;--ana-y:#0c1433;--agiz:#eceffa;--iyi:#6fd699;--kotu:#ff958c;--kotu-z:#351a26;--uyari:#ffc56b;--uyari-z:#2e2618;--kapali:#424c70;--topuz:#0c1433;--golge:0 18px 50px #000a;color-scheme:dark}}
*{box-sizing:border-box}[hidden]{display:none!important}
body{margin:0;background:var(--zemin);color:var(--metin);font:15px/1.5 "Segoe UI Variable Text","Segoe UI",system-ui,-apple-system,sans-serif}
h1,h2,h3,p{margin:0}h1{font-size:1.65rem;line-height:1.2;font-weight:650;letter-spacing:-.02em;overflow-wrap:anywhere;outline:none}
h2{font-size:1.05rem;font-weight:650;overflow-wrap:anywhere}h3{font-size:.95rem;font-weight:600}
.soluk{color:var(--soluk)}.kucuk{font-size:.87rem}.yol{overflow-wrap:anywhere}.blok{display:block}
a{color:inherit}:focus-visible{outline:2px solid var(--kehribar);outline-offset:2px}
button,input,select{font:inherit;color:inherit}
.d{display:inline-flex;align-items:center;justify-content:center;gap:.4rem;min-height:2.4rem;padding:.4rem .95rem;border:1px solid var(--cizgi2);border-radius:9px;background:var(--yuzey);cursor:pointer;font-weight:550;text-decoration:none}
.d:hover:not(:disabled){background:var(--ic)}.d:disabled{opacity:.5;cursor:default}
.d.ana{background:var(--ana);border-color:var(--ana);color:var(--ana-y)}.d.ana:hover:not(:disabled){background:var(--ana);filter:brightness(1.12)}
.d.kotu{color:var(--kotu)}.d.kotu-dolu{background:#b3261e;border-color:#b3261e;color:#fff}.d.kotu-dolu:hover:not(:disabled){background:#9c1f18}
.d.duz{border-color:transparent;background:none;padding-inline:.6rem}.d.duz:hover:not(:disabled){background:var(--ic)}
input:not([type=checkbox]),select{width:100%;min-height:2.5rem;padding:.4rem .7rem;border:1px solid var(--cizgi2);border-radius:9px;background:var(--yuzey)}
input[type=checkbox]{width:1.1rem;height:1.1rem;flex:none;margin:.2rem 0 0;accent-color:var(--ana)}
input[aria-invalid=true]{border-color:var(--kotu)!important}
header{background:var(--yuzey);border-bottom:1px solid var(--cizgi)}
.ust{max-width:47rem;margin:auto;padding:0 1.25rem;display:flex;align-items:center;gap:1.6rem;height:3.9rem}
.marka{display:flex;align-items:center;gap:.6rem;font-weight:650;text-decoration:none}.marka img{width:1.9rem;height:1.9rem;border-radius:8px}
nav{display:flex;gap:.3rem;align-self:stretch}
nav a{display:flex;align-items:center;padding:0 .8rem;text-decoration:none;color:var(--soluk);font-weight:550;border-bottom:3px solid transparent;border-top:3px solid transparent}
nav a:hover{color:var(--metin)}nav a[aria-current]{color:var(--metin);border-bottom-color:var(--kehribar)}
main{max-width:47rem;margin:auto;padding:2rem 1.25rem 6rem}
.bas{display:flex;align-items:center;gap:1rem;margin-bottom:1.3rem}.bas>.bilgi{flex:1;min-width:0}
.geri{display:inline-flex;gap:.35rem;color:var(--soluk);text-decoration:none;margin-bottom:.9rem;font-weight:550}.geri:hover{color:var(--metin)}
.liste{list-style:none;margin:0;padding:0;background:var(--yuzey);border:1px solid var(--cizgi);border-radius:14px;overflow:hidden}
.liste li{position:relative;display:flex;align-items:center;gap:1rem;padding:1rem 1.15rem}
.liste li+li{border-top:1px solid var(--cizgi)}.liste li:hover{background:var(--ic)}
.liste .bilgi{flex:1;min-width:0}.liste a.ad{font-size:1.06rem;font-weight:620;text-decoration:none;overflow-wrap:anywhere}
.liste a.ad::after{content:"";position:absolute;inset:0}.liste a.ad:focus-visible{outline:none}.liste li:has(a.ad:focus-visible){outline:2px solid var(--kehribar);outline-offset:-2px}
.liste .d,.liste .cip{position:relative;z-index:1}.liste .d{min-width:5rem}
.alt{display:flex;flex-wrap:wrap;gap:0 .9rem;color:var(--soluk);font-size:.9rem}
.dr-calisiyor{color:var(--iyi);font-weight:600}.dr-hata{color:var(--kotu);font-weight:600}.dr-basliyor{color:var(--uyari);font-weight:600}
.yuz{flex:none;width:2.7rem;height:2.7rem;display:block}.yuz .g{fill:var(--kehribar)}.yuz .e{fill:var(--goz)}.yuz .k{stroke-width:2.6;stroke-linecap:round;fill:none}
.yuz.kapali .g{fill:var(--kapali)}.yuz.kapali .k{stroke:var(--agiz)}
.yuz.hata .g{fill:none;stroke:var(--kotu);stroke-width:2.6}.yuz.hata .k{stroke:var(--kotu)}
@media (prefers-reduced-motion:no-preference){.yuz.basliyor{animation:n 1s ease-in-out infinite alternate}@keyframes n{to{opacity:.45}}}
section{background:var(--yuzey);border:1px solid var(--cizgi);border-radius:14px;margin-top:1.1rem}
section>.sb{padding:1.05rem 1.2rem .2rem}section>.sb p{color:var(--soluk);font-size:.9rem;margin-top:.15rem;overflow-wrap:anywhere}
.ic{padding:.8rem 1.2rem 1.15rem}.ic.tek{padding-top:1.15rem}
.sat{display:flex;align-items:center;gap:.6rem 1rem;padding:.8rem 1.2rem}.sat+.sat,.duz-ed+.sat,.sat+details{border-top:1px solid var(--cizgi)}
.sat>div:first-child{flex:1;min-width:0}.sat .e{font-weight:550}.sat .a{color:var(--soluk);font-size:.88rem;overflow-wrap:anywhere}
.sat .sag{display:flex;gap:.5rem;align-items:center;flex-wrap:wrap;justify-content:flex-end}.sat select{width:11rem}
.duz-ed{padding:.2rem 1.2rem 1.1rem}.form{display:grid;gap:.9rem}.iki{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(14rem,100%),1fr));gap:.9rem}
.al>span:first-child{display:block;font-weight:550;margin-bottom:.25rem}.al small{display:block;color:var(--soluk);margin-top:.25rem;font-size:.84rem}
form:not(.form)>.hata-y{margin-bottom:.7rem}.hata-y{color:var(--kotu);font-size:.88rem;overflow-wrap:anywhere}.dg{display:flex;flex-wrap:wrap;gap:.5rem}.ust-b{margin-top:1.1rem}
.sec{display:flex;gap:.7rem;align-items:flex-start;padding:.45rem 0;cursor:pointer}.sec small{display:block;color:var(--soluk);font-size:.86rem}
fieldset{border:0;margin:0;padding:0 0 0 1.8rem;min-width:0}legend{padding:0;color:var(--soluk);font-size:.87rem}
input.anahtar{appearance:none;width:2.7rem;height:1.55rem;border-radius:99px;background:var(--cizgi2);position:relative;cursor:pointer;margin:0;transition:background .15s}
.anahtar::after{content:"";position:absolute;width:1.15rem;height:1.15rem;border-radius:50%;background:#fff;top:.2rem;left:.2rem;transition:left .15s}
.anahtar:checked{background:var(--iyi)}.anahtar:checked::after{left:1.35rem;background:var(--topuz)}
.not{padding:.8rem 1rem;border-radius:11px;background:var(--uyari-z);color:var(--metin);margin-top:1.1rem;display:flex;flex-wrap:wrap;gap:.5rem 1rem;align-items:center}.not>div:first-child{flex:1 1 16rem;min-width:0;overflow-wrap:anywhere}
.not.k{background:var(--kotu-z)}.not.n{background:var(--ic);border:1px solid var(--cizgi)}section>.not{margin:.8rem 1.2rem 0}
details>summary{cursor:pointer;padding:.85rem 1.2rem;font-weight:550}details>summary:hover{background:var(--ic)}section>details:last-child>summary{border-radius:0 0 14px 14px}
details>ul.sabit{margin:0;padding:.2rem 1.2rem 1.15rem 2.3rem;color:var(--soluk);font-size:.87rem}
.bos{text-align:center;padding:3.2rem 1.5rem;background:var(--yuzey);border:1px solid var(--cizgi);border-radius:14px}.bos .yuz{width:5rem;height:5rem;margin:0 auto 1rem}.bos p{max-width:29rem;margin:.5rem auto 1.4rem;color:var(--soluk)}.bos .dg{justify-content:center}
.iz{list-style:none;margin:0 0 .7rem;padding:0}.iz li{padding:.12rem 0}.iz .v{color:var(--iyi)}.iz .y{color:var(--kotu)}
.oneri{display:block;width:100%;text-align:left;border:0;background:none;padding:.6rem 1.2rem;cursor:pointer;overflow-wrap:anywhere}.oneri+.oneri{border-top:1px solid var(--cizgi)}.oneri:hover{background:var(--ic)}.oneri:last-child{border-radius:0 0 14px 14px}
.ayr{display:grid;grid-template-columns:1fr 12rem;gap:.3rem 1.2rem;padding:.85rem 1.2rem;align-items:center}.ayr+.ayr{border-top:1px solid var(--cizgi)}.ayr .e{font-weight:550}.ayr .a{color:var(--soluk);font-size:.88rem;overflow-wrap:anywhere}
.ayr .bir{display:flex;align-items:center;gap:.5rem;color:var(--soluk);font-size:.88rem}.ayr .bir input{color:var(--metin);flex:1;min-width:0;width:0}.ayr .bir>span{width:4.4rem;flex:none}
.kaydet{position:sticky;bottom:1rem;margin-top:1.1rem;display:flex;flex-wrap:wrap;align-items:center;gap:.6rem;padding:.7rem .8rem .7rem 1.1rem;background:var(--yuzey);border:1px solid var(--cizgi2);border-radius:12px;box-shadow:var(--golge)}.kaydet span{flex:1 1 12rem}
dialog{border:1px solid var(--cizgi);border-radius:16px;background:var(--yuzey);color:var(--metin);padding:1.4rem;width:min(32rem,calc(100vw - 1.5rem));max-height:calc(100dvh - 2rem);overflow:auto;box-shadow:var(--golge)}dialog::backdrop{background:#060a1c99}
dialog.genis{width:min(46rem,calc(100vw - 1.5rem))}dialog .govde{margin-top:.6rem;display:grid;gap:.6rem}dialog .son{display:flex;justify-content:flex-end;gap:.5rem;flex-wrap:wrap;margin-top:1.2rem}
pre{margin:.3rem 0 .4rem;padding:.8rem;background:var(--ic);border-radius:9px;white-space:pre-wrap;overflow-wrap:anywhere;font:.8rem/1.55 "Cascadia Mono",Consolas,monospace}
#ms{position:fixed;inset:auto 1rem 1.2rem;display:flex;justify-content:center;pointer-events:none;z-index:9}#ms div{background:var(--metin);color:var(--zemin);padding:.65rem 1.1rem;border-radius:11px;box-shadow:var(--golge);max-width:36rem;overflow-wrap:anywhere}#ms div.hata{background:#b3261e;color:#fff}
.cip{font-size:.75rem;font-weight:600;border:1px solid var(--cizgi2);border-radius:99px;padding:.05rem .55rem;color:var(--soluk)}
@media(max-width:36rem){.ust{gap:.7rem;padding:0 .8rem}.marka span{display:none}main{padding:1.3rem .8rem 5rem}.liste li{padding:.9rem;gap:.8rem}.yuz{width:2.3rem;height:2.3rem}.liste .d{min-width:4rem}
.sat{flex-wrap:wrap}.sat:not(.yan)>div:first-child{flex-basis:100%}.sat .sag{justify-content:flex-start}.ayr{grid-template-columns:1fr}.bas{flex-wrap:wrap}.bas.kb>.bilgi{flex-basis:calc(100% - 3.5rem)}input,select{font-size:16px!important}}
"""

BETIK = r"""import { cev, sunucudan, DILLER, secilenDil, dilSec } from "/js/dil.js";
const csrf = document.querySelector("meta[name=csrf]").content;
const UZAK = document.body.classList.contains("uzak");
const $ = (s, k = document) => k.querySelector(s);

// ---------- küçük parçalar
function el(etiket, ozellik = {}, ...cocuklar) {
  const e = document.createElement(etiket);
  for (const [k, v] of Object.entries(ozellik)) {
    if (v == null || v === false) continue;
    if (k.startsWith("on")) e.addEventListener(k.slice(2), v);
    else if (k === "sinif") e.className = v;
    else e.setAttribute(k, v === true ? "" : v);
  }
  for (const c of cocuklar.flat(3)) if (c != null && c !== false && c !== "") e.append(c);
  return e;
}
function yuz(durum) {
  const svg = (ad, ozellik) => {
    const e = document.createElementNS("http://www.w3.org/2000/svg", ad);
    for (const [k, v] of Object.entries(ozellik)) e.setAttribute(k, v);
    return e;
  };
  const s = svg("svg", { class: `yuz ${durum}`, viewBox: "0 0 48 48", "aria-hidden": "true" });
  s.append(svg("path", { class: "g", d: "M24 7C13 7 5 13.7 5 22.5c0 5 2.6 9.2 6.8 12-.3 2.4-1.6 4.7-3.5 6.3 4.2.2 8-1.2 10.7-3.7 1.6.3 3.3.4 5 .4 11 0 19-6.5 19-15S35 7 24 7z" }));
  if (durum === "calisiyor" || durum === "basliyor") for (const cx of [18, 30]) s.append(svg("ellipse", { class: "e", cx, cy: 22, rx: 2.7, ry: 4.6 }));
  else s.append(svg("path", { class: "k", d: durum === "hata" ? "m15.5 19.5 5 5m0-5-5 5m12-5 5 5m0-5-5 5" : "M14.5 22q3.5 3.5 7 0m5 0q3.5 3.5 7 0" }));
  return s;
}
const dugme = (metin, tik, sinif = "", ek = {}) => el("button", { type: "button", sinif: `d ${sinif}`, onclick: tik, ...ek }, metin);
const bag = (metin, yer, sinif) => el("a", { href: "#" + yer, sinif }, metin);
const satir = (baslik, alt, sag, yan = false) => el("div", { sinif: yan ? "sat yan" : "sat" },
  el("div", {}, el("div", { sinif: "e" }, baslik), alt && alt.length ? el("div", { sinif: "a" }, alt) : null), sag ? el("div", { sinif: "sag" }, sag) : null);
const anahtar = (ad, acik, degisince) => el("input", { type: "checkbox", role: "switch", sinif: "anahtar", "aria-label": ad, "data-odak": ad,
  checked: acik, onchange: (e) => degisince(e.target.checked) });
const bolum = (baslik, aciklama, ...ic) => el("section", {}, el("div", { sinif: "sb" }, el("h2", {}, baslik), aciklama ? el("p", {}, aciklama) : null), ic);
const alan = (name, etiket, ek = {}, alt = "") => el("label", { sinif: "al" }, el("span", {}, etiket), el("input", { name, ...ek }), alt ? el("small", {}, alt) : null);
const secim = (name, baslik, acik, alt = "", ek = {}) => el("label", { sinif: "sec" }, el("input", { type: "checkbox", name, checked: acik, ...ek }),
  el("span", {}, baslik, alt ? el("small", {}, alt) : null));
const uyariKutusu = (sinif, metin, ...dugmeler) => el("div", { sinif: `not ${sinif}` }, el("div", {}, metin), dugmeler);
const ADSIZ = { autocomplete: "off", autocapitalize: "none", spellcheck: "false" };
const PAROLA = { type: "password", autocomplete: "new-password" };

let mesajSaati;
function mesaj(metin, hata = false) {
  $("#ms").replaceChildren(el("div", { sinif: hata ? "hata" : "" }, metin));
  clearTimeout(mesajSaati);
  mesajSaati = setTimeout(() => $("#ms").replaceChildren(), hata ? 9000 : 4500);
}
async function api(yol, govde, yontem = govde === undefined ? "GET" : "POST") {
  const s = { method: yontem, headers: { "X-Yonetim": csrf }, credentials: "same-origin" };
  if (govde !== undefined) { s.headers["Content-Type"] = "application/json"; s.body = JSON.stringify(govde); }
  let c;
  try { c = await fetch(yol, s); } catch { throw new Error(cev("Panele ulaşılamadı. Kapanmış olabilir.")); }
  const v = await c.json().catch(() => ({}));
  if (!c.ok) throw new Error(sunucudan(v.hata) || c.statusText);
  return v;
}

// ---------- durum
// k: /api/kasalar · d: /api/durum · ed: kasa sayfasında açık form · form: o formun düğümü (yenilemede yazılan kaybolmasın)
const S = { k: null, d: null, metin: "", ed: null, form: null, taslak: {}, inceleme: null, oneri: null, bulunan: null, elle: null, mesgul: new Map(), detay: new Map(), bitti: null };
const yer = () => (location.hash.slice(1) || "kasalar").split("/");
const git = (h) => { if (location.hash === "#" + h) ciz(true); else location.hash = h; };
const kasaYolu = (k) => `kasa/${encodeURIComponent(k.anahtar)}`;
const bul = (a) => S.k?.kasalar.find((k) => k.anahtar === a);
const ayarDegeri = (a) => S.d.ayarlar.find((x) => x.anahtar === a)?.deger;
const durumu = (d) => S.mesgul.get(d.anahtar) ?? d.durum;
const hedefi = (d) => (d.anahtar === "kapi" ? "kapi" : d.kok);
const DURUM = { calisiyor: cev("Açık"), kapali: cev("Kapalı"), hata: cev("Hata"), basliyor: cev("Açılıyor…"), kapaniyor: cev("Kapanıyor…") };

async function kasalariAl() {
  const v = await api("/api/kasalar"), metin = JSON.stringify(v);
  const degisti = metin !== S.metin;
  S.k = v; S.metin = metin;
  return degisti;
}
async function yenile() {
  try { [S.d] = await Promise.all([api("/api/durum"), kasalariAl()]); } catch (e) { mesaj(e.message, true); }
  ciz();
}
async function yap(fn, basari) {
  try {
    const v = await fn();
    if (basari) mesaj(typeof basari === "function" ? basari(v) : basari);
  } catch (e) { mesaj(e.message, true); }
  await yenile();
}
function duzenle(ad) { S.ed = ad; S.form = null; ciz(); $("form[data-ed] input:not([type=checkbox]), form[data-ed] select, form[data-ed] input")?.focus(); }
function vazgec() { const o = S.ed; S.ed = S.form = null; ciz(); $(`[data-odak="ed:${CSS.escape(o)}"]`)?.focus(); }

// ---------- iletişim kutusu
function kutu(baslik, govde, dugmeler, genis = false) {
  const d = $("#dlg");
  d.className = genis ? "genis" : "";
  d.replaceChildren(el("h2", { id: "dlg-b" }, baslik), el("div", { sinif: "govde" }, govde), el("div", { sinif: "son" }, dugmeler));
  if (!d.open) d.showModal();
  return d;
}
const kutuKapat = () => $("#dlg").close();
function sor(baslik, govde, onay, kotu = false) {
  return new Promise((coz) => {
    let cevap = false;
    const d = kutu(baslik, typeof govde === "string" ? el("p", { sinif: "soluk" }, govde) : govde,
      [dugme(cev("Vazgeç"), kutuKapat), dugme(onay, () => { cevap = true; kutuKapat(); }, kotu ? "kotu-dolu" : "ana")]);
    d.addEventListener("close", () => coz(cevap), { once: true });
  });
}
async function gunluk(hedef, ad) {
  try {
    const v = await api("/api/kasalar/gunluk", { hedef });
    const parca = (baslik, s) => (s ? [el("div", {}, el("h3", {}, baslik), el("pre", {}, s.join("\n") || cev("(boş)")))] : []);
    kutu(cev`${ad}: günlük`, [parca(cev("Çıktı"), v.cikti), parca(cev("Ham çıktı"), v.ham), parca("Sistem/Loglar/asistan.log", v.asistan_log), parca("kapi.log", v.kapi_log)],
      [dugme(cev("Yenile"), () => gunluk(hedef, ad)), dugme(cev("Kapat"), kutuKapat, "ana")], true);
  } catch (e) { mesaj(e.message, true); }
}

// ---------- formlar
class AlanHatasi extends Error { constructor(metin, ad) { super(metin); this.alan = ad; } }
function hataGoster(f, e) {
  const p = $(".hata-y", f), g = e.alan && f.elements.namedItem(e.alan);
  p.textContent = e.message; p.hidden = false;
  if (g) { g.setAttribute("aria-invalid", "true"); g.closest("details")?.setAttribute("open", ""); g.focus(); }
}
function form(sinif, ic, dugmeler, gonder) {
  const f = el("form", { sinif, novalidate: true, onsubmit: async (o) => {
    o.preventDefault();
    if (f.dataset.mesgul) return;
    f.dataset.mesgul = "1";
    const d = $("button:not([type=button])", f);
    d.disabled = true;
    hataTemizle(f);
    try { await gonder(f); } catch (e) { hataGoster(f, e); } finally { delete f.dataset.mesgul; d.disabled = false; }
  }, oninput: () => hataTemizle(f) }, ic, el("p", { sinif: "hata-y", role: "alert", hidden: true }), el("div", { sinif: "dg" }, dugmeler));
  return f;
}
function hataTemizle(f) {
  $(".hata-y", f).hidden = true;
  for (const g of f.querySelectorAll("[aria-invalid]")) g.removeAttribute("aria-invalid");
}
// Kasa sayfasında satırın altında açılan form; açık kaldıkça aynı düğüm kullanılır.
function satirFormu(ad, sinif, ic, onay, gonder) {
  if (S.ed !== ad) return null;
  if (!S.form) {
    S.form = form(sinif, ic(), [el("button", { sinif: "d ana" }, onay), dugme(cev("Vazgeç"), vazgec, "duz")], async (f) => {
      const basari = await gonder(f);
      if (basari === false) return;  // onay kutusunda vazgeçildi
      S.ed = S.form = null;
      mesaj(basari);
      await yenile();
    });
    S.form.dataset.ed = ad;
  }
  return S.form;
}
const edDugmesi = (ad, metin, etiket, sinif = "") => dugme(metin, () => duzenle(ad), sinif, { "data-odak": `ed:${ad}`, "aria-label": etiket });
function adOku(f, name) {
  const v = f.elements[name].value.trim().toLowerCase();
  if (!/^[a-z0-9][a-z0-9_.-]{1,31}$/.test(v)) throw new AlanHatasi(cev("Kullanıcı adı 2-32 karakter olmalı: küçük harf, rakam, nokta, tire, alt çizgi."), name);
  return v;
}
function parolaOku(f) {
  const en = ayarDegeri("kapi.en_kisa_parola"), p = f.elements.p1.value;
  if (p.length < en) throw new AlanHatasi(cev`Parola en az ${en} karakter olmalı.`, "p1");
  if (p !== f.elements.p2.value) throw new AlanHatasi(cev("Parolalar aynı değil."), "p2");
  return p;
}
function portOku(f) {
  const g = f.elements.port;
  if (g.value === "" && !g.validity.badInput) return null;
  const v = Number(g.value);
  if (g.validity.badInput || !Number.isInteger(v) || v < 1024 || v > 65535) throw new AlanHatasi(cev("Port 1024 ile 65535 arasında olmalı."), "port");
  return v;
}
const parolaAlanlari = (bir, iki) => el("div", { sinif: "iki" }, alan("p1", bir, PAROLA, cev`En az ${ayarDegeri("kapi.en_kisa_parola")} karakter.`), alan("p2", iki, PAROLA));
const hesapAlanlari = () => [alan("h_ad", cev("Kullanıcı adı"), { ...ADSIZ, maxlength: 32 }, cev("Küçük harf, rakam, nokta, tire ve alt çizgi.")),
  parolaAlanlari(cev("Parola"), cev("Parola (tekrar)")),
  secim("sahip", cev("Bu benim hesabım (sahip)"), true, cev("İnternetten giremez; yalnızca bu bilgisayardan ve Tailscale ağından. Başkası kullanacaksa işareti kaldır ve kasayı kısıtla."))];
const hesapOku = (f) => ({ ad: adOku(f, "h_ad"), parola: parolaOku(f), sahip: f.elements.sahip.checked });
function izinAlanlari(kisitli, izin) {
  const liste = el("fieldset", { hidden: !kisitli }, el("legend", {}, cev("İzin verilenler")),
    S.d.secenekler.map((s) => secim(s.ad, sunucudan(s.aciklama), kisitli ? izin[s.ad] : s.varsayilan)));
  return [secim("_kisitli", el("strong", {}, cev("Bu kasayı kısıtla")), kisitli, cev("Kapatırsan bütün izinler açılır."),
    { onchange: (e) => { liste.hidden = !e.target.checked; } }), liste];
}
async function izinKaydet(f, k) {
  const etkin = f.elements._kisitli.checked;
  if (k.kisitli && !etkin && !(await sor(cev("Kısıtlama kaldırılsın mı?"), cev`${k.ad} kasasını kullanan herkes her şeyi yapabilir. Hesabı varsa artık internetten giremez.`, cev("Kısıtlamayı kaldır"), true))) return false;
  await api("/api/kisitlama", { kok: k.kok, etkin, degerler: Object.fromEntries(S.d.secenekler.map((s) => [s.ad, f.elements[s.ad].checked])) });
  return cev("Kaydedildi. Eski ayarın yedeği alındı.");
}
const sabitKurallar = () => detay("sabit", cev("Kısıtlı kasada her zaman geçerli olanlar"), false, el("ul", { sinif: "sabit" }, S.d.sabit_kurallar.map((m) => el("li", {}, sunucudan(m)))));
const detay = (ad, baslik, acik, ...ic) => el("details", { open: S.detay.get(ad) ?? acik, ontoggle: (e) => S.detay.set(ad, e.target.open) },
  el("summary", { "data-odak": `detay:${ad}` }, baslik), ic);

// ---------- kasa işlemleri
async function islem(d, ad, basari) {
  S.mesgul.set(d.anahtar, ad === "durdur" ? "kapaniyor" : "basliyor");
  ciz();
  try { await api("/api/kasalar/islem", { hedef: hedefi(d), islem: ad }); mesaj(basari); } catch (e) { mesaj(e.message, true); }
  S.mesgul.delete(d.anahtar);
  await yenile();
}
async function ac(k) {
  // Telefonda kasa giriş kapısından açılır; sekme tıklama anında açılmazsa tarayıcı engeller.
  const sekme = UZAK ? window.open("about:blank", "_blank") : null;
  if (sekme) sekme.opener = null;
  if (k.durum !== "calisiyor") S.mesgul.set(k.anahtar, "basliyor");
  ciz();
  try {
    const v = await api("/api/kasalar/ac", { kok: k.kok });
    if (!UZAK) mesaj(cev`${k.ad} tarayıcıda açıldı.`);
    else if (sekme) sekme.location.replace(v.adres);
    else location.assign(v.adres);
  } catch (e) { sekme?.close(); mesaj(e.message, true); }
  S.mesgul.delete(k.anahtar);
  await yenile();
}
function acDugmesi(k) {
  if (UZAK && !k.hesaplar.some((h) => h.etkin)) return el("span", { sinif: "cip" }, cev("Yalnızca bilgisayarda"));
  return dugme(cev("Aç"), () => ac(k), "ana", { "aria-label": cev`${k.ad} kasasını aç`, "data-odak": `ac:${k.anahtar}`, disabled: k.yok || S.mesgul.has(k.anahtar) });
}
async function kaldir(k) {
  const calisir = k.durum === "calisiyor" || k.durum === "basliyor";
  const durdur = el("input", { type: "checkbox", checked: true });
  const oturum = k.hesaplar.reduce((t, h) => t + h.oturum_sayisi, 0);
  const govde = [el("p", {}, cev("Klasör ve içindekiler diskte kalır. İstersen sonra yeniden eklersin.")), el("p", { sinif: "soluk yol kucuk" }, k.kok),
    k.hesaplar.map((h) => el("p", {}, cev`${h.ad} hesabı da silinir.`)), oturum ? el("p", {}, cev`Açık oturum: ${oturum}. Hepsi kapanır.`) : null,
    calisir ? el("label", { sinif: "sec" }, durdur, el("span", {}, cev("Çalışan kasayı da kapat"))) : null];
  if (!(await sor(cev`${k.ad} listeden kaldırılsın mı?`, govde, cev("Listeden kaldır"), true))) return;
  try {
    await api("/api/kasalar/cikar", { kok: k.kok, durdur: calisir && durdur.checked });
    mesaj(cev`${k.ad} listeden kaldırıldı.`);
    S.ed = S.form = null;
    await kasalariAl();
    git("kasalar");
  } catch (e) { mesaj(e.message, true); await yenile(); }
}
async function hesapSil(h, kasaAdi) {
  if (await sor(cev`${h.ad} hesabı silinsin mi?`, cev`Oturumları kapanır. ${kasaAdi} kasası ve içindekiler kalır, ama artık yalnızca bu bilgisayarda açılır.`, cev("Hesabı sil"), true))
    await yap(() => api(`/api/hesap/${h.ad}`, undefined, "DELETE"), cev("Hesap silindi."));
}

// ---------- ekranlar
function kabuk(sekme, ...ic) {
  const s = (ad, y) => el("a", { href: "#" + y, "aria-current": sekme === y ? "page" : null, "data-odak": `sekme:${y}` }, ad);
  return [el("header", {}, el("div", { sinif: "ust" }, el("a", { sinif: "marka", href: "#kasalar", "aria-label": "Tavren" }, el("img", { src: "/ikon-192.png?v=2", alt: "" }), el("span", {}, "Tavren")),
    el("nav", { "aria-label": cev("Bölümler") }, s(cev("Kasalar"), "kasalar"), s(cev("Ayarlar"), "ayarlar")))), el("main", {}, ic)];
}
const baslik = (metin, alt) => el("div", { sinif: "bilgi" }, el("h1", { tabindex: "-1" }, metin), alt);
const geri = () => bag(cev("← Kasalar"), "kasalar", "geri");
const durumYazisi = (d) => el("span", { sinif: `dr-${durumu(d)}` }, DURUM[durumu(d)]);
const hesapYazisi = (k) => (!k.hesaplar.length ? cev("Hesap yok") : k.hesaplar.some((h) => h.etkin) ? cev("Hesap var") : cev("Hesap var (kapalı)"));
function girisYeri(k) {
  const acik = k.hesaplar.filter((h) => h.etkin);
  if (!k.hesaplar.length) return cev("Yalnızca bu bilgisayar");
  if (!acik.length) return cev("Yalnızca bu bilgisayar (hesap kapalı)");
  return acik.every((h) => h.yalniz_ozel_ag) ? cev("Bu bilgisayar ve kendi Tailscale ağın") : cev("Her yerden, internet dahil");
}
function ekranListe() {
  const ekle = (b) => dugme(cev("Listeye ekle"), () => yap(() => api("/api/kasalar", { kok: b.kok, acilista: true }), cev("Listeye eklendi. Bilgisayar açılınca da başlayacak.")));
  const bulunan = S.k.listede_olmayan_calisanlar.map((b) => uyariKutusu("", [el("strong", {}, cev("Listede olmayan bir kasa çalışıyor")), el("span", { sinif: "blok kucuk yol" }, b.kok)], ekle(b)));
  const sahipsiz = S.k.sahipsiz_hesaplar.map((h) => uyariKutusu("", [el("strong", {}, cev`${h.ad} hesabının kasası listede değil`), el("span", { sinif: "blok kucuk yol" }, h.kasa || "?")],
    h.kasa_hatasi ? null : dugme(cev("Listeye ekle"), () => yap(() => api("/api/kasalar", { kok: h.kasa }), cev("Kasa listeye eklendi."))), dugme(cev("Hesabı sil…"), () => hesapSil(h, h.kasa_adi || h.kasa || "?"), "kotu")));
  if (!S.k.kasalar.length) return kabuk("kasalar", el("div", { sinif: "bas" }, baslik(cev("Kasalar"))), el("div", { sinif: "bos" }, yuz("kapali"), el("h2", {}, cev("Henüz kasa yok")),
    el("p", {}, cev("Kasa, asistanın sohbetlerini, hafızasını ve dosyalarını tuttuğu klasördür. Kendin için bir tane açarak başla.")),
    el("div", { sinif: "dg" }, bag(cev("Kasa oluştur"), "yeni", "d ana"), bag(cev("Var olan kasayı ekle"), "ekle", "d"))), bulunan, sahipsiz);
  return kabuk("kasalar", el("div", { sinif: "bas" }, baslik(cev("Kasalar"), UZAK ? el("p", { sinif: "soluk kucuk" }, cev("Telefondan bağlısın. Hesabı olmayan kasalar buradan açılmaz.")) : null), bag(cev("Yeni kasa"), "yeni", "d")),
    el("ul", { sinif: "liste" }, S.k.kasalar.map((k) => el("li", {}, yuz(durumu(k)), el("div", { sinif: "bilgi" },
      el("a", { sinif: "ad", href: "#" + kasaYolu(k), "data-odak": `kasa:${k.anahtar}` }, k.ad), el("div", { sinif: "alt" }, durumYazisi(k), el("span", {}, hesapYazisi(k)))), acDugmesi(k)))), bulunan, sahipsiz);
}
function hesapBolumu(k, h) {
  const yol = `/api/hesap/${h.ad}`, ed = (tur) => `${tur}:${h.ad}`;
  const hedefler = S.k.kasalar.filter((x) => !x.hesaplar.length && !x.yok);
  return bolum(cev("Hesap"), "",
    h.etkin && !h.bagli ? uyariKutusu("k", cev("Kasadaki Sistem/kapi.json eksik ya da eski. Onarılmadan bu hesapla girilemez."), dugme(cev("Onar"), () => yap(() => api(`${yol}/onar`, {}), cev("Kasa bağlantısı yenilendi.")))) : null,
    satir(cev("Kullanıcı adı"), h.ad, edDugmesi(ed("ad"), cev("Değiştir"), cev("Kullanıcı adını değiştir"))),
    satirFormu(ed("ad"), "duz-ed form", () => alan("ad", cev("Yeni kullanıcı adı"), { ...ADSIZ, maxlength: 32, value: h.ad }, cev("Parola aynı kalır. Açık oturumlar kapanır, yeni adla yeniden girilir.")), cev("Adı değiştir"), async (f) => {
      const yeni = adOku(f, "ad");
      if (yeni === h.ad) throw new AlanHatasi(cev("Bu zaten şimdiki ad."), "ad");
      await api(`${yol}/ad`, { yeni });
      return cev("Ad değişti.");
    }),
    satir(cev("Parola"), cev("Saklanan parola gösterilmez."), edDugmesi(ed("parola"), cev("Değiştir"), cev("Parolayı değiştir"))),
    satirFormu(ed("parola"), "duz-ed form", () => parolaAlanlari(cev("Yeni parola"), cev("Yeni parola (tekrar)")), cev("Parolayı değiştir"), async (f) => {
      await api(`${yol}/parola`, { parola: parolaOku(f) });
      return cev("Parola değişti, oturumlar kapandı.");
    }),
    satir(cev("Hesapla giriş"), h.etkin ? cev("Kapatırsan oturumlar kapanır, kasa yalnızca bu bilgisayarda açılır.") : cev("Kapalı. Bu hesapla kimse giremez."),
      anahtar(cev("Hesapla giriş"), h.etkin, (etkin) => yap(() => api(yol, { etkin }), etkin ? cev("Hesap açıldı.") : cev("Hesap kapatıldı."))), true),
    satir(cev("Bu benim hesabım (sahip)"), cev("Açıkken bu hesap internetten giremez; yalnızca bu bilgisayardan ve Tailscale ağından girer."),
      anahtar(cev("Bu benim hesabım (sahip)"), h.sahip, (sahip) => yap(() => api(yol, { sahip }), cev("Kaydedildi."))), true),
    satir(cev("Nereden girilebilir"), [girisYeri({ hesaplar: [h] }), h.etkin && S.k.kapi.durum !== "calisiyor" ? [". ", cev("Giriş kapısı kapalı olduğu için şu an yalnızca bu bilgisayar."), " ", bag(cev("Ayarlara git"), "ayarlar")] : null].flat()),
    satir(cev("Açık oturumlar"), cev`${h.oturum_sayisi} oturum`, dugme(cev("Hepsini kapat"), () => yap(() => api(`${yol}/oturumlar`, {}), (v) => cev`${v.kapanan} oturum kapandı.`), "", { disabled: !h.oturum_sayisi, "data-odak": ed("oturum") })),
    detay(ed("diger"), cev("Diğer hesap işlemleri"), S.ed === ed("tasi"),
      satir(cev("Bağlantıyı onar"), cev("Hesapla girince kasa açılmıyorsa dene (Sistem/kapi.json yenilenir)."), dugme(cev("Onar"), () => yap(() => api(`${yol}/onar`, {}), cev("Kasa bağlantısı yenilendi.")), "", { "data-odak": ed("onar") })),
      satir(cev("Başka kasaya taşı"), hedefler.length ? cev("Aynı ad ve parola başka bir kasaya girsin.") : cev("Hesabı olmayan başka kasa yok."), hedefler.length ? edDugmesi(ed("tasi"), cev("Taşı…"), cev("Başka kasaya taşı")) : null),
      satirFormu(ed("tasi"), "duz-ed form", () => el("label", { sinif: "al" }, el("span", {}, cev("Hangi kasaya?")), el("select", { name: "kasa" }, hedefler.map((x) => el("option", { value: x.kok }, x.ad))),
        el("small", {}, cev`${h.ad} bundan sonra o kasaya girer. ${k.ad} hesapsız kalır ve yalnızca bu bilgisayarda açılır.`)), cev("Hesabı taşı"), async (f) => {
        const s = f.elements.kasa;
        await api(yol, { kasa: s.value });
        return cev`Hesap ${s.selectedOptions[0].text} kasasına taşındı.`;
      }),
      satir(cev("Hesabı sil"), cev("Kasa ve içindekiler kalır."), dugme(cev("Hesabı sil…"), () => hesapSil(h, k.ad), "kotu"))));
}
function ekranKasa(k) {
  const d = durumu(k), calisir = d === "calisiyor" || d === "basliyor", mesgul = S.mesgul.has(k.anahtar);
  const bas = [geri(), el("div", { sinif: "bas kb" }, yuz(d), baslik(k.ad, el("div", { sinif: "alt" }, durumYazisi(k), el("span", {}, girisYeri(k)))), acDugmesi(k))];
  const uyari = k.durum === "hata" ? uyariKutusu("k", sunucudan(k.mesaj), k.yok ? null : dugme(cev("Günlüğe bak"), () => gunluk(k.kok, k.ad)))
    : k.durum === "calisiyor" && !k.bizim ? uyariKutusu("n", k.pencereli ? cev("Bu kasa panelin dışında, bir konsol penceresinde açılmış. Yeniden başlatırsan penceresiz çalışır.") : cev("Bu kasa panelin dışında açılmış. Buradan kapatılıp yeniden başlatılabilir.")) : null;
  const kaldirma = bolum(cev("Listeden kaldır"), k.hesaplar.length ? cev("Kasa panelden çıkar ve hesabı silinir. Klasör ve içindekiler diskte kalır.") : cev("Kasa panelden çıkar. Klasör ve içindekiler diskte kalır."),
    el("div", { sinif: "ic" }, dugme(cev("Listeden kaldır…"), () => kaldir(k), "kotu")));
  if (k.yok) return kabuk("kasalar", bas, uyari, bolum(cev("Klasör"), "", satir(cev("Aranan yer"), k.kok)), k.hesaplar.map((h) => hesapBolumu(k, h)), kaldirma);
  const hesap = k.hesaplar.length ? [k.hesaplar.length > 1 ? uyariKutusu("", cev("Bu kasanın birden fazla hesabı var. Kullanmadıklarını sil ya da başka kasaya taşı.")) : null, k.hesaplar.map((h) => hesapBolumu(k, h))]
    : bolum(cev("Hesap"), cev("Bu kasanın hesabı yok, o yüzden yalnızca bu bilgisayarda açılır. Telefondan ya da başka yerden girmek için hesap ekle."),
      satirFormu("hesap", "ic form", hesapAlanlari, cev("Hesabı oluştur"), async (f) => { await api("/api/hesap", { ...hesapOku(f), kasa: k.kok }); return cev("Hesap oluşturuldu."); })
      ?? el("div", { sinif: "ic" }, edDugmesi("hesap", cev("Hesap ekle"))));
  const eskiPort = k.calisan_port !== k.port && k.durum === "calisiyor", hesapPortu = k.hesaplar.find((h) => h.port !== k.port)?.port;
  const calisma = bolum(cev("Çalışma"), "",
    hesapPortu ? uyariKutusu("", cev`Hesap bu kasayı ${hesapPortu} portunda arıyor, kasa ise ${k.port} portunda.`, dugme(cev("Portu eşitle"), () => yap(() => api("/api/kasalar/port-esitle", { kok: k.kok }), cev("Hesap artık doğru porta gidiyor.")))) : null,
    satir(d === "basliyor" || d === "kapaniyor" ? durumYazisi(k) : calisir ? cev("Kasa açık") : cev("Kasa kapalı"), calisir ? [k.pidler.length ? cev`Süreç ${k.pidler.join(", ")}.` + " " : "", cev("Bu paneli kapatsan da çalışmayı sürdürür.")] : cev("Başlatınca arka planda çalışır."), [
      calisir ? dugme(cev("Kapat|durdur"), () => islem(k, "durdur", cev`${k.ad} kapatıldı.`), "", { disabled: mesgul || !k.pidler.length, "data-odak": "calistir" })
        : dugme(cev("Başlat"), () => islem(k, "baslat", cev`${k.ad} başlatıldı.`), "", { disabled: mesgul, "data-odak": "calistir" }),
      dugme(cev("Yeniden başlat"), () => islem(k, "yeniden", cev`${k.ad} yeniden başlatıldı.`), "", { disabled: mesgul, "data-odak": "yeniden" })]),
    satir(cev("Bilgisayar açılınca başlat"), S.k.baslangic.acik ? "" : cev("Şu an işe yaramaz: Ayarlar'da \"Windows ile başlat\" kapalı."),
      anahtar(cev("Bilgisayar açılınca başlat"), k.acilista, (acilista) => yap(() => api("/api/kasalar/guncelle", { kok: k.kok, acilista }), cev("Kaydedildi."))), true),
    satir(cev("Port"), eskiPort ? cev`${k.port}. Kasa hâlâ ${k.calisan_port} portunda; yeniden başlatınca geçerli olur.` : String(k.port), edDugmesi("port", cev("Değiştir"), cev("Portu değiştir"))),
    satirFormu("port", "duz-ed form", () => alan("port", cev("Port"), { type: "number", min: 1024, max: 65535, value: k.liste_portu ?? "", placeholder: k.kasa_portu }, cev("Boş bırakırsan kasanın kendi ayarı kullanılır. Hesabın portu da birlikte değişir.")), cev("Portu kaydet"), async (f) => {
      await api("/api/kasalar/guncelle", { kok: k.kok, port: portOku(f) });
      return !calisir ? cev("Port kaydedildi.") : k.hesaplar.length ? cev("Port kaydedildi. Kasa yeniden başlayana kadar hesapla girilemez.") : cev("Port kaydedildi. Kasayı yeniden başlatınca geçerli olur.");
    }),
    satir(cev("Klasör"), k.kok), satir(cev("Günlük"), cev("Sorun çıkınca bakılacak son satırlar."), dugme(cev("Göster"), () => gunluk(k.kok, k.ad), "", { "data-odak": "gunluk" })));
  const yetki = bolum(cev("Yetkiler"), k.kisitli ? cev("Kısıtlı kasa: asistan ve kullanan kişi yalnızca izin verdiklerini yapabilir.") : cev("Kısıtlama yok: bu kasada her şey yapılabilir. Hesabı olsa da internetten girilemez."),
    satirFormu("yetki", "ic form", () => [izinAlanlari(k.kisitli, k.kisitlama), el("p", { sinif: "soluk kucuk" }, cev("Kaydetmeden önce eski ayarın yedeği alınır. Birkaç saniyede geçerli olur, yeniden başlatma gerekmez."))], cev("Yetkileri kaydet"), (f) => izinKaydet(f, k))
    ?? [el("div", { sinif: "ic" }, k.kisitli ? el("ul", { sinif: "iz" }, S.d.secenekler.map((s) => el("li", {}, el("span", { sinif: k.kisitlama[s.ad] ? "v" : "y" }, k.kisitlama[s.ad] ? cev("✓ Var") : cev("✗ Yok")), " · ", sunucudan(s.aciklama)))) : null,
      edDugmesi("yetki", cev("Yetkileri düzenle"))), sabitKurallar()]);
  return kabuk("kasalar", bas, uyari, hesap, calisma, yetki, kaldirma);
}
function ekranYeni() {
  const kok = alan("kok", cev("Klasör"), { ...ADSIZ, value: S.oneri.klasor }, cev("Bu klasör oluşturulur. Varsa boş olmalı.")), kokGirdi = $("input", kok);
  let elle = false;
  kokGirdi.addEventListener("input", () => { elle = true; });
  const ad = alan("ad", cev("Adı"), { autocomplete: "off", maxlength: 40, oninput: (e) => { if (!elle) kokGirdi.value = S.oneri.klasor + e.target.value.trim().replace(/[\\/:*?"<>|]/g, "").replace(/[. ]+$/, ""); } });
  const hesap = el("div", { sinif: "form", hidden: true }, hesapAlanlari());
  return kabuk("kasalar", geri(), el("div", { sinif: "bas" }, baslik(cev("Yeni kasa"), el("p", { sinif: "soluk" }, cev("Zaten bir kasa klasörün var mı?"), " ", bag(cev("Var olan kasayı ekle"), "ekle")))),
    form("", [el("section", {}, el("div", { sinif: "ic tek form" }, ad, kok, secim("acilista", cev("Bilgisayar açılınca başlat"), false)),
      el("details", {}, el("summary", {}, cev("Port")), el("div", { sinif: "ic" }, alan("port", cev("Port"), { type: "number", min: 1024, max: 65535, value: S.oneri.port }, cev("Boş olan ilk port seçildi. Genelde değiştirmen gerekmez."))))),
    el("section", {}, el("div", { sinif: "ic tek form" }, secim("hesapli", el("strong", {}, cev("Hesap da ekle")), false, cev("Telefondan ya da başka yerden girmek için gerekir. Hesapsız kasa yalnızca bu bilgisayarda açılır. Sonra da ekleyebilirsin."),
      { onchange: (e) => { hesap.hidden = !e.target.checked; if (e.target.checked) $("input", hesap).focus(); } }), hesap))],
    [el("button", { sinif: "d ana" }, cev("Kasayı oluştur")), bag(cev("Vazgeç"), "kasalar", "d duz")], async (f) => {
      if (!f.elements.ad.value.trim()) throw new AlanHatasi(cev("Kasaya bir ad ver."), "ad");
      if (!kokGirdi.value.trim()) throw new AlanHatasi(cev("Klasörü yaz."), "kok");
      const v = await api("/api/kasalar/yeni", { ad: f.elements.ad.value, kok: kokGirdi.value, port: portOku(f), acilista: f.elements.acilista.checked, hesap: f.elements.hesapli.checked ? hesapOku(f) : null });
      if (v.hesap_hatasi) mesaj(cev`Kasa oluşturuldu ama hesap eklenemedi: ${sunucudan(v.hesap_hatasi)}`, true);
      else mesaj(cev("Kasa oluşturuldu. Kullanmaya başlamak için Aç'a bas."));
      await kasalariAl();
      git(kasaYolu(v));
    }));
}
function ekranEkle() {
  const y = S.inceleme;
  const incele = async (kok) => { S.inceleme = await api("/api/kasa", { kok }); ciz(); $("form[data-ekle] button")?.focus(); };
  const ara = () => { S.bulunan = null; ciz(); bulunanlariAl(); };
  const bak = form("ic tek form", alan("kok", cev("Kasa klasörü"), { ...ADSIZ, value: y?.kok ?? "" }, cev("İçinde kasa.toml bulunan klasör.")), el("button", { sinif: y ? "d" : "d ana" }, cev("Klasöre bak")), async (f) => {
    const kok = f.elements.kok.value.trim();
    if (!kok) throw new AlanHatasi(cev("Klasörü yaz."), "kok");
    await incele(kok);
  });
  const ic = [geri(), el("div", { sinif: "bas" }, baslik(cev("Var olan kasayı ekle"), el("p", { sinif: "soluk" }, cev("Klasör yerinde kalır, içindekiler değişmez."))))];
  if (y) {
    const f = form("ic form", [el("p", {}, y.kisitli ? cev("Kısıtlı kasa.") : cev("Kısıtlama yok: bu kasada her şey yapılabilir."), " ", y.hesaplar.length ? cev`Hesabı: ${y.hesaplar.join(", ")}` : cev("Hesabı yok, yalnızca bu bilgisayarda açılır.")),
      alan("port", cev("Port"), { type: "number", min: 1024, max: 65535, value: y.onerilen_port }), secim("acilista", cev("Bilgisayar açılınca başlat"), false)],
    [el("button", { sinif: "d ana" }, cev("Listeye ekle")), bag(cev("Vazgeç"), "kasalar", "d duz")], async (o) => {
      const port = portOku(o);
      await api("/api/kasalar", { kok: y.kok, port: port === y.port ? null : port, acilista: o.elements.acilista.checked });
      mesaj(cev("Kasa listeye eklendi."));
      await kasalariAl();
      git(kasaYolu(y));
    });
    f.dataset.ekle = "1";
    ic.push(bolum(y.ad, y.kok, f), el("section", {}, detay("onyetki", cev("Listeye eklemeden yetkilerini düzenle"), false, form("ic form", izinAlanlari(y.kisitli, y.kisitlama), el("button", { sinif: "d" }, cev("Yetkileri kaydet")), async (o) => {
      const basari = await izinKaydet(o, y);
      if (basari === false) return;
      mesaj(basari);
      await incele(y.kok);
    }))));
  }
  const bulunan = S.bulunan?.filter((o) => o.kok !== y?.kok);
  ic.push(bolum(cev("Bulunan kasalar"), !bulunan ? cev("Aranıyor…") : bulunan.length ? cev("Eklemek istediğini seç.") : cev("Olağan yerlerde başka kasa bulunamadı. Klasörünü aşağıya yazabilirsin."),
    el("div", { sinif: "ic" }, dugme(cev("Yeniden ara"), ara, "", { disabled: !bulunan, "data-odak": "ara" })),
    (bulunan ?? []).map((o) => el("button", { type: "button", sinif: "oneri", "data-odak": `bulunan:${o.kok}`,
      onclick: () => incele(o.kok).then(() => scrollTo(0, 0), (e) => mesaj(e.message, true)) }, el("strong", {}, o.ad), el("span", { sinif: "blok soluk kucuk" }, o.kok)))));
  // Elle yazma: aynı düğüm kalsın, arama bitince yazılan kaybolmasın.
  S.elle ??= el("section", {}, el("div", { sinif: "sb" }, el("h2", {}, cev("Klasörü elle yaz"))), bak);
  ic.push(S.elle);
  return kabuk("kasalar", ic);
}

// Ayarların grubu, adı ve birimi; açıklama, sınır ve varsayılan şemadan (kapi/ayarlar.py).
const BIRIM = { gun: cev("gün"), karakter: cev("karakter"), deneme: cev("deneme"), sn: cev("sn"), dosya: cev("dosya"), satir: cev("satır") };
const GRUPLAR = [
  [cev("Giriş ve parola"), { "kapi.oturum_gun": [cev("Oturum süresi"), BIRIM.gun], "kapi.en_kisa_parola": [cev("En kısa parola"), BIRIM.karakter], "kapi.deneme_siniri": [cev("Yanlış parola hakkı"), BIRIM.deneme],
    "kapi.kilit_saniye": [cev("İlk bekletme"), BIRIM.sn], "kapi.kilit_azami_saniye": [cev("En uzun bekletme"), BIRIM.sn], "kapi.deneme_penceresi_saniye": [cev("Denemeler ne kadar sayılsın"), BIRIM.sn] }],
  [cev("Adres ve port"), { "kapi.adres": [cev("Kapının adresi")], "kapi.port": [cev("Kapının portu")], "kapi.yonetim_port": [cev("Bu panelin portu")], "yonetim.uzak_port": [cev("Bu panele telefondan erişim portu")] }],
  [cev("Süreler ve günlükler"), { "kapi.azami_govde_mb": [cev("En büyük yükleme"), "MB"], "kapi.arka_baglanti_saniye": [cev("Kasaya bağlanma süresi"), BIRIM.sn], "yonetim.gunluk_azami_kb": [cev("Günlük dosyası boyutu"), "KB"],
    "yonetim.gunluk_yedek": [cev("Saklanan eski günlük"), BIRIM.dosya], "yonetim.son_satir": [cev("Gösterilen günlük satırı"), BIRIM.satir], "yonetim.durdurma_bekleme_saniye": [cev("Kapatırken bekleme"), BIRIM.sn],
    "yonetim.baslatma_bekleme_saniye": [cev("Açarken bekleme"), BIRIM.sn], "yonetim.yeniden_baslat_bekleme": [cev("Kendini yeniden başlatmadan önce"), BIRIM.sn] }],
];
const ayarBilgisi = (a) => GRUPLAR.map(([, l]) => l[a]).find(Boolean) ?? [a];
function ayarSatiri(a) {
  const [ad, birim] = ayarBilgisi(a.anahtar), sayi = typeof a.varsayilan === "number";
  return el("div", { sinif: "ayr" }, el("label", { for: `a-${a.anahtar}` }, el("span", { sinif: "e blok" }, ad),
    el("span", { sinif: "a blok" }, sunucudan(a.aciklama), " ", cev`Varsayılan: ${a.varsayilan}${birim ? " " + birim : ""}.`)),
  el("div", { sinif: "bir" }, el("input", { id: `a-${a.anahtar}`, title: a.anahtar, "data-odak": `ayar:${a.anahtar}`, ...(sayi ? { type: "number", min: a.min, max: a.max } : ADSIZ), value: S.taslak[a.anahtar] ?? String(a.deger),
    oninput: (e) => {
      e.target.removeAttribute("aria-invalid");
      if (e.target.value === String(a.deger) && !e.target.validity.badInput) delete S.taslak[a.anahtar]; else S.taslak[a.anahtar] = e.target.value;
      $("#kaydet").hidden = !Object.keys(S.taslak).length;
    } }), birim ? el("span", {}, birim) : null));
}
async function ayarlariKaydet() {
  for (const [ad, ham] of Object.entries(S.taslak)) {
    const a = S.d.ayarlar.find((x) => x.anahtar === ad), sayi = typeof a.varsayilan === "number", v = Number(ham);
    if (sayi ? ham !== "" && Number.isInteger(v) && v >= a.min && v <= a.max : ham.trim()) continue;
    const g = document.getElementById(`a-${ad}`), isim = ayarBilgisi(ad)[0];
    g.closest("details")?.setAttribute("open", "");
    g.setAttribute("aria-invalid", "true");
    g.focus();
    mesaj(sayi ? cev`${isim}: ${a.min} ile ${a.max} arasında bir sayı yaz.` : cev`${isim} boş olamaz.`, true);
    return;
  }
  try {
    await api("/api/ayarlar", { degerler: S.taslak });
    S.taslak = {};
    mesaj(cev("Kaydedildi. Giriş kapısını yeniden başlatınca geçerli olur; panelin portları için paneli de kapatıp aç."));
    await yenile();
  } catch (e) { mesaj(e.message, true); }  // yazılanlar dursun
}
async function kapat(hepsi) {
  if (!(await (hepsi ? sor(cev("Her şey kapatılsın mı?"), cev("Giriş kapısı, listedeki bütün kasalar ve bu panel durur. Bağlı olanların bağlantısı kesilir."), cev("Her şeyi kapat"), true)
    : sor(cev("Panel kapatılsın mı?"), cev("Kasalar ve giriş kapısı çalışmayı sürdürür."), cev("Paneli kapat"))))) return;
  try { S.bitti = { hepsi, ...(await api("/api/kapat", { hepsi })) }; ciz(true); } catch (e) { mesaj(e.message, true); }
}
function ekranAyarlar() {
  const kp = S.k.kapi, d = durumu(kp), acik = d === "calisiyor" || d === "basliyor", mesgul = S.mesgul.has("kapi"), bilinen = new Set(GRUPLAR.flatMap(([, l]) => Object.keys(l)));
  const kapiDurdur = async () => { if (await sor(cev("Giriş kapısı kapatılsın mı?"), cev("Dışarıdan bağlı olanların bağlantısı kesilir. Kasalar bu bilgisayarda çalışmayı sürdürür."), cev("Kapıyı kapat"))) await islem(kp, "durdur", cev("Giriş kapısı kapatıldı.")); };
  const gruplar = GRUPLAR.map(([ad, l], i) => {
    const satirlar = S.d.ayarlar.filter((a) => a.anahtar in l || (i === GRUPLAR.length - 1 && !bilinen.has(a.anahtar))).map(ayarSatiri);
    return i === 0 ? bolum(ad, "", satirlar) : el("section", {}, detay(`grup${i}`, ad, false, satirlar));
  });
  const dil = el("select", { "aria-label": cev("Dil"), "data-odak": "dil", onchange: (e) => { dilSec(e.target.value); location.reload(); } },
    Object.entries({ "": cev("Cihazın dili"), ...DILLER }).map(([kod, ad]) => el("option", { value: kod, selected: kod === secilenDil() }, ad)));
  return kabuk("ayarlar", el("div", { sinif: "bas" }, baslik(cev("Ayarlar"))),
    bolum(cev("Genel"), "", satir(cev("Windows ile başlat"), cev("Oturum açınca panel sessizce başlar; işaretli kasaları ve giriş kapısını açar."),
      anahtar(cev("Windows ile başlat"), S.k.baslangic.acik, (a) => yap(() => api("/api/baslangic", { acik: a }), (v) => (v.acik ? cev("Oturum açılınca başlayacak.") : cev("Windows ile başlatma kapatıldı.")))), true),
    satir(cev("Dil"), cev("Bu cihaz için."), dil), satir(cev("Bu panele kimler girebilir"), sunucudan(S.d.erisim))),
    bolum(cev("Giriş kapısı"), cev("Hesabı olan kasalara dışarıdan bu kapıdan, kullanıcı adı ve parolayla girilir. Kapalıyken kasalar yalnızca bu bilgisayarda açılır."),
      kp.durum === "hata" ? uyariKutusu("k", sunucudan(kp.mesaj)) : null,
      satir([cev("Kapı"), " · ", durumYazisi(kp)], kp.durum === "calisiyor" && kp.calisan_port !== kp.port ? cev`${kp.port}. Kapı hâlâ ${kp.calisan_port} portunda; yeniden başlatınca geçerli olur.` : [cev`Port ${kp.port}`, kp.pidler.length ? " · " + cev`Süreç ${kp.pidler.join(", ")}.` : ""], [
        acik ? dugme(cev("Kapat|durdur"), kapiDurdur, "", { disabled: mesgul || !kp.pidler.length, "data-odak": "kapi" }) : dugme(cev("Başlat"), () => islem(kp, "baslat", cev("Giriş kapısı başlatıldı.")), "ana", { disabled: mesgul, "data-odak": "kapi" }),
        dugme(cev("Yeniden başlat"), () => islem(kp, "yeniden", cev("Giriş kapısı yeniden başlatıldı.")), "", { disabled: mesgul, "data-odak": "kapi-yeniden" }), dugme(cev("Günlük"), () => gunluk("kapi", cev("Giriş kapısı")), "duz", { "data-odak": "kapi-gunluk" })]),
      satir(cev("Bilgisayar açılınca başlat"), S.k.baslangic.acik ? "" : cev("Şu an işe yaramaz: \"Windows ile başlat\" kapalı."), anahtar(cev("Kapıyı bilgisayar açılınca başlat"), kp.acilista, (a) => yap(() => api("/api/kapi/acilista", { acik: a }), cev("Kaydedildi."))), true),
      satir(cev("Kayıt klasörü"), S.d.klasor)),
    gruplar,
    el("div", { sinif: "kaydet", id: "kaydet", hidden: !Object.keys(S.taslak).length }, el("span", { role: "status" }, cev("Kaydedilmemiş değişiklik var")), dugme(cev("Geri al"), () => { S.taslak = {}; ciz(); }, "duz"), dugme(cev("Ayarları kaydet"), ayarlariKaydet, "ana")),
    UZAK ? bolum(cev("Paneli kapat"), "", el("div", { sinif: "ic soluk" }, cev("Telefondan bağlıyken panel kapatılamaz; yeniden açmak için bilgisayarın başında olman gerekirdi.")))
      : bolum(cev("Paneli kapat"), "", satir(cev("Yalnızca paneli kapat"), cev("Kasalar ve giriş kapısı çalışmayı sürdürür."), dugme(cev("Paneli kapat"), () => kapat(false))),
        satir(cev("Her şeyi kapat"), cev("Bütün kasalar, giriş kapısı ve panel durur."), dugme(cev("Her şeyi kapat…"), () => kapat(true), "kotu"))));
}
const ekranBitti = () => el("main", {}, el("div", { sinif: "bos" }, yuz("kapali"), el("h1", { tabindex: "-1" }, cev("Panel kapandı")),
  el("p", {}, S.bitti.hepsi ? cev("Giriş kapısı ve bütün kasalar da durduruldu.") : cev("Kasalar ve giriş kapısı çalışmayı sürdürüyor."), " ", cev("Yeniden açmak için başlatıcıya tıkla.")),
  el("ul", { sinif: "iz soluk" }, S.bitti.durdurulan.map((s) => el("li", {}, `${s.kapi ? cev("Giriş kapısı") : s.ad}: ${sunucudan(s.not)}`)))));

// ---------- çizim ve yönlendirme
function ekran() {
  const [y, id] = yer();
  if (S.bitti) return [ekranBitti()];
  if (!S.k || !S.d) return kabuk("kasalar", el("p", { sinif: "soluk" }, cev("Yükleniyor…")));
  if (y === "ayarlar") return ekranAyarlar();
  if ((y === "yeni" || y === "ekle") && S.oneri) return y === "yeni" ? ekranYeni() : ekranEkle();
  const k = y === "kasa" && id && bul(decodeURIComponent(id));
  return k ? ekranKasa(k) : ekranListe();
}
function ciz(yeniEkran = false) {
  const kok = $("#kok"), y = scrollY, odak = kok.contains(document.activeElement) ? document.activeElement : null, anahtarAdi = odak?.dataset.odak;
  kok.replaceChildren(...ekran());
  if (yeniEkran) { scrollTo(0, 0); $("h1")?.focus({ preventScroll: true }); return; }
  scrollTo(0, y);
  if (odak) (odak.isConnected ? odak : anahtarAdi ? $(`[data-odak="${CSS.escape(anahtarAdi)}"]`, kok) : null)?.focus({ preventScroll: true });
}
// Arama birkaç saniye sürebilir; ekran beklemeden çizilir.
async function bulunanlariAl() {
  try { S.bulunan = (await api("/api/kasalar/bulunan")).kasalar; } catch (e) { S.bulunan = []; mesaj(e.message, true); }
  if (yer()[0] === "ekle") ciz();
}
const formEkrani = () => ["yeni", "ekle"].includes(yer()[0]);
async function gecis() {
  S.ed = S.form = S.inceleme = S.oneri = S.bulunan = S.elle = null;
  S.taslak = {};
  if ($("#dlg").open) kutuKapat();
  if (formEkrani()) try { S.oneri = await api("/api/kasalar/oneriler"); } catch (e) { mesaj(e.message, true); }
  ciz(true);
  if (yer()[0] === "ekle") bulunanlariAl();
}
window.addEventListener("hashchange", gecis);
document.title = cev("Tavren · Yönetim paneli");
setInterval(async () => {
  if (document.hidden || S.bitti || !S.d) return;
  try { if (await kasalariAl() && !formEkrani()) ciz(); } catch { /* sonraki turda yeniden */ }
}, 4000);
ciz();
yenile().then(() => (formEkrani() ? gecis() : null));
"""
