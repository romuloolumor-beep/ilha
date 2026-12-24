#!/usr/bin/env python3
"""Legendas — servidor local (só Python padrão + ffmpeg + whisper.cpp)."""
import base64
import glob
import hashlib
import json
import os
import re
import secrets
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import urllib.parse
import urllib.request
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

BASE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, BASE)
import legendas as L  # noqa: E402

IS_WIN = os.name == "nt"
IS_MAC = sys.platform == "darwin"
NOWIN = {"creationflags": 0x08000000} if IS_WIN else {}
if not IS_WIN:
    os.environ["PATH"] = "/opt/homebrew/bin:/usr/local/bin:" + os.environ.get("PATH", "")
    if os.environ.get("ILHA_BIN"):           # ffmpeg e whisper que vêm dentro da Ilha têm a vez
        os.environ["PATH"] = os.environ["ILHA_BIN"] + ":" + os.environ["PATH"]

APP_NAME = "Ilha"          # ferramenta de legendas embutida na Ilha: dados próprios, não depende de outro app
if IS_MAC:
    DATA = os.path.expanduser("~/Library/Application Support/Ilha/legendas")
else:
    DATA = os.path.expanduser("~/.ilha_legendas")
MODELS_DIR = os.path.join(DATA, "models")
PROJ_DIR = os.path.join(DATA, "projects")
SETTINGS_FILE = os.path.join(DATA, "settings.json")
_NOVO = not os.path.isdir(DATA)
for _d in (DATA, MODELS_DIR, PROJ_DIR):
    os.makedirs(_d, exist_ok=True)


def _herdar():
    """Primeira vez: quem já tinha o Legendas aproveita o modelo de voz, os ajustes e os projetos (só cópia)."""
    velho = os.path.expanduser("~/Library/Application Support/Legendas") if IS_MAC else os.path.expanduser("~/.legendas")
    if not os.path.isdir(velho):
        return
    for sub in ("models", "projects"):
        o = os.path.join(velho, sub)
        for n in (os.listdir(o) if os.path.isdir(o) else []):
            a, b = os.path.join(o, n), os.path.join(DATA, sub, n)
            if os.path.isfile(a) and not os.path.exists(b) and not n.endswith(".part"):
                try:
                    os.link(a, b)
                except OSError:
                    try:
                        shutil.copy2(a, b)
                    except OSError:
                        pass
    a = os.path.join(velho, "settings.json")
    if os.path.isfile(a) and not os.path.exists(os.path.join(DATA, "settings.json")):
        try:
            shutil.copy2(a, os.path.join(DATA, "settings.json"))
        except OSError:
            pass


if _NOVO:
    _herdar()

TOKEN = secrets.token_urlsafe(16)
LOCK = threading.Lock()
STATE = {"last_ping": time.time(), "bye": None, "port": 0, "rev": 0}
UPLOADS = {}  # caminho copiado -> pasta temporária

# pasta de trabalho (prévias e arquivos .ass); as fontes entram por link
WORK = tempfile.mkdtemp(prefix="cl_work_")
try:
    os.symlink(os.path.join(BASE, "fonts"), os.path.join(WORK, "fonts"))
except OSError:
    shutil.copytree(os.path.join(BASE, "fonts"), os.path.join(WORK, "fonts"))

WHISPER_MODELS = [
    {"id": "turbo", "nome": "Turbo · melhor qualidade", "file": "ggml-large-v3-turbo-q5_0.bin", "mb": 574},
    {"id": "small", "nome": "Pequeno · rápido", "file": "ggml-small.bin", "mb": 466},
    {"id": "base", "nome": "Básico · muito rápido", "file": "ggml-base.bin", "mb": 142},
]
LANGS = [("pt", "Português"), ("en", "English"), ("es", "Español"), ("auto", "Detectar automaticamente")]


# ---------------------------------------------------------------- ferramentas
def _installer_paths():
    """No Windows o instalador grava paths.json ao lado do server.py com onde ficaram ffmpeg, ffprobe e whisper."""
    try:
        with open(os.path.join(BASE, "paths.json"), encoding="utf-8-sig") as f:
            d = json.load(f)
        return {k: v for k, v in d.items() if isinstance(v, str) and v and os.path.isfile(v)}
    except Exception:  # noqa: BLE001
        return {}


PATHS = _installer_paths()
EXE = ".exe" if IS_WIN else ""


def find_tool(*names):
    for name in names:
        p = shutil.which(name)
        if p:
            return p
    return None


_FF = {"done": False, "p": None}
_EXTRA_BIN = ["/opt/homebrew/bin", "/usr/local/bin", "/opt/homebrew/opt/ffmpeg/bin", "/opt/homebrew/opt/ffmpeg-full/bin",
              "/usr/local/opt/ffmpeg/bin"]


def _bin_has_ass(path):
    try:
        r = subprocess.run([path, "-hide_banner", "-filters"], capture_output=True, text=True, timeout=20, **NOWIN)
        return bool(re.search(r"^\s*\S+\s+ass\s", r.stdout, re.M))
    except Exception:  # noqa: BLE001
        return False


def pick_ffmpeg():
    """Entre os ffmpeg do computador, prefere o que sabe desenhar legendas (libass)."""
    if _FF["done"] and (not _FF["p"] or os.path.exists(_FF["p"])):
        return _FF["p"]
    cands = [PATHS["ffmpeg"]] if PATHS.get("ffmpeg") else []
    for d in os.environ.get("PATH", "").split(os.pathsep) + _EXTRA_BIN:
        p = os.path.join(d, "ffmpeg" + EXE)
        if d and os.path.isfile(p) and os.access(p, os.X_OK) and p not in cands:
            cands.append(p)
    best = next((p for p in cands if _bin_has_ass(p)), cands[0] if cands else None)
    _FF["done"], _FF["p"] = True, best
    return best


def tools():
    ff = pick_ffmpeg()
    probe = os.path.join(os.path.dirname(ff), "ffprobe" + EXE) if ff else None
    return {
        "ffmpeg": ff,
        "ffprobe": probe if probe and os.path.exists(probe) else (PATHS.get("ffprobe") or find_tool("ffprobe")),
        "whisper": PATHS.get("whisper") or find_tool("whisper-cli", "whisper-cpp"),
        "brew": find_tool("brew"),
    }


T = tools()
_ASS_OK = {"v": None}


def has_ass():
    if _ASS_OK["v"] is None:
        ok = False
        if T["ffmpeg"]:
            try:
                r = subprocess.run([T["ffmpeg"], "-hide_banner", "-filters"], capture_output=True, text=True, timeout=20, **NOWIN)
                ok = bool(re.search(r"^\s*\S+\s+ass\s", r.stdout, re.M))
            except Exception:  # noqa: BLE001
                ok = False
        _ASS_OK["v"] = ok
    return _ASS_OK["v"]


def model_path(mid):
    m = next((m for m in WHISPER_MODELS if m["id"] == mid), WHISPER_MODELS[0])
    return os.path.join(MODELS_DIR, m["file"])


def model_have(mid):
    p = model_path(mid)
    return os.path.exists(p) and os.path.getsize(p) > 10_000_000


def ff_info():
    """Caminho, versão e se o build tem libass (para explicar o problema na tela)."""
    if not T["ffmpeg"]:
        return ""
    if _FF.get("info_for") != T["ffmpeg"]:
        txt = T["ffmpeg"]
        try:
            r = subprocess.run([T["ffmpeg"], "-hide_banner", "-version"], capture_output=True, text=True, timeout=20, **NOWIN)
            first = (r.stdout.splitlines() or [""])[0][:60]
            txt += " · " + first + (" · libass: sim" if "--enable-libass" in r.stdout else " · libass: não")
        except Exception:  # noqa: BLE001
            pass
        _FF["info"], _FF["info_for"] = txt, T["ffmpeg"]
    return _FF["info"]


def deps():
    global T
    T = tools()
    return {
        "ffInfo": ff_info(),
        "ffmpeg": bool(T["ffmpeg"]), "ass": has_ass(), "whisper": bool(T["whisper"]), "brew": bool(T["brew"]),
        "models": [{"id": m["id"], "nome": m["nome"], "mb": m["mb"], "have": model_have(m["id"])} for m in WHISPER_MODELS],
    }


# ---------------------------------------------------------------- arquivos do sistema
def run_osascript(script):
    try:
        r = subprocess.run(["osascript", "-e", script], capture_output=True, text=True, timeout=600)
    except Exception as e:  # noqa: BLE001
        return None, str(e)
    if r.returncode != 0:
        return "", r.stderr.strip()
    return r.stdout.strip("\n"), ""


def run_powershell(script):
    try:
        r = subprocess.run(["powershell", "-NoProfile", "-STA", "-Command", script], capture_output=True, text=True,
                           encoding="utf-8", errors="replace", timeout=600, **NOWIN)
    except Exception as e:  # noqa: BLE001
        return None, str(e)
    if r.returncode != 0:
        return "", r.stderr.strip()[:300]
    return r.stdout.strip(), ""


_PS_HEAD = ("[Console]::OutputEncoding=[Text.Encoding]::UTF8;Add-Type -AssemblyName System.Windows.Forms;"
            "$o=New-Object System.Windows.Forms.Form;$o.TopMost=$true;")


def pick_video_dialog():
    if IS_WIN:
        return run_powershell(_PS_HEAD + "$d=New-Object System.Windows.Forms.OpenFileDialog;"
                              "$d.Title='Escolha o video para legendar';"
                              "$d.Filter='Videos|*.mp4;*.mov;*.m4v;*.mkv;*.avi;*.mts;*.mxf;*.webm|Todos|*.*';"
                              "if($d.ShowDialog($o) -eq 'OK'){$d.FileName}")
    script = (
        'tell current application to activate\n'
        'try\n'
        '  set f to choose file with prompt "Escolha o vídeo para legendar" of type {"public.movie"}\n'
        'on error\n  return ""\nend try\n'
        'return POSIX path of f'
    )
    return run_osascript(script)


