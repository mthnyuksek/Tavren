"""Süreç tablosu, port sahibi, süreç ağacı durdurma ve penceresiz ayrık başlatma (v0.22, yönetim paneli için).

Platforma özel kod bu dosyada, iki uygulama arkasında:
- Windows: ctypes (Toolhelp32 süreç listesi, NtQueryInformationProcess komut satırı, GetProcessTimes oluşturma zamanı,
  GetExtendedTcpTable port sahibi). Dış süreç (PowerShell/netstat) çalıştırılmaz: hızlı ve pencere açmaz.
- Linux/Raspberry Pi: /proc.

Güvenlik kuralı: bir süreç ancak kimliği (pid + oluşturma zamanı) ve komut satırı imzası doğrulandıktan sonra
durdurulur; pid yeniden kullanılmışsa (oluşturma zamanı farklı) dokunulmaz. Ağaç, çocuğun ebeveynden sonra oluşmuş
olması şartıyla kurulur (ölmüş ebeveynin pid'ini alan alakasız süreç ağaca girmez).
"""

from __future__ import annotations

import contextlib
import os
import signal
import subprocess
import sys
import time
from dataclasses import dataclass
from pathlib import Path

from tavren.cekirdek import platform

WINDOWS = sys.platform == "win32"


@dataclass(frozen=True)
class Surec:
    pid: int
    ppid: int
    ad: str              # çalıştırılabilir dosya adı (python.exe, cmd.exe ...)
    komut: str           # tam komut satırı (okunamazsa "")
    olusturma: int       # oluşturma zamanı (platforma özgü birim; yalnızca eşitlik/sıra için)


# Dışarıdan gelen bağlantıyı bu bilgisayardaki bir porta taşıyan programlar. svchost: `netsh portproxy`;
# ssh: `ssh -R` (serveo, localhost.run). sshd listede yok: `ssh -L` ile gelen, bu bilgisayarda oturum açabilen biridir.
AKTARICILAR = frozenset("""tailscaled cloudflared ngrok nginx caddy httpd apache2 haproxy traefik envoy squid stunnel socat
frpc rathole bore chisel zrok lt ssh code-tunnel w3wp svchost docker-proxy com.docker.backend com.docker.vpnkit vpnkit
wireproxy""".split())


def _aktarici_adi(ad: str) -> bool:
    ad = ad.lower().removesuffix(".exe")
    return ad in AKTARICILAR or (len(ad) == 15 and any(a.startswith(ad) for a in AKTARICILAR))  # Linux adı 15'te keser


