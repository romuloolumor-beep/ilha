# -*- coding: utf-8 -*-
"""Motor de legendas do Legendas.

- agrupa palavras (com tempo) em linhas de legenda
- gera ASS (animado) e SRT
- leitura/escrita do texto com *destaque* entre asteriscos

Só biblioteca padrão. O ASS é desenhado pelo ffmpeg (libass), então a prévia e a
exportação saem idênticas.
"""
import math
import re

SENT_END = re.compile(r"[.!?…]+[\"')\]]*$")
SOFT_END = re.compile(r"[,;:–—]+[\"')\]]*$")
NUM_RE = re.compile(r"\d")


# ---------------------------------------------------------------- templates
# Estilos no padrão das legendas "virais" (MOGRTs de referência do usuário):
# frase em fonte pesada com letras juntas + palavra de destaque numa segunda linha,
# em itálico condensado e na cor escolhida, encaixada embaixo (ou em cima), sombra suave
# e entrada lenta com desfoque.
#
# Cada linha: font (família no ASS), b/i (negrito/itálico), size (fração de min(L, A)),
# fsp (espaçamento entre letras, em fração do tamanho), fx (largura %), col ("base" | "accent").
# layout:
#   eco         frase (A) + destaque (B) embaixo, sobrepostos
#   eco_acima   destaque (B) em cima da frase
#   niveis      frase pequena (A) em cima + destaque grande (B)
#   gigante     destaque enorme (B) com degradê + frase pequena (A) embaixo, à direita
#   gigante_acima  destaque enorme (B) + frase pequena (A) em cima
#   linha       tudo numa linha; destaque só muda de cor

OS_BLACK = {"font": "Open Sauce One Black", "b": 0, "i": 0, "fsp": -0.06, "fx": 100}
OS_SEMI = {"font": "Open Sauce One SemiBold", "b": 0, "i": 0, "fsp": -0.03, "fx": 100}
OS_LIGHT = {"font": "Open Sauce One Light", "b": 0, "i": 0, "fsp": -0.02, "fx": 100}
POP_BOLD = {"font": "Poppins", "b": 1, "i": 0, "fsp": -0.035, "fx": 100}
SF_BOLD = {"font": "Inter", "b": 1, "i": 0, "fsp": -0.022, "fx": 100}  # no Mac vira SF Pro quando instalada (ver pick_sf)
POP_MED = {"font": "Poppins Medium", "b": 0, "i": 0, "fsp": -0.02, "fx": 100}
POP_LIGHT = {"font": "Poppins Light", "b": 0, "i": 0, "fsp": -0.01, "fx": 100}
SERIF_I = {"font": "Instrument Serif", "b": 0, "i": 1, "fsp": -0.005, "fx": 84}
GARA_I = {"font": "EB Garamond", "b": 0, "i": 1, "fsp": -0.01, "fx": 96}
# pack CapCut (fontes livres no lugar de Eastman Roman, SignPainter, Helvetica Condensed, SF Black Italic, Marker Felt)
MON_BLACK = {"font": "Montserrat Black", "b": 0, "i": 0, "fsp": -0.03, "fx": 100}
MON_BLACK_I = {"font": "Montserrat Black", "b": 0, "i": 1, "fsp": -0.03, "fx": 100}
MON_XB = {"font": "Montserrat ExtraBold", "b": 0, "i": 0, "fsp": -0.05, "fx": 100}
SCRIPT = {"font": "Yellowtail", "b": 0, "i": 0, "fsp": -0.02, "fx": 100}
COND = {"font": "Oswald", "b": 1, "i": 0, "fsp": -0.01, "fx": 100}
POP_THIN = {"font": "Poppins Thin", "b": 0, "i": 0, "fsp": 0, "fx": 100}
MARKER = {"font": "Permanent Marker", "b": 0, "i": 0, "fsp": 0, "fx": 100}


def _ln(base, size, col, **kw):
    d = dict(base)
    d.update(size=size, col=col, **kw)
    return d


TEMPLATES = [
    {"id": "eco", "nome": "Destaque embaixo", "desc": "Frase forte e a palavra em itálico colorido logo abaixo",
     "layout": "eco", "A": _ln(OS_BLACK, 0.105, "base"), "B": _ln(SERIF_I, 0.115, "accent"),
     "anim": "sobe", "animB": "sobe2", "delayB": 0.14, "out": "fade", "accent": "#FF5A1F", "max_words": 4, "pos_v": 55, "pos_h": 78},
    {"id": "eco_acima", "nome": "Destaque em cima", "desc": "A palavra em itálico entra por cima da frase",
     "layout": "eco_acima", "A": _ln(OS_BLACK, 0.105, "base"), "B": _ln(SERIF_I, 0.105, "accent"),
     "anim": "sobe", "animB": "desce", "delayB": 0.12, "out": "blur", "accent": "#FF5A1F", "max_words": 4, "pos_v": 55, "pos_h": 78},
    {"id": "viral", "nome": "Frase colorida", "desc": "Frase toda na cor, destaque fino em branco embaixo",
     "layout": "eco", "A": _ln(OS_BLACK, 0.105, "accent"), "B": _ln(OS_LIGHT, 0.058, "base", fsp=-0.03),
     "anim": "foco", "animB": "desliza", "delayB": 0.14, "out": "espalha", "accent": "#FFE600", "max_words": 4, "pos_v": 55, "pos_h": 78, "overlap": 0.1},
    {"id": "niveis_serif", "nome": "Três níveis serif", "desc": "Frase pequena em cima e o destaque grande em itálico",
     "layout": "niveis", "A": _ln(POP_MED, 0.052, "base"), "B": _ln(GARA_I, 0.135, "accent"),
     "anim": "desliza", "animB": "sobe2", "delayB": 0.16, "out": "fade", "accent": "#C9D34A", "max_words": 5, "pos_v": 55, "pos_h": 78},
    {"id": "niveis_bold", "nome": "Três níveis bold", "desc": "Frase pequena com a palavra colorida e o destaque enorme",
     "layout": "niveis", "A": _ln(OS_SEMI, 0.052, "base", hl_color=True), "B": _ln(OS_BLACK, 0.13, "accent"),
     "anim": "desce", "animB": "cresce", "delayB": 0.12, "out": "fecha", "accent": "#18D47B", "max_words": 5, "pos_v": 55, "pos_h": 78},
    {"id": "gigante", "nome": "Palavra gigante", "desc": "Destaque enorme em degradê e a frase em itálico por baixo",
     "layout": "gigante", "A": _ln(SERIF_I, 0.075, "base"), "B": _ln(OS_BLACK, 0.21, "accent"),
     "anim": "direita", "animB": "brilho", "delayB": 0.08, "out": "blur", "accent": "#FF2E63", "gradient": True, "max_words": 5, "pos_v": 55, "pos_h": 72},
    {"id": "gigante_serif", "nome": "Gigante elegante", "desc": "Destaque enorme em itálico, frase fina em cima",
     "layout": "gigante_acima", "A": _ln(POP_LIGHT, 0.05, "base"), "B": _ln(SERIF_I, 0.24, "accent"),
     "anim": "sobe", "animB": "estica", "delayB": 0.10, "out": "encolhe", "accent": "#A13CFF", "gradient": True, "max_words": 5, "pos_v": 55, "pos_h": 72},
    {"id": "blur", "nome": "Desfoque", "desc": "Uma linha que aparece saindo do desfoque",
     "layout": "linha", "A": _ln(POP_BOLD, 0.1, "base"), "B": _ln(POP_BOLD, 0.1, "accent"),
     "anim": "blur", "out": "blur", "accent": "#FFE600", "max_words": 4, "pos_v": 55, "pos_h": 78},
    {"id": "brilho", "nome": "Brilho", "desc": "Sobe com um brilho difuso até ficar nítida",
     "layout": "linha", "A": _ln(POP_BOLD, 0.1, "base"), "B": _ln(POP_BOLD, 0.1, "accent"),
     "anim": "brilho", "out": "espalha", "accent": "#FFE600", "max_words": 4, "pos_v": 55, "pos_h": 78},
    {"id": "abre", "nome": "Abre", "desc": "A linha abre de um traço fino",
     "layout": "linha", "A": _ln(POP_BOLD, 0.1, "base"), "B": _ln(POP_BOLD, 0.1, "accent"),
     "anim": "abre", "out": "fecha", "accent": "#2F8CFF", "max_words": 4, "pos_v": 55, "pos_h": 78},
    {"id": "cresce", "nome": "Cresce", "desc": "Nasce de um ponto no centro",
     "layout": "linha", "A": _ln(POP_BOLD, 0.1, "base"), "B": _ln(POP_BOLD, 0.1, "accent"),
     "anim": "cresce", "out": "encolhe", "accent": "#18D47B", "max_words": 4, "pos_v": 55, "pos_h": 78},
    {"id": "desliza", "nome": "Desliza", "desc": "Entra deslizando com rastro de movimento",
     "layout": "linha", "A": _ln(POP_BOLD, 0.1, "base"), "B": _ln(POP_BOLD, 0.1, "accent"),
     "anim": "desliza", "out": "fade", "accent": "#FF2E4D", "max_words": 4, "pos_v": 55, "pos_h": 78},
]
TEMPLATES.append(
    {"id": "fala", "nome": "Uma palavra", "desc": "Uma palavra de cada vez, no ritmo da fala",
     "layout": "palavra", "A": _ln(SF_BOLD, 0.095, "base", shd=(0.022, 0.035, "70")), "B": _ln(SF_BOLD, 0.095, "base", shd=(0.022, 0.035, "70")),
     "anim": "none", "out": "none", "no_punct": True, "accent": "#FFE600", "max_words": 4, "pos_v": 55, "pos_h": 80})
