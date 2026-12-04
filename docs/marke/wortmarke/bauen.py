"""Varianten der Tacita-Wortmarke. Koordinaten aus tacita.json (Plus Jakarta Sans 600, 200 px).

    python3 bauen.py   # schreibt v1..v5 -edit.svg, danach wortmarke.py bake/render
"""
import json
from pathlib import Path

HERE = Path(__file__).parent
BASE = (HERE / "tacita.svg").read_text()
M = json.loads((HERE / "tacita.json").read_text())["metriken"]
S = M["strich"]                      # 22.6
X_H, BASE_Y, CAP = M["x_hoehe_y"], M["grundlinie_y"], M["cap_y"]   # 149.4, 257.6, 108.6


def marker(x0, x1, yc, h, tilt=-1.2, ink=0.0):
    """Balken wie mit dem Filzstift gezogen: leicht schräg, Enden nicht ganz rechtwinklig."""
    dy = (x1 - x0) * tilt / 100
    pts = [(x0 + 1.5, yc - h / 2), (x1, yc - h / 2 + dy), (x1 + 1.2, yc + h / 2 + dy), (x0, yc + h / 2 + 0.6)]
    return " ".join(f"{x:.1f},{y:.1f}" for x, y in pts)


def write(name, shapes):
    svg = BASE.replace("</svg>", "\n".join(shapes) + "\n</svg>")
    (HERE / f"{name}-edit.svg").write_text(svg)


# i-Punkt: g3, Punkt bei y 109..135, Stamm x 394..417
dot_cut = '<rect data-op="cut" data-target="g3" x="388" y="100" width="36" height="40"/>'
bar_i = f'<polygon data-op="add" data-target="g3" points="{marker(371, 441, 121.5, S, tilt=-0.6)}"/>'

# 1: i-Punkt wird Schwärzungsbalken
write("v1-balken", [dot_cut, bar_i])

# 2: »Tacit« und das letzte a geschwärzt, seine Punze scheint durch
box = '<rect data-op="add" data-target="g5" x="514" y="146" width="104" height="115" rx="3"/>'
counter = '<ellipse data-op="cut" data-target="g5" cx="566.5" cy="225" rx="20" ry="15"/>'
write("v2-tacit", [box])
write("v2b-tacit-punze", [box, counter])

# 2c: das a liegt unter einem Schwärzungsbalken in x-Höhe, wie in der App
bar_a = f'<polygon data-op="add" data-target="g5" points="{marker(512, 622, 203.5, 116, tilt=-0.4)}"/>'
write("v2c-tacit-balken", [bar_a])

# 3: Stiftstrich in Lesereihenfolge: dünn am T angesetzt, über »ac« bis zum Balken am i
stroke = (f'<polygon data-op="add" data-target="g0" points="160,118.5 {381},{110.2} {381},{132.8} 160,121.5"/>')
write("v3-strich", [dot_cut, bar_i, stroke])

# 5: Querbalken des t läuft als Schwärzung über die obere Hälfte des a
over = '<rect data-op="add" data-target="g4" x="495" y="149.4" width="123" height="52"/>'
over_a = '<rect data-op="add" data-target="g5" x="495" y="149.4" width="123" height="52"/>'
write("v5-querbalken", [over, over_a])


# ---- Balken hinter dem Wort, t-Strich lang (Toms Idee) ----
import re  # noqa: E402

GLYPHS = re.findall(r'<path id="(g\d)" data-char="[^"]*" d="([^"]+)"/>', BASE)
T_BAR_Y0, T_BAR_Y1 = 149.4, 169.8          # Querstrich des t
PAD = round(S)                              # Rand des Balkens = Strichstärke


def balken_svg(name, bar_y0, bar_y1, t_end, glyph_cut_rect=None):
    x0, x1 = 52.2 - PAD, t_end
    bar = f'M{x0} {bar_y0}H{x1}V{bar_y1}H{x0}Z'
    ops = [f'<path data-op="cut" data-target="bar" d="{d}"/>' for _, d in GLYPHS]
    ops.append(f'<rect data-op="cut" data-target="bar" x="495" y="{T_BAR_Y0}" width="{t_end - 495 + 5}" '
               f'height="{T_BAR_Y1 - T_BAR_Y0}"/>')
    keep = ""
    if glyph_cut_rect:  # Buchstaben oberhalb des Balkens bleiben dunkel
        keep = "\n".join(f'    <path id="{g}" d="{d}"/>' for g, d in GLYPHS)
        ops += [f'<rect data-op="cut" data-target="{g}" x="0" y="{bar_y0}" width="800" height="400"/>'
                for g, _ in GLYPHS]
        ops.append(f'<rect data-op="add" data-target="g4" x="495" y="{T_BAR_Y0}" width="{t_end - 495}" '
                   f'height="{T_BAR_Y1 - T_BAR_Y0}"/>' if T_BAR_Y1 < bar_y0 else "")
    head = BASE.split('<g id="wort"')[0]
    svg = (head + f'<g id="wort" fill="#1c1c1c">\n    <path id="bar" d="{bar}"/>\n{keep}\n  </g>\n'
           + "\n".join(o for o in ops if o) + "\n</svg>")
    (HERE / f"{name}-edit.svg").write_text(svg)


