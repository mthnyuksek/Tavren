// v0.20: mod sekmelerine verilen ek yardımcılar (v.yukle, v.bekle, v.isBekle, v.taslak, v.metinKutusu, v.dosyaSecici).
// Hepsi yalnızca kendi modunun adıyla çalışır: yükleme Sistem/Mod_Verisi/<mod>/yuklemeler/'e, iş durumu
// /api/modlar/<mod>/isler'den, taslaklar tarayıcıda "asistan_taslak:<mod>:<anahtar>" anahtarıyla.

import { al, olaylar } from "./api.js";
import { el } from "./araclar.js";
import { cev, sunucudan } from "./dil.js";

export function sekmeYardimcilari(mod) {
  // --- dosya yükleme
  async function tekYukle(dosya, { klasor, uzantilar, ad } = {}) {
    if (!(dosya instanceof Blob)) throw new Error("v.yukle: dosya (File/Blob) ya da <input type=file> verilmeli.");
    const q = new URLSearchParams({ ad: ad || dosya.name || "dosya" });
    if (klasor) q.set("klasor", klasor);
    if (uzantilar) q.set("uzantilar", Array.isArray(uzantilar) ? uzantilar.join(",") : String(uzantilar));
    let cevap;
    try {
      cevap = await fetch(`/api/modlar/${mod}/yukle?${q}`, {
        method: "POST", credentials: "same-origin",
        headers: { "Content-Type": "application/octet-stream" }, body: dosya,
      });
    } catch { throw new Error(cev("Sunucuya ulaşılamadı.")); }
    const veri = await cevap.json().catch(() => ({}));
    if (!cevap.ok) throw new Error(sunucudan(veri.hata) || (cevap.status === 413 ? cev("Dosya çok büyük.") : cevap.statusText));
    return veri; // { ad, yol: "yuklemeler/...", boyut }
  }

  async function yukle(kaynak, secenek = {}) {
    if (kaynak instanceof HTMLInputElement) {
      const dosyalar = [...(kaynak.files || [])];
      if (!dosyalar.length) throw new Error(cev("Dosya seçilmedi."));
      if (kaynak.multiple) {
        const sonuclar = [];
        for (const d of dosyalar) sonuclar.push(await tekYukle(d, secenek));
        return sonuclar;
      }
      return tekYukle(dosyalar[0], secenek);
    }
    if (kaynak instanceof FileList || Array.isArray(kaynak)) {
      const sonuclar = [];
      for (const d of kaynak) sonuclar.push(await tekYukle(d, secenek));
      return sonuclar;
    }
    return tekYukle(kaynak, secenek);
  }

  // --- yoklama: kosul() doğru (truthy) bir şey döndürene kadar bekler; onu döndürür
  function bekle(kosul, { ms = 60000, aralik = 1000 } = {}) {
    if (typeof arguments[1] === "number") ms = arguments[1];
    return new Promise((coz, reddet) => {
      const son = Date.now() + ms;
      const dene = async () => {
        let sonuc;
        try { sonuc = await kosul(); } catch (e) { return reddet(e); }
        if (sonuc) return coz(sonuc);
        if (Date.now() >= son) return reddet(new Error(cev("Zaman aşımı: beklenen durum gelmedi.")));
        setTimeout(dene, aralik);
      };
      dene();
    });
  }

  // --- sessiz iş: b.uyandir(..., sessiz=True)'nun döndürdüğü metin ("iş: s3") ya da kimlik ("s3").
  // Kimlik verilmezse bu moddan çağrıdan SONRA başlayan ilk işi bekler. Bitince iş kaydını döndürür
  // ({kimlik, durum: "bitti", sonuc, araclar, ...}); iş hata verirse Error (e.is = kayıt).
  function isBekle(kimlikVeyaMetin, ms = 300000) {
    const m = /(?:iş:\s*)?\b(s\d+)\b/.exec(String(kimlikVeyaMetin ?? ""));
    const kimlik = m ? m[1] : null;
    // kimliksiz: çağrı anında var olan işler sayılmaz (ilk yoklamaya kadar gelen olaylar yeni sayılır)
    const eskiler = kimlik ? null : al(`/api/modlar/${mod}/isler`).then((v) => new Set((v.isler || []).map((k) => k.kimlik))).catch(() => new Set());
    let bilinen = new Set();
    eskiler?.then((s) => { bilinen = s; });
    return new Promise((coz, reddet) => {
      let bitti = false, zaman, yoklama;
      const kapat = () => { bitti = true; clearTimeout(zaman); clearTimeout(yoklama); olaylar.removeEventListener("akis:sessiz_is", dinle); };
      const uygun = (k) => k && k.kaynak === `mod:${mod}` && (kimlik ? k.kimlik === kimlik : !bilinen.has(k.kimlik));
      const bak = (k) => {
        if (bitti || !uygun(k)) return;
        if (k.durum === "bitti") { kapat(); coz(k); }
        else if (k.durum === "hata") { kapat(); const e = new Error(sunucudan(k.hata) || cev("Sessiz iş hata verdi.")); e.is = k; reddet(e); }
      };
      const dinle = (e) => bak(e.detail);
      olaylar.addEventListener("akis:sessiz_is", dinle);
      const yokla = async () => {  // canlı akış kopuksa da bitişi kaçırma
        if (bitti) return;
        try { for (const k of (await al(`/api/modlar/${mod}/isler`)).isler || []) bak(k); } catch { /* sonra yine dene */ }
        if (!bitti) yoklama = setTimeout(yokla, 3000);
      };
      if (eskiler) eskiler.then(() => { yoklama = setTimeout(yokla, 3000); });
      else yoklama = setTimeout(yokla, 0);
      zaman = setTimeout(() => { if (!bitti) { kapat(); reddet(new Error(cev("Zaman aşımı: sessiz iş bitmedi."))); } }, ms);
    });
  }

  // --- taslak (bu tarayıcıda; sayfa kapansa da kalır)
  const anahtar = (a) => `asistan_taslak:${mod}:${a}`;
  const taslak = {
    al(a) { try { return localStorage.getItem(anahtar(a)); } catch { return null; } },
    kaydet(a, deger) { try { localStorage.setItem(anahtar(a), String(deger ?? "")); } catch { /* özel pencere vb. */ } },
    sil(a) { try { localStorage.removeItem(anahtar(a)); } catch { /* yok say */ } },
  };

  // --- otomatik boyutlanan çok satırlı metin kutusu
  function metinKutusu({ deger = "", satir = 3, azamiSatir = 30, monospace = false, yerTutucu = "", taslak: taslakAdi,
    oninput, sinif = "" } = {}) {
    const kutu = el("textarea", { sinif: `metin-kutusu${monospace ? " es" : ""} ${sinif}`.trim(), rows: String(satir),
      placeholder: yerTutucu || undefined, spellcheck: monospace ? "false" : undefined });
    const kayitli = taslakAdi ? taslak.al(taslakAdi) : null;
    kutu.value = kayitli ?? deger;
    const boyutla = () => {
      const stil = getComputedStyle(kutu);
      const satirY = parseFloat(stil.lineHeight) || 20;
      const kenar = parseFloat(stil.borderTopWidth) + parseFloat(stil.borderBottomWidth);
      const ek = parseFloat(stil.paddingTop) + parseFloat(stil.paddingBottom) + kenar;
      kutu.style.height = "auto";
      // box-sizing: border-box → yükseklik = içerik (scrollHeight, dolgu dahil) + kenarlık
      kutu.style.height = Math.min(Math.max(kutu.scrollHeight + kenar, satir * satirY + ek), azamiSatir * satirY + ek) + "px";
    };
    let bekleyen;
    const kaydet = () => { clearTimeout(bekleyen); if (taslakAdi) taslak.kaydet(taslakAdi, kutu.value); };
    kutu.addEventListener("input", (e) => {
      boyutla();
      if (taslakAdi) { clearTimeout(bekleyen); bekleyen = setTimeout(kaydet, 400); }
      oninput?.(kutu.value, e);
    });
    if (monospace) {  // Tab girintisi (kod yazarken)
      kutu.addEventListener("keydown", (e) => {
        if (e.key !== "Tab" || e.shiftKey || e.ctrlKey || e.altKey || e.metaKey) return;
        e.preventDefault();
        kutu.setRangeText("    ", kutu.selectionStart, kutu.selectionEnd, "end");
        kutu.dispatchEvent(new Event("input"));
      });
    }
    if (taslakAdi) window.addEventListener("pagehide", kaydet);
    requestAnimationFrame(boyutla);
    kutu.addEventListener("focus", boyutla, { once: true });
    kutu.taslakSil = () => { clearTimeout(bekleyen); if (taslakAdi) taslak.sil(taslakAdi); };
    kutu.boyutla = boyutla;
    return kutu;
  }

  // --- dosya seçici: seçilen dosyaları (varsayılan) hemen yükler, listesini gösterir
  function dosyaSecici({ uzantilar, coklu = false, klasor, etiket = cev("Dosya seç"), otomatik = true, onyukle, onhata } = {}) {
    const liste = uzantilar ? (Array.isArray(uzantilar) ? uzantilar : String(uzantilar).split(/[,;\s]+/)) : null;
    const girdi = el("input", { type: "file", hidden: true, multiple: coklu || undefined,
      accept: liste ? liste.join(",") : undefined });
    const durum = el("ul", { sinif: "dosya-listesi" });
    const kok = el("div", { sinif: "dosya-secici" },
      el("button", { type: "button", sinif: "dugme", onclick: () => girdi.click() }, "📎 " + etiket), girdi, durum);
    kok.dosyalar = [];   // yüklenenlerin sonuçları ({ad, yol, boyut})
    kok.secilenler = []; // otomatik=false iken seçilen File'lar
    const satirEkle = (ad) => { const s = el("li", {}, el("span", {}, ad), el("span", { sinif: "soluk" }, cev(" yükleniyor…"))); durum.append(s); return s; };
    kok.yukleHepsi = async () => {
      if (!otomatik) durum.replaceChildren();
      for (const d of kok.secilenler.splice(0)) {
        const s = satirEkle(d.name);
        try {
          const sonuc = await tekYukle(d, { klasor, uzantilar: liste || undefined });
          kok.dosyalar.push(sonuc);
          s.lastChild.textContent = ` ✓ ${(sonuc.boyut / 1024).toFixed(0)} KB`;
          onyukle?.(sonuc);
        } catch (e) {
          s.lastChild.textContent = " ✗ " + e.message;
          s.classList.add("hata-metni");
          onhata?.(e, d);
        }
      }
      return kok.dosyalar;
    };
    girdi.addEventListener("change", () => {
      kok.secilenler.push(...girdi.files);
      girdi.value = "";
      if (otomatik) kok.yukleHepsi();
      else { durum.replaceChildren(...kok.secilenler.map((d) => el("li", {}, d.name))); }
    });
    return kok;
  }

  return { yukle, bekle, isBekle, taslak, metinKutusu, dosyaSecici };
}
