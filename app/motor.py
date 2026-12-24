# -*- coding: utf-8 -*-
"""Ilha — motor em segundo plano do painel do Premiere.
Conversa por arquivos (sem rede): o painel grava req-<id>.json, o motor responde em res-<id>.json."""
import html, json, os, re, shutil, ssl, subprocess, sys, threading, time, unicodedata
import urllib.error, urllib.parse, urllib.request
import engine
import legenda
import voz

HOME = os.path.expanduser("~")
BR = os.environ.get("KIT_DIR") or os.path.join(HOME, "Library", "Application Support", "Ilha", "ponte")
DOWN = os.environ.get("KIT_DOWN") or os.path.join(HOME, "Downloads")
os.environ["PATH"] = "/opt/homebrew/bin:/usr/local/bin:" + os.environ.get("PATH", "")
if os.environ.get("ILHA_BIN"):          # ffmpeg que vem dentro da Ilha tem a vez
    os.environ["PATH"] = os.environ["ILHA_BIN"] + ":" + os.environ["PATH"]
AUDIO = (".mp3", ".wav", ".aif", ".aiff", ".m4a", ".flac", ".ogg", ".aac")
MAXB = 800 * 1024 * 1024
UA = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/18.0 Safari/605.1.15"
STREAM = ("youtube.com", "youtu.be", "spotify.com", "deezer.com", "music.apple.com", "tidal.com",
          "soundcloud.com", "instagram.com", "tiktok.com", "facebook.com")
CONTA = ("artlist.io", "epidemicsound.com", "musicbed.com", "envato.com", "audiojungle.net",
         "motionarray.com", "soundstripe.com", "premiumbeat.com")


class Erro(Exception):
    pass


def ffmpeg():
    p = shutil.which("ffmpeg")
    if p:
        return p
    try:
        import imageio_ffmpeg
        return imageio_ffmpeg.get_ffmpeg_exe()
    except Exception:
        raise Erro("Não achei o ffmpeg neste Mac.")


T = {"id": 0, "kind": "", "status": "idle", "progress": 0, "msg": "", "error": None, "result": None, "cancel": False}


def start(kind, fn, req):
    global T
    if T["status"] == "running":
        raise Erro("Ainda estou terminando a tarefa anterior.")
    t = {"id": T["id"] + 1, "kind": kind, "status": "running", "progress": 0.02, "msg": "", "error": None,
         "result": None, "cancel": False}
    T = t

    def prog(p, m):
        t["progress"], t["msg"] = p, m

    def run():
        try:
            t["result"] = fn(req, prog, lambda: t["cancel"])
            t["status"] = "done"
        except (Erro, engine.SyncError) as e:
            t["error"], t["status"] = str(e), "error"
        except Exception as e:
            import traceback
            traceback.print_exc()
            t["error"], t["status"] = "Erro inesperado: %s" % e, "error"
    threading.Thread(target=run, daemon=True).start()
    return t["id"]


# ------------------------------------------------------------ sincronizar
class Seq(engine.Project):
    """Mesmo motor do Sync, alimentado pela timeline aberta em vez de um XML. Tempos em quadros."""

    def __init__(self, clips, fps):
        self.fps, self.relink, self.name, self.source_name, self.source_path = fps, {}, "", "", None
        self.files, self.clips, self.rows = {}, [], []
        self.tracks = {"video": [], "audio": []}
        ids = {}
        for d in clips:
            c = engine.Clip()
            c.el, c.id, c.name, c.kind = None, d["id"], d["name"], d["kind"]
            c.track = c.row = d["track"]
            c.start, c.end, c.inp, c.out, c.fps = d["start"], d["end"], d["in"], d["out"], fps
            c.gid, c.file_id = None, None
            if d.get("path"):
                c.file_id = ids.setdefault(d["path"], "f%d" % len(ids))
                self.files[c.file_id] = {"id": c.file_id, "path": d["path"], "name": os.path.basename(d["path"])}
            c.links = []
            # vídeo e áudio do mesmo arquivo, no mesmo lugar = um clipe só
            for o in self.clips:
                if c.file_id and o.file_id == c.file_id and abs(o.start - c.start) <= 1 and abs(o.inp - c.inp) <= 1:
                    c.links.append(o.id)
            if c.end > c.start:
                self.clips.append(c)
        if not self.clips:
            raise Erro("A sequência está vazia.")
        self._group()


