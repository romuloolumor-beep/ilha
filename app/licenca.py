# -*- coding: utf-8 -*-
"""Ilha — assinatura anual. Login por e-mail + código no servidor definido em ILHA_SERVIDOR.
Sem internet, abre por até 3 dias desde a última conferência que deu certo."""
import json
import os
import platform
import socket
import threading
import time
import urllib.error
import urllib.request
import uuid

SERVIDOR = os.environ.get("ILHA_SERVIDOR") or "http://127.0.0.1:8787"
VERSAO = "3.3"
DIA = 86400
TROCA = {}           # estado em memória
_L = threading.Lock()


def _sup():
    if os.environ.get("ILHA_LIC_DIR"):
        return os.environ["ILHA_LIC_DIR"]
    if os.name == "nt":
        return os.path.join(os.environ.get("APPDATA") or os.path.expanduser("~"), "Ilha")
    return os.path.join(os.path.expanduser("~"), "Library", "Application Support", "Ilha")


ARQ = os.path.join(_sup(), "licenca.json")


def _le():
    try:
        return json.load(open(ARQ, encoding="utf-8"))
    except Exception:
        return {}


def _grava(d):
    os.makedirs(os.path.dirname(ARQ), exist_ok=True)
    tmp = ARQ + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(d, f)
    os.replace(tmp, ARQ)
    try:
        os.chmod(ARQ, 0o600)
    except OSError:
        pass


def aparelho():
    d = _le()
    if not d.get("aparelho"):
        d["aparelho"] = "ilha-" + uuid.uuid4().hex
        _grava(d)
    return d["aparelho"]


def _nome():
    try:
        return (socket.gethostname() or platform.node() or "computador")[:60]
    except Exception:
        return "computador"


class SemRede(Exception):
    pass


def _chama(caminho, corpo=None, token=None):
    h = {"User-Agent": "Ilha/%s (%s)" % (VERSAO, "Windows" if os.name == "nt" else "Mac"), "Content-Type": "application/json"}
    if token:
        h["Authorization"] = "Bearer " + token
    req = urllib.request.Request(SERVIDOR + caminho, data=json.dumps(corpo).encode() if corpo is not None else None, headers=h,
                                 method="POST" if corpo is not None else "GET")
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            return r.status, json.loads(r.read() or b"{}")
    except urllib.error.HTTPError as e:
        try:
            return e.code, json.loads(e.read() or b"{}")
        except Exception:
            return e.code, {}
    except Exception as e:                      # sem internet, DNS, tempo esgotado
        raise SemRede(str(e))


def _resumo(d, offline=False):
    return {"access": bool(d.get("access")), "status": d.get("status") or "signed_out", "email": d.get("email") or "",
            "paid_until": d.get("paid_until") or 0, "lifetime": bool(d.get("lifetime")), "renewing": d.get("renewing", True),
            "checkout_url": d.get("checkout_url") or "https://example.com/",
            "support_url": d.get("support_url") or "https://example.com/",
            "offline": offline}


def estado(forcar=True):
    """Confere com o servidor. Sem internet, usa a última conferência (até OFFLINE_DAYS dias)."""
    with _L:
        d = _le()
        if not d.get("token"):
            TROCA.update(_resumo({"status": "signed_out", **{k: d.get(k) for k in ("email", "checkout_url", "support_url")}}))
            return dict(TROCA)
        if not forcar and TROCA and time.time() - TROCA.get("_t", 0) < 600:
            return dict(TROCA)
        try:
            st, r = _chama("/license", token=d["token"])
        except SemRede:
            dias = d.get("offline_days") or 3
            ok = d.get("access") and time.time() - (d.get("conferido") or 0) < dias * DIA and (d.get("paid_until") or 0) / 1000 > time.time()
            TROCA.update(_resumo(dict(d, access=bool(ok), status=d.get("status") if ok else "offline_expired"), offline=True), _t=time.time())
            return dict(TROCA)
        if st == 401:                       # saiu deste computador (outro entrou, ou foi desativado)
            d.pop("token", None)
            d.update(access=False, status="signed_out")
        elif st == 200:
            d.update({k: r.get(k) for k in ("access", "status", "email", "paid_until", "lifetime", "renewing", "checkout_url", "support_url", "offline_days") if k in r})
            d["conferido"] = time.time()
        _grava(d)
        TROCA.update(_resumo(d), _t=time.time())
        return dict(TROCA)


def liberado():
    """Para as outras funções do app: sem conferir de novo a cada clique."""
    if not TROCA:
        estado()
    elif time.time() - TROCA.get("_t", 0) > 6 * 3600:
        estado()
    return bool(TROCA.get("access"))


def codigo(email):
    email = (email or "").strip().lower()
    try:
        st, r = _chama("/auth/start", {"email": email})
    except SemRede:
        raise ValueError("Sem internet. Conecte e tente de novo.")
    if st != 200:
        e = ValueError(r.get("error") or "Não consegui mandar o código agora.")
        e.dados = r
        raise e
    d = _le()
    d["email"] = email
    _grava(d)
    return {"email": email, "dev_code": r.get("dev_code")}


def entrar(email, cod):
    email = (email or "").strip().lower()
    try:
        st, r = _chama("/auth/verify", {"email": email, "code": (cod or "").strip(), "device": aparelho(), "device_name": _nome()})
    except SemRede:
        raise ValueError("Sem internet. Conecte e tente de novo.")
    if st != 200 or not r.get("token"):
        raise ValueError(r.get("error") or "Não deu certo. Peça outro código.")
    with _L:
        d = _le()
        d.update({k: r.get(k) for k in ("token", "access", "status", "email", "paid_until", "lifetime", "renewing", "checkout_url", "support_url", "offline_days")})
        d["conferido"] = time.time()
        _grava(d)
        TROCA.clear()
        TROCA.update(_resumo(d), _t=time.time())
    return dict(TROCA)


def sair():
    with _L:
        d = _le()
        t = d.pop("token", None)
        d.update(access=False, status="signed_out")
        _grava(d)
        TROCA.clear()
    if t:
        try:
            _chama("/logout", {}, token=t)
        except Exception:
            pass
    return {"status": "signed_out"}


def vigia(ao_mudar=None):
    """Confere de novo a cada 6 horas enquanto o app está aberto."""
    def laco():
        while True:
            time.sleep(6 * 3600)
            try:
                antes = TROCA.get("access")
                r = estado()
                if ao_mudar and antes and not r.get("access"):
                    ao_mudar(r)
            except Exception as e:
                print("licenca:", e, flush=True)
    threading.Thread(target=laco, daemon=True).start()
