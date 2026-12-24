# -*- coding: utf-8 -*-
"""Aba Cortar: transcreve, escolhe sozinha o que sai (repetições, erros, pausas) e monta o vídeo só com a parte boa.
Usa o transcritor embutido na Ilha (leg/). O vídeo original nunca é alterado."""
import base64, bisect, glob, hashlib, json, os, re, shutil, subprocess, sys, tempfile, threading, unicodedata
from fractions import Fraction

import legenda
import cor as K
import montar

PASTA = os.path.join(os.environ.get("KIT_SUP") or os.path.expanduser("~/Library/Application Support/Ilha"), "corte")
RITMO = {"calmo": (.85, .5), "natural": (.5, .28), "rapido": (.28, .14)}     # pausa máxima, quanto sobra dela
P = None                      # projeto aberto
TRAVA = threading.RLock()
TRAVA_Q = threading.Lock()


# ------------------------------------------------------------ decidir o que sai
def norm(w):
    t = unicodedata.normalize("NFD", w.lower())
    return re.sub(r"[^\w]", "", "".join(c for c in t if not unicodedata.combining(c)))


def igual(a, b):
    if a == b:
        return True
    if min(len(a), len(b)) < 4 or abs(len(a) - len(b)) > 2:
        return False
    if a.startswith(b) or b.startswith(a):
        return True
    d = list(range(len(b) + 1))                                     # distância de uma letra
    for i, x in enumerate(a):
        e = [i + 1]
        for j, y in enumerate(b):
            e.append(min(d[j] + (x != y), d[j + 1] + 1, e[j] + 1))
        d = e
    return d[-1] <= (1 if len(a) < 8 else 2)


def comum(a, b):
    """Quantas palavras de a aparecem em b, na mesma ordem."""
    d = [0] * (len(b) + 1)
    for x in a:
        ant = 0
        for j, y in enumerate(b):
            t = d[j + 1]
            d[j + 1] = ant + 1 if igual(x, y) else max(d[j + 1], d[j])
            ant = t
    return d[-1]


ENCHE = re.compile(r"(h+u*m+|u+h+m+|u{2,}m+|h+[aã]+n*|[aã]{2,}h*|a+h*[nm]+|e{3,}|é{2,}h*|é+h+|uh+|eh+)")
AVISO = re.compile(r"(ai |nao |opa |desculpa |perai |pera |calma |gente |tá |ta )*"
                   r"(errei( de novo| tudo)?|me perdi|me embolei|me enrolei|travei|vou repetir( de novo)?|deixa eu (repetir|falar|comecar)( de novo| essa parte| isso)*|"
                   r"(vou|vamos) (comecar|falar|fazer|gravar) de novo|(vou )?(recomecar|refazer)|comecando de novo|corta( ai| essa)*|de novo|outra vez|mais uma( vez)?|"
                   r"calma( ai)?|perai|pera( ai)?|espera( ai)?|esqueci( a fala| o texto| tudo)?|desculpa|opa|nao calma|ficou ruim|nao ficou bom|"
                   r"como e que (era|e)( mesmo)?)( de novo| calma| vou repetir| essa parte)*")
ENFASE = set("muito muita muitos muitas bem nao sim bom boa mais nunca sempre tao super so vai vem ja oi ei la olha lindo linda".split())


def avisa(toks):
    return bool(toks) and len(toks) <= 9 and bool(AVISO.fullmatch(" ".join(toks)))


def frases(ws):
    """Divide em frases: pontuação, pausa ou aviso no meio ("não, calma, são três…")."""
    out, ini = [], 0
    for i, w in enumerate(ws):
        fim = i == len(ws) - 1
        if w.get("mudo") or not fim and ws[i + 1].get("mudo"):
            out.append([ini, i + 1])
            ini = i + 1
            continue
        if not fim and ws[i + 1]["s"] - w["e"] < .6 and not re.search(r"[.!?…]$", w["w"]):
            if not (w["w"].endswith(",") and i > ini and avisa([norm(x["w"]) for x in ws[ini:i + 1]])):
                continue
        out.append([ini, i + 1])
        ini = i + 1
    return out


