"""Ham PCM -> Ogg/Opus. Telegram sesli mesajı yalnızca Ogg/Opus kabul eder; tarayıcılar da oynatır
ve wav'ın onda biri boyutundadır. Kodlayıcı PyAV (faster-whisper ile birlikte gelir)."""

from __future__ import annotations

import io


def ogg_opus(pcm: bytes, ornek_hizi: int, bit_hizi: int = 32000) -> bytes:
    """16 bit mono PCM -> Ogg/Opus baytları."""
    import av
    import numpy as np

    cikti = io.BytesIO()
    with av.open(cikti, "w", format="ogg") as kap:
        akis = kap.add_stream("libopus", rate=48000, layout="mono")
        akis.bit_rate = bit_hizi
        cerceve = av.AudioFrame.from_ndarray(np.frombuffer(pcm, dtype=np.int16).reshape(1, -1),
                                             format="s16", layout="mono")
        cerceve.sample_rate = ornek_hizi
        cevirici = av.AudioResampler(format="s16", layout="mono", rate=48000)
        for c in [*cevirici.resample(cerceve), *cevirici.resample(None)]:
            for paket in akis.encode(c):
                kap.mux(paket)
        for paket in akis.encode(None):
            kap.mux(paket)
    return cikti.getvalue()
