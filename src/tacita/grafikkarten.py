"""Speicherbandbreite bekannter Grafikkarten in GB/s, Herstellerangaben (Stand Dezember 2026).

Ein Sprachmodell liest für jedes erzeugte Wort seine ganzen aktiven Gewichte aus dem Grafikspeicher. Das Tempo
hängt deshalb fast nur an der Bandbreite, und die lässt sich ohne Messung am Kartennamen ablesen. Unbekannte
Karten bekommen eine vorsichtige Schätzung nach Speichergröße.
"""
from __future__ import annotations

import re

KARTEN = {
    # NVIDIA RTX 50
    "rtx 5090": 1792, "rtx 5080": 960, "rtx 5070 ti": 896, "rtx 5070": 672, "rtx 5060 ti": 448, "rtx 5060": 448,
    "rtx 5050": 320,
    # RTX 50 Super: angekündigt nur als Gerücht, Werte aus Leaks
    "rtx 5080 super": 1024, "rtx 5070 ti super": 896, "rtx 5070 super": 672,
    # NVIDIA RTX 40
    "rtx 4090": 1008, "rtx 4080 super": 736, "rtx 4080": 717, "rtx 4070 ti super": 672, "rtx 4070 ti": 504,
    "rtx 4070 super": 504, "rtx 4070": 504, "rtx 4060 ti": 288, "rtx 4060": 272,
    # NVIDIA RTX 30 und 20
    "rtx 3090 ti": 1008, "rtx 3090": 936, "rtx 3080 ti": 912, "rtx 3080": 760, "rtx 3070 ti": 608, "rtx 3070": 448,
    "rtx 3060 ti": 448, "rtx 3060": 360, "rtx 3050": 224, "rtx 2080 ti": 616, "rtx 2080": 448, "rtx 2070": 448,
    "rtx 2060": 336,
    # NVIDIA Workstation und Rechenzentrum
    "rtx pro 6000": 1792, "rtx pro 5000": 1344, "rtx pro 4500": 896, "rtx pro 4000": 672, "rtx 6000 ada": 960,
    "rtx 5000 ada": 576, "rtx 4500 ada": 432, "rtx 4000 ada": 360, "rtx a6000": 768, "rtx a5000": 768,
    "rtx a4000": 448, "l40s": 864, "l40": 864, "l4": 300, "a100": 1555, "h100": 2039, "tesla p40": 347,
    "tesla t4": 320, "quadro t1000": 160, "t1000": 160, "t600": 160,
    # AMD Radeon
    "rx 9070 xt": 640, "rx 9070": 640, "rx 9060 xt": 320, "rx 7900 xtx": 960, "rx 7900 xt": 800,
    "rx 7900 gre": 576, "rx 7800 xt": 624, "rx 7700 xt": 432, "rx 7600 xt": 288, "rx 7600": 288,
    "rx 6950 xt": 576, "rx 6900 xt": 512, "rx 6800 xt": 512, "rx 6800": 512, "rx 6700 xt": 384,
    "radeon pro w7900": 864, "radeon pro w7800": 576, "radeon ai pro r9700": 640,
    # Intel Arc (B770: Datenbankeintrag, nicht offiziell bestätigt)
    "arc b770": 512, "arc b580": 456, "arc b570": 380, "arc a770": 560, "arc a750": 512, "arc a580": 512,
}


def _norm(name: str) -> str:
    name = re.sub(r"\((tm|r)\)", " ", name.lower())
    return " " + re.sub(r"[^a-z0-9]+", " ", name).strip() + " "


_SORTIERT = sorted(KARTEN, key=len, reverse=True)  # »rtx 5060 ti« vor »rtx 5060«


def bekannt(name: str) -> int | None:
    n = _norm(name)
    return next((KARTEN[k] for k in _SORTIERT if f" {k} " in n), None)


def bandbreite(name: str, vram_gb: float) -> int:
    """GB/s der Karte, für unbekannte Karten eher zu niedrig geschätzt: lieber ein Modell zu klein empfehlen als
    eines, das jede Seite eine Minute rechnet."""
    if (gbs := bekannt(name or "")) is not None:
        return gbs
    for bis, gbs in ((8, 256), (12, 320), (16, 400), (24, 600)):
        if vram_gb <= bis:
            return gbs
    return 800
