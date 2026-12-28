"""`Tavren Paneli.exe` giriş noktası (PyInstaller). Davranış: tavren/kapi/tepsi.py."""

import ctypes
import sys

# PyInstaller'ın DLL klasörü alt süreçlere (kasaların Python'u, Edge) miras kalmasın.
ctypes.windll.kernel32.SetDllDirectoryW(None)

from tavren.kapi.tepsi import main  # noqa: E402

sys.exit(main())
