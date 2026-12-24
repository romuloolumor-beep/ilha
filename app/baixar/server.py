#!/usr/bin/env python3
"""DOW LINK: baixa vídeos públicos do Instagram e do X. Python padrão + yt-dlp + ffmpeg.
Nunca usa conta, cookies ou sessão do navegador."""
import base64
import glob, json, os, re, secrets, shutil, signal, subprocess, sys, tempfile, threading, time, uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse

BASE = os.path.dirname(os.path.abspath(__file__))
MAC = sys.platform == "darwin"
os.environ["PATH"] = "/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:" + os.environ.get("PATH", "")
if os.environ.get("ILHA_BIN"):          # ffmpeg que vem dentro da Ilha tem a vez
    os.environ["PATH"] = os.environ["ILHA_BIN"] + ":" + os.environ["PATH"]
DADOS = os.environ.get("DOWLINK_DADOS") or os.path.expanduser("~/Library/Application Support/DOW LINK")
TMP = os.path.join(DADOS, "tmp")
AJUSTES = os.path.join(DADOS, "ajustes.json")
PASTA_PADRAO = os.path.expanduser("~/Downloads/DOW LINK")
TOKEN = secrets.token_urlsafe(16)
FFMPEG, FFPROBE = shutil.which("ffmpeg"), shutil.which("ffprobe")
LOCK = threading.RLock()
INFOS = {}  # id -> {url, json, thumb, dados}
JOB = {"status": "parado"}
ATUALIZANDO = threading.Lock()


class Aviso(Exception):
    """Erro com texto pronto para mostrar na tela."""


# ------------------------------------------------------------ ajustes e motor
def ler():
    d = {"pasta": PASTA_PADRAO, "modo": "video", "lista": []}
    try:
        with open(AJUSTES, encoding="utf-8") as f:
            d.update(json.load(f))
    except Exception:
        pass
    return d


def gravar(**k):
    with LOCK:
        d = ler()
        d.update(k)
        t = AJUSTES + ".tmp"
        with open(t, "w", encoding="utf-8") as f:
            json.dump(d, f, ensure_ascii=False)
        os.replace(t, AJUSTES)
    return d


def motor():
    """O yt-dlp fica nos dados do app, para poder ser atualizado sem reinstalar."""
    if os.environ.get("DOWLINK_MOTOR"):
        return [os.environ["DOWLINK_MOTOR"]]
    # com Python 3.10+ usa o yt-dlp em Python, que liga em 1 s; o executável pronto leva uns 10 s e fica de reserva
    py = sys.version_info >= (3, 10)
    nome = "yt-dlp.pyz" if py else "yt-dlp"
    meu, uso, marca = os.path.join(BASE, nome), os.path.join(DADOS, nome), os.path.join(DADOS, nome + ".txt")
    with LOCK:
        selo = str(os.path.getsize(meu)) + "-" + str(int(os.path.getmtime(meu)))
        try:
            with open(marca) as f:
                igual = f.read() == selo
        except OSError:
            igual = False
        if not igual or not os.path.exists(uso):
            shutil.copyfile(meu, uso + ".novo")
            os.chmod(uso + ".novo", 0o755)
            os.replace(uso + ".novo", uso)
            with open(marca, "w") as f:
                f.write(selo)
    return [sys.executable, uso] if py else [uso]


def comando(*args):
    c = motor() + ["--ignore-config", "--no-cookies", "--no-cookies-from-browser", "--no-warnings",
         "--ignore-errors", "--use-extractors", "instagram,twitter,twitter:amplify",  # não segue links de outros sites
         "--socket-timeout", "20", "--retries", "3"]
    if FFMPEG:
        c += ["--ffmpeg-location", os.path.dirname(FFMPEG)]
    return c + list(args)


