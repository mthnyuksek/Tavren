// Görevler (v0.9): hatırlatmalar ve zamanlanmış görevler. Asistan sohbette kendisi kurar ("yarın 9'da hatırlat");
// burada görülür, elle eklenir, iptal edilir. Zamanı gelince sohbete düşer, Telegram bağlıysa telefona da gider.

import { al, gonder, sil, yaz, olaylar } from "../api.js";
import { el, gun, saat, dene, onayla, bildir } from "../araclar.js";
import { asistanAdi, adEk } from "../asistan.js";
import { cev, dil, sunucudan, YEREL } from "../dil.js";

const TEKRARLAR = [
  ["", cev("bir kez")], ["gunluk", cev("her gün")], ["haftaici", cev("hafta içi")], ["haftalik", cev("her hafta")], ["aylik", cev("her ay")],
];
const DURUM = { bitti: [cev("yapıldı"), ""], iptal: [cev("iptal"), "tehlike"], kacirildi: [cev("kaçırıldı"), "tehlike"] };
const KAYNAK = { asistan: () => cev`${asistanAdi()} kurdu`, panel: () => cev("panelden"), cli: () => cev("terminalden") };

let kok = null;
let dinleyici = null;
let telegramVar = false; // bot bağlı ve gorevler.telegram açık

// Sunucu zamanı ve tekrarı Türkçe yazar; öbür dillerde ham alanlardan burada yazılır.
const HAFTA = ["pzt", "sal", "car", "per", "cum", "cmt", "paz"];
const zamanYaz = (g) => dil === "tr" ? g.zaman_metni
  : new Date(g.zaman).toLocaleString(YEREL, { weekday: "long", day: "numeric", month: "long", year: "numeric", hour: "2-digit", minute: "2-digit" });
function tekrarYaz(g) {
  const [tur, gunler] = String(g.tekrar || "").split(":");
  if (dil === "tr" || tur !== "haftalik" || !gunler) return sunucudan(g.tekrar_metni);
  return cev`her ${gunler.split(",").map((k) =>  // 1 Ocak 2024 pazartesiydi
    new Date(2024, 0, 1 + HAFTA.indexOf(k)).toLocaleDateString(YEREL, { weekday: "long" })).join(", ")}`;
}

function turCipi(g) {
  return el("span", { sinif: "cip" + (g.tur === "gorev" ? " vurgu" : "") }, g.tur === "gorev" ? cev("görev") : cev("hatırlatma"));
}

function telegramDugmesi(g) {
  if (!telegramVar) return null;
  return el("button", { sinif: "dugme hayalet kucuk", type: "button",
    title: g.telegram ? cev("Sonuç Telegram'a da gidiyor. Kapatmak için dokun.") : cev("Telegram'a gitmiyor. Açmak için dokun."),
    onclick: () => dene(async () => { await yaz(`/api/gorevler/${g.id}`, { telegram: !g.telegram }); await yenile(); },
      g.telegram ? cev("Bu görev artık Telegram'a gitmeyecek") : cev("Bu görev Telegram'a da gidecek")) },
    g.telegram ? cev("Telegram: açık") : cev("Telegram: kapalı"));
}

function bekleyenSatir(g) {
  return el("li", {},
    el("div", { sinif: "satir arali" },
      el("span", {}, el("strong", {}, zamanYaz(g)), " ", turCipi(g), " ",
        el("span", { sinif: "soluk kucuk-yazi" }, `${tekrarYaz(g)} · #${g.id} · ${KAYNAK[g.kaynak]?.() || (String(g.kaynak).startsWith("takvim:") ? cev("📅 takvimden (değiştirmek için Takvim sekmesi)") : g.kaynak)}`)),
      el("span", { sinif: "satir" }, telegramDugmesi(g),
        el("button", { sinif: "dugme hayalet kucuk", type: "button", onclick: () => iptal(g) }, cev("İptal")))),
    el("div", { style: "margin-top: 4px" }, g.metin),
    g.son_hata ? el("div", { sinif: "hata-metni kucuk-yazi" }, cev("Son çalışmada hata: ") + sunucudan(g.son_hata)) : null);
}

function gecmisSatir(g) {
  const [ad, sinif] = DURUM[g.durum] || [g.durum, ""];
  const ne_zaman = g.son_calisma ? `${gun(g.son_calisma)} ${saat(g.son_calisma)}` : zamanYaz(g);
  return el("li", {},
    el("div", { sinif: "satir arali" },
      el("span", {}, turCipi(g), " ", el("span", { sinif: "cip " + sinif }, ad), " ",
        el("span", { sinif: "soluk kucuk-yazi" }, `#${g.id} · ${tekrarYaz(g)}`)),
      el("span", { sinif: "soluk kucuk-yazi" }, ne_zaman)),
    el("div", { sinif: "soluk", style: "margin-top: 4px" }, g.metin),
    g.son_hata ? el("div", { sinif: "hata-metni kucuk-yazi" }, sunucudan(g.son_hata)) : null);
}

