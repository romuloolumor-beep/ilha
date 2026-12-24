# -*- coding: utf-8 -*-
"""Modelo de legenda "Cinema", feito a partir de um vídeo de referência: letra pesada bem junta, palavras que
entram na hora da fala com borrão de movimento, ora espalhadas pela largura, ora empilhadas, destaque grande vermelho
por baixo do branco, bloco encolhendo devagar e saída no corte."""
import re

MODELO = {"id": "cinema", "pack": "ilha", "nome": "Cinema", "desc": "Palavras se espalham e empilham na hora da fala, destaque vermelho grande",
          "layout": "cinema", "anim": "none", "out": "none", "accent": "#E60000", "max_words": 6, "pos_v": 67, "pos_h": 52}


def grupos(ws, flags, a, b, STOP):
    """Junta palavrinhas de ligação com a seguinte; o destaque fica sempre sozinho."""
    out, cur, cheio = [], [], False
    for i in range(a, b):
        w = re.sub(r"[^\w]", "", ws[i]["w"].lower())
        if cur and (ws[i].get("nl") or cheio or flags[i] != flags[cur[-1]] or len(cur) >= 3):
            out.append(cur)
            cur, cheio = [], False
        cur.append(i)
        cheio = not flags[i] and w not in STOP
    if cur and out and not cheio and not flags[cur[0]] and not flags[out[-1][0]] and len(cur) < 3 and not ws[cur[0]].get("nl"):
        out[-1] += cur                                              # "no", "os" sobrando no fim ficam com a anterior
    elif cur:
        out.append(cur)
    return out