def traduz(e):
    t = e.lower()
    print("erro do motor:", e.strip()[-600:], flush=True)
    if "unable to obtain file audio codec" in t or "requested format is not available" in t:
        return "Esse vídeo não tem som para baixar."
    if "no video" in t or "there is no video" in t or "no formats" in t:
        return "Esse post não tem vídeo. O DOW LINK baixa só vídeos."
    if any(x in t for x in ("login", "private", "cookies", "protected", "not granting access", "empty media response",
                            "nsfw", "age-restricted", "not authorized", "inappropriate", "certain audiences")):
        return "Esse vídeo não está liberado sem login. O DOW LINK baixa só o que é público."
    if "429" in t or "rate-limit" in t or "rate limit" in t or "too many" in t:
        return "O site limitou os downloads por agora. Espera alguns minutos e tenta de novo."
    if any(x in t for x in ("404", "not found", "suspended", "deleted", "unavailable", "no longer", "does not exist")):
        return "Não achei esse vídeo. Ele pode ter sido apagado ou o link está incompleto."
    if any(x in t for x in ("timed out", "resolve", "connection", "network", "offline")):
        return "Não consegui conectar. Confere a internet e tenta de novo."
    return "Não deu para baixar esse vídeo. Se acontecer com outros links, clica em Atualizar."


# ------------------------------------------------------------ link
def limpar_link(txt):
    m = re.search(r"(?<![\w.-])(?:https?://)?(?:(?:www|m|mobile)\.)?(?:instagram\.com|instagr\.am|twitter\.com|x\.com)/[^\s\"'<>]+", txt or "", re.I)
    if not m:
        raise Aviso("Cola um link do Instagram ou do X.")
    u = m.group(0)
    p = urlparse(u if re.match(r"https?://", u, re.I) else "https://" + u)
    host = (p.hostname or "").lower()
    if re.fullmatch(r"(?:(?:www|m)\.)?(?:instagram\.com|instagr\.am)", host):
        s = re.match(r"/share/(?:(?:reel|p)/)?([\w-]+)", p.path)
        if s:
            return abrir_share("https://www.instagram.com" + s.group(0) + "/")
        r = re.match(r"/(?:[\w.]+/)?(p|reels?|tv)/([\w-]+)", p.path)
        if r and r.group(2) != "audio":
            tipo = "reel" if r.group(1).startswith("reel") else r.group(1)
            return "https://www.instagram.com/%s/%s/" % (tipo, r.group(2)), "Instagram"
        if p.path.startswith("/stories/"):
            raise Aviso("Stories precisam de login. O DOW LINK baixa só reels e posts públicos.")
        raise Aviso("Esse link não é de um vídeo. Abre o reel ou o post e copia o link dele.")
    if re.fullmatch(r"(?:(?:www|mobile|m)\.)?(?:twitter\.com|x\.com)", host):
        r = re.match(r"/(?:i/(?:web/)?|\w+/)status(?:es)?/(\d+)", p.path)
        if r:
            return "https://x.com/i/status/" + r.group(1), "X"
        raise Aviso("Esse link não é de um post. Abre o post do vídeo e copia o link dele.")
    raise Aviso("Cola um link do Instagram ou do X.")


def abrir_share(u):
    r = subprocess.run(["curl", "-sIL", "-m", "15", "--max-redirs", "4", "--proto", "=https", "--proto-redir", "=https",
                        "-o", os.devnull, "-w", "%{url_effective}", "--", u], capture_output=True, text=True)
    if re.search(r"instagram\.com/(?:[\w.]+/)?(?:p|reels?|tv)/", r.stdout) and "/share/" not in r.stdout:
        return limpar_link(r.stdout)
    raise Aviso("Não consegui abrir esse link de compartilhamento. Abre o vídeo e copia o link de dentro dele.")


def entradas(d):
    return [e for e in (d.get("entries") or []) if e] if d.get("_type") == "playlist" else [d]


def corta(t, n=60):
    return t if len(t) <= n else (t[:n + 1].rsplit(" ", 1)[0] if " " in t[:n + 1] else t[:n])


