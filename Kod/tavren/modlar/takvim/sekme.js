// Takvim modu sekmesi (v0.17): ay / hafta görünümü, seçili günün listesi, ekle/düzenle/sil formu, tamamlandı
// işareti, tekrarın tek gününü atlama, odak sayacı, .ics indirme. Veri yalnızca modun kendi araçlarıyla
// (v.arac → takvim_*) okunur ve yazılır; asistan da aynı araçları kullanır. Asistanın değişikliği 15 sn'lik
// yoklamayla (ve sekmeye dönünce) görünür.
import { cev, dil, YEREL } from "/js/dil.js";

const KAT = {
  ders: [cev("Ders"), "#5b9cff"], kodlama: [cev("Kodlama"), "#a48bff"], ekransiz: [cev("Ekransız"), "#34b97a"],
  kisisel: [cev("Kişisel"), "#ee9b2f"], diger: [cev("Diğer"), "#8d93a3"],
};
const ONC = { dusuk: cev("Düşük"), normal: cev("Normal"), yuksek: cev("Yüksek") };
const gunAdi = (n, boy) => new Date(2023, 0, 1 + n).toLocaleDateString(YEREL, { weekday: boy });   // 1 Ocak 2023 pazar
const GUN_KISA = [0, 1, 2, 3, 4, 5, 6].map((n) => gunAdi(n, "short"));          // getDay() sırası
const GUN_KOD = ["paz", "pzt", "sal", "car", "per", "cum", "cmt"];
const ILK_GUN = { paz: 0, pzt: 1, cmt: 6 };
const HATIRLATMA = [["", cev("Yok")], ["0", cev("Tam saatinde")], ["5", cev("5 dk önce")], ["10", cev("10 dk önce")], ["30", cev("30 dk önce")],
  ["60", cev("1 saat önce")], ["ozel", cev("Özel…")]];
const TEKRAR = [["", cev("Tekrar yok")], ["gunluk", cev("Her gün")], ["haftaici", cev("Hafta içi")], ["haftalik", cev("Haftalık (günleri seç)")], ["aylik", cev("Her ay")]];
const SAYAC_ANAHTARI = "asistan-takvim-sayac";
const GORUNUM_ANAHTARI = "asistan-takvim-gorunum";
const YOKLAMA_MS = 15000;

const iki = (n) => String(n).padStart(2, "0");
const isoGun = (d) => `${d.getFullYear()}-${iki(d.getMonth() + 1)}-${iki(d.getDate())}`;
const gunDen = (s) => { const [y, a, g] = s.split("-").map(Number); return new Date(y, a - 1, g); };
const gunEkle = (d, n) => new Date(d.getFullYear(), d.getMonth(), d.getDate() + n);
const haftaBasi = (d, ilk) => gunEkle(d, -((d.getDay() - ilk + 7) % 7));
const uzunGun = (s) => gunDen(s).toLocaleDateString(YEREL, { day: "numeric", month: "long", weekday: "long" });
const depo = {
  al(a) { try { return JSON.parse(localStorage.getItem(a) || "null"); } catch { return null; } },
  koy(a, v) { try { v === null ? localStorage.removeItem(a) : localStorage.setItem(a, JSON.stringify(v)); } catch { /* özel pencere */ } },
};