def pick_folder_dialog():
    if IS_WIN:
        return run_powershell(_PS_HEAD + "$d=New-Object System.Windows.Forms.FolderBrowserDialog;"
                              "$d.Description='Onde salvar os arquivos da legenda?';"
                              "if($d.ShowDialog($o) -eq 'OK'){$d.SelectedPath}")
    script = (
        'tell current application to activate\n'
        'try\n  set d to choose folder with prompt "Onde salvar os arquivos da legenda?"\n'
        'on error\n  return ""\nend try\nreturn POSIX path of d'
    )
    return run_osascript(script)


def resolve_original(name, size, mtime_ms):
    if not IS_MAC:
        return None
    try:
        r = subprocess.run(["mdfind", "-name", name], capture_output=True, text=True, timeout=10)
    except Exception:  # noqa: BLE001
        return None
    hits = []
    for p in r.stdout.splitlines():
        if os.path.basename(p) != name or not os.path.isfile(p):
            continue
        if "/.Trash/" in p or p.startswith(tempfile.gettempdir()) or "/private/var/" in p:
            continue
        try:
            st = os.stat(p)
        except OSError:
            continue
        if st.st_size == size and abs(st.st_mtime * 1000 - mtime_ms) < 3000:
            hits.append(p)
    return min(hits, key=len) if hits else None


def safe_name(name):
    name = os.path.basename(name.replace("\\", "/")) or "video"
    for ch in '<>:"|?*\x00':
        name = name.replace(ch, "_")
    return name


def fallback_dir():
    home = os.path.expanduser("~")
    return os.path.join(home, "Movies", APP_NAME) if IS_MAC else os.path.join(home, "Videos", APP_NAME)


def unique_path(folder, base, suffix, ext):
    cand = os.path.join(folder, f"{base}{suffix}{ext}")
    n = 2
    while os.path.exists(cand):
        cand = os.path.join(folder, f"{base}{suffix}_{n}{ext}")
        n += 1
    return cand


# ---------------------------------------------------------------- vídeo
def parse_rate(s):
    try:
        a, b = str(s).split("/")
        a, b = float(a), float(b)
        return a / b if b else 0.0
    except Exception:  # noqa: BLE001
        return 0.0


def probe(path):
    info = {"duration": 0.0, "width": 0, "height": 0, "size": 0, "fps": 30.0, "fpsStr": "30/1", "hasAudio": False, "hdr": False,
            "vcodec": "", "pixFmt": "", "acodec": "", "vbitrate": 0, "color": {}}
    try:
        info["size"] = os.path.getsize(path)
    except OSError:
        pass
    if not T["ffprobe"]:
        return info
    try:
        r = subprocess.run([T["ffprobe"], "-v", "error", "-show_format", "-show_streams", "-of", "json", path],
                           capture_output=True, text=True, timeout=60, **NOWIN)
        data = json.loads(r.stdout or "{}")
    except Exception:  # noqa: BLE001
        return info
    try:
        info["duration"] = float(data.get("format", {}).get("duration") or 0)
    except ValueError:
        pass
    for s in data.get("streams", []):
        if s.get("codec_type") == "audio":
            if not info["hasAudio"]:
                info["acodec"] = s.get("codec_name") or ""
            info["hasAudio"] = True
        if s.get("codec_type") == "video" and not info["width"]:
            w, h = int(s.get("width") or 0), int(s.get("height") or 0)
            rot = 0
            for sd in s.get("side_data_list", []) or []:
                if "rotation" in sd:
                    rot = abs(int(float(sd["rotation"])))
            rot = rot or abs(int(float((s.get("tags") or {}).get("rotate", 0) or 0)))
            if rot in (90, 270):
                w, h = h, w
            info["width"], info["height"] = w, h
            info["vcodec"], info["pixFmt"] = s.get("codec_name") or "", s.get("pix_fmt") or ""
            try:
                info["vbitrate"] = int(s.get("bit_rate") or data.get("format", {}).get("bit_rate") or 0)
            except ValueError:
                pass
            info["color"] = {k: s.get(k) for k in ("color_primaries", "color_transfer", "color_space", "color_range")
                             if s.get(k) and s.get(k) != "unknown"}
            for key in ("avg_frame_rate", "r_frame_rate"):
                f = parse_rate(s.get(key))
                if 5 < f < 241:
                    info["fps"] = f
                    info["fpsStr"] = s.get(key)
                    break
            if s.get("color_transfer") in ("smpte2084", "arib-std-b67"):
                info["hdr"] = True
            if not info["duration"]:
                try:
                    info["duration"] = float(s.get("duration") or 0)
                except ValueError:
                    pass
    return info


# ---------------------------------------------------------------- projeto (vídeo atual + palavras)
DEFAULT_SETTINGS = {"lang": "pt", "model": "turbo", "opts": dict(L.DEFAULT_OPTS), "outputs": {"mov": True, "mp4": False, "srt": True, "vq": "orig"},
                    "dest": "same", "outDir": "", "presets": {}, "geoAll": False, "outV2": 0}
PROJECT = {"video": None, "words": [], "key": None, "lang": None}


_FONTS = {"v": None}


def _familia(path):
    """Nome da família lido direto do arquivo de fonte (tabela 'name'), para Macs sem fontconfig."""
    import struct
    out = set()
    try:
        with open(path, "rb") as f:
            data = f.read(4 * 1024 * 1024)
        offs = [0]
        if data[:4] == b"ttcf":
            n = struct.unpack(">I", data[8:12])[0]
            offs = list(struct.unpack(">%dI" % n, data[12:12 + 4 * n]))[:20]
        for o in offs:
            nt = struct.unpack(">H", data[o + 4:o + 6])[0]
            for i in range(nt):
                tag, _, off, _ = struct.unpack(">4sIII", data[o + 12 + 16 * i:o + 28 + 16 * i])
                if tag != b"name":
                    continue
                _, cnt, so = struct.unpack(">HHH", data[off:off + 6])
                best = {}
                for j in range(cnt):
                    pid, eid, lid, nid, ln, no = struct.unpack(">6H", data[off + 6 + 12 * j:off + 18 + 12 * j])
                    if nid in (1, 16) and pid == 3 and lid in (0x409, 0):
                        best[nid] = data[off + so + no:off + so + no + ln].decode("utf-16-be", "ignore")
                    elif nid in (1, 16) and pid == 1 and nid not in best:
                        best[nid] = data[off + so + no:off + so + no + ln].decode("mac_roman", "ignore")
                fam = best.get(16) or best.get(1)
                if fam:
                    out.add(fam.strip())
    except Exception:  # noqa: BLE001
        pass
    return out


def _familias_sem_fc():
    names = set()
    for d in ("/System/Library/Fonts", "/System/Library/Fonts/Supplemental", "/Library/Fonts", os.path.expanduser("~/Library/Fonts")):
        for raiz, _, arqs in os.walk(d):
            for a in arqs:
                if a.lower().endswith((".ttf", ".otf", ".ttc")):
                    names |= _familia(os.path.join(raiz, a))
    return {n for n in names if n and not n.startswith(".") and len(n) < 50}


def list_fonts():
    """Famílias disponíveis: as que vêm no app e as instaladas no Mac (via fontconfig, se existir)."""
    if _FONTS["v"] is None:
        names = set()
        fc = find_tool("fc-list") or next((p for p in ("/opt/homebrew/bin/fc-list", "/usr/local/bin/fc-list")
                                          if os.path.exists(p)), None)
        if fc:
            try:
                out = subprocess.run([fc, ":", "family"], capture_output=True, text=True, timeout=20).stdout
                for ln in out.splitlines():
                    fam = ln.split(",")[0].strip()
                    if fam and not fam.startswith(".") and len(fam) < 50:
                        names.add(fam)
            except Exception:  # noqa: BLE001
                pass
        if not fc:
            names |= _familias_sem_fc()
        L.use_mac_fonts(names)
        bundled = ["Montserrat", "Bodoni Moda", "Playfair Display"]
        rest = sorted((n for n in names if n not in bundled), key=str.lower)[:600]
        _FONTS["v"] = {"bundled": bundled, "system": rest}
    return _FONTS["v"]


def load_settings():
    s = json.loads(json.dumps(DEFAULT_SETTINGS))
    try:
        with open(SETTINGS_FILE, encoding="utf-8") as f:
            saved = json.load(f)
        for k, v in saved.items():
            if k == "opts" and isinstance(v, dict):
                s["opts"].update(v)
            elif k == "outputs" and isinstance(v, dict):
                s["outputs"].update(v)
            elif k in s:
                s[k] = v
    except Exception:  # noqa: BLE001
        pass
    return s


def save_settings(body):
    cur = load_settings()
    for k in DEFAULT_SETTINGS:
        if k in body:
            cur[k] = body[k]
    try:
        with open(SETTINGS_FILE, "w", encoding="utf-8") as f:
            json.dump(cur, f)
    except OSError:
        pass


def proj_key(path):
    try:
        st = os.stat(path)
        raw = f"{os.path.abspath(path)}|{st.st_size}|{int(st.st_mtime)}"
    except OSError:
        raw = os.path.abspath(path)
    return hashlib.sha1(raw.encode("utf-8")).hexdigest()[:16]


def proj_file(key):
    return os.path.join(PROJ_DIR, key + ".json")


def save_project():
    if not PROJECT["key"]:
        return
    try:
        with open(proj_file(PROJECT["key"]), "w", encoding="utf-8") as f:
            json.dump({"path": PROJECT["video"]["path"], "words": PROJECT["words"], "lang": PROJECT["lang"]}, f)
    except OSError:
        pass


