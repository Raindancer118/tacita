"""Programmsymbol: helles Blatt mit drei Textzeilen, die mittlere geschwärzt (das Signature-Detail der App).

    uv run --with pillow python scripts/make_icon.py
"""
from pathlib import Path

from PIL import Image, ImageDraw

OUT = Path(__file__).resolve().parents[1] / "app" / "assets"


def draw(size: int) -> Image.Image:
    s = size / 256
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.rounded_rectangle((24 * s, 16 * s, 232 * s, 240 * s), radius=28 * s, fill=(250, 250, 250, 255),
                        outline=(197, 197, 197, 255), width=max(1, round(4 * s)))
    grey = (180, 180, 180, 255)
    d.rounded_rectangle((60 * s, 72 * s, 196 * s, 92 * s), radius=6 * s, fill=grey)
    d.rectangle((60 * s, 118 * s, 196 * s, 146 * s), fill=(22, 22, 22, 255))  # die Schwärzung
    d.rounded_rectangle((60 * s, 172 * s, 156 * s, 192 * s), radius=6 * s, fill=grey)
    return img


sizes = [16, 24, 32, 48, 64, 128, 256]
big = draw(256)
big.save(OUT / "tacita.ico", sizes=[(n, n) for n in sizes], append_images=[draw(n) for n in sizes[:-1]])
big.save(OUT / "tacita.png")
print("ok")
