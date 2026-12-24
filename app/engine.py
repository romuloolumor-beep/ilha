# -*- coding: utf-8 -*-
"""Sync — motor de sincronização.

Lê um XML de sequência exportado do Premiere (Final Cut Pro XML / xmeml),
compara o áudio dos clipes de faixas diferentes e devolve o mesmo XML com os
clipes reposicionados (câmeras e áudios alinhados).
"""
import os
import re
import subprocess
import xml.etree.ElementTree as ET
from urllib.parse import unquote

import numpy as np

SR = 8000          # áudio de análise (Hz)
HOP = 80           # 10 ms
WIN = 256
FPS = SR / HOP     # quadros de análise por segundo (100)
NB = 10            # bandas de frequência
MIN_OV = 300       # sobreposição mínima (3 s)
MIN_SCORE = 9.0    # força mínima do pico
MIN_RATIO = 1.35   # pico / segundo melhor pico
GAP_S = 2.0        # espaço entre blocos que não casaram


class SyncError(Exception):
    pass


# ----------------------------------------------------------------- XML

def _int(el, tag, default=None):
    t = el.findtext(tag)
    try:
        return int(float(t))
    except (TypeError, ValueError):
        return default


def rate_fps(rate_el):
    if rate_el is None:
        return None
    try:
        tb = int(float(rate_el.findtext("timebase")))
    except (TypeError, ValueError):
        return None
    ntsc = (rate_el.findtext("ntsc") or "FALSE").strip().upper() == "TRUE"
    return tb * 1000.0 / 1001.0 if ntsc else float(tb)


def url_to_path(u):
    u = (u or "").strip()
    if u.startswith("file://"):
        p = u[7:]
        if p.startswith("localhost"):
            p = p[9:]
        p = unquote(p)
        if re.match(r"^/[A-Za-z]:", p):   # Windows
            p = p[1:]
        return p
    return unquote(u)


class Clip:
    __slots__ = ("el", "id", "name", "kind", "track", "row", "start", "end",
                 "inp", "out", "fps", "file_id", "links", "gid")