def do_sync(req, prog, cancelled):
    p = Seq(req["clips"], float(req["fps"]))
    p.synchronize(ffmpeg(), prog, cancelled)
    st = [g["status"] for g in p.groups]
    if "ok" not in st:
        raise Erro("Nenhum clipe casou com outro. Confira se as câmeras gravaram o mesmo som e se cada uma está na sua trilha.")
    return {"groups": [{"ids": [c.id for c in g["clips"]], "name": g["name"], "delta": g["new_start"] - g["start"],
                        "status": g["status"]} for g in p.groups]}


# ------------------------------------------------------------ reconectar
def norm(s):
    return unicodedata.normalize("NFC", s).lower()


def do_find(req, prog, cancelled):
    root = req["folder"]
    if not os.path.isdir(root):
        raise Erro("Não consegui abrir essa pasta.")
    want = {}
    for p in req["paths"]:
        want.setdefault(norm(re.split(r"[\\/]", p)[-1]), [])
    n = 0
    for dp, dn, fn in os.walk(root):
        if cancelled():
            raise Erro("Cancelado.")
        dn[:] = [d for d in dn if not d.startswith(".")]
        n += 1
        if n % 50 == 1:
            prog(0.5, "Procurando em %s" % (os.path.basename(dp) or dp))
        for f in fn:
            if not f.startswith("._") and norm(f) in want:
                want[norm(f)].append(os.path.join(dp, f))
    found, doubt, lost = {}, [], []
    for p in req["paths"]:
        parts = [norm(x) for x in re.split(r"[\\/]", p) if x]
        cand = want[parts[-1]]

        def score(c):        # quantas pastas do fim do caminho batem com o original
            q = [norm(x) for x in c.split("/") if x]
            k = 0
            while k < min(len(q), len(parts)) and q[-1 - k] == parts[-1 - k]:
                k += 1
            return k
        if not cand:
            lost.append(p)
            continue
        best = max(map(score, cand))
        top = [c for c in cand if score(c) == best]
        if len(top) == 1:
            found[p] = top[0]
        else:                # C0001.MP4 existe em vários cartões: não chuta
            doubt.append(p)
    return {"found": found, "doubt": doubt, "lost": lost}


# ------------------------------------------------------------ músicas
def ctx():
    c = ssl.create_default_context()
    if os.path.exists("/etc/ssl/cert.pem"):
        c.load_verify_locations("/etc/ssl/cert.pem")
    return c


def host_in(h, lst):
    return any(h == d or h.endswith("." + d) for d in lst)


def check_url(u):
    p = urllib.parse.urlparse(u)
    h = (p.hostname or "").lower()
    if p.scheme not in ("http", "https") or not h:
        raise Erro("Cole um link completo, começando com https://")
    if host_in(h, STREAM):
        raise Erro("Daqui eu não baixo: as regras desse site não deixam e a música pode derrubar o vídeo do cliente. "
                   "Use um banco livre ou baixe no Artlist.")
    if host_in(h, CONTA):
        raise Erro("Esse site pede a sua conta. Baixe por lá no navegador e a música aparece aqui embaixo, em Downloads.")


def get(u):
    check_url(u)
    p = urllib.parse.urlsplit(u)
    u = urllib.parse.urlunsplit((p.scheme, p.netloc, urllib.parse.quote(p.path, safe="/%:@!$&'()*+,;=~"),
                                 urllib.parse.quote(p.query, safe="=&%/:?@!$'()*+,;~"), ""))
    try:
        r = urllib.request.urlopen(urllib.request.Request(u, headers={"User-Agent": UA, "Accept": "*/*"}), timeout=30, context=ctx())
    except urllib.error.HTTPError as e:
        if e.code in (401, 403, 429):
            raise Erro("O site não deixou baixar direto (erro %d). Baixe pelo navegador e traga pela lista de Downloads." % e.code)
        raise Erro("O link respondeu com erro %d." % e.code)
    except (urllib.error.URLError, OSError) as e:
        raise Erro("Não consegui abrir o link: %s" % getattr(e, "reason", e))
    check_url(r.geturl())
    return r


def audio_in_page(text, base):
    pats = [r'<meta[^>]+property=["\']og:audio(?::url|:secure_url)?["\'][^>]+content=["\']([^"\']+)',
            r'"contentUrl"\s*:\s*"([^"]+?\.(?:mp3|wav|flac|m4a|ogg|aiff?)[^"]*)"',
            r'<(?:audio|source)[^>]+src=["\']([^"\']+)',
            r'href=["\']([^"\']+?\.(?:wav|flac|mp3|m4a|aiff?|ogg)(?:\?[^"\']*)?)["\']']
    for p in pats:
        m = re.search(p, text, re.I)
        if m:
            return urllib.parse.urljoin(base, html.unescape(m.group(1)).replace("\\/", "/"))
    return None


