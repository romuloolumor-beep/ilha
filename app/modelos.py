# -*- coding: utf-8 -*-
"""Mais dois modelos próprios da Ilha, feitos a partir de reels de referência:
- impacto: frase branca pequena que entra palavra por palavra e o destaque condensado enorme saindo de um desfoque forte;
- contorno: uma palavra por vez, só o contorno na frente e o miolo cheio ATRÁS da pessoa (máscara em pessoa.py)."""

# altura da linha de base, em partes do tamanho da fonte, a partir do centro que o libass usa (\an5)
BASE = {"Anton": .3101, "Bricolage Grotesque": .2436}
CAIXA = {"Anton": .4956, "Bricolage Grotesque": .4231}                 # altura das maiúsculas

IMPACTO = {"id": "impacto", "pack": "ilha", "nome": "Desfoque amarelo", "desc": "Frase pequena palavra por palavra e o destaque enorme saindo do desfoque",
           "layout": "impacto", "anim": "none", "out": "none", "accent": "#F7D40A", "max_words": 7, "pos_v": 70, "pos_h": 74,
           "A": {"font": "Bricolage Grotesque", "b": 1, "i": 0, "fsp": -.004, "fx": 100, "size": .08, "col": "base"},
           "B": {"font": "Anton", "b": 0, "i": 0, "fsp": .004, "fx": 100, "size": .3, "col": "accent"}}
CONTORNO = {"id": "contorno", "pack": "ilha", "nome": "Atrás de mim", "desc": "Uma palavra por vez: o contorno passa na frente e o branco fica atrás da pessoa",
            "layout": "contorno", "anim": "none", "out": "none", "accent": "#FFFFFF", "max_words": 6, "pos_v": 57, "pos_h": 62,
            "A": {"font": "Montserrat Black", "b": 0, "i": 0, "fsp": -.03, "fx": 100, "size": .3, "col": "base"},
            "B": {"font": "Montserrat Black", "b": 0, "i": 0, "fsp": -.03, "fx": 100, "size": .3, "col": "accent"}}


