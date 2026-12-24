# -*- coding: utf-8 -*-
"""Abre a tela de legendas sem a marca do app de origem (topo com nome, logo e Encerrar), para viver dentro da Ilha."""
import base64
import colorsys
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time

sys.dont_write_bytecode = True
sys.path.insert(0, sys.argv[1])
PAI = os.getppid()
AQUI = os.path.dirname(os.path.abspath(__file__))
sys.argv = ["server.py", "--no-open"]
import server  # noqa: E402

sys.path.append(AQUI)
import cinema  # noqa: E402
import modelos  # noqa: E402
import cor as K  # noqa: E402
import montar  # noqa: E402
from fractions import Fraction  # noqa: E402

CSS = ("<style>header{display:none!important}.app{padding-top:18px!important}"
       ".dock .player{grid-template-columns:auto auto minmax(60px,1fr) auto auto}.selinfo{white-space:nowrap}#addCap{padding:8px 13px;white-space:nowrap}#selDel{color:#ffb4a8!important}"
       "#tlDica{position:absolute;left:14px;top:0;line-height:50px;font-size:12.5px;color:var(--muted);pointer-events:none}"
       "body{-webkit-user-select:none;user-select:none}textarea,input{-webkit-user-select:text;user-select:text}"
       "#cbox .lado{position:absolute;top:calc(50% - 11px);width:8px;height:22px;border-radius:5px;background:#86a9d2;border:1.5px solid #0b121c;cursor:ew-resize}#cbox .lado::before{content:'';position:absolute;inset:-8px}"
       ".ftBox{background:rgba(109,147,191,.16);border:1px solid rgba(109,147,191,.5);border-radius:16px;padding:12px 14px 8px;margin:6px 0 16px}.ftT{display:flex;align-items:center;gap:10px;font-size:17px;font-weight:600;margin:0 0 10px;color:#f3f6f9}"
       ".ftT i{font:italic 600 19px Georgia,serif;color:#a9c9e8}.ftBox select{height:38px;font-size:14px}.ftBox label.f{font-size:13px;color:#cfe0f2}"
       "#cbox .le{left:-6px}#cbox .ld{right:-6px}"
       "#dock{flex:none}.app{position:relative}.dock .tl{height:var(--tl,58px)!important}.dock .tlin{height:calc(var(--tl,58px) - 8px)!important}"
       ".dock .tlb{height:calc(var(--tl,58px) - 24px)!important;line-height:calc(var(--tl,58px) - 26px)!important}"
       ".rz{position:absolute;z-index:20;touch-action:none}.rv{width:14px;cursor:col-resize}.rh{height:14px;cursor:row-resize}"
       ".rz::after{content:'';position:absolute;border-radius:3px;background:var(--line2);transition:.15s}"
       ".rv::after{left:5px;top:calc(50% - 22px);width:4px;height:44px}.rh::after{top:5px;left:calc(50% - 22px);height:4px;width:44px}"
       ".rz:hover::after,.rz.on::after{background:var(--accent)}.rv:hover::after,.rv.on::after{top:0;height:100%}.rh:hover::after,.rh.on::after{left:0;width:100%}"
       "#tlin{background:linear-gradient(90deg,var(--line) 1px,transparent 1px) repeat-x}"
       "main{grid-template-columns:var(--pv,clamp(230px,calc((100vh - 232px) * .5625 + 26px),560px)) minmax(0,1fr)!important}"
       "body.land main{grid-template-columns:var(--pv,46%) minmax(0,1fr)!important}"
       ".work{grid-template-columns:minmax(0,1fr) var(--rt,360px)!important;grid-template-rows:minmax(0,1fr)!important}"
       # janela menor: nada desce para fora da tela
       "@media (max-width:1000px){body,.app{overflow:hidden!important}.work{grid-template-columns:minmax(0,1fr) var(--rt,270px)!important}"
       ".mid{grid-column:1!important;grid-row:1!important}.work .right{grid-row:1!important;grid-column:2!important}.pv{min-height:0!important}}</style></head>")
_send = server.Handler._send


def cor(m):
    """Troca o dourado e os marrons da tela original pelo marinho claro e pelo vidro da Ilha."""
    h, fim = m.group(1).lower(), m.group(2) or ""
    fixo = {"ee9f33": "6d93bf", "fdd183": "a9c9e8", "1d1206": "ffffff", "1b1206": "ffffff"}.get(h)
    if fixo:
        return "#" + fixo + fim
    a, l, s = colorsys.rgb_to_hls(*[int(h[i:i + 2], 16) / 255 for i in (0, 2, 4)])
    if l < .12 and s < .6 and not 190 <= a * 360 <= 230:
        return "#04070c" + (fim or "8c")
    if l < .26 and s < .6 and not 190 <= a * 360 <= 230:
        return "#c4d6ea" + (fim or "20")
    if not 15 <= a * 360 <= 70 or s < .02:
        return m.group(0)
    return "#%02x%02x%02x" % tuple(round(255 * x) for x in colorsys.hls_to_rgb(213 / 360, l, min(s, .42))) + fim


