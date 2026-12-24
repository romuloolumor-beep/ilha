# -*- coding: utf-8 -*-
"""Monta o vídeo cortado a partir do original, com ou sem legenda, sempre numa gravação só.
Usado pela aba Cortar e, no exportar, pela aba Legendas (que roda em outro processo)."""
import os

import cor as K

FF = ["-hide_banner", "-loglevel", "error", "-nostdin", "-y", "-progress", "pipe:1", "-nostats"]
ZOOM = 1.08


def imagem(r):
    """Quadros de imagem de cada trecho: a imagem pode trocar um pouco antes do som."""
    tr, pt = r["tr"], r["pontes"]
    return [(a - (pt[k - 1] if k else 0), b - pt[k]) for k, (a, b) in enumerate(tr)]


def soma(tr):
    return "+".join("between(n,%d,%d)" % (a, b - 1) for a, b in tr) or "0"


def som(rodar, ff, src, r, tmp, de, ate, msg):
    """Corta o som na amostra exata, com emenda de 6 ms, e devolve o arquivo (f32, 48 kHz, estéreo)."""
    import numpy as np
    fps, raw, wav = r["fps"], os.path.join(tmp, "a.raw"), os.path.join(tmp, "c.raw")
    if not rodar([ff] + FF + ["-i", src, "-map", "0:a:0", "-vn", "-af", "aresample=async=1:first_pts=0", "-ac", "2", "-ar", "48000",
                              "-f", "f32le", raw], de, ate, r["dur"], msg):
        return None
    s = np.memmap(raw, "<f4", "r")
    s = s[:len(s) // 2 * 2].reshape(-1, 2)
    sobe = np.linspace(0, 1, 288, dtype="f4")[:, None]
    feito = q = 0
    with open(wav, "wb") as f:
        for a, b in r["tr"]:
            q += b - a
            tam = round(q * 48000 / fps) - feito                    # soma exata: o som nunca sai do lugar
            feito += tam
            i = round(a * 48000 / fps)
            c = np.array(s[i:i + tam])
            if len(c) < tam:
                c = np.concatenate([c, np.zeros((tam - len(c), 2), "f4")])
            if tam > 600:
                c[:288] *= sobe
                c[-288:] *= sobe[::-1]
            f.write(c.astype("<f4").tobytes())
    del s
    if r.get("mus") and not musica(rodar, ff, r["mus"], wav, tmp, ate):
        return None
    return wav


def volume(m, t, fim):
    """Ganho da música em cada instante `t` (tempo da própria música); `fim` é onde ela acaba no vídeo. Igual ao ganho() da tela."""
    import numpy as np
    pts = m["pts"] or [[0, m["vol"]]]
    db = np.interp(t, [p[0] for p in pts], [p[1] for p in pts])     # em linha reta entre os pontos
    g = 10 ** (db / 20) * np.clip((db + 40) / 4, 0, 1)              # -40 dB é mudo
    g = g * np.clip((t - m["de"]) / .03, 0, 1)
    return g * np.clip((fim - t) / (1.5 if m["fim"] else .03), 0, 1)


def musica(rodar, ff, m, wav, tmp, ate):
    """Soma a trilha sonora ao som já cortado."""
    import numpy as np
    x = np.memmap(wav, "<f4", "r+").reshape(-1, 2)
    n = int(round(m["ini"] * 48000))
    dur = min(m["ate"] - m["de"], len(x) / 48000 - m["ini"])
    if dur < .05:
        return True
    src = m["path"] if os.path.exists(m["path"]) else m["copia"]
    raw = os.path.join(tmp, "m.raw")
    if not rodar([ff] + FF + ["-i", src, "-map", "0:a:0", "-vn", "-af", "atrim=start=%.5f:duration=%.5f" % (m["de"], dur), "-ac", "2", "-ar", "48000",
                              "-f", "f32le", raw], ate, ate, dur, "Pondo a música…"):
        return False
    y = np.memmap(raw, "<f4", "r")
    y = y[:len(y) // 2 * 2].reshape(-1, 2)
    tam = min(len(y), len(x) - n)
    for a in range(0, tam, 480000):
        b = min(tam, a + 480000)
        z = x[n + a:n + b] + y[a:b] * volume(m, m["de"] + np.arange(a, b) / 48000, m["de"] + dur)[:, None].astype("f4")
        k = np.abs(z)
        x[n + a:n + b] = np.where(k > .85, np.sign(z) * (.85 + .14 * np.tanh((k - .85) / .14)), z)      # não deixa estourar
    x.flush()
    return True


def filtro(fps, img, zoom, w, h, dez, ass=None, pinta=""):
    f = "[0:v:0]fps=%s:start_time=0,select='%s',setpts=N/(%s)/TB" % (fps, soma(img), fps)
    if zoom:
        imp, q = [], 0
        for k, (a, b) in enumerate(img):
            if k % 2:
                imp.append((q, q + b - a))
            q += b - a
        f += (",split[x][y];[y]scale=ceil(iw*%s/2)*2:ceil(ih*%s/2)*2:flags=lanczos,crop=%d:%d:(iw-ow)/2:(ih-oh)*0.35[z];"
              "[x][z]overlay=format=%s:enable='%s'" % (ZOOM, ZOOM, w, h, "yuv420p10" if dez else "yuv420", soma(imp)))
    return f + pinta + (",ass=%s:fontsdir=fonts" % ass if ass else "") + "[v]"


def planos(S, r, vq="orig"):
    """Jeitos de gravar, do mais rápido para o de reserva, e a extensão do arquivo."""
    v = dict(r["v"], path=r["path"])
    if not K.neutra(r.get("cor")):                                  # com ajuste de cor sai sempre em Rec.709
        v["color"] = {"color_primaries": "bt709", "color_transfer": "bt709", "color_space": "bt709", "color_range": "tv"}
    venc, ext, _ = S.burn_plan(v, vq)
    venc = list(venc)
    dez = "10" in (v.get("pixFmt") or "") or "12" in (v.get("pixFmt") or "")
    pl = [venc]
    if vq == "orig":
        if "libx265" not in venc:
            if "-preset" in venc:
                venc[venc.index("-preset") + 1] = "fast"
        elif "hevc_videotoolbox" in S.encoders():                   # placa de vídeo do Mac: bem mais rápido
            cor = venc[venc.index("log-level=error") + 1:]
            taxa = int(max(6e6, 1.2 * os.path.getsize(r["path"]) * 8 / max(1, r["dur"])))
            pl.insert(0, ["-c:v", "hevc_videotoolbox", "-b:v", str(taxa), "-profile:v", "main10" if dez else "main",
                          "-pix_fmt", "p010le" if dez else "yuv420p", "-tag:v", "hvc1"] + cor)
    return pl, ext, ["-c:a", "pcm_s24le"] if vq == "prores" else ["-c:a", "aac", "-b:a", "192k" if vq == "leve" else "320k"], dez


def grava(S, r, parte, rodar, tmp, vq="orig", ass=None, msg="Juntando a parte boa…"):
    """Grava `parte` a partir do original. Devolve "" se deu certo, ou o que falhou."""
    ff = S.T["ffmpeg"]
    pl, ext, aud, dez = planos(S, r, vq)
    wav = som(rodar, ff, r["path"], r, tmp, 0, .08, "Cortando o som…")
    if not wav:
        return "Não consegui ler o áudio desse vídeo."
    pinta = ""
    if not K.neutra(r.get("cor")):
        try:
            cubo = os.path.join(tmp, K.arquivo(r["cor"], K.modo(r["v"]), "video", tmp))
        except (OSError, ValueError):
            return "Não achei mais o LUT escolhido. Escolha outro na aba Cor."
        pinta = ",scale=%s,format=gbrp16le,lut3d='%s',%s" % (K.entrada(r["v"]), cubo.replace("\\", "/").replace(":", "\\:"), K.saida709(dez))
    fil = filtro(r["fps"], imagem(r), r["zoom"], r["w"], r["h"], dez, ass, pinta)
    total = sum(b - a for a, b in r["tr"]) / float(r["fps"])
    for p in pl:
        if rodar([ff] + FF + ["-i", r["path"], "-f", "f32le", "-ar", "48000", "-ac", "2", "-i", wav, "-filter_complex", fil,
                              "-map", "[v]", "-map", "1:a:0", "-r", str(r["fps"])] + p + aud +
                 ["-map_metadata", "-1", "-movflags", "+faststart", "-f", "mov" if ext == ".mov" else "mp4", parte], .08, .98, total, msg):
            return ""
    return "Não consegui gravar o vídeo. Confira o espaço no disco e tente de novo."


def leve(r, src, fl, dest, rodar, ff, tmp):
    """Cópia leve já cortada, só para assistir e legendar. `fl`: quadros por segundo da prévia `src`."""
    wav = som(rodar, ff, src, r, tmp, 0, .15, "Levando para as Legendas…")
    if not wav:
        return False
    fps, out, q, fim = r["fps"], [], 0, 0
    for a, b in imagem(r):
        n0 = round(q * fl / fps)
        q += b - a
        s = max(fim, round(a * fl / fps))
        fim = s + round(q * fl / fps) - n0                           # mesma duração do vídeo final, sem desvio
        out.append((s, fim))
    k = 720 / min(r["w"], r["h"])
    w, h = int(round(r["w"] * k / 2)) * 2, int(round(r["h"] * k / 2)) * 2
    fil = filtro(fl, out, r["zoom"], w, h, False).replace(":start_time=0,", ":start_time=0,scale=%d:%d,setsar=1," % (w, h), 1)
    return rodar([ff] + FF + ["-i", src, "-f", "f32le", "-ar", "48000", "-ac", "2", "-i", wav, "-filter_complex", fil, "-map", "[v]", "-map", "1:a:0",
                              "-r", str(fl), "-c:v", "libx264", "-preset", "ultrafast", "-crf", "24", "-pix_fmt", "yuv420p",
                              "-g", str(max(6, int(round(fl / 2)))), "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart", "-f", "mp4", dest],
                 .15, .99, q / float(fps), "Levando para as Legendas…")