class Cena:
    """Medidas e escrita dos eventos, comuns aos dois modelos."""
    def __init__(self, L, ws, chunks, flags, o, W, H, offset, t_from, t_to, boxes, parada):
        self.L, self.ws, self.chunks, self.flags, self.o, self.W, self.H, self.offset = L, ws, chunks, flags, o, W, H, offset
        self.t_from, self.t_to, self.boxes, self.parada = t_from, t_to, boxes, parada
        self.k = float(o["sizePct"] or 100) / 100
        try:
            self.kb = max(.5, min(2.4, float(o.get("hlScale") or 100) / 100))
        except (TypeError, ValueError):
            self.kb = 1.0
        d = L.tpl_defaults(o["tpl"], W, H)
        self.py = H * float(o["posPct"] if o["posPct"] is not None else d["posPct"]) / 100
        self.px = W * max(2.0, min(98.0, float(o["posX"] if o.get("posX") is not None else 50))) / 100
        self.vert = L.is_vertical(W, H)
        self.ref = min(W, H)
        self.folga = 2 * min(self.px, W - self.px) - W * .03
        self.branco, self.acc = o["color"] or "#FFFFFF", o["accent"] or d["accent"]
        self.entra = not parada and o.get("anim") != "none"
        t = L.TPL[o["tpl"]]
        self.A, self.B = dict(t["A"]), dict(t["B"])
        if L.font_name(o.get("font")):
            self.A.update(font=L.font_name(o["font"]), b=1, i=0, fsp=-.02)
            if t["layout"] == "contorno":
                self.B = dict(self.A)
        if L.font_name(o.get("hlFont")):
            self.B.update(font=L.font_name(o["hlFont"]), b=0, i=1, fsp=0)
        self.ev = []

    def largura(self, s):
        if self.o.get("boxW"):
            s = self.W * float(self.o["boxW"]) / 100
        return max(self.W * .15, min(s, self.folga))

    def fim(self, ci):
        ch = self.chunks[ci]
        return self.L.vis_end(ch, self.chunks[ci + 1]["start"] if ci + 1 < len(self.chunks) else None)

    def pal(self, i, pontos=" .,;:…\"“”'‘’()", mai=False):
        x = self.ws[i]["w"].strip(pontos) or self.ws[i]["w"]
        return self.L.esc(x.upper() if mai or self.o["upper"] else x)

    def larg(self, txt, ln, s):
        return self.L.text_width(txt, ln, s)

    def linha(self, ln, base, s):
        """Centro do libass para a linha de base cair em `base`."""
        return base - BASE.get(ln["font"], .28) * s

    def poe(self, camada, t0, t1, x0, y0, x1, y1, ln, s, cor, txt, extra="", lista=None):
        a, b = t0 - self.offset, t1 - self.offset
        if b - a < .005 or b <= 0 or (self.t_from is not None and t1 < self.t_from) or (self.t_to is not None and t0 > self.t_to):
            return
        if a < 0:                                                       # começa no meio: entra no ponto certo do caminho
            q = -a / (b - a)
            x0, y0, a = x0 + (x1 - x0) * q, y0 + (y1 - y0) * q, 0
        (self.ev if lista is None else lista).append(
            "Dialogue: %d,%s,%s,Base,,0,0,0,,{\\an5\\move(%.2f,%.2f,%.2f,%.2f)\\fn%s\\b%d\\i%d\\fs%.1f\\fsp%.2f\\fscx%d\\fscy100\\shad0\\bord0\\1c%s&%s}%s" % (
                camada, self.L.ass_time(a), self.L.ass_time(b), x0, y0, x1, y1, ln["font"], ln["b"], ln["i"], s, ln.get("fsp", 0) * s,
                ln.get("fx", 100), self.L.hex_tag(cor), extra, txt))

    def surge(self, camada, t, fim, some, x, y, ln, s, cor, txt, dist, dur, desf, fixo=0):
        """Sobe `dist` px saindo de um desfoque `desf`, fica, e some junto com a legenda nos últimos `some` s."""
        L, u = self.L, 0
        dur = min(dur, max(0, (fim - t) * .7)) if self.entra else 0
        N = 10 if dur > .05 else 0
        for n in range(N):
            t0, t1 = round(t + dur * n / N, 2), round(t + dur * (n + 1) / N, 2)
            if t1 <= t0 or t1 <= self.offset:
                continue
            q0, q1 = (1 - n / N), (1 - (n + 1) / N)
            op = min(1, (n + .6) / N / .55)
            self.poe(camada, t0, t1, x, y + dist * q0 ** 2.4, x, y + dist * q1 ** 2.4, ln, s, cor, txt,
                     "\\alpha&H%02X&\\blur%.1f" % (round(255 * (1 - op)), fixo + desf * ((q0 + q1) / 2) ** 1.7))
            u = t1
        t = max(t, u)
        ini = max(t, self.offset)
        ms, d = int(some * 1000), int((fim - ini) * 1000)
        x2 = "\\blur%.1f" % fixo
        if self.entra and ms and d > 40:
            x2 += ("\\t(%d,%d,\\blur%.1f\\alpha&HFF&)" % (max(0, d - ms), d, s * .05) if self.o.get("out") == "blur" else "\\fad(0,%d)" % min(ms, d))
        self.poe(camada, t, fim, x, y, x, y, ln, s, cor, txt, x2)

    def caixa(self, ci, x0, y0, x1, y1):
        if self.boxes is not None:
            ch = self.chunks[ci]
            self.boxes[ci] = {"r": [x0, y0, x1, y1], "a": ch["a"], "b": ch["b"], "s": ch["start"], "e": self.fim(ci), "posX": self.px / self.W * 100,
                              "posPct": self.py / self.H * 100, "sizePct": self.k * 100}


