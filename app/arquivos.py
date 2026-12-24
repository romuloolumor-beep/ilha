# -*- coding: utf-8 -*-
"""Ilha sem o Premiere: sincronizar, reconectar e tratar áudio direto nos arquivos."""
import gzip
import os
import re
import subprocess
from urllib.parse import quote
from xml.sax.saxutils import escape, unescape

import engine
import voz

VIDEO = (".mp4", ".mov", ".m4v", ".mxf", ".mts", ".m2ts", ".avi", ".mkv", ".webm")


def info(ff, path, erro):
    """Duração, quadros por segundo, tamanho e áudio, lidos do próprio ffmpeg."""
    e = subprocess.run([ff, "-hide_banner", "-nostdin", "-i", path], capture_output=True).stderr.decode("utf-8", "replace")
    m = re.search(r"Duration: (\d+):(\d+):([\d.]+)", e)
    if not m:
        raise erro("Não consegui ler “%s”." % os.path.basename(path))
    d = {"path": path, "name": os.path.basename(path), "dur": int(m[1]) * 3600 + int(m[2]) * 60 + float(m[3]),
         "fps": None, "w": 0, "h": 0, "ch": 0, "sr": 48000}
    for ln in e.splitlines():
        if "Video:" in ln and "attached pic" not in ln and not d["w"]:
            s = re.search(r"\b(\d{2,5})x(\d{2,5})\b", ln)
            f = re.search(r"([\d.]+) fps", ln) or re.search(r"([\d.]+) tbr", ln)
            if s and f:
                d["w"], d["h"], d["fps"] = int(s[1]), int(s[2]), float(f[1])
        elif "Audio:" in ln and not d["ch"]:
            s = re.search(r"(\d+) Hz, ([^,]+)", ln)
            d["sr"] = int(s[1]) if s else 48000
            c = s[2].strip() if s else "stereo"
            n = re.match(r"(\d+) channels", c)
            d["ch"] = 1 if c.startswith("mono") else min(2, int(n[1])) if n else 2
    r = re.search(r"rotation of (-?[\d.]+)", e)
    if r and abs(abs(float(r[1])) - 90) < 1:
        d["w"], d["h"] = d["h"], d["w"]
    return d


def rate(fps):
    tb = int(round(fps))
    ntsc = abs(fps - tb * 1000 / 1001.0) < abs(fps - tb)
    return tb, ntsc, tb * 1000 / 1001.0 if ntsc else float(tb)


def montar_xml(lanes, name):
    """Uma trilha por câmera ou gravador, clipes em fila. O motor do Sync reposiciona depois."""
    vids = [c for l in lanes for c in l if c["fps"]]
    ref = max(vids, key=lambda c: c["dur"]) if vids else {"fps": 30.0, "w": 1920, "h": 1080}
    tb, nt, fps = rate(ref["fps"])
    R = lambda t, n: "<rate><timebase>%d</timebase><ntsc>%s</ntsc></rate>" % (t, "TRUE" if n else "FALSE")
    V, A, k, seen, total = [], [], 0, {}, 0
    for lane in lanes:
        vt, at, pos = [], [[], []], 0
        stereo = any(c["ch"] == 2 for c in lane)
        for c in lane:
            k += 1
            ct, cn, cf = rate(c["fps"]) if c["fps"] else (tb, nt, fps)
            n, s = max(1, int(c["dur"] * cf)), max(1, int(c["dur"] * fps))
            ids = (["v%d" % k] if c["fps"] else []) + ["a%d-%d" % (k, i + 1) for i in range(c["ch"])]

            def fil(c=c, k=k, n=n, ct=ct, cn=cn):
                if c["path"] in seen:
                    return '<file id="%s"/>' % seen[c["path"]]
                seen[c["path"]] = "file-%d" % k
                return ('<file id="file-%d"><name>%s</name><pathurl>file://localhost%s</pathurl>%s<duration>%d</duration><media>%s%s</media></file>' % (
                    k, escape(c["name"]), quote(c["path"]), R(ct, cn), n,
                    "<video><samplecharacteristics>%s<width>%d</width><height>%d</height></samplecharacteristics></video>" % (R(ct, cn), c["w"], c["h"]) if c["fps"] else "",
                    "<audio><samplecharacteristics><depth>16</depth><samplerate>%d</samplerate></samplecharacteristics><channelcount>%d</channelcount></audio>" % (c["sr"], c["ch"]) if c["ch"] else ""))
            links = "".join('<link><linkclipref>%s</linkclipref><mediatype>%s</mediatype></link>' % (i, "video" if i[0] == "v" else "audio") for i in ids)

            def clip(i, extra="", attr="", c=c, n=n, s=s, pos=pos, ct=ct, cn=cn):
                return ('<clipitem id="%s"%s><name>%s</name><enabled>TRUE</enabled><duration>%d</duration>%s<start>%d</start><end>%d</end><in>0</in><out>%d</out>%s%s%s</clipitem>' % (
                    i, attr, escape(c["name"]), n, R(ct, cn), pos, pos + s, n, fil(), extra, links))
            for i in ids:
                if i[0] == "v":
                    vt.append(clip(i))
                else:
                    j = int(i[-1]) - 1
                    at[j].append(clip(i, "<sourcetrack><mediatype>audio</mediatype><trackindex>%d</trackindex></sourcetrack>" % (j + 1),
                                      ' premiereChannelType="%s"' % ("stereo" if c["ch"] == 2 else "mono")))
            pos += s
        total = max(total, pos)
        if vt:
            V.append("<track>%s</track>" % "".join(vt))
        for j in range(2 if stereo else 1):
            if at[j] or (stereo and at[0]):
                A.append('<track currentExplodedTrackIndex="%d" totalExplodedTrackCount="%d" premiereTrackType="%s">%s</track>' % (
                    j, 2 if stereo else 1, "Stereo" if stereo else "Mono", "".join(at[j])))
    return ('<?xml version="1.0" encoding="UTF-8"?><!DOCTYPE xmeml><xmeml version="4"><sequence id="seq-1"><name>%s</name><duration>%d</duration>%s<media><video><format><samplecharacteristics>%s'
            '<width>%d</width><height>%d</height><pixelaspectratio>square</pixelaspectratio></samplecharacteristics></format>%s</video><audio><numOutputChannels>2</numOutputChannels>%s</audio></media></sequence></xmeml>'
            % (escape(name), total, R(tb, nt), R(tb, nt), ref["w"], ref["h"], "".join(V), "".join(A)))


