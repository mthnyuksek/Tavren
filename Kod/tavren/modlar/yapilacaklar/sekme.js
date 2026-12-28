// Yapılacaklar sekmesi: sahip (kullanıcı / asistan) başına pano, sütun = kategori. 4 sn'de bir yoklanır, değişiklik
// yoksa çizilmez. Asistanı yalnızca buradaki "Başlat" uyandırır; ekranda görülen metnin imzası da gönderilir, kart o
// arada değiştiyse sunucu başlatmaz.

import { cev, sunucudan, YEREL } from "/js/dil.js";

const DURUM = { bekliyor: [cev("Bekliyor"), ""], basladi: [cev("Başlatıldı"), " uyari"], tamam: [cev("Tamamlandı"), " basari"] };
const tarih = (z) => new Date(z.replace(" ", "T")).toLocaleString(YEREL, // "2026-12-26 14:05" → "26.12 14:05"
  { day: "2-digit", month: "2-digit", hour: "2-digit", minute: "2-digit" });
const UZUN = 280; // bundan uzun açıklama kısaltılır, "Devamını göster" ile açılır
const STIL = `
.yp { min-width: 0; }
.yp-ust { display: flex; gap: 8px; align-items: center; justify-content: space-between; flex-wrap: wrap; margin-bottom: 14px; }
.yp-ust .alt-sekmeler { margin: 0; }
.yp-tahta { display: flex; gap: 12px; align-items: flex-start; overflow-x: auto; padding-bottom: 12px; }
.yp-sutun { flex: 0 0 272px; min-width: 0; background: var(--yuzey-2); border: 1px solid var(--cizgi);
  border-radius: var(--yaricap); padding: 10px; display: flex; flex-direction: column; gap: 8px; }
.yp-sutun.hedef { border-color: var(--vurgu); }
.yp-sutun-ust { display: flex; align-items: center; gap: 6px; padding: 0 2px; }
.yp-sutun-ust strong { flex: 1; min-width: 0; overflow-wrap: anywhere; }
.yp-sutun.tasinan { opacity: .75; position: relative; z-index: 2; box-shadow: 0 8px 24px rgba(0, 0, 0, .35); }
.yp-sutun.once { box-shadow: -7px 0 0 -3px var(--vurgu); }
.yp-sutun.sonra { box-shadow: 7px 0 0 -3px var(--vurgu); }
.yp-tahta.tasiniyor { scroll-snap-type: none !important; user-select: none; -webkit-user-select: none; }
.yp-tutamac { flex: none; width: 26px; height: 30px; padding: 0; border: 0; background: none; color: var(--soluk); cursor: grab;
  font: 700 16px/1 var(--yazi); touch-action: none; -webkit-touch-callout: none; user-select: none; -webkit-user-select: none; }
.yp-tahta.tasiniyor .yp-tutamac, .yp-tutamac:active { cursor: grabbing; }
.yp-ok { display: none; }
.yp-kart { background: var(--yuzey); border: 1px solid var(--cizgi); border-radius: var(--yaricap-kucuk); padding: 10px;
  display: flex; flex-direction: column; gap: 8px; }
.yp-kart[draggable=true] { cursor: grab; }
.yp-kart.suruklenen { opacity: .45; }
.yp-kart.tamam .yp-ad { text-decoration: line-through; color: var(--soluk); }
.yp-kart-ust { display: flex; gap: 8px; align-items: flex-start; }
.yp-ad { flex: 1; min-width: 0; overflow-wrap: anywhere; font-weight: 600; }
.yp-metin { white-space: pre-wrap; overflow-wrap: anywhere; font-size: .9em; color: var(--soluk); }
.yp-tik { flex: none; width: 22px; height: 22px; margin-top: 1px; padding: 0; border-radius: 50%; cursor: pointer;
  border: 2px solid var(--cizgi-guclu); background: none; color: transparent; font: 700 13px/1 var(--yazi); }
.yp-tik:hover { border-color: var(--basari); }
.yp-tik[aria-checked=true] { background: var(--basari); border-color: var(--basari); color: var(--arka); }
.yp-alt { display: flex; gap: 6px; align-items: center; flex-wrap: wrap; }
.yp-sec { display: inline-flex; gap: 6px; align-items: center; font-size: .87em; cursor: pointer; margin-left: auto; }
.yp-baglanti { font: inherit; font-size: .87em; align-self: flex-start; padding: 0; border: 0; background: none;
  color: var(--metin); text-decoration: underline; cursor: pointer; }
.yp-sutun summary { cursor: pointer; font-size: .87em; color: var(--soluk); padding: 4px 2px; }
.yp-sutun details[open] > .yp-kart { margin-top: 8px; }
.yp dialog { width: min(520px, calc(100vw - 24px)); max-height: 88vh; overflow-y: auto; padding: 18px; color: var(--metin);
  background: var(--yuzey); border: 1px solid var(--cizgi-guclu); border-radius: var(--yaricap); }
.yp dialog::backdrop { background: rgba(0, 0, 0, .55); }
.yp dialog form { display: flex; flex-direction: column; gap: 12px; }
.yp dialog h3 { margin: 0; }
.yp dialog label { display: flex; flex-direction: column; gap: 4px; font-size: .92em; }
@media (max-width: 760px) {
  .yp-tahta { scroll-snap-type: x proximity; }
  .yp-sutun { flex-basis: min(84vw, 320px); scroll-snap-align: start; }
  .yp-tik { width: 28px; height: 28px; margin-top: 0; }
  .yp .dugme.kucuk { min-height: 38px; }
  .yp-sec { min-height: 38px; }
  .yp-tutamac { width: 34px; height: 38px; }
}
@media (max-width: 760px), (hover: none) {
  .yp .yp-ok { display: inline-flex; min-width: 34px; padding: 0 8px; justify-content: center; }
}
`;
let sayac = null;
let acik = null; // açık sekmenin nesnesi: sekme kapanıp yeniden açılırsa eski işler yeni ekrana dokunmasın

