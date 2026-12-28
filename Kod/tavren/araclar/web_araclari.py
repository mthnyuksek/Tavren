"""Web araçları: sağlayıcının YERLEŞİK araçları (Claude Code'un WebSearch / WebFetch'i).

Abonelik içinde; API anahtarı ya da yerel model gerekmez. Burada yalnızca ad, açıklama ve izin
ayarı tanımlıdır; çalıştırma sağlayıcıdadır. Bir sağlayıcı bunları desteklemiyorsa
(`Yetenekler.yerlesik_araclar`) Asistan'ya verilmez ve yetenek listesinde eksik görünür.
"Onay" seviyesinde Claude CLI izin sorusunu Asistan'nın `izin_iste` iç aracına yollar.
"""

from __future__ import annotations

from tavren.araclar.kayit import AracTanimi

ARACLAR: tuple[AracTanimi, ...] = (
    AracTanimi(
        "web_ara",
        "İnternette arama yapar (güncel bilgi, haber, hava durumu, fiyatlar...). Bilmediğin ya da değişmiş "
        "olabilecek bilgiler için kullan.",
        {}, None, "web", "izinler.web_ara", yerlesik="WebSearch", gunlukle=True),
    AracTanimi(
        "web_oku",
        "Bir web sayfasının içeriğini okur (adres biliniyorsa).",
        {}, None, "web", "izinler.web_oku", yerlesik="WebFetch", gunlukle=True),
)
