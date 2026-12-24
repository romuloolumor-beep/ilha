# -*- coding: utf-8 -*-
"""Arquivo de projeto da Ilha (.ilha): um zip com projeto.json (corte, cor, pontos de volume, legendas e estilo), a música e o LUT.
O vídeo não vai junto: o projeto guarda onde ele está e, se ele mudou de lugar, a tela pergunta."""
import hashlib
import json
import os
import shutil
import threading
import time
import zipfile

import cor as K
import corte as C
import legenda

TRAVA = threading.Lock()
SO_LEG = {"arq": None, "path": None}        # projeto só de legendas (vídeo aberto direto na aba Legendas)
_ULT = {}


def _lista():
    return os.path.join(os.path.dirname(C.PASTA), "projetos.json")


def recentes():
    try:
        with open(_lista(), encoding="utf-8") as f:
            return [x for x in json.load(f) if os.path.isfile(x["path"])][:8]
    except (OSError, ValueError, KeyError, TypeError):
        return []


def _lembra(path):
    v = [x for x in recentes() if x["path"] != path]
    v.insert(0, {"path": path, "nome": os.path.splitext(os.path.basename(path))[0], "quando": time.time()})
    os.makedirs(os.path.dirname(_lista()), exist_ok=True)
    with open(_lista(), "w", encoding="utf-8") as f:
        json.dump(v[:20], f, ensure_ascii=False)


def _video(path, dur):
    return {"path": path, "nome": os.path.basename(path), "tam": os.path.getsize(path) if os.path.exists(path) else 0, "dur": dur}


def _palavras(S, path):
    try:
        with open(S.proj_file(S.proj_key(path)), encoding="utf-8") as f:
            g = json.load(f)
        return {"words": g["words"], "lang": g.get("lang")}
    except (OSError, ValueError, KeyError):
        return None


def _conteudo(S, erro, so_leg):
    """(dados, {nome no zip: arquivo}) do que está aberto agora."""
    opts = S.load_settings().get("opts")
    if so_leg:
        leg = _palavras(S, SO_LEG["path"])
        return {"video": _video(SO_LEG["path"], 0), "corte": None, "aba": "leg", "legenda": leg and dict(leg, opts=opts)}, {}
    with C.TRAVA:
        if not C.P:
            raise erro("Abra um vídeo primeiro.")
        d = json.loads(json.dumps(C.dados()))
    anexos = {}
    for k in ("arq", "leg"):
        d.pop(k, None)
    if d.get("mus"):
        anexos["musica.m4a"], anexos["musica.onda"] = d["mus"]["copia"], d["mus"]["copia"] + ".onda"
    if (d.get("cor") or {}).get("lut"):
        anexos["lut.cube"] = d["cor"]["lut"]
        d["lut_nome"] = next((x["nome"] for x in C.luts() if x["path"] == d["cor"]["lut"]), None)
    with C.TRAVA:
        leg = C.ultima_legenda(S)
    if leg:
        leg.pop("dest")
    return {"video": _video(d["path"], C.P["dur"]), "corte": d, "aba": C.P.get("aba") or "cut", "legenda": leg and dict(leg, opts=opts)}, anexos


def grava(path, erro, so_leg=False, se_mudou=False):
    S = legenda.motor(erro)
    with TRAVA:
        d, anexos = _conteudo(S, erro, so_leg)
        txt = json.dumps(dict(d, ilha=1), ensure_ascii=False, sort_keys=True)
        marca = hashlib.sha1(txt.encode("utf-8")).hexdigest()
        if se_mudou and _ULT.get(path) == marca:
            return
        tmp = os.path.join(os.path.dirname(path), "." + os.path.basename(path) + ".parte")
        try:
            with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as z:
                z.writestr("projeto.json", txt)
                for n, a in anexos.items():
                    if os.path.exists(a):
                        z.write(a, n, zipfile.ZIP_STORED if n.endswith("m4a") else zipfile.ZIP_DEFLATED)
            os.replace(tmp, path)
        except OSError:
            if os.path.exists(tmp):
                os.remove(tmp)
            raise erro("Não consegui salvar o projeto nessa pasta. Escolha outra.")
        _ULT[path] = marca