def decidir(ws):
    """(motivo por palavra ou None, índices de frases em dúvida, frases)"""
    n, U = len(ws), frases(ws)
    tk = ["" if w.get("mudo") else norm(w["w"]) for w in ws]
    sai = [None] * n
    for i, w in enumerate(ws):
        if w.get("mudo"):
            sai[i] = "som"
        elif ENCHE.fullmatch(re.sub(r"[^\w]", "", w["w"].lower())):
            sai[i] = "hesitou"
    limpo = lambda a, b: [tk[k] for k in range(a, b) if not sai[k] and tk[k]]
    aviso = [avisa(limpo(a, b)) for a, b in U]
    folga = [(ws[b]["s"] - ws[b - 1]["e"]) if b < n else 9 for a, b in U]
    solta = [not re.search(r"[^.][.!?]$", ws[b - 1]["w"]) for a, b in U]
    T = [limpo(a, b) for a, b in U]

    def inicio(A, B):
        return bool(A and B) and igual(A[0], B[0]) and (len(A) < 2 or len(B) > 1 and igual(A[1], B[1]))

    par, lista = [None] * len(U), set()
    for i, A in enumerate(T):
        if not A or aviso[i]:
            continue
        for j in range(i + 1, min(len(U), i + 12)):
            if ws[U[j][0]]["s"] - ws[U[i][1] - 1]["e"] > 75:
                break
            B = limpo(U[j][0], min(n, U[j][0] + len(A) + 7))
            if aviso[j] or not inicio(A, B):
                continue
            c = comum(A, B) / len(A)
            errou = solta[i] or (i + 1 < len(U) and aviso[i + 1])
            perto = j - i <= 2
            if len(A) <= 2:
                ok = c == 1 and j == i + 1 and (solta[i] or len(T[j]) > len(A))
            elif c >= .85:
                ok = True
            elif c >= .7:                                           # "você que quer casar. Você que quer…" não é erro
                ok = errou or folga[i] >= .6 or len(A) >= 8
            else:
                ok = c >= .5 and errou and perto and (folga[i] >= .5 or aviso[i + 1])
            if ok and not errou and len(A) > 2 and not any(igual(A[-1], x) for x in B) and not (len(A) >= 5 and len(T[j]) >= len(A) + 2):
                lista.add(i)                                        # "a suíte tem closet. A suíte tem sacada." pode ser de propósito
                ok = False
            if ok:
                par[i] = j
                break
    lista = {i for i in lista if par[i] is None}
    duvida = set(lista)
    for i, (a, b) in enumerate(U):
        mot = None
        if aviso[i]:
            mot = "aviso"
        elif par[i] is not None:
            # o que foi dito entre as duas tomadas também voltou a ser dito? senão, cortar aqui bagunçaria a ordem
            meio = [k for k in range(i + 1, par[i]) if not aviso[k] and par[k] is None and T[k] and k not in par[:i]
                    and comum(T[k], T[i]) < .8 * len(T[k])]
            if meio:
                duvida.add(i)
            else:
                mot = "errou" if solta[i] or (i + 1 < len(U) and aviso[i + 1]) else "repetiu"
        elif i and solta[i] and len(T[i]) >= 2 and folga[i] >= .5:
            # recomeçou uma frase que já estava boa e desistiu
            for k in range(i - 1, max(-1, i - 4), -1):
                if not aviso[k] and len(T[k]) > len(T[i]) and inicio(T[i], T[k]) and comum(T[i], T[k]) >= .9 * len(T[i]):
                    mot = "incompleta"
                    break
        if mot:
            for k in range(a, b):
                sai[k] = mot
    # dentro da frase: gaguejo ("a gente a gente") e recomeço depois de uma travada curta
    for a, b in U:
        ix = [k for k in range(a, b) if not sai[k] and tk[k]]
        p = 0
        while p < len(ix):
            for q in range(min(12, (len(ix) - p) // 2), 0, -1):
                A, B = [tk[k] for k in ix[p:p + q]], [tk[k] for k in ix[p + q:p + 2 * q]]
                if A == B and (q > 1 or (A[0] not in ENFASE and not A[0].isdigit() and len(A[0]) <= 4)):
                    break
            else:
                q = 0
                for r in range(3, min(14, len(ix) - p - 2)):
                    v = ix[p + r]
                    if ws[v]["s"] - ws[ix[p + r - 1]]["e"] < .35:
                        continue
                    A, B = [tk[k] for k in ix[p:p + r]], [tk[k] for k in ix[p + r:p + 2 * r + 4]]
                    if inicio(A, B) and comum(A, B) >= .7 * r:
                        q = r
                        break
            if q:
                for k in range(ix[p], ix[p + q]):
                    sai[k] = sai[k] or "gaguejou"
                p += q
            else:
                p += 1
    return sai, duvida, U


# ------------------------------------------------------------ som: onde a voz começa e para de verdade
def envelope(wav):
    import numpy as np
    d = np.fromfile(wav, "<i2", offset=44).astype("f4") / 32768
    d = d[:len(d) // 160 * 160].reshape(-1, 160)                    # 10 ms
    db = 20 * np.log10(np.sqrt((d * d).mean(1)) + 1e-5)
    db = np.convolve(np.pad(db, 1, "edge"), [.25, .5, .25], "valid")
    lo, hi = np.percentile(db, 8), np.percentile(db, 92)
    return db, float(lo + max(5, .3 * (hi - lo)))


def ilhas(db, lim):
    """Trechos com som: [(início, fim)], juntando buracos de até 120 ms."""
    out, ini = [], None
    for i, x in enumerate(list(db > lim) + [False]):
        if x and ini is None:
            ini = i
        elif not x and ini is not None:
            if out and ini - out[-1][1] <= 12:
                out[-1][1] = i
            else:
                out.append([ini, i])
            ini = None
    return [(a / 100, b / 100) for a, b in out if b - a >= 4]


def falas(il):
    """Junta os trechos de som em falas (pausa de 0,4 s ou mais separa)."""
    g = []
    for a, b in il:
        if g and a - g[-1][1] < .4:
            g[-1][1] = b
        else:
            g.append([a, b])
    return g


def peso(w):
    t = norm(w)
    return .07 + sum(.3 if c.isdigit() else .062 for c in t)


def encaixa(ws, il, db, lim):
    """O transcritor acerta o texto, mas joga palavras da beira da pausa para o lado errado. Divide a sequência de
    palavras entre as falas (trechos de som) comparando duração, tempo e pontuação, e guarda o som sem palavra."""
    g, n = falas(il), len(ws)
    if not g:
        return ws
    pre = [0]
    for w in ws:
        pre.append(pre[-1] + peso(w["w"]))
    ritmo = max(.6, min(1.6, sum(b - a for a, b in g) / pre[-1]))
    meio = [(w["s"] + w["e"]) / 2 for w in ws]
    import math

    def quebra(i):                                                  # custo de a pausa cair antes da palavra i
        if i in (0, n) or re.search(r"[.!?…]$", ws[i - 1]["w"]):
            return 0
        return .3 if ws[i - 1]["w"][-1] in ",;:" else 1.3
    antes = {0: (0, None)}
    volta = []
    for a, b in g:
        lo, hi = bisect.bisect_left(meio, a - 4), bisect.bisect_right(meio, b + 4)
        novo = {}
        for i, (c0, _) in antes.items():
            def poe(j, c):
                if j not in novo or c < novo[j][0]:
                    novo[j] = (c, i)
            poe(i, c0 + min(3, .5 + 1.2 * (b - a)))                 # fala sem nenhuma palavra
            c = c0
            for j in range(i + 1, min(n, max(hi, i + 1)) + 1):
                d = max(a - meio[j - 1], meio[j - 1] - b, 0)
                c += min(.8, d * .45)
                if c > c0 + 14:
                    break
                r = (pre[j] - pre[i]) * ritmo / (b - a)
                poe(j, c + 1.6 * abs(math.log(r)) + quebra(j))
        melhor = min(c for c, _ in novo.values())
        novo = dict(sorted(((k, v) for k, v in novo.items() if v[0] < melhor + 16), key=lambda x: x[1][0])[:60])
        volta.append(novo)
        antes = novo
    fim = min(antes, key=lambda j: antes[j][0] + 1.0 * (n - j))     # idealmente todas as palavras usadas
    cortes = [fim]
    for t in reversed(volta):
        cortes.append(t[cortes[-1]][1])
    cortes.reverse()
    out = []
    topo = lim + .45 * (float(max(db)) - lim)
    for (a, b), i, j in zip(g, cortes, cortes[1:]):
        if i == j:
            if b - a >= .5 and max(db[int(a * 100):int(b * 100)]) > topo:
                out.append({"w": "(som sem palavra)", "s": a, "e": b, "mudo": 1})
            continue
        bloco = [dict(w) for w in ws[i:j]]
        fora = any(w["s"] < a - .25 or w["e"] > b + .35 or w["e"] - w["s"] > .45 + 2.2 * peso(w["w"]) for w in bloco)
        if fora:                                                    # reparte a fala pelo tamanho das palavras
            t, k = a, (b - a) / (pre[j] - pre[i])
            for w in bloco:
                w["s"], w["e"] = t, t + peso(w["w"]) * k
                t = w["e"]
        else:
            for w in bloco:
                w["s"], w["e"] = min(max(w["s"], a), b - .04), max(min(w["e"], b), a + .04)
        bloco[0]["s"], bloco[-1]["e"] = a, b
        out += bloco
    out += [dict(w) for w in ws[fim:]]
    for x, y in zip(out, out[1:]):
        y["s"] = max(y["s"], x["s"])
        x["e"] = max(x["s"] + .04, min(x["e"], y["s"]))
    return out


# ------------------------------------------------------------ o que a imagem mostra
def rosto(ff, video):
    """Posição do rosto 8 vezes por segundo, ou None se não der para ver (o corte segue só pelo som)."""
    if os.environ.get("KIT_ROSTO"):
        with open(os.environ["KIT_ROSTO"]) as f:
            return json.load(f)
    if sys.platform != "darwin":
        return None
    d = tempfile.mkdtemp(prefix="ilha_rosto_")
    try:
        sai = os.path.join(d, "r.json")
        r = subprocess.run([sys.executable, os.path.join(os.path.dirname(os.path.abspath(__file__)), "rosto.py"), ff, video, "8", sai],
                           capture_output=True, text=True, timeout=900)
        if r.returncode:
            print("rosto:", r.returncode, r.stderr[-400:], flush=True)
            return None
        with open(sai) as f:
            return json.load(f)
    except Exception as e:  # noqa
        print("rosto:", e, flush=True)
        return None
    finally:
        shutil.rmtree(d, ignore_errors=True)


def ausente(r, ws):
    """Momentos [início, fim] em que a pessoa baixa a cabeça, vira o rosto ou sai do quadro, comparando com a pose normal dela."""
    if not r:
        return None
    ini, fala = [w["s"] for w in ws], []
    for q in r:
        k = bisect.bisect_right(ini, q[0]) - 1
        if k >= 0 and q[0] < ws[k]["e"] and not ws[k].get("mudo"):
            fala.append(q)
    bons = [q for q in fala if len(q) > 1]
    if len(bons) < 12 or len(bons) < .5 * len(fala):
        return None                                                 # não é uma pessoa falando para a câmera
    meio = lambda v: sorted(v)[len(v) // 2]
    base = [meio([q[k] or 0 for q in bons]) for k in range(1, 7)]
    cx, cy, alt, pit, yaw = base[0] + base[2] / 2, base[1] + base[3] / 2, base[3], base[4], base[5]
    passo = r[1][0] - r[0][0] if len(r) > 1 else .125
    mau = []
    for q in r:
        m = len(q) < 2
        if not m:
            m = (abs(q[1] + q[3] / 2 - cx) > max(.30, base[2] * .75) or abs(q[2] + q[4] / 2 - cy) > alt * .55 or not .6 < q[4] / alt < 1.6
                 or (q[5] is not None and q[5] - pit > .24) or (q[6] is not None and abs(q[6] - yaw) > .38))
        mau.append(m)
    out = []
    for i, m in enumerate(mau):
        a, b = r[i][0] - passo / 2, r[i][0] + passo / 2
        if m:
            if out and a - out[-1][1] <= .3:
                out[-1][1] = b
            else:
                out.append([a, b])
    return [[round(a, 3), round(b, 3)] for a, b in out if b - a >= .2]


def afina(tr):
    """Tira dos trechos os momentos sem o rosto em que não há voz de verdade (barulho de se mexer não conta)."""
    import numpy as np
    db, fps, out = np.array(P["db"], "f4"), float(P["fps"]), []
    for f, g in tr:
        s, e = f / fps, g / fps
        maus = [(max(s, a), min(e, b)) for a, b in P["fora"] if b > s and a < e]
        seg = db[int(s * 100):int(e * 100)]
        if not maus or len(seg) < 20:
            out.append([f, g])
            continue
        alto = max(P["lim"], float(np.percentile(seg, 85)) - 13)
        voz, ini = [], None
        for i, x in enumerate(list(seg > alto) + [False]):
            if x and ini is None:
                ini = i
            elif not x and ini is not None:
                if voz and s + ini / 100 - voz[-1][1] < .16:
                    voz[-1][1] = s + i / 100
                else:
                    voz.append([s + ini / 100, s + i / 100])
                ini = None
        voz = [v for v in voz if v[1] - v[0] >= .05 and not any(v[0] >= a and v[1] <= b and v[1] - v[0] < .35 for a, b in maus)]
        tira = []
        for a, b in maus:
            livres, p = [], a
            for x, y in voz:
                if y + .02 <= a or x - .08 >= b:
                    continue
                if x - .08 > p:
                    livres.append((p, x - .08))
                p = max(p, y + .02)
            if p < b:
                livres.append((p, b))
            tira += [(x, y) for x, y in livres if y - x >= (.06 if x <= s + .01 or y >= e - .01 else .3)]
        p, peda = s, []
        for a, b in tira + [(e, e)]:
            if a > p:
                peda.append((p, a))
            p = max(p, b)
        for a, b in peda:
            if b - a >= .2 and any(y > a and x < b for x, y in voz):
                out.append([max(f, int(round(a * fps))), min(g, int(round(b * fps)))])
    return [x for x in out if x[1] - x[0] >= 2]


# ------------------------------------------------------------ corte à mão (tesoura e bordas na linha do tempo)
def menos(lista, a, b):
    """Tira [a, b) de uma lista de faixas."""
    out = []
    for x, y in lista:
        if x < min(y, a):
            out.append([x, min(y, a)])
        if max(x, b) < y:
            out.append([max(x, b), y])
    return out


def mais(lista, a, b):
    """Junta [a, b) a uma lista de faixas, unindo as que se encostam."""
    out = []
    for x, y in sorted([list(i) for i in lista] + [[a, b]]):
        if out and x <= out[-1][1]:
            out[-1][1] = max(out[-1][1], y)
        else:
            out.append([x, y])
    return out


def mao_nova():
    return {"tira": [], "poe": [], "div": []}


def vale():
    """Para cada palavra: ela está no vídeo final? A tesoura e as bordas valem mais que a escolha por palavra."""
    fps, m = float(P["fps"]), P["mao"]

    def parte(w, fx):
        a, b = w["s"] * fps, max(w["e"] * fps, w["s"] * fps + 1)
        return sum(max(0, min(b, y) - max(a, x)) for x, y in fx) / (b - a)
    return [parte(w, m["poe"]) >= .6 if s else parte(w, m["tira"]) < .6 for w, s in zip(P["ws"], P["sai"])]


def trechos():
    """Pedaços do original que ficam, em quadros, já com o que foi cortado ou puxado à mão."""
    tr = automatico()
    for a, b in P["mao"]["poe"]:
        tr = mais(tr, a, b)
    for a, b in P["mao"]["tira"]:
        tr = menos(tr, a, b)
    return [x for x in tr if x[1] - x[0] >= 2]


def automatico():
    """Pedaços que ficam pela escolha das falas: [(primeiro, depois do último)]"""
    ws, il, fps = P["ws"], P["il"], P["fps"]
    mx, sobra = RITMO[P["ritmo"]]
    ini = [a for a, _ in il]
    grupos, at = [], None
    for i, w in enumerate(ws):
        if P["sai"][i]:
            at = None
            continue
        if at and w["s"] - ws[at[1]]["e"] <= mx:
            at[1] = i
        else:
            at = [i, i]
            grupos.append(at)
    out = []
    for a, b in grupos:
        s, e = ws[a]["s"], ws[b]["e"]
        ant = ws[a - 1]["e"] if a else 0
        dep = ws[b + 1]["s"] if b + 1 < len(ws) else P["dur"]
        k = bisect.bisect_right(ini, s + .03) - 1                   # começo real do som
        if k >= 0 and il[k][1] > s - .02 and s - .35 <= il[k][0]:
            s = max(min(s, il[k][0]), ant if a else 0)
        k = bisect.bisect_right(ini, e) - 1                         # rabicho da última palavra
        if k >= 0 and il[k][1] > e and il[k][1] - e <= .45:
            e = min(il[k][1], dep)
        s0 = max([x[1] for x in il if x[1] <= s + .001] or [0])     # só usa a folga se ali for silêncio
        e0 = min([x[0] for x in il if x[0] >= e - .001] or [P["dur"]])
        s, e = max(s - .4 * sobra, min(s, s0), 0), min(e + .6 * sobra, max(e, e0), P["dur"])
        f, g = int(s * fps), min(P["quadros"], int(-(-e * fps // 1)))
        if out and f < out[-1][1]:
            f = out[-1][1]
        if g - f < 2:
            continue
        if out and f - out[-1][1] <= 2:
            out[-1][1] = g
        else:
            out.append([f, g])
    return afina(out) if P.get("fora") and P.get("olha", True) else out


def pontes(tr):
    """Quantos quadros antes do fim a imagem já passa para o trecho seguinte, com a voz terminando por cima:
    esconde a cabeça baixando enquanto a pessoa ainda acaba a palavra."""
    out, fps = [0] * len(tr), float(P["fps"])
    if not P.get("fora") or not P.get("olha", True):
        return out
    borda = {q for f in (P["mao"]["tira"], P["mao"]["poe"]) for x in f for q in x}
    for k in range(len(tr) - 1):
        (a, b), (c, d) = tr[k], tr[k + 1]
        if b in borda or c in borda:                                # borda posta à mão: vale o quadro exato
            continue
        for x, y in P["fora"]:
            if x - .2 < b / fps <= y + .05:
                n = min(b - int((x - .2) * fps), int(.6 * fps), c - b, (b - a) // 2, (d - c) // 2)
                if n >= 2 and not any(p < c / fps and q > (c - n) / fps for p, q in P["fora"]):
                    out[k] = n
    return out


# ------------------------------------------------------------ projeto
def estado():
    with TRAVA:
        if not P:
            return {"video": None}
        ws, val = P["ws"], vale()
        linhas = []
        for n, (a, b) in enumerate(P["frases"]):
            ped = []
            for i in range(a, b):
                fica, m = val[i], P["auto"][i]
                if ped and ped[-1]["fica"] == fica and ped[-1]["m"] == m:
                    ped[-1]["b"], ped[-1]["e"] = i + 1, ws[i]["e"]
                    ped[-1]["t"] += " " + ws[i]["w"]
                else:
                    ped.append({"a": i, "b": i + 1, "t": ws[i]["w"], "fica": fica, "m": m, "s": ws[i]["s"], "e": ws[i]["e"]})
            linhas.append({"s": ws[a]["s"], "e": ws[b - 1]["e"], "p": ped, "duvida": n in P["duvida"],
                           "rosto": sum(max(0, min(ws[b - 1]["e"], y) - max(ws[a]["s"], x)) for x, y in P.get("fora") or []) > .8})
        tr = trechos()
        fps = float(P["fps"])
        return {"video": {"name": os.path.basename(P["path"]), "path": P["path"], "w": P["w"], "h": P["h"]}, "id": P["id"],
                "linhas": linhas, "trechos": [[a / fps, b / fps, n / fps] for (a, b), n in zip(tr, pontes(tr))], "dur": P["dur"],
                "cor": P["cor"], "hdr": K.eh_hlg(P["v"]), "nova": sum(b - a for a, b in tr) / fps, "ritmo": P["ritmo"], "zoom": P["zoom"],
                "olha": None if P.get("fora") is None else bool(P.get("olha", True)),
                "div": [x / fps for x in P["mao"]["div"]], "volta": bool(P.get("voltas")), "filme": filme(P), "mus": P["mus"], "arq": P.get("arq"),
                "mexeu": any(P["mao"].values()) or [bool(x) for x in P["sai"]] != [bool(x) for x in P["auto"]]}


def dados():
    """O que precisa ser guardado para o trabalho voltar igual."""
    d = {k: P[k] for k in ("path", "ws", "il", "ritmo", "zoom", "sai", "auto", "frases", "db", "lim", "fora", "olha", "cor", "mao", "mus", "arq", "aba", "leg") if k in P}
    d["duvida"] = sorted(P["duvida"])
    return d


def guarda():
    d = dados()
    t = os.path.join(PASTA, P["id"] + ".json")
    with open(t + ".tmp", "w", encoding="utf-8") as f:
        json.dump(d, f, ensure_ascii=False)
    os.replace(t + ".tmp", t)


def mudar(q, erro):
    with TRAVA:
        if not P:
            raise erro("Abra um vídeo primeiro.")
        foto = {"sai": list(P["sai"]), "mao": json.loads(json.dumps(P["mao"])), **{k: P[k] for k in ("ritmo", "zoom", "olha")}, "mus": json.loads(json.dumps(P["mus"]))}
        if q.get("voltar"):
            if P.get("voltas"):
                P.update(P["voltas"].pop())
            guarda()
            return estado()
        P["voltas"] = (P.get("voltas") or [])[-59:] + [foto]
        m, fps = P["mao"], float(P["fps"])
        if "a" in q:
            i, j = max(0, int(q["a"])), min(len(P["ws"]), int(q["b"]))
            for n in range(i, j):
                P["sai"][n] = None if q["fica"] else (P["auto"][n] or "tirei")
            if j > i:
                x, y = P["ws"][i]["s"], P["ws"][j - 1]["e"]
                if q["fica"]:
                    m["tira"] = menos(m["tira"], int((x - .15) * fps), int((y + .2) * fps))
                else:
                    m["poe"] = menos(m["poe"], int(x * fps), int(y * fps) + 1)
        for k, o in (("tira", "poe"), ("poe", "tira")):
            if k in q:
                x, y = (max(0, min(P["quadros"], int(round(float(t) * fps)))) for t in q[k])
                if y > x:
                    m[k], m[o] = mais(m[k], x, y), menos(m[o], x, y)
        if "mus" in q:
            P["mus"] = limpa_mus(q["mus"], P["mus"])
        if "div" in q:
            m["div"] = sorted(set(m["div"]) | {int(round(float(q["div"]) * fps))})
        if not trechos():
            P["voltas"].pop()
            P.update(foto)
            raise erro("Assim não sobraria nada do vídeo.")
        if q.get("ritmo") in RITMO:
            P["ritmo"] = q["ritmo"]
        if "zoom" in q:
            P["zoom"] = bool(q["zoom"])
        if "olha" in q:
            P["olha"] = bool(q["olha"])
        if q.get("desfazer"):
            P["sai"], P["mao"] = list(P["auto"]), mao_nova()
        guarda()
        return estado()


def fechar():
    global P
    with TRAVA:
        P = None
    return {}


def taxa(s):
    """Quadros por segundo certos, mesmo em vídeo de celular com taxa variável."""
    try:
        v = float(Fraction(s))
    except (ValueError, ZeroDivisionError):
        v = 30.0
    for c in (Fraction(24000, 1001), Fraction(24), Fraction(25), Fraction(30000, 1001), Fraction(30), Fraction(48), Fraction(50),
              Fraction(60000, 1001), Fraction(60), Fraction(120000, 1001), Fraction(120)):
        if abs(float(c) - v) < .012:
            return c
    return min((Fraction(24), Fraction(25), Fraction(30), Fraction(50), Fraction(60), Fraction(120)), key=lambda c: abs(float(c) - v))


def roda(args, prog, cancelled, erro, de=0, ate=1, dur=0, msg="", pat=None, linha=None):
    p = subprocess.Popen(args, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, encoding="utf-8", errors="replace")
    fim = []
    parar = threading.Event()

    def vigia():
        while not parar.wait(.2):
            if cancelled():
                p.terminate()
                return
    threading.Thread(target=vigia, daemon=True).start()
    for l in p.stdout:
        l = l.strip()
        m = re.match(r"out_time_us=(\d+)", l)
        if m and dur:
            prog(de + (ate - de) * min(1, int(m[1]) / 1e6 / dur), msg)
        elif pat and (m := pat.search(l)):
            prog(de + (ate - de) * int(m[1]) / 100, msg)
        elif l and not re.match(r"\w+=", l):
            fim = (fim + [l])[-8:]
        if linha:
            linha(l)
    p.wait()
    parar.set()
    if cancelled():
        raise erro("Cancelado.")
    if p.returncode:
        print("\n".join(fim), flush=True)
        return False
    return True


FF = ["-hide_banner", "-loglevel", "error", "-nostdin", "-y", "-progress", "pipe:1", "-nostats"]


def previa_leve(ff, src, dest, fps, v):
    """Cópia leve para assistir na tela, com a mesma contagem de tempo do corte. Guarda o código de cor do original
    (HLG continua HLG), só que na matriz Rec.709: quem mostra a cor certa é o cubo de cor.py."""
    f = fps if fps <= 31 else fps / 2
    base = ["-map", "0:v:0", "-map", "0:a:0", "-vf",
            "fps=%s:start_time=0,scale='if(gt(iw,ih),-2,720)':'if(gt(iw,ih),720,-2)':%s,format=gbrp10le,%s" % (f, K.entrada(v), K.saida709(False)),
            "-af", "aresample=async=1:first_pts=0", "-c:v", "libx264", "-preset", "ultrafast", "-crf", "25", "-g", str(int(round(f / 2))),
            "-c:a", "aac", "-b:a", "128k", "-ac", "2", "-movflags", "+faststart", "-f", "mp4", dest + ".parte"]
    for hw in ([["-hwaccel", "videotoolbox"]] if os.uname().sysname == "Darwin" else []) + [[]]:
        r = subprocess.run([ff, "-v", "error", "-nostdin", "-y"] + hw + ["-i", src] + base, capture_output=True, text=True)
        if r.returncode == 0:
            os.replace(dest + ".parte", dest)
            return True
        print("prévia:", r.stderr[-300:], flush=True)
    return False


def abrir(req, prog, cancelled, erro):
    """Transcreve e já deixa o corte feito."""
    global P
    S = legenda.motor(erro)
    path = req["path"]
    if not os.path.isfile(path):
        raise erro("Não achei esse vídeo.")
    with legenda.TRAVA:
        S.T = S.tools()
        v = S.probe(path)
        st = S.load_settings()
    if not v["width"]:
        raise erro("Não consegui ler esse vídeo.")
    if not v["hasAudio"]:
        raise erro("Esse vídeo não tem áudio, então não dá para achar as falas.")
    ff = S.T["ffmpeg"]
    os.makedirs(PASTA, exist_ok=True)
    pid = S.proj_key(path)
    fps = taxa(v["fpsStr"])
    leve = os.path.join(PASTA, pid + "-c.mp4")
    novo = {"id": pid, "path": path, "dur": v["duration"], "w": v["width"], "h": v["height"], "fps": fps, "v": v,
            "quadros": int(v["duration"] * fps), "leve": leve, "ritmo": "natural", "zoom": False, "olha": True, "saida": None, "cor": K.limpa({}), "mao": mao_nova(), "mus": None}
    for x in sorted(glob.glob(os.path.join(PASTA, "*.mp4")), key=os.path.getmtime, reverse=True)[4:]:
        os.remove(x)                                                # prévias antigas
    th = None
    if not os.path.exists(leve):
        th = threading.Thread(target=previa_leve, args=(ff, path, leve, fps, v), daemon=True)
        th.start()
    try:
        with open(os.path.join(PASTA, pid + ".json"), encoding="utf-8") as f:
            g = json.load(f)
        novo.update({k: g[k] for k in ("ws", "il", "ritmo", "zoom", "sai", "auto", "frases")}, duvida=set(g["duvida"]))
        novo.update({k: g[k] for k in ("db", "lim", "fora", "olha") if k in g}, cor=K.limpa(g.get("cor")), mao=g.get("mao") or mao_nova(), mus=g.get("mus"), arq=g.get("arq"), aba=g.get("aba"), leg=g.get("leg"))
        if novo["mus"] and not os.path.exists(novo["mus"]["copia"]):
            novo["mus"] = None
        if novo["cor"]["lut"] and not os.path.exists(novo["cor"]["lut"]):
            novo["cor"]["lut"] = None
    except (OSError, ValueError, KeyError):
        mod = st["model"] if S.model_have(st["model"]) else next((m["id"] for m in S.WHISPER_MODELS if S.model_have(m["id"])), None)
        if not S.T["whisper"] or not mod:
            raise erro("Falta o modelo de voz. Abra a aba Legendas, baixe o modelo e volte aqui.")
        tmp = tempfile.mkdtemp(prefix="ilha_corte_")
        try:
            wav = os.path.join(tmp, "a.wav")
            if not roda([ff] + FF + ["-i", path, "-map", "0:a:0", "-vn", "-af", "aresample=async=1:first_pts=0", "-ac", "1", "-ar", "16000",
                                     "-c:a", "pcm_s16le", "-bitexact", "-fflags", "+bitexact", wav], prog, cancelled, erro, 0, .08, v["duration"], "Ouvindo o vídeo…"):
                raise erro("Não consegui ler o áudio desse vídeo.")
            cmd = [S.T["whisper"], "-m", S.model_path(mod), "-f", wav, "-l", st["lang"], "-ml", "1", "-sow", "-oj", "-of",
                   os.path.join(tmp, "o"), "-pp", "-mc", "0", "-t", str(max(2, min(8, os.cpu_count() or 4)))]
            segs, vad = [], S.vad_model()
            if vad:
                cmd += ["--vad", "-vm", vad, "-vp", "250"]

            def linha(l):
                m = S.VAD_SEG_RE.search(l)
                if m:
                    segs.append((float(m[1]), float(m[2])))
            if not roda(cmd, prog, cancelled, erro, .08, .92, 0, "Transcrevendo a fala…", re.compile(r"progress\s*=\s*(\d+)%"), linha):
                raise erro("O transcritor parou no meio. Tente de novo.")
            ws = [{"w": w["w"], "s": w["s"], "e": w["e"]} for w in S.parse_whisper_json(os.path.join(tmp, "o.json"), segs)]
            if not ws:
                raise erro("Não encontrei fala nesse vídeo.")
            prog(.94, "Escolhendo a parte boa…")
            db, lim = envelope(wav)
            il = ilhas(db, lim)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
        ws = encaixa(ws, il, db, lim)
        auto, duvida, fr = decidir(ws)
        novo.update(ws=ws, il=il, auto=auto, sai=list(auto), duvida=duvida, frases=fr, db=[int(x) for x in db.round()], lim=lim)
    if th:
        prog(.96, "Preparando a prévia…")
        while th.is_alive():
            th.join(.3)
            if cancelled():
                raise erro("Cancelado.")
    if not os.path.exists(leve):
        raise erro("Não consegui preparar a prévia desse vídeo.")
    if "db" not in novo:                                            # aberto antes em versão sem este ajuste
        tmp = tempfile.mkdtemp(prefix="ilha_corte_")
        try:
            wav = os.path.join(tmp, "a.wav")
            if roda([ff] + FF + ["-i", path, "-map", "0:a:0", "-vn", "-af", "aresample=async=1:first_pts=0", "-ac", "1", "-ar", "16000",
                                 "-c:a", "pcm_s16le", "-bitexact", "-fflags", "+bitexact", wav], prog, cancelled, erro):
                db, lim = envelope(wav)
                novo.update(db=[int(x) for x in db.round()], lim=lim)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
    if "fora" not in novo and "db" in novo:
        prog(.98, "Olhando o rosto…")
        novo["fora"] = ausente(rosto(ff, leve), novo["ws"])
    with TRAVA:
        P = novo
        guarda()
        return estado()


# ------------------------------------------------------------ quadrinhos da linha do tempo
def filme(p):
    """Medidas da folha de quadrinhos: um a cada `passo` segundos, `col` por linha."""
    return {"passo": max(1, p["dur"] / 800), "lar": max(2, int(round(88 * p["w"] / p["h"] / 2)) * 2), "alt": 88, "col": 40}


def quadrinhos(erro):
    """Folha de quadrinhos do vídeo aberto, feita uma vez a partir da cópia leve."""
    with TRAVA:
        p = P
    if not p:
        raise erro("Abra um vídeo primeiro.")
    dest = os.path.join(PASTA, p["id"] + "-t.jpg")
    with TRAVA_Q:
        if not os.path.exists(dest):
            for x in sorted(glob.glob(os.path.join(PASTA, "*-t.jpg")), key=os.path.getmtime, reverse=True)[4:]:
                os.remove(x)
            f = filme(p)
            n = int(p["dur"] / f["passo"]) + 1
            vf = "fps=1/%.5f:start_time=0:round=near,scale=%d:%d:in_color_matrix=bt709:in_range=tv,format=gbrp,lut3d=%s,%s,tile=%dx%d" % (
                f["passo"], f["lar"], f["alt"], K.arquivo({}, K.modo(p["v"]), "foto", PASTA), K.TELA, f["col"], -(-n // f["col"]))
            r = subprocess.run([legenda.motor(erro).T["ffmpeg"], "-v", "error", "-nostdin", "-y", "-skip_frame", "nokey", "-i", p["leve"], "-an",
                                "-vf", vf, "-frames:v", "1", "-q:v", "4", "-f", "mjpeg", dest + ".parte"], capture_output=True, text=True, cwd=PASTA)
            if r.returncode:
                print("quadrinhos:", r.stderr[-300:], flush=True)
                raise erro("Não consegui fazer os quadrinhos.")
            os.replace(dest + ".parte", dest)
    with open(dest, "rb") as f:
        return f.read()


# ------------------------------------------------------------ trilha sonora
def limpa_mus(q, atual):
    """Guarda só o que a tela pode mudar numa música que já está no projeto."""
    if not q or not atual:
        return None
    m = dict(atual)
    m["de"] = max(0, min(m["dur"] - .2, float(q.get("de", m["de"]))))
    m["ate"] = max(m["de"] + .2, min(m["dur"], float(q.get("ate", m["ate"]))))
    m["ini"] = max(0, float(q.get("ini", m["ini"])))
    m["vol"] = max(-40, min(0, float(q.get("vol", m["vol"]))))
    m["fim"] = bool(q.get("fim", m["fim"]))
    m["pts"] = sorted([round(max(0, min(m["dur"], float(t))), 3), round(max(-40, min(0, float(v))), 2)] for t, v in q.get("pts", m["pts"]))[:400]
    return m


def poe_musica(path, erro):
    """Põe uma música no projeto: cópia leve para tocar aqui e o desenho da onda."""
    S = legenda.motor(erro)
    if not os.path.isfile(path):
        raise erro("Não achei essa música.")
    d = os.path.join(os.path.dirname(PASTA), "musicas")
    os.makedirs(d, exist_ok=True)
    mid = S.proj_key(path)
    copia = os.path.join(d, mid + ".m4a")
    if not (os.path.exists(copia) and os.path.exists(copia + ".onda")):
        import numpy as np
        ff = S.T["ffmpeg"]
        x = subprocess.run([ff, "-v", "error", "-nostdin", "-i", path, "-map", "0:a:0", "-vn", "-ac", "1", "-ar", "8000", "-f", "s16le", "-"], capture_output=True)
        a = np.abs(np.frombuffer(x.stdout[:len(x.stdout) // 2 * 2], "<i2").astype("f4"))
        if len(a) < 2000:
            raise erro("Não achei som nesse arquivo.")
        a = np.pad(a, (0, -len(a) % 160)).reshape(-1, 160).max(1)                 # 50 picos por segundo
        r = subprocess.run([ff, "-v", "error", "-nostdin", "-y", "-i", path, "-map", "0:a:0", "-vn", "-ac", "2", "-ar", "48000", "-c:a", "aac", "-b:a", "256k",
                            "-movflags", "+faststart", "-f", "mp4", copia + ".parte"], capture_output=True, text=True)
        if r.returncode:
            print("música:", r.stderr[-300:], flush=True)
            raise erro("Não consegui ler essa música.")
        with open(copia + ".onda", "wb") as f:
            f.write(np.clip(a / max(1, a.max()) * 255, 0, 255).astype("u1").tobytes())
        os.replace(copia + ".parte", copia)
    dur = os.path.getsize(copia + ".onda") / 50
    with TRAVA:
        if not P:
            raise erro("Abra um vídeo primeiro.")
        velha = P["mus"]
        nova = {"id": mid, "nome": os.path.splitext(os.path.basename(path))[0], "path": path, "copia": copia, "dur": dur, "ini": 0, "de": 0, "ate": dur,
                "vol": -18, "pts": [], "fim": True}
        P["voltas"] = (P.get("voltas") or [])[-59:] + [{"mus": velha}]
        P["mus"] = nova
        guarda()
        return estado()


def onda(erro):
    with TRAVA:
        m = P and P["mus"]
    if not m:
        raise erro("Sem música.")
    with open(m["copia"] + ".onda", "rb") as f:
        return {"id": m["id"], "onda": base64.b64encode(f.read()).decode()}


# ------------------------------------------------------------ cor
def luts():
    """LUTs guardados na Ilha. O nome que aparece pode ser outro (nomes.json); o arquivo não muda, para nenhum projeto perder o LUT."""
    d = os.path.join(os.path.dirname(PASTA), "luts")
    try:
        with open(os.path.join(d, "nomes.json"), encoding="utf-8") as f:
            nomes = json.load(f)
    except (OSError, ValueError):
        nomes = {}
    v = [{"nome": nomes.get(os.path.basename(p)) or os.path.splitext(os.path.basename(p))[0], "path": p} for p in glob.glob(os.path.join(d, "*.cube"))]
    return sorted(v, key=lambda x: x["nome"].lower())


def nomeia_lut(path, nome, erro):
    nome = " ".join(str(nome).split())[:60]
    if not nome or path not in [x["path"] for x in luts()]:
        raise erro("Escreva um nome para o LUT.")
    nomes = {os.path.basename(x["path"]): x["nome"] for x in luts()}
    nomes[os.path.basename(path)] = nome
    t = os.path.join(os.path.dirname(path), "nomes.json")
    with open(t + ".tmp", "w", encoding="utf-8") as f:
        json.dump(nomes, f, ensure_ascii=False)
    os.replace(t + ".tmp", t)
    return {"luts": luts()}


def traz_luts(paths, erro):
    """Copia os LUTs para a Ilha, para continuarem lá mesmo se o arquivo sair do lugar."""
    d = os.path.join(os.path.dirname(PASTA), "luts")
    os.makedirs(d, exist_ok=True)
    ult = None
    for p in paths:
        if os.path.dirname(os.path.abspath(p)) == d:
            ult = p
            continue
        try:
            K.le_cube(p)
        except (OSError, ValueError, IndexError):
            raise erro("Não consegui ler o LUT " + os.path.basename(p) + ". Ele precisa ser um arquivo .cube.")
        ult = os.path.join(d, os.path.splitext(os.path.basename(p))[0] + ".cube")
        shutil.copyfile(p, ult)
    return {"luts": luts(), "novo": ult}


def mexe_cor(q, erro):
    """Guarda os ajustes e devolve o cubo para a tela."""
    with TRAVA:
        if not P:
            raise erro("Abra um vídeo primeiro.")
        if q.get("cor") is not None:
            c = K.limpa(q["cor"])
            if c["lut"] and c["lut"] not in [x["path"] for x in luts()]:
                c["lut"] = None
            if c != P["cor"]:
                P["cor"] = c
                guarda()
        c, h = dict(P["cor"]), K.modo(P["v"])
    try:
        b = K.bytes_(c, h)
    except (OSError, ValueError):
        raise erro("Não consegui usar esse LUT.")
    r = {"cubo": base64.b64encode(b).decode(), "cor": c}
    if q.get("tudo"):
        r.update(luts=luts(), normal=base64.b64encode(K.bytes_({}, h)).decode())
    return r


# ------------------------------------------------------------ gravar
def receita(erro):
    """Tudo o que é preciso para montar o corte a partir do original."""
    with TRAVA:
        if not P:
            raise erro("Abra um vídeo primeiro.")
        tr = trechos()
        r = {"path": P["path"], "tr": [list(x) for x in tr], "pontes": pontes(tr), "zoom": P["zoom"], "fps": P["fps"], "dur": P["dur"],
             "w": P["w"], "h": P["h"], "v": P["v"], "cor": dict(P["cor"]), "crua": True, "mus": json.loads(json.dumps(P["mus"]))}
    if not tr:
        raise erro("Não sobrou nenhuma fala. Traga de volta pelo menos uma frase.")
    if not os.path.isfile(r["path"]):
        raise erro("Não achei mais o vídeo original.")
    return r, hashlib.sha1(json.dumps([r["tr"], r["pontes"], r["zoom"]]).encode()).hexdigest()


def fala_cortada(p, sai, r):
    """Palavras da transcrição no tempo do vídeo cortado."""
    fps, ws, nw, q = float(r["fps"]), p["ws"], [], 0
    lim = [(a / fps, b / fps) for a, b in r["tr"]]
    dono = [max(range(len(lim)), key=lambda k: min(lim[k][1], w["e"]) - max(lim[k][0], w["s"])) for w in ws]
    for k, (a, b) in enumerate(r["tr"]):
        s, e = lim[k]
        for i, w in enumerate(ws):
            if not sai[i] and not w.get("mudo") and dono[i] == k and min(e, w["e"]) - max(s, w["s"]) > .03:
                nw.append({"w": w["w"], "s": max(0, w["s"] - s) + q / fps, "e": min(e, w["e"]) - s + q / fps, "hl": False})
        q += b - a
    return nw


def anota_palavras(S, dest, words, lang=None):
    """Legendas que a aba Legendas vai encontrar ao abrir `dest`."""
    try:
        with open(S.proj_file(S.proj_key(dest)), "w", encoding="utf-8") as f:
            json.dump({"path": dest, "words": S.L.clean_words(words), "lang": lang or S.load_settings()["lang"]}, f)
    except OSError as e:
        print("transcrição:", e, flush=True)


def le_palavras(S, dest):
    try:
        with open(S.proj_file(S.proj_key(dest)), encoding="utf-8") as f:
            g = json.load(f)
        return {"words": g["words"], "lang": g.get("lang")}
    except (OSError, ValueError, KeyError):
        return None


def ultima_legenda(S):
    """As legendas mexidas por último neste vídeo: {words, lang, tr (o corte em que foram feitas), dest}, ou None."""
    if P.get("leg"):
        return dict(P["leg"], dest=None)
    for j in sorted(glob.glob(os.path.join(PASTA, "legendar", P["id"] + "-*.mp4.json")), key=os.path.getmtime, reverse=True):
        g = os.path.exists(j[:-5]) and le_palavras(S, j[:-5])
        if g:
            with open(j, encoding="utf-8") as f:
                return dict(g, tr=json.load(f)["tr"], dest=j[:-5])
    return None


def transporta(leg, r, extra):
    """Leva as legendas de um corte para outro, com o texto e o estilo já mexidos. O que voltou para o vídeo entra por `extra`."""
    fps = float(r["fps"])
    velho, novo = [[[a / fps, b / fps] for a, b in t] for t in (leg["tr"], r["tr"])]

    def original(w, tr):
        q, m = 0, (w["s"] + w["e"]) / 2
        for n, (a, b) in enumerate(tr):
            if m < q + b - a or n == len(tr) - 1:
                return a - q
            q += b - a

    def muda(w, d):
        w = dict(w, s=w["s"] + d, e=w["e"] + d)
        if w.get("o"):
            w["o"] = [x + d for x in w["o"]]
        return w
    voltou = [list(x) for x in r["tr"]]
    for a, b in leg["tr"]:
        voltou = menos(voltou, a, b)
    out = []
    for w in leg["words"]:
        out.append(dict(muda(w, original(w, velho)), antes=[w["s"], w["e"]]))
    for w in extra:
        x = muda(w, original(w, novo))
        dentro = sum(max(0, min(x["e"], b / fps) - max(x["s"], a / fps)) for a, b in voltou)
        if dentro >= .6 * (x["e"] - x["s"]) and not any(y["s"] < (x["s"] + x["e"]) / 2 < y["e"] for y in out):
            out.append(x)
    fim, q = [], 0
    for a, b in novo:
        for w in out:
            if a <= (w["s"] + w["e"]) / 2 < b:
                x = dict(w, s=max(w["s"], a), e=min(w["e"], b))
                if x["e"] - x["s"] > .02:
                    fim.append(muda(x, q - a))
        q += b - a
    fim.sort(key=lambda w: w["s"])
    for x, y in zip([{}] + fim, fim):                               # saiu fala do meio: a legenda seguinte começa em linha nova
        if x.get("antes") and y.get("antes") and y["antes"][0] - x["antes"][1] > (y["s"] - x["e"]) + .3:
            y["brk"] = 1
    for w in fim:
        w.pop("antes", None)
    return fim


def copia_leve(marca):
    return os.path.join(PASTA, "legendar", "%s-%s-c.mp4" % (P["id"], marca[:10]))


def poe_legenda(S, leg):
    """Legendas que vieram de um projeto salvo: valem mais que as que já estavam aqui."""
    with TRAVA:
        P["leg"] = {"words": leg["words"], "lang": leg.get("lang"), "tr": leg.get("tr") or receita(RuntimeError)[0]["tr"]}
        guarda()


def salvar(req, prog, cancelled, erro):
    S = legenda.motor(erro)
    r, marca = receita(erro)
    p, sai = P, [not x for x in vale()]
    if not K.neutra(r["cor"]):
        marca += json.dumps(r["cor"], sort_keys=True)
    if r["mus"]:
        marca += json.dumps(r["mus"], sort_keys=True)
    if p["saida"] and p["saida"][0] == marca and os.path.exists(p["saida"][1]):
        return {"path": p["saida"][1]}
    ext = montar.planos(S, r)[1]
    pasta = os.path.dirname(p["path"])
    if not os.access(pasta, os.W_OK):
        pasta = os.path.join(os.path.expanduser("~"), "Movies", "Ilha")
        os.makedirs(pasta, exist_ok=True)
    base, n = os.path.splitext(os.path.basename(p["path"]))[0] + " - cortado", 2
    dest = os.path.join(pasta, base + ext)
    while os.path.exists(dest):
        dest, n = os.path.join(pasta, "%s %d%s" % (base, n, ext)), n + 1
    parte = os.path.join(pasta, "." + os.path.basename(dest) + ".parte" + ext)
    tmp = tempfile.mkdtemp(prefix="ilha_corte_")
    try:
        falha = montar.grava(S, r, parte, lambda a, de, ate, dur, msg: roda(a, prog, cancelled, erro, de, ate, dur, msg), tmp)
        if falha:
            raise erro(falha)
        os.rename(parte, dest)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
        if os.path.exists(parte):
            os.remove(parte)
    leg = ultima_legenda(S)
    nw = fala_cortada(p, sai, r)
    anota_palavras(S, dest, transporta(leg, r, nw) if leg else nw, leg and leg["lang"])
    p["saida"] = (marca, dest)
    return {"path": dest}


def troca_som(S, p, r, dest, prog, cancelled, erro):
    """Só a música mudou: troca o som da cópia leve e leva junto as legendas já mexidas."""
    def rodar(a, de, ate, dur, msg):
        return roda(a, prog, cancelled, erro, de, ate, dur, msg)
    tmp, velho = tempfile.mkdtemp(prefix="ilha_corte_"), S.proj_file(S.proj_key(dest))
    try:
        wav = montar.som(rodar, S.T["ffmpeg"], p["leve"], r, tmp, 0, .6, "Atualizando a música…")
        if not wav or not rodar([S.T["ffmpeg"]] + FF + ["-i", dest, "-f", "f32le", "-ar", "48000", "-ac", "2", "-i", wav, "-map", "0:v:0", "-map", "1:a:0",
                                "-c:v", "copy", "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart", "-f", "mp4", dest + ".parte"],
                                .6, 1, sum(b - a for a, b in r["tr"]) / float(r["fps"]), "Atualizando a música…"):
            raise erro("Não consegui atualizar a música. Tente de novo.")
        os.replace(dest + ".parte", dest)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
        if os.path.exists(dest + ".parte"):
            os.remove(dest + ".parte")
    if os.path.exists(velho):
        shutil.copyfile(velho, S.proj_file(S.proj_key(dest)))


def passar(req, prog, cancelled, erro):
    """Leva o corte para Legendas sem gravar o vídeo: vai uma cópia leve e a receita; o original só é usado no exportar."""
    S = legenda.motor(erro)
    r, marca = receita(erro)
    p, sai = P, [not x for x in vale()]
    d = os.path.join(PASTA, "legendar")
    os.makedirs(d, exist_ok=True)
    dest = copia_leve(marca)

    def anota():
        with open(dest + ".json.tmp", "w", encoding="utf-8") as f:
            json.dump(dict(r, fps=str(r["fps"])), f, ensure_ascii=False)
        os.replace(dest + ".json.tmp", dest + ".json")
    if os.path.exists(dest) and os.path.exists(dest + ".json"):     # mesmo corte de antes: as legendas já mexidas continuam
        with open(dest + ".json", encoding="utf-8") as f:
            antes = json.load(f).get("mus")
        leg = ultima_legenda(S)
        if antes != r["mus"]:
            troca_som(S, p, r, dest, prog, cancelled, erro)
        if leg and leg["dest"] != dest:                             # voltou a um corte anterior: valem as últimas legendas
            aqui = le_palavras(S, dest)
            anota_palavras(S, dest, transporta(leg, r, aqui["words"] if aqui else fala_cortada(p, sai, r)), leg["lang"])
        p["leg"] = None
        guarda()
        anota()                                                     # e a cor é sempre a de agora
        return {"path": dest}
    leg = ultima_legenda(S)
    for x in sorted(glob.glob(os.path.join(d, "*.json")), key=os.path.getmtime, reverse=True)[5:]:
        for y in (x, x[:-5]):
            if os.path.exists(y):
                os.remove(y)
    tmp = tempfile.mkdtemp(prefix="ilha_corte_")
    try:
        fl = p["fps"] if p["fps"] <= 31 else p["fps"] / 2
        if not montar.leve(r, p["leve"], fl, dest + ".parte", lambda a, de, ate, dur, msg: roda(a, prog, cancelled, erro, de, ate, dur, msg), S.T["ffmpeg"], tmp):
            raise erro("Não consegui levar o corte para as Legendas. Tente de novo.")
        os.replace(dest + ".parte", dest)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
        if os.path.exists(dest + ".parte"):
            os.remove(dest + ".parte")
    nw = fala_cortada(p, sai, r)
    anota_palavras(S, dest, transporta(leg, r, nw) if leg else nw, leg and leg["lang"])
    p["leg"] = None
    guarda()
    anota()
    return {"path": dest}