class Project:
    def __init__(self, xml_text, source_name="sequencia.xml", source_path=None):
        self.source_name = source_name
        self.source_path = source_path
        try:
            self.root = ET.fromstring(xml_text)
        except ET.ParseError as e:
            raise SyncError("Não consegui ler esse arquivo como XML (%s)." % e)
        if self.root.tag != "xmeml":
            if self.root.tag == "fcpxml":
                raise SyncError("Esse é um FCPXML do Final Cut. No Premiere use "
                                "Arquivo > Exportar > Final Cut Pro XML.")
            raise SyncError("Esse XML não é uma sequência do Premiere "
                            "(Arquivo > Exportar > Final Cut Pro XML).")
        self.seq = None
        for s in self.root.iter("sequence"):
            if s.find("media") is not None:
                self.seq = s
                break
        if self.seq is None:
            raise SyncError("Não encontrei nenhuma sequência dentro do XML.")
        self.name = self.seq.findtext("name") or "Sequência"
        self.fps = rate_fps(self.seq.find("rate")) or 30.0
        self.relink = {}
        self._parse()

    # ---- leitura
    def _parse(self):
        self.files = {}
        for f in self.root.iter("file"):
            fid = f.get("id")
            pu = f.findtext("pathurl")
            if fid and pu:
                self.files[fid] = {"id": fid, "path": url_to_path(pu),
                                   "name": f.findtext("name") or os.path.basename(url_to_path(pu))}
        self.clips = []
        self.tracks = {"video": [], "audio": []}
        self.rows = []          # linhas mostradas na interface
        media = self.seq.find("media")
        for kind in ("video", "audio"):
            sect = media.find(kind)
            if sect is None:
                continue
            row = -1
            for ti, tr in enumerate(sect.findall("track")):
                self.tracks[kind].append(tr)
                exploded = tr.get("currentExplodedTrackIndex")
                hidden = kind == "audio" and exploded not in (None, "0")
                if not hidden:
                    row += 1
                    self.rows.append({"kind": kind, "index": row,
                                      "label": ("V" if kind == "video" else "A") + str(row + 1)})
                for ce in tr.findall("clipitem"):
                    c = Clip()
                    c.el = ce
                    c.id = ce.get("id") or "clip-%d" % len(self.clips)
                    c.name = ce.findtext("name") or ""
                    c.kind = kind
                    c.track = ti
                    c.row = -1 if hidden else row
                    c.inp = _int(ce, "in", 0)
                    c.out = _int(ce, "out", 0)
                    c.start = _int(ce, "start", -1)
                    c.end = _int(ce, "end", -1)
                    if c.start < 0 and c.end >= 0:
                        c.start = c.end - (c.out - c.inp)
                    if c.end < 0 and c.start >= 0:
                        c.end = c.start + (c.out - c.inp)
                    c.fps = rate_fps(ce.find("rate")) or self.fps
                    fe = ce.find("file")
                    c.file_id = fe.get("id") if fe is not None else None
                    c.links = [l.findtext("linkclipref") for l in ce.findall("link")]
                    c.gid = None
                    if c.start >= 0 and c.end > c.start:
                        self.clips.append(c)
        if not self.clips:
            raise SyncError("A sequência do XML está vazia (nenhum clipe na timeline).")
        self._group()

    def _group(self):
        by_id = {c.id: c for c in self.clips}
        parent = {c.id: c.id for c in self.clips}

        def find(x):
            while parent[x] != x:
                parent[x] = parent[parent[x]]
                x = parent[x]
            return x

        for c in self.clips:
            for l in c.links:
                if l in by_id:
                    parent[find(c.id)] = find(l)
        groups = {}
        for c in self.clips:
            groups.setdefault(find(c.id), []).append(c)
        self.groups = []
        for members in sorted(groups.values(), key=lambda m: (min(x.start for x in m), m[0].track)):
            g = {"id": len(self.groups), "clips": members}
            vids = [x for x in members if x.kind == "video"]
            auds = [x for x in members if x.kind == "audio"]
            main = vids[0] if vids else auds[0]
            g["lane"] = (main.kind, main.track if main.kind == "video" else max(main.row, 0))
            g["start"] = min(x.start for x in members)
            g["end"] = max(x.end for x in members)
            src = auds[0] if auds and auds[0].file_id in self.files else main
            if src.file_id not in self.files:
                src = next((x for x in members if x.file_id in self.files), src)
            g["src"] = src
            g["name"] = main.name or src.name
            g["new_start"] = None
            g["status"] = "pendente"
            for x in members:
                x.gid = g["id"]
            self.groups.append(g)

    # ---- mídia
    def file_path(self, fid):
        if fid in self.relink:
            return self.relink[fid]
        f = self.files.get(fid)
        return f["path"] if f else None

    def used_files(self):
        return sorted({g["src"].file_id for g in self.groups if g["src"].file_id in self.files})

    def missing_files(self):
        out = []
        for fid in self.used_files():
            p = self.file_path(fid)
            if not p or not os.path.isfile(p):
                out.append({"id": fid, "name": self.files[fid]["name"], "path": self.files[fid]["path"]})
        return out

    def relink_folder(self, folder):
        """Procura, dentro de uma pasta, os arquivos que estão offline (pelo nome)."""
        want = {}
        for m in self.missing_files():
            want.setdefault(os.path.basename(m["path"]).lower(), []).append(m["id"])
            want.setdefault(m["name"].lower(), []).append(m["id"])
        found = 0
        if not want:
            return 0
        for dp, dn, fn in os.walk(folder):
            dn[:] = [d for d in dn if not d.startswith(".")]
            for n in fn:
                ids = want.get(n.lower())
                if ids:
                    for fid in ids:
                        if fid not in self.relink:
                            self.relink[fid] = os.path.join(dp, n)
                            found += 1
        return found

    # ---- para a interface
    def to_json(self):
        clips = []
        for c in self.clips:
            if c.row < 0:
                continue
            g = self.groups[c.gid]
            d = 0 if g["new_start"] is None else g["new_start"] - g["start"]
            clips.append({"id": c.id, "name": c.name, "kind": c.kind, "row": c.row, "gid": c.gid,
                          "start": c.start / self.fps, "end": c.end / self.fps,
                          "nstart": (c.start + d) / self.fps, "nend": (c.end + d) / self.fps,
                          "status": g["status"]})
        dur = max(c["end"] for c in clips) if clips else 0
        ndur = max(c["nend"] for c in clips) if clips else 0
        st = [g["status"] for g in self.groups]
        return {"name": self.name, "file": self.source_name, "fps": round(self.fps, 3),
                "rows": self.rows, "clips": clips, "duration": dur, "nduration": ndur,
                "groups": len(self.groups),
                "synced": st.count("ok"), "unsynced": len(st) - st.count("ok"),
                "done": any(g["new_start"] is not None for g in self.groups),
                "missing": self.missing_files()}

    # ---- análise
    def synchronize(self, ffmpeg, progress=lambda p, m: None, cancelled=lambda: False):
        fps = self.fps
        feats = {}
        fids = self.used_files()
        if not fids:
            raise SyncError("Os clipes desse XML não apontam para nenhum arquivo de mídia.")
        for i, fid in enumerate(fids):
            if cancelled():
                raise SyncError("Cancelado.")
            p = self.file_path(fid)
            progress(0.02 + 0.58 * i / len(fids), "Lendo o áudio: %s" % self.files[fid]["name"])
            feats[fid] = extract_features(p, ffmpeg) if p and os.path.isfile(p) else None

        items = []
        for g in self.groups:
            g["new_start"] = None
            g["status"] = "sem áudio"
            s = g["src"]
            f = feats.get(s.file_id)
            if f is None:
                if s.file_id in self.files and not os.path.isfile(self.file_path(s.file_id) or ""):
                    g["status"] = "mídia offline"
                continue
            a = max(0, int(round(s.inp / s.fps * FPS)))
            b = min(len(f), int(round(s.out / s.fps * FPS)))
            if b - a < 100:
                continue
            sl = f[a:b]
            sd = sl.std(axis=0)
            if float(sd.max()) < 1e-6:
                continue
            sl = (sl - sl.mean(axis=0)) / np.where(sd < 1e-6, 1.0, sd)
            g["status"] = "não sincronizado"
            # deslocamento do áudio analisado em relação ao início do grupo
            items.append({"g": g, "f": sl.astype(np.float32), "n": len(sl),
                          "head": (s.start - g["start"]) / fps})

        lanes = {it["g"]["lane"] for it in items}
        if len(lanes) < 2:
            raise SyncError("Preciso de pelo menos duas faixas com áudio para comparar "
                            "(uma câmera por faixa).")

        pairs = []
        for i in range(len(items)):
            for j in range(i + 1, len(items)):
                if items[i]["g"]["lane"] != items[j]["g"]["lane"]:
                    pairs.append((i, j))
        pairs.sort(key=lambda p: (-min(items[p[0]]["n"], items[p[1]]["n"]),
                                  -max(items[p[0]]["n"], items[p[1]]["n"])))

        edges = []
        comp = list(range(len(items)))

        def find(x):
            while comp[x] != x:
                comp[x] = comp[comp[x]]
                x = comp[x]
            return x

        cache = {}
        for k, (i, j) in enumerate(pairs):
            if cancelled():
                raise SyncError("Cancelado.")
            if find(i) == find(j):
                continue
            if k % 5 == 0:
                progress(0.60 + 0.36 * k / len(pairs), "Comparando as ondas de áudio…")
            r = correlate(items[i], items[j], cache)
            if r is None:
                continue
            lag, score, ratio = r
            if score >= MIN_SCORE and ratio >= MIN_RATIO:
                # início do grupo j = início do grupo i + d (segundos)
                d = lag / FPS + items[i]["head"] - items[j]["head"]
                edges.append({"a": i, "b": j, "d": d, "score": score})
                comp[find(i)] = find(j)
        cache.clear()
        self.edges = [(items[x["a"]]["g"]["name"], items[x["b"]]["g"]["name"], round(x["score"], 1)) for x in edges]

        progress(0.97, "Montando a timeline…")
        pos = self._place(items, edges)
        self._layout(items, pos)
        progress(1.0, "Pronto")
        return self.to_json()

    def _place(self, items, edges):
        """Posição (s) de cada item dentro do seu bloco; resolve conflitos na mesma faixa."""
        banned = set()
        for _ in range(len(edges) + 1):
            adj = {i: [] for i in range(len(items))}
            for ei, e in enumerate(edges):
                if ei in banned:
                    continue
                adj[e["a"]].append((e["b"], e["d"], ei))
                adj[e["b"]].append((e["a"], -e["d"], ei))
            pos, comp_of, via = {}, {}, {}
            for root in range(len(items)):
                if root in pos:
                    continue
                pos[root] = 0.0
                comp_of[root] = root
                stack = [root]
                while stack:
                    u = stack.pop()
                    for v, d, ei in adj[u]:
                        if v not in pos:
                            pos[v] = pos[u] + d
                            comp_of[v] = root
                            via[v] = ei
                            stack.append(v)
            # mesma câmera não grava dois clipes ao mesmo tempo
            worst = None
            idx = sorted(range(len(items)), key=lambda i: pos[i])
            for x in range(len(idx)):
                i = idx[x]
                gi = items[i]["g"]
                di = (gi["end"] - gi["start"]) / self.fps
                for y in range(x + 1, len(idx)):
                    j = idx[y]
                    if pos[j] >= pos[i] + di - 0.5:
                        break
                    if comp_of[i] != comp_of[j] or items[j]["g"]["lane"] != gi["lane"]:
                        continue
                    cand = [via[n] for n in (i, j) if n in via]
                    if cand:
                        w = min(cand, key=lambda ei: edges[ei]["score"])
                        if worst is None or edges[w]["score"] < edges[worst]["score"]:
                            worst = w
            if worst is None:
                return pos, comp_of
            banned.add(worst)
        return pos, comp_of

    def _layout(self, items, placed):
        pos, comp_of = placed
        fps = self.fps
        comps = {}
        for i, it in enumerate(items):
            comps.setdefault(comp_of[i], []).append(i)
        blocks = []
        for members in comps.values():
            t0 = min(pos[i] for i in members)
            t1 = max(pos[i] + (items[i]["g"]["end"] - items[i]["g"]["start"]) / fps for i in members)
            blocks.append({"members": members, "t0": t0, "len": t1 - t0,
                           "orig": min(items[i]["g"]["start"] for i in members),
                           "synced": len(members) > 1})
        synced = [b for b in blocks if b["synced"]]
        synced.sort(key=lambda b: (-len(b["members"]), -b["len"]))
        main = synced[:1]
        rest = sorted(synced[1:], key=lambda b: b["orig"])
        loose = sorted([b for b in blocks if not b["synced"]], key=lambda b: b["orig"])
        cursor = 0.0
        for b in main + rest + loose:
            for i in b["members"]:
                g = items[i]["g"]
                g["new_start"] = int(round((cursor + pos[i] - b["t0"]) * fps))
                g["status"] = "ok" if b["synced"] else "não sincronizado"
            cursor += b["len"] + GAP_S
        # o que não tem áudio vai para o fim, na ordem original
        cur = int(round(cursor * fps))
        for g in self.groups:
            if g["new_start"] is None:
                g["new_start"] = cur
                cur += (g["end"] - g["start"]) + int(round(GAP_S * fps))

    # ---- saída
    def export_xml(self):
        """Devolve o XML sincronizado (bytes). Não altera o projeto carregado."""
        if not any(g["new_start"] is not None for g in self.groups):
            raise SyncError("Sincronize antes de exportar.")
        delta = {}
        for g in self.groups:
            for c in g["clips"]:
                ns = g["start"] if g["new_start"] is None else g["new_start"]
                delta[c.id] = ns - g["start"]
        saved = []      # (elemento, tag, texto antigo) para desfazer depois
        order = {}

        def setv(el, tag, val):
            t = el.find(tag)
            if t is not None:
                saved.append((t, t.text))
                t.text = str(val)

        try:
            new_end = 0
            for kind in ("video", "audio"):
                for ti, tr in enumerate(self.tracks[kind]):
                    cl = [c for c in self.clips if c.kind == kind and c.track == ti]
                    vals = {c.id: [c.start + delta[c.id], c.end + delta[c.id], c.out] for c in cl}
                    cl.sort(key=lambda c: vals[c.id][0])
                    for a, b in zip(cl, cl[1:]):       # encostados: tira 1-3 quadros de sobra
                        ov = vals[a.id][1] - vals[b.id][0]
                        if 0 < ov <= 3 and vals[a.id][1] - vals[a.id][0] > ov:
                            vals[a.id][1] -= ov
                            vals[a.id][2] -= ov
                    for n, c in enumerate(cl):
                        s, e, o = vals[c.id]
                        setv(c.el, "start", s)
                        setv(c.el, "end", e)
                        if o != c.out:
                            setv(c.el, "out", o)
                        order[c.id] = n + 1
                        new_end = max(new_end, e)
                    # reordena os clipes dentro da faixa
                    els = [c.el for c in cl]
                    if els:
                        children = list(tr)
                        slots = [k for k, ch in enumerate(children) if ch in els]
                        for k, el in zip(slots, els):
                            children[k] = el
                        saved.append((tr, list(tr)))
                        tr[:] = children
            for c in self.clips:
                for l in c.el.findall("link"):
                    ref = l.findtext("linkclipref")
                    if ref in order:
                        setv(l, "clipindex", order[ref])
            setv(self.seq, "duration", new_end)
            setv(self.seq, "name", self.name + " SYNC")
            uu = self.seq.find("uuid")
            if uu is not None:
                saved.append((self.seq, list(self.seq)))
                self.seq.remove(uu)
            body = ET.tostring(self.root, encoding="unicode")
        finally:
            for el, old in reversed(saved):
                if isinstance(old, list):
                    el[:] = old
                else:
                    el.text = old
        head = '<?xml version="1.0" encoding="UTF-8"?>\n<!DOCTYPE xmeml>\n'
        return (head + body + "\n").encode("utf-8")


