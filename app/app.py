# -*- coding: utf-8 -*-
"""Ilha — janela própria. Roda junto o motor do painel do Premiere."""
import json
import os
import re
import secrets
import signal
import subprocess
import sys
import threading
import time
import unicodedata
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import arquivos as A
import corte as C
import projeto as J
import engine
import legenda
import motor as M
import licenca as L

BASE = os.path.dirname(os.path.abspath(__file__))
SUP = os.path.dirname(M.BR)
TOKEN = secrets.token_urlsafe(16)
CFG = os.path.join(SUP, "app.json")
Erro = M.Erro
MAC = sys.platform == "darwin"
SYNC = {"p": None, "name": ""}
LEG = {"proc": None, "url": None}
BAI = {"proc": None, "url": None}
BAI_L = threading.Lock()


def cfg():
    d = {"musicas": os.path.join(M.HOME, "Music", "Ilha")}
    try:
        d.update(json.load(open(CFG, encoding="utf-8")))
    except Exception:
        pass
    return d


# ------------------------------------------------------------ janelas de escolher arquivo
def osa(script, *args):
    r = subprocess.run(["/usr/bin/osascript", "-e", script] + list(args), capture_output=True, text=True)
    return [x for x in r.stdout.rstrip("\n").split("\n") if x] if r.returncode == 0 else []


TIPOS = {"media": '{"public.movie", "public.audio"}', "video": '{"public.movie"}', "audio": '{"public.audio"}',
         "projeto": '{"prproj", "xml"}', "xml": '{"xml"}', "lut": '{"cube"}', "ilha": '{"ilha"}'}


def pick(q):
    if os.environ.get("KIT_PICK"):                # testes
        return json.loads(os.environ["KIT_PICK"])[q["kind"]]
    k, msg = q["kind"], q.get("prompt") or "Escolha"
    head = "on run a\ntell current application to activate\ntry\n"
    if k == "folder":
        return osa(head + "return POSIX path of (choose folder with prompt (item 1 of a))\non error\nreturn \"\"\nend try\nend run", msg)
    if k == "save":
        return osa(head + "return POSIX path of (choose file name with prompt (item 1 of a) default name (item 2 of a))\non error\nreturn \"\"\nend try\nend run", msg, q["name"])
    return osa(head + "set t to \"\"\nrepeat with f in (choose file with prompt (item 1 of a) of type %s with multiple selections allowed)\n"
               "set t to t & POSIX path of f & linefeed\nend repeat\nreturn t\non error\nreturn \"\"\nend try\nend run" % TIPOS[k], msg)


def _nfc(s):
    return unicodedata.normalize("NFC", s)


def _confere(p, f, nome=True):
    """É o mesmo arquivo que a janela recebeu? (o Mac pode escrever o acento de dois jeitos: "Á" ou "A" + "´")"""
    try:
        s = os.stat(p)
    except OSError:
        return False
    if not os.path.isfile(p) or s.st_size != f["size"]:
        return False
    if _nfc(os.path.basename(p)) == _nfc(f["name"]):
        return True
    return not nome and abs(s.st_mtime * 1000 - f["mtime"]) < 3000


def soltos(files):
    """A janela só recebe nome, tamanho e data do arquivo arrastado. O caminho vem do próprio arrasto do macOS;
    se não vier, o Spotlight diz onde ele está."""
    arr = []
    if MAC:
        try:
            import janela_mac
            arr = janela_mac.arrastados()
        except Exception as e:  # noqa
            print("arrasto:", e, flush=True)
    out, lost = [], []
    for f in files:
        hit = next((p for p in arr if _confere(p, f)), None) or next((p for p in arr if _confere(p, f, False)), None)
        if not hit:
            try:
                r = subprocess.run(["/usr/bin/mdfind", "-name", f["name"]], capture_output=True, text=True, timeout=10)
                for p in r.stdout.splitlines():
                    if "/.Trash/" not in p and _confere(p, f) and abs(os.stat(p).st_mtime * 1000 - f["mtime"]) < 3000:
                        hit = p
                        break
            except Exception:
                pass
        (out if hit else lost).append(hit or f["name"])
    return {"paths": out, "lost": lost}