PROXY_DIR = os.path.join(DATA, "proxies")
PROXY = {"key": None, "status": "none", "progress": 0.0, "path": None, "proc": None}


def proxy_file(key):
    return os.path.join(PROXY_DIR, key + ".mp4")


def src_path():
    """Arquivo usado na prévia e no Play: a cópia leve quando já existe, senão o original (a exportação usa sempre o original)."""
    v = PROJECT["video"]
    if PROXY["key"] == PROJECT["key"] and PROXY["status"] == "ready" and PROXY["path"] and os.path.exists(PROXY["path"]):
        return PROXY["path"]
    return v["path"]


def stop_proxy():
    p = PROXY["proc"]
    PROXY["proc"] = None
    if p and p.poll() is None:
        try:
            p.kill()
            p.wait(timeout=5)
        except Exception:  # noqa: BLE001
            pass


def start_proxy():
    """Cópia leve do vídeo (720 no lado menor, um quadro-chave a cada meio segundo) feita uma vez por vídeo, em
    segundo plano. A prévia e o Play leem dela: abrir um ponto qualquer fica rápido. A legenda continua sendo
    desenhada na resolução da prévia, por cima, então não perde nitidez."""
    v, key = PROJECT["video"], PROJECT["key"]
    stop_proxy()
    if not v or not T.get("ffmpeg"):
        PROXY.update({"key": key, "status": "none", "path": None})
        return
    out = proxy_file(key)
    if os.path.exists(out) and os.path.getsize(out) > 1000:
        os.utime(out, None)
        PROXY.update({"key": key, "status": "ready", "progress": 1.0, "path": out})
        return
    short = min(v["width"], v["height"])
    if short <= 720 and (v.get("vbitrate") or 0) and v["vbitrate"] < 6_000_000 and v.get("vcodec") == "h264":
        PROXY.update({"key": key, "status": "none", "path": None})  # já é leve: usa o próprio arquivo
        return
    os.makedirs(PROXY_DIR, exist_ok=True)
    try:  # guarda só as cópias mais recentes
        old = sorted(glob.glob(os.path.join(PROXY_DIR, "*.mp4")), key=os.path.getmtime, reverse=True)[6:]
        for f in old + glob.glob(os.path.join(PROXY_DIR, "*.part.mp4")):
            os.remove(f)
    except OSError:
        pass
    k = min(1.0, 720.0 / short)
    pw, ph = max(2, int(round(v["width"] * k / 2)) * 2), max(2, int(round(v["height"] * k / 2)) * 2)
    part = out[:-4] + ".part.mp4"
    vf = f"scale={pw}:{ph}" + (",fps=30" if v["fps"] > 31 else "") + ",format=yuv420p"
    cmd = [T["ffmpeg"], "-hide_banner", "-loglevel", "error", "-nostdin", "-y", "-i", v["path"], "-map", "0:v:0", "-map", "0:a:0?",
           "-vf", vf, "-c:v", "libx264", "-preset", "veryfast", "-crf", "25", "-g", "12", "-sc_threshold", "0",
           "-c:a", "aac", "-b:a", "128k", "-ac", "2", "-movflags", "+faststart", "-progress", "pipe:1", part]
    PROXY.update({"key": key, "status": "running", "progress": 0.0, "path": None})

    def work():
        try:
            p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, **NOWIN)
            PROXY["proc"] = p
            for line in p.stdout:
                if line.startswith("out_time_us=") and PROXY["key"] == key:
                    try:
                        PROXY["progress"] = min(0.99, int(line.split("=")[1]) / 1e6 / max(0.1, v["duration"]))
                    except ValueError:
                        pass
            ok = p.wait() == 0 and os.path.exists(part) and os.path.getsize(part) > 1000
            if ok:
                os.replace(part, out)
            if PROXY["key"] == key:
                PROXY.update({"status": "ready" if ok else "none", "progress": 1.0 if ok else 0.0, "path": out if ok else None})
        except Exception:  # noqa: BLE001
            if PROXY["key"] == key:
                PROXY.update({"status": "none", "path": None})
    threading.Thread(target=work, daemon=True).start()


CLOSED_FLAG = os.path.join(DATA, "sem_video.flag")  # o usuário fechou o vídeo: o app abre em branco


def close_video():
    """Tira o vídeo do app (a transcrição continua guardada: reabrir o mesmo vídeo traz tudo de volta)."""
    if task_busy():
        return {"error": "espere terminar a tarefa em andamento"}
    stop_play()
    stop_proxy()
    PROJECT.update({"video": None, "words": [], "key": None, "lang": None})
    try:
        os.makedirs(DATA, exist_ok=True)
        open(CLOSED_FLAG, "w").close()
    except OSError:
        pass
    return {"ok": True, "video": None}


def open_video(path):
    info = probe(path)
    if not info["width"]:
        return {"error": "não consegui ler esse vídeo"}
    try:
        os.remove(CLOSED_FLAG)
    except OSError:
        pass
    info.update({"path": path, "name": os.path.basename(path)})
    PROJECT["video"] = info
    PROJECT["key"] = proj_key(path)
    PROJECT["words"], PROJECT["lang"] = [], None
    try:
        with open(proj_file(PROJECT["key"]), encoding="utf-8") as f:
            saved = json.load(f)
        PROJECT["words"] = L.clean_words(saved.get("words", []))
        PROJECT["lang"] = saved.get("lang")
    except Exception:  # noqa: BLE001
        pass
    start_proxy()
    return public_video()


def public_video():
    v = PROJECT["video"]
    if not v:
        return {"video": None}
    return {
        "video": {k: v.get(k) for k in ("path", "name", "width", "height", "duration", "fps", "hdr", "size", "hasAudio", "vcodec")},
        "words": len(PROJECT["words"]),
        "defaults": {t["id"]: L.tpl_defaults(t["id"], v["width"], v["height"]) for t in L.TEMPLATES},
        "uploaded": v["path"] in UPLOADS,
    }


def chunks_payload(opts):
    v = PROJECT["video"] or {"width": 1080, "height": 1920}
    o = L.resolve_opts(opts)
    ws, chunks, _ = L.plan(PROJECT["words"], dict(o, shift=0), v["width"], v["height"])
    out = []
    for i, ch in enumerate(chunks):
        ov = L.chunk_ov(ws, ch)
        nxt = chunks[i + 1]["start"] if i + 1 < len(chunks) else None
        out.append({"a": ch["a"], "b": ch["b"], "start": round(ch["start"], 3), "end": round(ch["end"], 3),
                    "vend": round(L.vis_end(ch, nxt), 3), "man": bool(ch.get("x")),
                    "text": L.to_markup(ws[ch["a"]:ch["b"]]), "ov": ov or None})
    return out


def set_chunk_time(opts, a, start=None, end=None, reset=False):
    """Tempo ajustado à mão na linha do tempo: a legenda que começa na palavra `a` passa a aparecer em `start`
    e sumir em `end` (as palavras dela são reescalonadas). Ela fica presa como um bloco só (não se junta
    nem se divide de novo) e some exatamente no fim marcado. reset=True devolve o tempo da transcrição."""
    v = PROJECT["video"] or {"width": 1080, "height": 1920, "duration": 0}
    words = PROJECT["words"]
    ws, chunks, _ = L.plan(words, dict(L.resolve_opts(opts), shift=0), v["width"], v["height"])
    if len(words) != len(ws):
        return
    ci = next((i for i, c in enumerate(chunks) if c["a"] == int(a)), None)
    if ci is None:
        return
    ch = chunks[ci]
    cw = words[ch["a"]:ch["b"]]
    if reset:
        full = all(w.get("o") for w in cw)
        for w in cw:
            if full:
                w["s"], w["e"] = w["o"]
            for k in L.TIME_KEYS:
                w.pop(k, None)
        nb = words[ch["b"]] if ch["b"] < len(words) else None
        if nb is not None and not nb.get("o"):
            nb.pop("brk", None)
        if ch["a"] > 0 and words[ch["a"] - 1].get("x"):
            cw[0]["brk"] = 1
        PROJECT["words"] = L.clean_words(words)
        save_project()
        return
    lo = chunks[ci - 1]["end"] if ci > 0 else 0.0
    hi = chunks[ci + 1]["start"] if ci + 1 < len(chunks) else float(v.get("duration") or 0) or ch["end"] + 60
    MIN = 0.2
    s0, e0 = cw[0]["s"], cw[-1]["e"]
    start = s0 if start is None else float(start)
    end = L.vis_end(ch, hi if ci + 1 < len(chunks) else None) if end is None else float(end)
    start = max(lo, min(start, hi - MIN))
    end = max(start + MIN, min(end, hi))
    for w in cw:
        if not w.get("o"):
            w["o"] = [w["s"], w["e"]]
    span = e0 - s0
    n = len(cw)
    for k, w in enumerate(cw):
        if span > 0.01:
            w["s"] = start + (w["s"] - s0) / span * (end - start)
            w["e"] = start + (w["e"] - s0) / span * (end - start)
        else:
            w["s"] = start + (end - start) * k / n
            w["e"] = start + (end - start) * (k + 1) / n
        w.pop("brk", None), w.pop("join", None), w.pop("x", None)
        if k:
            w["join"] = 1
    cw[0]["s"], cw[-1]["e"] = start, end
    cw[0]["brk"] = 1
    cw[-1]["x"] = 1
    if ch["b"] < len(words):
        words[ch["b"]]["brk"] = 1
    save_project()


