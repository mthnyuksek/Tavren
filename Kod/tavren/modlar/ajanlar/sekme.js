// Ajanlar sekmesi: arka plandaki ajan işlerini canlıya yakın izler (3 sn yoklama, model çağrılmaz).
// "Çalışanlar" ve "Eski görevler" alt sekmeleri: biten, hata veren ve durdurulan iş kendiliğinden eskilere geçer.

import { cev, sunucudan } from "/js/dil.js";

const DURUM = { calisiyor: [cev("Çalışıyor"), "#5b9cff"], bitti: [cev("Bitti"), "#34b97a"], hata: [cev("Hata"), "#e5534b"],
  durduruldu: [cev("Durduruldu"), "#8d93a3"] };
const STIL = `
.aj { max-width: 900px; min-width: 0; overflow-x: hidden; overflow-wrap: anywhere; }
.aj-is { cursor: pointer; text-align: left; width: 100%; }
.aj-is.secili { outline: 2px solid #5b9cff; }
.aj-ust { display: flex; gap: 8px; align-items: center; justify-content: space-between; flex-wrap: wrap; }
.aj-rozet { font-size: .8em; padding: 2px 8px; border-radius: 99px; color: #fff; white-space: nowrap; }
.aj-akis { max-height: 55vh; overflow: auto; display: flex; flex-direction: column; gap: 6px; }
.aj-arac { font-family: monospace; font-size: .85em; opacity: .75; overflow-wrap: anywhere; }
.aj-hata { font-size: .85em; color: #e5534b; overflow-wrap: anywhere; }
.aj-kim { display: inline-flex; gap: 6px; align-items: center; font-weight: 600; font-size: .88em; }
.aj-kim::before { content: ""; width: 9px; height: 9px; border-radius: 50%; background: var(--aj-renk); }
.aj-baslik { display: flex; gap: 4px 10px; align-items: center; flex-wrap: wrap; min-width: 0; }
.aj-metin { overflow-wrap: anywhere; min-width: 0; }
`;
let sayac = null;
let acik = false;