# ====================================================================== Windows
if WINDOWS:
    import ctypes
    from ctypes import wintypes

    _k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    _ntdll = ctypes.WinDLL("ntdll")
    _iphlp = ctypes.WinDLL("iphlpapi")

    _TH32CS_SNAPPROCESS = 0x00000002
    _PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
    _PROCESS_TERMINATE = 0x0001
    _SYNCHRONIZE = 0x00100000
    _INVALID_HANDLE = ctypes.c_void_p(-1).value

    class _PROCESSENTRY32W(ctypes.Structure):
        _fields_ = [("dwSize", wintypes.DWORD), ("cntUsage", wintypes.DWORD), ("th32ProcessID", wintypes.DWORD),
                    ("th32DefaultHeapID", ctypes.c_size_t), ("th32ModuleID", wintypes.DWORD),
                    ("cntThreads", wintypes.DWORD), ("th32ParentProcessID", wintypes.DWORD),
                    ("pcPriClassBase", ctypes.c_long), ("dwFlags", wintypes.DWORD),
                    ("szExeFile", ctypes.c_wchar * 260)]

    class _UNICODE_STRING(ctypes.Structure):
        _fields_ = [("Length", wintypes.USHORT), ("MaximumLength", wintypes.USHORT), ("Buffer", ctypes.c_void_p)]

    _k32.CreateToolhelp32Snapshot.restype = wintypes.HANDLE
    _k32.CreateToolhelp32Snapshot.argtypes = [wintypes.DWORD, wintypes.DWORD]
    _k32.Process32FirstW.argtypes = [wintypes.HANDLE, ctypes.POINTER(_PROCESSENTRY32W)]
    _k32.Process32NextW.argtypes = [wintypes.HANDLE, ctypes.POINTER(_PROCESSENTRY32W)]
    _k32.OpenProcess.restype = wintypes.HANDLE
    _k32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    _k32.CloseHandle.argtypes = [wintypes.HANDLE]
    _k32.GetProcessTimes.argtypes = [wintypes.HANDLE] + [ctypes.POINTER(wintypes.FILETIME)] * 4
    _k32.TerminateProcess.argtypes = [wintypes.HANDLE, wintypes.UINT]
    _k32.QueryFullProcessImageNameW.argtypes = [wintypes.HANDLE, wintypes.DWORD, wintypes.LPWSTR,
                                                ctypes.POINTER(wintypes.DWORD)]
    _k32.GetExitCodeProcess.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD)]
    _ntdll.NtQueryInformationProcess.restype = ctypes.c_long
    _ntdll.NtQueryInformationProcess.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.ULONG,
                                                 ctypes.POINTER(wintypes.ULONG)]
    _iphlp.GetExtendedTcpTable.restype = wintypes.DWORD
    _iphlp.GetExtendedTcpTable.argtypes = [ctypes.c_void_p, ctypes.POINTER(wintypes.DWORD), wintypes.BOOL,
                                           wintypes.ULONG, ctypes.c_int, wintypes.ULONG]

    def _ac(pid: int, erisim: int = _PROCESS_QUERY_LIMITED_INFORMATION):
        return _k32.OpenProcess(erisim, False, pid) or None

    def _olusturma_h(h) -> int:
        c, e, k, u = (wintypes.FILETIME() for _ in range(4))
        if not _k32.GetProcessTimes(h, ctypes.byref(c), ctypes.byref(e), ctypes.byref(k), ctypes.byref(u)):
            return 0
        return (c.dwHighDateTime << 32) | c.dwLowDateTime

    def _komut_h(h) -> str:
        gerek = wintypes.ULONG(0)
        _ntdll.NtQueryInformationProcess(h, 60, None, 0, ctypes.byref(gerek))  # ProcessCommandLineInformation
        if not gerek.value:
            return ""
        tampon = ctypes.create_string_buffer(gerek.value)
        if _ntdll.NtQueryInformationProcess(h, 60, tampon, gerek, ctypes.byref(gerek)) != 0:
            return ""
        us = _UNICODE_STRING.from_buffer(tampon)
        if not us.Buffer or not us.Length:
            return ""
        return ctypes.wstring_at(us.Buffer, us.Length // 2)

    def _tablo() -> dict[int, Surec]:
        anlik = _k32.CreateToolhelp32Snapshot(_TH32CS_SNAPPROCESS, 0)
        if not anlik or anlik == _INVALID_HANDLE:
            return {}
        sonuc: dict[int, Surec] = {}
        try:
            g = _PROCESSENTRY32W()
            g.dwSize = ctypes.sizeof(_PROCESSENTRY32W)
            ok = _k32.Process32FirstW(anlik, ctypes.byref(g))
            while ok:
                pid = int(g.th32ProcessID)
                komut, olusturma = "", 0
                if pid > 4:
                    h = _ac(pid)
                    if h:
                        try:
                            olusturma = _olusturma_h(h)
                            komut = _komut_h(h)
                        finally:
                            _k32.CloseHandle(h)
                sonuc[pid] = Surec(pid, int(g.th32ParentProcessID), g.szExeFile, komut, olusturma)
                ok = _k32.Process32NextW(anlik, ctypes.byref(g))
        finally:
            _k32.CloseHandle(anlik)
        return sonuc

    def _dinleyenler() -> dict[int, int]:
        """port → pid (LISTEN durumundaki IPv4 + IPv6 TCP soketleri)."""
        import socket as _s
        sonuc: dict[int, int] = {}
        for aile, satir_boyu, port_ofset, pid_ofset in ((2, 24, 8, 20), (23, 56, 20, 52)):
            boyut = wintypes.DWORD(0)
            _iphlp.GetExtendedTcpTable(None, ctypes.byref(boyut), False, aile, 3, 0)  # TCP_TABLE_OWNER_PID_LISTENER
            if not boyut.value:
                continue
            tampon = ctypes.create_string_buffer(boyut.value + 1024)
            boyut = wintypes.DWORD(len(tampon))
            if _iphlp.GetExtendedTcpTable(tampon, ctypes.byref(boyut), False, aile, 3, 0) != 0:
                continue
            ham = tampon.raw
            adet = int.from_bytes(ham[0:4], "little")
            for i in range(adet):
                b = 4 + i * satir_boyu
                port = _s.ntohs(int.from_bytes(ham[b + port_ofset:b + port_ofset + 4], "little") & 0xFFFF)
                pid = int.from_bytes(ham[b + pid_ofset:b + pid_ofset + 4], "little")
                sonuc.setdefault(port, pid)
        return sonuc

    def _servis_pid(ad: str) -> int | None:
        """Windows servisinin süreç kimliği (hizmet yöneticisinden; yönetici izni gerekmez)."""
        adv = ctypes.WinDLL("advapi32", use_last_error=True)
        adv.OpenSCManagerW.restype = adv.OpenServiceW.restype = wintypes.HANDLE
        adv.OpenSCManagerW.argtypes = [wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD]
        adv.OpenServiceW.argtypes = [wintypes.HANDLE, wintypes.LPCWSTR, wintypes.DWORD]
        adv.QueryServiceStatusEx.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD,
                                             ctypes.POINTER(wintypes.DWORD)]
        adv.CloseServiceHandle.argtypes = [wintypes.HANDLE]
        yonetici = adv.OpenSCManagerW(None, None, 0x0001)  # SC_MANAGER_CONNECT
        if not yonetici:
            return None
        try:
            servis = adv.OpenServiceW(yonetici, ad, 0x0004)  # SERVICE_QUERY_STATUS
            if not servis:
                return None
            try:
                durum, gerek = (wintypes.DWORD * 9)(), wintypes.DWORD(0)  # SERVICE_STATUS_PROCESS
                if not adv.QueryServiceStatusEx(servis, 0, durum, ctypes.sizeof(durum), ctypes.byref(gerek)):
                    return None
                return int(durum[7]) or None  # dwProcessId
            finally:
                adv.CloseServiceHandle(servis)
        finally:
            adv.CloseServiceHandle(yonetici)

    def _baglanti_pid(istemci_port: int, sunucu_port: int) -> int | None:
        """127.0.0.1:istemci_port → 127.0.0.1:sunucu_port bağlantısının istemci ucundaki süreç."""
        import socket as _s
        boyut = wintypes.DWORD(0)
        _iphlp.GetExtendedTcpTable(None, ctypes.byref(boyut), False, 2, 4, 0)  # TCP_TABLE_OWNER_PID_CONNECTIONS
        if not boyut.value:
            return None
        tampon = ctypes.create_string_buffer(boyut.value + 8192)
        boyut = wintypes.DWORD(len(tampon))
        if _iphlp.GetExtendedTcpTable(tampon, ctypes.byref(boyut), False, 2, 4, 0) != 0:
            return None
        ham = tampon.raw
        for i in range(int.from_bytes(ham[0:4], "little")):
            satir = ham[4 + i * 24:28 + i * 24]  # durum, yerel ip, yerel port, uzak ip, uzak port, pid
            yerel, uzak = (_s.ntohs(int.from_bytes(satir[b:b + 2], "little")) for b in (8, 16))
            if (yerel, uzak) == (istemci_port, sunucu_port) and satir[4] == satir[12] == 127:
                return int.from_bytes(satir[20:24], "little") or None
        return None

    def _tailscaled_baglantisi(istemci_port: int, sunucu_port: int) -> bool:
        pid, servis = _baglanti_pid(istemci_port, sunucu_port), _servis_pid("Tailscale")
        if pid is None or servis is None:
            return False
        s = _tablo().get(pid)  # tailscaled vekilliği servisin kendisinde ya da onun alt sürecinde yapar
        return s is not None and s.ad.lower() == "tailscaled.exe" and servis in (s.pid, s.ppid)

    def _baglanti_sahibi(aile: int, istemci_port: int, sunucu_port: int) -> int | None:
        """İki ucu da loopback olan bağlantının istemci ucundaki pid (sahipsizse 0); satır yoksa -1, tablo
        okunamazsa None."""
        boyut = wintypes.DWORD(0)
        _iphlp.GetExtendedTcpTable(None, ctypes.byref(boyut), False, aile, 4, 0)  # TCP_TABLE_OWNER_PID_CONNECTIONS
        if not boyut.value:
            return None
        tampon = ctypes.create_string_buffer(boyut.value + 8192)
        boyut = wintypes.DWORD(len(tampon))
        if _iphlp.GetExtendedTcpTable(tampon, ctypes.byref(boyut), False, aile, 4, 0) != 0:
            return None
        ham = tampon.raw
        satir, ip_boyu, y_ip, y_port, u_ip, u_port, p = (24, 4, 4, 8, 12, 16, 20) if aile == 2 else (56, 16, 0, 20, 24, 44, 52)
        yerel, uzak = istemci_port.to_bytes(2, "big"), sunucu_port.to_bytes(2, "big")
        for b in range(4, 4 + int.from_bytes(ham[0:4], "little") * satir, satir):
            if (ham[b + y_port:b + y_port + 2] == yerel and ham[b + u_port:b + u_port + 2] == uzak
                    and all(_loopback_ham(ham[b + x:b + x + ip_boyu]) for x in (y_ip, u_ip))):
                return int.from_bytes(ham[b + p:b + p + 4], "little")
        return -1

    def _loopback_ham(ip: bytes) -> bool:
        if len(ip) == 4:
            return ip[0] == 127
        return ip == bytes(15) + b"\1" or (ip[:12] == bytes(10) + b"\xff\xff" and ip[12] == 127)

    def _surec_adi(pid: int) -> str:
        """Yalnızca ad; her panel isteğinde kullanılır. Kendi süreçlerimiz doğrudan açılır, açılamayan (servis) süreç
        listesinden bulunur (yavaş yol)."""
        if (h := _ac(pid)):
            try:
                tampon, boy = ctypes.create_unicode_buffer(1024), wintypes.DWORD(1024)
                if _k32.QueryFullProcessImageNameW(h, 0, tampon, ctypes.byref(boy)):
                    return tampon.value.rsplit("\\", 1)[-1]
            finally:
                _k32.CloseHandle(h)
        anlik = _k32.CreateToolhelp32Snapshot(_TH32CS_SNAPPROCESS, 0)
        if not anlik or anlik == _INVALID_HANDLE:
            return ""
        try:
            g = _PROCESSENTRY32W()
            g.dwSize = ctypes.sizeof(_PROCESSENTRY32W)
            ok = _k32.Process32FirstW(anlik, ctypes.byref(g))
            while ok:
                if int(g.th32ProcessID) == pid:
                    return g.szExeFile
                ok = _k32.Process32NextW(anlik, ctypes.byref(g))
        finally:
            _k32.CloseHandle(anlik)
        return ""

    def _baglanan(istemci_port: int, sunucu_port: int) -> str | None:
        okundu = False
        for aile in (2, 23):
            pid = _baglanti_sahibi(aile, istemci_port, sunucu_port)
            if pid is not None and pid >= 0:
                return _surec_adi(pid) if pid else ""
            okundu = okundu or pid is not None
        return "" if okundu else None

    def _olusturma(pid: int) -> int | None:
        h = _ac(pid)
        if not h:
            return None
        try:
            kod = wintypes.DWORD(0)
            if _k32.GetExitCodeProcess(h, ctypes.byref(kod)) and kod.value != 259:  # STILL_ACTIVE
                return None
            return _olusturma_h(h)
        finally:
            _k32.CloseHandle(h)

    def _sonlandir(pid: int) -> bool:
        h = _ac(pid, _PROCESS_TERMINATE | _PROCESS_QUERY_LIMITED_INFORMATION | _SYNCHRONIZE)
        if not h:
            return False
        try:
            return bool(_k32.TerminateProcess(h, 1))
        finally:
            _k32.CloseHandle(h)

