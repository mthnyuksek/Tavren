// Yeni arayüzün kabuk ekleri (arayuz.tasarim = yeni). Görünümler, yönlendirici ve sunucu konuşması eski arayüzle
// ORTAKTIR (js/app.js ve js/gorunumler/); burada yalnızca yeni görünüme özgü parçalar var:
// kenar çubuğunda "Diğer" sekmelerinin açık listesi ve başlığı yineleyen h2'nin gizlenmesi.
// Eski arayüze dönüş yalnızca Ayarlar → Arayüz'den (ekranda ayrı düğme yok).
// Bu dosya çalışmazsa panel yine çalışır.

import { al } from "../js/api.js";
import { el } from "../js/araclar.js";
import { ikonAdi, tumSekmeler, TELEFON_SORGUSU } from "../js/sekme_bilgisi.js";
import { cev } from "../js/dil.js";

const nav = document.getElementById("sekmeler");
const icerik = document.getElementById("icerik");
const baslik = document.getElementById("ust-baslik");

// --- kenar çubuğu: ⋯ menüsündeki sekmeler bilgisayarda "Diğer" başlığı altında açık durur
// app.js çubuğu her çizdiğinde (düzen, mod aç/kapa, ekran genişliği) yeniden eklenir. Liste alınamazsa ⋯ düğmesi kalır.
let tur = 0;
async function digerleriEkle() {
  const dugme = nav.querySelector(".diger-dugmesi");
  // telefonda alt çubuk ve ⋯ sayfası olduğu gibi kalır (ekran genişliği değişince app.js çubuğu yeniden çizer)
  if (!dugme || window.matchMedia(TELEFON_SORGUSU).matches) { nav.classList.remove("yeni-acik"); return; }
  if (nav.querySelector(".yeni-diger")) return;
  const benim = ++tur;
  const v = await al("/api/arayuz").catch(() => null);
  if (!v || benim !== tur || !dugme.isConnected || nav.querySelector(".yeni-diger")) return;
  const kimlikler = dugme.dataset.diger.split(" ");
  const ogeler = tumSekmeler(v.mod_sekmeleri).filter((s) => kimlikler.includes(s.kimlik)).map((s) => {
    const a = el("a", { href: "#" + s.kimlik, "data-ad": s.kimlik, sinif: "yeni-diger", html: ikonAdi(s.ikon) });
    a.append(el("span", {}, s.baslik));
    a.classList.toggle("etkin", document.body.dataset.gorunum === s.kimlik);
    return a;
  });
  nav.append(el("div", { sinif: "yeni-bolum yeni-diger" }, cev("Diğer")), ...ogeler);
  nav.classList.add("yeni-acik");
}
new MutationObserver(digerleriEkle).observe(nav, { childList: true });

// --- sayfa başlığı üst çubukta; görünümün aynı yazılı ilk başlığı yinelenmesin
function basligiAyikla() {
  for (const h of icerik.querySelectorAll(":scope > h2, :scope > .ayar-ust > h2")) {
    h.classList.toggle("yeni-gizli", h.textContent.trim() === baslik.textContent.trim());
  }
}

new MutationObserver(basligiAyikla).observe(icerik, { childList: true });
digerleriEkle();

// Güncellemeden önce açılmış sunucu süreci sayfaya hâlâ "eski arayüze dön" bağlantısı ekleyebilir; kaldır.
document.getElementById("eski-kacis")?.remove();
