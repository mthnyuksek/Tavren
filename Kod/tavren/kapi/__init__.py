"""Tek kapı (v0.21): tek portta kullanıcı adı + parola ile giriş, kullanıcıyı kendi kasasının paneline aktarır.

- `ayarlar.py`   kapının ayar şeması (`kapi.toml`, kasa ayarlarından ayrı)
- `kaynak.py`    isteğin nereden geldiği: bu bilgisayar / Tailscale ağı / internet (Funnel)
- `hesaplar.py`  hesaplar (scrypt parola), oturumlar, deneme sınırı, kasaya bağlama (paylaşılan sır)
- `arka_uc.py`   kasa panelinin kapıdan gelen isteği doğrulaması (`Sistem/kapi.json`)
- `sunucu.py`    kapı HTTP sunucusu + ters vekil (SSE, yükleme, indirme akarak)
- `yonetim.py`   yalnızca localhost'ta açılan yönetim paneli (v0.21'de "kısıtlama paneli"): kasalar, hesaplar,
                 kısıtlamalar
- `kasa_yonetimi.py` kasaları/kapıyı penceresiz başlatma, durum, doğrulanmış süreç ağacını durdurma (v0.22)
- `surecler.py`  süreç tablosu, port sahibi, ağaç durdurma, ayrık penceresiz başlatma (Windows ctypes / Linux /proc)
- `baslatici.py` yönetim panelinin tek kopyası, çalışan kopyaya komut, oturum açılışında başlatma
- `gunluk.py`    sınırlı büyüyen (dönen) günlük dosyaları
"""
