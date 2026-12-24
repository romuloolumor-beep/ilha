# -*- coding: utf-8 -*-
"""Recorta a pessoa do fundo com o Vision, que já vem no macOS 12 ou mais novo (nada é baixado nem sai do Mac).
Uso: pessoa.py <ffmpeg> <video> <saida.mkv> <largura> <altura>
Saída: vídeo em cinza, 30 quadros por segundo, branco onde é FUNDO e preto onde é a pessoa. Escreve o quadro atual na saída padrão."""
import ctypes
import os
import subprocess
import sys
import threading
from ctypes import CFUNCTYPE, POINTER, Structure, byref, c_bool, c_char_p, c_int32, c_size_t, c_uint32, c_uint64, c_ulong, c_void_p, cast  # noqa: F401

from rosto import quadros


def main(ff, video, saida, W, H):
    W, H = int(W), int(H)
    objc = ctypes.cdll.LoadLibrary("/usr/lib/libobjc.A.dylib")
    for f in ("Foundation", "Vision"):
        ctypes.cdll.LoadLibrary("/System/Library/Frameworks/%s.framework/%s" % (f, f))
    cv = ctypes.cdll.LoadLibrary("/System/Library/Frameworks/CoreVideo.framework/CoreVideo")
    for n, r in (("Width", c_size_t), ("Height", c_size_t), ("BytesPerRow", c_size_t), ("BaseAddress", c_void_p)):
        g = getattr(cv, "CVPixelBufferGet" + n)
        g.restype, g.argtypes = r, [c_void_p]
    for n in ("CVPixelBufferLockBaseAddress", "CVPixelBufferUnlockBaseAddress"):
        getattr(cv, n).restype, getattr(cv, n).argtypes = c_int32, [c_void_p, c_uint64]
    objc.objc_getClass.restype = objc.sel_registerName.restype = c_void_p
    objc.objc_getClass.argtypes = objc.sel_registerName.argtypes = [c_char_p]

    def send(o, sel, *a, res=c_void_p, arg=()):
        return cast(objc.objc_msgSend, CFUNCTYPE(res, c_void_p, c_void_p, *arg))(o, objc.sel_registerName(sel.encode()), *a)

    def cls(n):
        return objc.objc_getClass(n.encode())

    P = (c_void_p,)
    if not cls("VNGeneratePersonSegmentationRequest"):
        sys.exit("este macOS não recorta pessoas (precisa do 12 ou mais novo)")
    req = send(send(cls("VNGeneratePersonSegmentationRequest"), "alloc"), "init")
    send(req, "setQualityLevel:", 1, res=None, arg=(c_ulong,))                   # 1 = equilibrado
    send(req, "setOutputPixelFormat:", 0x4C303038, res=None, arg=(c_uint32,))    # um byte por ponto
    lista = send(send(cls("NSArray"), "arrayWithObject:", req, arg=P), "retain")
    enc, tam, ult, n = None, None, None, 0
    parte = saida + ".parte"
    for jpg in quadros(ff, video, 30, 960):
        pool = send(send(cls("NSAutoreleasePool"), "alloc"), "init")
        d = send(cls("NSData"), "dataWithBytes:length:", jpg, len(jpg), arg=(c_char_p, c_ulong))
        h = send(send(cls("VNImageRequestHandler"), "alloc"), "initWithData:options:", d, send(cls("NSDictionary"), "dictionary"), arg=P * 2)
        err, q = c_void_p(), None
        if send(h, "performRequests:error:", lista, byref(err), res=c_bool, arg=(c_void_p, POINTER(c_void_p))):
            rs = send(req, "results")
            if rs and send(rs, "count", res=c_ulong):
                b = send(send(rs, "objectAtIndex:", 0, arg=(c_ulong,)), "pixelBuffer")
                if b:
                    cv.CVPixelBufferLockBaseAddress(b, 1)
                    w, a, passo = cv.CVPixelBufferGetWidth(b), cv.CVPixelBufferGetHeight(b), cv.CVPixelBufferGetBytesPerRow(b)
                    x = ctypes.string_at(cv.CVPixelBufferGetBaseAddress(b), passo * a)
                    cv.CVPixelBufferUnlockBaseAddress(b, 1)
                    q = x if passo == w else b"".join(x[i * passo:i * passo + w] for i in range(a))
                    if tam is None:
                        tam = (w, a)
                    q = q if tam == (w, a) else None
        elif n == 0:
            e = send(err, "localizedDescription") if err else None
            print("erro:", cast(send(e, "UTF8String"), c_char_p).value if e else "?", file=sys.stderr)
        send(h, "release", res=None)
        send(pool, "drain", res=None)
        ult = q or ult
        if ult is None:
            if n > 10:
                sys.exit("o Vision não devolveu a máscara")
            n += 1
            continue
        if enc is None:
            enc = subprocess.Popen([ff, "-v", "error", "-nostdin", "-y", "-f", "rawvideo", "-pix_fmt", "gray", "-s", "%dx%d" % tam, "-r", "30", "-i", "-",
                                    "-vf", "scale=%d:%d,format=gray,lut=y=255-val" % (W, H), "-c:v", "ffv1", "-g", "1", "-f", "matroska", parte],
                                   stdin=subprocess.PIPE)
            for _ in range(n):
                enc.stdin.write(ult)
        enc.stdin.write(ult)
        n += 1
        if n % 15 == 0:
            print(n, flush=True)
    if enc is None:
        sys.exit("vídeo sem quadros")
    enc.stdin.close()
    if enc.wait():
        sys.exit("não consegui gravar a máscara")
    os.replace(parte, saida)


if __name__ == "__main__":
    pai = os.getppid()

    def vigia():
        import time
        while os.getppid() == pai:
            time.sleep(1)
        os._exit(1)
    threading.Thread(target=vigia, daemon=True).start()
    main(*sys.argv[1:6])