def ritmo(c):
    """Onde o destaque aparece de verdade: marcado à mão sempre; o automático, uma legenda sim, outra não."""
    out, ant = [], False
    for n, ch in enumerate(c.chunks):
        mao = any(c.ws[i].get("hl") for i in range(ch["a"], ch["b"]))
        ant = mao or (any(c.flags[ch["a"]:ch["b"]]) and not ant)
        out.append(ant)
    cauda = [False] * len(out)                                          # legendinha logo depois do destaque: fica embaixo dele
    for n in range(1, len(out)):
        a, b = c.chunks[n - 1], c.chunks[n]
        cauda[n] = (out[n - 1] and not out[n] and b["b"] - b["a"] <= 3 and b["start"] - a["end"] < .5 and not c.ws[b["a"]].get("brk")
                    and not c.ws[b["a"]].get("ov"))
    return out, cauda


def impacto(c, only):
    L, W, ref = c.L, c.W, c.ref
    tem, cauda = ritmo(c)
    some = 0 if c.o.get("out") == "none" or not c.entra else (int(c.o["outMs"]) / 1000 if c.o.get("outMs") else .2)
    sA0 = ref * .083 * c.k
    span = c.largura(W * ((.74 if c.vert else .42) * max(.4, c.k)))
    for ci in sorted(only):
        ch = c.chunks[ci]
        dono = ci - 1 if cauda[ci] else ci
        fim = c.fim(ci + 1) if ci + 1 < len(tem) and cauda[ci + 1] else c.fim(ci)
        d = c.chunks[dono]
        I = list(range(d["a"], d["b"]))
        hl = [i for i in I if c.flags[i]] if tem[dono] else []
        if hl:
            p = I.index(hl[-1])                                         # só o último trecho marcado vira o destaque
            q = p
            while q > 0 and c.flags[I[q - 1]]:
                q -= 1
            frase, hl = I[:q] + I[p + 1:], I[q:p + 1]
        else:
            frase = I
        sA = sA0
        uma = c.larg(" ".join(c.pal(j) for j in frase), c.A, sA)
        cabe = max(span, W * .5 * c.k) * .99
        if cabe < uma < cabe * 1.35 and not any(c.ws[j].get("nl") for j in frase):
            sA *= cabe / uma                                            # encolhe um pouco em vez de deixar uma palavra sozinha
        linhas, cur = [], []
        for i in frase:
            if cur and (c.ws[i].get("nl") or c.larg(" ".join(c.pal(j) for j in cur + [i]), c.A, sA) > max(span, W * .5 * c.k)):
                linhas.append(cur)
                cur = []
            cur.append(i)
        if cur:
            linhas.append(cur)
        esp = c.larg("n n", c.A, sA) - 2 * c.larg("n", c.A, sA)
        passo = sA * .62
        txt, sB, alt = "", 0, 0
        if hl:
            txt = " ".join(c.pal(i, mai=True) for i in hl)
            sB = min(span / max(.01, c.larg(txt, c.B, 1)), ref * .235 / CAIXA.get(c.B["font"], .45) * max(.4, c.k)) * c.kb
            sB = min(sB, c.folga / max(.01, c.larg(txt, c.B, 1)))
            alt = CAIXA.get(c.B["font"], .45) * sB
        wB = c.larg(txt, c.B, sB) if hl else 0
        maior = max([c.larg(" ".join(c.pal(j) for j in l), c.A, sA) for l in linhas] or [0])
        bloco = max(wB, maior if not hl else min(maior, span))
        x0 = c.px - bloco / 2
        vao = sA * .22 + (alt * .23 if any(x in txt for x in "ÁÉÍÓÚÂÊÔÃÕÀ") else 0)
        topo = c.py - (len(linhas) * passo + (vao + alt if hl else 0)) / 2
        if not cauda[ci]:
            y = topo
            for l in linhas:
                y += passo
                wl = c.larg(" ".join(c.pal(j) for j in l), c.A, sA)
                x = x0 if hl else c.px - wl / 2
                for i in l:
                    w = c.larg(c.pal(i), c.A, sA)
                    t = ch["start"] if c.parada or i == I[0] else min(max(c.ws[i]["s"], ch["start"]), fim - .1)
                    yy = c.linha(c.A, y, sA)
                    if c.o.get("shadow", True):
                        c.surge(1, t, fim, some, x + w / 2, yy + sA * .02, c.A, sA, "#000000", "{\\1a&H90&}" + c.pal(i), sA * .22, .3, sA * .1, sA * .09)
                    c.surge(4, t, fim, some, x + w / 2, yy, c.A, sA, c.branco, c.pal(i), sA * .22, .3, sA * .1)
                    x += w + esp
            if hl:
                y = topo + len(linhas) * passo + vao + alt
                t = ch["start"] if c.parada or hl[0] == I[0] else min(max(c.ws[hl[0]]["s"], ch["start"]), fim - .1)
                yy = c.linha(c.B, y, sB)
                c.surge(3, t, fim, some, x0 + wB / 2, yy, c.B, sB, c.acc, txt, alt * .16, .5, alt * .13)
            c.caixa(ci, x0 if hl else c.px - maior / 2, topo, x0 + bloco if hl else c.px + maior / 2, topo + len(linhas) * passo + (vao + alt if hl else 0) + sA * .1)
        else:
            tx = " ".join(c.pal(i) for i in range(ch["a"], ch["b"]))
            w = c.larg(tx, c.A, sA)
            y = topo + len(linhas) * passo + vao + alt + sA * .58
            x = c.px if ci % 2 else max(x0 + w / 2, x0 + bloco - w / 2)
            c.surge(4, ch["start"], fim, some, x, c.linha(c.A, y, sA), c.A, sA, c.branco, tx, sA * .22, .3, sA * .1)
            c.caixa(ci, x - w / 2, y - sA * .5, x + w / 2, y + sA * .2)
    return c.ev, []


