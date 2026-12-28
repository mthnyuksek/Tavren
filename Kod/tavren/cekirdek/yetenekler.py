"""Asistan'nın kendi yetenekleri hakkındaki bilgisi (sistem promptunun "Yeteneklerin" bölümü).

Asistan'nın isteği (2026-11-18): yapamadığı bir şey istendiğinde "bilmiyorum" değil
"yetkim yok" diyebilmek. Araç listesi gerçekten verilen araçlardan üretilir; sabit kısımlar
(yeni gelenler, eksikler) `varsayilanlar/yetenekler.toml`'da, her sürümde güncellenir.
"""

from __future__ import annotations

import tomllib
from importlib import resources

from tavren import __version__, modlar
from tavren.araclar import kayit
from tavren.cekirdek import kisilik

BILGI_SKILLI = "uygulama-bilgisi"


def veri() -> dict:
    return tomllib.loads(resources.files("tavren.varsayilanlar").joinpath("yetenekler.toml").read_text("utf-8"))


def _ilk_cumle(metin: str) -> str:
    """'Birinci cümle. İkincisi...' -> 'Birinci cümle.' (nokta + boşluktan böler; kısaysa olduğu gibi)."""
    metin = " ".join(str(metin or "").split())
    yer = metin.find(". ")
    return metin[: yer + 1] if 0 < yer < len(metin) - 2 else metin


def metin(araclar: tuple[str, ...], kullanici_adi: str, onayli: tuple[str, ...] = (), ayarlar=None) -> str:
    v = veri()

    def doldur(s: str) -> str:
        for yer, deger in kisilik.ad_yer_tutuculari(kullanici_adi).items():
            s = s.replace(yer, deger)
        return s

    satirlar = [f"## Yeteneklerin (Tavren {__version__})", "Şu an yapabildiklerin:"]
    satirlar += [f"- {doldur(s)}" for s in v.get("yapabildiklerin", [])]
    # v0.18.3: araç başına satır yok (araç tanımları modele zaten ayrıca gidiyor; ~1,7k token tekrar ediyordu).
    bilinen = [ad for ad in araclar if kayit.bul(ad) is not None]
    if bilinen:
        onaylilar = [f"`{ad}`" for ad in bilinen if ad in onayli]
        satirlar.append(f"- Araçların ({len(bilinen)}) tanımlarıyla birlikte geliyor; ne yaptıklarını oradan bil."
                        + (f" Her kullanımda {kisilik.ad_eki(kullanici_adi, 'in')} onayını isteyenler: "
                           f"{', '.join(onaylilar)}." if onaylilar else ""))

    eksikler = [(doldur(e["ne"]), e.get("ne_zaman", "")) for e in v.get("eksik", [])]
    for t in kayit.tumu():  # var olan ama şu an verilmeyen araçlar (kullanıcı kapattı ya da model desteklemiyor)
        if t.izin_ayari and t.ad not in araclar and not t.mod:
            eksikler.insert(0, (f"`{t.ad}`: {t.kisa_aciklama.rstrip('.')} — şu an kapalı ya da bu modelde yok", ""))
    if not set(araclar) & set(kayit.gruptakiler("hafiza")):
        eksikler.insert(0, ("Geçmiş konuşmaların ham dökümünü arayıp okumak (bu modelde araç yok; yalnızca "
                            "özetleri biliyorsun)", ""))
    satirlar += ["", "Henüz yapamadıkların (yetkin ya da aracın yok):"]
    for ne, ne_zaman in eksikler:
        plan = f" (planlanan: {ne_zaman})" if ne_zaman.startswith("v") else ""
        satirlar.append(f"- {ne}{plan}")

    if ayarlar is not None and (liste := modlar.durum(ayarlar)):
        satirlar += ["", "Modlar (ek yetenek paketleri; kullanıcı panelde Ayarlar → Modlar'dan açar/kurar):"]
        for m in liste:
            if not m["onayli"] and m["kaynak"] != "asistan":
                hal = "kapalı; açılması için {kullanici_adi_in} kodunu incelemesi gerekiyor (Ayarlar → Modlar → Kodu incele → Onayla ve aç)"
            elif not m["onayli"]:
                hal = f"senin yazdığın taslak, {{kullanici_adi_in}} onayını bekliyor (Ayarlar → Modlar → Kodu gör → Onayla)"
            elif m["acik"] and m["kurulu"]:
                hal = "açık" + (f", araçları: {', '.join(m['araclar'])}" if m["araclar"] else "")
            elif m["acik"]:
                hal = "açık ama bağımlılığı kurulu değil (Ayarlar → Modlar → Kur)"
            else:
                hal = "kapalı (Ayarlar → Modlar'dan açılabilir)"
            kim = " [senin yazdığın]" if m["kaynak"] == "asistan" else ""
            aciklama = _ilk_cumle(m["aciklama"])  # v0.18.3: ayrıntısı mod_oku'da
            satirlar.append(doldur(f"- {m['baslik']} (`{m['ad']}`){kim}: {aciklama} — {hal}"))

    if v.get("yeni"):
        satirlar += ["", "Bu sürümde sana yeni eklenenler:"]
        satirlar += [f"- {doldur(s)}" for s in v["yeni"]]

    # v0.12.2: ayrıntılı uygulama bilgisi yerleşik skill'de (skill araçları yoksa bu satır da yok).
    if "skill_oku" in araclar:
        satirlar += ["", f"Uygulamanın bir özelliği sorulursa ya da {kisilik.ad_eki(kullanici_adi, 'e')} bir şeyin nasıl/nerede yapılacağını "
                     f"anlatacaksan önce `skill_oku` ile 🔒 `{BILGI_SKILLI}` skill'ini oku; tahminle anlatma."]

    bildir = "eksik_bildir" in araclar
    satirlar += [
        "",
        "Listede olmayan ya da yapamayacağın bir şey istenirse yapıyormuş gibi davranma ve \"bilmiyorum\" "
        "deme; \"bunu yapmaya henüz yetkim / aracım yok\" de, gerekiyorsa ne zaman gelebileceğini söyle."
        + (f" Böyle bir durumda `eksik_bildir` ile not al; {kullanici_adi} bu listeyi görüyor. Eksik giderilince "
           "(o yetenek geldiyse) ya da yanlış bildirdiysen `eksik_sil` ile listeden kaldır." if bildir else ""),
    ]
    return "\n".join(satirlar)