def tema():
    """Visual de vidro; o fundo vai embutido e fica alinhado com o da janela, que tem o mesmo tamanho."""
    with open(os.path.join(AQUI, "fundo.jpg"), "rb") as f:
        img = base64.b64encode(f.read()).decode()
    with open(os.path.join(AQUI, "tema_leg.css"), encoding="utf-8") as f:
        return f.read().replace("/fundo.jpg", "data:image/jpeg;base64," + img)


def medidas(nova=None):
    """Tamanhos das divisórias, guardados entre uma abertura e outra."""
    p = os.path.join(os.path.expanduser("~/Library/Application Support/Ilha"), "legendas_medidas.json")
    if nova is not None:
        d = {k: int(nova[k]) for k in ("pv", "rt", "tl") if isinstance(nova.get(k), (int, float))}
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "w", encoding="utf-8") as f:
            json.dump(d, f)
        return d
    try:
        with open(p, encoding="utf-8") as f:
            d = json.load(f)
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def send(self, code, body, ctype="application/json"):
    if ctype == "text/html" and isinstance(body, str):
        i = body.find("</style>")      # só o estilo da tela: as cores dos modelos de legenda não mudam
        if i > 0:
            body = re.sub(r"#([0-9a-fA-F]{6})([0-9a-fA-F]{2})?\b", cor, body[:i]) + body[i:]
        body = body.replace("<title>Legendas</title>", "<title>Legendas</title>").replace("</head>", CSS.replace("</head>", "<style>" + tema() + "</style></head>"), 1)
        body = body.replace("Ele abre no Legendas", "Ele abre aqui nas legendas")
        body = body.replace("Rode de novo o instalador do Legendas", "Instale de novo a ferramenta de legendas")
        with open(os.path.join(AQUI, "legendas_extra.js"), encoding="utf-8") as f:
            body = body.replace("</body>", "<script>" + f.read().replace("__MEDIDAS__", json.dumps(medidas())) + "</script></body>", 1)
    return _send(self, code, body, ctype)


server.Handler._send = send

# ------------------------------------------------------------ legenda escrita à mão
L, PJ = server.L, server.PROJECT
L.TIME_KEYS = tuple(L.TIME_KEYS) + ("mao", "nl")     # "mao" = escrita por ele, não veio da fala · "nl" = começa uma linha nova
_edit, _time, _pay, _transc, _post = L.edit_range, server.set_chunk_time, server.chunks_payload, server.do_transcribe, server.Handler.do_POST


def edit_range(words, a, b, text):
    out = _edit(words, a, b, text)
    if words[a:b] and all(w.get("mao") for w in words[a:b]):
        for w in out[a:len(out) - (len(words) - b)]:
            w["mao"] = 1
    linhas = [len(L.parse_markup(x.replace("*", " "))) for x in text.split("\n")]
    linhas = [n for n in linhas if n]
    if not words[a:b] or not linhas:
        return out
    novo = out[a:a + sum(linhas)]
    for w in novo:
        w.pop("nl", None)
    if len(linhas) > 1:                               # com linhas marcadas a legenda vira um bloco só
        i = 0
        for n in linhas[:-1]:
            i += n
            novo[i]["nl"] = 1
        novo[0]["brk"] = 1
        for w in novo[1:]:
            w.pop("brk", None)
            w["join"] = 1
        if a + len(novo) < len(out):
            out[a + len(novo)]["brk"] = 1
    return out


def to_markup(words):
    out = ""
    for i, w in enumerate(words):
        hl, ant = w.get("hl"), i and words[i - 1].get("hl")
        out += ("*" if ant and not hl else "") + (("\n" if w.get("nl") else " ") if i else "") + ("*" if hl and not ant else "") + w["w"]
    return out + ("*" if words and words[-1].get("hl") else "")


def chunk_for_layout(ws, max_words, auto_num):
    """Legenda com linhas marcadas aparece inteira: o destaque não a divide em duas."""
    out, cs = [], _layout(ws, max_words, auto_num)
    for ch in L.chunk_words(ws, max_words):
        if any(w.get("nl") for w in ws[ch["a"]:ch["b"]]):
            out.append(ch)
        else:
            out += [c for c in cs if ch["a"] <= c["a"] < ch["b"]]
    return out


def build_srt(words, max_words=7, shift=0.0):
    """O .srt sai com as mesmas quebras de linha."""
    return _srt([dict(w, w="\x01" + w["w"]) if w.get("nl") else w for w in words], max_words, shift).replace(" \x01", "\n").replace("\x01", "")


