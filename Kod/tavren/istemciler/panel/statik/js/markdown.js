// v0.20: mod sekmeleri için güvenli Markdown görüntüleyici (bağımlılıksız, çevrimdışı).
// İki adım: mdAgac(metin) düz bir ağaç üretir ({e: etiket, o: özellikler, c: çocuklar} ya da metin dizgesi),
// mdEleman(metin) bu ağacı DOM'a çevirir. innerHTML hiç kullanılmaz: her metin bir metin düğümüdür, yani ham
// HTML (<script>, <img onerror> ...) yalnızca yazı olarak görünür. Etiketler İZİNLİ listesinden çıkamaz,
// bağlantılar yalnızca http/https (target=_blank, rel=noopener noreferrer); başka şemalar düz yazı kalır.
// Desteklenen: # başlıklar, **kalın**, *eğik* / _eğik_, ~~üstü çizili~~, `satır içi kod`, ``` kod blokları,
// - / * / 1. listeler (iç içe), > alıntı, | tablolar |, --- çizgi, [metin](https://...), çıplak https:// adresleri.

const IZINLI = new Set(["div", "p", "h1", "h2", "h3", "h4", "h5", "h6", "strong", "em", "del", "code", "pre", "ul", "ol",
  "li", "blockquote", "hr", "br", "table", "thead", "tbody", "tr", "th", "td", "a", "span"]);

