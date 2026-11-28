"""Baut "Tacita Sans" aus Plus Jakarta Sans (OFL 1.1) mit fest eingebauten Tabellenziffern.

egui kann OpenType-Features (tnum) nicht einschalten. Damit Zähler und Restzeit beim Hochzählen nicht springen,
zeigen die Ziffern direkt auf die .tf-Glyphen.

    uv run --with fonttools python scripts/font_tabular.py
"""
from pathlib import Path

from fontTools.ttLib import TTFont

FONTS = Path(__file__).resolve().parents[1] / "app" / "assets" / "fonts"
DIGITS = ["zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine"]

for style in ("Regular", "SemiBold"):
    font = TTFont(FONTS / f"PlusJakartaSans-{style}.ttf")
    for table in font["cmap"].tables:
        if table.isUnicode():
            for i, name in enumerate(DIGITS):
                if ord("0") + i in table.cmap:
                    table.cmap[ord("0") + i] = f"{name}.tf"
    for rec in font["name"].names:
        if rec.nameID in (1, 3, 4, 6, 16):
            old = rec.toUnicode()
            rec.string = old.replace("Plus Jakarta Sans", "Tacita Sans").replace("PlusJakartaSans", "TacitaSans")
    out = FONTS / f"TacitaSans-{style}.ttf"
    font.save(out)
    print(out.name)
