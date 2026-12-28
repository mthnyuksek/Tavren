// İngilizce sekmesi: yazarak sohbet + istatistik. Veri yalnızca modun ing_* araçlarıyla okunur/yazılır.
// Her mesajın yanında puan (%) durur; dokununca o mesajın bütün hataları açılır. "goster" işaretli hatalar
// cevabın altında kendiliğinden görünür.
// Düzen: sayfa uzamaz; panelin `tam` sınıfıyla sekme ekrana sığar, mesajlar kendi alanında kayar, yazı kutusu altta kalır.
import { cev, sunucudan, YEREL } from "/js/dil.js";

const STIL = `
.ing-baslik, .ing-gecis { flex: none; }
.ing-gecis { display: grid; grid-template-columns: 1fr 1fr; gap: 4px; width: 100%; padding: 4px;
  background: var(--yuzey); border: 1px solid var(--cizgi-guclu); border-radius: var(--yaricap); }
.ing-gecis button { min-width: 0; min-height: 40px; border: 0; border-radius: var(--yaricap-kucuk); background: transparent;
  color: var(--soluk); font: inherit; font-weight: 600; cursor: pointer; transition: background .15s, color .15s; }
.ing-gecis button:hover { color: var(--metin); background: var(--yuzey-2); }
.ing-gecis button[aria-pressed="true"] { background: var(--gradyan); color: #fff; }
.ing-govde { flex: 1; min-height: 0; display: flex; flex-direction: column; gap: 10px; margin-top: 12px;
  padding-bottom: 12px; overflow-y: auto; }
.ing-govde > * { flex: none; margin: 0; }
.ing-govde > .ing-akis { flex: 1 1 0; min-height: 96px; overflow-y: auto; overscroll-behavior: contain;
  display: flex; flex-direction: column; gap: 10px; padding-right: 2px; }
.ing-akis > * { flex: none; }
.ing-govde > textarea { min-height: 64px; resize: none; }
.ing-govde .dugme.birincil { box-shadow: none; } /* gölge kayan alanın kenarında kesiliyordu */
.ing-durum:empty { display: none; }
@media (max-width: 760px) {
  .ing-baslik { display: none; } /* sekme adı telefonda üst çubukta zaten yazıyor */
  .ing-gecis { margin-top: 10px; }
  .ing-govde { padding-bottom: 8px; }
}
.ing-balon { max-width: 88%; padding: 10px 14px; border-radius: 16px; overflow-wrap: anywhere; }
.ing-ben { align-self: flex-end; background: var(--balon-ben); color: var(--balon-ben-metin); white-space: pre-wrap; }
.ing-o { align-self: flex-start; border: 1px solid var(--cizgi-guclu); }
.ing-puan { align-self: flex-end; min-height: 36px; min-width: 56px; padding: 2px 10px; border: 1px solid var(--cizgi-guclu);
  border-radius: 999px; background: none; color: var(--soluk); cursor: pointer; font: inherit; }
.ing-hatalar { align-self: stretch; border-left: 3px solid var(--uyari); padding: 4px 10px; overflow-wrap: anywhere; }
.ing-hatalar p { margin: 4px 0; }
.ing-tablo { overflow-x: auto; }
.ing-tablo table { width: 100%; border-collapse: collapse; }
.ing-tablo th, .ing-tablo td { text-align: left; vertical-align: top; padding: 6px 8px; border-bottom: 1px solid var(--cizgi); }
.ing-cubuk { display: grid; grid-template-columns: 7em 1fr 3.5em; align-items: center; gap: 8px; }
.ing-cubuk i { display: block; height: 8px; border-radius: 4px; background: var(--vurgu); }
`;

const yuzde = (n) => (n / 100).toLocaleString(YEREL, { style: "percent", maximumFractionDigits: 1 });

let kapali = true;
let izleyici = null;  // mesaj alanının boyu değişince (klavye, büyüyen yazı kutusu) alttaysa altta kalır

