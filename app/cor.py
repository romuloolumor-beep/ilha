# -*- coding: utf-8 -*-
"""Cor da aba Cortar: ajustes + LUT do usuário viram um cubo 3D só. A prévia (WebGL), as Legendas (ffmpeg) e o
vídeo final usam o mesmo cubo, então o que aparece é o que sai.
Entrada: o código do vídeo como foi gravado (Rec.709 ou HLG do iPhone). Saída "video": Rec.709; "foto": sRGB, como a
tela do Mac mostra um vídeo Rec.709 (gama 1,961)."""
import hashlib
import json
import os
import re
import threading

N = 33
LIM = {"exp": 2, "con": 100, "rea": 100, "som": 100, "bra": 100, "pre": 100, "temp": 100, "tint": 100, "sat": 100}
PESO = (.2126, .7152, .0722)
TRAVA = threading.Lock()
_LUT = {}


def limpa(c):
    """Só os ajustes conhecidos, dentro dos limites."""
    c = c or {}
    d = {k: max(-m, min(m, float(c.get(k) or 0))) for k, m in LIM.items()}
    d["lut"] = c.get("lut") or None
    d["forca"] = max(0, min(100, float(100 if c.get("forca") is None else c["forca"])))
    return d


def neutra(c):
    c = limpa(c)
    return not any(c[k] for k in LIM) and not (c["lut"] and c["forca"])


def le_cube(p):
    """Lê um .cube (3D ou 1D). ValueError se não for um."""
    import numpy as np
    n3 = n1 = 0
    lo, hi, v = [0.] * 3, [1.] * 3, []
    with open(p, encoding="utf-8-sig", errors="replace") as f:
        for ln in f:
            t = ln.split("#")[0].split()
            if not t:
                continue
            k = t[0].upper()
            if k == "LUT_3D_SIZE":
                n3 = int(t[1])
            elif k == "LUT_1D_SIZE":
                n1 = int(t[1])
            elif k == "DOMAIN_MIN":
                lo = [float(x) for x in t[1:4]]
            elif k == "DOMAIN_MAX":
                hi = [float(x) for x in t[1:4]]
            elif k in ("LUT_3D_INPUT_RANGE", "LUT_1D_INPUT_RANGE"):
                lo, hi = [float(t[1])] * 3, [float(t[2])] * 3
            elif k[0] in "0123456789.-+" and len(t) >= 3:
                v.append([float(x) for x in t[:3]])
    a = np.array(v, "f8")
    if not (2 <= n3 <= 129 and len(a) == n3 ** 3) and not (n1 >= 2 and not n3 and len(a) == n1):
        raise ValueError("cube")
    if not np.isfinite(a).all() or min(h - l for l, h in zip(lo, hi)) <= 0:
        raise ValueError("cube")
    return (a.reshape(n3, n3, n3, 3) if n3 else a), np.array(lo), np.array(hi)


def passa_lut(x, lut):
    import numpy as np
    a, lo, hi = lut
    n = a.shape[0]
    q = np.clip((x - lo) / (hi - lo), 0, 1) * (n - 1)
    if a.ndim == 2:
        return np.stack([np.interp(q[:, c], np.arange(n), a[:, c]) for c in range(3)], -1)
    i = np.minimum(q.astype(int), n - 2)
    f = q - i
    o = 0
    for k in range(8):
        d = [(k >> c) & 1 for c in range(3)]
        w = np.prod([f[:, c] if d[c] else 1 - f[:, c] for c in range(3)], 0)
        o = o + w[:, None] * a[i[:, 2] + d[2], i[:, 1] + d[1], i[:, 0] + d[0]]     # o vermelho corre primeiro no arquivo
    return o


def hlg_luz(v, ganho):
    """HLG do iPhone para luz Rec.709, ajustado pelo que o QuickTime mostra numa tela comum."""
    import numpy as np
    a, b, c = .17883277, .28466892, .55991073
    e = np.where(v <= .5, v * v / 3, (np.exp((v - c) / a) + b) / 12)
    y = (e @ np.array([.2627, .678, .0593]))[:, None]
    d = e * np.maximum(y, 1e-6) ** (.995 - 1) * 1.8707
    d = d @ np.array([[1.6605, -.5876, -.0728], [-.1246, 1.1329, -.0083], [-.0182, -.1006, 1.1187]]).T * ganho
    k = .4648

    def ombro(x):
        return np.where(x <= k, x, k + (1 - k) * (1 - np.exp(-np.maximum(x - k, 0) / (1 - k))))
    m = d.max(1, keepdims=True)
    r = np.where(m > 1e-6, ombro(m) / np.maximum(m, 1e-6), 1)
    return np.clip(.5643 * d * r + (1 - .5643) * ombro(d), 0, 1) ** 1.0049


def apple_log(x):
    """Cor comum (Rec.709) no código Apple Log, para os LUTs feitos para vídeo em Log."""
    import numpy as np
    y = x ** 1.961
    y = (y / (1 - .85 * y)) @ np.array([[.6274, .3293, .0433], [.0691, .9195, .0114], [.0164, .0880, .8956]]).T      # abre os claros
    r0, rt, c, b, g, d = -.05641088, .01, 47.28711236, .00964052, .08550479, .69336945
    return np.where(y >= rt, g * np.log2(np.maximum(y + b, 1e-9)) + d, np.where(y >= r0, c * (y - r0) ** 2, 0))


