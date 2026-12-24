# -*- coding: utf-8 -*-
"""Janela própria do Mac (WebKit) para apps com servidor local em Python.

Não compila nada: usa o AppKit/WebKit do próprio macOS pelo ctypes.
Uso:  abrir(url, titulo, icone_icns, ao_fechar, largura, altura)   (bloqueia até sair)
"""
import os
import threading
import time


def arrastados():
    """Caminhos dos arquivos do último arrasto (a área de arrasto do macOS guarda até o próximo)."""
    import ctypes
    from ctypes import c_void_p, c_char_p, c_ulong, CFUNCTYPE, cast
    objc = ctypes.cdll.LoadLibrary("/usr/lib/libobjc.A.dylib")
    ctypes.cdll.LoadLibrary("/System/Library/Frameworks/AppKit.framework/AppKit")
    objc.objc_getClass.restype = c_void_p
    objc.objc_getClass.argtypes = [c_char_p]
    objc.sel_registerName.restype = c_void_p
    objc.sel_registerName.argtypes = [c_char_p]

    def send(obj, s, *args, restype=c_void_p, argtypes=()):
        f = cast(objc.objc_msgSend, CFUNCTYPE(restype, c_void_p, c_void_p, *argtypes))
        return f(obj, objc.sel_registerName(s.encode()), *args)

    def cls(n):
        return objc.objc_getClass(n.encode())

    def NS(t):
        return send(cls("NSString"), "stringWithUTF8String:", t.encode("utf-8"), argtypes=(c_char_p,))

    pool = send(send(cls("NSAutoreleasePool"), "alloc"), "init")
    try:
        out = []
        pb = send(cls("NSPasteboard"), "pasteboardWithName:", NS("Apple CFPasteboard drag"), argtypes=(c_void_p,))
        its = send(pb, "pasteboardItems") if pb else None
        for i in range(send(its, "count", restype=c_ulong) if its else 0):
            s = send(send(its, "objectAtIndex:", i, argtypes=(c_ulong,)), "stringForType:", NS("public.file-url"),
                     argtypes=(c_void_p,))
            u = send(cls("NSURL"), "URLWithString:", s, argtypes=(c_void_p,)) if s else None
            u = send(u, "filePathURL") if u else None
            p = send(send(u, "path"), "UTF8String", restype=c_char_p) if u else None
            if p:
                out.append(p.decode("utf-8"))
        return out
    finally:
        send(pool, "drain", restype=None)