def contorno(c, only):
    fundo = []
    span = c.largura(c.W * ((.84 if c.vert else .56) * max(.3, c.k)))
    emb = .82
    for ci in sorted(only):
        ch, x0, x1, hh = c.chunks[ci], c.px, c.px, 0
        I, fim = list(range(ch["a"], ch["b"])), c.fim(ci)
        for n, i in enumerate(I):
            t0 = c.ws[i]["s"] if n else ch["start"]
            t1 = c.ws[I[n + 1]]["s"] if n + 1 < len(I) else fim
            if t1 - t0 < .05:
                continue
            ln = c.B if c.ws[i].get("hl") else c.A
            tx = c.pal(i, " .,;:…\"“”'‘’()")
            if not c.o["upper"] and (i == 0 or c.L.SENT_END.search(c.ws[i - 1]["w"])):
                tx = tx[:1].lower() + tx[1:]
            s = min(span / max(.01, c.larg(tx, ln, 1)), c.ref * .33 / emb * max(.3, c.k)) * (c.kb if c.ws[i].get("hl") else 1)
            s = min(s, c.folga / max(.01, c.larg(tx, ln, 1)))
            w = c.larg(tx, ln, s)
            cor = c.acc if c.ws[i].get("hl") else c.branco
            c.poe(1, t0, t1, c.px, c.py, c.px, c.py, ln, s, cor, tx, "\\bord%.2f\\3c%s&" % (c.ref * .0016, c.L.hex_tag(cor)), fundo)
            c.poe(2, t0, t1, c.px, c.py, c.px, c.py, ln, s, cor, tx, "\\1a&HFF&\\bord%.2f\\3c%s&" % (max(1.2, c.ref * .0028), c.L.hex_tag(cor)))
            x0, x1, hh = min(x0, c.px - w / 2), max(x1, c.px + w / 2), max(hh, s * .42)
        c.caixa(ci, x0, c.py - hh, x1, c.py + hh)
    return c.ev, fundo