# A: ganzer Balken, Wort ausgespart, t-Strich bis ans Ende
balken_svg("vA-balken-ganz", CAP - PAD, BASE_Y + PAD, 613 + 3 * PAD)
# B: Balken hinter der unteren Hälfte, oben bleiben die Buchstaben dunkel
balken_svg("vB-balken-unten", 196.0, BASE_Y + PAD, 613 + 3 * PAD, glyph_cut_rect=True)

# A2: Balken endet kurz hinter dem a, der t-Strich tritt heraus und läuft dunkel weiter
end = 613 + PAD
balken_svg("vA2-strich-raus", CAP - PAD - 4, BASE_Y + PAD, end)
svg = (HERE / "vA2-strich-raus-edit.svg").read_text()
tail = (f'<rect data-op="add" data-target="bar" x="{end - 1}" y="{T_BAR_Y0}" width="{4 * PAD}" '
        f'height="{T_BAR_Y1 - T_BAR_Y0}"/>')
(HERE / "vA2-strich-raus-edit.svg").write_text(svg.replace("</svg>", tail + "\n</svg>"))

# ---- langer Querstrich des großen T (Toms Idee, zweiter Anlauf) ----
TX0, TX1, TY0, TY1 = 52.2, 154.2, 108.6, 129.6
WORD_END = 613.0

# C1: T-Strich als Dach über das ganze Wort
write("vC1-t-dach", [f'<rect data-op="add" data-target="g0" x="{TX1 - 1}" y="{TY0}" width="{WORD_END - TX1 + 1}" '
                     f'height="{TY1 - TY0}"/>'])


def balken_t(name, end, raus=0.0):
    """Balken hinter dem Wort, Buchstaben ausgespart, der T-Strich läuft hell bis `end` und ggf. dunkel weiter."""
    x0, y0, y1 = TX0 - PAD, TY0 - PAD, BASE_Y + PAD
    bar = f'M{x0} {y0}H{end}V{y1}H{x0}Z'
    ops = [f'<path data-op="cut" data-target="bar" d="{d}"/>' for _, d in GLYPHS]
    ops.append(f'<rect data-op="cut" data-target="bar" x="{TX1 - 1}" y="{TY0}" width="{end - TX1 + 2}" '
               f'height="{TY1 - TY0}"/>')
    if raus:
        ops.append(f'<rect data-op="add" data-target="bar" x="{end - 1}" y="{TY0}" width="{raus}" '
                   f'height="{TY1 - TY0}"/>')
    head = BASE.split('<g id="wort"')[0]
    svg = head + f'<g id="wort" fill="#1c1c1c">\n    <path id="bar" d="{bar}"/>\n  </g>\n' + "\n".join(ops) + "\n</svg>"
    (HERE / f"{name}-edit.svg").write_text(svg)


balken_t("vC2-balken-t-hell", WORD_END + PAD)
balken_t("vC3-balken-t-raus", WORD_END + PAD, raus=4 * PAD)

# C1/C3 verfeinert: i-Punkt weg (das Dach ersetzt ihn), t-Kopf mit Luft unter dem Dach
GAP = 8
t_top = f'<rect data-op="cut" data-target="g4" x="430" y="100" width="80" height="{TY1 + GAP - 100}"/>'
roof = (f'<rect data-op="add" data-target="g0" x="{TX1 - 1}" y="{TY0}" width="{WORD_END - TX1 + 1}" '
        f'height="{TY1 - TY0}"/>')
write("vC1b-t-dach", [dot_cut, t_top, roof])

# C3b: dasselbe ausgespart aus dem Balken, Strich tritt rechts heraus
src = (HERE / "vC1b-t-dach-edit.svg").read_text()

# C4 (Toms Wahl): Balken hinter dem Wort, ausgespart ist die C1b-Form. Der T-Strich endet bündig mit dem a,
# also im Balken. Erst nach `bake vC1b-t-dach-edit.svg` ausführbar.
_c1 = HERE / "vC1b-t-dach.svg"
if _c1.exists():
    _s = _c1.read_text()
    _paths = re.findall(r'<path[^>]* d="([^"]+)"', _s)
    _head = re.sub(r'viewBox="[^"]+" width="[^"]+" height="[^"]+"', 'viewBox="0 60 700 250" width="700" height="250"',
                   _s.split("<path")[0])
    _x0, _y0, _y1, _x1 = TX0 - PAD, TY0 - PAD, BASE_Y + PAD, WORD_END + PAD
    _cuts = "\n".join(f'<path data-op="cut" data-target="bar" d="{d}"/>' for d in _paths)
    (HERE / "vC4-balken-t-bis-a-edit.svg").write_text(
        _head + f'<g id="wort" fill="#1c1c1c">\n<path id="bar" d="M{_x0} {_y0}H{_x1}V{_y1}H{_x0}Z"/>\n</g>\n'
        + _cuts + "\n</svg>")