def abrir(url, titulo, icone=None, ao_fechar=None, largura=1180, altura=800, pode_fechar=lambda: True):
    import ctypes
    from ctypes import c_void_p, c_char_p, c_ulong, c_long, c_bool, c_double, Structure, CFUNCTYPE, cast

    class Rect(Structure):
        _fields_ = [("x", c_double), ("y", c_double), ("w", c_double), ("h", c_double)]

    class Size(Structure):
        _fields_ = [("w", c_double), ("h", c_double)]

    objc = ctypes.cdll.LoadLibrary("/usr/lib/libobjc.A.dylib")
    ctypes.cdll.LoadLibrary("/System/Library/Frameworks/AppKit.framework/AppKit")
    ctypes.cdll.LoadLibrary("/System/Library/Frameworks/WebKit.framework/WebKit")
    objc.objc_getClass.restype = c_void_p
    objc.objc_getClass.argtypes = [c_char_p]
    objc.sel_registerName.restype = c_void_p
    objc.sel_registerName.argtypes = [c_char_p]

    def send(obj, sel, *args, restype=c_void_p, argtypes=()):
        f = cast(objc.objc_msgSend, CFUNCTYPE(restype, c_void_p, c_void_p, *argtypes))
        return f(obj, objc.sel_registerName(sel.encode()), *args)

    def cls(n):
        return objc.objc_getClass(n.encode())

    def sel(n):
        return objc.sel_registerName(n.encode())

    P = (c_void_p,)

    def NS(t):
        return send(cls("NSString"), "stringWithUTF8String:", t.encode("utf-8"), argtypes=(c_char_p,))

    def new(c):
        return send(cls(c), "alloc")

    app = send(cls("NSApplication"), "sharedApplication")
    send(app, "setActivationPolicy:", 0, restype=c_bool, argtypes=(c_long,))
    if icone and os.path.exists(icone):
        img = send(new("NSImage"), "initWithContentsOfFile:", NS(icone), argtypes=P)
        if img:
            send(app, "setApplicationIconImage:", img, argtypes=P)

    def item(t, action, key):
        return send(new("NSMenuItem"), "initWithTitle:action:keyEquivalent:", NS(t),
                    sel(action) if action else None, NS(key), argtypes=(c_void_p, c_void_p, c_void_p))

    bar = send(new("NSMenu"), "initWithTitle:", NS(""), argtypes=P)
    for title, items in [
        (titulo, [("Ocultar " + titulo, "hide:", "h"), ("Sair da " + titulo, "terminate:", "q")]),
        ("Editar", [("Desfazer", "undo:", "z"), ("Recortar", "cut:", "x"), ("Copiar", "copy:", "c"),
                    ("Colar", "paste:", "v"), ("Selecionar tudo", "selectAll:", "a")]),
        ("Janela", [("Minimizar", "performMiniaturize:", "m"), ("Fechar", "performClose:", "w")])]:
        m = send(new("NSMenu"), "initWithTitle:", NS(title), argtypes=P)
        for t, action, k in items:
            send(m, "addItem:", item(t, action, k), argtypes=P)
        top = item(title, None, "")
        send(top, "setSubmenu:", m, argtypes=P)
        send(bar, "addItem:", top, argtypes=P)
    send(app, "setMainMenu:", bar, argtypes=P)
    send(app, "finishLaunching")

    try:  # ocupa bem a tela (sem passar dela): prévia grande na lateral
        vis = send(send(cls("NSScreen"), "mainScreen"), "visibleFrame", restype=Rect)
        if vis.w > 600 and vis.h > 400:
            largura, altura = min(largura, int(vis.w) - 24), min(altura, int(vis.h) - 40)
    except Exception as e:  # noqa
        print("tamanho da tela:", e, flush=True)
    r = Rect(0, 0, largura, altura)
    win = send(new("NSWindow"), "initWithContentRect:styleMask:backing:defer:", r, 15, 2, False,
               argtypes=(Rect, c_ulong, c_ulong, c_bool))
    if not win:
        raise RuntimeError("sem janela")
    send(win, "setReleasedWhenClosed:", False, argtypes=(c_bool,))
    send(win, "setTitle:", NS(titulo), argtypes=P)
    try:
        send(win, "setContentMinSize:", Size(820, 560), restype=None, argtypes=(Size,))
    except Exception as e:  # noqa
        print("tamanho mínimo:", e, flush=True)
    try:  # barra da janela na cor do fundo
        send(win, "setAppearance:", send(cls("NSAppearance"), "appearanceNamed:", NS("NSAppearanceNameDarkAqua"),
                                         argtypes=P), argtypes=P)
        send(win, "setTitlebarAppearsTransparent:", True, restype=None, argtypes=(c_bool,))
        send(win, "setTitleVisibility:", 1, restype=None, argtypes=(c_long,))
        send(win, "setBackgroundColor:", send(cls("NSColor"), "colorWithSRGBRed:green:blue:alpha:", 4 / 255, 6 / 255, 10 / 255, 1.0,
                                              argtypes=(c_double,) * 4), argtypes=P)
    except Exception as e:  # noqa
        print("aparência:", e, flush=True)
    cfg = send(new("WKWebViewConfiguration"), "init")
    try:  # deixa o vídeo tocar com som sem exigir um clique dentro do vídeo
        import ctypes as _ct
        send(cfg, "setMediaTypesRequiringUserActionForPlayback:", 0, restype=None, argtypes=(_ct.c_ulong,))
    except Exception as e:  # noqa
        print("autoplay:", e, flush=True)
    web = send(new("WKWebView"), "initWithFrame:configuration:", r, cfg, argtypes=(Rect, c_void_p))
    if not web:
        raise RuntimeError("sem WebKit")
    send(win, "setContentView:", web, argtypes=P)
    nsurl = send(cls("NSURL"), "URLWithString:", NS(url), argtypes=P)
    send(web, "loadRequest:", send(cls("NSURLRequest"), "requestWithURL:", nsurl, argtypes=P), argtypes=P)
    send(win, "center")
    send(win, "makeKeyAndOrderFront:", None, argtypes=P)
    send(app, "activateIgnoringOtherApps:", True, argtypes=(c_bool,))
    print("janela própria aberta:", url, flush=True)

    def vigia():
        time.sleep(2)
        while True:
            time.sleep(0.4)
            try:
                vis = bool(send(win, "isVisible", restype=c_bool))
                mini = bool(send(win, "isMiniaturized", restype=c_bool))
                if not vis and not mini:
                    print("janela fechada", flush=True)
                    while not pode_fechar():
                        time.sleep(1)
                    (ao_fechar or (lambda: os._exit(0)))()
                    os._exit(0)
                if mini and bool(send(app, "isActive", restype=c_bool)):
                    send(win, "performSelectorOnMainThread:withObject:waitUntilDone:", sel("deminiaturize:"),
                         None, False, argtypes=(c_void_p, c_void_p, c_bool))
            except Exception as e:  # noqa
                print("vigia:", e, flush=True)

    threading.Thread(target=vigia, daemon=True).start()
    send(app, "run")