_SH = (0.02, 0.05, "90")   # sombra bem discreta
HELV = {"font": "Inter", "b": 1, "i": 0, "fsp": -0.055, "fx": 100}  # no Mac vira Helvetica Neue Bold (use_mac_fonts)
TEMPLATES += [
    {"id": "revela", "nome": "Cinza e branco", "desc": "Cada palavra entra em cinza e acende em branco; destaque em serifa creme piscando",
     "layout": "fala", "A": _ln(HELV, 0.12, "base", shd=_SH), "B": _ln(SERIF_I, 0.21, "accent", shd=_SH),
     "anim": "none", "out": "none", "accent": "#F6E7C3", "hl_line": True, "mac_font": ["Helvetica Neue"],
     "max_words": 3, "pos_v": 55, "pos_h": 80},
    {"id": "seco", "nome": "Corte seco", "desc": "Frase curta em bold apertado, entra e sai no corte",
     "layout": "linha", "A": _ln(HELV, 0.112, "base", shd=_SH), "B": _ln(HELV, 0.112, "base", shd=_SH),
     "anim": "none", "out": "none", "accent": "#D8E62E", "no_hl": True, "mac_font": ["Helvetica Neue"],
     "max_words": 3, "pos_v": 55, "pos_h": 80},
    {"id": "rola", "nome": "Rola de baixo", "desc": "Frase na cor, sobe de baixo acendendo",
     "layout": "linha", "A": _ln(HELV, 0.112, "accent", shd=_SH), "B": _ln(HELV, 0.112, "accent", shd=_SH),
     "anim": "rola", "out": "none", "accent": "#D8E62E", "no_hl": True, "mac_font": ["Helvetica Neue"],
     "max_words": 3, "pos_v": 55, "pos_h": 80},
    {"id": "rolacima", "nome": "Rola de cima", "desc": "Frase branca, desce de cima saindo do cinza",
     "layout": "linha", "A": _ln(HELV, 0.112, "base", shd=_SH), "B": _ln(HELV, 0.112, "base", shd=_SH),
     "anim": "rolacima", "out": "none", "accent": "#D8E62E", "no_hl": True, "mac_font": ["Helvetica Neue"],
     "max_words": 3, "pos_v": 55, "pos_h": 80},
]
for _t in TEMPLATES:
    if _t["id"] == "fala":
        _t["mac_font"] = ["SF Pro Display", "SF Pro", "SF Pro Text"]


def use_mac_fonts(names):
    """Com as fontes do sistema à mão (SF Pro, Helvetica Neue), os estilos que pedem trocam a Inter por elas."""
    for t in TEMPLATES:
        name = next((n for n in t.get("mac_font", ()) if n in names), None)
        if not name:
            continue
        FONT_FILES[(name, 1, 0)] = "Inter-Bold.otf"  # larguras parecidas: serve para medir
        for k in ("A", "B"):
            if t[k]["font"] == "Inter":
                t[k]["font"] = name


def use_sf(name):
    """No Mac, com a fonte da Apple (SF Pro) instalada, o estilo "Uma palavra" usa ela no lugar da Inter."""
    if not name:
        return
    FONT_FILES[(name, 1, 0)] = "Inter-Bold.otf"  # larguras quase iguais: serve para medir
    for t in TEMPLATES:
        if t["id"] == "fala":
            t["A"]["font"] = t["B"]["font"] = name


for _t in TEMPLATES:
    _t.setdefault("pack", "virais")