# ------------------------------------------------------------ linhas e largura da caixa
AGORA = threading.local()                             # parada: prévia sem animação · k: ajuste da largura medida
_layout, _srt, _build, _largura, _quadro, _markup = L.chunk_for_layout, L.build_srt, L._build, L.text_width, server.render_frame, L.to_markup
L.DEFAULT_OPTS["boxW"] = None                         # largura da caixa, em % do vídeo
L.OV_KEYS = tuple(L.OV_KEYS) + ("boxW",)
cinema.MODELO.update(A=L._ln(L.HELV, .08, "base", fsp=-.052, gordo=.019), B=L._ln(L.HELV, .16, "accent", fsp=-.056, gordo=.021), mac_font=["Helvetica Neue"])
for _t in (modelos.CONTORNO, modelos.IMPACTO, cinema.MODELO):
    L.TEMPLATES.insert(0, _t)
    L.TPL[_t["id"]] = _t
L.FONT_FILES.update({("Anton", 0, 0): "Anton-Regular.ttf", ("Bricolage Grotesque", 1, 0): "BricolageGrotesque-Bold.ttf"})
with open(os.path.join(AQUI, "fontes", "metrics.json"), encoding="utf-8") as _f:
    L._metrics().update(json.load(_f))
_fontes = os.path.join(server.WORK, "fonts")           # as fontes do motor de legendas mais as da Ilha
if os.path.islink(_fontes):
    _orig = os.path.realpath(_fontes)
    os.remove(_fontes)
    os.makedirs(_fontes)
    for _n in os.listdir(_orig):
        os.symlink(os.path.join(_orig, _n), os.path.join(_fontes, _n))
with open(os.path.join(AQUI, "fontes", "fontes_ilha.json"), encoding="utf-8") as _f:   # fontes dos vídeos (ganchos, vlog, storytelling…)
    FONTES_ILHA = json.load(_f)
for _k, _v in FONTES_ILHA["files"].items():
    _fam, _b, _i = _k.split("|")
    L.FONT_FILES.setdefault((_fam, int(_b), int(_i)), _v)
L._metrics().update(FONTES_ILHA["metrics"])
for _n in os.listdir(os.path.join(AQUI, "fontes")):
    if _n.lower().endswith((".ttf", ".otf")) and not os.path.exists(os.path.join(_fontes, _n)):
        os.symlink(os.path.join(AQUI, "fontes", _n), os.path.join(_fontes, _n))
for _t in list(L.TPL):                                # mesma aparência, mas a linha sem destaque fica no estilo da frase
    L.TPL[_t + "~"] = {k: v for k, v in L.TPL[_t].items() if k != "solo"}


def text_width(text, line, size):
    return _largura(text, line, size) * getattr(AGORA, "k", 1.0)


def render_frame(t, opts):
    """Na prévia parada o texto aparece inteiro; a animação se vê no play."""
    AGORA.parada = True
    try:
        return _quadro(t, opts)
    finally:
        AGORA.parada = False