# ------------------------------------------------------------ tarefas
def sync(req, prog, cancelled):
    ff = M.ffmpeg()
    if req.get("xml"):
        with open(req["xml"], encoding="utf-8") as f:
            p = engine.Project(f.read(), os.path.basename(req["xml"]), req["xml"])
        if p.missing_files():
            p.relink_folder(os.path.dirname(req["xml"]))
        base = os.path.splitext(req["xml"])[0]
    else:
        lanes = []
        for i, l in enumerate(req["lanes"]):
            prog(0.01, "Abrindo os arquivos…")
            lanes.append([A.info(ff, x, Erro) for x in l])
        if len(lanes) < 2:
            raise Erro("Coloque pelo menos duas câmeras, ou uma câmera e o gravador.")
        pasta = os.path.dirname(lanes[0][0]["path"])
        base = os.path.join(pasta, os.path.basename(pasta))
        p = engine.Project(A.montar_xml(lanes, os.path.basename(pasta)))
    r = p.synchronize(ff, prog, cancelled)
    if not r["synced"]:
        raise Erro("Nenhum clipe casou com outro. Confira se gravaram o mesmo som e se cada câmera está na sua linha.")
    SYNC.update(p=p, name=os.path.basename(base) + " SYNC.xml")
    return dict(r, loose=[{"name": g["name"], "status": g["status"]} for g in p.groups if g["status"] != "ok"])


def religa(req, prog, cancelled):
    _, off = A.faltando(req["path"], Erro)
    if not off:
        raise Erro("Está tudo conectado nesse projeto.")
    r = M.do_find({"paths": off, "folder": req["folder"]}, prog, cancelled)
    out = None
    if r["found"]:
        prog(0.95, "Gravando a cópia do projeto…")
        out = A.religar(req["path"], r["found"], Erro)
    return {"n": len(r["found"]), "path": out, "doubt": r["doubt"], "lost": r["lost"]}


def audio(req, prog, cancelled):
    out, ff = [], M.ffmpeg()
    for i, p in enumerate(req["paths"]):
        if cancelled():
            raise Erro("Cancelado.")
        prog(0.05 + 0.9 * i / len(req["paths"]), "Tratando %s…" % os.path.basename(p))
        out.append(A.tratar(ff, p, req["opts"], Erro))
    return {"files": out}


def previa(req, prog, cancelled):
    d = A.info(M.ffmpeg(), req["path"], Erro)
    if not d["ch"]:
        raise Erro("Esse arquivo não tem áudio.")
    t = max(0.0, min(d["dur"] - 3, d["dur"] * float(req["pos"])))
    return M.do_preview({"clip": {"path": req["path"], "in": t, "dur": d["dur"] - t}, "opts": req["opts"]}, prog, cancelled)


M.JOBS.update(w_corte=lambda q, p, c: C.abrir(q, p, c, Erro), w_corte_salvar=lambda q, p, c: C.salvar(q, p, c, Erro),
              w_projeto_abrir=lambda q, p, c: J.abre(q, p, c, Erro), w_corte_passar=lambda q, p, c: C.passar(q, p, c, Erro),
              w_sync=sync, w_relink=religa, w_audio=audio, w_preview=previa)


