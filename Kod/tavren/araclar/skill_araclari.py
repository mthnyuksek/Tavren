"""Skill araçları (v0.10): skill_listele, skill_oku, skill_yaz.

Okuma her zaman serbest (dosya_oku kapatılsa ya da kısıtlı modda olsa bile: skill Asistan'nın kendi
talimatıdır). Yazma `izinler.skill_yaz`a tabidir; her yazma eski hâliyle yedeklenir ve
`skill_degisiklikleri`ne `kaynak=asistan` ile kaydedilir (panel canlı gösterir). Silme aracı yok.
"""

from __future__ import annotations

from tavren.araclar.kayit import TOPLU, AracBaglami, AracHatasi, AracTanimi
from tavren.cekirdek import skiller


def _listele(b: AracBaglami, g: dict) -> str:
    iyiler, hatalilar = skiller.tara(b.kasa)
    if not iyiler and not hatalilar:
        return "Hiç skill yok. skill_yaz ile oluşturabilirsin."
    satirlar = [f"{len(iyiler)} skill:"] + [f"- {s.ad}: {s.aciklama} ({s.boyut} bayt, {s.degisti})" for s in iyiler]
    if hatalilar:
        satirlar += ["Okunamayan dosyalar (kullanıcı düzeltmeli):"] + [f"- {h.dosya}: {h.neden}" for h in hatalilar]
    d = {s.ad: s.aciklama for s in iyiler}
    satirlar.append(f"Açıklamaların toplamı ~{skiller.dizin_tokeni(d)} token.")
    if (uyari := skiller.boyut_uyarisi(d, b.ayarlar().al("skiller.aciklama_uyari_token"))):
        satirlar.append("UYARI: " + uyari)
    return "\n".join(satirlar)


def _oku(b: AracBaglami, g: dict) -> str:
    try:
        s = skiller.oku(b.kasa, str(g.get("ad") or ""))
    except skiller.SkillHatasi as e:
        raise AracHatasi(str(e)) from e
    return f"Skill `{s.ad}` (son değişiklik {s.degisti})\nAçıklama: {s.aciklama}\n\n{s.icerik}"


def _yaz(b: AracBaglami, g: dict) -> str:
    a = b.ayarlar()
    try:
        s, islem = skiller.yaz(b.kasa, b.arama.db, str(g.get("ad") or ""), str(g.get("aciklama") or ""),
                               str(g.get("icerik") or ""), "asistan", b.saat(), a.al("skiller.aciklama_azami_karakter"))
    except skiller.SkillHatasi as e:
        raise AracHatasi(str(e)) from e
    if islem == "ayni":
        return f"`{s.ad}` zaten aynı; değişiklik yapılmadı."
    metin = (f"Skill `{s.ad}` {'oluşturuldu' if islem == 'olustur' else 'güncellendi (eski hâli yedeklendi)'}. "
             "Kullanıcı bu değişikliği panelde görecek.")
    if (uyari := skiller.boyut_uyarisi(skiller.dizin(b.kasa), a.al("skiller.aciklama_uyari_token"))):
        metin += " UYARI: " + uyari
    return metin


def _yaz_ozet(g: dict) -> tuple[str, str]:
    icerik = str(g.get("icerik") or "")
    return (f"Skill yazma: {g.get('ad')} — {str(g.get('aciklama') or '')[:150]}",
            icerik[:1500] + ("\n…" if len(icerik) > 1500 else ""))


ARACLAR: tuple[AracTanimi, ...] = (
    AracTanimi(
        "skill_listele",
        "Skill'leri (ad, açıklama, boyut, değişiklik) listeler. Sistem promptundaki liste genelde yeterli.",
        {"type": "object", "properties": {}},
        _listele, "skill"),
    AracTanimi(
        "skill_oku",
        "Bir skill'in tam içeriğini açar. Mesaj ya da yapacağın iş bir skill'in açıklamasına uyuyorsa önce bunu çağır.",
        {"type": "object", "properties": {"ad": {"type": "string", "description": "skill adı, ör. 'gunluk-yazma'"},
                                          "toplu": TOPLU}, "required": ["ad"]},
        _oku, "skill"),
    AracTanimi(
        "skill_yaz",
        "Skill oluşturur ya da tamamen değiştirir (eski hâli yedeklenir). Kalıcı bir kural/yöntem öğrenince kullan. Değiştirmeden önce skill_oku ile oku, korunacakları dahil et. Silme yok.",
        {"type": "object", "properties": {
            "ad": {"type": "string", "description": "küçük harf, rakam, - _ (Türkçe harf yok), ör. 'gunluk-plan'"},
            "aciklama": {"type": "string", "description": "1-2 cümle, ne zaman okunacağı: \"Şu durumda oku: ...\""},
            "icerik": {"type": "string", "description": "tam metin (Markdown)"}},
         "required": ["ad", "aciklama", "icerik"]},
        _yaz, "skill", "izinler.skill_yaz", ozetle=_yaz_ozet, gunlukle=True),
)