# ====================================================================== Linux / Pi
else:
    def _stat(pid: int) -> tuple[int, int, str] | None:
        try:
            ham = Path(f"/proc/{pid}/stat").read_text()
        except OSError:
            return None
        sag = ham.rindex(")")
        ad = ham[ham.index("(") + 1:sag]
        alanlar = ham[sag + 2:].split()
        return int(alanlar[1]), int(alanlar[19]), ad  # ppid, starttime

    def _tablo() -> dict[int, Surec]:
        sonuc: dict[int, Surec] = {}
        for g in os.listdir("/proc"):
            if not g.isdigit():
                continue
            pid = int(g)
            st = _stat(pid)
            if st is None:
                continue
            try:
                komut = Path(f"/proc/{pid}/cmdline").read_bytes().replace(b"\0", b" ").decode("utf-8", "replace").strip()
            except OSError:
                komut = ""
            sonuc[pid] = Surec(pid, st[0], st[2], komut, st[1])
        return sonuc

    def _dinleyenler() -> dict[int, int]:
        inode_port: dict[str, int] = {}
        for dosya in ("/proc/net/tcp", "/proc/net/tcp6"):
            with contextlib.suppress(OSError):
                for satir in Path(dosya).read_text().splitlines()[1:]:
                    a = satir.split()
                    if len(a) > 9 and a[3] == "0A":
                        inode_port[a[9]] = int(a[1].rsplit(":", 1)[1], 16)
        sonuc: dict[int, int] = {}
        if not inode_port:
            return sonuc
        for g in os.listdir("/proc"):
            if not g.isdigit():
                continue
            with contextlib.suppress(OSError):
                for fd in os.listdir(f"/proc/{g}/fd"):
                    with contextlib.suppress(OSError):
                        hedef = os.readlink(f"/proc/{g}/fd/{fd}")
                        if hedef.startswith("socket:[") and (p := inode_port.get(hedef[8:-1])) is not None:
                            sonuc.setdefault(p, int(g))
        return sonuc

    def _tailscaled_baglantisi(istemci_port: int, sunucu_port: int) -> bool:
        """tailscaled root çalışır: istemci ucundaki soketin sahibi root olmalı."""
        with contextlib.suppress(OSError):
            for satir in Path("/proc/net/tcp").read_text().splitlines()[1:]:
                a = satir.split()
                if (len(a) > 7 and a[3] == "01" and a[1].startswith("0100007F:") and a[2].startswith("0100007F:")
                        and int(a[1].rsplit(":", 1)[1], 16) == istemci_port
                        and int(a[2].rsplit(":", 1)[1], 16) == sunucu_port):
                    return a[7] == "0"
        return False

    def _baglanan(istemci_port: int, sunucu_port: int) -> str | None:
        okundu = False
        for dosya in ("/proc/net/tcp", "/proc/net/tcp6"):
            try:
                satirlar = Path(dosya).read_text().splitlines()[1:]
            except OSError:
                continue
            okundu = True
            for a in map(str.split, satirlar):
                if len(a) < 10 or [int(x.rsplit(":", 1)[1], 16) for x in a[1:3]] != [istemci_port, sunucu_port]:
                    continue
                if not all(x.split(":")[0].endswith(("7F", "01000000")) for x in a[1:3]):  # 127.*, ::ffff:127.*, ::1
                    continue
                return "" if a[9] == "0" else _soket_sahibi(a[9], int(a[7]))
        return "" if okundu else None

    def _soket_sahibi(inode: str, uid: int) -> str | None:
        """Soketi açan sürecin adı. Başka kullanıcının süreçlerinin soketleri okunamaz: o kullanıcının çalışan bir
        aktarıcısı varsa (tailscaled root'tur) soket onun sayılır."""
        aktarici = None
        for g in os.listdir("/proc"):
            if not g.isdigit():
                continue
            with contextlib.suppress(OSError):
                ad = Path(f"/proc/{g}/comm").read_text().strip()
                if os.stat(f"/proc/{g}").st_uid == uid and _aktarici_adi(ad):
                    aktarici = ad
                for fd in os.listdir(f"/proc/{g}/fd"):
                    with contextlib.suppress(OSError):
                        if os.readlink(f"/proc/{g}/fd/{fd}") == f"socket:[{inode}]":
                            return ad
        return aktarici if uid != os.getuid() else None

    def _olusturma(pid: int) -> int | None:
        st = _stat(pid)
        return st[1] if st else None

    def _sonlandir(pid: int) -> bool:
        try:
            os.kill(pid, signal.SIGKILL)
            return True
        except OSError:
            return False