def build(words, opts, W, H, offset, t_from, t_to, pre, only, boxes):
    ws, chunks, flags = pre
    opts = dict(opts or {})
    if getattr(AGORA, "parada", False):
        opts.update(anim="none", out="none")
    o = L.resolve_opts(opts)
    t = L.TPL[o["tpl"]]
    lay = t["layout"]
    if lay == "cinema":
        head, _ = _build(words, dict(opts, tpl=L.DEFAULT_TPL), W, H, offset, t_from, t_to, pre, set(), None)
        return head, cinema.monta(L, ws, chunks, flags, o, W, H, offset, t_from, t_to, only, boxes, getattr(AGORA, "parada", False))
    if lay in ("impacto", "contorno"):
        head, _ = _build(words, dict(opts, tpl=L.DEFAULT_TPL), W, H, offset, t_from, t_to, pre, set(), None)
        ev, fundo = getattr(modelos, lay)(modelos.Cena(L, ws, chunks, flags, o, W, H, offset, t_from, t_to, boxes, getattr(AGORA, "parada", False)), only)
        if fundo and getattr(AGORA, "mini", False):      # miniatura: miolo cheio só nas pontas, como se houvesse alguém no meio
            ev = [x.replace("{\\an5", "{\\an5\\iclip(%d,0,%d,%d)" % (W * .36, W * .64, H), 1) for x in fundo] + ev
        elif fundo:
            AGORA.fundo = getattr(AGORA, "fundo", None) or []
            AGORA.fundo += fundo
        return head, ev
    if lay == "fala" and getattr(AGORA, "parada", False):
        ws = [dict(w) for w in ws]
        for ch in chunks:
            for w in ws[ch["a"]:ch["b"]]:
                w["s"] = ch["start"]
        pre = (ws, chunks, flags)
    try:
        bw = min(98.0, max(8.0, float(o["boxW"]))) if o.get("boxW") else 0
    except (TypeError, ValueError):
        bw = 0
    esp = [] if lay == "palavra" else [ci for ci in only if bw or any(w.get("nl") for w in ws[chunks[ci]["a"]:chunks[ci]["b"]])]
    head, ev = _build(words, opts, W, H, offset, t_from, t_to, pre, set(only) - set(esp), boxes)
    if not esp:
        return head, ev
    k = float(o["sizePct"] or 100) / 100
    d = L.tpl_defaults(o["tpl"], W, H)
    pos = float(o["posPct"] if o["posPct"] is not None else d["posPct"])
    px = max(2.0, min(98.0, float(o["posX"] if o.get("posX") is not None else 50)))
    cx = W * px / 100
    folga = 2 * min(cx, W - cx)
    padrao = max(W * .25, min(W * min(.96, (.86 if L.is_vertical(W, H) else .72) * max(1.0, k)), folga - W * .02))
    lim = max(W * .08, min(W * bw / 100, folga)) if bw else padrao
    A, B = dict(t["A"]), dict(t["B"])
    tem = lambda f, n: FONTES_ILHA["faces"].get(f, (1, 1))[n]   # fonte de um peso só não ganha negrito/itálico falso
    if L.font_name(o.get("font")):
        f = L.font_name(o["font"])
        A.update(font=f, b=tem(f, 0), i=0, fsp=-.02, fx=100)
    if L.font_name(o.get("hlFont")) and lay != "linha":
        f = L.font_name(o["hlFont"])
        B.update(font=f, b=0, i=tem(f, 1), fsp=0, fx=100)
    try:
        kb = max(.5, min(2.4, float(o.get("hlScale") or 100) / 100))
    except (TypeError, ValueError):
        kb = 1.0
    maiusc = d["upper"] if o["upper"] is None else bool(o["upper"])
    inteira = lay in ("linha", "fala")

    def larg(a, b):
        """Largura da linha ws[a:b] no tamanho pedido, sem encolher."""
        m = b
        while not inteira and m > a and flags[m - 1]:
            m -= 1
        tx = [" ".join(w["w"] for w in x) for x in (ws[a:m], ws[m:b])]
        tx = [tx[0].upper() if maiusc else tx[0], tx[1].upper() if maiusc or B.get("upper") else tx[1]]
        return max(_largura(x, ln, min(W, H) * ln["size"] * k * kk) if x else 0 for x, ln, kk in zip(tx, (A, B), (1, kb)))

    for ci in esp:
        ch = chunks[ci]
        fim = L.vis_end(ch, chunks[ci + 1]["start"] if ci + 1 < len(chunks) else None)
        cortes = [ch["a"]]
        for i in range(ch["a"] + 1, ch["b"]):
            if ws[i].get("nl") or (not inteira and flags[i - 1] and not flags[i]) or (bw and larg(cortes[-1], i + 1) > lim):
                cortes.append(i)
        op = dict(opts)
        if len(cortes) > 1 and any(flags[ch["a"]:ch["b"]]):
            op["tpl"] = o["tpl"] + "~"
        linhas = []
        for a, b in zip(cortes, cortes[1:] + [ch["b"]]):
            s = ws[a]["s"] if lay == "fala" and a > ch["a"] else ch["start"]
            linhas.append({"a": a, "b": b, "start": min(s, fim - .1), "end": fim, "x": True})
        AGORA.k = padrao / lim
        try:
            med = []
            for ln in linhas:                         # mede cada linha para empilhar sem encostar
                bx = {}
                _build(words, op, W, H, 0.0, None, None, (ws, [ln], flags), {0}, bx)
                med.append((bx.get(0) or {}).get("r") or [cx, 0, cx, 0])
            cy, topo = H * pos / 100, H * pos / 100 - sum(r[3] - r[1] for r in med) / 2
            alto = sum(r[3] - r[1] for r in med)
            if len(med) > 1 and alto < H * .96:          # bloco alto não sai pela borda do vídeo
                topo = max(H * .02, min(topo, H * .98 - alto))
            y0, y1 = topo, topo + alto
            for ln, r in zip(linhas, med):
                yc = cy + topo - r[1]
                ev += _build(words, dict(op, posPct=yc / H * 100), W, H, offset, t_from, t_to, (ws, [ln], flags), {0}, None)[1]
                topo += r[3] - r[1]
        finally:
            AGORA.k = 1.0
        if boxes is not None:
            meia = lim / 2 if bw else max(max(cx - r[0], r[2] - cx) for r in med)
            boxes[ci] = {"r": [cx - meia, y0, cx + meia, y1], "a": ch["a"], "b": ch["b"], "s": ch["start"], "e": fim,
                         "posX": px, "posPct": pos, "sizePct": k * 100}
    return head, ev


L.chunk_for_layout, L.build_srt, L._build, L.text_width, L.to_markup = chunk_for_layout, build_srt, build, text_width, to_markup
server.render_frame = render_frame


