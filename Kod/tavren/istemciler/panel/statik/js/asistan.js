// Asistanın adı (v0.10.4): panel çok asistanlı uygulamanın ("Tavren") yüzü; arayüzdeki asistan adı
// sabit değil, Kişilik → ad alanından gelir. Açılışta /api/durum'dan, kişilik kaydedilince yeniden okunur.
// Türkçe ekler ünlü uyumuyla üretilir: adEk("yonelme") → "Krayen'e" / "Asistan'ya", adEk("ilgi") → "Krayen'in" / "Asistan'nın".
import { cev, dil } from "./dil.js";

export const UYGULAMA_ADI = "Tavren";
const YEDEK_AD = cev("Asistan");

let ad = YEDEK_AD;

export const asistanAdi = () => ad;

/** Görünümler her açılışta yeniden çizildiği için yalnızca kabuktaki sabit yerler ([data-asistan-adi]) burada güncellenir. */
export function asistanAdiAyarla(yeni) {
  ad = String(yeni ?? "").trim() || YEDEK_AD;
  for (const e of document.querySelectorAll("[data-asistan-adi]")) e.textContent = ad;
  document.title = `${ad} · ${UYGULAMA_ADI}`;
}

// Profil fotoğrafı (v0.10.5): WhatsApp profili gibi. Varsa kökte --asistan-foto değişkeni + .asistan-foto-var sınıfı;
// CSS bununla kabuktaki işareti, sohbet başlığını ve Asistan'nın balon işaretini fotoğrafa çevirir.
let foto = null;

export const asistanFoto = () => foto;

export function asistanFotoAyarla(url) {
  foto = url || null;
  const kok = document.documentElement;
  kok.classList.toggle("asistan-foto-var", !!foto);
  if (foto) kok.style.setProperty("--asistan-foto", `url("${foto}")`);
  else kok.style.removeProperty("--asistan-foto");
}

const UNLULER = { a: "a", ı: "ı", o: "o", u: "u", e: "e", i: "i", ö: "ö", ü: "ü", â: "a", î: "i", û: "u" };
const EKLER = {
  // son ünlü → ek gövdesi; kaynaştırma harfi ünlüyle bitince eklenir
  yonelme: { kaynastirma: "y", a: "a", ı: "a", o: "a", u: "a", e: "e", i: "e", ö: "e", ü: "e" },
  ilgi: { kaynastirma: "n", a: "ın", ı: "ın", o: "un", u: "un", e: "in", i: "in", ö: "ün", ü: "ün" },
  belirtme: { kaynastirma: "y", a: "ı", ı: "ı", o: "u", u: "u", e: "i", i: "i", ö: "ü", ü: "ü" },
};

/** Ada özel isim kesmesiyle Türkçe ek getirir. Ünlü bulunamazsa ince ünlü varsayılır. */
export function adEk(tur, metin = ad) {
  const tablo = EKLER[tur];
  if (!tablo || dil !== "tr") return metin;  // öbür dillerde ek yok
  const kucuk = metin.toLocaleLowerCase("tr");
  let son = "e";
  for (let i = kucuk.length - 1; i >= 0; i--) if (UNLULER[kucuk[i]]) { son = UNLULER[kucuk[i]]; break; }
  const sonHarf = kucuk[kucuk.length - 1];
  return `${metin}'${UNLULER[sonHarf] ? tablo.kaynastirma : ""}${tablo[son]}`;
}