TEMPLATES += [
    {"id": "cc_bold_brilho", "pack": "capcut", "nome": "Bold brilho", "desc": "Palavra em caixa alta creme com brilho, frase pequena embaixo",
     "layout": "titulo", "A": _ln(MON_BLACK, 0.05, "base"), "B": _ln(MON_BLACK, 0.15, "accent", glow="accent"),
     "anim": "sobe", "accent": "#FFF1CD", "upper": True, "solo": "B", "max_words": 4, "pos_v": 55, "pos_h": 72},
    {"id": "cc_bold_amarelo", "pack": "capcut", "nome": "Bold amarelo", "desc": "Frase branca em caixa alta e o destaque grande em amarelo",
     "layout": "niveis", "A": _ln(MON_BLACK, 0.07, "base"), "B": _ln(MON_BLACK, 0.12, "accent"),
     "anim": "pop", "accent": "#FFE300", "upper": True, "max_words": 3, "pos_v": 55, "pos_h": 72},
    {"id": "cc_palavra", "pack": "capcut", "nome": "Palavra por palavra", "desc": "Uma palavra de cada vez, grande, caixa alta",
     "layout": "palavra", "A": _ln(MON_BLACK, 0.17, "base"), "B": _ln(MON_BLACK, 0.17, "accent"),
     "anim": "pop", "accent": "#FFE300", "upper": True, "max_words": 4, "pos_v": 55, "pos_h": 72},
    {"id": "cc_duas_cores", "pack": "capcut", "nome": "Duas cores", "desc": "Frase branca e o destaque em bold colorido logo abaixo",
     "layout": "eco", "A": _ln(OS_SEMI, 0.075, "base", fsp=-0.05), "B": _ln(OS_BLACK, 0.105, "accent", fsp=-0.08),
     "anim": "blur", "accent": "#00FF79", "overlap": 0.28, "max_words": 4, "pos_v": 55, "pos_h": 78},
    {"id": "cc_script", "pack": "capcut", "nome": "Script", "desc": "Frase pequena e o destaque em letra de pincel colorida",
     "layout": "niveis", "A": _ln(OS_LIGHT, 0.046, "base"), "B": _ln(SCRIPT, 0.17, "accent", rot=-5),
     "anim": "sobe", "accent": "#00A7FF", "max_words": 5, "pos_v": 55, "pos_h": 72},
    {"id": "cc_bold_script", "pack": "capcut", "nome": "Bold + script", "desc": "Frase forte em branco com a palavra em pincel por cima",
     "layout": "eco", "A": _ln(MON_XB, 0.11, "base"), "B": _ln(SCRIPT, 0.12, "accent", rot=-4),
     "anim": "cresce", "accent": "#F4C70F", "overlap": 0.62, "max_words": 3, "pos_v": 55, "pos_h": 72},
    {"id": "cc_fino_cond", "pack": "capcut", "nome": "Fino + condensado", "desc": "Frase fina e o destaque condensado em caixa alta",
     "layout": "niveis", "A": _ln(POP_LIGHT, 0.046, "base"), "B": _ln(COND, 0.16, "accent", upper=True),
     "anim": "blur", "accent": "#00D3FF", "max_words": 5, "pos_v": 55, "pos_h": 72},
    {"id": "cc_italico", "pack": "capcut", "nome": "Itálico forte", "desc": "Destaque em itálico pesado e frase fina por cima",
     "layout": "niveis", "A": _ln(POP_THIN, 0.048, "base"), "B": _ln(MON_BLACK_I, 0.12, "accent", upper=True),
     "anim": "desliza", "accent": "#00D3FF", "max_words": 5, "pos_v": 55, "pos_h": 72},
    {"id": "cc_neon", "pack": "capcut", "nome": "Neon", "desc": "Destaque condensado aceso com brilho da própria cor",
     "layout": "niveis", "A": _ln(OS_SEMI, 0.045, "base", fsp=-0.04), "B": _ln(COND, 0.16, "accent", glow="accent"),
     "anim": "brilho", "accent": "#1FFF00", "max_words": 5, "pos_v": 55, "pos_h": 72},
    {"id": "cc_classico", "pack": "capcut", "nome": "Clássico", "desc": "Garamond itálico em creme e frase fininha em cima",
     "layout": "niveis", "A": _ln(POP_THIN, 0.042, "base"), "B": _ln(GARA_I, 0.15, "accent", fsp=-0.04),
     "anim": "sobe", "accent": "#FFF1CD", "max_words": 5, "pos_v": 55, "pos_h": 72},
    {"id": "cc_classico_duplo", "pack": "capcut", "nome": "Clássico duplo", "desc": "Duas linhas em itálico encaixadas",
     "layout": "eco_acima", "A": _ln(GARA_I, 0.13, "base", fsp=-0.04), "B": _ln(GARA_I, 0.1, "accent", fsp=-0.04),
     "anim": "sobe", "accent": "#FFFFFF", "overlap": 0.5, "max_words": 3, "pos_v": 55, "pos_h": 72},
    {"id": "cc_minimal", "pack": "capcut", "nome": "Minimal", "desc": "Linha fininha com a palavra de destaque em cor",
     "layout": "linha", "A": _ln(POP_THIN, 0.06, "base"), "B": _ln(OS_SEMI, 0.06, "accent", fsp=-0.04),
     "anim": "letras", "accent": "#FF0000", "max_words": 5, "pos_v": 55, "pos_h": 78},
    {"id": "cc_manuscrito", "pack": "capcut", "nome": "Manuscrito", "desc": "Letra de marcador inclinada, palavra grande e frase pequena",
     "layout": "titulo", "A": _ln(MARKER, 0.05, "base", rot=-6), "B": _ln(MARKER, 0.13, "accent", rot=-6),
     "anim": "pop", "accent": "#FFF1CD", "solo": "B", "max_words": 4, "pos_v": 55, "pos_h": 72},
]
TPL = {t["id"]: t for t in TEMPLATES}
DEFAULT_TPL = "eco"

# cores prontas para o destaque (o "tom" é ajustado na tela)
PALETTE = [
    {"nome": "Amarelo", "hex": "#FFE600"}, {"nome": "Laranja", "hex": "#FF5A1F"},
    {"nome": "Vermelho", "hex": "#FF2E4D"}, {"nome": "Rosa", "hex": "#FF2BB8"},
    {"nome": "Roxo", "hex": "#A13CFF"}, {"nome": "Azul", "hex": "#2F8CFF"},
    {"nome": "Verde", "hex": "#18D47B"}, {"nome": "Dourado", "hex": "#E8C26A"},
    {"nome": "Branco", "hex": "#FFFFFF"},
]

DEFAULT_OPTS = {
    "tpl": DEFAULT_TPL,
    "color": "#FFFFFF",  # cor do texto
    "accent": None,      # cor do destaque (None = a do estilo)
    "sizePct": 100,
    "posPct": None,      # None = padrão do estilo
    "posX": 50,          # posição horizontal, em % da largura
    "maxWords": None,
    "upper": None,
    "autoNum": True,     # números e valores viram destaque
    "autoHl": True,      # sem destaque marcado: a última palavra forte da linha vira destaque
    "shift": 0.0,        # segundos (deslocamento geral da legenda)
    "anim": "auto",      # auto | sobe | blur | brilho | abre | cresce | desliza | pop | none
    "out": "auto",       # auto (do estilo) | fade | blur | fecha | encolhe | espalha | none
    "outMs": None,
    "font": None,        # troca a fonte da frase
    "hlFont": None,      # troca a fonte do destaque
    "hlScale": 100,      # tamanho do destaque, em %
    "shadow": True,      # sombra suave
}

PRESETS = [
    {"name": "Reels de imóveis", "opts": {
        "tpl": "eco", "color": "#FFFFFF", "accent": "#E8C26A", "font": None, "hlFont": "Bodoni Moda",
        "hlScale": 100, "anim": "sobe", "out": "fade", "posPct": 54, "maxWords": 4, "upper": False,
        "sizePct": 100, "autoNum": True, "autoHl": True, "shadow": True}},
]

STOP = set("""a o as os e é de da do das dos em no na nos nas um uma uns umas que se por para pra pro com sem
mas ou como mais menos muito muita isso esse essa este esta isto aquele aquela ele ela eles elas eu tu você
vocês nós me te lhe meu minha seu sua seus suas nosso nossa ao aos à às já não sim lá aqui ali até sobre pelo
pela pelos pelas quando onde então porque também tá né tipo vai vou ser ter foi era está estão the and of to
in is it you that this for on with""".split())

# arquivos das fontes incluídas (para medir a largura das frases)
FONT_FILES = {
    ("Open Sauce One Black", 0, 0): "OpenSauceOne-Black.ttf",
    ("Open Sauce One SemiBold", 0, 0): "OpenSauceOne-SemiBold.ttf",
    ("Open Sauce One Light", 0, 0): "OpenSauceOne-Light.ttf",
    ("Open Sauce One Light Italic", 0, 0): "OpenSauceOne-LightItalic.ttf",
    ("Poppins", 1, 0): "Poppins_700Bold.ttf",
    ("Inter", 1, 0): "Inter-Bold.otf",
    ("Poppins Medium", 0, 0): "Poppins_500Medium.ttf",
    ("Poppins Light", 0, 0): "Poppins_300Light.ttf",
    ("Poppins ExtraBold", 0, 0): "Poppins_800ExtraBold.ttf",
    ("Instrument Serif", 0, 1): "InstrumentSerif_400Regular_Italic.ttf",
    ("EB Garamond", 0, 1): "EBGaramond_400Regular_Italic.ttf",
    ("Montserrat", 1, 0): "Montserrat_700Bold.ttf",
    ("Montserrat", 0, 0): "Montserrat_400Regular.ttf",
    ("Bodoni Moda", 0, 1): "BodoniModa_400Regular_Italic.ttf",
    ("Bodoni Moda", 0, 0): "BodoniModa_400Regular.ttf",
    ("Bodoni Moda", 1, 1): "BodoniModa_700Bold_Italic.ttf",
    ("Bodoni Moda", 1, 0): "BodoniModa_700Bold.ttf",
    ("Playfair Display", 0, 1): "PlayfairDisplay_400Regular_Italic.ttf",
    ("Playfair Display", 1, 1): "PlayfairDisplay_700Bold_Italic.ttf",
    ("Playfair Display", 0, 0): "PlayfairDisplay_400Regular.ttf",
    ("Playfair Display", 1, 0): "PlayfairDisplay_700Bold.ttf",
    ("Montserrat Black", 0, 0): "Montserrat_900Black.ttf",
    ("Montserrat Black", 0, 1): "Montserrat_900Black_Italic.ttf",
    ("Montserrat ExtraBold", 0, 0): "Montserrat_800ExtraBold.ttf",
    ("Yellowtail", 0, 0): "Yellowtail_400Regular.ttf",
    ("Oswald", 1, 0): "Oswald_700Bold.ttf",
    ("Poppins Thin", 0, 0): "Poppins_100Thin.ttf",
    ("Permanent Marker", 0, 0): "PermanentMarker_400Regular.ttf",
}
_METRICS = {"v": None}