def set_chunk_time(opts, a, start=None, end=None, reset=False):
    a = int(a)
    if reset and 0 <= a < len(PJ["words"]) and not PJ["words"][a].get("mao"):
        c = next((c for c in _pay(opts) if c["a"] == a), None)
        nl = [i for i in range(a, c["b"]) if PJ["words"][i].get("nl")] if c else []
        _time(opts, a, start, end, reset)
        if nl:                                        # volta o tempo, mas guarda as linhas
            for i in range(a, c["b"]):
                PJ["words"][i]["join" if i > a else "brk"] = 1
            for i in nl:
                PJ["words"][i]["nl"] = 1
            if c["b"] < len(PJ["words"]):
                PJ["words"][c["b"]]["brk"] = 1
            server.save_project()
        return
    if reset and 0 <= int(a) < len(PJ["words"]) and PJ["words"][int(a)].get("mao"):
        return                                        # não existe "tempo original" para voltar
    return _time(opts, a, start, end, reset)


def chunks_payload(opts):
    out = _pay(opts)
    for c in out:
        c["mao"] = bool(PJ["words"][c["a"]].get("mao")) if c["a"] < len(PJ["words"]) else False
    return out


def do_transcribe(lang, model):
    """Transcrever não apaga o que foi escrito à mão; a fala por baixo dessas legendas fica de fora."""
    mao = [dict(w) for w in PJ["words"] if w.get("mao")]
    r = _transc(lang, model)
    if mao:
        tr, at = [], []
        for w in mao:
            if w.get("brk") or not at:
                at = [w["s"], w["e"]]
                tr.append(at)
            at[1] = w["e"]
        fala = [w for w in PJ["words"] if not any(s < (w["s"] + w["e"]) / 2 < e for s, e in tr)]
        for s, e in tr:
            dep = next((w for w in fala if w["s"] >= s), None)
            if dep:
                dep["brk"] = 1
        PJ["words"] = L.clean_words(fala + mao)
        server.save_project()
    return r


def nova(opts, t):
    """Cria uma legenda de até 2 s no espaço livre em volta de t."""
    dur = float(PJ["video"]["duration"])
    t = max(0.0, min(float(t), dur))
    cs = _pay(opts)
    if any(c["start"] <= t < c["end"] for c in cs):
        return {"error": "Já tem uma legenda nesse ponto. Escolha um espaço vazio da linha do tempo."}
    lo = max([c["end"] for c in cs if c["end"] <= t] or [0.0])
    hi = min([c["start"] for c in cs if c["start"] > t] or [dur])
    if hi - lo < .3:
        return {"error": "Não cabe uma legenda aqui. Puxe a borda da legenda do lado para abrir espaço."}
    s = max(lo, min(t, hi - min(1.0, hi - lo)))
    e = min(s + 2.0, hi)
    ws = PJ["words"]
    dep = next((w for w in ws if w["s"] >= e - .001), None)
    if dep:
        dep["brk"] = 1
    ws.append({"w": "Texto", "s": s, "e": e, "hl": False, "brk": 1, "join": 1, "x": 1, "mao": 1, "o": [s, e]})
    PJ["words"] = L.clean_words(ws)
    server.save_project()
    out = server.chunks_payload(opts)
    c = min(out, key=lambda c: abs(c["start"] - s))
    return {"chunks": out, "words": len(PJ["words"]), "a": c["a"]}


# ------------------------------------------------------------ vídeo que veio da aba Cortar, ainda sem salvar
_abre, _publico, _pasta, _exporta, _rodar = server.open_video, server.public_video, server.out_folder, server.do_export, server.run_proc
FATIA = [0.0, 1.0]                                    # parte da barra de progresso que a etapa atual ocupa


def open_video(path):
    """O que se assiste é a cópia leve; medidas, nome e exportação são do original."""
    r = _abre(path)
    if r.get("error") or not os.path.isfile(path + ".json"):
        return r
    with open(path + ".json", encoding="utf-8") as f:
        c = json.load(f)
    c["fps"], v, o = Fraction(c["fps"]), PJ["video"], c["v"]
    v.update({k: o[k] for k in ("width", "height", "fps", "fpsStr", "hdr", "vcodec", "pixFmt", "acodec", "vbitrate", "color", "size") if k in o})
    v["fps"], v["fpsStr"] = float(c["fps"]), str(c["fps"])
    n, ext = os.path.splitext(os.path.basename(c["path"]))
    v.update(name=n + " - cortado" + ext, corte=c)
    return server.public_video()


def public_video():
    r = _publico()
    if r.get("video") and (ajuste("foto") or [0, 0])[1] == "hlg":
        r["video"]["hdr"] = False                     # a prévia já sai na cor certa: o aviso de HDR não vale mais
    if r.get("video") and PJ["video"].get("corte"):
        r["video"]["corte"] = True
    return r


def out_folder(settings):
    c = PJ["video"].get("corte")
    if not c or (settings.get("dest") == "custom" and settings.get("outDir")):
        return _pasta(settings)
    p = os.path.dirname(c["path"])
    if not os.access(p, os.W_OK):
        p = os.path.join(os.path.expanduser("~"), "Movies", "Ilha")
    return p


def run_proc(args, base=0.0, span=1.0, *a, **k):
    return _rodar(args, FATIA[0] + base * FATIA[1], span * FATIA[1], *a, **k)


