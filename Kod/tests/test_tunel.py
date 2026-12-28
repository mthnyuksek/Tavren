"""v0.9.1: Tailscale Funnel tüneli (sahte tailscale komutu) + tünelden gelen isteğin yerel sayılmaması."""

import json

import pytest

from tavren.cekirdek.kasa import Kasa
from tavren.istemciler import cli
from tavren.istemciler.panel import tunel as tunel_mod
from tavren.istemciler.panel.erisim import yerel_mi
from tavren.istemciler.panel.sunucu import erisim_ac
from test_panel import hesap_bagla
from tavren.istemciler.panel.tunel import Tunel, TunelHatasi

AD = "asistan-pc.tail1234.ts.net"


class SahteTailscale:
    def __init__(self, durum="Running", funnel_hata=None):
        self.durum = durum
        self.funnel_hata = funnel_hata
        self.acik: dict[str, int] = {}   # https portu -> yerel port
        self.cagrilar = []

    @property
    def acik_port(self):
        return self.acik.get("443")

    def __call__(self, arg, zaman_asimi):
        a = arg[1:]
        self.cagrilar.append(a)
        if a == ["status", "--json"]:
            return 0, json.dumps({"BackendState": self.durum, "Self": {"DNSName": AD + "."}})
        if a == ["funnel", "status", "--json"]:
            if not self.acik:
                return 0, "{}"
            return 0, json.dumps({
                "TCP": {h: {"HTTPS": True} for h in self.acik},
                "Web": {f"{AD}:{h}": {"Handlers": {"/": {"Proxy": f"http://127.0.0.1:{p}"}}} for h, p in self.acik.items()},
                "AllowFunnel": {f"{AD}:{h}": True for h in self.acik}})
        if a[:2] == ["funnel", "--bg"]:
            if self.funnel_hata:
                return 1, self.funnel_hata
            self.acik[a[2].split("=", 1)[1]] = int(a[3].rsplit(":", 1)[1])
            return 0, "Available on the internet"
        if a[0] == "funnel" and a[-1] == "off":
            self.acik.pop(a[1].split("=", 1)[1], None)
            return 0, ""
        return 1, "bilinmeyen"


def test_tunel_durum_ac_kapat():
    ts = SahteTailscale()
    t = Tunel(ts, yol="tailscale")
    d = t.durum()
    assert d.giris and d.adres == f"https://{AD}" and not d.acik
    d = t.ac(8765)
    assert d.acik and d.hedef == "http://127.0.0.1:8765"
    # ikinci kasa aynı makinede başka https portunda
    d2 = t.ac(8766, "8443")
    assert d2.acik and d2.adres == f"https://{AD}:8443" and d2.hedef == "http://127.0.0.1:8766"
    assert t.durum().hedef == "http://127.0.0.1:8765"          # ilki etkilenmedi
    with pytest.raises(TunelHatasi, match="yalnızca"):
        t.ac(8767, "9000")
    t.kapat()
    assert not t.durum().acik and t.durum("8443").acik
    t.kapat("8443")
    assert not ts.acik


def test_tunel_hatalari(monkeypatch):
    monkeypatch.setattr(tunel_mod.platform, "tailscale_yolu", lambda: None)
    assert not Tunel(SahteTailscale()).durum().kurulu
    with pytest.raises(TunelHatasi, match="kurulu değil"):
        Tunel(SahteTailscale()).ac(8765)
    with pytest.raises(TunelHatasi, match="tailscale up"):
        Tunel(SahteTailscale(durum="NeedsLogin"), yol="ts").ac(8765)
    ts = SahteTailscale(funnel_hata="Funnel is not enabled. Visit https://login.tailscale.com/f/funnel?node=x")
    with pytest.raises(TunelHatasi, match="onay istiyor"):
        Tunel(ts, yol="ts").ac(8765)


def test_tunelden_gelen_istek_yerel_degil():
    assert yerel_mi("127.0.0.1", {"host": "127.0.0.1:8765"})
    assert yerel_mi("127.0.0.1", {"host": "localhost:8765"})
    assert yerel_mi("::1", {"host": "[::1]:8765"})
    assert yerel_mi("127.0.0.1", {})
    # tünel vekil başlığı eklemese bile Host yerel değil
    assert not yerel_mi("127.0.0.1", {"host": AD})
    assert not yerel_mi("127.0.0.1", {"host": "127.0.0.1:8765", "x-forwarded-for": "8.8.8.8"})
    assert not yerel_mi("192.168.1.5", {"host": "localhost"})


def test_cli_tunel(tmp_path, monkeypatch, capsys):
    kasa = Kasa.olustur(tmp_path / "K")
    hesap_bagla(kasa)
    ts = SahteTailscale()
    monkeypatch.setattr(tunel_mod.platform, "tailscale_yolu", lambda: "tailscale")
    monkeypatch.setattr(tunel_mod, "_calistir", ts)
    assert cli.main(["tunel", "ac", "--kasa", str(kasa.kok)]) == 1          # şifre yok
    c = capsys.readouterr()
    assert "şifre" in c.err + c.out
    assert ts.acik_port is None
    erisim_ac(kasa).sifre_belirle("uzun-bir-sifre")
    assert cli.main(["tunel", "ac", "--kasa", str(kasa.kok)]) == 0
    assert f"https://{AD}" in capsys.readouterr().out and ts.acik_port == 8765
    assert cli.main(["tunel", "durum", "--kasa", str(kasa.kok)]) == 0
    assert "AÇIK" in capsys.readouterr().out
    assert cli.main(["tunel", "kapat", "--kasa", str(kasa.kok)]) == 0
    assert ts.acik_port is None
    # ikinci kasa: kendi portu ve tünel portu ayarlarından
    misafir = Kasa.olustur(tmp_path / "M")
    from tavren.cekirdek.ayarlar import Ayarlar
    Ayarlar(misafir).ayarla("panel.port", 8766)
    Ayarlar(misafir).ayarla("panel.tunel_portu", "8443")
    hesap_bagla(misafir)
    erisim_ac(misafir).sifre_belirle("baska-uzun-sifre")
    assert cli.main(["tunel", "ac", "--kasa", str(misafir.kok)]) == 0
    assert f"https://{AD}:8443" in capsys.readouterr().out and ts.acik == {"8443": 8766}


def test_tailscale_servis_yolundan_bulunur(tmp_path, monkeypatch):
    """Özel klasöre kurulmuş ve PATH henüz yenilenmemişse Windows servis kaydındaki yoldan bulunur."""
    from tavren.cekirdek import platform
    (tmp_path / "tailscale.exe").write_bytes(b"")
    monkeypatch.setattr(platform.shutil, "which", lambda ad: None)
    monkeypatch.setattr(platform, "WINDOWS", True)
    monkeypatch.setattr(platform, "_tailscale_servis_klasoru", lambda: str(tmp_path))
    assert platform.tailscale_yolu() == str(tmp_path / "tailscale.exe")
    monkeypatch.setattr(platform, "_tailscale_servis_klasoru", lambda: None)
    monkeypatch.setattr(platform.os.path, "isfile", lambda y: False)
    assert platform.tailscale_yolu() is None