def set_chunk_style(opts, starts, changes, clear=False):
    """Aplica (ou limpa) o estilo próprio nas legendas que começam nas palavras `starts`."""
    v = PROJECT["video"] or {"width": 1080, "height": 1920}
    ws, chunks, _ = L.plan(PROJECT["words"], dict(L.resolve_opts(opts), shift=0), v["width"], v["height"])
    words = PROJECT["words"]
    if len(words) != len(ws):
        return
    starts = {int(x) for x in starts}
    for ch in chunks:
        if ch["a"] not in starts:
            continue
        ov = dict(L.chunk_ov(words, ch) or {})
        for w in words[ch["a"]:ch["b"]]:
            w.pop("ov", None)
        if clear:
            continue
        for k, val in (changes or {}).items():
            if k not in L.OV_KEYS:
                continue
            if val is None:
                ov.pop(k, None)
            else:
                ov[k] = val
        if ov:
            words[ch["a"]]["ov"] = ov
    save_project()


# ---------------------------------------------------------------- tarefa em segundo plano (uma por vez)
TASK = {"id": None, "kind": None, "status": "idle", "progress": None, "msg": "", "error": None, "outputs": [], "cancel": False, "proc": None}


def task_public():
    return {k: TASK[k] for k in ("id", "kind", "status", "progress", "msg", "error", "outputs")}


def task_busy():
    return TASK["status"] == "running"


def start_task(kind, fn, *args):
    with LOCK:
        if task_busy():
            return False
        TASK.update({"id": uuid.uuid4().hex[:8], "kind": kind, "status": "running", "progress": 0.0, "msg": "", "error": None,
                     "outputs": [], "cancel": False, "proc": None})

    def runner():
        try:
            fn(*args)
            if TASK["cancel"]:
                TASK["status"] = "cancelled"
            else:
                TASK["status"] = "done"
                TASK["progress"] = 1.0
        except Cancelled:
            TASK["status"] = "cancelled"
        except Exception as e:  # noqa: BLE001
            TASK["status"] = "error"
            TASK["error"] = str(e)
        TASK["proc"] = None

    threading.Thread(target=runner, daemon=True).start()
    return True


class Cancelled(Exception):
    pass


def run_proc(args, base=0.0, span=1.0, duration=0.0, cwd=None, progress_re=None, on_line=None):
    """Roda um processo acompanhando o progresso (ffmpeg -progress ou whisper -pp)."""
    proc = subprocess.Popen(args, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, bufsize=1,
                            encoding="utf-8", errors="replace", cwd=cwd, **NOWIN)
    TASK["proc"] = proc
    tail = []
    for line in proc.stdout:
        line = line.strip()
        if on_line and line:
            on_line(line)
        if line.startswith("out_time_us=") or line.startswith("out_time_ms="):
            try:
                t = int(line.split("=", 1)[1]) / 1_000_000
                if duration > 0:
                    TASK["progress"] = min(0.999, base + span * min(1.0, t / duration))
            except ValueError:
                pass
        elif progress_re:
            m = progress_re.search(line)
            if m:
                TASK["progress"] = min(0.999, base + span * int(m.group(1)) / 100.0)
            elif line:
                tail.append(line)
                tail = tail[-6:]
        elif line and "=" not in line:
            tail.append(line)
            tail = tail[-6:]
    proc.wait()
    TASK["proc"] = None
    if TASK["cancel"]:
        raise Cancelled()
    if proc.returncode != 0:
        raise RuntimeError(" ".join(tail[-3:]) or "o programa falhou")


# ---------------------------------------------------------------- transcrição
def parse_whisper_json(path, segs=None):
    with open(path, encoding="utf-8") as f:
        data = json.load(f)
    words = []
    for seg in data.get("transcription", []):
        txt = seg.get("text", "")
        off = seg.get("offsets") or {}
        s, e = off.get("from", 0) / 1000.0, off.get("to", 0) / 1000.0
        stripped = txt.strip()
        if not stripped:
            continue
        if re.fullmatch(r"[\[\(][^\]\)]*[\]\)]", stripped):  # [MÚSICA], (risos)…
            continue
        glue = (not txt.startswith(" ")) or re.fullmatch(r"[^\w]+", stripped)
        if words and glue:
            words[-1]["w"] += stripped
            words[-1]["e"] = max(words[-1]["e"], e)
        else:
            words.append({"w": stripped, "s": s, "e": e, "hl": False})
    # "Música" solta depois de uma frase terminada: o whisper inventa isso em trecho só com trilha
    keep = []
    for i, w in enumerate(words):
        if HALLUC_RE.fullmatch(w["w"].strip(" .,!?…-").lower()):
            prev_end = (not keep) or keep[-1]["w"][-1:] in ".!?…"
            alone = i == len(words) - 1 or words[i + 1]["s"] - w["e"] > 1.0
            if prev_end and alone:
                continue
        keep.append(w)
    words = keep
    return L.clean_words(fix_timing(words, segs or []))


HALLUC_RE = re.compile(r"m[uú]sica")
VAD_FILE = "ggml-silero-v5.1.2.bin"
VAD_SEG_RE = re.compile(r"VAD segment \d+: start = ([\d.]+), end = ([\d.]+)")
_VAD_OK = {}


def vad_model():
    """Detector de voz (Silero, vem dentro do app). None se o whisper instalado não tiver suporte."""
    p = os.path.join(BASE, "vad", VAD_FILE)
    w = T.get("whisper")
    if not w or not os.path.exists(p):
        return None
    if w not in _VAD_OK:
        try:
            r = subprocess.run([w, "--help"], capture_output=True, text=True, timeout=20, **NOWIN)
            _VAD_OK[w] = "--vad-model" in (r.stdout + r.stderr)
        except Exception:
            _VAD_OK[w] = False
    return p if _VAD_OK[w] else None


def _wt(word):
    t = re.sub(r"[^\w]", "", word)
    return 1 + sum(4 if c.isdigit() else 1 for c in t)


def fix_timing(words, segs):
    """Corrige os tempos que o whisper erra no começo de cada frase (depois de uma pausa ou de trecho só com
    música): palavras empilhadas no mesmo instante, esticadas por cima da pausa ou jogadas dentro dela.
    segs = trechos com voz [(início, fim)] achados pelo detector de voz (pode vir vazio)."""
    n = len(words)
    if n < 2:
        return words
    PRE, POST = 0.05, 0.30  # os trechos já vêm com a folga de 250 ms do detector

    def gap_floor(t):
        # t cai numa pausa (fora de todos os trechos com voz)? devolve o começo do próximo trecho
        nxt = None
        for a, b in segs:
            if a - PRE <= t <= b + POST:
                return None
            if a - PRE > t and nxt is None:
                nxt = a - PRE
        return nxt

    # A) palavra esticada por cima de uma pausa: a fala de verdade está no fim dela
    for i, w in enumerate(words):
        d = w["e"] - w["s"]
        if d > max(1.2, 0.35 * _wt(w["w"])):
            old = w["s"]
            w["s"] = w["e"] - (0.07 * _wt(w["w"]) + 0.05)
            k = i - 1
            while k >= 0 and words[k]["e"] - words[k]["s"] <= 0.15 and old - words[k]["s"] <= 0.3:
                words[k]["s"] = words[k]["e"] = w["s"]
                k -= 1
    # B) palavra que caiu dentro de uma pausa: vai para o começo do trecho de voz seguinte
    if segs:
        for w in words:
            f = gap_floor(w["s"])
            if f is not None:
                w["s"] = f
                if w["e"] < f + 0.02:
                    w["e"] = f
    for i in range(1, n):
        if words[i]["s"] < words[i - 1]["s"]:
            words[i]["s"] = words[i - 1]["s"]
        words[i]["e"] = max(words[i]["e"], words[i]["s"])
    # C) palavras empilhadas no mesmo instante: redistribui pelo tamanho de cada uma até a fala voltar ao ritmo normal
    i = 0
    while i < n - 1:
        w = words[i]
        if words[i + 1]["s"] - w["s"] <= 0.06 and w["e"] - w["s"] <= 0.15:
            onset, j, tot = w["s"], i, _wt(w["w"])
            while True:
                j += 1
                tot += _wt(words[j]["w"])
                if (words[j]["e"] - onset) / tot >= 0.05 or j - i >= 14:
                    break
                if j == n - 1 or words[j + 1]["s"] - words[j]["e"] > 0.35:
                    break
            end = words[j]["e"]
            if (end - onset) / tot < 0.035:
                lim = words[j + 1]["s"] - 0.05 if j + 1 < n else onset + tot * 0.06
                end = max(end, min(onset + tot * 0.06, lim))
            t = onset
            for k in range(i, j + 1):
                words[k]["s"] = t
                t += (end - onset) * _wt(words[k]["w"]) / tot
                words[k]["e"] = t
            i = j + 1
        else:
            i += 1
    return words


