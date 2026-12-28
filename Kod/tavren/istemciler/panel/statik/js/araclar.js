// Ortak küçük yardımcılar: DOM üretimi, metin biçimleme, bildirim, pencere.
import { YEREL } from "./dil.js";

export function el(etiket, ozellikler = {}, ...cocuklar) {
  const d = document.createElement(etiket);
  for (const [a, v] of Object.entries(ozellikler)) {
    if (v === undefined || v === null || v === false) continue;
    if (a === "sinif") d.className = v;
    else if (a.startsWith("on")) d.addEventListener(a.slice(2), v);
    else if (a === "html") d.innerHTML = v;
    else if (v === true) d.setAttribute(a, "");
    else d.setAttribute(a, v);
  }
  for (const c of cocuklar.flat()) {
    if (c === null || c === undefined || c === false) continue;
    d.append(c instanceof Node ? c : document.createTextNode(String(c)));
  }
  return d;
}

export function kacis(metin) {
  return String(metin ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);
}

// Küçük, güvenli Markdown: önce HTML kaçırılır, sonra **kalın**, *eğik*, `kod`, ```blok```, listeler, paragraflar.
export function markdown(metin) {
  const bloklar = [];
  let s = kacis(metin).replace(/```(?:[\w-]*)\n?([\s\S]*?)```/g, (_, kod) => {
    bloklar.push(`<pre><code>${kod.replace(/\n$/, "")}</code></pre>`);
    return `\u0000${bloklar.length - 1}\u0000`;
  });
  s = s
    .replace(/`([^`\n]+)`/g, "<code>$1</code>")
    .replace(/\*\*([^*\n]+)\*\*/g, "<strong>$1</strong>")
    .replace(/(^|[^*])\*([^*\n]+)\*/g, "$1<em>$2</em>");
  const html = s.split(/\n{2,}/).map((p) => {
    const satirlar = p.split("\n");
    if (satirlar.every((l) => /^\s*[-*•]\s+/.test(l))) {
      return "<ul>" + satirlar.map((l) => `<li>${l.replace(/^\s*[-*•]\s+/, "")}</li>`).join("") + "</ul>";
    }
    if (satirlar.every((l) => /^\s*\d+[.)]\s+/.test(l))) {
      return "<ol>" + satirlar.map((l) => `<li>${l.replace(/^\s*\d+[.)]\s+/, "")}</li>`).join("") + "</ol>";
    }
    return /^\u0000\d+\u0000$/.test(p.trim()) ? p : `<p>${satirlar.join("<br>")}</p>`;
  }).join("");
  return html.replace(/\u0000(\d+)\u0000/g, (_, i) => bloklar[Number(i)]);
}

export const saat = (iso) => new Date(iso).toLocaleTimeString(YEREL, { hour: "2-digit", minute: "2-digit" });
export const gun = (iso) => new Date(iso).toLocaleDateString(YEREL, { day: "numeric", month: "long", year: "numeric" });

let bildirimZamani;
export function bildir(metin, hata = false) {
  const b = document.getElementById("bildirim");
  b.textContent = metin;
  b.className = "bildirim" + (hata ? " hata" : "");
  b.hidden = false;
  clearTimeout(bildirimZamani);
  bildirimZamani = setTimeout(() => (b.hidden = true), hata ? 6000 : 2500);
}

// İşlemi çalıştırır; hata olursa bildirir. Başarıda isteğe bağlı mesaj.
export async function dene(is, basariMesaji) {
  try {
    const sonuc = await is();
    if (basariMesaji) bildir(basariMesaji);
    return sonuc;
  } catch (e) {
    bildir(e.message || String(e), true);
    return undefined;
  }
}

export function pencereAc(baslik, icerik) {
  document.getElementById("pencere-baslik").textContent = baslik;
  const kutu = document.getElementById("pencere-icerik");
  kutu.replaceChildren(icerik);
  document.getElementById("pencere").hidden = false;
}

export function pencereKapat() {
  document.getElementById("pencere").hidden = true;
}

export function onayla(soru) {
  return window.confirm(soru);
}
