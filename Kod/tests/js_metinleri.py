"""JavaScript dosyasındaki metinleri okur (çeviri testleri için; Ariadne'deki Js_Texts.py'nin uyarlaması).

Ayrıştırıcı değil, tarayıcı: açıklama, metin, şablon ve düzenli ifadeyi tanır; cev("...") ve cev`...` içindeki metni
sarılmamış olandan ayırmaya bu yeter.
"""

import json
import re
from dataclasses import dataclass

_ONCE_DUZENLI = re.compile(r"(?:^|[(,=:\[!&|?{};+\-*%<>~^]|\b(?:return|typeof|case|in|of|await))\s*$")
_CAGRI = re.compile(r"(?<![\w.$])(\w+)\(\s*$")
_ETIKET = re.compile(r"(?<![\w.$])(\w+)$")
_KACISLAR = {"n": "\n", "t": "\t", "r": "\r", "b": "\b", "f": "\f", "v": "\v", "0": "\0", "\n": ""}


@dataclass(frozen=True)
class Metin:
    satir: int
    deger: str  # şablonda doldurulan yerler {0}, {1}
    sarili: bool  # cev("...") ya da cev`...` içinde
    once: str  # hemen önceki kod
    sonra: str = ""  # sonraki karakterler
    bas: int = 0  # dosyadaki yeri: açılan tırnak
    son: int = 0  # kapanan tırnaktan sonrası


def _coz(ham: str) -> str:
    def one(eslesme: re.Match) -> str:
        bulunan = eslesme.group(1)
        if bulunan[0] == "u":
            return chr(int(bulunan[1:].strip("{}"), 16))
        if bulunan[0] == "x":
            return chr(int(bulunan[1:], 16))
        return _KACISLAR.get(bulunan, bulunan)

    return re.sub(r"\\(u\{[0-9a-fA-F]+\}|u[0-9a-fA-F]{4}|x[0-9a-fA-F]{2}|[\s\S])", one, ham)


def metinler(kaynak: str, isaret: str = "cev") -> list[Metin]:
    """Dosyadaki bütün metinler ve şablonlar; isaret: çeviren işlevin adı."""
    kaynak = kaynak.replace("\r\n", "\n")
    bulunan: list[Metin] = []
    _tara(kaynak, 0, bulunan, isaret, bitis=None)
    return sorted(bulunan, key=lambda text: text.satir)


def _tara(kaynak: str, at: int, bulunan: list[Metin], isaret: str, bitis: str | None) -> int:
    """at'ten kodun sonuna ya da şablondaki boşluğu kapatan süslü paranteze kadar okur."""
    derinlik = 0
    while at < len(kaynak):
        harf = kaynak[at]
        if kaynak.startswith("//", at):
            at = kaynak.find("\n", at)
            if at < 0:
                return len(kaynak)
        elif kaynak.startswith("/*", at):
            at = kaynak.index("*/", at) + 2
        elif harf in "\"'":
            end = at + 1
            while kaynak[end] != harf:
                end += 2 if kaynak[end] == "\\" else 1
            once = kaynak[max(0, at - 60) : at]
            call = _CAGRI.search(once)
            bulunan.append(
                Metin(
                    kaynak.count("\n", 0, at) + 1,
                    _coz(kaynak[at + 1 : end]),
                    bool(call) and call.group(1) == isaret,
                    once,
                    kaynak[end + 1 : end + 12],
                    at,
                    end + 1,
                )
            )
            at = end + 1
        elif harf == "`":
            at = _sablon(kaynak, at, bulunan, isaret)
        elif harf == "/" and _ONCE_DUZENLI.search(kaynak[max(0, at - 40) : at]):
            at += 1
            sinifta = False  # a class: a slash there does not end it
            while sinifta or kaynak[at] != "/":
                if kaynak[at] == "\\":
                    at += 1
                elif kaynak[at] == "[":
                    sinifta = True
                elif kaynak[at] == "]":
                    sinifta = False
                at += 1
            at += 1
        elif harf == "{":
            derinlik += 1
            at += 1
        elif harf == "}":
            if bitis and derinlik == 0:
                return at + 1
            derinlik -= 1
            at += 1
        else:
            at += 1
    return at


def _sablon(kaynak: str, ilk: int, bulunan: list[Metin], isaret: str) -> int:
    once = kaynak[max(0, ilk - 60) : ilk]
    tag = _ETIKET.search(once)
    parcalar: list[str] = []
    bosluk = 0
    at = ilk + 1
    parca = at
    while kaynak[at] != "`":
        if kaynak[at] == "\\":
            at += 2
        elif kaynak.startswith("${", at):
            parcalar.append(_coz(kaynak[parca:at]) + f"{{{bosluk}}}")
            bosluk += 1
            at = parca = _tara(kaynak, at + 2, bulunan, isaret, bitis="}")
        else:
            at += 1
    parcalar.append(_coz(kaynak[parca:at]))
    bulunan.append(
        Metin(
            kaynak.count("\n", 0, ilk) + 1,
            "".join(parcalar),
            bool(tag) and tag.group(1) == isaret,
            once,
            kaynak[at + 1 : at + 12],
            ilk,
            at + 1,
        )
    )
    return at + 1


_SATIR = re.compile(r'^  ("(?:[^"\\]|\\.)*"): (\{.*\}|"(?:[^"\\]|\\.)*"),$')


def katalog(kaynak: str) -> dict[str, tuple[str, ...]]:
    """diller/*.js dosyasının satırları: metin ve çevirisi; {bir, cok} ise ikisi. Her satırda bir kayıt."""
    kaynak = kaynak.replace("\r\n", "\n")
    govde = kaynak[kaynak.index("export default {\n") + 17 : kaynak.rindex("\n};")]
    kayitlar: dict[str, tuple[str, ...]] = {}
    for satir in govde.split("\n"):
        if not satir.strip() or satir.strip().startswith("//"):
            continue
        eslesme = _SATIR.match(satir)
        assert eslesme, f"katalog satırı değil: {satir}"
        key, deger = json.loads(eslesme.group(1)), eslesme.group(2)
        assert key not in kayitlar, f"iki kez yazılmış: {key}"
        if deger.startswith("{"):
            one, other = re.fullmatch(r'\{ bir: ("(?:[^"\\]|\\.)*"), cok: ("(?:[^"\\]|\\.)*") \}', deger).groups()
            kayitlar[key] = (json.loads(one), json.loads(other))
        else:
            kayitlar[key] = (json.loads(deger),)
    return kayitlar