def _metrics():
    if _METRICS["v"] is None:
        import json
        import os
        p = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fonts", "metrics.json")
        try:
            with open(p, encoding="utf-8") as f:
                _METRICS["v"] = json.load(f)
        except (OSError, ValueError):
            _METRICS["v"] = {}
    return _METRICS["v"]


def text_width(text, line, size):
    """Largura aproximada (px) de `text` desenhado pelo libass com a linha de estilo `line`."""
    key = (line["font"], int(line["b"]), int(line["i"]))
    m = _metrics().get(FONT_FILES.get(key, ""))
    fx = line.get("fx", 100) / 100.0
    sp = line.get("fsp", 0) * size
    if not m:
        return len(text) * size * 0.56 * fx + sp * max(0, len(text) - 1)
    em = size * m["em"]
    adv = m["adv"]
    w = sum(adv.get(c, adv.get("n", 0.55)) for c in text) * em
    return w * fx + sp * max(0, len(text) - 1) * fx



def resolve_opts(opts):
    o = dict(DEFAULT_OPTS)
    o.update({k: v for k, v in (opts or {}).items() if k in DEFAULT_OPTS})
    if o["tpl"] not in TPL:
        o["tpl"] = DEFAULT_TPL
    return o


def is_vertical(W, H):
    return H > W


# ---------------------------------------------------------------- utilidades
def hex_to_ass(h, alpha=0):
    h = (h or "#FFFFFF").lstrip("#")
    if len(h) == 3:
        h = "".join(c * 2 for c in h)
    try:
        r, g, b = int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)
    except ValueError:
        r, g, b = 255, 255, 255
    return "&H%02X%02X%02X%02X" % (alpha, b, g, r)


def hex_tag(h):
    return hex_to_ass(h)[0:2] + hex_to_ass(h)[4:]  # "&HBBGGRR" sem alfa


def ass_time(t):
    t = max(0.0, t)
    cs = int(round(t * 100))
    h, cs = divmod(cs, 360000)
    m, cs = divmod(cs, 6000)
    s, cs = divmod(cs, 100)
    return "%d:%02d:%02d.%02d" % (h, m, s, cs)


def srt_time(t):
    t = max(0.0, t)
    ms = int(round(t * 1000))
    h, ms = divmod(ms, 3600000)
    m, ms = divmod(ms, 60000)
    s, ms = divmod(ms, 1000)
    return "%02d:%02d:%02d,%03d" % (h, m, s, ms)


def font_name(x):
    return re.sub(r"[{},\\\n]", "", str(x or "")).strip()[:60]


def esc(text):
    return text.replace("\\", "").replace("{", "(").replace("}", ")").replace("\n", " ")


# ---------------------------------------------------------------- palavras
TIME_KEYS = ("brk", "join", "x", "o")  # quebra forçada antes · nunca quebra antes · fim exato · tempo original [s, e]


def clean_words(words):
    """Garante ordem, duração mínima e sem sobreposição entre palavras."""
    out = []
    for w in words:
        t = str(w.get("w", "")).strip()
        if not t:
            continue
        d = {"w": t, "s": float(w["s"]), "e": float(w["e"]), "hl": bool(w.get("hl"))}
        if isinstance(w.get("ov"), dict) and w["ov"]:
            d["ov"] = w["ov"]
        for k in TIME_KEYS:  # tempo ajustado à mão na linha do tempo
            if w.get(k):
                d[k] = w[k]
        out.append(d)
    out.sort(key=lambda x: x["s"])
    for i, w in enumerate(out):
        nxt = out[i + 1]["s"] if i + 1 < len(out) else None
        if w["e"] < w["s"] + 0.12:
            w["e"] = w["s"] + 0.12
        if nxt is not None and w["e"] > nxt:
            w["e"] = max(w["s"] + 0.04, nxt)
    return out


def parse_markup(text):
    """'Tem *três suítes* e vaga' -> [(palavra, destaque)]"""
    res, hl = [], False
    for part in re.split(r"(\*)", text):
        if part == "*":
            hl = not hl
            continue
        for tok in part.split():
            res.append((tok, hl))
    return res


def to_markup(words):
    parts, run = [], []
    for w in words:
        if w.get("hl"):
            run.append(w["w"])
        else:
            if run:
                parts.append("*" + " ".join(run) + "*")
                run = []
            parts.append(w["w"])
    if run:
        parts.append("*" + " ".join(run) + "*")
    return " ".join(parts)


def edit_range(words, a, b, text):
    """Troca words[a:b] pelo texto novo, mantendo os tempos (ou distribuindo por tamanho)."""
    old = words[a:b]
    toks = parse_markup(text)
    if not old:
        return words
    if not toks:
        return words[:a] + words[b:]
    s0, e0 = old[0]["s"], old[-1]["e"]
    if len(toks) == len(old):
        new = [{"w": t, "s": o["s"], "e": o["e"], "hl": h} for (t, h), o in zip(toks, old)]
        for n_, o in zip(new, old):
            if o.get("ov"):
                n_["ov"] = o["ov"]
            for k in TIME_KEYS:
                if o.get(k):
                    n_[k] = o[k]
    else:
        weights = [len(t) + 1 for t, _ in toks]
        total = float(sum(weights))
        new, cur = [], s0
        for (t, h), wt in zip(toks, weights):
            d = (e0 - s0) * wt / total
            new.append({"w": t, "s": cur, "e": cur + d, "hl": h})
            cur += d
        ov = next((o["ov"] for o in old if o.get("ov")), None)
        if ov:
            new[0]["ov"] = ov
        if all(o.get("o") for o in old):  # guarda também o tempo original, para o "Tempo original" funcionar
            o0, o1, cur = old[0]["o"][0], old[-1]["o"][1], old[0]["o"][0]
            for n_, wt in zip(new, weights):
                d = (o1 - o0) * wt / total
                n_["o"] = [cur, cur + d]
                cur += d
        if old[0].get("brk"):
            new[0]["brk"] = 1
        if any(o.get("join") for o in old):
            for n_ in new[1:]:
                n_["join"] = 1
        if old[-1].get("x"):
            new[-1]["x"] = 1
    return words[:a] + new + words[b:]


# ---------------------------------------------------------------- agrupamento
def chunk_words(words, max_words=4, max_dur=4.2, gap=0.55):
    """Devolve [{a,b,start,end}] com índices em `words` (b exclusivo)."""
    chunks = []
    a = None
    for i, w in enumerate(words):
        if a is None:
            a = i
            continue
        prev = words[i - 1]
        n = i - a
        brk = False
        if w.get("brk"):
            brk = True
        elif w.get("join"):
            brk = False
        elif n >= max_words:
            brk = True
        elif w["s"] - prev["e"] > gap:
            brk = True
        elif SENT_END.search(prev["w"]) and n >= 1:
            brk = True
        elif SOFT_END.search(prev["w"]) and n >= max(2, max_words - 1):
            brk = True
        elif w["e"] - words[a]["s"] > max_dur:
            brk = True
        if brk:
            chunks.append({"a": a, "b": i, "start": words[a]["s"], "end": prev["e"], "x": bool(prev.get("x"))})
            a = i
    if a is not None:
        chunks.append({"a": a, "b": len(words), "start": words[a]["s"], "end": words[-1]["e"], "x": bool(words[-1].get("x"))})
    return chunks


def vis_end(ch, nxt_start):
    """Instante em que a legenda some. Com o tempo ajustado à mão ("x") é exatamente o fim marcado;
    senão fica mais 0,4 s na tela (sem passar por cima da próxima)."""
    if ch.get("x"):
        return max(ch["end"], ch["start"] + 0.1)
    end = ch["end"] + 0.4
    if nxt_start is not None:
        end = min(end, nxt_start) if nxt_start >= ch["end"] else ch["end"]
    return max(end, ch["start"] + 0.5)