const STIL = `
.tk { --tk-hucre: 76px; max-width: 980px; }
.tk-ust { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; margin-bottom: 12px; }
.tk-ust h2 { margin: 0; font-size: 1.25em; flex: 1 1 auto; min-width: 140px; }
.tk-ust .dugme { min-height: 40px; }
.tk-gezin { display: inline-flex; gap: 4px; }
.tk-gezin .dugme { width: 40px; padding: 0; justify-content: center; }
.tk-sec { display: inline-flex; border: 1px solid var(--cizgi); border-radius: 999px; overflow: hidden; }
.tk-sec button { background: none; border: 0; color: var(--soluk); padding: 0 14px; min-height: 38px; font: inherit; cursor: pointer; }
.tk-sec button.etkin { background: var(--vurgu-zemin); color: var(--metin); font-weight: 600; }
.tk-izgara { display: grid; grid-template-columns: repeat(7, minmax(0, 1fr)); gap: 4px; }
.tk-gunbas { text-align: center; font-size: .78em; color: var(--soluk); padding: 2px 0 4px; }
.tk-hucre { min-height: var(--tk-hucre); border: 1px solid var(--cizgi); border-radius: 10px; background: var(--yuzey);
  padding: 4px 5px; text-align: left; font: inherit; color: inherit; cursor: pointer; display: flex; flex-direction: column; gap: 2px; min-width: 0; }
.tk-hucre.disari { opacity: .45; }
.tk-hucre.secili { border-color: var(--vurgu); box-shadow: 0 0 0 2px var(--vurgu-zemin); }
.tk-hucre .no { font-size: .85em; font-weight: 600; width: 24px; height: 24px; display: inline-grid; place-items: center; border-radius: 50%; }
.tk-hucre.bugun .no { background: var(--vurgu); color: var(--vurgu-metin); }
.tk-mini { font-size: .72em; line-height: 1.25; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; border-left: 3px solid var(--tk-renk);
  padding-left: 4px; border-radius: 2px; }
.tk-mini.tamam { opacity: .45; text-decoration: line-through; }
.tk-mini.gec { color: var(--tehlike); }
.tk-noktalar { display: none; gap: 3px; flex-wrap: wrap; }
.tk-nokta { width: 7px; height: 7px; border-radius: 50%; background: var(--tk-renk); }
.tk-nokta.tamam { opacity: .35; }
.tk-fazla { font-size: .7em; color: var(--soluk); }
.tk-hafta { display: grid; grid-template-columns: repeat(7, minmax(0, 1fr)); gap: 6px; }
.tk-hafta .tk-hucre { min-height: 180px; }
.tk-gun-baslik { display: flex; align-items: baseline; justify-content: space-between; gap: 8px; margin: 18px 0 8px; }
.tk-gun-baslik h3 { margin: 0; font-size: 1.05em; }
.tk-liste { list-style: none; margin: 0; padding: 0; display: flex; flex-direction: column; gap: 8px; }
.tk-oge { display: flex; gap: 10px; align-items: flex-start; background: var(--yuzey); border: 1px solid var(--cizgi);
  border-left: 5px solid var(--tk-renk); border-radius: 12px; padding: 10px 10px 10px 12px; }
.tk-oge.tamam { opacity: .55; }
.tk-oge.tamam .tk-baslik { text-decoration: line-through; }
.tk-oge.atlandi { opacity: .45; border-style: dashed; }
.tk-oge.gec { border-color: var(--tehlike); border-left-color: var(--tehlike); background: color-mix(in srgb, var(--tehlike) 7%, var(--yuzey)); }
.tk-tik { flex: none; width: 34px; height: 34px; border-radius: 50%; border: 2px solid var(--tk-renk); background: none; cursor: pointer;
  display: grid; place-items: center; color: var(--vurgu-metin); font-size: 18px; margin-top: 1px; }
.tk-oge.tamam .tk-tik { background: var(--tk-renk); }
.tk-govde { flex: 1 1 auto; min-width: 0; }
.tk-baslik { font-weight: 600; overflow-wrap: anywhere; }
.tk-alt { display: flex; flex-wrap: wrap; gap: 4px 6px; margin-top: 4px; font-size: .8em; color: var(--soluk); align-items: center; }
.tk-cip { border: 1px solid var(--cizgi); border-radius: 999px; padding: 0 7px; line-height: 1.6; white-space: nowrap; }
.tk-cip.kat { border-color: var(--tk-renk); color: var(--metin); }
.tk-cip.yuksek { border-color: var(--tehlike); color: var(--tehlike); }
.tk-cip.kim { background: var(--vurgu-zemin); border-color: transparent; color: var(--metin); }
.tk-not { margin-top: 4px; font-size: .86em; color: var(--soluk); white-space: pre-wrap; overflow-wrap: anywhere; }
.tk-eylem { display: flex; gap: 4px; flex: none; }
.tk-eylem .dugme { min-width: 40px; min-height: 40px; padding: 0 10px; justify-content: center; }
.tk-bos { color: var(--soluk); padding: 16px 4px; }
.tk-sayac { position: sticky; top: 0; z-index: 5; display: flex; align-items: center; gap: 10px; flex-wrap: wrap; margin-bottom: 12px;
  background: var(--yuzey); border: 1px solid var(--vurgu); border-radius: 14px; padding: 10px 14px; box-shadow: var(--golge-kucuk); }
.tk-sayac .sure { font-size: 1.6em; font-variant-numeric: tabular-nums; font-weight: 700; }
.tk-sayac .ad { flex: 1 1 140px; min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.tk-perde { position: fixed; inset: 0; z-index: 60; background: rgba(0,0,0,.45); display: flex; align-items: center; justify-content: center; padding: 16px; }
.tk-sayfa { background: var(--yuzey); border: 1px solid var(--cizgi); border-radius: 18px; width: 100%; max-width: 560px; max-height: 92vh;
  overflow-y: auto; padding: 18px; box-shadow: var(--golge); }
.tk-sayfa h3 { margin: 0 0 12px; }
.tk-form { display: grid; grid-template-columns: 1fr 1fr; gap: 10px 12px; }
.tk-form label { display: flex; flex-direction: column; gap: 4px; font-size: .86em; color: var(--soluk); min-width: 0; }
.tk-form label.genis { grid-column: 1 / -1; }
.tk-form input, .tk-form select, .tk-form textarea { min-height: 42px; font-size: 16px; width: 100%; box-sizing: border-box; }
.tk-form textarea { min-height: 70px; resize: vertical; }
.tk-kutucuk { flex-direction: row !important; align-items: center; gap: 8px !important; color: var(--metin) !important; font-size: .95em !important; }
.tk-form .tk-kutucuk input { width: 22px; height: 22px; min-height: 22px; flex: none; margin: 0; }
.tk-gunler { display: flex; gap: 4px; flex-wrap: wrap; }
.tk-gunler button { min-width: 44px; min-height: 40px; border-radius: 10px; border: 1px solid var(--cizgi); background: none; color: var(--metin); font: inherit; cursor: pointer; }
.tk-gunler button.etkin { background: var(--vurgu); color: var(--vurgu-metin); border-color: var(--vurgu); }
.tk-katlar { display: flex; gap: 6px; flex-wrap: wrap; }
.tk-katlar button { min-height: 38px; border-radius: 999px; border: 1px solid var(--cizgi); background: none; color: var(--metin); padding: 0 12px;
  font: inherit; cursor: pointer; display: inline-flex; align-items: center; gap: 6px; }
.tk-katlar button::before { content: ""; width: 10px; height: 10px; border-radius: 50%; background: var(--tk-renk); }
.tk-katlar button.etkin { border-color: var(--tk-renk); background: color-mix(in srgb, var(--tk-renk) 18%, transparent); font-weight: 600; }
.tk-form-alt { display: flex; gap: 8px; justify-content: flex-end; flex-wrap: wrap; margin-top: 16px; }
.tk-form-alt .dugme { min-height: 44px; }
.tk-bilgi { font-size: .8em; color: var(--soluk); margin-top: 10px; }
.tk-menu { display: flex; flex-direction: column; gap: 6px; }
.tk-menu .dugme { min-height: 46px; justify-content: flex-start; }
@media (max-width: 760px) {
  .tk { --tk-hucre: 54px; }
  .tk-izgara { gap: 2px; }
  .tk-hucre { padding: 3px; border-radius: 8px; align-items: center; }
  .tk-mini, .tk-fazla { display: none; }
  .tk-noktalar { display: flex; justify-content: center; }
  .tk-hafta { grid-template-columns: 1fr; }
  .tk-hafta .tk-hucre { min-height: 0; flex-direction: row; align-items: center; flex-wrap: wrap; padding: 8px; }
  .tk-hafta .tk-mini { display: block; flex: 1 1 100%; font-size: .85em; padding: 2px 6px; }
  .tk-hafta .tk-noktalar { display: none; }
  .tk-form { grid-template-columns: 1fr; }
  .tk-perde { align-items: flex-end; padding: 0; }
  .tk-sayfa { border-radius: 18px 18px 0 0; max-height: 94vh; padding-bottom: calc(18px + env(safe-area-inset-bottom)); }
  .tk-eylem .dugme.ikincil { display: none; }
}
`;