# --------------------------------------------------------------- áudio

def _bands():
    freqs = np.fft.rfftfreq(WIN, 1.0 / SR)
    edges = np.geomspace(120.0, 3800.0, NB + 1)
    m = np.zeros((NB, len(freqs)), dtype=np.float32)
    for b in range(NB):
        sel = (freqs >= edges[b]) & (freqs < edges[b + 1])
        if not sel.any():
            sel[np.argmin(np.abs(freqs - edges[b]))] = True
        m[b, sel] = 1.0
    return m.T


_BANDS = _bands()
_HANN = np.hanning(WIN).astype(np.float32)


def extract_features(path, ffmpeg):
    """Áudio -> 'impressão' de 100 quadros/s (variação de energia por banda). None se não há áudio."""
    cmd = [ffmpeg, "-v", "error", "-nostdin", "-i", path, "-vn", "-map", "0:a:0",
           "-ac", "1", "-ar", str(SR), "-f", "s16le", "-"]
    kw = {"creationflags": 0x08000000} if os.name == "nt" else {}
    try:
        pr = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, **kw)
    except OSError as e:
        raise SyncError("Não consegui rodar o ffmpeg (%s)." % e)
    out = []
    left = np.zeros(0, dtype=np.float32)
    chunk = SR * 2 * 60
    while True:
        raw = pr.stdout.read(chunk)
        if not raw:
            break
        raw = raw[:len(raw) - (len(raw) % 2)]
        buf = np.concatenate([left, np.frombuffer(raw, dtype="<i2").astype(np.float32)])
        n = (len(buf) - WIN) // HOP + 1
        if n <= 0:
            left = buf
            continue
        fr = np.lib.stride_tricks.sliding_window_view(buf, WIN)[::HOP][:n]
        spec = np.fft.rfft(fr * _HANN, axis=1)
        pw = (spec.real ** 2 + spec.imag ** 2).astype(np.float32)
        out.append(np.log(pw @ _BANDS + 1e3))
        left = buf[n * HOP:]
    pr.stdout.close()
    pr.wait()
    if not out:
        return None
    e = np.concatenate(out)
    if len(e) < 100:
        return None
    d = np.diff(e, axis=0, prepend=e[:1])
    return np.clip(d, -4.0, 4.0).astype(np.float32)