def clean(name):
    name = re.sub(r'[\\/:*?"<>|\x00-\x1f]+', " ", name)
    return re.sub(r"\s+", " ", name.replace("_", " ")).strip(" .")[:90] or "musica"


def to_wav(src, dest, name):
    os.makedirs(dest, exist_ok=True)
    name = clean(name)
    out, n = os.path.join(dest, name + ".wav"), 2
    while os.path.exists(out):
        out, n = os.path.join(dest, "%s %d.wav" % (name, n)), n + 1
    tmp = out + ".parte"
    r = subprocess.run([ffmpeg(), "-v", "error", "-nostdin", "-y", "-i", src, "-vn", "-map", "0:a:0", "-ar", "48000",
                        "-c:a", "pcm_s24le", "-f", "wav", tmp], capture_output=True, text=True)
    if r.returncode or not os.path.exists(tmp) or os.path.getsize(tmp) < 1000:
        if os.path.exists(tmp):
            os.remove(tmp)
        raise Erro("Esse arquivo não tem áudio que eu consiga ler.")
    os.rename(tmp, out)
    return {"path": out, "name": os.path.basename(out), "seconds": (os.path.getsize(out) - 100) / (48000 * 3 * channels(out))}


def channels(p):
    with open(p, "rb") as f:
        b = f.read(200)
    i = b.find(b"fmt ")
    return max(1, int.from_bytes(b[i + 10:i + 12], "little"))


def do_download(req, prog, cancelled):
    url = req["url"].strip()
    prog(0.05, "Abrindo o link…")
    r = get(url)
    title = None
    if "html" in (r.headers.get("Content-Type") or "").lower():
        text = r.read(4_000_000).decode("utf-8", "replace")
        link = audio_in_page(text, r.geturl())
        if not link:
            raise Erro("Não achei um arquivo de música nessa página. Copie o link do botão de download, ou baixe pelo navegador e traga pela lista de Downloads.")
        m = re.search(r'property=["\']og:title["\'][^>]+content=["\']([^"\']+)', text) or re.search(r"<title[^>]*>([^<]+)", text)
        title = html.unescape(m.group(1)) if m else None
        r = get(link)
        if "html" in (r.headers.get("Content-Type") or "").lower():
            raise Erro("O link da música leva para outra página. Baixe pelo navegador e traga pela lista de Downloads.")
    if not title:
        cd = r.headers.get("Content-Disposition") or ""
        m = re.search(r"filename\*=UTF-8''([^;]+)", cd, re.I) or re.search(r'filename="?([^";]+)', cd, re.I)
        title = urllib.parse.unquote(m.group(1) if m else urllib.parse.urlparse(r.geturl()).path.split("/")[-1])
        title = re.sub(r"\.\w{2,4}$", "", title)
    total = int(r.headers.get("Content-Length") or 0)
    tmp = os.path.join(BR, "baixando.tmp")
    got = 0
    try:
        with open(tmp, "wb") as f:
            while True:
                if cancelled():
                    raise Erro("Cancelado.")
                b = r.read(262144)
                if not b:
                    break
                got += len(b)
                if got > MAXB:
                    raise Erro("Arquivo grande demais para ser uma música.")
                f.write(b)
                prog(0.1 + 0.75 * (got / total if total else 0.5), "Baixando… %.1f MB" % (got / 1048576))
        if total and got < total:
            raise Erro("O download parou no meio. Tente de novo.")
        prog(0.9, "Convertendo para WAV…")
        return to_wav(tmp, req["dest"], title)
    finally:
        if os.path.exists(tmp):
            os.remove(tmp)


def do_bring(req, prog, cancelled):
    prog(0.5, "Convertendo para WAV…")
    return to_wav(req["path"], req["dest"], os.path.splitext(os.path.basename(req["path"]))[0])


def recent():
    out = []
    try:
        for e in os.scandir(DOWN):
            if e.is_file() and e.name.lower().endswith(AUDIO) and not e.name.startswith("."):
                out.append({"path": e.path, "name": e.name, "t": e.stat().st_mtime})
    except OSError:
        return {"files": [], "error": "O Mac não deixou ler a pasta Downloads."}
    return {"files": sorted(out, key=lambda x: -x["t"])[:6]}


# ------------------------------------------------------------ áudio
PLAY = None


