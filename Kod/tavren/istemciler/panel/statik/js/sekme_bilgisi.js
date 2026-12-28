// Sekme bilgisi (v0.16): ikonlar, çekirdek sekmeler ve sekme düzeni hesabı. Kabuk (app.js) ile
// Ayarlar → Arayüz düzenleyicisi aynı bilgiyi kullanır. Mod sekmeleri /api/arayuz'dan gelir (kimlik "mod_<ad>").
import { cev, sunucudan } from "./dil.js";

// 24x24 çizgi ikonlar. Mod sekmeleri mod.toml [sekme] ikon = "<ad>" ile bunlardan birini seçer.
export const IKONLAR = {
  sohbet: '<path d="M4 5.5A2.5 2.5 0 0 1 6.5 3h11A2.5 2.5 0 0 1 20 5.5v8a2.5 2.5 0 0 1-2.5 2.5H10l-4.5 4v-4h0A1.5 1.5 0 0 1 4 14.5z"/>',
  gorevler: '<circle cx="12" cy="13" r="7.5"/><path d="M12 9v4.2l2.6 1.6M9.5 2.8h5M5 5.5 3.5 7M19 5.5 20.5 7"/>',
  dosyalar: '<path d="M3 7a2 2 0 0 1 2-2h4l2 2h8a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z"/>',
  kisilik: '<path d="M12 3.5l1.9 4.6 4.9.4-3.7 3.2 1.1 4.8L12 14l-4.2 2.5 1.1-4.8L5.2 8.5l4.9-.4z"/><path d="M5 20.5h14"/>',
  hafiza: '<path d="M9 4.5a3 3 0 0 0-3 3v.2A3 3 0 0 0 4.5 13 3 3 0 0 0 7 17.8 2.8 2.8 0 0 0 12 19V5.6A2.6 2.6 0 0 0 9 4.5zM15 4.5a3 3 0 0 1 3 3v.2a3 3 0 0 1 1.5 5.3 3 3 0 0 1-2.5 4.8A2.8 2.8 0 0 1 12 19"/>',
  islemler: '<path d="M8 6h12M8 12h12M8 18h12"/><circle cx="4" cy="6" r="1"/><circle cx="4" cy="12" r="1"/><circle cx="4" cy="18" r="1"/>',
  ayarlar: '<circle cx="12" cy="12" r="3"/><path d="M12 2.8v2.4M12 18.8v2.4M2.8 12h2.4M18.8 12h2.4M5.5 5.5l1.7 1.7M16.8 16.8l1.7 1.7M5.5 18.5l1.7-1.7M16.8 7.2l1.7-1.7"/>',
  diger: '<circle cx="5.5" cy="12" r="1.4" fill="currentColor"/><circle cx="12" cy="12" r="1.4" fill="currentColor"/><circle cx="18.5" cy="12" r="1.4" fill="currentColor"/>',
  // mod sekmeleri ve Ayarlar kategorileri için
  mod: '<path d="M10 4.5a2 2 0 0 1 4 0V6h4v4h-1.5a2 2 0 0 0 0 4H18v4h-4v-1.5a2 2 0 0 0-4 0V18H6v-4h1.5a2 2 0 0 0 0-4H6V6h4z"/>',
  yildiz: '<path d="M12 3.5l2.6 5.4 5.9.8-4.3 4.1 1 5.8L12 16.8l-5.2 2.8 1-5.8L3.5 9.7l5.9-.8z"/>',
  grafik: '<path d="M4 20V10M10 20V4M16 20v-7M21 20H3"/>',
  takvim: '<rect x="3.5" y="5" width="17" height="15.5" rx="2.5"/><path d="M3.5 10h17M8 3v4M16 3v4"/>',
  not: '<path d="M6 3.5h9l4 4v13H6z"/><path d="M14.5 3.5V8H19M9 12.5h7M9 16h5"/>',
  liste: '<path d="M9 6.5h11M9 12h11M9 17.5h11"/><path d="M3.5 6.5l1.2 1.2 2-2.2M3.5 12l1.2 1.2 2-2.2M3.5 17.5l1.2 1.2 2-2.2"/>',
  kalp: '<path d="M12 20s-7.5-4.5-7.5-10A4.3 4.3 0 0 1 12 7.2 4.3 4.3 0 0 1 19.5 10C19.5 15.5 12 20 12 20z"/>',
  para: '<circle cx="12" cy="12" r="8.5"/><path d="M14.8 9.2c-.5-.9-1.6-1.4-2.8-1.4-1.6 0-2.8.8-2.8 2.1 0 3 5.8 1.4 5.8 4.3 0 1.3-1.3 2.1-3 2.1-1.3 0-2.5-.6-3-1.6M12 6v1.8M12 16.3V18"/>',
  kitap: '<path d="M4 5.5A2 2 0 0 1 6 3.5h5v16H6a2 2 0 0 0-2 1zM20 5.5a2 2 0 0 0-2-2h-5v16h5a2 2 0 0 1 2 1z"/>',
  satranc: '<path d="M6 20.5h12M7.5 17.5h9M8.5 17.5l1-5.5h5l1 5.5M7.5 12h9"/><circle cx="12" cy="8" r="3"/><path d="M12 5V2.8M10.8 3.6h2.4"/>',
  harita: '<path d="M9 4 3.5 6v14L9 18l6 2 5.5-2V4L15 6zM9 4v14M15 6v14"/>',
  kod: '<path d="M8.5 7 3.5 12l5 5M15.5 7l5 5-5 5M13.5 4.5l-3 15"/>',
  ev: '<path d="M3.5 11 12 4l8.5 7M6 9.5V20h12V9.5"/><path d="M10 20v-5.5h4V20"/>',
  hava: '<path d="M7 18.5h10a4 4 0 0 0 .4-8A5.5 5.5 0 0 0 6.8 9.6 4.5 4.5 0 0 0 7 18.5z"/>',
  saglik: '<path d="M3 12h4l2.5-6 4 12 2.5-6h5"/>',
  alisveris: '<path d="M5 7.5h14l-1.2 12.5H6.2z"/><path d="M9 10V6.5a3 3 0 0 1 6 0V10"/>',
  kalkan: '<path d="M12 3.5 19.5 6v5.5c0 4.3-3.2 7.8-7.5 9-4.3-1.2-7.5-4.7-7.5-9V6z"/>',
  zil: '<path d="M6.5 16.5V11a5.5 5.5 0 0 1 11 0v5.5L19 18H5z"/><path d="M10 20.5a2 2 0 0 0 4 0"/>',
  ses: '<path d="M12 3.5a3 3 0 0 1 3 3v5a3 3 0 0 1-6 0v-5a3 3 0 0 1 3-3z"/><path d="M5.5 11.5a6.5 6.5 0 0 0 13 0M12 18v2.5"/>',
  ucak: '<path d="M21 3.5 3 10.5l7 2.5 2.5 7z"/><path d="M21 3.5 10 13"/>',
  arac: '<path d="M14.5 5.5a4 4 0 0 0-5.3 5.3L3.5 16.5 7.5 20.5l5.7-5.7a4 4 0 0 0 5.3-5.3l-2.6 2.6-2.8-.8-.8-2.8z"/>',
  cip: '<rect x="6" y="6" width="12" height="12" rx="2"/><path d="M9.5 9.5h5v5h-5zM9 3v3M15 3v3M9 18v3M15 18v3M3 9h3M3 15h3M18 9h3M18 15h3"/>',
  ekran: '<rect x="3" y="4.5" width="18" height="12" rx="2"/><path d="M8.5 20h7M12 16.5V20"/>',
  anahtar: '<circle cx="8" cy="15" r="4"/><path d="M11 12 20 3M16.5 6.5l2.5 2.5M14.5 8.5 16.5 10.5"/>',
  kutu: '<path d="M3.5 7.5 12 3.5l8.5 4v9L12 20.5l-8.5-4z"/><path d="M3.5 7.5 12 11.5l8.5-4M12 11.5v9"/>',
  bilgi: '<circle cx="12" cy="12" r="8.5"/><path d="M12 11v5.5M12 7.8v.2"/>',
  kaydirici: '<path d="M4 7h9M17 7h3M4 17h3M11 17h9"/><circle cx="15" cy="7" r="2"/><circle cx="9" cy="17" r="2"/>',
};

