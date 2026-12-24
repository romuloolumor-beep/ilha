# -*- coding: utf-8 -*-
"""Aba Legendas: motor de legendas embutido na Ilha (pasta leg/: estilos, transcrição, ajustes e projetos).
Não precisa de nenhum outro app instalado."""
import json
import os
import sys
import threading
import time

PASTAS = [os.path.join(os.path.dirname(os.path.abspath(__file__)), "leg")]   # vem dentro da Ilha
S = None
TRAVA = threading.RLock()


def motor(erro):
    global S
    with TRAVA:
        if S is None:
            d = next((p for p in PASTAS if p and os.path.isfile(os.path.join(p, "server.py"))), None)
            if not d:
                raise erro("Faltam arquivos da área de Legendas. Instale a Ilha de novo.")
            sys.dont_write_bytecode = True        # não mexe dentro do outro app
            sys.path.insert(0, d)
            import server
            server.start_proxy = lambda: None
            server.CLOSED_FLAG = os.path.join(server.WORK, "sem_uso.flag")   # não muda o que o app reabre
            server.list_fonts()                   # troca pelas fontes do Mac, como o app faz
            S = server
        return S


def fora(path):
    """Antes conferia a janela do Legendas; agora o motor é só da Ilha, então nunca está "fora"."""
    return False
    try:
        with open(os.path.join(S.DATA, "premiere", "alive.json"), encoding="utf-8") as f:
            a = json.load(f)
        return time.time() - a["t"] < 6 and bool(a.get("video")) and os.path.abspath(a["video"]["path"]) == os.path.abspath(path)
    except Exception:
        return False


def abrir(path, erro):
    """Relê sempre do disco, porque o texto pode ter mudado na janela do app."""
    motor(erro)
    if not path or not os.path.isfile(path):
        raise erro("Transcreva esta sequência primeiro.")
    r = S.open_video(path)
    if r.get("error"):
        raise erro("Não consegui ler o vídeo da sequência.")
    return r


def opcoes():
    return S.load_settings()["opts"]


def pede(q, erro):
    c = q["cmd"]
    motor(erro)
    with TRAVA:
        if c == "leg_styles":
            return {"styles": [{k: t.get(k) for k in ("id", "nome", "desc", "pack", "accent")} for t in S.L.TEMPLATES],
                    "palette": S.L.PALETTE, "opts": opcoes()}
        if c == "leg_thumbs":
            return S.render_thumbs(opcoes())
        if c == "leg_set":
            o = opcoes()
            o.update(q["opts"])
            if o.get("tpl") not in S.L.TPL:
                o["tpl"] = S.L.DEFAULT_TPL
            S.save_settings({"opts": o})
            return {"opts": o}
        v = abrir(q.get("path"), erro)
        o = opcoes()
        if c == "leg_edit":
            if fora(q["path"]):
                raise erro("Esta sequência está aberta em outra janela. Feche lá para editar aqui.")
            ws, a, b = S.PROJECT["words"], int(q["a"]), int(q["b"])
            atual = {x["a"]: x for x in S.chunks_payload(o)}
            if a not in atual or atual[a]["b"] != b or atual[a]["text"] != q["old"]:
                raise erro("As legendas mudaram nesse meio-tempo. Já atualizei a lista; confira e edite de novo.")
            S.PROJECT["words"] = S.L.clean_words(S.L.edit_range(ws, a, b, str(q["text"])))
            S.save_project()
        if c in ("leg_state", "leg_edit"):
            d = v["defaults"][o["tpl"] if o["tpl"] in v["defaults"] else S.L.DEFAULT_TPL]
            return {"chunks": S.chunks_payload(o), "opts": o, "defaults": d, "duration": v["video"]["duration"], "fora": fora(q["path"])}
        if c == "leg_frame":
            return S.render_frame(float(q["t"]), o)
    raise erro("pedido desconhecido")


def _acompanha(kind, fn, args, prog, cancelled, erro):
    if not S.start_task(kind, fn, *args):
        raise erro("As legendas ainda estão terminando outra tarefa.")
    while S.TASK["status"] == "running":
        if cancelled() and not S.TASK["cancel"]:
            S.TASK["cancel"] = True
            if S.TASK.get("proc"):
                S.TASK["proc"].terminate()
        prog(S.TASK["progress"] or 0.02, S.TASK["msg"])
        time.sleep(0.2)
    if S.TASK["status"] == "cancelled":
        raise erro("Cancelado.")
    if S.TASK["status"] == "error":
        e = S.TASK["error"] or "Não deu certo."
        raise erro(e[0].upper() + e[1:])


def transcrever(req, prog, cancelled, erro):
    motor(erro)
    S.T = S.tools()
    st = S.load_settings()
    mod = st["model"] if S.model_have(st["model"]) else next((m["id"] for m in S.WHISPER_MODELS if S.model_have(m["id"])), None)
    if not S.T["whisper"] or not mod:
        raise erro("Falta o transcritor. Abra a aba Legendas e baixe o modelo de voz por lá.")
    with TRAVA:
        abrir(req["path"], erro)
        _acompanha("transcribe", S.do_transcribe, (st["lang"], mod), prog, cancelled, erro)
        return {"words": len(S.PROJECT["words"])}


def exportar(req, prog, cancelled, erro):
    with TRAVA:
        abrir(req["path"], erro)
        if not S.has_ass():
            raise erro("O ffmpeg deste Mac não desenha legendas. Abra a aba Legendas e clique em instalar o que falta.")
        os.makedirs(req["outDir"], exist_ok=True)
        _acompanha("export", S.do_export, (opcoes(), {"mov": True}, {"dest": "custom", "outDir": req["outDir"]}), prog, cancelled, erro)
        return {"path": next(o["path"] for o in S.TASK["outputs"] if o["kind"] == "mov")}