def is_hl(w, auto_num):
    if w.get("hl"):
        return True
    if auto_num and (NUM_RE.search(w["w"]) or w["w"].startswith("R$")):
        return True
    return False


# ---------------------------------------------------------------- cores
def _rgb(h):
    h = (h or "#FFFFFF").lstrip("#")
    if len(h) == 3:
        h = "".join(c * 2 for c in h)
    try:
        return int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)
    except ValueError:
        return 255, 255, 255


def _hex(r, g, b):
    return "#%02X%02X%02X" % tuple(max(0, min(255, int(round(v)))) for v in (r, g, b))


def shade(h, k):
    """k > 0 clareia (mistura com branco), k < 0 escurece (mistura com preto)."""
    r, g, b = _rgb(h)
    if k >= 0:
        return _hex(r + (255 - r) * k, g + (255 - g) * k, b + (255 - b) * k)
    return _hex(r * (1 + k), g * (1 + k), b * (1 + k))


def mix(h1, h2, t):
    a, b = _rgb(h1), _rgb(h2)
    return _hex(*(a[i] + (b[i] - a[i]) * t for i in range(3)))


# ---------------------------------------------------------------- ASS
def _style_line(name, font, size, bold, italic, primary, secondary, outline_col, back_col,
                border_style, outline, shadow, spacing, align, margin_lr):
    return "Style: %s,%s,%d,%s,%s,%s,%s,%d,%d,0,0,100,100,%.2f,0,%d,%.2f,%.2f,%d,%d,%d,10,1" % (
        name, font, round(size), primary, secondary, outline_col, back_col,
        -1 if bold else 0, -1 if italic else 0, spacing, border_style, outline, shadow, align,
        margin_lr, margin_lr)


def _clean_tok(w):
    return re.sub(r"[^\wÀ-ÿ$%]", "", w, flags=re.U).lower()


def mark_auto_hl(ws, chunks, auto_num, auto_hl):
    """Flags de destaque por palavra: marcado à mão, números, ou (sem nada na linha) a última palavra forte."""
    flags = [is_hl(w, auto_num) for w in ws]
    if auto_hl:
        for ch in chunks:
            if any(flags[ch["a"]:ch["b"]]) or ch["b"] - ch["a"] < 2:
                continue
            last = ws[ch["b"] - 1]["w"]
            tok = _clean_tok(last)
            if len(tok) >= 4 and tok not in STOP:
                flags[ch["b"] - 1] = True
    return flags


def chunk_for_layout(ws, max_words, auto_num):
    """Agrupa as palavras; um destaque marcado sempre fecha a linha (para ir para a linha de baixo)."""
    chunks = chunk_words(ws, max_words)
    out = []
    for ch in chunks:
        a = ch["a"]
        i = a
        while i < ch["b"]:
            # fim de um trecho de destaque no meio da linha -> quebra ali
            if is_hl(ws[i], auto_num) and i + 1 < ch["b"] and not is_hl(ws[i + 1], auto_num):
                out.append({"a": a, "b": i + 1, "start": ws[a]["s"], "end": ws[i]["e"], "x": bool(ws[i].get("x"))})
                a = i + 1
            i += 1
        if a < ch["b"]:
            out.append({"a": a, "b": ch["b"], "start": ws[a]["s"], "end": ws[ch["b"] - 1]["e"], "x": bool(ws[ch["b"] - 1].get("x"))})
    return out


def tpl_defaults(tid, W, H):
    t = TPL.get(tid) or TPL[DEFAULT_TPL]
    return {
        "posPct": t["pos_v"] if is_vertical(W, H) else t["pos_h"],
        "maxWords": t["max_words"],
        "upper": bool(t.get("upper", False)),
        "accent": t["accent"],
    }


OV_KEYS = ("tpl", "accent", "accentBase", "accentTone", "anim", "posPct", "posX", "sizePct", "color")


def chunk_ov(ws, ch):
    """Estilo próprio de uma legenda: o da primeira palavra dela que tiver um."""
    for w in ws[ch["a"]:ch["b"]]:
        if w.get("ov"):
            return w["ov"]
    return None


def plan(words, opts, W, H):
    """Palavras limpas, legendas (linhas) e destaques, como serão desenhados."""
    o = resolve_opts(opts)
    dflt = tpl_defaults(o["tpl"], W, H)
    max_words = int(o["maxWords"] if o["maxWords"] else dflt["maxWords"])
    ws = clean_words(words)
    shift = float(o.get("shift") or 0.0)
    if shift:
        for w in ws:
            w["s"] += shift
            w["e"] += shift
    chunks = chunk_for_layout(ws, max_words, o["autoNum"]) if ws else []
    flags = mark_auto_hl(ws, chunks, o["autoNum"], o.get("autoHl", True)) if ws else []
    return ws, chunks, flags


def build_ass(words, opts, W, H, offset=0.0, t_from=None, t_to=None, boxes=None):
    """Monta o texto do arquivo .ass. `offset` é subtraído de todos os tempos
    (usado nas prévias, que começam num ponto do vídeo). Cada legenda pode ter um estilo próprio
    (modelo, cor, animação, posição, tamanho) guardado na sua primeira palavra ("ov").
    `boxes`, se dado, recebe {índice da legenda: caixa e ajustes} para a edição na prévia."""
    import json
    ws, chunks, flags = plan(words, opts, W, H)
    base = dict(opts or {})
    groups = {}
    for ci, ch in enumerate(chunks):
        ov = chunk_ov(ws, ch)
        key = json.dumps(ov, sort_keys=True) if ov else ""
        groups.setdefault(key, (ov, set()))[1].add(ci)
    head, _ = _build(ws, base, W, H, offset, t_from, t_to, (ws, chunks, flags), set(), None)
    events = []
    for key in sorted(groups):
        ov, only = groups[key]
        o = dict(base)
        if ov:
            o.update({k: v for k, v in ov.items() if k in OV_KEYS and v is not None})
            if "tpl" in ov and "posPct" not in ov:
                pass  # posição geral continua valendo
        _, ev = _build(ws, o, W, H, offset, t_from, t_to, (ws, chunks, flags), only, boxes)
        events += ev
    return "\n".join(head + events) + "\n"