def legendas():
    """Tela de legendas (motor embutido em leg/), num processo à parte."""
    if LEG["proc"] and LEG["proc"].poll() is None:
        return {"url": LEG["url"]}
    d = next((p for p in legenda.PASTAS if p and os.path.isfile(os.path.join(p, "server.py"))), None)
    if not d:
        raise Erro("Faltam arquivos da área de Legendas. Instale a Ilha de novo.")
    p = subprocess.Popen([sys.executable, "-u", os.path.join(BASE, "legendas_tela.py"), d], stdout=subprocess.PIPE,
                         stderr=subprocess.STDOUT, text=True, env=dict(os.environ, PYTHONDONTWRITEBYTECODE="1"))
    url, t0 = None, time.time()
    for ln in p.stdout:
        if ln.startswith("http://127.0.0.1:"):
            url = ln.strip()
            break
        if time.time() - t0 > 60:
            break
    if not url:
        p.terminate()
        raise Erro("A área de Legendas não abriu.")
    threading.Thread(target=lambda: [None for _ in p.stdout], daemon=True).start()
    LEG.update(proc=p, url=url)
    return {"url": url}


def levar(path):
    """Abre o vídeo cortado na tela de Legendas (a transcrição já foi gravada junto)."""
    u = legendas()["url"]
    k = re.search(r'const K = "([^"]+)"', urllib.request.urlopen(u, timeout=20).read().decode("utf-8")).group(1)
    r = urllib.request.Request(u + "api/open", json.dumps({"path": path}).encode(), {"X-K": k, "Content-Type": "application/json"})
    d = json.load(urllib.request.urlopen(r, timeout=90))
    if d.get("error"):
        raise Erro("As Legendas não conseguiram abrir o vídeo cortado.")
    return {}


def estado_leg():
    """O que a tela de Legendas tem aberto e se está exportando, ou {}."""
    if not LEG["url"] or not LEG["proc"] or LEG["proc"].poll() is not None:
        return {}
    k = re.search(r'const K = "([^"]+)"', urllib.request.urlopen(LEG["url"], timeout=20).read().decode("utf-8")).group(1)
    r = urllib.request.Request(LEG["url"] + "api/ilha-video", b"{}", {"X-K": k, "Content-Type": "application/json"})
    return json.load(urllib.request.urlopen(r, timeout=20))


def livre():
    """Dá para fechar? Uma exportação em andamento termina antes."""
    try:
        return M.T["status"] != "running" and not estado_leg().get("ocupada")
    except Exception as e:  # noqa: BLE001
        print("livre:", e, flush=True)
        return True


def video_leg():
    """(vídeo aberto na tela de Legendas, se ele veio do Cortar), ou None."""
    d = estado_leg()
    return (d["path"], d["corte"]) if d.get("path") else None


def baixar():
    """DOW LINK dentro da Ilha (pasta baixar/), com ajustes e lista separados do app DOW LINK."""
    with BAI_L:
        if BAI["proc"] and BAI["proc"].poll() is None:
            return {"url": BAI["url"]}
        p = subprocess.Popen([sys.executable, "-u", os.path.join(BASE, "baixar", "server.py"), "--sem-janela", "--ilha"],
                             stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                             env=dict(os.environ, PYTHONDONTWRITEBYTECODE="1", DOWLINK_DADOS=os.path.join(SUP, "baixar")))
        url = None
        for ln in p.stdout:
            if ln.startswith("DOW LINK em http://127.0.0.1:"):
                url = ln.split()[3] + "?ilha"
                break
            print("baixar:", ln.rstrip(), flush=True)
        if not url:
            p.terminate()
            raise Erro("A área de Baixar não abriu.")
        threading.Thread(target=lambda: [print("baixar:", x.rstrip(), flush=True) for x in p.stdout], daemon=True).start()
        BAI.update(proc=p, url=url)
        return {"url": url}


def licenca_api(c, q):
    try:
        if c == "estado":
            return L.estado(forcar=not q.get("cache"))
        if c == "codigo":
            return L.codigo(q.get("email"))
        if c == "entrar":
            return L.entrar(q.get("email"), q.get("code"))
        if c == "sair":
            return L.sair()
        if c == "abrir":
            u = str(q.get("url") or "")
            if u.startswith("https://"):
                import webbrowser
                webbrowser.open(u)
            return {}
    except ValueError as e:
        raise Erro(str(e))
    raise Erro("Pedido desconhecido.")