def do_export(opts, outputs, settings):
    """Com corte pendente, corte e legenda saem do original numa gravação só."""
    if outputs.get("mov") or outputs.get("mp4"):
        espera_mascara(opts)
    v = PJ["video"]
    c = v.get("corte")
    if not c:
        FATIA[:] = 0.0, 1.0
        return _exporta(opts, {k: x for k, x in outputs.items() if k != "cru"}, settings)
    if not PJ["words"]:
        raise RuntimeError("escreva ou transcreva a legenda antes de exportar")
    if not os.path.isfile(c["path"]):
        raise RuntimeError("não achei mais o vídeo original: " + c["path"])
    pesos = [(k, w) for k, w in (("mp4", 5), ("cru", 5), ("mov", 4), ("srt", .1)) if outputs.get(k)]
    if not pesos:
        raise RuntimeError("escolha pelo menos um arquivo para exportar")
    total, feito = sum(w for _, w in pesos), 0.0
    pasta, base = server.out_folder(settings), os.path.splitext(v["name"])[0]
    os.makedirs(pasta, exist_ok=True)
    try:
        for k, w in pesos:
            FATIA[:] = feito / total, w / total
            feito += w
            if k in ("mov", "srt"):
                _exporta(opts, {k: True}, settings)
                continue
            server.cleanup_work()
            vq = (outputs.get("vq") or "orig") if k == "mp4" else "orig"
            msg = "Cortando e gravando o vídeo legendado…" if k == "mp4" else "Gravando o vídeo cortado, sem legenda…"
            ass = server.write_ass(opts) if k == "mp4" else None
            dest = server.unique_path(pasta, base, "_legendado" if k == "mp4" else "", montar.planos(server, c, vq)[1])
            parte, tmp = dest + ".part", tempfile.mkdtemp(prefix="ilha_corte_")

            def rodar(args, de, ate, dur, m):
                server.TASK["msg"] = msg
                try:
                    server.run_proc(args, de, ate - de, dur, cwd=server.WORK)
                    return True
                except server.Cancelled:
                    raise
                except RuntimeError as e:
                    print("exportar:", e, flush=True)
                    return False
            try:
                falha = montar.grava(server, c, parte, rodar, tmp, vq, ass, msg)
                if falha:
                    raise RuntimeError(falha)
                os.replace(parte, dest)
            finally:
                shutil.rmtree(tmp, ignore_errors=True)
                if os.path.exists(parte):
                    os.remove(parte)
            server.TASK["outputs"].append({"kind": k, "path": dest, "size": os.path.getsize(dest)})
    finally:
        FATIA[:] = 0.0, 1.0


# ------------------------------------------------------------ texto atrás da pessoa (modelo "Atrás de mim")
MASC = {"path": None, "estado": None, "p": 0.0, "erro": "", "proc": None}
_ass, _escreve, _proxy = L.build_ass, server.write_ass, server.proxy_public


def build_ass(words, opts, W, H, *a, **k):
    """Guarda à parte os eventos que ficam atrás da pessoa."""
    AGORA.fundo = []
    txt = _ass(words, opts, W, H, *a, **k)
    AGORA.atras = txt[:txt.index("[Events]")] + "[Events]\nFormat: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n" + "\n".join(AGORA.fundo) + "\n" if AGORA.fundo else None
    AGORA.fundo = []
    return txt


def write_ass(opts, name=None, alpha=False, boxes=None, offset=0.0):
    nome = _escreve(opts, name, alpha, boxes, offset)
    t = getattr(AGORA, "atras", None)
    if t:
        with open(os.path.join(server.WORK, nome[:-4] + "_f.ass"), "w", encoding="utf-8") as f:
            f.write(L.to_alpha_ass(t) if alpha else t)
        mascara()
    return nome