let S = null; // sekme durumu (her açılışta yeniden)

export default {
  async ac(kok, v) {
    if (!document.getElementById("takvim-stil")) document.head.append(v.el("style", { id: "takvim-stil" }, STIL));
    const bugun = new Date();
    S = {
      kok, v, el: v.el, veri: null, surum: null, gorunum: depo.al(GORUNUM_ANAHTARI) || "ay",
      secili: isoGun(bugun), imlec: new Date(bugun.getFullYear(), bugun.getMonth(), bugun.getDate()),
      zamanlayici: null, tik: null, yukleniyor: false,
    };
    kok.classList.add("tk");
    kok.replaceChildren(S.el("p", { sinif: "soluk" }, cev("Takvim yükleniyor…")));
    await sayacDolduMu();
    await yukle(true);
    ciz();
    S.zamanlayici = setInterval(() => { if (document.visibilityState === "visible") yenile(); }, YOKLAMA_MS);
    S.gorunurluk = () => { if (document.visibilityState === "visible") yenile(); };
    document.addEventListener("visibilitychange", S.gorunurluk);
    S.tik = setInterval(sayacTik, 1000);
  },
  kapat() {
    if (!S) return;
    clearInterval(S.zamanlayici);
    clearInterval(S.tik);
    document.removeEventListener("visibilitychange", S.gorunurluk);
    S.kok.classList.remove("tk");
    document.querySelector(".tk-perde")?.remove();
    S = null;
  },
};

// ------------------------------------------------------------------ veri
function aralik() {
  const ilk = ILK_GUN[S.veri?.ayarlar?.haftanin_ilk_gunu ?? "pzt"] ?? 1;
  if (S.gorunum === "hafta") { const b = haftaBasi(S.imlec, ilk); return [b, gunEkle(b, 6)]; }
  const b = haftaBasi(new Date(S.imlec.getFullYear(), S.imlec.getMonth(), 1), ilk);
  return [b, gunEkle(b, 41)];
}

async function arac(ad, girdi) {
  const metin = await S.v.arac(ad, { ...girdi, bicim: "json" });
  try { return JSON.parse(metin); } catch { return { mesaj: metin }; }
}

async function yukle(zorla = false) {
  const [b, s] = aralik();
  const cevap = await arac("takvim_listele", { baslangic: isoGun(b), bitis: isoGun(s), surum: zorla ? undefined : S.surum });
  if (cevap.degismedi) return false;
  S.veri = cevap;
  S.surum = cevap.surum;
  return true;
}

async function yenile() {
  if (!S || S.yukleniyor || document.querySelector(".tk-perde")) return; // form açıkken altını değiştirme
  S.yukleniyor = true;
  try { if (await yukle()) ciz(); } catch { /* bağlantı koptu: bir sonraki yoklamada */ } finally { if (S) S.yukleniyor = false; }
}

async function tazeCiz() {
  await yukle(true);
  ciz();
}

async function islem(ad, girdi, basari) {
  try {
    const c = await arac(ad, girdi);
    S.v.bildir(basari || (dil === "tr" ? c.mesaj : cev("Kaydedildi")));  // sunucunun cümlesinde Türkçe tarih var
    if (c.cakisma?.length) S.v.bildir(cev("Çakışma: ") + c.cakisma.join("; "), true);
    await tazeCiz();
    return true;
  } catch (e) {
    S.v.bildir(e.message, true);
    return false;
  }
}

const gunun = (s) => (S.veri?.ornekler || []).filter((o) => o.tarih === s);
const gorev = (id) => (S.veri?.gorevler || []).find((g) => g.id === id);

// ------------------------------------------------------------------ çizim
function ciz() {
  if (!S) return;
  const el = S.el;
  const bugun = isoGun(new Date());
  const [b] = aralik();
  const baslik = S.gorunum === "ay" ? S.imlec.toLocaleDateString(YEREL, { month: "long", year: "numeric" })
    : `${b.toLocaleDateString(YEREL, { day: "numeric", month: "short" })} – ${gunEkle(b, 6).toLocaleDateString(YEREL, { day: "numeric", month: "short", year: "numeric" })}`;
  const ust = el("div", { sinif: "tk-ust" },
    el("h2", {}, baslik),
    el("span", { sinif: "tk-gezin" },
      el("button", { sinif: "dugme", type: "button", title: cev("Önceki"), "aria-label": cev("Önceki"), onclick: () => kaydir(-1) }, "‹"),
      el("button", { sinif: "dugme", type: "button", title: cev("Sonraki"), "aria-label": cev("Sonraki"), onclick: () => kaydir(1) }, "›")),
    el("button", { sinif: "dugme", type: "button", onclick: () => gunSec(bugun, true) }, cev("Bugün")),
    el("span", { sinif: "tk-sec", role: "tablist" }, ["ay", "hafta"].map((g) => el("button", {
      type: "button", sinif: S.gorunum === g ? "etkin" : "", onclick: () => gorunumSec(g) }, g === "ay" ? cev("Ay") : cev("Hafta")))),
    el("button", { sinif: "dugme birincil", type: "button", onclick: () => formAc(null, S.secili) }, cev("+ Ekle")),
    el("button", { sinif: "dugme hayalet", type: "button", title: cev("Diğer"), "aria-label": cev("Diğer"), onclick: menuAc }, "⋯"));
  const parcalar = [sayacCubugu(), ust];
  parcalar.push(S.gorunum === "ay" ? ayIzgarasi(b, bugun) : haftaIzgarasi(b, bugun));
  parcalar.push(gunListesi(bugun));
  S.kok.replaceChildren(...parcalar.filter(Boolean));
}