export default {
  async ac(kok, v) {
    acik = true;
    let gorunum = "calisan", imza = "";
    const secili = { calisan: null, eski: null };
    const altSekmeler = v.el("div", { sinif: "alt-sekmeler", role: "tablist" });
    const liste = v.el("div", { sinif: "yigin" });
    const ayrinti = v.el("div", { sinif: "yigin" });
    kok.replaceChildren(v.el("div", { sinif: "aj yigin" }, v.el("style", {}, STIL), altSekmeler, ayrinti, liste));

    const rozet = (d) => {
      const [ad, renk] = DURUM[d] || [d, "#8d93a3"];
      return v.el("span", { sinif: "aj-rozet", style: `background:${renk}` }, ad);
    };

    const ust = (i) => v.el("div", { sinif: "aj-ust" },
      v.el("div", { sinif: "aj-baslik" },
        v.el("span", { sinif: "aj-kim", style: `--aj-renk:${i.renk}` }, `${i.no} · ${i.ajan_adi}`),
        v.el("strong", {}, i.baslik)),
      rozet(i.durum));

    const altSekmeCiz = (sayilar) => altSekmeler.replaceChildren(
      ...[["calisan", cev("Çalışanlar")], ["eski", cev("Eski görevler")]].map(([ad, baslik]) => v.el("button", {
        type: "button", role: "tab", "aria-selected": String(gorunum === ad), sinif: gorunum === ad ? "etkin" : "",
        onclick: () => { gorunum = ad; imza = ""; altSekmeCiz(sayilar); yenile(); },
      }, ad === "calisan" && sayilar.calisan ? `${baslik} (${sayilar.calisan})` : baslik)));

    const ciz = async () => {
      const cizilen = gorunum;
      const hepsi = JSON.parse(await v.arac("ajan_durum", { json: true }));
      if (cizilen !== gorunum) return; // beklerken alt sekme değişti
      const calisanlar = hepsi.filter((i) => i.durum === "calisiyor");
      const isler = gorunum === "calisan" ? calisanlar : hepsi.filter((i) => i.durum !== "calisiyor");
      altSekmeCiz({ calisan: calisanlar.length });
      if (!isler.some((i) => i.no === secili[gorunum])) secili[gorunum] = isler.length ? isler[0].no : null;
      const no = secili[gorunum];
      if (no === null) {
        ayrinti.replaceChildren();
        imza = "";
        liste.replaceChildren(v.el("p", { sinif: "soluk" }, gorunum === "calisan"
          ? cev`Şu anda çalışan ajan yok. ${v.asistanAdi()}'ya bir iş ver, burada görünür.`
          : cev("Henüz biten görev yok.")));
        return;
      }
      liste.replaceChildren(...isler.map((i) => v.el("button", {
        type: "button", sinif: `kart aj-is${i.no === no ? " secili" : ""}`,
        onclick: () => { secili[gorunum] = i.no; imza = ""; yenile(); },
      }, ust(i), v.el("div", { sinif: "soluk" }, [i.model, i.basladi.replace("T", " ")].filter(Boolean).join(" · ")))));
      const d = JSON.parse(await v.arac("ajan_durum", { no, json: true }));
      if (cizilen !== gorunum) return;
      const yeni = `${d.no}:${d.durum}:${d.adim}:${d.olaylar.at(-1)?.metin.length}:${d.uyari}`;
      if (yeni === imza) return;
      imza = yeni;
      const akis = v.el("div", { sinif: "aj-akis" }, ...d.olaylar.map((o) => o.tur === "yazi"
        ? v.el("div", { sinif: "aj-metin" }, v.markdown(o.metin))
        : v.el("div", { sinif: o.tur === "hata" ? "aj-hata" : "aj-arac" }, o.metin)));
      const parcalar = [
        ust(d),
        v.el("div", { sinif: "soluk" }, [d.model, d.klasor, cev`izin: ${sunucudan(d.izin)}`, cev`${d.adim} adım`,
          d.maliyet ? `~$${d.maliyet.toFixed(2)}` : ""].filter(Boolean).join(" · ")),
        v.el("details", {}, v.el("summary", {}, cev("Verilen görev")), v.markdown(d.gorev)),
        akis,
      ];
      if (d.uyari) parcalar.push(v.el("p", {}, `⚠ ${sunucudan(d.uyari)}`));
      if (d.durum !== "calisiyor" && d.sonuc) parcalar.push(v.el("h4", {}, cev("Sonuç")), v.markdown(d.sonuc));
      if (d.reddedilen.length) {
        parcalar.push(v.el("p", { sinif: "soluk" }, cev`İzinsiz kaldığı için yapamadığı: ${d.reddedilen.join(", ")}`));
      }
      if (d.durum === "calisiyor") {
        parcalar.push(v.el("button", { sinif: "dugme", onclick: async () => {
          if (!confirm(cev`İş ${d.no} durdurulsun mu?`)) return;
          try { await v.arac("ajan_durdur", { no: d.no }); imza = ""; yenile(); } catch (e) { v.bildir(e.message, true); }
        } }, cev("Durdur")));
      }
      ayrinti.replaceChildren(v.el("div", { sinif: "kart yigin" }, ...parcalar));
      akis.scrollTop = akis.scrollHeight;
    };

    let mesgul = false, yeniden = false;
    const yenile = async () => {
      if (!acik) return;
      if (mesgul) { yeniden = true; return; } // tıklama yoklamaya denk gelirse kaybolmasın
      mesgul = true;
      try { await ciz(); } catch (e) { ayrinti.replaceChildren(v.el("p", { sinif: "soluk" }, e.message)); }
      finally { mesgul = false; }
      if (yeniden) { yeniden = false; await yenile(); }
    };
    await yenile();
    clearInterval(sayac);
    sayac = setInterval(() => { if (!document.hidden) yenile(); }, 3000);
  },
  kapat() { acik = false; clearInterval(sayac); sayac = null; },
};