# ====================================================================== ortak
def tablo() -> dict[int, Surec]:
    return _tablo()


def dinleyenler() -> dict[int, int]:
    return _dinleyenler()


def tailscaled_baglantisi(istemci_port: int, sunucu_port: int) -> bool:
    """Bu loopback bağlantısını kuran tailscaled mi (Tailscale Serve)? Belirlenemezse False."""
    return _tailscaled_baglantisi(int(istemci_port), int(sunucu_port))


def aktarilan_baglanti(istemci_port: int, sunucu_port: int) -> str | None:
    """Bu loopback bağlantısını dışarıdan taşıyan bir program mı kurdu? Öyleyse adı; değilse ya da belirlenemezse None.
    Bağlantı tabloda yoksa ya da sahipsizse istemci cevabı beklemeden kapatmıştır; kim olduğu bilinemeyeceği için o da
    aktarılmış sayılır (yoksa kör bir istek denetimi atlatırdı)."""
    ad = _baglanan(int(istemci_port), int(sunucu_port))
    if ad is None:
        return None
    return (ad or "?") if not ad or _aktarici_adi(ad) else None


def dinleyen_pid(port: int) -> int | None:
    return _dinleyenler().get(int(port))


def olusturma(pid: int) -> int | None:
    """Süreç yaşıyorsa oluşturma zamanı, yoksa None."""
    return _olusturma(int(pid))