export default {
  async ac(kok, v) {
    kapali = false;
    kok.classList.add("tam");  // panel sekme değişince sınıfı kendisi sıfırlar
    const govde = v.el("div", { sinif: "ing-govde" });
    const sohbetDugmesi = v.el("button", { type: "button", onclick: () => sohbet() }, cev("Sohbet"));
    const istatistikDugmesi = v.el("button", { type: "button", onclick: () => istatistik() }, cev("İstatistik"));
    kok.replaceChildren(v.el("style", {}, STIL), v.el("h2", { sinif: "ing-baslik" }, cev("İngilizce")),
      v.el("div", { sinif: "ing-gecis", role: "group", "aria-label": cev("Görünüm") }, sohbetDugmesi, istatistikDugmesi), govde);
    let gorunum = 0;       // geç gelen cevap başka görünümü ezmesin
    let gonderiliyor = null;  // bekleyen mesaj: görünüm değişse de tekrar gönderilmesin

    const oku = async (ad, girdi) => JSON.parse(await v.arac(ad, girdi));
    const secili = (d) => {
      for (const x of [sohbetDugmesi, istatistikDugmesi]) x.setAttribute("aria-pressed", String(x === d));
      izleyici?.disconnect();
    };

    const hataListesi = (hatalar) => v.el("div", { sinif: "ing-hatalar" },
      hatalar.length ? hatalar.map((h) => v.el("p", {},
        v.el("span", { sinif: "soluk" }, `${sunucudan(h.tur)}: `), v.el("s", {}, h.yanlis), " → ", v.el("strong", {}, h.dogru),
        v.el("br"), v.el("span", { sinif: "soluk" }, h.aciklama)))
        : v.el("p", { sinif: "soluk" }, cev("Bu mesajda hata yok.")));

    function mesajOgeleri(m) {
      const gosterilen = m.hatalar.filter((h) => h.goster);
      const otomatik = gosterilen.length ? hataListesi(gosterilen) : null;
      let tumu = null;
      const puan = v.el("button", { type: "button", sinif: "ing-puan", "aria-expanded": "false",
        title: cev("Hataları göster"), onclick: () => {
          if (tumu) { tumu.remove(); tumu = null; if (otomatik) otomatik.hidden = false; }
          else {
            tumu = hataListesi(m.hatalar);
            puan.after(tumu);
            if (otomatik) otomatik.hidden = true;
          }
          puan.setAttribute("aria-expanded", String(!!tumu));
        } }, m.puan === null ? "?" : yuzde(m.puan));
      const cevap = v.el("div", { sinif: "ing-balon ing-o" }, v.markdown(m.cevap));
      return [v.el("div", { sinif: "ing-balon ing-ben" }, m.metin), m.puan === null ? null : puan, cevap, otomatik]
        .filter(Boolean);
    }

    async function sohbet() {
      const bu = ++gorunum;
      secili(sohbetDugmesi);
      govde.replaceChildren(v.el("p", { sinif: "soluk" }, cev("Yükleniyor…")));
      if (gonderiliyor) await gonderiliyor.catch(() => {});
      let d;
      try { d = await oku("ing_durum"); } catch (e) { d = null; if (bu === gorunum) govde.replaceChildren(v.el("p", { sinif: "hata-metni" }, e.message)); }
      if (!d || bu !== gorunum || kapali) return;

      const akis = v.el("div", { sinif: "ing-akis" }, d.mesajlar.flatMap(mesajOgeleri));
      const giris = !d.mesajlar.length && v.el("div", { sinif: "kart" },
        v.el("p", {}, cev("İngilizce bir şeyler yaz, sohbet başlasın.")),
        d.son_ozet && v.el("p", { sinif: "soluk" }, cev`Geçen sefer: ${d.son_ozet}`));
      if (giris) akis.prepend(giris);
      // alttaMi: kullanıcı yukarıda eski mesaj okurken boy değişimi onu aşağı atmasın
      let alttaMi = true;
      const enAlta = () => { akis.scrollTop = akis.scrollHeight; alttaMi = true; };
      akis.addEventListener("scroll", () => { alttaMi = akis.scrollHeight - akis.scrollTop - akis.clientHeight < 40; });
      const kutu = v.metinKutusu({ satir: 2, azamiSatir: 5, taslak: "mesaj", yerTutucu: "Write in English…" });
      const durum = v.el("p", { sinif: "soluk ing-durum" });
      const gonderDugmesi = v.el("button", { sinif: "dugme birincil", onclick: () => gonder() }, cev("Gönder"));
      const bitirDugmesi = v.el("button", { sinif: "dugme", disabled: !d.acik, onclick: () => bitir() }, cev("Bitir"));
      const mesgul = (m) => { gonderDugmesi.disabled = m; bitirDugmesi.disabled = m; };

      async function gonder() {
        const metin = kutu.value.trim();
        if (!metin || gonderiliyor) return;
        mesgul(true);
        durum.textContent = cev("Cevap yazılıyor…");
        const istek = gonderiliyor = oku("ing_gonder", { metin });
        try {
          const m = await istek;
          kutu.value = "";
          kutu.taslakSil();
          kutu.boyutla();
          if (giris) giris.remove();
          const ogeler = mesajOgeleri(m);
          akis.append(...ogeler);
          durum.textContent = "";
          enAlta();
          d.acik = true;
        } catch (e) {
          durum.textContent = e.message;  // yazılan metin kutuda kalır
        } finally {
          gonderiliyor = null;
          mesgul(false);
          bitirDugmesi.disabled = !d.acik;
        }
      }

      async function bitir() {
        mesgul(true);
        durum.textContent = cev("Özet hazırlanıyor…");
        try {
          const s = await oku("ing_bitir");
          if (bu !== gorunum) return;
          govde.replaceChildren(v.el("div", { sinif: "kart yigin" },
            v.el("strong", {}, cev("Oturum bitti")),
            v.el("p", { sinif: "soluk" }, cev`${s.mesaj} mesaj` + (s.ortalama === null ? "" : cev` · ortalama ${yuzde(s.ortalama)}`)),
            v.el("p", {}, s.ozet),
            v.el("button", { sinif: "dugme birincil", onclick: () => sohbet() }, cev("Yeni oturum"))));
        } catch (e) {
          durum.textContent = e.message;
          mesgul(false);
        }
      }

      // Bilgisayarda Enter gönderir, Shift+Enter satır açar; telefonda Enter satır açar.
      kutu.addEventListener("keydown", (e) => {
        if (e.key !== "Enter" || e.shiftKey || e.isComposing || window.matchMedia("(pointer: coarse)").matches) return;
        e.preventDefault();
        gonder();
      });

      govde.replaceChildren(akis, kutu, v.el("div", { sinif: "satir" }, gonderDugmesi, bitirDugmesi), durum);
      kutu.boyutla();  // kayıtlı taslak: kutu sayfaya girince ölçülür
      enAlta();
      izleyici = new ResizeObserver(() => { if (alttaMi) enAlta(); });
      izleyici.observe(akis);
    }

    async function istatistik() {
      const bu = ++gorunum;
      secili(istatistikDugmesi);
      govde.replaceChildren(v.el("p", { sinif: "soluk" }, cev("Yükleniyor…")));
      let s;
      try { s = await oku("ing_istatistik"); } catch (e) {
        if (bu === gorunum) govde.replaceChildren(v.el("p", { sinif: "hata-metni" }, e.message));
        return;
      }
      if (bu !== gorunum || kapali) return;
      const tablo = v.el("div", { sinif: "kart ing-tablo" }, s.turler.length ? v.el("table", {},
        v.el("thead", {}, v.el("tr", {}, v.el("th", {}, cev("Tür")), v.el("th", {}, cev("Sayı")), v.el("th", {}, cev("Son örnek")))),
        v.el("tbody", {}, s.turler.map((t) => v.el("tr", {}, v.el("td", {}, sunucudan(t.tur)), v.el("td", {}, t.sayi),
          v.el("td", {}, v.el("s", {}, t.son_ornek.yanlis), " → ", t.son_ornek.dogru)))))
        : v.el("p", { sinif: "soluk" }, cev("Henüz kayıtlı hata yok.")));
      const gidis = v.el("div", { sinif: "kart yigin" },
        v.el("strong", {}, cev("Ortalama puan") + (s.genel_ortalama === null ? "" : `: ${yuzde(s.genel_ortalama)}`)),
        s.puanlar.length ? s.puanlar.map((p) => v.el("div", { sinif: "ing-cubuk" },
          v.el("span", { sinif: "soluk" }, new Date(p.tarih).toLocaleDateString(YEREL, { day: "numeric", month: "short" })),
          v.el("span", {}, v.el("i", { style: `width:${p.ortalama}%` })),
          v.el("span", {}, yuzde(p.ortalama))))
          : v.el("p", { sinif: "soluk" }, cev("Henüz puan yok.")));
      govde.replaceChildren(gidis, tablo);
    }

    await sohbet();
  },
  kapat() { kapali = true; izleyici?.disconnect(); },
};