def pede(c, q):
    if c.startswith("licenca/"):
        return licenca_api(c[8:], q)
    if c != "init" and not L.liberado():
        raise Erro("Entre com o e-mail da sua assinatura para usar a Ilha.")
    if c == "init":
        return {"cfg": cfg(), "v": "2.9"}
    if c == "pick":
        return {"paths": pick(q)}
    if c == "soltos":
        return soltos(q["files"])
    if c == "set":
        d = cfg()
        d["musicas"] = q["musicas"]
        json.dump(d, open(CFG, "w", encoding="utf-8"))
        return {}
    if c == "scan":
        t, off = A.faltando(q["path"], Erro)
        return {"total": len(t), "off": off}
    if c == "save_sync":
        if not SYNC["p"]:
            raise Erro("Sincronize primeiro.")
        r = pick({"kind": "save", "prompt": "Onde salvar o XML sincronizado?", "name": SYNC["name"]})
        if not r:
            return {"path": None}
        p = r[0] if r[0].lower().endswith(".xml") else r[0] + ".xml"
        with open(p, "wb") as f:
            f.write(SYNC["p"].export_xml())
        return {"path": p}
    if c == "play":
        M.stop_play()
        if MAC:
            M.PLAY = subprocess.Popen(["/usr/bin/afplay", q["path"]])
        return {}
    if c == "reveal":
        if MAC and os.path.exists(q["path"]):
            subprocess.Popen(["/usr/bin/open", "-R", q["path"]])
        return {}
    if c == "painel":
        p = os.path.join(BASE, "..", "Ilha - Premiere.ccx")
        if MAC:
            subprocess.Popen(["/usr/bin/open", os.path.abspath(p)])
        return {}
    if c == "legendas":
        return legendas()
    if c == "medida":
        d = dict(cfg(), corte=max(0, int(q.get("corte") or 0)))
        with open(CFG, "w", encoding="utf-8") as f:
            json.dump(d, f)
        return {}
    if c == "corte":
        return C.estado()
    if c == "corte_mudar":
        return C.mudar(q, Erro)
    if c == "corte_fechar":
        return C.fechar()
    if c == "cor":
        return C.mexe_cor(q, Erro)
    if c == "musica":
        return C.poe_musica(q["path"], Erro)
    if c == "onda":
        return C.onda(Erro)
    if c == "lut_nome":
        return C.nomeia_lut(q["path"], q["nome"], Erro)
    if c == "cor_luts":
        return C.traz_luts(q["paths"], Erro)
    if c == "projeto_salvar":
        return J.salva(q, pick, video_leg, Erro)
    if c == "projetos":
        return {"lista": J.recentes()}
    if c == "levar":
        return levar(q["path"])
    if c == "baixar":
        return baixar()
    return M.handle(dict(q, cmd=c))


