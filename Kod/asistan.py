"""Eski paket adı `asistan` → `tavren` takma adı.

Kasalardaki modlar (`Sistem/Modlar/*/araclar.py`) kullanıcı verisidir ve `from asistan.araclar.kayit import ...`
yazar; paket yeniden adlandırıldığında onlara dokunulmaz, eski ad aynı modül nesnelerini verir (kopya yüklenmez).
`python -m asistan ...` (eski kısayol ve betikler) de çalışmaya devam eder. Yeni kod `tavren` kullanır.
"""

import importlib
import importlib.abc
import importlib.util
import sys

import tavren


class _TakmaAd(importlib.abc.MetaPathFinder, importlib.abc.Loader):
    def find_spec(self, ad, yol=None, hedef=None):
        if not ad.startswith("asistan."):
            return None
        gercek = importlib.util.find_spec("tavren" + ad[len("asistan"):])
        if gercek is None:
            return None
        return importlib.util.spec_from_loader(ad, self, is_package=gercek.submodule_search_locations is not None)

    def create_module(self, spec):
        modul = importlib.import_module("tavren" + spec.name[len("asistan"):])
        spec.loader_state = modul.__spec__
        return modul

    def exec_module(self, modul):
        # Gerçek modül create_module'de yüklendi; içe aktarma düzeneğinin ezdiği kimliği geri ver.
        modul.__spec__ = modul.__spec__.loader_state


if __name__ == "__main__":
    from tavren.istemciler.cli import main

    raise SystemExit(main())

sys.meta_path.insert(0, _TakmaAd())
sys.modules["asistan"] = tavren