def stop_play():
    global PLAY
    if PLAY and PLAY.poll() is None:
        PLAY.terminate()
    PLAY = None


def do_voice(req, prog, cancelled):
    ff, out = ffmpeg(), []
    os.makedirs(req["dest"], exist_ok=True)
    for i, c in enumerate(req["clips"]):
        if cancelled():
            raise Erro("Cancelado.")
        prog(0.05 + 0.9 * i / len(req["clips"]), "Tratando %s…" % c["name"])
        b, k = clean(os.path.splitext(c["name"])[0]) + " - voz", 2
        p = os.path.join(req["dest"], b + ".wav")
        while os.path.exists(p):
            p, k = os.path.join(req["dest"], "%s %d.wav" % (b, k)), k + 1
        tmp = p + ".parte"
        try:
            voz.process(ff, req["opts"], c["path"], tmp, c["in"], c["dur"], Erro)
            os.rename(tmp, p)
        finally:
            if os.path.exists(tmp):
                os.remove(tmp)
        out.append({"id": c["id"], "path": p, "name": os.path.basename(p), "seconds": c["dur"]})
    return {"files": out}


def do_preview(req, prog, cancelled):
    global PLAY
    stop_play()
    c, tmp = req["clip"], os.path.join(BR, "previa.wav")
    prog(0.5, "Preparando 8 segundos…")
    voz.process(ffmpeg(), req["opts"], c["path"], tmp, c["in"], min(8.0, c["dur"]), Erro)
    if os.path.exists("/usr/bin/afplay"):
        PLAY = subprocess.Popen(["/usr/bin/afplay", tmp])
    return {}


JOBS = {"leg_transcribe": lambda r, p, c: legenda.transcrever(r, p, c, Erro),
        "leg_export": lambda r, p, c: legenda.exportar(r, p, c, Erro),
        "voice": do_voice, "preview": do_preview, "sync": do_sync, "find": do_find, "download": do_download, "bring": do_bring}


def handle(q):
    c = q.get("cmd")
    if c in JOBS:
        return {"task": start(c, JOBS[c], q)}
    if c == "task":
        return {"task": {k: T[k] for k in ("id", "kind", "status", "progress", "msg", "error", "result")}}
    if c == "cancel":
        T["cancel"] = True
        return {}
    if c == "stop":
        stop_play()
        return {}
    if c == "recent":
        return recent()
    raise Erro("pedido desconhecido")


def put(name, obj):
    tmp = os.path.join(BR, name + ".tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False)
    os.replace(tmp, os.path.join(BR, name))


def answer(n, q, fn):
    try:
        r = dict(fn(q), ok=True)
    except Erro as e:
        r = {"ok": False, "error": str(e)}
    except Exception as e:
        import traceback
        traceback.print_exc()
        r = {"ok": False, "error": "Erro inesperado: %s" % e}
    put("res-" + n[4:], r)


def main():
    os.makedirs(BR, exist_ok=True)
    try:                                   # um motor só
        a = json.load(open(os.path.join(BR, "alive.json")))
        if time.time() - a["t"] < 3 and a["pid"] != os.getpid():
            return
    except Exception:
        pass
    for n in os.listdir(BR):               # sobras de outra sessão
        if n.startswith("res-") or n.startswith("req-") and time.time() - os.path.getmtime(os.path.join(BR, n)) > 60:
            os.remove(os.path.join(BR, n))
    beat, used = 0, time.time()
    while True:
        now = time.time()
        if now - beat > 1:
            put("alive.json", {"t": now, "pid": os.getpid(), "v": "1.4"})
            beat = now
            try:
                used = max(used, os.path.getmtime(os.path.join(BR, "painel.json")))
            except OSError:
                pass
            if now - used > 600 and T["status"] != "running":   # painel fechado há 10 min
                os.remove(os.path.join(BR, "alive.json"))
                return
        for n in sorted(os.listdir(BR)):
            if not (n.startswith("req-") and n.endswith(".json")):
                continue
            p = os.path.join(BR, n)
            used = now
            try:
                q = json.load(open(p, encoding="utf-8"))
            except Exception:
                q = {}
            os.remove(p)
            if str(q.get("cmd", "")).startswith("leg_") and q["cmd"] not in JOBS:
                # prévia e miniaturas demoram um pouco: fora do laço para o motor não parecer parado
                threading.Thread(target=answer, args=(n, q, lambda q: legenda.pede(q, Erro)), daemon=True).start()
            else:
                answer(n, q, handle)
        time.sleep(0.12)


if __name__ == "__main__":
    main()