def calcula(c, modo, saida):
    import numpy as np
    c = limpa(c)
    g = np.linspace(0, 1, N)
    b, v, r = np.meshgrid(g, g, g, indexing="ij")
    x = np.stack([r, v, b], -1).reshape(-1, 3)
    p = np.array(PESO)
    t, m = c["temp"] / 100, c["tint"] / 100
    wb = 2 ** np.array([.42 * t + .1 * m, -.22 * m, -.55 * t + .1 * m])
    ganho = 2 ** c["exp"] * wb / (wb @ p)
    if modo == "hlg":
        x = hlg_luz(x, ganho) ** (1 / 1.961)
    elif c["exp"] or t or m:
        y, mx, k = x ** 1.961 * ganho, float(ganho.max()), .6
        if mx > 1:                                                     # claros dobram aos poucos, sem estourar de vez
            s, u = (mx - k) / (1 - k) - 1, np.clip((y - k) / (mx - k), 0, 1)
            y = np.where(y > k, k + (1 - k) * u * (1 + s) / (1 + s * u), y)
        x = np.clip(y, 0, 1) ** (1 / 1.961)
    if c["rea"] or c["som"]:
        y = (x @ p)[:, None]
        u = np.clip((y - .4) / .6, 0, 1)
        w = u * u * (3 - 2 * u)
        h, s = c["rea"] / 100, c["som"] / 100
        n = y + h * w * ((1 - y) * .9 if h > 0 else .19) + s * y * (1 - y) ** 3 * (1.5 if s > 0 else .85)
        x = np.clip(x * n / np.maximum(y, 1e-4), 0, 1)
    if c["bra"]:
        y = (x @ p)[:, None]
        x = np.clip(x * (1 + c["bra"] / 100 * (.3 if c["bra"] > 0 else .2) * y ** 3), 0, 1)
    if c["pre"]:
        x = np.clip(x + c["pre"] / 100 * (.14 if c["pre"] > 0 else .1) * (1 - (x @ p)[:, None]) ** 4, 0, 1)
    if c["con"]:
        e, m0 = 2 ** (c["con"] / 100 * .75), .42
        x = np.where(x < m0, m0 * (x / m0) ** e, 1 - (1 - m0) * (np.maximum(1 - x, 0) / (1 - m0)) ** e)
    if c["sat"]:
        y = (x @ p)[:, None]
        x = np.clip(y + (x - y) * (1 + c["sat"] / 100), 0, 1)
    if c["lut"] and c["forca"]:
        k = (c["lut"], os.path.getmtime(c["lut"]))
        if k not in _LUT:
            lut = le_cube(c["lut"])
            _LUT.clear()
            _LUT[k] = lut
        e = apple_log(x) if modo != "log" and re.search(r"apple[ _-]*log", os.path.basename(c["lut"]), re.I) else x
        x = x + (passa_lut(e, _LUT[k]) - x) * c["forca"] / 100
    x = np.clip(x, 0, 1)
    if saida == "foto":
        x = x ** 1.961
        x = np.where(x <= .0031308, 12.92 * x, 1.055 * np.maximum(x, 1e-9) ** (1 / 2.4) - .055)
    return x


def bytes_(c, modo):
    """Cubo da tela, 8 bits por cor, vermelho correndo primeiro."""
    return (calcula(c, modo, "foto") * 255 + .5).astype("u1").tobytes()


def arquivo(c, modo, saida, pasta):
    """Grava o cubo em `pasta` (uma vez por ajuste) e devolve o nome do arquivo."""
    c = limpa(c)
    m = os.path.getmtime(c["lut"]) if c["lut"] and c["forca"] else 0
    n = "cor-%s.cube" % hashlib.sha1(json.dumps([c, m, modo, saida, 1], sort_keys=True).encode()).hexdigest()[:14]
    d = os.path.join(pasta, n)
    with TRAVA:
        if os.path.exists(d):
            os.utime(d)
            return n
        x = calcula(c, modo, saida)
        with open(d + ".tmp", "w") as f:
            f.write("LUT_3D_SIZE %d\n" % N)
            f.writelines("%.6f %.6f %.6f\n" % tuple(q) for q in x)
        os.replace(d + ".tmp", d)
    return n


# ------------------------------------------------------------ ffmpeg
def entrada(v):
    """Matriz e faixa em que o vídeo foi gravado."""
    q = v.get("color") or {}
    m = {"bt2020nc": "bt2020", "bt2020c": "bt2020", "bt709": "bt709", "smpte170m": "bt601", "bt470bg": "bt601"}.get(
        q.get("color_space"), "bt709" if min(v.get("width") or 720, v.get("height") or 720) >= 720 else "bt601")
    cheia = q.get("color_range") == "pc" or (v.get("pixFmt") or "").startswith("yuvj")
    return "in_color_matrix=%s:in_range=%s" % (m, "pc" if cheia else "tv")


def eh_hlg(v):
    return (v.get("color") or {}).get("color_transfer") == "arib-std-b67"


def modo(v):
    """Como as cores foram gravadas: "hlg" (HDR do iPhone), "log" (Apple Log) ou "" (comum)."""
    q = v.get("color") or {}
    return "hlg" if eh_hlg(v) else "log" if q.get("color_primaries") == "bt2020" and not q.get("color_transfer") else ""


def saida709(dez):
    return ("scale=out_color_matrix=bt709:out_range=tv,format=%s,setparams=range=tv:color_primaries=bt709:color_trc=bt709:colorspace=bt709"
            % ("yuv420p10le" if dez else "yuv420p"))


TELA = ("scale=out_color_matrix=bt601:out_range=pc,format=yuvj420p,setparams=range=pc:color_primaries=bt709:color_trc=iec61966-2-1:"
        "colorspace=bt470bg")