def canli_mi(pid: int, olusturma_zamani: int | None = None) -> bool:
    o = _olusturma(int(pid))
    return o is not None and (olusturma_zamani is None or o == olusturma_zamani)


def ata_zinciri(pid: int, t: dict[int, Surec]) -> list[Surec]:
    """pid'in kendisi + ebeveynleri (oluşturma zamanı tutarlı oldukça)."""
    zincir: list[Surec] = []
    s = t.get(pid)
    gorulen: set[int] = set()
    while s and s.pid not in gorulen:
        zincir.append(s)
        gorulen.add(s.pid)
        e = t.get(s.ppid)
        if e is None or e.pid == s.pid or (e.olusturma and s.olusturma and e.olusturma > s.olusturma):
            break
        s = e
    return zincir


def agac(kok: int, t: dict[int, Surec]) -> list[Surec]:
    """Kök + tüm torunları (yukarıdan aşağı). Çocuk ebeveynden önce oluşmuşsa (pid yeniden kullanımı) alınmaz."""
    cocuklar: dict[int, list[Surec]] = {}
    for s in t.values():
        if s.pid != s.ppid:
            cocuklar.setdefault(s.ppid, []).append(s)
    if kok not in t:
        return []
    sonuc, sira, gorulen = [], [t[kok]], {kok}
    while sira:
        s = sira.pop(0)
        sonuc.append(s)
        for c in cocuklar.get(s.pid, []):
            if c.pid in gorulen or (c.olusturma and s.olusturma and c.olusturma < s.olusturma):
                continue
            gorulen.add(c.pid)
            sira.append(c)
    return sonuc