function miniler(liste, sinir) {
  const el = S.el;
  const gorunen = liste.slice(0, sinir).map((o) => el("div", {
    sinif: "tk-mini" + (o.durum !== "bekliyor" ? " tamam" : "") + (o.gecikti ? " gec" : ""),
    style: `--tk-renk: ${KAT[o.kategori]?.[1] || KAT.diger[1]}`, title: o.baslik }, (o.saat ? o.saat + " " : "") + o.baslik));
  if (liste.length > sinir) gorunen.push(el("div", { sinif: "tk-fazla" }, cev`+${liste.length - sinir} daha`));
  const noktalar = el("div", { sinif: "tk-noktalar" }, liste.slice(0, 6).map((o) => el("span", {
    sinif: "tk-nokta" + (o.durum !== "bekliyor" ? " tamam" : ""), style: `--tk-renk: ${o.gecikti ? "var(--tehlike)" : (KAT[o.kategori]?.[1] || KAT.diger[1])}` })));
  return [...gorunen, noktalar];
}

function ayIzgarasi(b, bugun) {
  const el = S.el;
  const basliklar = Array.from({ length: 7 }, (_, i) => el("div", { sinif: "tk-gunbas" }, GUN_KISA[gunEkle(b, i).getDay()]));
  const hucreler = Array.from({ length: 42 }, (_, i) => {
    const d = gunEkle(b, i);
    const s = isoGun(d);
    const liste = gunun(s);
    return el("button", {
      type: "button", "aria-label": cev`${uzunGun(s)}, ${liste.length} iş`,
      sinif: "tk-hucre" + (d.getMonth() !== S.imlec.getMonth() ? " disari" : "") + (s === bugun ? " bugun" : "") + (s === S.secili ? " secili" : ""),
      onclick: () => gunSec(s) }, el("span", { sinif: "no" }, d.getDate()), miniler(liste, 3));
  });
  return el("div", { sinif: "tk-izgara" }, basliklar, hucreler);
}

function haftaIzgarasi(b, bugun) {
  const el = S.el;
  return el("div", { sinif: "tk-hafta" }, Array.from({ length: 7 }, (_, i) => {
    const d = gunEkle(b, i);
    const s = isoGun(d);
    const liste = gunun(s);
    return el("button", {
      type: "button", sinif: "tk-hucre" + (s === bugun ? " bugun" : "") + (s === S.secili ? " secili" : ""), onclick: () => gunSec(s) },
      el("span", {}, el("span", { sinif: "no" }, d.getDate()), " ", el("span", { sinif: "soluk kucuk-yazi" }, GUN_KISA[d.getDay()])),
      liste.length ? miniler(liste, 8) : el("span", { sinif: "tk-fazla" }, ""));
  }));
}

function gunListesi(bugun) {
  const el = S.el;
  const liste = gunun(S.secili);
  const yapilan = liste.filter((o) => o.durum === "tamamlandi").length;
  const on = S.secili === bugun ? cev("Bugün · ") : "";
  return el("section", {},
    el("div", { sinif: "tk-gun-baslik" },
      el("h3", {}, on + uzunGun(S.secili)),
      el("span", { sinif: "soluk kucuk-yazi" }, liste.length ? cev`${yapilan}/${liste.length} yapıldı` : "")),
    liste.length ? el("ul", { sinif: "tk-liste" }, liste.map(ogeSatiri))
      : el("p", { sinif: "tk-bos" }, cev("Bu gün boş. "), el("a", { href: "#", onclick: (e) => { e.preventDefault(); formAc(null, S.secili); } }, cev("Bir şey ekle"))));
}

function kimEtiketi(o) {
  const ad = S.v.asistanAdi?.() || cev("Asistan");
  if (o.olusturan === "asistan") return S.el("span", { sinif: "tk-cip kim", title: cev`${ad} ekledi` + (o.degistiren === "kullanici" ? cev(", sen değiştirdin") : "") }, `✦ ${ad}`);
  if (o.degistiren === "asistan") return S.el("span", { sinif: "tk-cip kim", title: cev`Sen ekledin, ${ad} değiştirdi` }, `✎ ${ad}`);
  return S.el("span", { sinif: "tk-cip", title: cev("Sen ekledin") }, cev("sen"));
}