export const ikon = (yol, boyut = 20) =>
  `<svg viewBox="0 0 24 24" width="${boyut}" height="${boyut}" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${yol}</svg>`;
export const ikonAdi = (ad) => ikon(IKONLAR[ad] || IKONLAR.mod);

// Çekirdek sekmeler (sıra = varsayılan sıra). Başlıklar görünüm modüllerindekiyle aynı.
export const CEKIRDEK = [
  { kimlik: "sohbet", baslik: cev("Sohbet") },
  { kimlik: "gorevler", baslik: cev("Görevler") },
  { kimlik: "dosyalar", baslik: cev("Dosyalar") },
  { kimlik: "kisilik", baslik: cev("Kişilik") },
  { kimlik: "hafiza", baslik: cev("Hafıza") },
  { kimlik: "islemler", baslik: cev("İşlemler") },
  { kimlik: "ayarlar", baslik: cev("Ayarlar") },
];

export const TELEFON_AZAMI = 5;          // alt çubukta ⋯ dışında en fazla bu kadar sekme
export const TELEFON_SORGUSU = "(max-width: 760px)";

// Tüm sekmeler: çekirdek + mod sekmeleri ({kimlik, baslik, ikon, mod?}).
export function tumSekmeler(modSekmeleri = []) {
  return [...CEKIRDEK.map((s) => ({ ...s, ikon: s.kimlik })),
    ...modSekmeleri.map((m) => ({ kimlik: m.kimlik, baslik: sunucudan(m.baslik), ikon: m.ikon || "mod", mod: m.mod, surum: m.surum }))];
}

// Düzen: listedeki (var olan) sekmeler çubukta sırasıyla, kalanlar ⋯ menüsünde (varsayılan sırayla).
export function duzenle(hepsi, liste, cihaz) {
  const bilinen = new Map(hepsi.map((s) => [s.kimlik, s]));
  let cubuk = (liste || []).filter((k, i, d) => bilinen.has(k) && d.indexOf(k) === i).map((k) => bilinen.get(k));
  if (cihaz === "telefon") cubuk = cubuk.slice(0, TELEFON_AZAMI);
  const cubuktaki = new Set(cubuk.map((s) => s.kimlik));
  return { cubuk, diger: hepsi.filter((s) => !cubuktaki.has(s.kimlik)) };
}