def nome_para(d):
    autor = d.get("channel") or d.get("uploader_id") or d.get("uploader") or ""
    txt = re.sub(r"https?://\S+|#\w+", "", d.get("description") or "").strip().split("\n")[0]
    txt = txt or ("" if re.match(r"Video \d+$|Video by", d.get("title") or "") else d.get("title") or "")
    n = " - ".join(x for x in (autor.strip(), corta(txt.strip())) if x) or "video " + str(d.get("id") or "")
    n = re.sub(r"[\x00-\x1f/\\:*?\"<>|%]", " ", n)
    n = re.sub(r"\s+", " ", n).strip(" .")
    return n.encode("utf-8")[:180].decode("utf-8", "ignore").strip(" .") or "video"


def analisar(txt):
    url, site = limpar_link(txt)
    try:
        r = subprocess.run(comando("-J", "--", url), capture_output=True, text=True, timeout=90)
        if "429" in r.stderr:  # limite passageiro do Instagram: espera um pouco e tenta mais uma vez
            time.sleep(5)
            r = subprocess.run(comando("-J", "--", url), capture_output=True, text=True, timeout=90)
    except subprocess.TimeoutExpired:
        raise Aviso("O site demorou demais para responder. Tenta de novo.")
    try:
        d = json.loads(r.stdout)
    except ValueError:
        d = None
    if not d:
        raise Aviso(traduz(r.stderr))
    es = [e for e in entradas(d) if e.get("formats") or e.get("url")]
    if not es:
        raise Aviso("Esse post não tem vídeo. O DOW LINK baixa só vídeos.")
    e = es[0]
    tam = [(f.get("width") or 0, f.get("height") or 0) for f in e.get("formats") or []]
    w, h = max(tam, key=lambda a: a[0] * a[1]) if tam else (0, 0)
    ident = uuid.uuid4().hex[:12]
    arq = os.path.join(TMP, ident + ".json")
    with open(arq, "w", encoding="utf-8") as f:
        json.dump(d, f)
    dados = {"id": ident, "site": site, "nome": nome_para(e), "quantos": len(es), "dur": e.get("duration"),
             "w": w, "h": h, "capa": bool(e.get("thumbnail"))}
    with LOCK:
        while len(INFOS) > 20:
            velho = INFOS.pop(next(iter(INFOS)))
            try:
                os.remove(velho["json"])
            except OSError:
                pass
        INFOS[ident] = {"url": url, "json": arq, "thumb": e.get("thumbnail"), "nomes": [nome_para(x) for x in es],
                        "site": site}
    return dados


# ------------------------------------------------------------ download
class Cancelado(Exception):
    pass


def rodar(job, args):
    p = subprocess.Popen(args, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, encoding="utf-8",
                         errors="replace", start_new_session=True)
    job["proc"] = p
    if job["cancelar"]:
        matar(p)
    fim = []
    for l in p.stdout:
        l = l.strip()
        m = re.match(r"DL\|([\d.]+|NA)\|([\d.]+|NA)\|([\d.]+|NA)", l)
        if m:
            b, t, te = [0 if x == "NA" else float(x) for x in m.groups()]
            t = t or te
            if t:
                job["prog"] = min(1, b / t)
            job["fase"] = "Baixando"
        elif l.startswith(("[Merger]", "[ExtractAudio]")):
            job["fase"], job["prog"] = "Finalizando", 1
        elif l:
            fim = (fim + [l])[-12:]
    p.wait()
    job["proc"] = None
    if job["cancelar"]:
        raise Cancelado()
    return p.returncode, "\n".join(fim)


def matar(p):
    try:
        os.killpg(p.pid, signal.SIGTERM)
    except OSError:
        pass