# ------------------------------------------------------------ reconectar (cópia do projeto)
TAG = re.compile(r"<(FilePath|ActualMediaFilePath|pathurl)>([^<]+)</\1>")
NAO = (".pek", ".cfa", ".ims", ".prmdc2", ".mogrt", ".epr", ".cube", ".aegraphic")


def abre(path, erro):
    with open(path, "rb") as f:
        b = f.read()
    gz = b[:2] == b"\x1f\x8b"
    try:
        t = (gzip.decompress(b) if gz else b).decode("utf-8")
    except Exception:
        raise erro("Não consegui ler esse arquivo de projeto.")
    if "<PremiereData" not in t[:4000] and "<xmeml" not in t[:4000]:
        raise erro("Esse arquivo não é um projeto do Premiere nem um XML exportado dele.")
    return t, gz


def caminho(tag, v):
    return engine.url_to_path(unescape(v)) if tag == "pathurl" else unescape(v)


def faltando(path, erro):
    t, _ = abre(path, erro)
    todos = {caminho(m[1], m[2]) for m in TAG.finditer(t)}
    todos = {p for p in todos if re.match(r"^(/|[A-Za-z]:[\\/])", p) and not p.lower().endswith(NAO)}
    return sorted(todos), sorted(p for p in todos if not os.path.exists(p))


def religar(path, found, erro):
    t, gz = abre(path, erro)
    base, ext = os.path.splitext(path)
    out, n = base + " reconectado" + ext, 2
    while os.path.exists(out):
        out, n = "%s reconectado %d%s" % (base, n, ext), n + 1

    def troca(m):
        novo = found.get(caminho(m[1], m[2]))
        if not novo:
            return m[0]
        return "<%s>%s</%s>" % (m[1], "file://localhost" + quote(novo) if m[1] == "pathurl" else escape(novo), m[1])

    def bloco(m):        # o caminho relativo da mesma mídia também precisa acompanhar
        b = m[0]
        f = next((found[caminho(x[1], x[2])] for x in TAG.finditer(b) if caminho(x[1], x[2]) in found), None)
        if f:
            rel = escape(os.path.relpath(f, os.path.dirname(path)))
            b = re.sub(r"<RelativePath>[^<]*</RelativePath>", lambda _: "<RelativePath>%s</RelativePath>" % rel, b)
        return b
    t = re.sub(r"<Media [^>]*>.*?</Media>", bloco, t, flags=re.S)
    t = TAG.sub(troca, t)
    b = t.encode("utf-8")
    tmp = out + ".parte"
    with open(tmp, "wb") as f:
        f.write(gzip.compress(b) if gz else b)
    os.rename(tmp, out)
    return out


# ------------------------------------------------------------ áudio em arquivo
def tratar(ff, path, opts, erro):
    d = info(ff, path, erro)
    if not d["ch"]:
        raise erro("“%s” não tem áudio." % d["name"])
    base, ext = os.path.splitext(path)
    ext = ext.lower()
    ext = (ext if ext in (".mp4", ".m4v", ".mov", ".mkv") else ".mov") if d["fps"] else ".wav"
    out, n = base + " - voz" + ext, 2
    while os.path.exists(out):
        out, n = "%s - voz %d%s" % (base, n, ext), n + 1
    tmp, part = out + ".som.parte", out + ".parte"
    try:
        voz.process(ff, opts, path, tmp, 0, d["dur"], erro)
        if d["fps"]:         # imagem copiada sem perda, só o som muda
            r = subprocess.run([ff, "-v", "error", "-nostdin", "-y", "-i", path, "-i", tmp, "-map", "0:v:0", "-map", "1:a:0", "-map_metadata", "0",
                                "-c:v", "copy"] + (["-c:a", "pcm_s24le"] if ext == ".mov" else ["-c:a", "aac", "-b:a", "320k"])
                               + ["-f", {".mov": "mov", ".mkv": "matroska"}.get(ext, "mp4"), part], capture_output=True)
            if r.returncode:
                raise erro("Não consegui gravar “%s”." % os.path.basename(out))
            os.rename(part, out)
        else:
            os.rename(tmp, out)
    finally:
        for p in (tmp, part):
            if os.path.exists(p):
                os.remove(p)
    return out
