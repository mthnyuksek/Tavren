// Telefondan bağlanma sihirbazı (Ayarlar → Erişim): Tailscale kur → giriş → bağlantı → QR.
// Sunucu tarafı panel/telefon.py; yalnızca bu bilgisayardan çalışır ve yalnızca tailnet içine açar.

import { al, gonder } from "./api.js";
import { el, dene, onayla, bildir } from "./araclar.js";
import { cev, sunucudan } from "./dil.js";

const YOKLAMA_MS = 3000;

export function telefonBolumu(yenidenCiz) {
  const govde = el("div", { sinif: "yigin" }, el("p", { sinif: "soluk kucuk-yazi" }, cev("Denetleniyor…")));
  const kutu = el("div", { sinif: "kart yigin" }, el("h3", { style: "margin:0" }, cev("Telefondan bağlan")), govde);
  let son = "";
  let zaman = null;
  let otomatikDenendi = false;

  async function yenile() {
    clearTimeout(zaman);
    let d;
    try {
      d = await al("/api/telefon");
    } catch (e) {
      govde.replaceChildren(el("p", { sinif: "soluk kucuk-yazi" }, e.durum === 404
        ? cev("Bu özellik için önce Tavren'i kapatıp yeniden aç (güncelleme yeni kuruldu).") : e.message));
      return;
    }
    const imza = JSON.stringify(d);
    if (imza !== son) { son = imza; ciz(d); }
    // şifre, kurulum ve giriş tamamsa bağlantı düğme beklemeden kurulur (bir kez; kaldırıldıysa otomatik kapalıdır)
    if (!otomatikDenendi && d.otomatik && d.adim === "bagla" && d.sifre_var && d.hesapli !== false
        && !d.internete_acik && !d.hata) {
      otomatikDenendi = true;
      await dene(() => gonder("/api/telefon/bagla", {}));
      son = "";
      return yenile();
    }
    // kurulum, giriş ve onay kullanıcıda: sayfa açıkken kendiliğinden ilerlesin
    if (d.yerel && d.adim !== "hazir") zaman = setTimeout(() => { if (kutu.isConnected) yenile(); }, YOKLAMA_MS);
  }

  const adimYap = (yol, govdeVerisi) => async (e) => {
    const dugme = e.currentTarget;
    dugme.disabled = true;
    await dene(() => gonder(yol, govdeVerisi));
    dugme.disabled = false;
    son = "";
    await yenile();
  };
  const dugme = (yazi, tikla, sinif = "dugme birincil") => el("button", { type: "button", sinif, onclick: tikla }, yazi);
  const not = (...c) => el("p", { sinif: "soluk kucuk-yazi" }, ...c);
  const dis = (adres, yazi) => el("a", { href: adres, target: "_blank", rel: "noopener" }, yazi || adres);
  // hata metnindeki bağlantılar tıklanabilir olsun
  const hata = (metin) => el("p", { sinif: "hata-metni" },
    sunucudan(metin).split(/(https:\/\/[^\s"]+)/).map((p, i) => (i % 2 ? dis(p) : p)));

  function sifreFormu() {
    const yeni = el("input", { type: "password", placeholder: cev("Yeni şifre (en az 8 karakter)"), minlength: "8", required: true, autocomplete: "new-password" });
    const tekrar = el("input", { type: "password", placeholder: cev("Şifre (tekrar)"), minlength: "8", required: true, autocomplete: "new-password" });
    return el("form", { sinif: "yigin", onsubmit: async (e) => {
      e.preventDefault();
      if (yeni.value !== tekrar.value) return bildir(cev("Şifreler aynı değil."), true);
      if (await dene(() => gonder("/api/sifre", { yeni: yeni.value }), cev("Şifre kaydedildi")) !== undefined) yenidenCiz();
    } }, not(cev("Önce bir panel şifresi belirle: telefon bu şifreyle girecek.")), yeni, tekrar,
    el("button", { sinif: "dugme birincil", type: "submit" }, cev("Şifreyi kaydet")));
  }

  function kurulum(d) {
    if (!d.windows) return [not(cev("Tailscale bu bilgisayarda kurulu değil. Kurulum: "), dis(d.indirme_sayfasi))];
    const k = d.kurulum;
    const basla = (yontem) => (e) => {
      if (onayla(cev("Tailscale resmî kaynaktan indirilip bu bilgisayara kurulacak. Devam edilsin mi?"))) {
        adimYap("/api/telefon/kur", { yontem })(e);
      }
    };
    return [
      el("strong", {}, cev("1. Adım: Tailscale'i kur")),
      not(cev("Tailscale, telefonunla bu bilgisayar arasında yalnızca sana ait, şifreli bir bağlantı kurar (kişisel kullanım ücretsiz). Kurulumda Windows yönetici onayı ister; onu sen vereceksin.")),
      k.asama ? el("p", {}, sunucudan(k.asama)) : null,
      k.hata ? hata(k.hata) : null,
      k.suruyor ? null : el("div", { sinif: "satir" }, dugme(cev("Tailscale'i kur"), basla("")),
        k.hata ? dugme(cev("Resmî yükleyiciyle dene"), basla("indir"), "dugme") : null),
      not(cev("Elle kurmak istersen: "), dis(d.indirme_sayfasi)),
    ];
  }

  function giris(d) {
    return [
      el("strong", {}, cev("2. Adım: Tailscale hesabına giriş yap")),
      not(cev("Google, Microsoft, Apple ya da GitHub hesabınla girebilirsin. Telefonda da AYNI hesabı kullanacaksın.")),
      d.hata ? hata(d.hata) : null,
      d.giris_adresi ? el("p", {}, dis(d.giris_adresi, cev("Giriş sayfasını aç")), cev(" (girince bu sayfa kendiliğinden ilerler)")) : null,
      d.giris_adresi || d.baglanti === "NeedsMachineAuth" ? null : dugme(cev("Giriş yap"), adimYap("/api/telefon/giris")),
    ];
  }

  function baglama(d) {
    return [
      el("strong", {}, cev("3. Adım: Bağlantıyı kur")),
      not(cev`Bilgisayarın Tailscale adı: ${d.makine || "?"}${d.hesap ? cev(" · hesap: ") + d.hesap : ""}`),
      d.https_kapali ? not(cev("Hesabında HTTPS sertifikası henüz açık değil görünüyor: "),
        dis("https://login.tailscale.com/admin/dns"), cev(" sayfasında \"HTTPS Certificates\" bölümünden aç.")) : null,
      d.internete_acik ? not(cev("Bu panel için internete açık (Funnel) bir adres zaten var; ona dokunulmaz. Aşağıdaki düğme yalnızca senin cihazlarına açık ayrı bir adres kurar.")) : null,
      d.hata ? hata(d.hata) : null,
      dugme(cev("Bağlantıyı kur"), adimYap("/api/telefon/bagla")),
    ];
  }

  const kaldirDugmesi = () => dugme(cev("Bağlantıyı kaldır"), (e) => {
    if (onayla(cev("Telefon bağlantısı kaldırılsın mı?"))) adimYap("/api/telefon/kaldir")(e);
  }, "dugme kucuk");

  function hazir(d) {
    return [
      el("p", {}, el("span", { sinif: "cip basari" }, cev("Hazır")), cev(" Yalnızca kendi Tailscale cihazların açabilir.")),
      el("div", { sinif: "telefon-qr", html: d.qr }),
      el("p", { style: "overflow-wrap:anywhere" }, dis(d.adres)),
      el("ol", { sinif: "telefon-adimlar kucuk-yazi" },
        el("li", {}, cev("Telefona \"Tailscale\" uygulamasını kur (App Store / Play Store) ve aynı hesapla gir; bağlantı açık olsun.")),
        el("li", {}, cev("Telefonun kamerasıyla QR kodu okut (ya da adresi tarayıcıya yaz).")),
        el("li", {}, cev("Panel şifreni gir. Tarayıcı menüsünden \"Ana ekrana ekle\" dersen uygulama gibi açılır."))),
      not(cev("Bilgisayar ve Tavren açık olduğu sürece çalışır.")),
      el("div", { sinif: "satir" }, kaldirDugmesi()),
    ];
  }

  function ciz(d) {
    let icerik;
    if (!d.yerel) icerik = [not(cev("Telefon bağlantısı, panelin çalıştığı bilgisayarda bu sayfa açılarak kurulur."))];
    else if (d.hesapli === false) {  // hesapsız kasa dışarı açılmaz; eski bağlantı yalnızca kaldırılır
      icerik = [not(cev("Bu kasanın hesabı yok; telefondan açılamaz. Önce yönetim panelinde bu kasaya bir hesap ekle.")),
        d.adim === "hazir" ? el("div", { sinif: "satir" }, kaldirDugmesi()) : null];
    } else if (!d.sifre_var) icerik = [sifreFormu()];
    else if (d.adim === "kur") icerik = kurulum(d);
    else if (d.adim === "giris") icerik = giris(d);
    else if (d.adim === "bagla") icerik = baglama(d);
    else icerik = hazir(d);
    govde.replaceChildren(...icerik.filter(Boolean));
  }

  yenile();
  return kutu;
}