def monta(L, ws, chunks, flags, o, W, H, offset, t_from, t_to, only, boxes, parada):
    ref, vert = min(W, H), L.is_vertical(W, H)
    k = float(o["sizePct"] or 100) / 100
    try:
        kb = max(.5, min(2.4, float(o.get("hlScale") or 100) / 100))
    except (TypeError, ValueError):
        kb = 1.0
    d = L.tpl_defaults(o["tpl"], W, H)
    py = H * float(o["posPct"] if o["posPct"] is not None else d["posPct"]) / 100
    px = W * max(2.0, min(98.0, float(o["posX"] if o.get("posX") is not None else 50))) / 100
    folga = 2 * min(px, W - px) - W * .04
    span = min(W * (.88 if vert else .74) * max(1, k), folga)
    if o.get("boxW"):
        span = min(W * float(o["boxW"]) / 100, folga)
    span = max(span, W * .2)
    branco, acc = o["color"] or "#FFFFFF", o["accent"] or d["accent"]
    A = dict(L.TPL["cinema"]["A"])
    B = dict(L.TPL["cinema"]["B"])
    if L.font_name(o.get("font")):
        A.update(font=L.font_name(o["font"]), b=1, i=0, fsp=-.03)
        B.update(font=A["font"], b=1, i=0, fsp=-.03)
    if L.font_name(o.get("hlFont")):
        B.update(font=L.font_name(o["hlFont"]), b=0, i=1, fsp=0)

    def alt(line):
        return (L._metrics().get(L.FONT_FILES.get((line["font"], int(line["b"]), int(line["i"])), "")) or {}).get("em", .83)
    ema, emb = alt(A), alt(B)
    saida = o.get("out") or "auto"
    ms_fim = int(o["outMs"]) if o.get("outMs") else 160
    entra = not parada and o.get("anim") != "none"
    ev = []

    def texto(g):
        t = []
        for i in g:
            x = ws[i]["w"].strip(" .,;:!?…\"“”'‘’()") or ws[i]["w"]
            if o["upper"]:
                x = x.upper()
            elif i == 0 or L.SENT_END.search(ws[i - 1]["w"]):
                x = x[:1].lower() + x[1:]
            t.append(L.esc(x))
        return " ".join(t)

    for ci in sorted(only):
        ch = chunks[ci]
        ini = ch["start"]
        fim = L.vis_end(ch, chunks[ci + 1]["start"] if ci + 1 < len(chunks) else None)
        G = []
        for n, g in enumerate(grupos(ws, flags, ch["a"], ch["b"], L.STOP)):
            hl = bool(flags[g[0]])
            line, em = (B, emb) if hl else (A, ema)
            t0 = ini if parada or not n else min(max(ws[g[0]]["s"], ini), max(ini, fim - .12))
            G.append({"txt": texto(g), "hl": hl, "line": line, "em": em, "t": t0})
        tem = any(g["hl"] for g in G)
        par = ci % 2
        tam = ref * (.1 if vert else .09) * k                     # altura da letra da frase (em)

        def mede(g, s, lim):
            g["s"] = s / g["em"]
            g["w"] = L.text_width(g["txt"], g["line"], g["s"])
            if g["w"] > lim:
                g["s"] *= lim / g["w"]
                g["w"] = lim

        def pilha(gs, cx, cy, lim, grande):
            """Linhas coladas; o branco fica um pouco à esquerda do centro do destaque."""
            for g in gs:
                mede(g, tam * (grande * kb if g["hl"] else 1), lim)
            y, ys = 0, []
            for n, g in enumerate(gs):
                e = g["s"] * g["em"]
                if n:
                    f = gs[n - 1]["s"] * gs[n - 1]["em"]
                    y += (f + e) / 2 * (.80 if g["hl"] == gs[n - 1]["hl"] else .70)
                ys.append(y)
            m = (ys[0] + ys[-1]) / 2
            wh = max([g["w"] for g in gs if g["hl"]] or [0])
            bl = max([g["w"] for g in gs if not g["hl"]] or [0])
            desl = -max(0, wh - bl) * .24
            for n, (g, yy) in enumerate(zip(gs, ys)):
                g["x"] = cx + (0 if g["hl"] else desl + (n % 3 - 1) * tam * .13 * (len(gs) > 2))
                g["y"] = cy + yy - m

        encolhe, jeito = .955, "sobe" if par else "desce"
        if tem and not vert and len(G) >= 4 and G[-1]["hl"]:
            pilha(G[:-2], px - span * .30, py, span * .44, 1.2)
            pilha(G[-2:], px + span * .30, py + tam * .25, span * .42, 1.25)
        elif tem or len(G) == 1:
            corte = tem and not par                                  # palavras secas e zoom para fora
            pilha(G, px, py, span, 2.5 if corte else 1.65)
            if corte:
                encolhe, jeito = .86, "corte"
        else:
            for g in G:
                mede(g, tam, span)
            fol = W * .035
            fileiras = [G] if sum(g["w"] for g in G) + fol * (len(G) - 1) <= span else [G[:(len(G) + 1) // 2], G[(len(G) + 1) // 2:]]
            for r, fl in enumerate(fileiras):
                tot = sum(g["w"] for g in fl)
                if tot + fol * (len(fl) - 1) > span:
                    q = (span - fol * (len(fl) - 1)) / tot
                    for g in fl:
                        g["s"], g["w"] = g["s"] * q, g["w"] * q
                    tot *= q
                vao = min((span - tot) / max(1, len(fl) - 1), W * (.2 if vert else .16))
                larg = tot + vao * (len(fl) - 1)
                x = px - larg / 2 if len(fileiras) == 1 else (px - span / 2 if r == 0 else px + span / 2 - larg)
                for n, g in enumerate(fl):
                    g["x"] = x + g["w"] / 2
                    g["y"] = py + (r - (len(fileiras) - 1) / 2) * tam * 1.15 + (.10, -.06, -.22, -.12)[n % 4] * tam * (len(fl) > 1)
                    x += g["w"] + vao
        x0, x1 = min(g["x"] - g["w"] / 2 for g in G), max(g["x"] + g["w"] / 2 for g in G)
        y0, y1 = min(g["y"] - g["s"] * .5 for g in G), max(g["y"] + g["s"] * .5 for g in G)
        dy = max(0, H * .02 - y0) - max(0, y1 - H * .98)             # não sai da tela
        mx, my = (x0 + x1) / 2, (y0 + y1) / 2 + dy
        if boxes is not None:
            boxes[ci] = {"r": [x0, y0 + dy, x1, y1 + dy], "a": ch["a"], "b": ch["b"], "s": ini, "e": fim, "posX": px / W * 100,
                         "posPct": py / H * 100, "sizePct": k * 100}
        if not entra:
            encolhe = 1

        def onde(g, t):
            z = 1 - (1 - encolhe) * (t - ini) / max(.01, fim - ini)
            return mx + (g["x"] - mx) * z, my + (g["y"] + dy - my) * z, z * 100

        def fala(camada, t0, t1, p0, p1, g, cor, extra, borda=True):
            s, e = t0 - offset, t1 - offset
            if e - s < .005 or e <= 0 or (t_from is not None and t1 < t_from) or (t_to is not None and t0 > t_to):
                return
            ln = g["line"]
            ev.append("Dialogue: %d,%s,%s,Base,,0,0,0,,{\\an5\\move(%.2f,%.2f,%.2f,%.2f)\\fn%s\\b%d\\i%d\\fs%.1f\\fsp%.2f\\fscx%.2f\\fscy%.2f"
                      "\\t(\\fscx%.2f\\fscy%.2f)\\shad0\\bord%.2f\\1c%s&\\3c%s&%s}%s" % (
                          camada, L.ass_time(s), L.ass_time(e), p0[0], p0[1], p1[0], p1[1], ln["font"], ln["b"], ln["i"], g["s"], ln.get("fsp", 0) * g["s"],
                          p0[2], p0[2], p1[2], p1[2], g["s"] * ln.get("gordo", 0) if borda else 0, L.hex_tag(cor), L.hex_tag(cor), extra, g["txt"]))

        for g in G:
            cor = acc if g["hl"] else branco
            camada = 2 if g["hl"] else 4
            t, dur = g["t"], 0
            if entra and jeito != "corte":
                dur = min(.40, (fim - g["t"]) * .6)
            N = 12
            dist = H * .045 * (1 if jeito == "sobe" else -1)
            for n in range(N if dur > .05 else 0):
                u0, u1 = n / N, (n + 1) / N
                t0, t1 = round(g["t"] + dur * u0, 2), round(g["t"] + dur * u1, 2)
                if t1 <= offset or t1 <= t0:
                    continue
                o0, o1 = dist * (1 - u0) ** 3, dist * (1 - u1) ** 3
                a, b = onde(g, t0), onde(g, t1)
                op = min(1, (u0 + .06) / .5)
                rastro = abs(o1 - o0) * 1.1
                m = 5 if rastro > ref * .004 else 1
                op1 = 1 - (1 - min(.97, op)) ** (1 / m) if m > 1 else op
                for c in range(m):
                    q = (c / (m - 1) - .5) * rastro if m > 1 else 0
                    fala(camada, t0, t1, (a[0], a[1] + o0 + q, a[2]), (b[0], b[1] + o1 + q, b[2]), g, cor,
                         "\\alpha&H%02X&\\blur%.1f" % (round(255 * (1 - op1)), ref * .0012 * m))
                t = t1
            t = max(t, offset if offset < fim else t)
            d_ms = int((fim - t) * 1000)
            x = ""
            if entra and saida == "blur":
                x = "\\t(%d,%d,\\blur12\\alpha&HFF&)" % (max(0, d_ms - ms_fim), d_ms)
            elif entra and saida not in ("auto", "none"):
                x = "\\fad(0,%d)" % min(ms_fim, d_ms)
            fala(camada, t, fim, onde(g, t), onde(g, fim), g, cor, x + "\\blur%.1f" % (ref * .0006))
            if o.get("shadow", True):
                a, b = onde(g, t), onde(g, fim)
                fala(camada - 1, t, fim, (a[0], a[1] + tam * .03, a[2]), (b[0], b[1] + tam * .03, b[2]), g, "#000000",
                     "\\alpha&H96&\\blur%.1f" % (tam * .12) + ("\\fad(120,%d)" % (ms_fim if x else 0) if dur and t > g["t"] else ""))
    return ev