def mascara():
    """Caminho da máscara do vídeo aberto, ou None enquanto ela é feita (em segundo plano, uma vez por vídeo)."""
    v = PJ["video"]
    d = os.path.join(os.path.expanduser("~/Library/Application Support/Ilha"), "mascaras")
    sai = os.path.join(d, PJ["key"] + ".mkv")
    if os.path.exists(sai):
        os.utime(sai)
        MASC.update(path=sai, estado="pronta")
        return sai
    if MASC["path"] == sai and MASC["estado"] in ("fazendo", "erro"):
        return None
    p = MASC["proc"]
    if p and p.poll() is None:
        p.terminate()
    os.makedirs(d, exist_ok=True)
    for x in sorted((os.path.join(d, n) for n in os.listdir(d)), key=os.path.getmtime, reverse=True)[4:]:
        os.remove(x)
    k = 540 / min(v["width"], v["height"])
    W, H = int(round(v["width"] * k / 2)) * 2, int(round(v["height"] * k / 2)) * 2
    fonte, dur, ff = server.src_path(), v["duration"], server.T["ffmpeg"]
    if os.environ.get("KIT_PESSOA"):                  # testes fora do Mac
        cmd = [ff, "-v", "error", "-y", "-i", os.environ["KIT_PESSOA"], "-vf", "scale=%d:%d,format=gray" % (W, H), "-c:v", "ffv1", "-g", "1", sai]
    elif sys.platform != "darwin":
        return None
    else:
        cmd = [sys.executable, os.path.join(AQUI, "pessoa.py"), ff, fonte, sai, str(W), str(H)]
    MASC.update(path=sai, estado="fazendo", p=0.0, erro="")

    def faz():
        t0 = time.time()
        p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        MASC["proc"], ult = p, ""
        for ln in p.stdout:
            if ln.strip().isdigit():
                MASC["p"] = min(.99, int(ln) / 30 / max(.1, dur))
            else:
                ult = ln.strip() or ult
        ok = p.wait() == 0 and os.path.exists(sai)
        if MASC["path"] == sai:
            MASC.update(estado="pronta" if ok else "erro", erro=ult)
        print("máscara:", "%.0f s" % (time.time() - t0) if ok else ult, flush=True)
    threading.Thread(target=faz, daemon=True).start()
    return None


def proxy_public():
    """A tela já acompanha a cópia leve: a máscara aproveita o mesmo aviso e redesenha quando fica pronta."""
    r = _proxy()
    if MASC["estado"] == "fazendo" and r["status"] != "running" and PJ["key"] and PJ["key"] in (MASC["path"] or ""):
        return {"status": "running", "progress": round(MASC["p"], 3), "pessoa": True}
    return r


def atras(a):
    """Onde a lista do ffmpeg desenha uma legenda com parte atrás da pessoa, monta as três camadas."""
    if not isinstance(a, list):
        return a
    a = list(a)
    for i, x in enumerate(a):
        if not isinstance(x, str) or ":fontsdir=fonts" not in x:
            continue
        n = [0]

        def troca(m):
            f = m.group(1)[:-4] + "_f.ass"
            masc = os.path.exists(os.path.join(server.WORK, f)) and mascara()
            if not masc:
                return m.group(0)
            n[0] += 1
            k, w = "q%d" % n[0], os.path.join(server.WORK, "mascara.mkv")
            if not os.path.islink(w) or os.readlink(w) != masc:
                if os.path.islink(w):
                    os.remove(w)
                os.symlink(masc, w)
            ss = float(a[a.index("-ss") + 1]) if "-ss" in a and a.index("-ss") < a.index("-i") else 0
            pix = a[a.index("-pix_fmt") + 1] if "-pix_fmt" in a else ""
            fmt = "gbrp" if "alphamerge" in x else "yuvj420p" if "yuvj420p" in x else "yuv420p10le" if "10" in pix else "yuv420p"
            t = re.search(r"scale=(\d+):(\d+)", x)
            W, H = t.groups() if t else (PJ["video"]["width"], PJ["video"]["height"])
            mov = "movie=mascara.mkv:seek_point=%.3f%s" % (max(0, ss - .1), "" if "-copyts" in a else ",setpts=PTS-%.3f/TB" % ss)
            # a máscara é posta em cima de um quadro do próprio vídeo, para ter exatamente os mesmos tempos
            g = ("format={F},split=3[{k}a][{k}b][{k}c];[{k}a]ass={f}:fontsdir=fonts[{k}t];{mov},scale={W}:{H}:flags=bicubic,format=gbrp[{k}m];"
                 "[{k}c]format=gbrp[{k}d];[{k}d][{k}m]overlay=format=gbrp:eof_action=repeat,").format(F=fmt, k=k, f=f, mov=mov, W=W, H=H)
            if fmt == "gbrp":
                g += "format=gbrp[{k}z];".format(k=k)
            else:
                dez = fmt.endswith("10le")
                g += ("extractplanes=g{d},split=2[{k}y][{k}u];[{k}u]scale=iw/2:ih/2,split=2[{k}v][{k}w];[{k}y][{k}v][{k}w]mergeplanes=0x001020:{p}{j}[{k}z];"
                      ).format(k=k, d=",format=gray10le" if dez else "", p="yuv420p10le" if dez else "yuv420p", j=",scale=in_range=pc:out_range=pc,format=yuvj420p" if fmt == "yuvj420p" else "")
            return g + "[{k}b][{k}t][{k}z]maskedmerge,{o}".format(k=k, o=m.group(0))
        a[i] = re.sub(r"ass=([\w.-]+\.ass):fontsdir=fonts", troca, x)
    return a


def espera_mascara(opts):
    """Antes de exportar, termina o recorte se o modelo precisar dele."""
    v = PJ["video"]
    L.build_ass(PJ["words"], opts, v["width"], v["height"])
    if not getattr(AGORA, "atras", None):
        return
    while not mascara():
        if MASC["estado"] != "fazendo":
            print("exportar sem máscara:", MASC["erro"], flush=True)
            raise RuntimeError("não consegui separar a pessoa do fundo. Escolha outro modelo de legenda" + (" (" + MASC["erro"] + ")" if MASC["erro"] else ""))
        server.TASK["msg"] = "Separando a pessoa do fundo… %d%%" % (MASC["p"] * 100)
        if server.TASK.get("cancel"):
            raise server.Cancelled()
        time.sleep(.4)