def do_transcribe(lang, model_id):
    v = PROJECT["video"]
    if not v:
        raise RuntimeError("abra um vídeo primeiro")
    if not T["ffmpeg"]:
        raise RuntimeError("ffmpeg não encontrado")
    if not T["whisper"]:
        raise RuntimeError("o transcritor (whisper.cpp) não está instalado")
    if not model_have(model_id):
        raise RuntimeError("o modelo de voz ainda não foi baixado")
    tmp = tempfile.mkdtemp(prefix="cl_tr_")
    try:
        wav = os.path.join(tmp, "audio.wav")
        TASK["msg"] = "Extraindo o áudio…"
        run_proc([T["ffmpeg"], "-hide_banner", "-loglevel", "error", "-nostdin", "-y", "-progress", "pipe:1", "-nostats",
                  "-i", v["path"], "-vn", "-map", "0:a:0", "-ac", "1", "-ar", "16000", "-c:a", "pcm_s16le", wav],
                 0.0, 0.1, v["duration"])
        out = os.path.join(tmp, "out")
        TASK["msg"] = "Transcrevendo a fala…"
        threads = max(2, min(8, (os.cpu_count() or 4)))
        cmd = [T["whisper"], "-m", model_path(model_id), "-f", wav, "-l", lang, "-ml", "1", "-sow", "-oj", "-of", out,
               "-pp", "-t", str(threads)]
        segs = []
        vad = vad_model()
        if vad:  # só transcreve onde tem voz: a legenda não adianta nem atrasa nos trechos de música/pausa
            cmd += ["--vad", "-vm", vad, "-vp", "250"]

        def on_line(line):
            m = VAD_SEG_RE.search(line)
            if m:
                segs.append((float(m.group(1)), float(m.group(2))))
        run_proc(cmd, 0.1, 0.88, 0, progress_re=re.compile(r"progress\s*=\s*(\d+)%"), on_line=on_line)
        words = parse_whisper_json(out + ".json", segs)
        if not words:
            raise RuntimeError("não encontrei fala nesse vídeo")
        PROJECT["words"] = words
        PROJECT["lang"] = lang
        save_project()
        TASK["msg"] = f"{len(words)} palavras reconhecidas"
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def do_download_model(model_id):
    m = next((m for m in WHISPER_MODELS if m["id"] == model_id), None)
    if not m:
        raise RuntimeError("modelo desconhecido")
    url = "https://huggingface.co/ggerganov/whisper.cpp/resolve/main/" + m["file"]
    dest = os.path.join(MODELS_DIR, m["file"])
    part = dest + ".part"
    TASK["msg"] = f"Baixando o modelo de voz ({m['mb']} MB)…"
    req = urllib.request.Request(url, headers={"User-Agent": "Legendas/1.0"})
    with urllib.request.urlopen(req, timeout=60) as r, open(part, "wb") as f:
        total = int(r.headers.get("Content-Length") or 0)
        got = 0
        while True:
            if TASK["cancel"]:
                raise Cancelled()
            chunk = r.read(1 << 20)
            if not chunk:
                break
            f.write(chunk)
            got += len(chunk)
            if total:
                TASK["progress"] = min(0.999, got / total)
                TASK["msg"] = f"Baixando o modelo de voz… {got // (1 << 20)} de {total // (1 << 20)} MB"
    if os.path.getsize(part) < 10_000_000:
        os.remove(part)
        raise RuntimeError("o download veio incompleto")
    os.replace(part, dest)


def do_install_deps():
    if not T["brew"]:
        raise RuntimeError("O Homebrew não está instalado neste Mac. Instale-o em brew.sh e tente de novo.")
    need = []
    if not T["ffmpeg"] or not has_ass():
        # desde 2026 o "ffmpeg" do Homebrew vem sem libass; o "ffmpeg-full" (que não conflita com ele) tem
        need.append("ffmpeg-full")
    if not T["whisper"]:
        need.append("whisper-cpp")
    if not need:
        return
    TASK["progress"] = None
    TASK["msg"] = "Instalando " + " e ".join(need) + " (pode demorar alguns minutos)…"
    cmd = [T["brew"], "install"] + need
    if IS_MAC and os.path.exists("/usr/bin/arch") and T["brew"].startswith("/opt/homebrew"):
        cmd = ["/usr/bin/arch", "-arm64"] + cmd  # Homebrew do Mac com chip Apple precisa rodar em modo nativo
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                            encoding="utf-8", errors="replace", env=dict(os.environ, HOMEBREW_NO_AUTO_UPDATE="1"))
    TASK["proc"] = proc
    last = []
    for line in proc.stdout:
        line = line.strip()
        if line:
            last.append(line)
            last = last[-4:]
            TASK["msg"] = line[:140]
    proc.wait()
    if proc.returncode != 0:
        raise RuntimeError(" ".join(last[-2:]) or "a instalação falhou")
    _ASS_OK["v"] = None
    _FF["done"] = False


# ---------------------------------------------------------------- renderização
def write_ass(opts, name=None, alpha=False, boxes=None, offset=0.0):
    v = PROJECT["video"]
    txt = L.build_ass(PROJECT["words"], opts, v["width"], v["height"], offset=offset, boxes=boxes)
    if alpha:
        txt = L.to_alpha_ass(txt)
    name = name or f"s_{uuid.uuid4().hex[:8]}.ass"
    with open(os.path.join(WORK, name), "w", encoding="utf-8") as f:
        f.write(txt)
    return name


def cleanup_work():
    now = time.time()
    for f in glob.glob(os.path.join(WORK, "*")):
        if os.path.basename(f) == "fonts":
            continue
        try:
            if now - os.path.getmtime(f) > 600:
                os.remove(f)
        except OSError:
            pass


def preview_size(v, long_side=960):
    w, h = v["width"], v["height"]
    k = min(1.0, long_side / float(max(w, h)))
    pw, ph = int(round(w * k / 2)) * 2, int(round(h * k / 2)) * 2
    return max(2, pw), max(2, ph)


def render_frame(t, opts):
    v = PROJECT["video"]
    cleanup_work()
    boxes = {}
    ass = write_ass(opts, boxes=boxes)
    pw, ph = preview_size(v, 1280)
    out = f"f_{uuid.uuid4().hex[:8]}.jpg"
    t = max(0.0, min(float(t), max(0.0, v["duration"] - 0.05)))
    box = None
    shift = float(L.resolve_opts(opts).get("shift") or 0)
    for bx in boxes.values():
        if bx.get("r") and bx["s"] <= t < bx["e"]:
            W, H = float(v["width"]), float(v["height"])
            r = bx["r"]
            box = {"a": bx["a"], "x0": r[0] / W, "y0": r[1] / H, "x1": r[2] / W, "y1": r[3] / H,
                   "posX": bx["posX"], "posPct": bx["posPct"], "sizePct": bx["sizePct"],
                   "start": bx["s"] - shift, "end": bx["e"] - shift}
            break
    cmd = [T["ffmpeg"], "-hide_banner", "-loglevel", "error", "-nostdin", "-y", "-ss", f"{t:.3f}", "-copyts", "-start_at_zero",
           "-i", src_path(), "-frames:v", "1", "-vf", f"scale={pw}:{ph},ass={ass}:fontsdir=fonts", "-q:v", "3", out]
    r = subprocess.run(cmd, capture_output=True, text=True, cwd=WORK, timeout=90, **NOWIN)
    p = os.path.join(WORK, out)
    if r.returncode != 0 or not os.path.exists(p):
        return {"error": (r.stderr.strip().splitlines() or ["não consegui gerar a prévia"])[-1]}
    with open(p, "rb") as f:
        data = base64.b64encode(f.read()).decode()
    os.remove(p)
    return {"image": "data:image/jpeg;base64," + data, "t": t, "box": box, "proxy": proxy_public()}


def proxy_public():
    same = PROXY["key"] == PROJECT["key"]
    return {"status": PROXY["status"] if same else "none", "progress": round(PROXY["progress"], 3) if same else 0}


_THUMBS = {}
THUMB_WORDS = [{"w": "O", "s": 0.2, "e": 0.4}, {"w": "segredo", "s": 0.45, "e": 0.8}, {"w": "do", "s": 0.85, "e": 1.0},
               {"w": "café", "s": 1.05, "e": 4.0, "hl": True}]


def render_thumbs(opts):
    """Miniatura real de cada estilo (o mesmo desenho da exportação), com as cores e fontes atuais."""
    o = dict(opts or {})
    keep = {k: o.get(k) for k in ("color", "accent", "font", "hlFont", "shadow", "hlScale", "upper")}
    out = {}
    for t in L.TEMPLATES:
        key = json.dumps([t["id"], keep], sort_keys=True)
        if key in _THUMBS:
            out[t["id"]] = _THUMBS[key]
            continue
        oo = dict(keep, tpl=t["id"], anim="none", posPct=50, maxWords=6, sizePct=118)
        name = f"th_{uuid.uuid4().hex[:8]}.ass"
        with open(os.path.join(WORK, name), "w", encoding="utf-8") as f:
            f.write(L.build_ass(THUMB_WORDS, oo, 540, 960))
        cmd = [T["ffmpeg"], "-hide_banner", "-loglevel", "error", "-nostdin", "-y", "-f", "lavfi", "-i",
               "color=c=0x24272c:s=540x960:r=10:d=3", "-ss", "2.5", "-frames:v", "1",
               "-vf", f"ass={name}:fontsdir=fonts,crop=440:246:50:357,scale=240:-2", "-f", "image2pipe", "-c:v", "mjpeg",
               "-q:v", "4", "-"]
        try:
            r = subprocess.run(cmd, capture_output=True, cwd=WORK, timeout=30, **NOWIN)
            if r.returncode == 0 and r.stdout:
                _THUMBS[key] = out[t["id"]] = "data:image/jpeg;base64," + base64.b64encode(r.stdout).decode()
        finally:
            try:
                os.remove(os.path.join(WORK, name))
            except OSError:
                pass
    if len(_THUMBS) > 400:
        _THUMBS.clear()
    return {"thumbs": out}


def render_clip(t, dur, opts):
    v = PROJECT["video"]
    cleanup_work()
    ass = write_ass(opts)
    pw, ph = preview_size(v, 1280)
    out = f"c_{uuid.uuid4().hex[:8]}.mp4"
    t = max(0.0, min(float(t), max(0.0, v["duration"] - 0.5)))
    dur = max(1.0, min(float(dur), 8.0))
    cmd = [T["ffmpeg"], "-hide_banner", "-loglevel", "error", "-nostdin", "-y", "-ss", f"{t:.3f}", "-copyts", "-start_at_zero",
           "-t", f"{dur:.2f}", "-i", v["path"], "-an",
           "-vf", f"scale={pw}:{ph},ass={ass}:fontsdir=fonts,setpts=PTS-STARTPTS,fps=30",
           "-c:v", "libx264", "-preset", "veryfast", "-crf", "26", "-pix_fmt", "yuv420p", "-movflags", "+faststart", out]
    r = subprocess.run(cmd, capture_output=True, text=True, cwd=WORK, timeout=180, **NOWIN)
    if r.returncode != 0 or not os.path.exists(os.path.join(WORK, out)):
        return {"error": (r.stderr.strip().splitlines() or ["não consegui gerar a prévia"])[-1]}
    return {"url": f"/api/file?k={TOKEN}&name={out}", "t": t, "dur": dur}