export function guvenliAdres(adres) {
  const a = String(adres || "").trim();
  if (!/^https?:\/\//i.test(a)) return null;
  try {
    const u = new URL(a);
    return u.protocol === "http:" || u.protocol === "https:" ? u.href : null;
  } catch { return null; }
}

// --- satır içi: metni [düğüm | dizge] listesine çevirir
function satirIci(metin) {
  const sonuc = [];
  let i = 0, duz = "";
  const bosalt = () => { if (duz) { sonuc.push(duz); duz = ""; } };
  while (i < metin.length) {
    const kalan = metin.slice(i);
    let m;
    if (kalan[0] === "\\" && /^\\[\\`*_~[\]()#>|-]/.test(kalan)) { duz += kalan[1]; i += 2; continue; }
    if ((m = /^(`+)([\s\S]+?)\1(?!`)/.exec(kalan))) {
      bosalt(); sonuc.push({ e: "code", c: [m[2].replace(/^ (.+) $/, "$1")] }); i += m[0].length; continue;
    }
    if ((m = /^\[([^\]\n]+)\]\(([^)\s]+)(?:\s+"[^"]*")?\)/.exec(kalan))) {
      const href = guvenliAdres(m[2]);
      bosalt();
      if (href) sonuc.push({ e: "a", o: { href, target: "_blank", rel: "noopener noreferrer" }, c: satirIci(m[1]) });
      else sonuc.push(...satirIci(m[1]));  // izinsiz şema (javascript:, data: ...): bağlantı olmaz, yalnızca yazı
      i += m[0].length; continue;
    }
    if ((m = /^https?:\/\/[^\s<>()]+[^\s<>().,;:!?'"]/i.exec(kalan)) && !/[\w/]$/.test(duz)) {
      const href = guvenliAdres(m[0]);
      if (href) { bosalt(); sonuc.push({ e: "a", o: { href, target: "_blank", rel: "noopener noreferrer" }, c: [m[0]] }); i += m[0].length; continue; }
    }
    if ((m = /^(\*\*|__)(?=\S)([\s\S]*?\S)\1/.exec(kalan))) {
      bosalt(); sonuc.push({ e: "strong", c: satirIci(m[2]) }); i += m[0].length; continue;
    }
    if ((m = /^~~(?=\S)([\s\S]*?\S)~~/.exec(kalan))) {
      bosalt(); sonuc.push({ e: "del", c: satirIci(m[1]) }); i += m[0].length; continue;
    }
    if ((m = /^\*(?=[^\s*])([\s\S]*?[^\s*])\*(?!\*)/.exec(kalan)) ||
        (!/\w$/.test(duz) && (m = /^_(?=[^\s_])([\s\S]*?[^\s_])_(?!\w)/.exec(kalan)))) {
      bosalt(); sonuc.push({ e: "em", c: satirIci(m[1]) }); i += m[0].length; continue;
    }
    if (kalan[0] === "\n") { bosalt(); sonuc.push({ e: "br" }); i += 1; continue; }
    duz += kalan[0]; i += 1;
  }
  bosalt();
  return sonuc;
}

// --- bloklar
const BASLIK = /^ {0,3}(#{1,6})\s+(.*?)\s*#*\s*$/;
const CIT = /^ {0,3}(```+|~~~+)\s*([\w+#.-]*)\s*$/;
const CIZGI = /^ {0,3}([-*_])(\s*\1){2,}\s*$/;
const LISTE = /^(\s*)([-*+•]|\d{1,9}[.)])\s+(.*)$/;
const ALINTI = /^ {0,3}>\s?(.*)$/;
const TABLO_AYRAC = /^\s*\|?\s*:?-+:?\s*(\|\s*:?-+:?\s*)*\|?\s*$/;

function hucreler(satir) {
  let s = satir.trim();
  if (s.startsWith("|")) s = s.slice(1);
  if (s.endsWith("|") && !s.endsWith("\\|")) s = s.slice(0, -1);
  return s.split(/(?<!\\)\|/).map((h) => h.trim().replace(/\\\|/g, "|"));
}

function listeKur(satirlar, bas) {
  // bas: listenin ilk satırı; girintiye göre iç içe listeler. Dönen [düğüm, sonraki satır].
  const ilk = LISTE.exec(satirlar[bas]);
  const girinti = ilk[1].replace(/\t/g, "    ").length;
  const sirali = /\d/.test(ilk[2]);
  const liste = { e: sirali ? "ol" : "ul", c: [] };
  if (sirali && parseInt(ilk[2], 10) !== 1) liste.o = { start: String(parseInt(ilk[2], 10)) };
  let i = bas;
  while (i < satirlar.length) {
    const m = LISTE.exec(satirlar[i]);
    if (!m) {
      // devam satırı (girintili düz metin) son maddeye eklenir; boş satır ya da girintisiz metin listeyi bitirir
      if (satirlar[i].trim() && /^\s+/.test(satirlar[i]) && liste.c.length) {
        liste.c[liste.c.length - 1].c.push({ e: "br" }, ...satirIci(satirlar[i].trim()));
        i++; continue;
      }
      break;
    }
    const g = m[1].replace(/\t/g, "    ").length;
    if (g > girinti && liste.c.length) {
      const [alt, sonraki] = listeKur(satirlar, i);
      liste.c[liste.c.length - 1].c.push(alt);
      i = sonraki; continue;
    }
    if (g < girinti || /\d/.test(m[2]) !== sirali) break;
    const madde = { e: "li", c: [] };
    const gorev = /^\[([ xX])\]\s+(.*)$/.exec(m[3]);
    if (gorev) madde.c.push(gorev[1] === " " ? "☐ " : "☑ ", ...satirIci(gorev[2]));
    else madde.c.push(...satirIci(m[3]));
    liste.c.push(madde);
    i++;
  }
  return [liste, i];
}

export function mdAgac(metin) {
  const satirlar = String(metin ?? "").replace(/\r\n?/g, "\n").split("\n");
  const kok = { e: "div", o: { class: "md" }, c: [] };
  let i = 0;
  while (i < satirlar.length) {
    const satir = satirlar[i];
    let m;
    if (!satir.trim()) { i++; continue; }
    if ((m = CIT.exec(satir))) {
      const kapanis = new RegExp("^ {0,3}" + m[1][0] + "{" + m[1].length + ",}\\s*$");
      const kod = [];
      i++;
      while (i < satirlar.length && !kapanis.test(satirlar[i])) kod.push(satirlar[i++]);
      i++;  // kapanış (yoksa metnin sonu)
      const o = m[2] ? { "data-dil": m[2] } : undefined;
      kok.c.push({ e: "pre", c: [{ e: "code", o, c: [kod.join("\n")] }] });
      continue;
    }
    if ((m = BASLIK.exec(satir))) {
      kok.c.push({ e: "h" + m[1].length, c: satirIci(m[2]) });
      i++; continue;
    }
    if (CIZGI.test(satir)) { kok.c.push({ e: "hr" }); i++; continue; }
    if (ALINTI.test(satir)) {
      const ic = [];
      while (i < satirlar.length && (m = ALINTI.exec(satirlar[i]))) { ic.push(m[1]); i++; }
      const alt = mdAgac(ic.join("\n"));
      kok.c.push({ e: "blockquote", c: alt.c });
      continue;
    }
    if (satir.includes("|") && i + 1 < satirlar.length && TABLO_AYRAC.test(satirlar[i + 1])) {
      const baslik = hucreler(satir);
      const hizalar = hucreler(satirlar[i + 1]).map((h) => (h.startsWith(":") && h.endsWith(":") ? "center" : h.endsWith(":") ? "right" : null));
      const hucre = (etiket, h, k) => ({ e: etiket, o: hizalar[k] ? { class: "md-" + hizalar[k] } : undefined, c: satirIci(h) });
      const govde = [];
      i += 2;
      while (i < satirlar.length && satirlar[i].trim() && satirlar[i].includes("|")) {
        const h = hucreler(satirlar[i]);
        govde.push({ e: "tr", c: baslik.map((_, k) => hucre("td", h[k] ?? "", k)) });
        i++;
      }
      kok.c.push({ e: "div", o: { class: "md-tablo" }, c: [{ e: "table", c: [
        { e: "thead", c: [{ e: "tr", c: baslik.map((h, k) => hucre("th", h, k)) }] },
        { e: "tbody", c: govde }] }] });
      continue;
    }
    if (LISTE.test(satir)) {
      const [liste, sonraki] = listeKur(satirlar, i);
      kok.c.push(liste);
      i = sonraki; continue;
    }
    // paragraf: boş satıra ya da başka bir blok başlangıcına kadar
    const p = [];
    while (i < satirlar.length && satirlar[i].trim() && !(p.length && (BASLIK.test(satirlar[i]) || CIT.test(satirlar[i])
      || CIZGI.test(satirlar[i]) || ALINTI.test(satirlar[i]) || LISTE.test(satirlar[i])))) {
      p.push(satirlar[i].trim()); i++;
    }
    kok.c.push({ e: "p", c: satirIci(p.join("\n")) });
  }
  return kok;
}

// Ağaç → DOM. Yalnızca İZİNLİ etiketler ve bilinen özellikler; href yeniden denetlenir.
export function agactanDom(dugum, belge = document) {
  if (typeof dugum === "string") return belge.createTextNode(dugum);
  const etiket = IZINLI.has(dugum.e) ? dugum.e : "span";
  const d = belge.createElement(etiket);
  for (const [a, v] of Object.entries(dugum.o || {})) {
    if (a === "href") { const h = guvenliAdres(v); if (h) d.setAttribute("href", h); continue; }
    if (["class", "target", "rel", "start", "data-dil"].includes(a)) d.setAttribute(a, String(v));
  }
  for (const c of dugum.c || []) d.appendChild(agactanDom(c, belge));
  return d;
}

// Sekmeler için: v.markdown(metin) → <div class="md"> DOM elemanı.
export function mdEleman(metin) {
  return agactanDom(mdAgac(metin));
}