_minis = server.render_thumbs


def render_thumbs(opts):
    AGORA.mini = True
    try:
        return _minis(opts)
    finally:
        AGORA.mini = False


server.render_thumbs = render_thumbs
L.build_ass, server.write_ass, server.proxy_public = build_ass, write_ass, proxy_public


# ------------------------------------------------------------ cor da prévia: HDR do iPhone (HLG) e ajustes do Cortar
class Cor:
    """No lugar do subprocess do server: nas prévias (nunca na exportação) aplica o cubo de cor.py."""
    def __init__(self):
        self.la = threading.local()

    def __getattr__(self, n):
        return getattr(subprocess, n)

    def troca(self, a):
        tipo = getattr(self.la, "tipo", None)
        if not tipo or not isinstance(a, list) or "-vf" not in a:
            return a
        a, i = list(a), a.index("-vf") + 1
        if not a[i].startswith("scale=") or ",ass=" not in a[i]:
            return a
        c, h, ent = self.la.ajuste
        tam, resto = a[i].split(",", 1)
        a[i] = "%s:%s,format=gbrp16le,lut3d=%s,%s,%s" % (tam, ent, K.arquivo(c, h, tipo, server.WORK), K.TELA if tipo == "foto" else K.saida709(False), resto)
        return a

    def run(self, a, *x, **k):
        return subprocess.run(atras(self.troca(a)), *x, **k)

    def Popen(self, a, *x, **k):
        return subprocess.Popen(atras(self.troca(a)), *x, **k)


COR = server.subprocess = Cor()


def ajuste(tipo):
    """(cor, é HLG, como o vídeo foi gravado) da prévia atual, ou None se não precisa mexer."""
    v = PJ["video"] or {}
    c = v.get("corte") or {}
    if c.get("crua"):                                 # cópia do Cortar: código do original, matriz Rec.709
        return c.get("cor"), K.modo(c["v"]), "in_color_matrix=bt709:in_range=tv"
    if K.eh_hlg(v):
        return None, "hlg", K.entrada(v)
    if tipo == "foto" and (v.get("color") or {}).get("color_space") == "bt709":
        return None, "", K.entrada(v)              # a foto parada fica igual ao vídeo tocando
    return None


def com_cor(f, tipo):
    def g(*a, **k):
        COR.la.ajuste = ajuste(tipo)
        COR.la.tipo = tipo if COR.la.ajuste else None
        try:
            return f(*a, **k)
        except (OSError, ValueError) as e:
            print("cor:", e, flush=True)
            COR.la.ajuste = (None,) + COR.la.ajuste[1:] if COR.la.ajuste else None      # LUT sumiu: mostra sem a cor
            return f(*a, **k)
        finally:
            COR.la.tipo = None
    return g


server.render_frame, server.render_clip, server.start_play = com_cor(server.render_frame, "foto"), com_cor(server.render_clip, "video"), com_cor(server.start_play, "video")
server.open_video, server.public_video, server.out_folder, server.do_export, server.run_proc = open_video, public_video, out_folder, do_export, run_proc


def do_POST(self):
    if self.path not in ("/api/chunk-add", "/api/ilha-medidas", "/api/ilha-video"):
        return _post(self)
    b = self.rfile.read(int(self.headers.get("Content-Length") or 0))
    if not self._host_ok() or self.headers.get("X-K") != server.TOKEN:
        return self._send(403, {"error": "forbidden"})
    q = json.loads(b or b"{}")
    if self.path == "/api/ilha-video":
        v = PJ["video"] or {}
        return self._send(200, {"path": v.get("path"), "corte": bool(v.get("corte")), "ocupada": server.task_busy()})
    if self.path == "/api/ilha-medidas":
        return self._send(200, medidas(q))
    if not PJ["video"] or server.task_busy():
        return self._send(200, {"error": "Espere terminar e tente de novo." if PJ["video"] else "Abra um vídeo primeiro."})
    self._send(200, nova(q.get("opts"), q.get("t", 0)))


L.edit_range, server.set_chunk_time, server.chunks_payload, server.do_transcribe = edit_range, set_chunk_time, chunks_payload, do_transcribe
server.Handler.do_POST = do_POST
server.restore_last = lambda: None      # abre sempre sem vídeo; a transcrição volta se ele abrir o mesmo arquivo


def vigia_pai():
    """Sai junto com a Ilha, mesmo se ela fechar no meio da abertura."""
    while os.getppid() == PAI != 1:
        time.sleep(1)
    server.bridge_bye()
    os._exit(0)


threading.Thread(target=vigia_pai, daemon=True).start()
server.main()