PLAY = {"proc": None, "dir": None}


def stop_play():
    p, d = PLAY["proc"], PLAY["dir"]
    PLAY["proc"], PLAY["dir"] = None, None
    if p and p.poll() is None:
        try:
            p.kill()
            p.wait(timeout=5)
        except Exception:  # noqa: BLE001
            pass
    if d:
        shutil.rmtree(d, ignore_errors=True)


def start_play(t, opts, hls):
    """Toca o vídeo com a legenda e o som a partir de `t`.
    hls=True (janela do Mac): gera em pedaços de 2 s enquanto toca, até o fim do vídeo.
    hls=False: gera um trecho de 30 s e devolve o arquivo."""
    v = PROJECT["video"]
    stop_play()
    cleanup_work()
    t = max(0.0, min(float(t), max(0.0, v["duration"] - 0.3)))
    ass = write_ass(opts, offset=t)
    pw, ph = preview_size(v, 1280)
    vf = f"scale={pw}:{ph},ass={ass}:fontsdir=fonts" + (",fps=30" if v["fps"] > 31 else "") + ",format=yuv420p"
    base = [T["ffmpeg"], "-hide_banner", "-loglevel", "error", "-nostdin", "-y", "-ss", f"{t:.3f}", "-i", src_path(),
            "-map", "0:v:0", "-map", "0:a:0?", "-vf", vf, "-c:v", "libx264", "-preset", "veryfast", "-crf", "23",
            "-force_key_frames", "expr:gte(t,n_forced*1)", "-sc_threshold", "0", "-c:a", "aac", "-b:a", "128k", "-ac", "2"]
    if not hls:
        out = f"c_{uuid.uuid4().hex[:8]}.mp4"
        dur = min(30.0, v["duration"] - t)
        r = subprocess.run(base + ["-t", f"{dur:.2f}", "-movflags", "+faststart", out], capture_output=True, text=True,
                           cwd=WORK, timeout=300, **NOWIN)
        if r.returncode != 0 or not os.path.exists(os.path.join(WORK, out)):
            return {"error": (r.stderr.strip().splitlines() or ["não consegui tocar o vídeo"])[-1]}
        return {"url": f"/api/file?k={TOKEN}&name={out}", "t": t, "dur": dur, "hls": False}
    name = f"play_{uuid.uuid4().hex[:8]}"
    d = os.path.join(WORK, name)
    os.makedirs(d)
    cmd = base + ["-f", "hls", "-hls_time", "1", "-hls_list_size", "0", "-hls_playlist_type", "event",
                  "-hls_segment_filename", f"{name}/s%05d.ts", f"{name}/p.m3u8"]
    p = subprocess.Popen(cmd, cwd=WORK, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, **NOWIN)
    PLAY["proc"], PLAY["dir"] = p, d
    pl = os.path.join(d, "p.m3u8")
    t0 = time.time()
    while time.time() - t0 < 25:
        try:
            with open(pl, encoding="utf-8") as f:
                if ".ts" in f.read():
                    break
        except OSError:
            pass
        if p.poll() is not None:
            break
        time.sleep(0.08)
    else:
        stop_play()
        return {"error": "demorou demais para começar a tocar"}
    if p.poll() is not None and not os.path.exists(pl):
        err = (p.stderr.read().decode("utf-8", "replace").strip().splitlines() or ["não consegui tocar o vídeo"])[-1]
        stop_play()
        return {"error": err}
    return {"url": f"/hls/{TOKEN}/{name}/p.m3u8", "t": t, "dur": v["duration"] - t, "hls": True}


def out_folder(settings):
    v = PROJECT["video"]
    if settings.get("dest") == "custom" and settings.get("outDir"):
        return settings["outDir"]
    if v["path"] in UPLOADS:
        return fallback_dir()
    return os.path.dirname(v["path"])


def do_export(opts, outputs, settings):
    v = PROJECT["video"]
    if not PROJECT["words"]:
        raise RuntimeError("transcreva o vídeo antes de exportar")
    folder = out_folder(settings)
    os.makedirs(folder, exist_ok=True)
    base = os.path.splitext(v["name"])[0]
    todo = [k for k in ("mov", "mp4", "srt") if outputs.get(k)]
    if not todo:
        raise RuntimeError("escolha pelo menos um arquivo para exportar")
    cleanup_work()
    W, H, dur = v["width"], v["height"], v["duration"]
    n = len(todo)
    for idx, kind in enumerate(todo):
        b, s = idx / n, 1.0 / n
        if kind == "srt":
            TASK["msg"] = "Salvando o arquivo de legenda (.srt)…"
            d = L.resolve_opts(opts)
            path = unique_path(folder, base, "", ".srt")
            with open(path, "w", encoding="utf-8") as f:
                f.write(L.build_srt(PROJECT["words"], 7, float(d.get("shift") or 0)))
            TASK["outputs"].append({"kind": "srt", "path": path, "size": os.path.getsize(path)})
            TASK["progress"] = b + s
        elif kind == "mov":
            TASK["msg"] = "Gerando a legenda com fundo transparente (Premiere)…"
            a_rgb = write_ass(opts, f"x_{uuid.uuid4().hex[:6]}.ass")
            a_alpha = write_ass(opts, f"x_{uuid.uuid4().hex[:6]}.ass", alpha=True)
            path = unique_path(folder, base, "_legendas", ".mov")
            part = path + ".part"
            fps = v["fpsStr"] or "30/1"
            src = f"color=c=black:s={W}x{H}:r={fps}:d={dur:.3f},format=rgba"
            fc = (f"[0:v]ass={a_rgb}:fontsdir=fonts,format=gbrp[c];"
                  f"[1:v]ass={a_alpha}:fontsdir=fonts,format=gbrp,split[a1][a2];"
                  f"[c][a1]unpremultiply[cu];[a2]format=gray[ag];[cu][ag]alphamerge,format=yuva444p10le[out]")
            cmd = [T["ffmpeg"], "-hide_banner", "-loglevel", "error", "-nostdin", "-y", "-progress", "pipe:1", "-nostats",
                   "-f", "lavfi", "-i", src, "-f", "lavfi", "-i", src, "-filter_complex", fc, "-map", "[out]",
                   "-c:v", "prores", "-profile:v", "4", "-pix_fmt", "yuva444p10le", "-vendor", "apl0",
                   "-alpha_bits", "16", "-t", f"{dur:.3f}", "-f", "mov", part]
            try:
                run_proc(cmd, b, s, dur, cwd=WORK)
                os.replace(part, path)
            finally:
                if os.path.exists(part):
                    os.remove(part)
            TASK["outputs"].append({"kind": "mov", "path": path, "size": os.path.getsize(path)})
        elif kind == "mp4":
            vq = outputs.get("vq") or "orig"
            TASK["msg"] = "Gravando o vídeo legendado" + (" na qualidade original…" if vq == "orig" else "…")
            ass = write_ass(opts)
            venc, ext, aenc = burn_plan(v, vq)
            path = unique_path(folder, base, "_legendado", ext)
            part = path + ".part"
            cmd = [T["ffmpeg"], "-hide_banner", "-loglevel", "error", "-nostdin", "-y", "-progress", "pipe:1", "-nostats",
                   "-i", v["path"], "-map", "0:v:0", "-map", "0:a?", "-map_metadata", "0",
                   "-vf", f"ass={ass}:fontsdir=fonts"] + venc + aenc
            cmd += ["-movflags", "+faststart", "-f", "mov" if ext == ".mov" else "mp4", part]
            try:
                run_proc(cmd, b, s, dur, cwd=WORK)
                os.replace(part, path)
            finally:
                if os.path.exists(part):
                    os.remove(part)
            TASK["outputs"].append({"kind": "mp4", "path": path, "size": os.path.getsize(path)})


_ENC = {"v": None}


def encoders():
    if _ENC["v"] is None:
        try:
            r = subprocess.run([T["ffmpeg"], "-hide_banner", "-encoders"], capture_output=True, text=True, timeout=20, **NOWIN)
            _ENC["v"] = set(re.findall(r"^\s*V\S*\s+(\S+)", r.stdout, re.M))
        except Exception:  # noqa: BLE001
            _ENC["v"] = set()
    return _ENC["v"]


def burn_plan(v, vq):
    """(parâmetros de vídeo, extensão, parâmetros de áudio) para gravar o vídeo com a legenda.
    "orig": mesmo tipo de arquivo do original (H.264/HEVC/ProRes), compressão quase sem perda, áudio copiado."""
    enc = encoders()
    src_ext = os.path.splitext(v["path"])[1].lower()
    ten_bit = "10" in (v.get("pixFmt") or "") or "12" in (v.get("pixFmt") or "")
    color = []
    for key, flag in (("color_primaries", "-color_primaries"), ("color_transfer", "-color_trc"),
                      ("color_space", "-colorspace"), ("color_range", "-color_range")):
        if (v.get("color") or {}).get(key):
            color += [flag, v["color"][key]]
    pro = (v.get("vcodec") or "") in ("prores", "dnxhd", "cfhd", "rawvideo", "v210")
    if vq == "prores" or (vq == "orig" and pro):
        venc = ["-c:v", "prores_ks", "-profile:v", "3", "-pix_fmt", "yuv422p10le", "-vendor", "apl0"] + color
        ext = ".mov"
    elif vq == "leve":
        venc = ["-c:v", "libx264", "-preset", "medium", "-crf", "20", "-pix_fmt", "yuv420p", "-profile:v", "high", "-tag:v", "avc1"]
        ext = ".mp4"
    else:
        ext = ".mov" if src_ext == ".mov" else ".mp4"
        if ((v.get("vcodec") or "") in ("hevc", "h265") or ten_bit) and "libx265" in enc:
            pix = "yuv420p10le" if ten_bit else "yuv420p"
            venc = ["-c:v", "libx265", "-preset", "medium", "-crf", "15", "-pix_fmt", pix, "-tag:v", "hvc1",
                    "-x265-params", "log-level=error"] + color
        else:
            venc = ["-c:v", "libx264", "-preset", "medium", "-crf", "14", "-pix_fmt", "yuv420p", "-profile:v", "high",
                    "-tag:v", "avc1"] + color
    ac = v.get("acodec") or ""
    if vq == "leve":
        aenc = ["-c:a", "aac", "-b:a", "192k"]
    elif ac in ("aac", "mp3", "ac3", "eac3", "alac") or (ext == ".mov" and ac.startswith("pcm_")):
        aenc = ["-c:a", "copy"]
    elif ext == ".mov":
        aenc = ["-c:a", "pcm_s16le"]
    else:
        aenc = ["-c:a", "aac", "-b:a", "320k"]
    return venc, ext, aenc


