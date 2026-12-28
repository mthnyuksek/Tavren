"""Küçük QR kod üretici (telefon bağlantı adresi için; bağımlılık eklememek adına).

Yalnızca gereken kadarı: bayt kipi, M hata düzeltme düzeyi, sürüm 1–6 (en fazla 106 bayt). ISO/IEC 18004.
"""

from __future__ import annotations

# sürüm: (veri kodsözcüğü, blok başına düzeltme, blok sayısı)
_SURUMLER = {1: (16, 10, 1), 2: (28, 16, 1), 3: (44, 26, 1), 4: (64, 18, 2), 5: (86, 24, 2), 6: (108, 16, 4)}
_MASKELER = (lambda x, y: (x + y) % 2, lambda x, y: y % 2, lambda x, y: x % 3, lambda x, y: (x + y) % 3,
             lambda x, y: (x // 3 + y // 2) % 2, lambda x, y: x * y % 2 + x * y % 3,
             lambda x, y: (x * y % 2 + x * y % 3) % 2, lambda x, y: ((x + y) % 2 + x * y % 3) % 2)


class QrHatasi(ValueError):
    pass


def _carp(a: int, b: int) -> int:
    """GF(256), x^8+x^4+x^3+x^2+1."""
    r = 0
    for i in range(7, -1, -1):
        r = (r << 1) ^ ((r >> 7) * 0x11D)
        r ^= ((b >> i) & 1) * a
    return r


def _duzeltme(veri: list[int], adet: int) -> list[int]:
    """Reed-Solomon kalanı."""
    bolen = [0] * (adet - 1) + [1]
    kok = 1
    for _ in range(adet):
        for j in range(adet):
            bolen[j] = _carp(bolen[j], kok) ^ (bolen[j + 1] if j + 1 < adet else 0)
        kok = _carp(kok, 2)
    kalan = [0] * adet
    for b in veri:
        carpan = b ^ kalan.pop(0)
        kalan.append(0)
        for i, k in enumerate(bolen):
            kalan[i] ^= _carp(k, carpan)
    return kalan


def _kodsozcukler(veri: bytes, surum: int) -> list[int]:
    kapasite, ec, blok = _SURUMLER[surum]
    bitler = "0100" + f"{len(veri):08b}" + "".join(f"{b:08b}" for b in veri)
    bitler += "0" * min(4, kapasite * 8 - len(bitler))
    bitler += "0" * (-len(bitler) % 8)
    sozcukler = [int(bitler[i:i + 8], 2) for i in range(0, len(bitler), 8)]
    sozcukler += [(0xEC, 0x11)[i % 2] for i in range(kapasite - len(sozcukler))]
    boy = kapasite // blok
    bloklar = [sozcukler[i * boy:(i + 1) * boy] for i in range(blok)]
    ecler = [_duzeltme(b, ec) for b in bloklar]
    return [b[i] for i in range(boy) for b in bloklar] + [e[i] for i in range(ec) for e in ecler]


def _ceza(m: list[list[int]]) -> int:
    n = len(m)
    ceza = 0
    for satirlar in (m, [list(s) for s in zip(*m)]):
        for s in satirlar:
            dizi = "".join(map(str, s))
            uzunluk, onceki = 0, ""
            for c in dizi:
                uzunluk = uzunluk + 1 if c == onceki else 1
                onceki = c
                ceza += 3 if uzunluk == 5 else (1 if uzunluk > 5 else 0)
            for kalip in ("00001011101", "10111010000"):
                ceza += 40 * sum(dizi.startswith(kalip, i) for i in range(n - 10))
    ceza += 3 * sum(m[y][x] == m[y][x + 1] == m[y + 1][x] == m[y + 1][x + 1] for y in range(n - 1) for x in range(n - 1))
    koyu = sum(map(sum, m))
    return ceza + 10 * (abs(koyu * 20 - n * n * 10) // (n * n))


def matris(metin: str) -> list[list[int]]:
    """Kare matris; 1 = koyu modül (sessiz kenar hariç)."""
    veri = metin.encode("utf-8")
    surum = next((s for s, (k, _, _) in _SURUMLER.items() if len(veri) <= k - 2), None)
    if surum is None:
        raise QrHatasi("QR için adres çok uzun.")
    n = 17 + 4 * surum
    m = [[0] * n for _ in range(n)]
    sabit = [[False] * n for _ in range(n)]

    def koy(x: int, y: int, koyu: int) -> None:
        m[y][x], sabit[y][x] = int(koyu), True

    for i in range(n):  # zamanlama çizgileri
        koy(6, i, i % 2 == 0)
        koy(i, 6, i % 2 == 0)
    for cx, cy in ((3, 3), (n - 4, 3), (3, n - 4)):  # köşe desenleri
        for dy in range(-4, 5):
            for dx in range(-4, 5):
                if 0 <= cx + dx < n and 0 <= cy + dy < n:
                    koy(cx + dx, cy + dy, max(abs(dx), abs(dy)) not in (2, 4))
    if surum > 1:  # hizalama deseni (sürüm 2-6'da tek)
        for dy in range(-2, 3):
            for dx in range(-2, 3):
                koy(n - 7 + dx, n - 7 + dy, max(abs(dx), abs(dy)) != 1)

    def bicim(maske: int) -> None:
        kalan = maske  # M düzeyinin biti 00
        for _ in range(10):
            kalan = (kalan << 1) ^ ((kalan >> 9) * 0x537)
        bit = ((maske << 10) | kalan) ^ 0x5412
        b = [(bit >> i) & 1 for i in range(15)]
        for i in range(6):
            koy(8, i, b[i])
        koy(8, 7, b[6])
        koy(8, 8, b[7])
        koy(7, 8, b[8])
        for i in range(9, 15):
            koy(14 - i, 8, b[i])
        for i in range(8):
            koy(n - 1 - i, 8, b[i])
        for i in range(8, 15):
            koy(8, n - 15 + i, b[i])
        koy(8, n - 8, 1)

    bicim(0)  # yerini ayır
    bitler = [(s >> i) & 1 for s in _kodsozcukler(veri, surum) for i in range(7, -1, -1)]
    sira = 0
    sag = n - 1
    while sag >= 1:
        if sag == 6:
            sag = 5
        for adim in range(n):
            for x in (sag, sag - 1):
                y = n - 1 - adim if (sag + 1) & 2 == 0 else adim
                if not sabit[y][x] and sira < len(bitler):
                    m[y][x] = bitler[sira]
                    sira += 1
        sag -= 2

    def maskele(maske: int) -> list[list[int]]:
        bicim(maske)
        return [[m[y][x] ^ (not sabit[y][x] and _MASKELER[maske](x, y) == 0) for x in range(n)] for y in range(n)]

    return min((maskele(i) for i in range(8)), key=_ceza)


def svg(metin: str) -> str:
    """Beyaz zeminli (koyu temada da okunsun), 4 modül sessiz kenarlı SVG."""
    m = matris(metin)
    n = len(m) + 8
    yol = "".join(f"M{x + 4},{y + 4}h1v1h-1z" for y, s in enumerate(m) for x, k in enumerate(s) if k)
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {n} {n}" shape-rendering="crispEdges" '
            f'role="img" aria-label="Adresin QR kodu"><rect width="{n}" height="{n}" fill="#fff"/>'
            f'<path d="{yol}" fill="#000"/></svg>')