def trilhas(arq):
    r = subprocess.run([FFPROBE, "-v", "error", "-show_entries", "stream=codec_type,codec_name", "-of", "json", arq],
                       capture_output=True, text=True)
    return {s["codec_type"]: s["codec_name"] for s in json.loads(r.stdout or "{}").get("streams", []) if "codec_name" in s}


def livre(pasta, nome, ext):
    p, n = os.path.join(pasta, nome + ext), 2
    while os.path.exists(p):
        p, n = os.path.join(pasta, "%s (%d)%s" % (nome, n, ext)), n + 1
    return p


def baixar(job, info, modo, pasta):
    dirt = tempfile.mkdtemp(prefix="dl-", dir=TMP)
    try:
        if not FFMPEG or not FFPROBE:
            raise Aviso("Falta o ffmpeg neste Mac. Ele é usado para juntar vídeo e áudio.")
        try:
            os.makedirs(pasta, exist_ok=True)
            with tempfile.TemporaryFile(dir=pasta):
                pass
        except OSError:
            raise Aviso("Não consigo salvar nessa pasta. Escolhe outra em Trocar pasta.")
        op = ["--newline", "--no-mtime", "--progress", "--progress-template",
              "download:DL|%(progress.downloaded_bytes)s|%(progress.total_bytes)s|%(progress.total_bytes_estimate)s",
              "-o", os.path.join(dirt, "%(playlist_index|1)03d.%(ext)s")]
        if modo == "audio":
            op += ["-f", "ba/b", "-x", "--audio-format", "mp3", "--audio-quality", "0"]
        else:
            op += ["-f", "bv*+ba/b", "-S", "res,fps,vcodec:h264,acodec:m4a", "--merge-output-format", "mp4/mkv"]
        cod, log = rodar(job, comando(*op, "--load-info-json", info["json"]))
        def feitos():
            return sorted(f for f in glob.glob(os.path.join(dirt, "*"))
                          if (f.endswith(".mp3") if modo == "audio" else not f.endswith((".part", ".ytdl", ".json"))))
        if cod and not feitos() and "unable to obtain file audio codec" not in log:
            # os endereços do arquivo vencem depois de um tempo: lê o link de novo
            for f in glob.glob(os.path.join(dirt, "*")):
                os.remove(f)
            cod, log = rodar(job, comando(*op, "--", info["url"]))
        arqs = feitos()
        if not arqs:
            raise Aviso(traduz(log))
        saidas = []
        for i, f in enumerate(arqs):
            nome = info["nomes"][min(i, len(info["nomes"]) - 1)] + (" %d" % (i + 1) if len(arqs) > 1 else "")
            ext = ".mp3"
            if modo != "audio":
                ext, t = ".mp4", trilhas(f)
                v_ok = t.get("video") in ("h264", "hevc")
                a_ok = t.get("audio") in (None, "aac", "mp3")
                if not (v_ok and a_ok and f.endswith(".mp4")):  # o Premiere não abre VP9/AV1 direito
                    job["fase"], job["prog"] = "Convertendo para o Premiere", 1
                    novo = f + ".ok.mp4"
                    cv = ["-c:v", "copy"] if v_ok else ["-c:v", "libx264", "-preset", "fast", "-crf", "17", "-pix_fmt", "yuv420p"]
                    ca = ["-c:a", "copy"] if a_ok else ["-c:a", "aac", "-b:a", "256k"]
                    c, lg = rodar(job, [FFMPEG, "-v", "error", "-nostdin", "-y", "-i", f, "-map", "0:v:0", "-map", "0:a:0?"]
                                  + cv + ca + ["-movflags", "+faststart", novo])
                    if c:
                        print(lg, flush=True)
                        raise Aviso("Baixou, mas não consegui converter esse vídeo.")
                    f = novo
            dest = livre(pasta, nome, ext)
            shutil.move(f, dest)
            saidas.append(dest)
        with LOCK:
            novos = [{"arq": s, "modo": modo, "site": info["site"]} for s in saidas]
            gravar(lista=(novos + ler()["lista"])[:30])
        job.update(status="pronto", saidas=saidas, total=len(info["nomes"]), prog=1)
    except Cancelado:
        job["status"] = "cancelado"
    except Aviso as e:
        job.update(status="erro", erro=str(e))
    except Exception as e:
        print("falha:", repr(e), flush=True)
        job.update(status="erro", erro="Não deu para salvar o arquivo. Confere o espaço no disco e tenta de novo.")
    finally:
        shutil.rmtree(dirt, ignore_errors=True)


