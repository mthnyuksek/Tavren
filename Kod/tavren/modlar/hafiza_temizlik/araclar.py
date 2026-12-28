from tavren.araclar.kayit import AracBaglami, AracHatasi, AracTanimi


def _olgular(b: AracBaglami):
    from tavren.hafiza.olgular import Olgular
    return Olgular(b.arama.db)


def _listele(b: AracBaglami, g: dict) -> str:
    durum = str(g.get("durum") or "aktif")
    liste = _olgular(b).durumdakiler(durum, 1000)
    if not liste:
        return f"'{durum}' durumunda olgu yok."
    satirlar = [f"#{o.id} {o.zaman[:10]} {o.tur}{' kalıcı' if o.kalici else ''}: {o.metin}" for o in liste]
    return f"{len(liste)} olgu ({durum}):\n" + "\n".join(satirlar)


def _temizle(b: AracBaglami, g: dict) -> str:
    islem = str(g.get("islem") or "arsivle")
    if islem not in ("arsivle", "sil", "geri_getir"):
        raise AracHatasi("islem: arsivle, sil ya da geri_getir")
    idler = [int(i) for i in g.get("idler") or []]
    if not idler:
        raise AracHatasi("En az bir olgu numarası ver.")
    olgular = _olgular(b)
    sonuc = []
    for no in idler:
        o = olgular.al(no)
        if o is None:
            sonuc.append(f"#{no}: yok")
            continue
        if islem == "geri_getir":
            tamam = olgular.geri_getir(no)
        else:
            tamam = olgular.durum_degistir(no, "arsiv" if islem == "arsivle" else "silindi")
        sonuc.append(f"#{no} {'tamam' if tamam else 'değişmedi (durum: ' + o.durum + ')'}: {o.metin[:80]}")
    return f"{islem}:\n" + "\n".join(sonuc)


ARACLAR = (
    AracTanimi("olgu_listele", "Hafızadaki olguları numaralarıyla listeler (varsayılan aktif).",
               {"type": "object", "properties": {"durum": {"type": "string", "enum": ["aktif", "arsiv"]}}},
               _listele, "mod", gunlukle=True),
    AracTanimi("olgu_temizle",
               "YALNIZCA kullanıcı hafıza temizliği isteyince. arsivle (varsayılan): prompttan çıkar, aramada kalır, "
               "geri alınır. sil: aramadan da çıkar; yalnızca açıkça silinmesini istediklerinde. "
               "geri_getir: arşivdekini geri alır.",
               {"type": "object", "properties": {
                   "idler": {"type": "array", "items": {"type": "integer"}},
                   "islem": {"type": "string", "enum": ["arsivle", "sil", "geri_getir"]}},
                "required": ["idler"]},
               _temizle, "mod", gunlukle=True),
)