def salva(q, pick, video_leg, erro):
    """Salva no arquivo do projeto; na primeira vez (ou em "salvar como") pergunta onde."""
    v = video_leg() if q.get("aba") == "leg" else None     # (caminho, veio do Cortar?)
    so_leg = bool(v) and not v[1]
    if so_leg:
        SO_LEG.update(path=v[0], arq=SO_LEG["arq"] if SO_LEG["path"] == v[0] else None)
    elif not C.P or q.get("aba") == "leg" and not v:
        raise erro("Abra um vídeo primeiro.")
    else:
        C.P["aba"] = "leg" if v else "cut"
    arq = SO_LEG["arq"] if so_leg else C.P.get("arq")
    if not arq or q.get("como") or not os.path.isdir(os.path.dirname(arq)):
        nome = os.path.splitext(os.path.basename(arq or (SO_LEG if so_leg else C.P)["path"]))[0]
        r = pick({"kind": "save", "prompt": "Onde salvar o projeto?", "name": nome + ".ilha"})
        if not r:
            return {"path": None}
        arq = r[0] if r[0].lower().endswith(".ilha") else r[0] + ".ilha"
    grava(arq, erro, so_leg)
    if not so_leg:
        with C.TRAVA:
            C.P["arq"] = arq
            C.guarda()
    else:
        SO_LEG["arq"] = arq
    _lembra(arq)
    return {"path": arq}


def sozinho(erro):
    """Depois da primeira vez, o arquivo acompanha o que muda."""
    for a, so_leg in ((C.P and C.P.get("arq"), False), (SO_LEG["arq"], True)):
        if a and os.path.isfile(a):
            try:
                grava(a, erro, so_leg, True)
            except Exception as e:  # noqa: BLE001
                print("projeto:", e, flush=True)


def abre(req, prog, cancelled, erro):
    arq = req["path"]
    try:
        z = zipfile.ZipFile(arq)
        d = json.loads(z.read("projeto.json"))
        assert d["ilha"] and d["video"]["path"]
    except (OSError, KeyError, ValueError, AssertionError, TypeError, zipfile.BadZipFile):
        raise erro("Não consegui abrir. Escolha um projeto salvo pela Ilha (.ilha).")
    S = legenda.motor(erro)
    sozinho(erro)                                          # guarda o projeto que estava aberto antes de trocar
    with z:
        v = d["video"]
        video = next((p for p in (req.get("video"), v["path"], os.path.join(os.path.dirname(arq), v["nome"])) if p and os.path.isfile(p)), None)
        if not video:
            return {"falta": v["nome"]}
        if req.get("video") and v["tam"] and os.path.getsize(video) != v["tam"] and (not v["dur"] or abs(S.probe(video)["duration"] - v["dur"]) > .2):
            raise erro("Esse não é o mesmo vídeo do projeto (" + v["nome"] + ").")
        leg, c, nomes = d.get("legenda"), d.get("corte"), z.namelist()
        if leg and leg.get("opts"):
            S.save_settings({"opts": leg["opts"]})
        if not c:
            SO_LEG.update(path=video, arq=arq)
            if leg:
                with open(S.proj_file(S.proj_key(video)), "w", encoding="utf-8") as f:
                    json.dump({"path": video, "words": leg["words"], "lang": leg["lang"]}, f)
            _lembra(arq)
            return {"so_leg": video}
        base = os.path.dirname(C.PASTA)
        c["path"], c["arq"] = video, arq
        c["aba"] = d.get("aba") or "cut"
        if c.get("mus") and "musica.m4a" in nomes:
            p = os.path.join(base, "musicas", os.path.basename(str(c["mus"]["id"])) + ".m4a")
            os.makedirs(os.path.dirname(p), exist_ok=True)
            for n, t in (("musica.onda", p + ".onda"), ("musica.m4a", p)):
                if not os.path.exists(t):
                    with z.open(n) as a, open(t + ".parte", "wb") as b:
                        shutil.copyfileobj(a, b)
                    os.replace(t + ".parte", t)
            c["mus"]["copia"] = p
        if (c.get("cor") or {}).get("lut"):
            p = os.path.join(base, "luts", os.path.basename(c["cor"]["lut"]))
            if "lut.cube" in nomes:
                b, n = z.read("lut.cube"), 2
                os.makedirs(os.path.dirname(p), exist_ok=True)
                while os.path.exists(p) and open(p, "rb").read() != b:
                    p, n = os.path.join(base, "luts", "%s %d.cube" % (os.path.splitext(os.path.basename(c["cor"]["lut"]))[0], n)), n + 1
                if not os.path.exists(p):
                    with open(p, "wb") as f:
                        f.write(b)
            c["cor"]["lut"] = p if os.path.exists(p) else None
            nome = c.pop("lut_nome", None)
            if nome and os.path.exists(p) and next(x["nome"] for x in C.luts() if x["path"] == p) == os.path.splitext(os.path.basename(p))[0] != nome:
                C.nomeia_lut(p, nome, erro)
    os.makedirs(C.PASTA, exist_ok=True)
    c["leg"] = None
    with open(os.path.join(C.PASTA, S.proj_key(video) + ".json"), "w", encoding="utf-8") as f:
        json.dump(c, f, ensure_ascii=False)
    C.abrir({"path": video}, prog, cancelled, erro)
    if leg:
        C.poe_legenda(S, leg)
    _lembra(arq)
    return dict(C.estado(), tem_leg=bool(leg), aba=c["aba"])
