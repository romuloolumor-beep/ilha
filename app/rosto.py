# -*- coding: utf-8 -*-
"""Olha o rosto quadro a quadro com o Vision, que já vem no macOS (nada é baixado nem sai do Mac).
Roda num processo à parte: se algo falhar aqui, o corte continua só pelo som.
Uso: rosto.py <ffmpeg> <video> <quadros por segundo> <saida.json>
Saída: [[tempo, x, y, largura, altura, inclinação, giro] ou [tempo]] com o maior rosto de cada quadro; y cresce para cima."""
import ctypes
import json
import os
import subprocess
import sys
from ctypes import CFUNCTYPE, POINTER, Structure, byref, c_bool, c_char_p, c_double, c_long, c_ulong, c_void_p, cast


def quadros(ff, video, fps, lado=480):
    p = subprocess.Popen([ff, "-v", "error", "-nostdin", "-i", video, "-an", "-vf", "fps=%s:start_time=0,scale=%d:%d:force_original_aspect_ratio=decrease" % (fps, lado, lado),
                          "-c:v", "mjpeg", "-q:v", "4", "-f", "image2pipe", "-"], stdout=subprocess.PIPE)
    b = b""
    while True:
        x = p.stdout.read(1 << 16)
        b += x
        while True:
            i = b.find(b"\xff\xd9")
            if i < 0:
                break
            yield b[:i + 2]
            b = b[i + 2:]
        if not x:
            return


def main(ff, video, fps, saida):
    objc = ctypes.cdll.LoadLibrary("/usr/lib/libobjc.A.dylib")
    for f in ("Foundation", "Vision"):
        ctypes.cdll.LoadLibrary("/System/Library/Frameworks/%s.framework/%s" % (f, f))
    objc.objc_getClass.restype = objc.sel_registerName.restype = c_void_p
    objc.objc_getClass.argtypes = objc.sel_registerName.argtypes = [c_char_p]

    class Rect(Structure):
        _fields_ = [("x", c_double), ("y", c_double), ("w", c_double), ("h", c_double)]

    def send(o, sel, *a, res=c_void_p, arg=()):
        return cast(objc.objc_msgSend, CFUNCTYPE(res, c_void_p, c_void_p, *arg))(o, objc.sel_registerName(sel.encode()), *a)

    def cls(n):
        return objc.objc_getClass(n.encode())

    def num(o, sel):
        v = send(o, sel)
        return round(send(v, "doubleValue", res=c_double), 3) if v else None

    P, out = (c_void_p,), []
    for n, jpg in enumerate(quadros(ff, video, fps)):
        pool = send(send(cls("NSAutoreleasePool"), "alloc"), "init")
        t, q = round((n + .5) / float(fps), 3), None
        d = send(cls("NSData"), "dataWithBytes:length:", jpg, len(jpg), arg=(c_char_p, c_ulong))
        h = send(send(cls("VNImageRequestHandler"), "alloc"), "initWithData:options:", d, send(cls("NSDictionary"), "dictionary"), arg=P * 2)
        r = send(send(cls("VNDetectFaceRectanglesRequest"), "alloc"), "init")
        err = c_void_p()
        if send(h, "performRequests:error:", send(cls("NSArray"), "arrayWithObject:", r, arg=P), byref(err), res=c_bool, arg=(c_void_p, POINTER(c_void_p))):
            rs = send(r, "results")
            for i in range(send(rs, "count", res=c_ulong) if rs else 0):
                f = send(rs, "objectAtIndex:", i, arg=(c_ulong,))
                b = send(f, "boundingBox", res=Rect)
                if not q or b.w * b.h > q[3] * q[4]:
                    q = [t, round(b.x, 4), round(b.y, 4), round(b.w, 4), round(b.h, 4), num(f, "pitch"), num(f, "yaw")]
        send(r, "release", res=None)
        send(h, "release", res=None)
        send(pool, "drain", res=None)
        out.append(q or [t])
    with open(saida + ".tmp", "w") as f:
        json.dump(out, f)
    os.replace(saida + ".tmp", saida)


if __name__ == "__main__":
    main(*sys.argv[1:5])