def _build(words, opts, W, H, offset, t_from, t_to, pre, only, boxes):
    o = resolve_opts(opts)
    t = TPL[o["tpl"]]
    dflt = tpl_defaults(o["tpl"], W, H)
    max_words = int(o["maxWords"] if o["maxWords"] else dflt["maxWords"])
    upper = dflt["upper"] if o["upper"] is None else bool(o["upper"])
    pos_pct = float(o["posPct"] if o["posPct"] is not None else dflt["posPct"])
    ref = min(W, H)
    k_size = float(o["sizePct"] or 100) / 100.0
    try:
        k_hl = max(0.5, min(2.4, float(o.get("hlScale") or 100) / 100.0))
    except (TypeError, ValueError):
        k_hl = 1.0
    base_col = o["color"] or "#FFFFFF"
    acc = o["accent"] or dflt["accent"]
    layout = t["layout"]
    max_w = W * min(0.96, (0.86 if is_vertical(W, H) else 0.72) * max(1.0, k_size))
    try:
        pos_x = max(2.0, min(98.0, float(o.get("posX") if o.get("posX") is not None else 50)))
    except (TypeError, ValueError):
        pos_x = 50.0
    cx, cy = W * pos_x / 100.0, H * pos_pct / 100.0
    max_w = max(W * 0.25, min(max_w, 2 * min(cx, W - cx) - W * 0.02))
    shift = float(o.get("shift") or 0.0)
    shadow_on = bool(o.get("shadow", True))

    LA = dict(t["A"])
    LB = dict(t["B"])
    if font_name(o.get("font")):
        LA.update(font=font_name(o["font"]), b=1, i=0, fsp=-0.02, fx=100)
        if layout == "linha":
            LB.update(font=LA["font"], b=1, i=0, fsp=-0.02, fx=100)
    if font_name(o.get("hlFont")) and layout != "linha":
        LB.update(font=font_name(o["hlFont"]), b=0, i=1, fsp=0, fx=100)
    LB["size"] = LB["size"] * k_hl

    def col_of(line):
        return acc if line["col"] == "accent" else base_col

    lines = ["[Script Info]", "ScriptType: v4.00+", "PlayResX: %d" % W, "PlayResY: %d" % H, "WrapStyle: 2",
             "ScaledBorderAndShadow: yes", "YCbCr Matrix: None", "", "[V4+ Styles]",
             "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, "
             "Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, "
             "MarginR, MarginV, Encoding",
             _style_line("Base", LA["font"], ref * LA["size"], LA["b"], LA["i"], hex_to_ass(base_col), hex_to_ass(base_col),
                         hex_to_ass("#000000"), hex_to_ass("#000000", 0xFF), 1, 0, 0, 0, 5, 0),
             "", "[Events]", "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text"]

    ws, chunks, flags = pre
    n_head = len(lines)
    cur_ci = [0]

    a_opt = o.get("anim") or "auto"
    ANIMS = ("rola", "rolacima", "sobe", "sobe2", "desce", "blur", "foco", "brilho", "abre", "cresce", "estica", "desliza", "direita", "pop",
             "maquina", "onda", "letras", "none")
    kind_main = a_opt if a_opt in ANIMS else t["anim"]
    # no "do estilo" o destaque tem a sua própria entrada (como nos modelos de referência)
    kind_b = a_opt if a_opt in ANIMS else (t.get("animB") or t["anim"])
    delay_b = float(t.get("delayB", 0.12))

    def disp(w):
        s = w["w"]
        if t.get("no_punct"):  # só as palavras: sem ponto, vírgula etc. nas pontas
            s = s.strip(" .,;:!?…\"“”'‘’()") or s
        s = esc(s)
        return s.upper() if upper else s

    def T(a, b, tg, el, accel=None):
        a2, b2 = a - el, b - el
        if b2 <= 0:
            return ""
        a2 = max(a2, 0) if a2 < 0 and b2 > 0 else a2
        if accel:
            return "\\t(%d,%d,%.2f,%s)" % (a2, b2, accel, tg)
        return "\\t(%d,%d,%s)" % (a2, b2, tg)

    def entry(kind, el, x, y, fx, blur0):
        """(posição, tags, fade-in em ms). `el` = ms da animação que já passaram."""
        p = "\\pos(%.1f,%.1f)" % (x, y)
        DUR = {"sobe": 780, "blur": 760, "brilho": 900, "abre": 520, "cresce": 680, "desliza": 600, "pop": 260,
               "sobe2": 700, "desce": 650, "foco": 820, "estica": 600, "direita": 600, "rola": 230, "rolacima": 330}
        dur = DUR.get(kind, 0)
        if kind in ("none", "maquina", "onda", "letras", "fala", "pisca") or el >= dur:
            return p, "", 0
        b0 = "\\blur%.1f" % blur0
        fin = {"sobe": 650, "blur": 560, "brilho": 700, "abre": 200, "cresce": 300, "desliza": 380, "pop": 60,
               "sobe2": 430, "desce": 420, "foco": 520, "estica": 220, "direita": 380, "rola": 210, "rolacima": 300}[kind]
        fin = max(0, fin - el)
        if kind == "sobe":
            dy = H * 0.014
            p = "\\move(%.1f,%.1f,%.1f,%.1f,%d,%d)" % (x, y + dy, x, y, -el, dur - el)
            return p, "\\blur%.1f" % (blur0 + 7) + T(0, dur, b0, el, 0.6), fin
        if kind == "blur":
            return p, ("\\blur%.1f\\fscx%d\\fscy104" % (blur0 + 16, fx * 1.04)
                       + T(0, dur, b0 + "\\fscx%d\\fscy100" % fx, el, 0.55)), fin
        if kind == "brilho":
            dy = H * 0.022
            p = "\\move(%.1f,%.1f,%.1f,%.1f,%d,%d)" % (x, y + dy, x, y, -el, dur - el)
            return p, "\\blur%.1f" % (blur0 + 26) + T(0, dur, b0, el, 0.5), fin
        if kind == "abre":
            return p, "\\fscy4" + T(0, dur, "\\fscy100", el, 0.45), fin
        if kind == "cresce":
            return p, ("\\fscx%d\\fscy4\\blur%.1f" % (max(1, fx * 0.04), blur0 + 3)
                       + T(0, dur, "\\fscx%d\\fscy100%s" % (fx, b0), el, 0.4)), fin
        if kind in ("desliza", "direita"):
            dx = W * 0.09 * (-1 if kind == "desliza" else 1)
            p = "\\move(%.1f,%.1f,%.1f,%.1f,%d,%d)" % (x + dx, y, x, y, -el, dur - el)
            return p, "\\blur%.1f" % (blur0 + 12) + T(0, dur, b0, el, 0.5), fin
        if kind in ("rola", "rolacima"):  # rola uma linha (de baixo ou de cima) acendendo
            dy = H * 0.034 * (1 if kind == "rola" else -1)
            p = "\\move(%.1f,%.1f,%.1f,%.1f,%d,%d)" % (x, y + dy, x, y, -el, dur - el)
            return p, "", fin
        if kind == "sobe2":  # sobe mais, nítida, só com fade
            p = "\\move(%.1f,%.1f,%.1f,%.1f,%d,%d)" % (x, y + H * 0.034, x, y, -el, dur - el)
            return p, "", fin
        if kind == "desce":  # vem de cima
            p = "\\move(%.1f,%.1f,%.1f,%.1f,%d,%d)" % (x, y - H * 0.03, x, y, -el, dur - el)
            return p, "\\blur%.1f" % (blur0 + 9) + T(0, dur, b0, el, 0.55), fin
        if kind == "foco":  # desfoque forte que entra em foco, sem andar
            return p, ("\\blur%.1f\\fscx%d\\fscy110" % (blur0 + 34, fx * 1.1)
                       + T(0, dur, b0 + "\\fscx%d\\fscy100" % fx, el, 0.5)), fin
        if kind == "estica":  # abre para os lados
            return p, ("\\fscx%d\\blur%.1f" % (max(1, fx * 0.05), blur0 + 10)
                       + T(0, dur, "\\fscx%d%s" % (fx, b0), el, 0.42)), fin
        if kind == "pop":
            return p, ("\\fscx%d\\fscy70" % (fx * 0.7) + T(0, 140, "\\fscx%d\\fscy106" % (fx * 1.06), el)
                       + T(140, 260, "\\fscx%d\\fscy100" % fx, el)), fin
        return p, "", 0

    OUT_MS = {"fade": 150, "blur": 220, "fecha": 180, "encolhe": 200, "espalha": 240}
    out_kind = o.get("out") or "auto"
    if out_kind not in OUT_MS and out_kind != "none":
        out_kind = t.get("out") or "fade"
    try:
        out_ms = int(o["outMs"]) if o.get("outMs") else OUT_MS.get(out_kind, 150)
    except (TypeError, ValueError):
        out_ms = OUT_MS.get(out_kind, 150)

    CHAR_ANIM = {"maquina": (45, 1), "letras": (38, 280), "onda": (34, 320)}

    def per_char(txt, kind, el, a_to):
        """Animação letra a letra (máquina de escrever, letras surgindo, onda)."""
        step, dur = CHAR_ANIM[kind]
        out, i, n = [], 0, 0
        while i < len(txt):
            c = txt[i]
            if c == "{":
                j = txt.find("}", i)
                j = len(txt) - 1 if j < 0 else j
                out.append(txt[i:j + 1])
                i = j + 1
                continue
            if txt.startswith("\\N", i):
                out.append("\\N")
                i += 2
                continue
            if c == " ":
                out.append(c)
                i += 1
                continue
            d = n * step - el
            n += 1
            if d + dur <= 0:
                out.append("{\\alpha&H%s&}%s" % (a_to, c))
            elif kind == "onda":
                out.append("{\\alpha&HFF&\\fscy25\\t(%d,%d,0.6,\\alpha&H%s&\\fscy100)}%s" % (d, d + dur, a_to, c))
            else:
                out.append("{\\alpha&HFF&\\t(%d,%d,\\alpha&H%s&)}%s" % (d, d + dur, a_to, c))
            i += 1
        return "".join(out)

    word_t = []

    def per_word(txt, el, a_to, t0):
        """Cada palavra aparece no instante em que é falada (as outras já ficam no lugar, invisíveis)."""
        parts = txt.split(" ")
        out = []
        for i, part in enumerate(parts):
            d = int(round(((word_t[i] if i < len(word_t) else t0) - t0) * 1000)) if el == 0 else \
                int(round(((word_t[i] if i < len(word_t) else t0) - t0) * 1000))
            dim = "88" if a_to == "00" else "E6"
            if d + 60 <= 0:
                out.append("{\\alpha&H%s&}%s" % (a_to, part))
            elif d <= 0:
                out.append("{\\alpha&H%s&\\t(%d,%d,\\alpha&H%s&)}%s" % (dim, d + 60, d + 61, a_to, part))
            else:
                out.append("{\\alpha&HFF&\\t(%d,%d,\\alpha&H%s&)\\t(%d,%d,\\alpha&H%s&)}%s" % (
                    d, d + 1, dim, d + 60, d + 61, a_to, part))
        return " ".join(out)

    def emit(start, end, x, y, line, size, text, kind, layer=1, extra=""):
        """Uma linha de texto (com sombra suave numa camada de baixo e, se pedido, degradê em faixas)."""
        s, e = start - offset, end - offset
        if t_from is not None and e < t_from - offset:
            return
        if t_to is not None and s > t_to - offset:
            return
        if e <= 0.0:
            return
        el = 0
        if s < 0.0:
            el = int(-s * 1000)
            s = 0.0
        d_ms = int((e - s) * 1000)
        if boxes is not None:
            bw = text_width(re.sub(r"\{[^}]*\}", "", text), line, size)
            bx = boxes.get(cur_ci[0])
            r = [x - bw / 2, y - size * 0.5, x + bw / 2, y + size * 0.5]
            if bx and bx.get("r"):
                r = [min(bx["r"][0], r[0]), min(bx["r"][1], r[1]), max(bx["r"][2], r[2]), max(bx["r"][3], r[3])]
            boxes[cur_ci[0]]["r"] = r
        fx = line.get("fx", 100)
        font = "\\fn%s\\b%d\\i%d\\fs%d\\fsp%.1f\\fscx%d\\fscy100\\bord0\\shad0" % (
            line["font"], line["b"], line["i"], round(size), line.get("fsp", 0) * size, fx)
        if line.get("rot"):
            font += "\\frz%.1f" % line["rot"]
        fout, xt = 0, ""
        if out_kind == "blur":
            ms = min(out_ms, d_ms)
            xt = "\\t(%d,%d,\\blur12\\alpha&HFF&)" % (d_ms - ms, d_ms)
        elif out_kind == "fade":
            fout = min(out_ms, max(0, d_ms - 50))
        elif out_kind in ("fecha", "encolhe", "espalha"):
            ms = min(out_ms, max(0, d_ms - 50))
            tg_out = {"fecha": "\\fscy0\\alpha&HC0&",
                      "encolhe": "\\fscx%d\\fscy78\\blur4\\alpha&HFF&" % (fx * 0.78),
                      "espalha": "\\fsp%.1f\\blur9\\alpha&HFF&" % ((line.get("fsp", 0) + 0.16) * size)}[out_kind]
            if ms > 0:
                xt = "\\t(%d,%d,1.6,%s)" % (d_ms - ms, d_ms, tg_out)

        def ev(lyr, x2, y2, blur0, colr, alpha_tag, clip="", txt=None, a_to="00"):
            txt = text if txt is None else txt
            if kind in CHAR_ANIM:
                txt = per_char(txt, kind, el, a_to)
            elif kind == "fala":
                txt = per_word(txt, el, a_to, s + offset)
            p, tg, fin = entry(kind, el, x2, y2, fx, blur0)
            if kind == "pisca" and el < 90:  # aparece, some um instante e volta
                tg += "\\t(%d,%d,\\alpha&HFF&)\\t(%d,%d,\\alpha&H%s&)" % (50 - el, 51 - el, 90 - el, 91 - el, a_to)
            fad = "\\fad(%d,%d)" % (fin, fout) if (fin or fout) else ""
            lines.append("Dialogue: %d,%s,%s,Base,,0,0,0,,{\\an5%s%s\\1c%s&%s%s\\blur%.1f%s%s}%s" % (
                lyr, ass_time(s), ass_time(e), p, font, hex_tag(colr), alpha_tag, clip,
                blur0, tg + fad + xt, extra, txt))

        plain_txt = re.sub(r"\\1c&H[0-9A-Fa-f]{6}&", "", text)
        if shadow_on:
            sd, sb, sa = line.get("shd") or (0.06, 0.14, "78")
            ev(layer - 1 if layer > 0 else 0, x, y + size * sd, size * sb, "#000000", "\\1a&H%s&" % sa,
               txt=plain_txt, a_to=sa)
        if line.get("glow"):
            g = line["glow"]
            gcol = acc if g == "accent" else (base_col if g == "base" else g)
            ev(layer, x, y, size * 0.32, gcol, "\\1a&H50&", txt=plain_txt, a_to="50")
            ev(layer, x, y, size * 0.1, gcol, "\\1a&H90&", txt=plain_txt, a_to="90")
        grad = line.get("grad")
        if grad:
            top, bot = grad
            n = 7
            y0, y1 = y - size * 0.42, y + size * 0.42
            for k in range(n):
                ya = y0 + (y1 - y0) * k / n
                yb = y0 + (y1 - y0) * (k + 1) / n
                if k == 0:
                    ya = y - size * 2
                if k == n - 1:
                    yb = y + size * 2
                c = mix(top, bot, (k + 0.5) / n)
                ev(layer + 1, x, y, 0, c, "", "\\clip(0,%d,%d,%d)" % (int(ya), W, int(math.ceil(yb))))
        else:
            ev(layer + 1, x, y, 0, col_of(line), "")

    def fit(text, line, size, limit):
        w = text_width(text, line, size)
        if w > limit and w > 0:
            size = size * limit / w
        return size, min(w, limit)

    n_chunks = len(chunks)
    for ci, ch in enumerate(chunks):
        if ci not in only:
            continue
        cur_ci[0] = ci
        cw = ws[ch["a"]:ch["b"]]
        fl = flags[ch["a"]:ch["b"]]
        nxt = chunks[ci + 1]["start"] if ci + 1 < n_chunks else None
        c_start = ch["start"]
        c_end = vis_end(ch, nxt)
        # A = palavras normais (antes do destaque), B = destaque (fim da linha)
        k = len(cw)
        while k > 0 and fl[k - 1]:
            k -= 1
        a_words, b_words = cw[:k], cw[k:]
        if any(fl[:k]):  # destaque no meio (ex.: número): fica na frase, só com a cor
            pass
        a_txt = " ".join(disp(w) for w in a_words)
        b_txt = " ".join(disp(w) for w in b_words)
        if LB.get("upper"):
            b_txt = b_txt.upper()
        # o destaque entra quase junto com a frase (um pequeno atraso do estilo), não só quando a palavra é falada
        b_start = c_start
        if a_words and b_words:
            b_start = c_start + min(delay_b, max(0.0, (c_end - c_start) * 0.25))
        sA = ref * LA["size"] * k_size
        sB = ref * LB["size"] * k_size
        if boxes is not None:
            boxes[ci] = {"r": None, "a": ch["a"], "b": ch["b"], "s": c_start, "e": c_end, "posX": pos_x,
                         "posPct": pos_pct, "sizePct": k_size * 100.0}

        if layout == "fala":
            line = dict(LA)
            manual = any(w.get("hl") for w in b_words)
            if t.get("hl_line") and a_words and b_words and (manual or ci % 3 == 2):
                # frase em cima (palavra a palavra) e o destaque grande em serifa logo abaixo, no instante em que é falado
                size, _ = fit(a_txt, line, sA, max_w)
                sB2, _ = fit(b_txt, LB, sB, max_w)
                yA = cy - sB2 * 0.3
                word_t[:] = [c_start] + [w["s"] for w in a_words[1:]]
                emit(c_start, c_end, cx, yA, line, size, a_txt, "fala", layer=3)
                tb = min(max(b_words[0]["s"], c_start + 0.1), max(c_start + 0.1, c_end - 0.25))
                emit(tb, c_end, cx, yA + size * 0.42 + sB2 * 0.36, LB, sB2, b_txt, "pisca", layer=1)
                continue
            parts = [("{\\1c%s&}%s{\\1c%s&}" % (hex_tag(acc), disp(w), hex_tag(col_of(line))) if w.get("hl") and not t.get("hl_line") else disp(w))
                     for w in cw]
            size, _ = fit(" ".join(disp(w) for w in cw), line, sA, max_w)
            word_t[:] = [c_start] + [w["s"] for w in cw[1:]]
            emit(c_start, c_end, cx, cy, line, size, " ".join(parts), "fala")
            continue

        if layout == "palavra":
            for i, (w, f) in enumerate(zip(cw, fl)):
                s0 = w["s"] if i else c_start
                e0 = cw[i + 1]["s"] if i + 1 < len(cw) else c_end
                if e0 - s0 < 0.08:
                    continue
                line = dict(LB) if f else dict(LA)
                size, _ = fit(disp(w), line, sB if f else sA, max_w)
                emit(s0, e0, cx, cy, line, size, disp(w), kind_main)
            continue

        if layout == "linha" or not b_words or not a_words:
            # uma linha só: no estilo "linha" sempre; nos outros, quando a linha não tem as duas partes
            only_b = layout != "linha" and ((b_words and not a_words) or t.get("solo") == "B")
            line = dict(LB) if only_b else dict(LA)
            size = sB if only_b else sA
            diff_font = layout == "linha" and (LB["font"], LB["b"], LB["i"]) != (LA["font"], LA["b"], LA["i"])
            parts = []
            for w, f in zip(cw, fl):
                if only_b and LB.get("upper"):
                    parts.append(disp(w).upper())
                elif f and not only_b and not t.get("no_hl"):
                    if diff_font:
                        parts.append("{\\1c%s&\\fn%s\\b%d\\i%d\\fsp%.1f}%s{\\1c%s&\\fn%s\\b%d\\i%d\\fsp%.1f}" % (
                            hex_tag(acc), LB["font"], LB["b"], LB["i"], LB.get("fsp", 0) * size, disp(w),
                            hex_tag(col_of(line)), LA["font"], LA["b"], LA["i"], LA.get("fsp", 0) * size))
                    else:
                        parts.append("{\\1c%s&}%s{\\1c%s&}" % (hex_tag(acc), disp(w), hex_tag(col_of(line))))
                else:
                    parts.append(disp(w))
            size, _ = fit(" ".join(disp(w) for w in cw), line, size, max_w)
            if only_b and t.get("gradient"):
                line["grad"] = (shade(acc, 0.28), shade(acc, -0.35))
            emit(c_start, c_end, cx, cy, line, size, " ".join(parts), kind_main)
            continue

        if layout in ("eco", "eco_acima"):
            sA, wA = fit(a_txt, LA, sA, max_w)
            sB, wB = fit(b_txt, LB, sB, max_w)
            ov = t.get("overlap", 0.42)
            gap = sA * 0.5 + sB * (0.5 - ov)
            if layout == "eco":
                yA, yB = cy - gap * 0.45, cy + gap * 0.55
            else:
                yB, yA = cy - gap * 0.6, cy + gap * 0.4
            emit(c_start, c_end, cx, yA, LA, sA, a_txt, kind_main, layer=1)
            emit(b_start, c_end, cx, yB, LB, sB, b_txt, kind_b, layer=3)
        elif layout == "titulo":
            sB, _ = fit(b_txt, LB, sB, max_w)
            sA, _ = fit(a_txt, LA, sA, max_w)
            yB = cy - sA * 0.55
            yA = yB + sB * 0.48 + sA * 0.55
            emit(b_start, c_end, cx, yB, LB, sB, b_txt, kind_b, layer=1)
            emit(c_start, c_end, cx, yA, LA, sA, a_txt, kind_main, layer=3)
        elif layout == "niveis":
            if LA.get("hl_color"):
                a_full = " ".join(("{\\1c%s&}%s{\\1c%s&}" % (hex_tag(acc), disp(w), hex_tag(base_col)) if f else disp(w))
                                  for w, f in zip(cw, fl))
                a_plain = " ".join(disp(w) for w in cw)
            else:
                a_full = a_plain = a_txt
            sA, _ = fit(a_plain, LA, sA, max_w)
            sB, _ = fit(b_txt, LB, sB, max_w)
            yA = cy - sB * 0.52 - sA * 0.3
            emit(c_start, c_end, cx, yA, LA, sA, a_full, kind_main, layer=1)
            emit(b_start, c_end, cx, cy, LB, sB, b_txt, kind_b, layer=3)
        else:  # gigante / gigante_acima
            sB, wB = fit(b_txt, LB, sB, max_w)
            sA, wA = fit(a_txt, LA, sA, max_w * 0.9)
            LBg = dict(LB)
            if t.get("gradient"):
                LBg["grad"] = (shade(acc, 0.28), shade(acc, -0.35))
            if layout == "gigante":
                xA = min(cx + wB * 0.5 - wA * 0.5, W - (W - max_w) / 2 - wA * 0.5)
                xA = max(xA, (W - max_w) / 2 + wA * 0.5)
                yA = cy + sB * 0.3
                emit(c_start, c_end, xA, yA, LA, sA, a_txt, kind_main, layer=3)
                emit(b_start, c_end, cx, cy, LBg, sB, b_txt, kind_b, layer=1)
            else:
                xA = max(cx - wB * 0.5 + wA * 0.5 + sB * 0.1, (W - max_w) / 2 + wA * 0.5)
                yA = cy - sB * 0.45
                emit(c_start, c_end, xA, yA, LA, sA, a_txt, kind_main, layer=3)
                emit(b_start, c_end, cx, cy, LBg, sB, b_txt, kind_b, layer=1)

    return lines[:n_head], lines[n_head:]



def build_srt(words, max_words=7, shift=0.0):
    ws = clean_words(words)
    if shift:
        for w in ws:
            w["s"] += shift
            w["e"] += shift
    chunks = chunk_words(ws, max_words, max_dur=5.5, gap=0.8)
    out = []
    for i, ch in enumerate(chunks, 1):
        txt = " ".join(w["w"] for w in ws[ch["a"]:ch["b"]])
        end = ch["end"] + (0.0 if ch.get("x") else 0.15)
        if i < len(chunks):
            end = min(end, chunks[i]["start"])
        out.append("%d\n%s --> %s\n%s\n" % (i, srt_time(ch["start"]), srt_time(max(end, ch["start"] + 0.3)), txt))
    return "\n".join(out)


def to_alpha_ass(ass_text):
    """Mesma legenda, mas toda em branco: vira o mapa de transparência (alfa) da exportação."""
    s = re.sub(r"&H([0-9A-Fa-f]{2})[0-9A-Fa-f]{6}(?=,)", lambda m: "&H%sFFFFFF" % m.group(1), ass_text)
    s = re.sub(r"(\\[1-4]c)&H[0-9A-Fa-f]{6}&", r"\1&HFFFFFF&", s)
    return s