async function iptal(g) {
  if (!onayla(cev`#${g.id} iptal edilsin mi?\n\n${g.metin}`)) return;
  if (await dene(() => sil(`/api/gorevler/${g.id}`), cev("İptal edildi.")) !== undefined) await yenile();
}

function yerelSimdi(dakika = 0) {
  const d = new Date(Date.now() + dakika * 60000);
  d.setSeconds(0, 0);
  const iki = (n) => String(n).padStart(2, "0");
  return `${d.getFullYear()}-${iki(d.getMonth() + 1)}-${iki(d.getDate())}T${iki(d.getHours())}:${iki(d.getMinutes())}`;
}

function form() {
  const tur = el("select", {}, el("option", { value: "hatirlatma" }, cev("Hatırlatma (metin olduğu gibi gelir)")),
    el("option", { value: "gorev" }, cev`Görev (${asistanAdi()} o an yapar, sonucu yazar)`));
  const zaman = el("input", { type: "datetime-local", value: yerelSimdi(60), required: true });
  const tekrar = el("select", {}, TEKRARLAR.map(([v, ad]) => el("option", { value: v }, ad)));
  const metin = el("textarea", { placeholder: cev`Hatırlatma cümlesi ya da ${adEk("yonelme")} talimat (ör. Hava durumuna bak, yağmur varsa söyle)`, required: true });
  const telegram = el("input", { type: "checkbox", checked: true });
  const f = el("form", { sinif: "gorev-formu", onsubmit: async (e) => {
    e.preventDefault();
    const sonuc = await dene(() => gonder("/api/gorevler", { tur: tur.value, zaman: zaman.value, tekrar: tekrar.value, metin: metin.value, telegram: telegram.checked }));
    if (sonuc) {
      bildir(cev`Kuruldu: ${zamanYaz(sonuc.gorev)}`);
      metin.value = "";
      await yenile();
    }
  } },
    el("label", {}, el("div", { sinif: "soluk kucuk-yazi" }, cev("Tür")), tur),
    el("label", {}, el("div", { sinif: "soluk kucuk-yazi" }, cev("Tekrar")), tekrar),
    el("label", { sinif: "genis" }, el("div", { sinif: "soluk kucuk-yazi" }, cev("Zaman")), zaman),
    el("label", { sinif: "genis" }, el("div", { sinif: "soluk kucuk-yazi" }, cev("Metin")), metin),
    telegramVar ? el("label", { sinif: "genis satir" }, telegram,
      el("span", {}, cev("Telegram'a da gönder"), el("span", { sinif: "soluk kucuk-yazi" }, cev` (görevde ${asistanAdi()} o seferlik gerek görmezse göndermeyebilir)`))) : null,
    el("div", { sinif: "genis" }, el("button", { sinif: "dugme birincil", type: "submit" }, cev("Kur"))));
  return f;
}

function bildirimNotu() {
  return el("p", { sinif: "soluk kucuk-yazi" },
    cev("Hatırlatmaların telefona bildirim olarak gelmesi için: Ayarlar → Bildirimler → \"Bu cihazda aç\" (iPhone'da önce Ana Ekrana Ekle)."));
}

async function yenile() {
  if (!kok) return;
  const v = await al("/api/gorevler");
  telegramVar = !!v.telegram;
  const durumNotu = v.calisiyor
    ? cev`Zamanlayıcı çalışıyor${v.telegram ? cev("; Telegram seçeneği açık olanlar Telegram'a da gider") : ""}.`
    : cev("Zamanlayıcı kapalı (Ayarlar → Görevler → gorevler.etkin).");
  kok.replaceChildren(...[
    el("h2", {}, cev("Görevler")),
    el("p", { sinif: "soluk" }, cev`${adEk("yonelme")} sohbette "yarın 9'da bana şunu hatırlat" ya da "her sabah 8'de hava durumunu söyle" demen yeter, kendisi kurar. Zamanı gelince sohbete düşer. Yalnızca panel (asistan panel) açıkken çalışır. ` + durumNotu),
    bildirimNotu(),
    el("div", { sinif: "kart" }, el("h3", {}, cev`Bekleyenler (${v.bekleyenler.length})`),
      v.bekleyenler.length ? el("ul", { sinif: "liste" }, v.bekleyenler.map(bekleyenSatir))
        : el("p", { sinif: "soluk" }, cev("Bekleyen hatırlatma ya da görev yok."))),
    el("div", { sinif: "kart" }, el("h3", {}, cev("Yeni|gorev")), form()),
    v.gecmis.length ? el("div", { sinif: "kart" }, el("h3", {}, cev("Geçmiş")), el("ul", { sinif: "liste" }, v.gecmis.map(gecmisSatir))) : null,
  ].filter(Boolean)); // DOM replaceChildren null'u "null" yazar
}

export default {
  baslik: cev("Görevler"),
  async ac(k) {
    kok = k;
    dinleyici = () => setTimeout(() => yenile().catch(() => {}), 500);
    olaylar.addEventListener("akis:hatirlatma", dinleyici);
    await yenile();
  },
  kapat() {
    olaylar.removeEventListener("akis:hatirlatma", dinleyici);
    kok = null;
  },
};
