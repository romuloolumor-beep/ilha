# -*- coding: utf-8 -*-
"""Ilha — tratamento de voz: tira ruído, grave, agudo e presets de equalização (ffmpeg)."""
import os
import re
import subprocess

import numpy as np

AQUI = os.path.dirname(os.path.abspath(__file__))
# força do redutor: (quanto da voz limpa entra, redução espectral extra em dB)
RUIDO = {0: None, 1: (0.65, 0), 2: (0.88, 0), 3: (1.0, 10)}


def eq(f, g, w=1.0):
    return "equalizer=f=%d:t=o:w=%.2f:g=%.1f" % (f, w, g)


COMP = "acompressor=threshold=-22dB:ratio=%.1f:attack=12:release=160:knee=6"
PRESETS = {
    "natural": ["highpass=f=75", eq(300, -1.5), eq(4500, 1.5, 1.4), COMP % 2],
    "encorpada": ["highpass=f=60", eq(130, 4, 1.2), eq(380, -2.5), eq(3800, 1.5, 1.2), COMP % 2.5],
    "clara": ["highpass=f=95", eq(280, -3.5), eq(3500, 3.5, 1.4), "treble=g=2.5:f=9000", "deesser=i=0.35", COMP % 2.5],
    "locucao": ["highpass=f=65", eq(110, 3.5), eq(330, -3), eq(3200, 2.5, 1.2), "treble=g=2:f=10000", "deesser=i=0.4", COMP % 4],
    "lapela": ["highpass=f=90", eq(230, -4, 1.2), eq(700, -2), eq(5000, 5, 1.5), "treble=g=4:f=8500", "deesser=i=0.25", COMP % 2.5],
    "camera": ["highpass=f=130", eq(450, -4, 1.2), eq(1100, -1.5), eq(3000, 3, 1.3), COMP % 2],
    "telefone": ["highpass=f=420:p=2", "highpass=f=420:p=2", "lowpass=f=3100:p=2", "lowpass=f=3100:p=2", eq(1600, 5), COMP % 5],
}


def _run(ff, args):
    r = subprocess.run([ff, "-hide_banner", "-nostdin", "-y"] + args, capture_output=True, cwd=AQUI)
    return r.returncode, r.stderr.decode("utf-8", "replace")


_ATRASO = {}


def atraso(ff, filtro):
    """Atraso (s) que um redutor de ruído põe no som nesta versão do ffmpeg; medido uma vez e descontado."""
    if filtro not in _ATRASO:
        x = (np.random.default_rng(0).normal(size=96000) * 0.1).astype("<f4")
        r = subprocess.run([ff, "-v", "error", "-f", "f32le", "-ar", "48000", "-ac", "1", "-i", "-", "-af", filtro,
                            "-f", "f32le", "-"], input=x.tobytes(), capture_output=True, cwd=AQUI)
        y = np.frombuffer(r.stdout[:len(r.stdout) // 4 * 4], "<f4")
        k = 0
        if len(y) > 48000:
            n = 1 << 18
            k = int(np.argmax(np.abs(np.fft.irfft(np.fft.rfft(y, n) * np.conj(np.fft.rfft(x, n)), n))[:4800]))
        _ATRASO[filtro] = k / 48000.0
    return _ATRASO[filtro]


def streams(ff, path):
    return len(re.findall(r"Stream #0:\d+.*?: Audio:", _run(ff, ["-i", path])[1]))


def chain(q):
    f = ["aresample=48000"]
    ch = int(q.get("canal") or 0)
    if ch and q["_streams"] == 1:
        f.append("pan=mono|c0=c%d" % (ch - 1))
    rd = RUIDO[int(q.get("ruido") or 0)]
    if rd:
        # corta o ronco antes para a rede ouvir melhor a voz
        f += ["highpass=f=60", "arnndn=m=bd.rnnn:mix=%.2f" % rd[0]]
        if rd[1]:
            f.append("afftdn=nr=%d:nf=-45:tn=1" % rd[1])
    f += PRESETS[q.get("preset") or "natural"]
    g, a = float(q.get("grave") or 0), float(q.get("agudo") or 0)
    if g:
        f.append("bass=g=%.1f:f=150:w=0.6" % g)
    if a:
        f.append("treble=g=%.1f:f=5000:w=0.6" % a)
    return f


def process(ff, q, src, out, start, dur, erro):
    """Grava em `out` o trecho tratado, com a mesma duração e o mesmo tempo do original."""
    src, out = os.path.abspath(src), os.path.abspath(out)
    n = streams(ff, src)
    if not n:
        raise erro("Esse clipe não tem áudio.")
    q = dict(q, _streams=n)
    ch = int(q.get("canal") or 0)
    smap = "0:a:%d" % (min(ch, n) - 1 if ch and n > 1 else 0)
    pre = min(1.5, start)                       # aquece os filtros antes do trecho
    rd = None if q.get("original") else RUIDO[int(q.get("ruido") or 0)]
    late = 0.0
    if rd:
        late = atraso(ff, "arnndn=m=bd.rnnn:mix=0.5") + (atraso(ff, "afftdn=nr=%d:nf=-45:tn=1" % rd[1]) if rd[1] else 0)
    inp = ["-ss", "%.6f" % (start - pre), "-t", "%.6f" % (dur + pre + 0.2), "-i", src, "-vn", "-map", smap]
    fl = chain(q) if not q.get("original") else ["aresample=48000"]
    trim = ["atrim=start=%.6f:duration=%.6f" % (pre + late, dur), "asetpts=PTS-STARTPTS"]
    if q.get("original"):
        fin = []
    else:
        c, e = _run(ff, inp + ["-af", ",".join(fl + trim + ["ebur128=framelog=quiet"]), "-f", "null", "-"])
        if c:
            c, e = _run(ff, inp + ["-af", ",".join(fl + trim + ["ebur128"]), "-f", "null", "-"])
        m = re.findall(r"I:\s+(-?[\d.]+) LUFS", e)
        if c or not m:
            raise erro("Não consegui tratar esse áudio.")
        lufs = float(m[-1])
        gain = max(-20.0, min(26.0, -16.0 - lufs)) if lufs > -65 else 0.0
        fin = ["volume=%.2fdB" % gain, "alimiter=limit=0.84:attack=3:release=60:level=disabled:latency=1"]
    fim = ["apad=whole_dur=%.6f" % dur, "atrim=end=%.6f" % dur]
    c, e = _run(ff, inp + ["-af", ",".join(fl + trim + fin + fim), "-ar", "48000", "-c:a", "pcm_s24le", "-f", "wav", out])
    if c:
        raise erro("Não consegui gravar o áudio tratado. " + e.strip().splitlines()[-1][:120])