# ---------------------------------------------------------------- HTTP
MIME = {".mp4": "video/mp4", ".jpg": "image/jpeg", ".ttf": "font/ttf"}


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *a):
        pass

    def _send(self, code, body, ctype="application/json"):
        if isinstance(body, (dict, list)):
            body = json.dumps(body).encode()
        elif isinstance(body, str):
            body = body.encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype + ("; charset=utf-8" if ctype.startswith("text") or "json" in ctype else ""))
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _host_ok(self):
        return (self.headers.get("Host") or "").split(":")[0] in ("127.0.0.1", "localhost")

    def _authed(self):
        return self._host_ok() and self.headers.get("X-K") == TOKEN

    def _serve_file(self, path, ctype):
        size = os.path.getsize(path)
        start, end = 0, size - 1
        rng = self.headers.get("Range")
        code = 200
        if rng:
            m = re.match(r"bytes=(\d*)-(\d*)", rng)
            if m:
                if m.group(1):
                    start = int(m.group(1))
                    if m.group(2):
                        end = min(int(m.group(2)), size - 1)
                elif m.group(2):
                    start = max(0, size - int(m.group(2)))
                if start > end:
                    self.send_response(416)
                    self.send_header("Content-Range", f"bytes */{size}")
                    self.send_header("Content-Length", "0")
                    self.end_headers()
                    return
                code = 206
        length = end - start + 1
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("Content-Length", str(length))
        if code == 206:
            self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        with open(path, "rb") as f:
            f.seek(start)
            left = length
            while left > 0:
                data = f.read(min(1 << 20, left))
                if not data:
                    break
                try:
                    self.wfile.write(data)
                except (BrokenPipeError, ConnectionResetError):
                    break
                left -= len(data)

    def do_GET(self):
        if not self._host_ok():
            return self._send(403, {"error": "forbidden"})
        parsed = urllib.parse.urlparse(self.path)
        path, q = parsed.path, urllib.parse.parse_qs(parsed.query)
        if path == "/":
            with open(os.path.join(BASE, "index.html"), encoding="utf-8") as f:
                html = f.read().replace("__TOKEN__", TOKEN)
            return self._send(200, html, "text/html")
        if path == "/icon.png":
            p = os.path.join(BASE, "icon.png")
            if os.path.isfile(p):
                return self._serve_file(p, "image/png")
            return self._send(404, {"error": "not found"})
        if path.startswith("/hls/"):
            parts = path.split("/")
            if len(parts) == 5 and parts[2] == TOKEN and re.match(r"^play_[0-9a-f]+$", parts[3]) and re.match(r"^[\w]+\.(m3u8|ts)$", parts[4]):
                p = os.path.join(WORK, parts[3], parts[4])
                if os.path.isfile(p):
                    return self._serve_file(p, "application/vnd.apple.mpegurl" if p.endswith(".m3u8") else "video/mp2t")
            return self._send(404, {"error": "not found"})
        if path == "/favicon.ico":
            self.send_response(204)
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        if path.startswith("/fonts/"):
            name = os.path.basename(path)
            p = os.path.join(BASE, "fonts", name)
            if name.endswith(".ttf") and os.path.isfile(p):
                return self._serve_file(p, "font/ttf")
            return self._send(404, {"error": "not found"})
        if path == "/api/file":
            if q.get("k", [""])[0] != TOKEN:
                return self._send(403, {"error": "forbidden"})
            name = os.path.basename(q.get("name", [""])[0])
            p = os.path.join(WORK, name)
            if name and os.path.isfile(p) and os.path.splitext(name)[1] in MIME:
                return self._serve_file(p, MIME[os.path.splitext(name)[1]])
            return self._send(404, {"error": "not found"})
        if not self._authed():
            return self._send(403, {"error": "forbidden"})
        if path == "/api/init":
            return self._send(200, {
                "settings": load_settings(), "deps": deps(), "templates": [
                    {k: t.get(k) for k in ("id", "nome", "desc", "accent", "layout", "pack")} for t in L.TEMPLATES],
                "langs": LANGS, "fonts": list_fonts(), "presets": L.PRESETS, "palette": L.PALETTE, "task": task_public(), "fallbackDir": fallback_dir(), "platform": "mac" if IS_MAC else "other",
                **public_video(),
            })
        if path == "/api/status":
            return self._send(200, {"task": task_public(), "words": len(PROJECT["words"])})
        return self._send(404, {"error": "not found"})

    def _upload(self):
        q = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
        name = safe_name(q.get("name", ["video"])[0])
        total = int(self.headers.get("Content-Length") or 0)
        d = tempfile.mkdtemp(prefix="cl_up_")
        dest = os.path.join(d, name)
        remaining = total
        try:
            with open(dest, "wb") as f:
                while remaining > 0:
                    chunk = self.rfile.read(min(1 << 20, remaining))
                    if not chunk:
                        break
                    f.write(chunk)
                    remaining -= len(chunk)
        except OSError as e:
            shutil.rmtree(d, ignore_errors=True)
            return self._send(200, {"error": f"não consegui copiar o vídeo ({e})"})
        if remaining > 0:
            shutil.rmtree(d, ignore_errors=True)
            return self._send(200, {"error": "a cópia do vídeo foi interrompida"})
        UPLOADS[dest] = d
        return self._send(200, open_video(dest))

    def do_POST(self):
        if self.path.startswith("/api/bye") and self._host_ok() and self.path.endswith(TOKEN):
            self.rfile.read(int(self.headers.get("Content-Length") or 0))
            STATE["bye"] = time.time()
            return self._send(200, {"ok": True})
        if not self._authed():
            return self._send(403, {"error": "forbidden"})
        if self.path.split("?")[0] == "/api/upload":
            return self._upload()
        n = int(self.headers.get("Content-Length") or 0)
        try:
            body = json.loads(self.rfile.read(n) or b"{}")
        except ValueError:
            body = {}
        path = self.path.split("?")[0]

        if path == "/api/ping":
            STATE["last_ping"] = time.time()
            STATE["bye"] = None
            return self._send(200, {"ok": True, "rev": STATE["rev"]})
        if path == "/api/quit":
            self._send(200, {"ok": True})
            threading.Thread(target=lambda: (stop_play(), bridge_bye(), time.sleep(0.3), os._exit(0)), daemon=True).start()
            return
        if path == "/api/settings":
            save_settings(body)
            return self._send(200, {"ok": True})
        if path == "/api/deps":
            return self._send(200, deps())

        if path == "/api/pick-video":
            out, err = pick_video_dialog()
            if not out:
                return self._send(200, {"video": None, "error": err})
            return self._send(200, open_video(out.strip()))
        if path == "/api/pick-folder":
            out, err = pick_folder_dialog()
            return self._send(200, {"folder": (out or "").strip(), "error": err})
        if path == "/api/resolve":
            p = resolve_original(str(body.get("name", "")), int(body.get("size") or 0), float(body.get("mtime") or 0))
            if p:
                return self._send(200, open_video(p))
            return self._send(200, {"video": None})
        if path == "/api/close-video":
            return self._send(200, close_video())
        if path == "/api/open":
            p = body.get("path", "")
            if not os.path.isfile(p):
                return self._send(200, {"error": "arquivo não encontrado"})
            return self._send(200, open_video(p))

        if path == "/api/proxy":
            return self._send(200, proxy_public())
        if path == "/api/chunks":
            return self._send(200, {"chunks": chunks_payload(body.get("opts")), "words": len(PROJECT["words"])})
        if path == "/api/edit":
            ws = PROJECT["words"]
            a, b = int(body.get("a", 0)), int(body.get("b", 0))
            if 0 <= a < b <= len(ws):
                PROJECT["words"] = L.clean_words(L.edit_range(ws, a, b, str(body.get("text", ""))))
                save_project()
            return self._send(200, {"chunks": chunks_payload(body.get("opts")), "words": len(PROJECT["words"])})

        if path == "/api/chunk-style":
            set_chunk_style(body.get("opts"), body.get("starts") or [], body.get("set") or {}, bool(body.get("clear")))
            return self._send(200, {"chunks": chunks_payload(body.get("opts")), "words": len(PROJECT["words"])})
        if path == "/api/chunk-time":
            stop_play()
            set_chunk_time(body.get("opts"), body.get("a", -1), body.get("start"), body.get("end"), bool(body.get("reset")))
            return self._send(200, {"chunks": chunks_payload(body.get("opts")), "words": len(PROJECT["words"])})
        if path == "/api/preview-frame":
            if not PROJECT["video"] or not T["ffmpeg"]:
                return self._send(200, {"error": "abra um vídeo primeiro"})
            return self._send(200, render_frame(body.get("t", 0), body.get("opts")))
        if path == "/api/tpl-thumbs":
            if not T["ffmpeg"] or not has_ass():
                return self._send(200, {"thumbs": {}})
            return self._send(200, render_thumbs(body.get("opts")))
        if path == "/api/play":
            if not PROJECT["video"] or not T["ffmpeg"]:
                return self._send(200, {"error": "abra um vídeo primeiro"})
            return self._send(200, start_play(body.get("t", 0), body.get("opts"), bool(body.get("hls"))))
        if path == "/api/play-stop":
            stop_play()
            return self._send(200, {"ok": True})
        if path == "/api/preview-clip":
            if not PROJECT["video"] or not T["ffmpeg"] or not PROJECT["words"]:
                return self._send(200, {"error": "transcreva o vídeo primeiro"})
            return self._send(200, render_clip(body.get("t", 0), body.get("dur", 4), body.get("opts")))

        if path == "/api/transcribe":
            lang = body.get("lang", "pt")
            if lang not in [l[0] for l in LANGS]:
                lang = "pt"
            ok = start_task("transcribe", do_transcribe, lang, body.get("model", "turbo"))
            return self._send(200, {"ok": ok})
        if path == "/api/download-model":
            return self._send(200, {"ok": start_task("download", do_download_model, body.get("model", "turbo"))})
        if path == "/api/install-deps":
            return self._send(200, {"ok": start_task("install", do_install_deps)})
        if path == "/api/export":
            settings = {"dest": body.get("dest", "same"), "outDir": body.get("outDir", "")}
            ok = start_task("export", do_export, body.get("opts"), body.get("outputs", {}), settings)
            return self._send(200, {"ok": ok})
        if path == "/api/cancel":
            TASK["cancel"] = True
            p = TASK.get("proc")
            if p:
                try:
                    p.terminate()
                except Exception:  # noqa: BLE001
                    pass
            return self._send(200, {"ok": True})
        if path == "/api/reveal":
            p = body.get("path", "")
            allowed = {o["path"] for o in TASK["outputs"]}
            if p in allowed and os.path.exists(p):
                if IS_MAC:
                    subprocess.Popen(["open", "-R", p])
                elif IS_WIN:
                    subprocess.Popen(["explorer.exe", "/select," + os.path.normpath(p)])
                else:
                    subprocess.Popen(["xdg-open", os.path.dirname(p)])
                return self._send(200, {"ok": True})
            return self._send(200, {"ok": False})
        return self._send(404, {"error": "not found"})


