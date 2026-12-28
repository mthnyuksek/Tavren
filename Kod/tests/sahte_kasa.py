"""Testler için sahte kasa süreci: komut satırı kasa imzasına uyar, portu dinler, istenirse içinden bir komut çalıştırır.

Kullanım: python sahte_kasa.py <port> <komut_dosyası|-> asistan panel --kasa <kök>
- Komut dosyası verilirse (JSON argüman listesi), dinlemeye başladıktan sonra onu ÇOCUK süreç olarak çalıştırır
  (asistanın kendi kasasını `asistan kasa yeniden-baslat` ile yeniden başlatmasının taklidi) ve bitmesini bekler.
"""

import json
import socket
import subprocess
import sys
import time

port = int(sys.argv[1])
s = socket.socket()
s.bind(("127.0.0.1", port))
s.listen()
if sys.argv[2] != "-":
    with open(sys.argv[2], encoding="utf-8") as f:
        arguman = json.load(f)
    flags = 0x08000000 if sys.platform == "win32" else 0
    sonuc = subprocess.run(arguman, capture_output=True, text=True, encoding="utf-8", errors="replace",
                           timeout=120, creationflags=flags)
    with open(sys.argv[2] + ".cikti", "w", encoding="utf-8") as f:
        f.write(f"{sonuc.returncode}\n{sonuc.stdout}\n{sonuc.stderr}")
while True:
    time.sleep(1)