def ocupado():
    return JOB.get("status") == "baixando"


def atualizar():
    if ocupado() or not ATUALIZANDO.acquire(blocking=False):
        raise Aviso("Espera o download terminar para atualizar.")
    try:
        r = subprocess.run(motor() + ["--ignore-config", "-U"], capture_output=True, text=True, timeout=240)
        t = r.stdout + r.stderr
        print(t, flush=True)
        if r.returncode:
            raise Aviso("Não consegui atualizar agora. Confere a internet e tenta de novo.")
        return "O app já está atualizado." if "up to date" in t else "Atualizado. Pode tentar o link de novo."
    except subprocess.TimeoutExpired:
        raise Aviso("A atualização demorou demais. Tenta de novo.")
    finally:
        ATUALIZANDO.release()


def escolher_pasta():
    s = ('tell current application to activate\ntry\nset d to choose folder with prompt "Onde salvar os downloads?"\n'
         'on error\nreturn ""\nend try\nreturn POSIX path of d')
    r = subprocess.run(["osascript", "-e", s], capture_output=True, text=True)
    return r.stdout.strip()


def estado():
    with LOCK:
        d = ler()
        j = {k: JOB.get(k) for k in ("status", "fase", "prog", "erro", "saidas", "n", "total")}
    lista = [{"nome": os.path.basename(x["arq"]), "arq": x["arq"], "modo": x["modo"], "site": x["site"]}
             for x in d["lista"] if os.path.exists(x["arq"])]
    casa = os.path.expanduser("~")
    return {"job": j, "lista": lista[:8], "modo": d["modo"], "ffmpeg": bool(FFMPEG and FFPROBE),
            "pasta": d["pasta"].replace(casa, "", 1).strip("/").replace("/", " › ")}