def watchdog():
    while True:
        time.sleep(2)
        if task_busy():
            continue
        now = time.time()
        if (STATE["bye"] and now - STATE["bye"] > 8) or now - STATE["last_ping"] > 600:
            stop_play()
            bridge_bye()
            os._exit(0)


def _edge():
    for base in (os.environ.get("ProgramFiles(x86)"), os.environ.get("ProgramFiles"), os.environ.get("LOCALAPPDATA")):
        if base:
            p = os.path.join(base, "Microsoft", "Edge", "Application", "msedge.exe")
            if os.path.isfile(p):
                return p
    return None


def open_window(url):
    try:
        if IS_WIN:
            edge = _edge()
            if edge:
                prof = os.path.join(DATA, "janela")
                subprocess.Popen([edge, f"--app={url}", "--window-size=1500,940", f"--user-data-dir={prof}",
                                  "--no-first-run", "--no-default-browser-check"], **NOWIN)
                return
        if IS_MAC:
            for app in ("Google Chrome", "Microsoft Edge"):
                if os.path.isdir(f"/Applications/{app}.app"):
                    subprocess.Popen(["open", "-na", app, "--args", f"--app={url}", "--window-size=1240,820"])
                    return
            subprocess.Popen(["open", url])
            return
    except Exception:  # noqa: BLE001
        pass
    import webbrowser
    webbrowser.open(url)


# ---------------------------------------------------------------- ponte com o painel do Premiere
# O painel (UXP) não usa rede: conversa por arquivos numa pasta do app. Ele grava req-<id>.json e o app responde
# em res-<id>.json; alive.json diz que o app está aberto e o que está carregado.
BRIDGE_DIR = os.path.join(DATA, "premiere")


def bridge_status():
    v = PROJECT["video"]
    return {"ok": True, "app": APP_NAME, "pid": os.getpid(), "t": time.time(),
            "video": {"path": v["path"], "name": v["name"]} if v else None,
            "words": len(PROJECT["words"]), "task": task_public()}


def show_app():
    if IS_WIN and STATE.get("port"):
        # no Windows a janela é o Edge em modo app; se o usuário fechou, abre de novo
        if time.time() - STATE["last_ping"] > 6:
            open_window(f"http://127.0.0.1:{STATE['port']}/")
        return
    if IS_MAC:
        try:
            subprocess.Popen(["/usr/bin/open", "-b", "app.legendas"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        except Exception:  # noqa: BLE001
            pass


def bridge_open(path):
    if not path or not os.path.isfile(path):
        raise RuntimeError("não achei o vídeo exportado da sequência")
    v = PROJECT["video"]
    if not v or os.path.abspath(v["path"]) != os.path.abspath(path) or PROJECT["key"] != proj_key(path):
        if task_busy():
            raise RuntimeError("o Legendas está ocupado com outra tarefa; espere terminar")
        stop_play()
        open_video(path)
        STATE["rev"] += 1  # a janela do app recarrega e mostra o vídeo novo


def bridge_handle(req):
    cmd = req.get("cmd")
    if cmd in ("ping", "task"):
        return bridge_status()
    if cmd == "show":
        show_app()
        return bridge_status()
    if cmd == "open":
        bridge_open(req.get("path"))
        if req.get("transcribe") and not PROJECT["words"] and not task_busy():
            st = load_settings()
            lang = req.get("lang") or st.get("lang") or "pt"
            if lang not in [l[0] for l in LANGS]:
                lang = "pt"
            start_task("transcribe", do_transcribe, lang, st.get("model") or "turbo")
        show_app()
        return bridge_status()
    if cmd == "export":
        bridge_open(req.get("path"))
        if not PROJECT["words"]:
            raise RuntimeError("a sequência ainda não foi transcrita")
        out_dir = req.get("outDir") or ""
        if out_dir:
            os.makedirs(out_dir, exist_ok=True)
        opts = load_settings().get("opts") or {}
        ok = start_task("export", do_export, opts, {"mov": True},
                        {"dest": "custom" if out_dir else "same", "outDir": out_dir})
        if not ok:
            raise RuntimeError("o Legendas está ocupado com outra tarefa; espere terminar")
        return bridge_status()
    raise RuntimeError("comando desconhecido: %s" % cmd)


def _write_json(path, data):
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False)
    os.replace(tmp, path)


def bridge_loop():
    last_alive = 0.0
    while True:
        try:
            os.makedirs(BRIDGE_DIR, exist_ok=True)
            now = time.time()
            if now - last_alive > 1.0:
                _write_json(os.path.join(BRIDGE_DIR, "alive.json"), bridge_status())
                last_alive = now
            for f in sorted(glob.glob(os.path.join(BRIDGE_DIR, "req-*.json"))):
                rid = os.path.basename(f)[4:-5]
                try:
                    with open(f, encoding="utf-8") as fh:
                        req = json.load(fh)
                except Exception:  # noqa: BLE001
                    if now - os.path.getmtime(f) > 5:
                        os.remove(f)
                    continue
                os.remove(f)
                try:
                    res = bridge_handle(req)
                except Exception as e:  # noqa: BLE001
                    res = {"ok": False, "error": str(e), **{k: v for k, v in bridge_status().items() if k != "ok"}}
                _write_json(os.path.join(BRIDGE_DIR, "res-%s.json" % rid), res)
            for f in glob.glob(os.path.join(BRIDGE_DIR, "res-*.json")):
                if now - os.path.getmtime(f) > 600:
                    os.remove(f)
        except Exception as e:  # noqa: BLE001
            print("ponte Premiere:", e, flush=True)
        time.sleep(0.25)


def bridge_bye():
    try:
        os.remove(os.path.join(BRIDGE_DIR, "alive.json"))
    except OSError:
        pass


def restore_last():
    """Ao abrir o app, volta para o último vídeo trabalhado (se o arquivo ainda existir e o usuário não o fechou)."""
    if os.path.exists(CLOSED_FLAG):
        return
    try:
        files = sorted(glob.glob(os.path.join(PROJ_DIR, "*.json")), key=os.path.getmtime, reverse=True)
        for f in files[:5]:
            with open(f, encoding="utf-8") as fh:
                p = json.load(fh).get("path")
            if p and os.path.isfile(p) and not os.path.basename(os.path.dirname(p)).startswith("cl_up_"):
                open_video(p)
                return
    except Exception:  # noqa: BLE001
        pass


def main():
    restore_last()
    threading.Thread(target=bridge_loop, daemon=True).start()
    import atexit
    atexit.register(bridge_bye)
    srv = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    srv.daemon_threads = True
    STATE["port"] = srv.server_address[1]
    url = f"http://127.0.0.1:{STATE['port']}/"
    print(APP_NAME, "em", url, "| ffmpeg:", T["ffmpeg"], "| whisper:", T["whisper"], flush=True)
    if IS_MAC and "--no-open" not in sys.argv:
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        try:
            import janela_mac
            icone = os.path.abspath(os.path.join(BASE, "..", "AppIcon.icns"))
            janela_mac.abrir(url, APP_NAME, icone, largura=1560, altura=980, pode_fechar=lambda: not task_busy())
        except Exception as e:  # noqa: BLE001
            print("Janela própria falhou:", e, flush=True)
        threading.Thread(target=watchdog, daemon=True).start()
        open_window(url)
        while True:
            time.sleep(3600)
    threading.Thread(target=watchdog, daemon=True).start()
    if "--no-open" not in sys.argv:
        open_window(url)
    else:
        print(url, flush=True)
    srv.serve_forever()


if __name__ == "__main__":
    main()