def agaci_durdur(kok: Surec, t: dict[int, Surec] | None = None, haric: set[int] | None = None) -> list[int]:
    """Kökü ve torunlarını durdurur (önce kök: yenisini doğurmasın). Her süreç durdurulmadan hemen önce kimliği
    (pid + oluşturma zamanı) yeniden doğrulanır. `haric`: dokunulmayacak pid'ler (çağıranın kendisi ve ataları)."""
    t = t if t is not None else tablo()
    haric = set(haric or ()) | {os.getpid()}
    hedefler = [s for s in agac(kok.pid, t) if s.pid not in haric]
    if not WINDOWS:  # Linux/Pi: önce nazikçe (SIGTERM), 3 sn sonra kalanlar SIGKILL
        for s in hedefler:
            if canli_mi(s.pid, s.olusturma or None):
                with contextlib.suppress(OSError):
                    os.kill(s.pid, signal.SIGTERM)
        son = time.monotonic() + 3
        while time.monotonic() < son and any(canli_mi(s.pid, s.olusturma or None) for s in hedefler):
            time.sleep(0.1)
    durdurulan: list[int] = []
    for s in hedefler:
        if not canli_mi(s.pid, s.olusturma or None):
            if not WINDOWS:
                durdurulan.append(s.pid)
            continue
        if _sonlandir(s.pid):
            durdurulan.append(s.pid)
    return durdurulan


