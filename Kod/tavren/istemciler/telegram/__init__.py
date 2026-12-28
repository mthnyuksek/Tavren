"""Telegram istemcisi (v0.7).

Bot, `asistan panel` sürecinin içinde çalışır: aynı orkestratör, aynı Claude süreci, aynı onay köprüsü.
Telegram'dan yazılan mesaj tek sohbete `kanal="telegram"` ile girer, panelde de canlı görünür.

- istemci.py  bağımlılıksız Bot API istemcisi (asyncio HTTPS, uzun yoklama iptal edilebilir)
- kayit.py    token + izinli kullanıcılar (<kasa>/Sistem/telegram.json; Asistan'nın araçları Sistem/'e erişemez)
- bicim.py    Telegram'a giden metin: 4096 sınırına bölme, basit Markdown -> HTML
- bot.py      yoklama, izin denetimi, akan cevap (mesaj düzenleyerek), onay düğmeleri, eşleştirme
"""