function ogeSatiri(o) {
  const el = S.el;
  const renk = KAT[o.kategori]?.[1] || KAT.diger[1];
  const zaman = o.saat ? o.saat + (o.sure_dk ? cev` · ${o.sure_dk} dk` : "") : cev("Tüm gün");
  const hatir = S.veri.hatirlatmalar?.[o.id];
  const hatirMetin = o.hatirlatma_dk == null ? null
    : (hatir && isoGun(new Date(hatir)) <= o.tarih && o.durum === "bekliyor"
      ? `🔔 ${new Date(hatir).toLocaleTimeString(YEREL, { hour: "2-digit", minute: "2-digit" })}` : (o.saat ? cev`🔔 ${o.hatirlatma_dk} dk önce` : "🔔"));
  const tekrarli = !!o.tekrar;
  const tamam = o.durum === "tamamlandi";
  return el("li", { sinif: "tk-oge" + (tamam ? " tamam" : "") + (o.durum === "atlandi" ? " atlandi" : "") + (o.gecikti ? " gec" : ""), style: `--tk-renk: ${renk}` },
    el("button", { sinif: "tk-tik", type: "button", title: tamam ? cev("Yapılmadı yap") : cev("Yapıldı"), "aria-label": tamam ? cev("Yapılmadı olarak işaretle") : cev("Yapıldı olarak işaretle"),
      onclick: () => islem("takvim_tamamla", { id: o.id, tarih: o.tarih, geri_al: tamam }, tamam ? cev("İşaret kaldırıldı") : cev("Yapıldı ✓")) }, tamam ? "✓" : ""),
    el("div", { sinif: "tk-govde", onclick: () => formAc(gorev(o.id), o.tarih), style: "cursor: pointer" },
      el("div", { sinif: "tk-baslik" }, o.baslik),
      el("div", { sinif: "tk-alt" },
        el("span", {}, zaman),
        el("span", { sinif: "tk-cip kat" }, KAT[o.kategori]?.[0] || o.kategori),
        o.oncelik === "yuksek" ? el("span", { sinif: "tk-cip yuksek" }, cev("! yüksek")) : o.oncelik === "dusuk" ? el("span", { sinif: "tk-cip" }, cev("düşük")) : null,
        tekrarli ? el("span", { sinif: "tk-cip", title: cev("Tekrarlayan") }, "↻ " + tekrarMetni(o.tekrar)) : null,
        hatirMetin ? el("span", { sinif: "tk-cip" }, hatirMetin) : null,
        o.durum === "atlandi" ? el("span", { sinif: "tk-cip" }, cev("↷ bu sefer atlandı")) : null,
        tamam && o.yapilan_dk ? el("span", { sinif: "tk-cip" }, cev`⏱ ${o.yapilan_dk} dk`) : null,
        o.gecikti ? el("span", { sinif: "tk-cip yuksek" }, cev("geçti, yapılmadı")) : null,
        kimEtiketi(o)),
      o.not ? el("div", { sinif: "tk-not" }, o.not) : null),
    el("div", { sinif: "tk-eylem" },
      !tamam && o.durum !== "atlandi" ? el("button", { sinif: "dugme hayalet", type: "button", title: cev("Odak sayacını başlat"), "aria-label": cev("Başlat"),
        onclick: () => baslatSor(o) }, "▶") : null,
      el("button", { sinif: "dugme hayalet", type: "button", title: cev("Diğer"), "aria-label": cev("Görev menüsü"), onclick: () => ogeMenusu(o) }, "⋯")));
}

function tekrarMetni(t) {
  if (!t) return "";
  if (t === "gunluk") return cev("her gün");
  if (t === "haftaici") return cev("hafta içi");
  if (t === "aylik") return cev("her ay");
  if (t.startsWith("haftalik:")) return t.slice(9).split(",").map((g) => GUN_KISA[GUN_KOD.indexOf(g)]).join(", ");
  return t;
}

// ------------------------------------------------------------------ gezinme
async function kaydir(yon) {
  if (S.gorunum === "ay") S.imlec = new Date(S.imlec.getFullYear(), S.imlec.getMonth() + yon, 1);
  else S.imlec = gunEkle(S.imlec, 7 * yon);
  const [b, s] = aralik();
  if (gunDen(S.secili) < b || gunDen(S.secili) > s) S.secili = isoGun(S.gorunum === "ay" ? S.imlec : b);
  await tazeCiz();
}

async function gunSec(s, tasi = false) {
  S.secili = s;
  const [b, son] = aralik();
  const d = gunDen(s);
  if (tasi || d < b || d > son || (S.gorunum === "ay" && d.getMonth() !== S.imlec.getMonth() && tasi)) {
    S.imlec = S.gorunum === "ay" ? new Date(d.getFullYear(), d.getMonth(), 1) : d;
    await tazeCiz();
  } else ciz();
}

async function gorunumSec(g) {
  S.gorunum = g;
  depo.koy(GORUNUM_ANAHTARI, g);
  S.imlec = g === "ay" ? new Date(gunDen(S.secili).getFullYear(), gunDen(S.secili).getMonth(), 1) : gunDen(S.secili);
  await tazeCiz();
}

// ------------------------------------------------------------------ alttan sayfa (form, menüler)
function sayfaAc(baslik, ...icerik) {
  document.querySelector(".tk-perde")?.remove();
  const perde = S.el("div", { sinif: "tk-perde", onclick: (e) => { if (e.target === perde) sayfaKapat(); } },
    S.el("div", { sinif: "tk-sayfa", role: "dialog", "aria-label": baslik }, S.el("h3", {}, baslik), ...icerik));
  const esc = (e) => { if (e.key === "Escape") sayfaKapat(); };
  perde._esc = esc;
  document.addEventListener("keydown", esc);
  document.body.append(perde);
  return perde;
}

function sayfaKapat() {
  const p = document.querySelector(".tk-perde");
  if (p) { document.removeEventListener("keydown", p._esc); p.remove(); }
}