def acilis_zamani() -> float:
    """Bilgisayarın açıldığı an (epoch saniye; bulunamazsa 0)."""
    with contextlib.suppress(Exception):
        if WINDOWS:
            import ctypes
            k = ctypes.windll.kernel32
            k.GetTickCount64.restype = ctypes.c_ulonglong
            return time.time() - k.GetTickCount64() / 1000.0
        for satir in Path("/proc/stat").read_text().splitlines():
            if satir.startswith("btime "):
                return float(satir.split()[1])
    return 0.0


def kendi_atalarim() -> set[int]:
    return {s.pid for s in ata_zinciri(os.getpid(), tablo())}


def port_bosalsin(port: int, sure: float = 10.0) -> bool:
    son = time.monotonic() + sure
    while time.monotonic() < son:
        if dinleyen_pid(port) is None:
            return True
        time.sleep(0.2)
    return dinleyen_pid(port) is None


def ayrik_baslat(arguman: list[str], cikti, ortam: dict[str, str] | None = None,
                 cwd: str | Path | None = None) -> subprocess.Popen:
    """Penceresiz, başlatandan bağımsız süreç: başlatan (yönetim paneli ya da bir kasanın içindeki komut) kapansa da
    çalışır. Windows: CREATE_NO_WINDOW (görünmez konsol; torunlar da pencere açmaz) + yeni süreç grubu + iş nesnesinden
    ayrılma (izin yoksa ayrılmadan). Linux: yeni oturum."""
    kw: dict = {"stdin": subprocess.DEVNULL, "stdout": cikti, "stderr": subprocess.STDOUT, "close_fds": True,
                "env": ortam, "cwd": str(cwd) if cwd else None}
    if WINDOWS:
        temel = platform.CREATE_NO_WINDOW | platform.CREATE_NEW_PROCESS_GROUP
        try:
            return subprocess.Popen(arguman, creationflags=temel | platform.CREATE_BREAKAWAY_FROM_JOB, **kw)
        except OSError as e:
            if getattr(e, "winerror", None) != 5:  # erişim reddi: iş nesnesi ayrılmaya izin vermiyor
                raise
            return subprocess.Popen(arguman, creationflags=temel, **kw)
    return subprocess.Popen(arguman, start_new_session=True, **kw)


def bekle_ve_topla(p: subprocess.Popen) -> int | None:
    with contextlib.suppress(Exception):
        return p.poll()
    return None