# ------------------------------------------------------------ HTTP
class H(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *a):
        pass

    def env(self, cod, corpo, tipo="application/json; charset=utf-8"):
        if not isinstance(corpo, bytes):
            corpo = (corpo if isinstance(corpo, str) else json.dumps(corpo)).encode()
        self.send_response(cod)
        self.send_header("Content-Type", tipo)
        self.send_header("Content-Length", str(len(corpo)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self.wfile.write(corpo)

    def host_ok(self):
        return (self.headers.get("Host") or "").split(":")[0] == "127.0.0.1"

    def do_GET(self):
        if not self.host_ok():
            return self.env(403, {})
        if self.path.split("?")[0] == "/":
            with open(os.path.join(BASE, "index.html"), encoding="utf-8") as f:
                pag = f.read().replace("__TOKEN__", TOKEN)
            with open(os.path.join(BASE, "..", "fundo.jpg"), "rb") as f:      # mesmo fundo da janela da Ilha
                pag = pag.replace("__FUNDO__", "data:image/jpeg;base64," + base64.b64encode(f.read()).decode())
            return self.env(200, pag, "text/html; charset=utf-8")
        m = re.fullmatch(r"/capa/([0-9a-f]{12})", self.path)
        i = INFOS.get(m.group(1)) if m else None
        if i and (i["thumb"] or "").startswith("https://"):
            r = subprocess.run(["curl", "-sfL", "-m", "15", "--proto", "=https", "--proto-redir", "=https",
                                "--max-filesize", "8000000", "--", i["thumb"]], capture_output=True)
            if r.returncode == 0 and r.stdout:
                return self.env(200, r.stdout, "image/jpeg")
        return self.env(404, {})

    def do_POST(self):
        global JOB
        corpo = self.rfile.read(min(int(self.headers.get("Content-Length") or 0), 200000))
        if not self.host_ok() or self.headers.get("X-K") != TOKEN:
            return self.env(403, {})
        try:
            b = json.loads(corpo or b"{}")
            a = self.path
            if a == "/estado":
                return self.env(200, estado())
            if a == "/analisar":
                return self.env(200, analisar(str(b.get("link", ""))))
            if a == "/colar":
                r = subprocess.run(["pbpaste"], capture_output=True, env=dict(os.environ, LC_ALL="en_US.UTF-8"))
                return self.env(200, {"texto": r.stdout.decode("utf-8", "ignore").strip()[:2000]})
            if a == "/modo":
                gravar(modo="audio" if b.get("modo") == "audio" else "video")
                return self.env(200, {})
            if a == "/baixar":
                info = INFOS.get(b.get("id"))
                if not info:
                    raise Aviso("Cola o link de novo.")
                with LOCK:
                    if ocupado() or ATUALIZANDO.locked():
                        raise Aviso("Espera o que está em andamento terminar.")
                    modo = "audio" if b.get("modo") == "audio" else "video"
                    JOB = {"n": uuid.uuid4().hex, "status": "baixando", "fase": "Começando", "prog": 0,
                           "cancelar": False, "proc": None}
                    threading.Thread(target=baixar, args=(JOB, info, modo, ler()["pasta"]), daemon=True).start()
                return self.env(200, {"n": JOB["n"]})
            if a == "/cancelar":
                JOB["cancelar"] = True
                if JOB.get("proc"):
                    matar(JOB["proc"])
                return self.env(200, {})
            if a == "/atualizar":
                return self.env(200, {"ok": atualizar()})
            if a == "/pasta":
                p = escolher_pasta()
                if p:
                    gravar(pasta=p.rstrip("/") or "/")
                return self.env(200, {})
            if a == "/abrir":
                p = b.get("arq")
                if p and p in [x["arq"] for x in ler()["lista"]] and os.path.exists(p):
                    subprocess.Popen(["open", "-R", p])
                else:
                    os.makedirs(ler()["pasta"], exist_ok=True)
                    subprocess.Popen(["open", ler()["pasta"]])
                return self.env(200, {})
            return self.env(404, {})
        except Aviso as e:
            return self.env(200, {"erro": str(e)})
        except Exception as e:
            print("falha em", self.path, repr(e), flush=True)
            return self.env(200, {"erro": "Algo deu errado. Tenta de novo."})


def vigia_pai(pai):
    while os.getppid() == pai:
        time.sleep(1)
    if JOB.get("proc"):
        matar(JOB["proc"])
    os._exit(0)


def main():
    os.makedirs(DADOS, exist_ok=True)
    shutil.rmtree(TMP, ignore_errors=True)
    os.makedirs(TMP)
    srv = ThreadingHTTPServer(("127.0.0.1", int(os.environ.get("DOWLINK_PORTA", 0))), H)
    srv.daemon_threads = True
    url = "http://127.0.0.1:%d/" % srv.server_address[1]
    print("DOW LINK em", url, "| ffmpeg:", FFMPEG, flush=True)
    if "--ilha" in sys.argv:  # dentro da Ilha: sai junto com ela
        threading.Thread(target=vigia_pai, args=(os.getppid(),), daemon=True).start()
    if not MAC or "--sem-janela" in sys.argv:
        return srv.serve_forever()
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    threading.Thread(target=motor, daemon=True).start()
    import janela_mac
    janela_mac.abrir(url, "DOW LINK", os.path.join(BASE, "..", "DOWLINK.icns"), largura=560, altura=740,
                     pode_fechar=lambda: not ocupado())


if __name__ == "__main__":
    main()