function menuAc() {
  const el = S.el;
  sayfaAc(cev("Takvim"),
    el("div", { sinif: "tk-menu" },
      el("button", { sinif: "dugme", type: "button", onclick: icsIndir }, cev("📥 .ics indir (telefon takvimine ekle)")),
      el("button", { sinif: "dugme", type: "button", onclick: () => { sayfaKapat(); tazeCiz(); } }, cev("↻ Yenile")),
      el("a", { sinif: "dugme", href: "#ayarlar/Modlar", onclick: sayfaKapat }, cev("⚙ Takvim ayarları (Ayarlar → Modlar)")),
      el("button", { sinif: "dugme hayalet", type: "button", onclick: sayfaKapat }, cev("Kapat"))),
    el("p", { sinif: "tk-bilgi" }, cev("Hatırlatmalar panelin çalıştığı bilgisayardan gelir; bilgisayar kapalıyken gitmez. Telefonun kendi takvimine .ics ile eklersen hatırlatmayı telefon da verir (iki kez bildirim gelebilir).")));
}

async function icsIndir() {
  try {
    const c = await arac("takvim_ics", {});
    const url = URL.createObjectURL(new Blob([c.icerik], { type: "text/calendar;charset=utf-8" }));
    const a = S.el("a", { href: url, download: "takvim.ics" });
    document.body.append(a);
    a.click();
    a.remove();
    setTimeout(() => URL.revokeObjectURL(url), 30000);
    S.v.bildir(cev(".ics hazır: ") + c.dosya);
    sayfaKapat();
  } catch (e) { S.v.bildir(e.message, true); }
}

function ogeMenusu(o) {
  const el = S.el;
  const g = gorev(o.id);
  const tekrarli = !!o.tekrar;
  sayfaAc(o.baslik,
    el("p", { sinif: "soluk kucuk-yazi", style: "margin-top: -6px" }, uzunGun(o.tarih) + (o.saat ? " · " + o.saat : cev(" · tüm gün"))),
    el("div", { sinif: "tk-menu" },
      el("button", { sinif: "dugme", type: "button", onclick: () => formAc(g, o.tarih) }, cev("✎ Düzenle") + (tekrarli ? cev(" (tüm tekrarlar)") : "")),
      o.durum === "bekliyor" ? el("button", { sinif: "dugme", type: "button", onclick: () => baslatSor(o) }, cev("▶ Odak sayacını başlat")) : null,
      el("button", { sinif: "dugme", type: "button", onclick: async () => { sayfaKapat(); await islem("takvim_tamamla", { id: o.id, tarih: o.tarih, geri_al: o.durum === "tamamlandi" }); } },
        o.durum === "tamamlandi" ? cev("↺ Yapılmadı yap") : (tekrarli ? cev("✓ Bu gün için yapıldı") : cev("✓ Yapıldı"))),
      tekrarli && o.durum === "bekliyor" ? el("button", { sinif: "dugme", type: "button", onclick: async () => { sayfaKapat(); await islem("takvim_duzenle", { id: o.id, atla_tarih: o.tarih }, cev("Bu gün atlandı")); } }, cev("↷ Yalnızca bu günü atla")) : null,
      o.durum === "atlandi" ? el("button", { sinif: "dugme", type: "button", onclick: async () => { sayfaKapat(); await islem("takvim_duzenle", { id: o.id, geri_al_tarih: o.tarih }, cev("Atlama geri alındı")); } }, cev("↺ Atlamayı geri al")) : null,
      el("button", { sinif: "dugme tehlike", type: "button", onclick: async () => {
        if (!confirm(tekrarli ? cev`"${o.baslik}" tüm tekrarlarıyla silinsin mi? (Yalnızca bu gün için "atla"yı kullan.)` : cev`"${o.baslik}" silinsin mi?`)) return;
        sayfaKapat();
        await islem("takvim_sil", { id: o.id }, cev("Silindi (yedeği silinen.json'da)"));
      } }, cev("🗑 Sil") + (tekrarli ? cev(" (tüm tekrarlar)") : "")),
      el("button", { sinif: "dugme hayalet", type: "button", onclick: sayfaKapat }, cev("Kapat"))),
    g ? el("p", { sinif: "tk-bilgi" }, kayitBilgisi(g)) : null);
}