class H(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *a):
        pass

    def out(self, code, b, t="application/json; charset=utf-8"):
        self.send_response(code)
        self.send_header("Content-Type", t)
        self.send_header("Content-Length", str(len(b)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(b)

    def ok(self):
        return (self.headers.get("Host") or "").split(":")[0] == "127.0.0.1"

    def video(self, mus=False):
        """Prévia da aba Cortar, em pedaços, como o player pede."""
        q = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
        p = C.P
        arq = p and ((p["mus"] or {}).get("copia") if mus else p["leve"])
        if not self.ok() or q.get("k") != [TOKEN] or not arq or not os.path.exists(arq):
            return self.out(404, b"{}")
        tam = os.path.getsize(arq)
        m = re.match(r"bytes=(\d*)-(\d*)$", self.headers.get("Range") or "")
        a, b = 0, tam - 1
        if m and m[1]:
            a, b = int(m[1]), min(int(m[2] or b), b)
        elif m and m[2]:
            a = max(0, tam - int(m[2]))
        if a > b:
            self.send_response(416)
            self.send_header("Content-Range", "bytes */%d" % tam)
            self.send_header("Content-Length", "0")
            return self.end_headers()
        self.send_response(206 if m else 200)
        self.send_header("Content-Type", "audio/mp4" if mus else "video/mp4")
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("Content-Length", str(b - a + 1))
        if m:
            self.send_header("Content-Range", "bytes %d-%d/%d" % (a, b, tam))
        self.end_headers()
        try:
            with open(arq, "rb") as f:
                f.seek(a)
                falta = b - a + 1
                while falta > 0:
                    x = f.read(min(262144, falta))
                    if not x:
                        break
                    self.wfile.write(x)
                    falta -= len(x)
        except OSError:                       # o player troca de ponto e larga o pedido no meio
            self.close_connection = True

    def do_GET(self):
        if self.path.startswith("/corte.mp4"):
            return self.video()
        if self.path.startswith("/musica.m4a"):
            return self.video(True)
        if self.path.startswith("/corte-tira.jpg"):
            q = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
            if not self.ok() or q.get("k") != [TOKEN]:
                return self.out(403, b"{}")
            try:
                return self.out(200, C.quadrinhos(Erro), "image/jpeg")
            except Erro:
                return self.out(404, b"{}")
        n = {"/": ("janela.html", "text/html; charset=utf-8"), "/logo.png": ("logo.png", "image/png"),
             "/fundo.jpg": ("fundo.jpg", "image/jpeg"), "/regua.mp4": ("regua.mp4", "video/mp4")}.get(urllib.parse.urlparse(self.path).path)
        if not n or not self.ok():
            return self.out(404, b"{}")
        b = open(os.path.join(BASE, n[0]), "rb").read()
        self.out(200, b.replace(b"__TOKEN__", TOKEN.encode()) if n[0].endswith("html") else b, n[1])

    def do_POST(self):
        if not self.ok() or self.headers.get("X-K") != TOKEN:
            return self.out(403, b"{}")
        try:
            q = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}")
            r = dict(pede(self.path[5:], q), ok=True)
        except (Erro, engine.SyncError) as e:
            r = {"ok": False, "error": str(e)}
        except Exception as e:
            import traceback
            traceback.print_exc()
            r = {"ok": False, "error": "Erro inesperado: %s" % e}
        self.out(200, json.dumps(r, ensure_ascii=False).encode())


def fecha(*_):
    M.stop_play()
    J.sozinho(Erro)
    for x in (LEG, BAI):
        if x["proc"] and x["proc"].poll() is None:
            x["proc"].terminate()
    os._exit(0)


def acompanha():      # o arquivo do projeto acompanha o que muda
    while True:
        time.sleep(5)
        if M.T["status"] != "running":
            J.sozinho(Erro)


def ponte():          # o painel do Premiere continua atendido enquanto a janela está aberta
    while True:
        try:
            M.main()
        except Exception as e:
            print("ponte:", e, flush=True)
        time.sleep(5)


def main():
    os.makedirs(SUP, exist_ok=True)
    threading.Thread(target=ponte, daemon=True).start()
    threading.Thread(target=acompanha, daemon=True).start()
    threading.Thread(target=L.estado, daemon=True).start()
    L.vigia()
    s = ThreadingHTTPServer(("127.0.0.1", int(os.environ.get("KIT_PORT") or 0)), H)
    s.daemon_threads = True
    url = "http://127.0.0.1:%d/" % s.server_address[1]
    signal.signal(signal.SIGTERM, fecha)
    import atexit
    atexit.register(lambda: LEG["proc"] and LEG["proc"].terminate())
    if not MAC:
        print(url, flush=True)
        return s.serve_forever()
    threading.Thread(target=s.serve_forever, daemon=True).start()
    import janela_mac
    janela_mac.abrir(url, "Ilha", os.path.abspath(os.path.join(BASE, "..", "Ilha.icns")), ao_fechar=fecha,
                     largura=1440, altura=920, pode_fechar=livre)


if __name__ == "__main__":
    main()
