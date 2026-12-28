"""Telegram bağlantı kaydı: bot token'ı + Asistan'ya yazmasına izin verilen kullanıcılar.

`<kasa>/Sistem/telegram.json`. Token gizlidir: ayar şemasına konmaz (panelde görünmesin),
Asistan'nın dosya araçları Sistem/'e hiç erişemez. Kasa şifrelenmediği için dosya düz metindir.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any


class TelegramKaydi:
    def __init__(self, dosya: Path):
        self.dosya = dosya
        self._veri: dict[str, Any] = self._oku()

    def _oku(self) -> dict[str, Any]:
        if not self.dosya.is_file():
            return {}
        try:
            return json.loads(self.dosya.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return {}

    def _yaz(self) -> None:
        self.dosya.parent.mkdir(parents=True, exist_ok=True)
        gecici = self.dosya.with_suffix(".tmp")
        gecici.write_text(json.dumps(self._veri, ensure_ascii=False, indent=1), encoding="utf-8")
        gecici.replace(self.dosya)

    @property
    def token(self) -> str:
        return str(self._veri.get("token", ""))

    @property
    def bot_adi(self) -> str:
        return str(self._veri.get("bot", ""))

    @property
    def izinliler(self) -> dict[int, str]:
        return {int(k): v for k, v in (self._veri.get("izinli") or {}).items()}

    @property
    def hazir(self) -> bool:
        return bool(self.token and self.izinliler)

    def token_yaz(self, token: str, bot_adi: str) -> None:
        if token != self.token:
            self._veri["izinli"] = {}  # başka bot: eski izinler geçmez
        self._veri.update(token=token, bot=bot_adi)
        self._yaz()

    def izinli_ekle(self, kimlik: int, ad: str) -> None:
        self._veri.setdefault("izinli", {})[str(kimlik)] = ad
        self._yaz()

    def izinli_cikar(self, kimlik: int) -> bool:
        izinli = self._veri.get("izinli") or {}
        if str(kimlik) not in izinli:
            return False
        del izinli[str(kimlik)]
        self._yaz()
        return True

    def kaldir(self) -> None:
        self._veri = {}
        self.dosya.unlink(missing_ok=True)


def kayit_ac(kasa) -> TelegramKaydi:
    return TelegramKaydi(kasa.sistem / "telegram.json")
