"""Ortak test ayarı: testler bilgisayarın gerçek ortak klasörüne (%LOCALAPPDATA%/Tavren) bakmasın."""

import os
import tempfile

# Oturum boyunca boş bir ortak klasör; alt süreçler (panel, MCP) de ortam değişkeninden devralır.
os.environ["ASISTAN_ORTAK"] = tempfile.mkdtemp(prefix="asistan_ortak_test_")
# Testler gerçek Başlangıç klasörüne (oturum açılışında başlatma) asla yazmasın; ileti kutusu açılmasın.
os.environ["ASISTAN_BASLANGIC_KLASORU"] = tempfile.mkdtemp(prefix="asistan_baslangic_test_")
os.environ["ASISTAN_UYARI_YOK"] = "1"
# Panel açılışı gerçek `tailscale serve` ayarını değiştirmesin (alt süreçler de devralır).
os.environ["ASISTAN_TELEFON_OTOMATIK_YOK"] = "1"

# Kasa araması ve kasa geçmişi gerçek klasörlere dokunmasın: olağan yerler taranmaz, yapılandırma geçici klasörde.
os.environ["ASISTAN_KASA_ARAMA"] = ""
os.environ["ASISTAN_YAPILANDIRMA"] = tempfile.mkdtemp(prefix="asistan_yapilandirma_test_")

# Testler, çalışan bir Asistan'ın içinden (ör. onun açtığı Claude oturumundan) başlatılırsa canlı sürecin onay
# köprüsüne istek yollamasın ve gerçek kasayı varsayılan sanmasın: devralınan bu değişkenleri temizle.
for _ad in ("ASISTAN_ONAY_PORT", "ASISTAN_ONAY_ANAHTAR", "ASISTAN_ONAY_ZAMAN_ASIMI", "ASISTAN_KASA"):
    os.environ.pop(_ad, None)