function kayitBilgisi(g) {
  const ad = S.v.asistanAdi?.() || cev("Asistan");
  const kim = (k) => (k === "asistan" ? ad : cev("sen"));
  const zaman = (iso) => (iso ? new Date(iso).toLocaleString(YEREL, { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" }) : "");
  let m = cev`#${g.id} · Ekleyen: ${kim(g.olusturan)} (${zaman(g.olusturma)})`;
  if (g.degistirme && g.degistirme !== g.olusturma) m += cev` · Son değiştiren: ${kim(g.degistiren)} (${zaman(g.degistirme)})`;
  return m;
}

// ------------------------------------------------------------------ form
function formAc(g, tarih) {
  const el = S.el;
  const ay = S.veri?.ayarlar || {};
  const yeni = !g;
  const d = g || { baslik: "", tarih, saat: null, sure_dk: null, not: "", kategori: "diger", oncelik: "normal",
    hatirlatma_dk: ay.varsayilan_hatirlatma_dk >= 0 ? ay.varsayilan_hatirlatma_dk : null, tekrar: "", tekrar_bitis: null };
  let kategori = d.kategori || "diger";
  const tekrarTuru = d.tekrar?.startsWith("haftalik:") ? "haftalik" : (d.tekrar || "");
  const secGunler = new Set(d.tekrar?.startsWith("haftalik:") ? d.tekrar.slice(9).split(",") : [GUN_KOD[gunDen(d.tarih || tarih).getDay()]]);

  const baslik = el("input", { type: "text", value: d.baslik, placeholder: cev("ör. Fizik çalış, Dişçi"), maxlength: "200", required: true });
  const tarihG = el("input", { type: "date", value: d.tarih || tarih, required: true });
  const tumGun = el("input", { type: "checkbox" });
  tumGun.checked = !d.saat && !yeni ? true : false;
  const saatG = el("input", { type: "time", value: d.saat || "" });
  const sureG = el("input", { type: "number", min: "1", max: "1440", step: "5", value: d.sure_dk ?? "", placeholder: cev("dk"), inputmode: "numeric" });
  const notG = el("textarea", { maxlength: "2000", placeholder: cev("İsteğe bağlı") }, d.not || "");
  const oncelikG = el("select", {}, Object.entries(ONC).map(([k, ad]) => el("option", { value: k, selected: k === (d.oncelik || "normal") }, ad)));
  const hatirOnayli = HATIRLATMA.some(([k]) => k === String(d.hatirlatma_dk ?? ""));
  const hatirG = el("select", {}, HATIRLATMA.map(([k, ad]) => el("option", {
    value: k, selected: hatirOnayli ? k === String(d.hatirlatma_dk ?? "") : k === "ozel" }, ad)));
  const ozelG = el("input", { type: "number", min: "0", max: "10080", value: hatirOnayli ? "" : d.hatirlatma_dk ?? "", placeholder: cev("kaç dakika önce"), inputmode: "numeric" });
  const ozelEtiket = el("label", {}, cev("Özel hatırlatma (dk önce)"), ozelG);
  const tekrarG = el("select", {}, TEKRAR.map(([k, ad]) => el("option", { value: k, selected: k === tekrarTuru }, ad)));
  const gunlerKutu = el("div", { sinif: "tk-gunler" }, [1, 2, 3, 4, 5, 6, 0].map((i) => {
    const b = el("button", { type: "button", sinif: secGunler.has(GUN_KOD[i]) ? "etkin" : "" }, GUN_KISA[i]);
    b.addEventListener("click", () => {
      secGunler.has(GUN_KOD[i]) ? secGunler.delete(GUN_KOD[i]) : secGunler.add(GUN_KOD[i]);
      b.classList.toggle("etkin");
    });
    return b;
  }));
  const gunlerEtiket = el("label", { sinif: "genis" }, cev("Hangi günler"), gunlerKutu);
  const bitisG = el("input", { type: "date", value: d.tekrar_bitis || "" });
  const bitisEtiket = el("label", {}, cev("Tekrar bitişi (isteğe bağlı)"), bitisG);
  const katKutu = el("div", { sinif: "tk-katlar" }, Object.entries(KAT).map(([k, [ad, renk]]) => {
    const b = el("button", { type: "button", sinif: k === kategori ? "etkin" : "", style: `--tk-renk: ${renk}` }, ad);
    b.addEventListener("click", () => { kategori = k; for (const x of katKutu.children) x.classList.toggle("etkin", x === b); });
    return b;
  }));
  const saatEtiket = el("label", {}, cev("Saat"), saatG);
  const sureEtiket = el("label", {}, cev("Süre (dk)"), sureG);

  const goster = () => {
    saatEtiket.style.display = tumGun.checked ? "none" : "";
    sureEtiket.style.display = tumGun.checked ? "none" : "";
    ozelEtiket.style.display = hatirG.value === "ozel" ? "" : "none";
    gunlerEtiket.style.display = tekrarG.value === "haftalik" ? "" : "none";
    bitisEtiket.style.display = tekrarG.value ? "" : "none";
  };
  for (const g2 of [tumGun, hatirG, tekrarG]) g2.addEventListener("change", goster);

  const kaydet = async (e) => {
    e?.preventDefault();
    if (!baslik.value.trim()) return S.v.bildir(cev("Başlık yaz."), true);
    if (!tarihG.value) return S.v.bildir(cev("Tarih seç."), true);
    if (!tumGun.checked && !saatG.value) return S.v.bildir(cev("Saat seç ya da “Tüm gün”ü işaretle."), true);
    let hatirlatma = hatirG.value === "" ? null : hatirG.value === "ozel" ? Number(ozelG.value) : Number(hatirG.value);
    if (hatirG.value === "ozel" && (ozelG.value === "" || hatirlatma < 0)) return S.v.bildir(cev("Özel hatırlatma dakikasını yaz."), true);
    let tekrar = tekrarG.value;
    if (tekrar === "haftalik") {
      if (!secGunler.size) return S.v.bildir(cev("Haftalık tekrar için en az bir gün seç."), true);
      tekrar = "haftalik:" + GUN_KOD.filter((k) => secGunler.has(k)).join(",");
    }
    const girdi = {
      baslik: baslik.value.trim(), tarih: tarihG.value, saat: tumGun.checked ? "" : saatG.value,
      sure_dk: tumGun.checked || sureG.value === "" ? null : Number(sureG.value), not: notG.value, kategori,
      oncelik: oncelikG.value, hatirlatma_dk: hatirlatma, tekrar, tekrar_bitis: tekrar ? bitisG.value : "",
    };
    const tamam = await islem(yeni ? "takvim_ekle" : "takvim_duzenle", yeni ? girdi : { id: g.id, ...girdi });
    if (tamam) { sayfaKapat(); if (girdi.tarih !== S.secili && yeni) gunSec(girdi.tarih, true); }
  };

  const form = el("form", { onsubmit: kaydet },
    el("div", { sinif: "tk-form" },
      el("label", { sinif: "genis" }, cev("Başlık"), baslik),
      el("label", {}, cev("Tarih") + (g?.tekrar ? cev(" (ilk gün)") : ""), tarihG),
      el("label", { sinif: "tk-kutucuk", style: "align-self: end; min-height: 42px" }, tumGun, cev("Tüm gün (saatsiz)")),
      saatEtiket, sureEtiket,
      el("label", { sinif: "genis" }, cev("Kategori"), katKutu),
      el("label", {}, cev("Öncelik"), oncelikG),
      el("label", {}, cev("Hatırlatma"), hatirG),
      ozelEtiket,
      el("label", {}, cev("Tekrar"), tekrarG),
      bitisEtiket, gunlerEtiket,
      el("label", { sinif: "genis" }, cev("Not"), notG)),
    g?.tekrar ? el("p", { sinif: "tk-bilgi" }, cev("Tekrarlayan görev: değişiklik tüm tekrarlara uygulanır. Yalnızca bir günü atlamak için listede ⋯ → “Yalnızca bu günü atla”.")) : null,
    el("p", { sinif: "tk-bilgi" }, cev`Tüm gün görevde hatırlatma o gün ${ay.tum_gun_saati || "09:00"}’da gelir. Hatırlatma telefona bildirim olarak düşer (panelin çalıştığı bilgisayar açıkken).`),
    g ? el("p", { sinif: "tk-bilgi" }, kayitBilgisi(g)) : null,
    el("div", { sinif: "tk-form-alt" },
      el("button", { sinif: "dugme hayalet", type: "button", onclick: sayfaKapat }, cev("Vazgeç")),
      el("button", { sinif: "dugme birincil", type: "submit" }, yeni ? cev("Ekle") : cev("Kaydet"))));
  sayfaAc(yeni ? cev("Yeni görev") : cev("Görevi düzenle"), form);
  goster();
  if (yeni) setTimeout(() => baslik.focus(), 50);
}

// ------------------------------------------------------------------ odak sayacı
function baslatSor(o) {
  const el = S.el;
  const dk = el("input", { type: "number", min: "1", max: "240", value: S.veri?.ayarlar?.ders_blogu_dk || 25, inputmode: "numeric" });
  const mevcut = depo.al(SAYAC_ANAHTARI);
  sayfaAc(cev("Odak sayacı"),
    el("p", {}, el("strong", {}, o.baslik), el("span", { sinif: "soluk" }, " · " + uzunGun(o.tarih))),
    mevcut ? el("p", { sinif: "uyari-metni kucuk-yazi" }, cev`Çalışan sayaç (“${mevcut.baslik}”) iptal edilip bu başlayacak.`) : null,
    el("div", { sinif: "tk-form" }, el("label", { sinif: "genis" }, cev("Süre (dakika)"), dk)),
    el("p", { sinif: "tk-bilgi" }, cev("Süre bitince görev o gün için yapıldı işaretlenir ve çalışılan süre kaydedilir. Erken bitirirsen geçen süre yazılır.")),
    el("div", { sinif: "tk-form-alt" },
      el("button", { sinif: "dugme hayalet", type: "button", onclick: sayfaKapat }, cev("Vazgeç")),
      el("button", { sinif: "dugme birincil", type: "button", onclick: () => {
        const sure = Math.max(1, Math.min(240, Number(dk.value) || 25));
        depo.koy(SAYAC_ANAHTARI, { id: o.id, tarih: o.tarih, baslik: o.baslik, bas: Date.now(), sure_dk: sure });
        sayfaKapat();
        ciz();
      } }, cev("▶ Başlat"))));
}

function sayacCubugu() {
  const s = depo.al(SAYAC_ANAHTARI);
  if (!s) return null;
  const el = S.el;
  return el("div", { sinif: "tk-sayac", role: "timer" },
    el("span", { sinif: "sure", id: "tk-sure" }, kalanMetni(s)),
    el("span", { sinif: "ad" }, "⏱ ", el("strong", {}, s.baslik)),
    el("button", { sinif: "dugme birincil", type: "button", onclick: () => sayacBitir(false) }, cev("Bitirdim")),
    el("button", { sinif: "dugme hayalet", type: "button", onclick: () => { if (confirm(cev("Sayaç iptal edilsin mi? (kayıt yapılmaz)"))) { depo.koy(SAYAC_ANAHTARI, null); ciz(); } } }, cev("İptal")));
}

function kalanMetni(s) {
  const kalan = Math.max(0, s.bas + s.sure_dk * 60000 - Date.now());
  const dk = Math.floor(kalan / 60000);
  return `${iki(dk)}:${iki(Math.floor((kalan % 60000) / 1000))}`;
}

function sayacTik() {
  const s = depo.al(SAYAC_ANAHTARI);
  if (!s) return;
  const yer = document.getElementById("tk-sure");
  if (yer) yer.textContent = kalanMetni(s);
  if (Date.now() >= s.bas + s.sure_dk * 60000) sayacBitir(true);
}

async function sayacDolduMu() {
  const s = depo.al(SAYAC_ANAHTARI);
  if (s && Date.now() >= s.bas + s.sure_dk * 60000) await sayacBitir(true, true);
}

async function sayacBitir(doldu, sessiz = false) {
  const s = depo.al(SAYAC_ANAHTARI);
  if (!s) return;
  depo.koy(SAYAC_ANAHTARI, null); // iki kez kaydedilmesin
  const gecen = doldu ? s.sure_dk : Math.max(1, Math.round((Date.now() - s.bas) / 60000));
  try {
    await arac("takvim_tamamla", { id: s.id, tarih: s.tarih, sure_dk: gecen });
    S.v.bildir(doldu ? cev`⏱ Süre doldu: “${s.baslik}” yapıldı (${gecen} dk)` : cev`“${s.baslik}” yapıldı (${gecen} dk)`);
    if (doldu && !sessiz) { try { navigator.vibrate?.([200, 100, 200]); } catch { /* yok */ } }
  } catch (e) {
    S.v.bildir(cev("Sayaç kaydedilemedi: ") + e.message, true);
  }
  if (!sessiz) await tazeCiz();
}