def _pow2(n):
    p = 1
    while p < n:
        p <<= 1
    return p


def _spec(it, n, cache):
    big = it["n"] > 30000
    key = (id(it), n)
    if big and key in cache:
        return cache[key]
    s = [np.fft.rfft(it["f"][:, b], n) for b in range(NB)]
    if big:
        if len(cache) >= 3:
            cache.pop(next(iter(cache)))
        cache[key] = s
    return s


def correlate(ia, ib, cache=None):
    """Melhor encaixe de ib dentro de ia. Devolve (lag, força, razão) — ib começa lag quadros depois de ia."""
    cache = {} if cache is None else cache
    la, lb = ia["n"], ib["n"]
    mo = min(MIN_OV, la, lb)
    n = _pow2(la + lb)
    sa, sb = _spec(ia, n, cache), _spec(ib, n, cache)
    acc = sa[0] * np.conj(sb[0])
    for b in range(1, NB):
        acc += sa[b] * np.conj(sb[b])
    c = np.fft.irfft(acc, n)
    lags = np.concatenate([np.arange(-(lb - 1), 0), np.arange(0, la)])
    vals = np.concatenate([c[n - (lb - 1):], c[:la]]) if lb > 1 else c[:la]
    ov = np.minimum(la, lags + lb) - np.maximum(0, lags)
    ok = ov >= mo
    if not ok.any():
        return None
    z = np.where(ok, vals / np.sqrt(np.maximum(ov, 1)), -np.inf)
    k = int(np.argmax(z))
    zz = z[ok]
    med = float(np.median(zz))
    mad = float(np.median(np.abs(zz - med))) * 1.4826 or 1e-9
    peak = float(z[k])
    lo, hi = max(0, k - 100), min(len(z), k + 101)
    side = z.copy()
    side[lo:hi] = -np.inf
    second = float(side.max()) if np.isfinite(side.max()) else med
    score = (peak - med) / mad
    ratio = (peak - med) / max(second - med, 1e-9)
    lag = float(lags[k])
    if 0 < k < len(vals) - 1:      # ajuste fino (parábola)
        y0, y1, y2 = vals[k - 1], vals[k], vals[k + 1]
        den = y0 - 2 * y1 + y2
        if den < 0:
            lag += float(0.5 * (y0 - y2) / den)
    return lag, score, ratio