export default {
  async ac(kok, v) {
    const ben = acik = {};
    const asistan = v.asistanAdi();
    const SAHIPLER = [["kullanici", "Metehan"], ["asistan", asistan]];
    let sahip = v.taslak.al("sahip") === "asistan" ? "asistan" : "kullanici";
    let veri = null, suruklenen = null, sutunTasiniyor = false;
    const secili = new Map();   // kart no → seçildiğinde görülen metnin imzası
    const uzunAcik = new Set(), tamamAcik = new Set();

    const sekmeler = v.el("div", { sinif: "alt-sekmeler", role: "tablist" });
    const eylemler = v.el("div", { sinif: "satir" });
    const tahta = v.el("div", { sinif: "yp-tahta" }, v.el("p", { sinif: "soluk" }, cev("Yükleniyor…")));
    const pencere = v.el("dialog", {});
    kok.replaceChildren(v.el("div", { sinif: "yp" }, v.el("style", {}, STIL),
      v.el("div", { sinif: "yp-ust" }, sekmeler, eylemler), tahta, pencere));

    const dugme = (metin, onclick, sinif = "", ek = {}) =>
      v.el("button", { type: "button", sinif: `dugme kucuk ${sinif}`.trim(), onclick, ...ek }, metin);

    // Aracı çalıştırır; hata olsa da panoyu tazeler (kart başka yerden değişmiş olabilir). Başarılıysa true.
    const yap = async (arac, girdi, mesaj) => {
      let tamam = false;
      try {
        const sonuc = await v.arac(`yapilacaklar_${arac}`, girdi);
        if (mesaj) v.bildir(mesaj === true ? sunucudan(sonuc) : mesaj);
        tamam = true;
      } catch (e) { v.bildir(e.message, true); }
      await yenile();
      return tamam;
    };
    // Düğme iş bitene kadar kapalı kalır (asıl çift basış koruması sunucuda).
    const kilitli = (is) => async (e) => {
      const d = e.currentTarget;
      if (d.disabled) return;
      d.disabled = true;
      try { await is(); } finally { d.disabled = false; }
    };

    // ---------------------------------------------------------------- pencereler
    const form = (baslik, alanlar, kaydet, ekDugme = null) => {
      const gonder = v.el("button", { type: "submit", sinif: "dugme birincil" }, cev("Kaydet"));
      pencere.replaceChildren(v.el("form", {
        onsubmit: async (e) => {
          e.preventDefault();
          if (gonder.disabled) return;
          gonder.disabled = true;
          try { if (await kaydet()) pencere.close(); } finally { gonder.disabled = false; }
        },
      }, v.el("h3", {}, baslik), ...alanlar,
      v.el("div", { sinif: "satir" }, gonder, dugme(cev("Vazgeç"), () => pencere.close(), "hayalet"), ekDugme)));
      pencere.showModal();
    };
    const alan = (ad, girdi) => v.el("label", {}, ad, girdi);
    const secim = (secenekler, deger) => {
      const s = v.el("select", {}, ...secenekler.map(([d, ad]) => v.el("option", { value: d }, ad)));
      s.value = String(deger);
      return s;
    };
    const kategoriler = () => veri.kategoriler.map((k) => [k.id, k.ad]);

    const kartFormu = (k, kategori) => {
      const baslik = v.el("input", { type: "text", maxlength: 160, required: true });
      baslik.value = k?.baslik || "";
      const aciklama = v.metinKutusu({ satir: 4, azamiSatir: 12, deger: k?.aciklama || "",
        yerTutucu: sahip === "asistan" ? cev`${asistan} işi bu metinden yapar; açık yaz` : cev("İsteğe bağlı") });
      const kat = secim(kategoriler(), k?.kategori ?? kategori);
      const kim = secim(SAHIPLER, k?.sahip ?? sahip);
      if (k?.durum === "basladi") kim.disabled = true;
      const sil = k && dugme(cev("Sil"), kilitli(async () => {
        if (confirm(cev`"${k.baslik}" silinsin mi? Geri alınamaz.`) && await yap("sil", { id: k.id })) pencere.close();
      }), "tehlike");
      form(k ? cev`Kart #${k.id}` : cev("Yeni kart"),
        [alan(cev("İş"), baslik), alan(cev("Açıklama"), aciklama), alan(cev("Kategori"), kat), alan(cev("Kim yapacak"), kim)],
        () => {
          const g = { baslik: baslik.value, aciklama: aciklama.value, kategori: Number(kat.value), sahip: kim.value };
          return k ? yap("duzenle", { id: k.id, ...g }) : yap("ekle", g);
        }, sil);
      if (!k) baslik.focus();
    };

    const kategoriFormu = (k) => {
      const ad = v.el("input", { type: "text", maxlength: 40, required: true });
      ad.value = k?.ad || "";
      const alanlar = [alan(cev("Ad"), ad)];
      let sil = null;
      if (k && veri.kategoriler.length > 1) {
        const adet = veri.kartlar.filter((x) => x.kategori === k.id).length;
        const hedef = secim(kategoriler().filter(([id]) => id !== k.id), veri.kategoriler.find((x) => x.id !== k.id).id);
        if (adet) alanlar.push(alan(cev`Silinirse ${adet} kartın (iki listede toplam) taşınacağı kategori`, hedef));
        sil = dugme(cev("Kategoriyi sil"), kilitli(async () => {
          if (!confirm(cev`"${k.ad}" kategorisi silinsin mi?`)) return;
          if (await yap("kategori", { islem: "sil", kategori: k.id, hedef: Number(hedef.value) }, true)) pencere.close();
        }), "tehlike");
      }
      form(k ? cev("Kategoriyi düzenle") : cev("Yeni kategori"), alanlar,
        () => yap("kategori", k ? { islem: "adlandir", kategori: k.id, ad: ad.value } : { islem: "ekle", ad: ad.value }), sil);
      ad.focus();
    };

    // ---------------------------------------------------------------- pano
    const baslat = (kartlar) => yap("baslat", { kartlar },
      kartlar.length > 1 ? cev`${asistan} uyandırıldı: ${kartlar.length} iş` : cev`${asistan} uyandırıldı`);

    const kartCiz = (k) => {
      const tamam = k.durum === "tamam";
      const kisalt = k.aciklama.length > UZUN && !uzunAcik.has(k.id);
      const [durumAdi, renk] = DURUM[k.durum];
      const zaman = k.durum === "basladi" ? k.baslama : k.bitis;
      const alt = [];
      if (k.sahip === "asistan" || tamam) {
        alt.push(v.el("span", { sinif: `cip${renk}` }, durumAdi + (zaman ? ` · ${tarih(zaman)}` : "")));
      }
      if (k.ekleyen === "asistan") alt.push(v.el("span", { sinif: "cip" }, cev`${asistan} ekledi`));
      const kart = v.el("div", { sinif: `yp-kart${tamam ? " tamam" : ""}`, "data-no": k.id },
        v.el("div", { sinif: "yp-kart-ust" },
          v.el("button", { type: "button", sinif: "yp-tik", role: "checkbox", "aria-checked": String(tamam),
            title: tamam ? cev("Tamamlandı işaretini kaldır") : cev("Tamamlandı işaretle"), "aria-label": cev`Tamamlandı: ${k.baslik}`,
            onclick: kilitli(() => yap("tamamla", { id: k.id, geri_al: tamam })) }, "✓"),
          v.el("span", { sinif: "yp-ad" }, k.baslik),
          dugme("⋯", () => kartFormu(k), "hayalet", { title: cev("Düzenle, taşı, sil"), "aria-label": cev`Düzenle: ${k.baslik}` })),
        k.aciklama && v.el("div", { sinif: "yp-metin" }, kisalt ? k.aciklama.slice(0, UZUN) + "…" : k.aciklama),
        k.aciklama.length > UZUN && v.el("button", { type: "button", sinif: "yp-baglanti", onclick: () => {
          if (!uzunAcik.delete(k.id)) uzunAcik.add(k.id);
          ciz();
        } }, kisalt ? cev("Devamını göster") : cev("Kısalt")),
        k.not && v.el("div", { sinif: "yp-metin" }, cev`Not: ${k.not}`),
        alt.length > 0 && v.el("div", { sinif: "yp-alt" }, ...alt));
      if (k.sahip === "asistan" && k.durum === "bekliyor") {
        const kutu = v.el("input", { type: "checkbox", onchange: () => {
          if (kutu.checked) secili.set(k.id, k.imza); else secili.delete(k.id);
          ustCiz();
        } });
        kutu.checked = secili.has(k.id);
        kart.append(v.el("div", { sinif: "yp-alt" },
          dugme(cev("▶ Başlat"), kilitli(() => baslat([{ id: k.id, imza: k.imza }])), "birincil"),
          v.el("label", { sinif: "yp-sec" }, kutu, cev("Seç"))));
      } else if (k.durum === "basladi") {
        kart.append(v.el("div", { sinif: "yp-alt" }, dugme(cev("Bekliyora al"), kilitli(async () => {
          if (confirm(cev`Kart yeniden başlatılabilir olur. ${asistan} şu an bu işi yapıyorsa durmaz. Devam edilsin mi?`)) {
            await yap("duzenle", { id: k.id, beklet: true });
          }
        }), "hayalet")));
      }
      if (!tamam && matchMedia("(hover: hover)").matches) { // dokunmatikte taşıma ⋯ penceresinden
        kart.draggable = true;
        kart.addEventListener("dragstart", (e) => {
          suruklenen = k.id;
          e.dataTransfer.effectAllowed = "move";
          e.dataTransfer.setData("text/plain", k.baslik);
          kart.classList.add("suruklenen");
        });
        kart.addEventListener("dragend", () => { suruklenen = null; ciz(); });
      }
      return kart;
    };

    // Sütun taşıma. Kart sürüklemesinden ayrıdır: işaretçi olaylarıyla çalışır, dokunmatikte de aynıdır.
    const kategoriTasi = async (id, once) => {
      const liste = veri.kategoriler, sira = liste.findIndex((k) => k.id === id);
      if (sira < 0 || once === id || (liste[sira + 1]?.id ?? null) === once) return;
      const [kat] = liste.splice(sira, 1);  // ekranda hemen yer değiştirir; sunucu reddederse yap() eski sırayı getirir
      liste.splice(once === null ? liste.length : liste.findIndex((k) => k.id === once), 0, kat);
      veri.surum = null;
      ciz();
      await yap("kategori_tasi", { kategori: id, once });
    };
    const birKay = async (id, yon) => {
      const liste = veri.kategoriler, yeni = liste.findIndex((k) => k.id === id) + yon;
      if (yeni < 0 || yeni >= liste.length) return;
      const is = kategoriTasi(id, yon < 0 ? liste[yeni].id : liste[yeni + 1]?.id ?? null);
      tahta.querySelector(`[data-kategori="${id}"]`)?.scrollIntoView({ inline: "nearest", block: "nearest" });
      await is;
    };
    const sutunSurukle = (e, sutun, id) => {
      if (e.button !== 0 || !e.isPrimary || sutunTasiniyor || veri.kategoriler.length < 2) return;
      const basX = e.clientX, basKayma = tahta.scrollLeft;
      let x = basX, basladi = false, kare = 0, once;  // once: önüne konacak sütun, null = sona, undefined = yeri aynı
      const digerleri = () => [...tahta.querySelectorAll(".yp-sutun")].filter((s) => s !== sutun);
      const temizle = () => { for (const s of digerleri()) s.classList.remove("once", "sonra"); };
      const yerlestir = () => {
        sutun.style.transform = `translateX(${x - basX + tahta.scrollLeft - basKayma}px)`;
        temizle();
        const liste = digerleri();
        const sonraki = liste.find((s) => { const r = s.getBoundingClientRect(); return x < r.left + r.width / 2; });
        const no = sonraki ? Number(sonraki.dataset.kategori) : null;
        const sira = veri.kategoriler.findIndex((k) => k.id === id);
        once = (veri.kategoriler[sira + 1]?.id ?? null) === no ? undefined : no;
        if (once !== undefined) (sonraki || liste.at(-1)).classList.add(sonraki ? "once" : "sonra");
      };
      const kay = () => {  // kenara yaklaşınca pano kayar (telefonda öbür sütunlar ekranın dışında)
        const r = tahta.getBoundingClientRect(), pay = 56, azami = tahta.scrollWidth - tahta.clientWidth;
        const hiz = x < r.left + pay ? -12 : x > r.right - pay ? 12 : 0;
        const yeni = Math.max(0, Math.min(kaymaSiniri, azami, tahta.scrollLeft + hiz));
        if (hiz && yeni !== tahta.scrollLeft) { tahta.scrollLeft = yeni; yerlestir(); }
        kare = requestAnimationFrame(kay);
      };
      const kaymaSiniri = tahta.scrollWidth - tahta.clientWidth;  // taşınan sütun panoyu genişletip sonsuza kaydırmasın
      const tasi = (o) => {
        if (o.pointerId !== e.pointerId) return;
        x = o.clientX;
        if (!basladi) {
          if (Math.abs(x - basX) < 6) return;
          basladi = sutunTasiniyor = true;
          tahta.classList.add("tasiniyor");
          sutun.classList.add("tasinan");
          kare = requestAnimationFrame(kay);
        }
        o.preventDefault();
        yerlestir();
      };
      const bitir = (o, birak) => {
        if (o?.pointerId !== undefined && o.pointerId !== e.pointerId) return;
        cancelAnimationFrame(kare);
        for (const [ad, f] of dinleyiciler) removeEventListener(ad, f);
        if (!basladi) return;
        temizle();
        tahta.classList.remove("tasiniyor");
        sutun.classList.remove("tasinan");
        sutun.style.transform = "";
        sutunTasiniyor = false;
        if (acik !== ben) return;
        if (birak && once !== undefined) kategoriTasi(id, once);
        else ciz();
      };
      const dinleyiciler = [["pointermove", tasi], ["pointerup", (o) => bitir(o, true)], ["pointercancel", (o) => bitir(o, false)],
        ["blur", () => bitir(null, false)], ["keydown", (o) => { if (o.key === "Escape") bitir(null, false); }]];
      for (const [ad, f] of dinleyiciler) addEventListener(ad, f);
    };

    const sutunCiz = (kat, sira, hepsi) => {
      const kartlar = veri.kartlar.filter((k) => k.kategori === kat.id && k.sahip === sahip);
      const acikKartlar = kartlar.filter((k) => k.durum !== "tamam");
      const bitenler = kartlar.filter((k) => k.durum === "tamam").sort((a, b) => b.bitis.localeCompare(a.bitis));
      const tasinir = hepsi.length > 1;
      const ok = (yon, simge, ad) => dugme(simge, () => birKay(kat.id, yon), "hayalet yp-ok",
        { title: ad, "aria-label": `${ad}: ${kat.ad}`, disabled: !hepsi[sira + yon] });
      const tutamac = tasinir && v.el("button", { type: "button", sinif: "yp-tutamac",
        title: cev("Sürükleyerek yerini değiştir (klavyede ← →)"), "aria-label": cev`Yerini değiştir: ${kat.ad}`,
        onkeydown: async (e) => {
          const yon = { ArrowLeft: -1, ArrowRight: 1 }[e.key];
          if (!yon) return;
          e.preventDefault();
          await birKay(kat.id, yon);
          tahta.querySelector(`[data-kategori="${kat.id}"] .yp-tutamac`)?.focus();
        } }, "⠿");
      const sutun = v.el("section", { sinif: "yp-sutun", "aria-label": kat.ad, "data-kategori": kat.id },
        v.el("div", { sinif: "yp-sutun-ust" }, tutamac, v.el("strong", {}, kat.ad), v.el("span", { sinif: "cip" }, acikKartlar.length),
          tasinir && ok(-1, "‹", cev("Sola taşı")), tasinir && ok(1, "›", cev("Sağa taşı")),
          dugme("⋯", () => kategoriFormu(kat), "hayalet",
            { title: cev("Kategoriyi adlandır ya da sil"), "aria-label": cev`Kategori: ${kat.ad}` })),
        ...acikKartlar.map(kartCiz),
        dugme(cev("＋ Kart ekle"), () => kartFormu(null, kat.id), "hayalet"),
        bitenler.length > 0 && v.el("details", { open: tamamAcik.has(kat.id), ontoggle: (e) => {
          if (e.currentTarget.open) tamamAcik.add(kat.id); else tamamAcik.delete(kat.id);
        } }, v.el("summary", {}, cev`Tamamlananlar (${bitenler.length})`), ...bitenler.map(kartCiz)));
      if (tutamac) tutamac.addEventListener("pointerdown", (e) => sutunSurukle(e, sutun, kat.id));
      sutun.addEventListener("dragover", (e) => {
        if (suruklenen === null) return;
        e.preventDefault();
        sutun.classList.add("hedef");
      });
      sutun.addEventListener("dragleave", (e) => { if (!sutun.contains(e.relatedTarget)) sutun.classList.remove("hedef"); });
      sutun.addEventListener("drop", (e) => {
        if (suruklenen === null) return;
        e.preventDefault();
        const no = suruklenen;
        const sonraki = [...sutun.querySelectorAll(":scope > .yp-kart")].find((d) => {
          const r = d.getBoundingClientRect();
          return Number(d.dataset.no) !== no && e.clientY < r.top + r.height / 2;
        });
        yap("tasi", { id: no, kategori: kat.id, once: sonraki ? Number(sonraki.dataset.no) : null });
      });
      return sutun;
    };

    const ustCiz = () => {
      sekmeler.replaceChildren(...SAHIPLER.map(([ad, baslik]) => {
        const adet = veri.kartlar.filter((k) => k.sahip === ad && k.durum !== "tamam").length;
        return v.el("button", { type: "button", role: "tab", "aria-selected": String(sahip === ad),
          sinif: sahip === ad ? "etkin" : "", onclick: () => {
            sahip = ad;
            v.taslak.kaydet("sahip", ad);
            tahta.scrollLeft = 0;
            ciz();
          } }, `${baslik} (${adet})`);
      }));
      eylemler.replaceChildren(...[
        sahip === "asistan" && secili.size > 0 && dugme(cev`▶ Seçilenleri başlat (${secili.size})`,
          kilitli(() => baslat([...secili].map(([id, imza]) => ({ id, imza })))), "birincil"),
        dugme(cev("＋ Kategori"), () => kategoriFormu(null)),
      ].filter(Boolean));
    };

    const ciz = () => {
      if (!veri || suruklenen !== null || sutunTasiniyor) return; // sürüklerken pano yeniden çizilmesin
      // Artık başlatılamayan ya da metni değişen kartın seçimi düşer: kullanıcı yeni metni görüp yeniden seçsin.
      for (const [id, imza] of secili) {
        if (!veri.kartlar.some((k) => k.id === id && k.imza === imza && k.durum === "bekliyor" && k.sahip === "asistan")) {
          secili.delete(id);
        }
      }
      ustCiz();
      const x = tahta.scrollLeft;
      tahta.replaceChildren(...veri.kategoriler.map(sutunCiz));
      tahta.scrollLeft = x;
    };

    let mesgul = null, yeniden = false;
    const oku = async () => {
      try {
        const yeni = JSON.parse(await v.arac("yapilacaklar_panel", { surum: veri?.surum }));
        if (acik !== ben || !yeni.surum) return;
        veri = yeni;
        ciz();
      } catch (e) {
        if (!veri && acik === ben) tahta.replaceChildren(v.el("p", { sinif: "soluk" }, e.message));
      }
    };
    // Yoklama sürerken gelen istek kaybolmaz: bitince bir kez daha okunur.
    const yenile = () => {
      if (mesgul) { yeniden = true; return mesgul; }
      mesgul = (async () => {
        do { yeniden = false; await oku(); } while (yeniden && acik === ben);
      })().finally(() => { mesgul = null; });
      return mesgul;
    };
    await yenile();
    if (acik !== ben) return;
    clearInterval(sayac);
    sayac = setInterval(() => { if (!document.hidden) yenile(); }, 4000);
  },
  kapat() { acik = null; clearInterval(sayac); sayac = null; },
};
