"""Eingebautes Sprachmodell: llama.cpp-Server plus GGUF-Modell, auf Klick installiert, nur auf 127.0.0.1.

Versionen und Prüfsummen sind fest eingetragen: eine manipulierte Datei wird nicht gestartet.
Die Modelle sind nach Stärke geordnet (schnell -> gründlich). Größere Modelle finden laut DeidSharp
(arXiv 2611.12709) mehr: Gemma 4B/12B/26B 88,6/93,4/96,8 % Recall allein, im Ensemble entsprechend mehr.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import tarfile
import time
import urllib.error
import urllib.request
import zipfile
from pathlib import Path

BUILD = "b13046"  # ab b12950 mit Qwen4
_GH = f"https://github.com/ggml-org/llama.cpp/releases/download/{BUILD}/"
LAUFZEITEN = {
    f"llama-{BUILD}-bin-win-vulkan-x64.zip":
        {"sha256": "09c0b06d0ed1ac1a137cf683514c2e627a14dfe7f5ce57ec98aaaf2887171264", "size": 38685480},
    f"llama-{BUILD}-bin-win-cpu-x64.zip":
        {"sha256": "ed75d80972259820bd87374c14636e2efd0097310e67b917c8706dd1309f4fa1", "size": 25634427},
    f"llama-{BUILD}-bin-ubuntu-vulkan-x64.tar.gz":
        {"sha256": "7fc9ba213d93dabd4f5d353f684e01c4f8fb0818978e29a8fd42760ed9bb09c0", "size": 36596231},
    f"llama-{BUILD}-bin-ubuntu-x64.tar.gz":
        {"sha256": "a54bf0b79e28349f5a4e4bbe35b5ac8eb172823583cb96fce0eb9d04e3bbedef", "size": 23820334},
}


def _m(id, name, repo, revision, files, aktiv, warum):
    """files: (Datei, Größe, sha256), bei geteilten Modellen alle Teile, der erste wird gestartet."""
    fs = [{"file": f, "size": n, "sha256": h} for f, n, h in files]
    return {"id": id, "name": name, "repo": repo, "revision": revision, "files": fs, "file": fs[0]["file"],
            "size": sum(f["size"] for f in fs), "aktiv": aktiv, "lizenz": "Apache 2.0", "warum": warum}


# Nach Größe geordnet. aktiv = Milliarden Parameter, die pro Token rechnen (bestimmt das Tempo), Größe = Speicher.
# Belege: DeidSharp (arXiv 2611.12709) für Gemma-Recall, EuroEval Deutsch (Dez. 2026) für Qwen3.8 und Gemma 4 31B.
MODELLE = [
    _m("qwen3-4b", "Qwen3 4B", "Qwen/Qwen3-4B-GGUF", "bc640142c66e1fdd12af0bd68f40445458f3869b",
       [("Qwen3-4B-Q4_K_M.gguf", 2497280256, "7485fe6f11af29433bc51cab58009521f205840f5b4ae3a32fa7f92e8534fdf5")],
       4, "Klein und sparsam, läuft auch ohne Grafikkarte. Findet weniger als die großen Modelle."),
    _m("qwen3-8b", "Qwen3 8B", "Qwen/Qwen3-8B-GGUF", "7c41481f57cb95916b40956ab2f0b139b296d974",
       [("Qwen3-8B-Q4_K_M.gguf", 5027783488, "d98cdcbd03e17ce47681435b5150e34c1417f50b5c0019dd560e4882c5745785")],
       8, "Doppelt so groß wie Qwen3 4B und gründlicher. Läuft ab 8 GB Grafikspeicher flüssig."),
    _m("qwen3.5-9b", "Qwen3.5 9B", "unsloth/Qwen3.5-9B-GGUF", "3885219b6810b007914f3a7950a8d1b469d598a5",
       [("Qwen3.5-9B-Q4_K_M.gguf", 5680522464, "03b74727a860a56338e042c4420bb3f04b2fec5734175f4cb9fa853daf52b7e8")],
       9, "Das stärkste Deutsch, das auf eine Karte mit 8 GB passt (EuroEval). Gut für RTX 5060 und 4060."),
    _m("gemma4-e4b", "Gemma 4 E4B", "google/gemma-4-E4B-it-qat-q4_0-gguf", "4b4a2c1d584be7264f87aac328a1bc739ce81b6c",
       [("gemma-4-E4B_q4_0-it.gguf", 5154941280, "676c35070db6dbe52f93e9c864ee0fba4eddea94b9c875d9cb10daff453fbaee")],
       4, "Fand in der DeidSharp-Studie allein 88,6 % der Patientendaten. Für Rechner mit kleiner Grafikkarte."),
    _m("gemma4-12b", "Gemma 4 12B", "google/gemma-4-12B-it-qat-q4_0-gguf", "29d097773436b69ff9feafd636ab4cf873786537",
       [("gemma-4-12b-it-qat-q4_0.gguf", 6975879296, "93567e57a8fe10b23569b9d9ec38cd005deedf71e29477c421a4b83f418a538b")],
       12, "Fand in der DeidSharp-Studie allein 93,4 % der Patientendaten. Passt auf Karten mit 12 GB."),
    _m("gemma4-26b", "Gemma 4 26B (MoE)", "google/gemma-4-26B-A4B-it-qat-q4_0-gguf",
       "d1c082be9cf3c8a514acf63b8761f4b41935842e",
       [("gemma-4-26B_q4_0-it.gguf", 14439363584, "3eca3b8f6d7baf218a7dd6bba5fb59a56ee25fe2d567b6f5f589b4f697eca51d")],
       4, "Fand in der DeidSharp-Studie 96,8 %. Rechnet je Wort nur mit 4 Mrd. Parametern, daher auch ohne große "
          "Karte nutzbar."),
    _m("mistral-small-3.2", "Mistral Small 3.2 24B", "unsloth/Mistral-Small-3.2-24B-Instruct-2506-GGUF",
       "b750ec2299225e492f1bd27cab88a0a595fa848f",
       [("Mistral-Small-3.2-24B-Instruct-2506-Q4_K_M.gguf", 14333922848,
         "a3cc56310807ed0d145eaf9f018ccda9ae7ad8edb41ec870aa2454b0d4700b3c")],
       24, "Das beste Deutsch, das auf eine Karte mit 16 GB passt (EuroEval Platz 5). Gut für RTX 5080 und 5060 Ti."),
    _m("gemma4-31b", "Gemma 4 31B", "google/gemma-4-31B-it-qat-q4_0-gguf", "59dde24573e7e61570dba08b18a2e1fe246955ed",
       [("gemma-4-31B_q4_0-it.gguf", 17651001568, "179cfb99212709597eae5929112cfca677e1bbf566178b479ae1da0c4772874b")],
       31, "Im Deutschen auf Platz zwei der EuroEval-Rangliste offener Modelle. Braucht eine Karte mit 24 GB."),
    _m("qwen3.8-27b", "Qwen3.8 27B", "ggml-org/Qwen3.8-27B-GGUF", "04022f64f79dd60cc01a1916a0021683f6bf5a06",
       [("Qwen3.8-27B-Q4_K_M.gguf", 19403678976, "53c76c79094c8f908c185c12a7b341454be014f18bf43f140c4589890657c8cb")],
       28, "Im Deutschen das beste offene Modell seiner Klasse (EuroEval). Braucht eine Karte mit 24 GB."),
    _m("qwen3.8-27b-q8", "Qwen3.8 27B (8 Bit)", "ggml-org/Qwen3.8-27B-GGUF", "04022f64f79dd60cc01a1916a0021683f6bf5a06",
       [("Qwen3.8-27B-Q8_0.gguf", 28595758336, "33adc1230e22c8b7acfc075e4fdb0f115ce3d396c1494f7b623dea4d672660d7")],
       28, "Wie Qwen3.8 27B, in 8 Bit aber näher am Original und etwas genauer. Für Karten mit 32 GB."),
    _m("qwen3.5-35b-a3b", "Qwen3.5 35B (MoE)", "unsloth/Qwen3.5-35B-A3B-GGUF", "bc014a17be43adabd7066b7a86075ff935c6a4e2",
       [("Qwen3.5-35B-A3B-Q4_K_M.gguf", 22016023168, "3b46d1066bc91cc2d613e3bc22ce691dd77e6f0d33c9060690d24ce6de494375")],
       3, "Im Deutschen fast so gut wie Qwen3.8, rechnet aber je Wort nur mit 3 Mrd. Parametern. Für große, ältere "
          "Karten."),
    _m("qwen4-35b-a3b", "Qwen4 35B (MoE)", "ggml-org/Qwen4-35B-A3B-GGUF", "d41263c4956a3c8eaec6b6f3b7139b0f82fb7f2e",
       [("Qwen4-35B-A3B-Q4_K_M-00001-of-00003.gguf", 10948032,
         "3541f3a49fa532033534566924d059f408365636fb0bb7e43743e3a1868e972c"),
        ("Qwen4-35B-A3B-Q4_K_M-00002-of-00003.gguf", 27989660224,
         "5adee87dac6970b651dae0221d822f8ffbe99f3dbd49b9f654c750ae091a0634"),
        ("Qwen4-35B-A3B-Q4_K_M-00003-of-00003.gguf", 4897230240,
         "70d8ede707bb6c36bdd91c3d728b76378e61a991177cdcc7b65bee70dde5f5e7")],
       3, "Neuestes Qwen (Dezember 2026), in englischen Tests vorn und sehr schnell. Im Deutschen noch nicht gemessen."),
    _m("mistral-small-4", "Mistral Small 4 (MoE)", "unsloth/Mistral-Small-4-119B-2603-GGUF",
       "bd93c721735aa32c035c0f19e738cb3371fd56ff",
       [("UD-Q4_K_M/Mistral-Small-4-119B-2603-UD-Q4_K_M-00001-of-00003.gguf", 7875616,
         "fd3cc46082e4e64eb623eea4611b02583d1de4c20a59411bf1820925d5117dfe"),
        ("UD-Q4_K_M/Mistral-Small-4-119B-2603-UD-Q4_K_M-00002-of-00003.gguf", 49299298464,
         "f357d8dc029824fa4515ae60d7a8b7e108546763614f16c00a1b4ea0cd94145c"),
        ("UD-Q4_K_M/Mistral-Small-4-119B-2603-UD-Q4_K_M-00003-of-00003.gguf", 24456006464,
         "9dc960d67fb1ef23029d24878b4cf6c63b743ab26cf9137402549591bd770c50")],
       7, "Mistral nennt Deutsch ausdrücklich als Stärke. Für Karten mit 96 GB, im Deutschen nicht unabhängig gemessen."),
    _m("qwen3.5-122b", "Qwen3.5 122B (MoE)", "unsloth/Qwen3.5-122B-A10B-GGUF",
       "51eab4d59d53f573fb9206cb3ce613f1d0aa392b",
       [("Q4_K_M/Qwen3.5-122B-A10B-Q4_K_M-00001-of-00003.gguf", 10943552,
         "467c9bd92ea518539cf75bf5a5fbfbd35e9a0b40d766ccaa67bf120e12041df3"),
        ("Q4_K_M/Qwen3.5-122B-A10B-Q4_K_M-00002-of-00003.gguf", 49968146912,
         "90db14846413aebdac365b57206441437cac5f7e5037d94b325f0167f902e6e7"),
        ("Q4_K_M/Qwen3.5-122B-A10B-Q4_K_M-00003-of-00003.gguf", 26557874144,
         "e3c24b8ebec070bb4f69ea0aca25a16531da7440cd515529953e046882901f97")],
       10, "Größtes Modell der Liste, in mehrsprachigen Tests der Hersteller weit vorn. Für Karten mit 96 GB."),
]
MODELLE.sort(key=lambda m: m["size"])
# EuroEval Deutsch, Rang über alle Aufgaben (kleiner ist besser), euroeval.com, Stand 07.12.2026. Empfohlen wird nur,
# was dort gemessen ist. Die 8-Bit-Fassung erbt den Rang und gewinnt bei Gleichstand, weil sie genauer rechnet.
EUROEVAL = {"qwen3.8-27b": 1.76, "qwen3.8-27b-q8": 1.76, "gemma4-31b": 1.84, "qwen3.5-35b-a3b": 1.87,
            "mistral-small-3.2": 1.92, "gemma4-12b": 2.05, "gemma4-26b": 2.13, "mistral-small-4": 2.18,
            "qwen3.5-9b": 2.36, "gemma4-e4b": 2.42, "qwen3-8b": 2.43, "qwen3-4b": 2.52}
# Parameter insgesamt in Mrd., wo sie von den aktiven abweichen (MoE, Gemma E4B mit Worttabellen je Schicht)
_GESAMT = {"gemma4-e4b": 8, "gemma4-26b": 26, "qwen3.5-35b-a3b": 35, "qwen4-35b-a3b": 35, "mistral-small-4": 119,
           "qwen3.5-122b": 122}
_BY_ID = {m["id"]: m for m in MODELLE}


def _z(repo, revision, file, size, sha256, ziel):
    return {"repo": repo, "revision": revision, "file": file, "size": size, "sha256": sha256, "ziel": ziel}


# Zusatzdateien für experimentelle Funktionen. sehen: Bild-Projektor (mmproj), damit das Modell das Seitenbild
# sieht. entwurf: kleines Modell gleicher Familie für Speculative Decoding.
ZUSATZ = {
    "sehen:gemma4-e4b": _z("google/gemma-4-E4B-it-qat-q4_0-gguf", "4b4a2c1d584be7264f87aac328a1bc739ce81b6c",
                           "gemma-4-E4B-it-mmproj.gguf", 991552256,
                           "7498a37cb619e55f2fcf87eb931f56e99389ed6d432e4c5c66110694c0d65578", "gemma4-e4b.mmproj.gguf"),
    "sehen:gemma4-12b": _z("google/gemma-4-12B-it-qat-q4_0-gguf", "29d097773436b69ff9feafd636ab4cf873786537",
                           "mmproj-gemma-4-12b-it-qat-q4_0.gguf", 175115616,
                           "cb018338a7538a9814d994bfe54644c71eb7ed54e31eae2f721e45fd3c260da7", "gemma4-12b.mmproj.gguf"),
    "sehen:gemma4-26b": _z("google/gemma-4-26B-A4B-it-qat-q4_0-gguf", "d1c082be9cf3c8a514acf63b8761f4b41935842e",
                           "gemma-4-26B-it-mmproj.gguf", 1194828160,
                           "a359953a076b877db30c31dbbb4c6d93b4a6e017ee5db5784247e4d4c0dd4f3b", "gemma4-26b.mmproj.gguf"),
    "sehen:gemma4-31b": _z("google/gemma-4-31B-it-qat-q4_0-gguf", "59dde24573e7e61570dba08b18a2e1fe246955ed",
                           "gemma-4-31B-it-mmproj.gguf", 1200726368,
                           "6bd60bdb958548b4093196d38744b0f2290c12503a3fddd7486bffa9c5eb07a4", "gemma4-31b.mmproj.gguf"),
    "sehen:qwen3.8": _z("ggml-org/Qwen3.8-27B-GGUF", "04022f64f79dd60cc01a1916a0021683f6bf5a06",
                        "mmproj-Qwen3.8-27B-Q8_0.gguf", 629247008,
                        "2e968a6af97ce35d8971890b257b9b7edabf20ad91450501fa53162a19ee33eb", "qwen3.8.mmproj.gguf"),
    "sehen:qwen3.5-9b": _z("unsloth/Qwen3.5-9B-GGUF", "3885219b6810b007914f3a7950a8d1b469d598a5",
                           "mmproj-F16.gguf", 918166080,
                           "f70dc3509053962b0d0d3ee8a7eacebf5d60aa560cad78254ae8698516ae029f", "qwen3.5-9b.mmproj.gguf"),
    "sehen:qwen3.5-35b-a3b": _z("unsloth/Qwen3.5-35B-A3B-GGUF", "bc014a17be43adabd7066b7a86075ff935c6a4e2",
                                "mmproj-F16.gguf", 899283648,
                                "a516ab92e8240da4734d68352bdfba84c16e830ee40010b8fac80d69c77272ff",
                                "qwen3.5-35b-a3b.mmproj.gguf"),
    "sehen:mistral-small-3.2": _z("unsloth/Mistral-Small-3.2-24B-Instruct-2506-GGUF",
                                  "b750ec2299225e492f1bd27cab88a0a595fa848f", "mmproj-F16.gguf", 878053568,
                                  "d6af684ae9136398eaa0b59ea9e0b0b850bb6ac5084f1e8c5cb8f85251825eaf",
                                  "mistral-small-3.2.mmproj.gguf"),
    "entwurf:qwen3.5": _z("unsloth/Qwen3.5-0.8B-GGUF", "6ab461498e2023f6e3c1baea90a8f0fe38ab64d0",
                          "Qwen3.5-0.8B-Q8_0.gguf", 811843840,
                          "0ad885ffd4bb022fc4f0d33a3308fa108ef8613159d3b3a67e23abca056b7a6c", "qwen3.5-0.8b.entwurf.gguf"),
}
SEHEN_FUER = {"gemma4-e4b": "sehen:gemma4-e4b", "gemma4-12b": "sehen:gemma4-12b", "gemma4-26b": "sehen:gemma4-26b",
              "gemma4-31b": "sehen:gemma4-31b", "qwen3.8-27b": "sehen:qwen3.8", "qwen3.8-27b-q8": "sehen:qwen3.8",
              "qwen3.5-9b": "sehen:qwen3.5-9b", "qwen3.5-35b-a3b": "sehen:qwen3.5-35b-a3b",
              "mistral-small-3.2": "sehen:mistral-small-3.2"}
# Nur dichte Modelle: MoE rechnet je Token ohnehin wenig, ein Entwurf bringt dort kaum etwas
ENTWURF_FUER = {"qwen3.5-9b": "entwurf:qwen3.5", "qwen3.8-27b": "entwurf:qwen3.5", "qwen3.8-27b-q8": "entwurf:qwen3.5",
                "gemma4-31b": "gemma4-e4b"}
RESERVE_GB = 4.5  # Betriebssystem, Tacita-Engine, Erkennungsmodelle
KONTEXT_GB = 1.5
GPU_RESERVE_GB = 1.0  # Treiber und Bildschirm belegen einen Teil des Grafikspeichers


class LlmInstallError(RuntimeError):
    pass


def datenordner() -> Path:
    if os.name == "nt":
        base = Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData" / "Local")) / "Tacita"
    else:
        base = Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local" / "share")) / "tacita"
    return base / "sprachmodell"


def _need_gb(m: dict) -> float:
    return m["size"] / 2**30 + KONTEXT_GB


# Tempo-Schätzung: je erzeugtem Token liest das Modell seine aktiven Gewichte einmal aus dem Speicher, real erreicht
# llama.cpp etwa 60 % der Bandbreite. Eine Seite kostet rund 200 Token Antwort plus 1500 Token Eingabe; die Eingabe
# rechnet die Grafikkarte etwa 25-mal schneller als die Antwort, der Prozessor nur 3-mal.
AUSGABE_TOKEN, EINGABE_TOKEN = 200, 1500
# MoE-Modelle lassen sich teilen: Experten in den Arbeitsspeicher (--cpu-moe), Aufmerksamkeit und Kontext auf die
# Grafikkarte. Experten sind rund 90 % der Gewichte, je Token aber nur etwa 70 % dessen, was gelesen wird.
_MOE = {"gemma4-26b", "qwen3.5-35b-a3b", "qwen4-35b-a3b", "mistral-small-4", "qwen3.5-122b"}
EXPERTEN_ANTEIL = 0.9
MAX_SEKUNDEN_AUSGELAGERT = 30  # wer das einschaltet, will klügere Modelle und nimmt mehr Zeit in Kauf
CPU_GBS = 40  # Dual-Channel-DDR4/DDR5 im Alltag
MAX_SEKUNDEN = 15  # langsamer empfehlen wir nicht: 1000 Seiten wären sonst über vier Stunden


def sekunden_pro_seite(m: dict, gbs: float, gpu: bool) -> float:
    gb_je_token = m["size"] / 1e9 * m["aktiv"] / _GESAMT.get(m["id"], m["aktiv"])
    tok_s = 0.6 * gbs / gb_je_token
    return round((AUSGABE_TOKEN + EINGABE_TOKEN / (25 if gpu else 3)) / tok_s, 1)


def sekunden_ausgelagert(m: dict, gbs: float, cpu_anteil: float = 1.0) -> float:
    """cpu_anteil: welcher Teil der Experten im Arbeitsspeicher liegt (1 = alle, --cpu-moe)."""
    g = m["size"] / 1e9 * m["aktiv"] / _GESAMT.get(m["id"], m["aktiv"])
    cpu = 0.7 * cpu_anteil
    je_token = cpu * g / (0.6 * CPU_GBS) + (1 - cpu) * g / (0.6 * gbs)
    return round((AUSGABE_TOKEN + EINGABE_TOKEN / 10) * je_token, 1)


def _cpu_anteil(m: dict, vram: float) -> float:
    """Feines Auslagern (experimentell): nur so viele Experten in den Arbeitsspeicher, wie nicht auf die Karte passen."""
    experten = m["size"] * EXPERTEN_ANTEIL / 2**30
    frei = vram - GPU_RESERVE_GB - m["size"] * (1 - EXPERTEN_ANTEIL) / 2**30 - KONTEXT_GB - 0.5  # 0,5 GB Puffer
    return min(1.0, max(0.0, 1 - frei / experten))


def n_cpu_moe(m: dict, vram: float, bloecke: int) -> int:
    """Schichten, deren Experten in den Arbeitsspeicher gehen (--n-cpu-moe)."""
    import math
    return min(bloecke, math.ceil(bloecke * _cpu_anteil(m, vram)))


def gguf_bloecke(path: Path) -> int | None:
    """Schichtzahl aus dem GGUF-Kopf (<arch>.block_count), ohne das Modell zu laden. None bei fremden Dateien."""
    import struct
    groessen = {0: 1, 1: 1, 2: 2, 3: 2, 4: 4, 5: 4, 6: 4, 7: 1, 10: 8, 11: 8, 12: 8}
    try:
        with open(path, "rb") as f:
            if f.read(4) != b"GGUF":
                return None
            _version, _tensors, kvs = struct.unpack("<IQQ", f.read(20))

            def string():
                (n,) = struct.unpack("<Q", f.read(8))
                return f.read(n).decode("utf-8", "replace")

            def skip(t):
                if t == 8:
                    string()
                elif t == 9:
                    inner, n = struct.unpack("<IQ", f.read(12))
                    for _ in range(n):
                        skip(inner)
                else:
                    f.read(groessen[t])

            for _ in range(kvs):
                key = string()
                (t,) = struct.unpack("<I", f.read(4))
                if key.endswith(".block_count") and t in (4, 5):
                    return struct.unpack("<I", f.read(4))[0]
                skip(t)
    except (OSError, struct.error, KeyError):
        return None
    return None


def passt_ausgelagert(m: dict, vram: float, ram: float) -> bool:
    if m["id"] not in _MOE:
        return False
    gpu = m["size"] * (1 - EXPERTEN_ANTEIL) / 2**30 + KONTEXT_GB
    return vram - GPU_RESERVE_GB >= gpu and ram - RESERVE_GB >= m["size"] * EXPERTEN_ANTEIL / 2**30


def _karte(hw) -> tuple[str, float]:
    best = max(hw.gpus, key=lambda g: g.get("vram_gb") or 0, default={})
    return best.get("name") or "", best.get("vram_gb") or 0.0


def stufen(hw, auslagern: bool = False, fein: bool = False) -> list[dict]:
    """Jedes Modell mit: passt es auf diesen Rechner, wie schnell läuft es ungefähr, wie gut ist sein Deutsch?
    auslagern: große MoE-Modelle dürfen ihre Experten in den Arbeitsspeicher legen."""
    from .grafikkarten import bandbreite
    name, vram = _karte(hw)
    gbs = bandbreite(name, vram) if vram else 0
    best = empfehlung(hw, auslagern, fein)
    out = []
    for m in MODELLE:
        need = _need_gb(m)
        on_gpu = vram - GPU_RESERVE_GB >= need
        geteilt = not on_gpu and auslagern and vram > 0 and passt_ausgelagert(m, vram, hw.ram_gb)
        in_ram = hw.ram_gb - RESERVE_GB >= need
        if on_gpu:
            sek = sekunden_pro_seite(m, gbs, True)
            tempo = "schnell" if sek <= MAX_SEKUNDEN else "langsam"
        elif geteilt:
            sek = sekunden_ausgelagert(m, gbs, _cpu_anteil(m, vram) if fein else 1.0)
            tempo = "schnell" if sek <= MAX_SEKUNDEN else "langsam" if sek <= MAX_SEKUNDEN_AUSGELAGERT else "sehr langsam"
        else:
            sek = sekunden_pro_seite(m, CPU_GBS, False)
            tempo = ("langsam" if sek <= 90 else "sehr langsam") if in_ram else None
        out.append({**{k: m[k] for k in ("id", "name", "size", "aktiv", "lizenz", "warum")}, "passt": tempo is not None,
                    "tempo": tempo, "gb": round(m["size"] / 1e9, 1), "installiert": installiert(m["id"]),
                    "sekunden_pro_seite": sek if tempo else None, "euroeval": EUROEVAL.get(m["id"]),
                    "empfohlen": m["id"] == best, "ausgelagert": geteilt})
    return out


def _tauglich(hw, auslagern: bool = False, fein: bool = False) -> list[dict]:
    from .grafikkarten import bandbreite
    name, vram = _karte(hw)
    if not vram:
        return []
    gbs = bandbreite(name, vram)
    ok = []
    for m in MODELLE:
        if m["id"] not in EUROEVAL:
            continue
        if vram - GPU_RESERVE_GB >= _need_gb(m):
            if sekunden_pro_seite(m, gbs, True) <= MAX_SEKUNDEN:
                ok.append(m)
        elif auslagern and passt_ausgelagert(m, vram, hw.ram_gb) \
                and sekunden_ausgelagert(m, gbs, _cpu_anteil(m, vram) if fein else 1.0) <= MAX_SEKUNDEN_AUSGELAGERT:
            ok.append(m)
    return ok


def _bestes(ok: list[dict]) -> str | None:
    return min(ok, key=lambda m: (EUROEVAL[m["id"]], -m["size"]))["id"] if ok else None


def empfehlung(hw, auslagern: bool = False, fein: bool = False) -> str | None:
    """Das im Deutschen beste Modell, das ganz auf die Grafikkarte passt und eine Seite in höchstens MAX_SEKUNDEN
    schafft. Mit auslagern auch MoE-Modelle, die geteilt in MAX_SEKUNDEN_AUSGELAGERT bleiben. Auf dem Prozessor
    allein ist ein Sprachmodell für große Bestände zu langsam, dann keine Empfehlung."""
    return _bestes(_tauglich(hw, auslagern, fein))


def familie(model_id: str) -> str:
    return re.match(r"[a-z]+", model_id).group()


def zweites_modell(hw, erstes: str, auslagern: bool = False, fein: bool = False) -> str | None:
    """Konsens (experimentell): das beste taugliche Modell einer anderen Familie. Andere Trainingsdaten übersehen
    andere Namen, deshalb bringt ein zweites Modell derselben Familie wenig."""
    return _bestes([m for m in _tauglich(hw, auslagern, fein) if familie(m["id"]) != familie(erstes)])



def aufgeloest(stufe: str | None, hw=None, auslagern: bool = False, fein: bool = False) -> str:
    """»auto« (Standard) heißt: das beste Modell für diese Grafikkarte, ohne passende Karte das kleinste."""
    if stufe and stufe != "auto":
        return stufe
    return empfehlung(hw if hw is not None else _hardware(), auslagern, fein) or MODELLE[0]["id"]


def _hardware():
    global _HW
    if _HW is None:  # nvidia-smi und Registry nur einmal je Prozess fragen
        from .hardware import detect
        _HW = detect()
    return _HW


_HW = None


def laufzeit_name(windows: bool | None = None, gpu: bool = True) -> str:
    windows = os.name == "nt" if windows is None else windows
    system = "win" if windows else "ubuntu"
    if windows:
        return f"llama-{BUILD}-bin-{system}-{'vulkan' if gpu else 'cpu'}-x64.zip"
    return f"llama-{BUILD}-bin-{system}{'-vulkan' if gpu else ''}-x64.tar.gz"


def _server_exe() -> Path | None:
    root = datenordner() / "laufzeit" / BUILD
    for name in ("llama-server.exe", "llama-server", "llama-server.cmd"):
        hits = list(root.rglob(name)) if root.exists() else []
        if hits:
            return hits[0]
    return None


def dateien(model_id: str) -> list[Path]:
    # flach im Modellordner: llama-server findet die übrigen Teile neben dem ersten
    return [datenordner() / "modelle" / Path(f["file"]).name for f in _BY_ID[model_id]["files"]]


def _model_path(model_id: str) -> Path:
    return dateien(model_id)[0]


def _datei_ok(p: Path, sha256: str) -> bool:
    ok = p.with_name(p.name + ".ok")
    return p.exists() and ok.exists() and ok.read_text().strip() == sha256


def _modell_da(model_id: str) -> bool:
    return all(_datei_ok(p, f["sha256"]) for p, f in zip(dateien(model_id), _BY_ID[model_id]["files"]))


def zusatz_pfad(key: str) -> Path:
    return datenordner() / "modelle" / ZUSATZ[key]["ziel"]


def zusatz_da(key: str) -> bool:
    return _datei_ok(zusatz_pfad(key), ZUSATZ[key]["sha256"])


def sehen_pfad(model_id: str) -> Path | None:
    key = SEHEN_FUER.get(model_id)
    return zusatz_pfad(key) if key and zusatz_da(key) else None


def entwurf_pfad(model_id: str) -> Path | None:
    key = ENTWURF_FUER.get(model_id)
    if key in _BY_ID:
        return _model_path(key) if _modell_da(key) else None
    return zusatz_pfad(key) if key and zusatz_da(key) else None


def installiert(model_id: str) -> bool:
    return _server_exe() is not None and _modell_da(model_id)


def laufzeit_fehlt() -> bool:
    """Ein Modell liegt bereit, aber die Laufzeit dieser Version fehlt (nach einem Update mit neuem BUILD)."""
    return _server_exe() is None and any(_modell_da(m["id"]) for m in MODELLE)


def nutzbar(stufe: str) -> str | None:
    """Das Modell, mit dem ein Lauf tatsächlich arbeitet: das eingestellte, sonst das nächstkleinere
    heruntergeladene, sonst irgendein heruntergeladenes. Wer ein Modell lädt, will damit arbeiten, auch wenn die
    Einstellung noch auf einem anderen steht."""
    if installiert(stufe):
        return stufe
    ids = [m["id"] for m in MODELLE]
    have = [i for i in ids if installiert(i)]
    if not have:
        return None
    pos = ids.index(stufe) if stufe in ids else len(ids)
    smaller = [i for i in have if ids.index(i) < pos]
    return smaller[-1] if smaller else have[0]


def _laden(url: str, part: Path, have: int, size: int, progress) -> None:
    req = urllib.request.Request(url, headers={"User-Agent": "Tacita"})
    if have and url.startswith("http"):
        req.add_header("Range", f"bytes={have}-")
    try:
        resp = urllib.request.urlopen(req, timeout=60)
    except urllib.error.HTTPError as e:
        if e.code == 416 and have:  # nichts mehr zu holen, die Prüfsumme entscheidet
            return
        raise
    with resp:
        if have and getattr(resp, "status", 200) != 206:
            have = 0  # Server kann nicht fortsetzen
        with part.open("ab" if have else "wb") as f:
            done = have
            while chunk := resp.read(1 << 20):
                f.write(chunk)
                done += len(chunk)
                progress(done, size)


def download(url: str, target: Path, sha256: str, size: int, progress) -> None:
    """Lädt mit Fortsetzen nach Abbruch und prüft die Prüfsumme. Falsche Dateien werden gelöscht."""
    target.parent.mkdir(parents=True, exist_ok=True)
    part = target.with_name(target.name + ".teil")
    have = part.stat().st_size if part.exists() else 0
    if have != size:  # schon ganz da (Abbruch vor dem Umbenennen): nur noch prüfen
        _laden(url, part, have, size, progress)
    h = hashlib.sha256()
    with part.open("rb") as f:
        while chunk := f.read(1 << 22):
            h.update(chunk)
    if h.hexdigest() != sha256:
        part.unlink(missing_ok=True)
        raise LlmInstallError(f"Prüfsumme von {target.name} stimmt nicht, Datei verworfen")
    part.replace(target)


def laufzeit_nachholen(gpu: bool, progress) -> None:
    """llama-server dieser Version laden und ältere Fassungen wegräumen. progress(text, erledigt, gesamt)."""
    root = datenordner()
    if _server_exe() is None:
        name = laufzeit_name(gpu=gpu)
        meta = LAUFZEITEN[name]
        archive = root / "downloads" / name
        download(_GH + name, archive, meta["sha256"], meta["size"],
                 lambda d, t: progress("Laufzeit", d, t))
        dest = root / "laufzeit" / BUILD
        dest.mkdir(parents=True, exist_ok=True)
        if name.endswith(".zip"):
            with zipfile.ZipFile(archive) as z:
                z.extractall(dest)
        else:
            with tarfile.open(archive) as t:
                t.extractall(dest, filter="data")
        archive.unlink(missing_ok=True)
        exe = _server_exe()
        if exe is None:
            raise LlmInstallError("llama-server fehlt im Archiv")
        exe.chmod(exe.stat().st_mode | 0o111)
    for old in (root / "laufzeit").iterdir():
        if old.is_dir() and old.name != BUILD and old.name.startswith("b"):
            shutil.rmtree(old, ignore_errors=True)


def install(model_id: str, gpu: bool, progress) -> None:
    """Laufzeit (falls nötig) und Modell laden. progress(text, erledigt, gesamt)."""
    if model_id in ZUSATZ:
        laufzeit_nachholen(gpu, progress)
        z, path = ZUSATZ[model_id], zusatz_pfad(model_id)
        if not _datei_ok(path, z["sha256"]):
            url = f"https://huggingface.co/{z['repo']}/resolve/{z['revision']}/{z['file']}"
            download(url, path, z["sha256"], z["size"], lambda d, t: progress("Zusatz", d, t))
            path.with_name(path.name + ".ok").write_text(z["sha256"])
        return
    if model_id not in _BY_ID:
        raise LlmInstallError(f"Unbekanntes Modell: {model_id}")
    laufzeit_nachholen(gpu, progress)
    m = _BY_ID[model_id]
    done = 0
    for path, f in zip(dateien(model_id), m["files"]):
        if not _datei_ok(path, f["sha256"]):
            url = f"https://huggingface.co/{m['repo']}/resolve/{m['revision']}/{f['file']}"
            download(url, path, f["sha256"], f["size"],
                     lambda d, t, base=done: progress(m["name"], base + d, m["size"]))
            path.with_name(path.name + ".ok").write_text(f["sha256"])
        done += f["size"]


def entfernen(model_id: str) -> None:
    for p in dateien(model_id):
        for f in (p, p.with_name(p.name + ".ok"), p.with_name(p.name + ".teil")):
            f.unlink(missing_ok=True)


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def gb(model_id: str) -> float:
    """Dateigröße des Modells in GB, ungefähr der Bedarf an Grafikspeicher."""
    return next((m["size"] for m in MODELLE if m["id"] == model_id), 0) / 1e9


def plaetze(model_id: str, hw=None) -> int:
    """Anfrage-Plätze des Servers. Zwei, wenn der Grafikspeicher für einen zweiten Kontext reicht: dann rechnet die
    Karte zwei Seiten zugleich, und eine Korrektur hält die nächste Seite nicht auf."""
    vram = _karte(hw if hw is not None else _hardware())[1]
    return 2 if vram - GPU_RESERVE_GB >= _need_gb(_BY_ID[model_id]) + KONTEXT_GB else 1


def server_args(model: Path, port: int, threads: int | None, full_gpu: bool = True, slots: int = 1,
                experten_ram: bool = False, n_cpu_moe: int | None = None, mmproj: Path | None = None,
                entwurf: Path | None = None) -> list[str]:
    """Erster Versuch: alle Schichten auf die GPU, 4096 Token (eine Seite plus Anweisung passt locker). Auf einer
    Quadro T1000 mit 4 GB dauert eine Seite so 16 s statt 2 Minuten. Passt das nicht, teilt --fit selbst auf.
    Kontextspeicher in 8 Bit und ein einziger Anfrage-Platz sparen in beiden Fällen Grafikspeicher."""
    args = ["-m", str(model), "--host", "127.0.0.1", "--port", str(port)]
    # -c ist der Kontext aller Plätze zusammen, jeder Platz bekommt seinen Anteil
    if experten_ram:
        teilen = ["--n-cpu-moe", str(n_cpu_moe)] if n_cpu_moe is not None else ["--cpu-moe"]
        args += ["-ngl", "99", *teilen, "-c", str(KONTEXT_GPU)]
    elif full_gpu:
        args += ["-ngl", "99", "-c", str(KONTEXT_GPU * slots)]
    else:
        args += ["--fit", "on", "-c", str(8192 * slots)]
    if mmproj:
        args += ["--mmproj", str(mmproj)]
    if entwurf:
        args += ["-md", str(entwurf), "-ngld", "99", "--spec-draft-n-max", "16", "--spec-draft-n-min", "1"]
    args += ["-np", str(slots), "-ctk", "q8_0", "-ctv", "q8_0", "-fa", "on", "--reasoning-budget", "0", "--offline"]
    if threads:
        args += ["--threads", str(threads)]
    return args


KONTEXT_GPU = 4096
# Höchstens so viele Zeichen Text je Anfrage, damit Anweisung, Text und Antwort in KONTEXT_GPU passen
MAX_ZEICHEN = 6000


_LAUFEND: set = set()  # alle gestarteten Server-Prozesse, damit beim Beenden keiner übrig bleibt


def stop_all():
    for proc in list(_LAUFEND):
        if proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                proc.kill()
        _LAUFEND.discard(proc)


class Server:
    """Startet llama-server für die Dauer eines Laufs: `with Server("gemma4-12b") as url: ...`"""

    def __init__(self, model_id: str, threads: int | None = None, auslagern: bool = False, fein: bool = False,
                 sehen: bool = False, entwurf: bool = False):
        if not installiert(model_id):
            raise LlmInstallError(f"Sprachmodell {model_id} ist nicht installiert")
        self.model_id = model_id
        self.threads = threads
        self.auslagern = auslagern
        self.fein = fein
        self.mmproj = sehen_pfad(model_id) if sehen else None
        self.entwurf = entwurf_pfad(model_id) if entwurf else None
        self.proc: subprocess.Popen | None = None
        self.closed = False  # Anhalten während des Starts: der Server darf danach nicht weiterlaufen

    def __enter__(self) -> str:
        if self.entwurf:
            try:
                return self._platziert()
            except LlmInstallError:
                if self.closed:
                    raise
                self.__exit__(None, None, None)
                self.closed = False
                self.entwurf = None  # Entwurfsmodell passt nicht zur Laufzeit oder in den Speicher: ohne weiter
        return self._platziert()

    def _platziert(self) -> str:
        try:
            if self.auslagern and self.model_id in _MOE and plaetze(self.model_id) == 1 and not self._passt():
                return self._start(full_gpu=False, experten_ram=True)
            return self._start(full_gpu=True)
        except LlmInstallError:
            if self.closed:
                raise
            self.__exit__(None, None, None)
            self.closed = False
            return self._start(full_gpu=False)  # Grafikspeicher reicht nicht: GPU und CPU teilen

    def _passt(self) -> bool:
        return _karte(_hardware())[1] - GPU_RESERVE_GB >= _need_gb(_BY_ID[self.model_id])

    def _n_cpu_moe(self) -> int | None:
        if not self.fein:
            return None
        bloecke = gguf_bloecke(_model_path(self.model_id))
        return n_cpu_moe(_BY_ID[self.model_id], _karte(_hardware())[1], bloecke) if bloecke else None

    def _start(self, full_gpu: bool, experten_ram: bool = False) -> str:
        exe = _server_exe()
        port = _free_port()
        args = [str(exe)] + server_args(_model_path(self.model_id), port, self.threads, full_gpu,
                                        plaetze(self.model_id) if full_gpu else 1, experten_ram,
                                        self._n_cpu_moe() if experten_ram else None, self.mmproj, self.entwurf)
        env = dict(os.environ)
        if os.name != "nt":
            env["LD_LIBRARY_PATH"] = f"{exe.parent}:{env.get('LD_LIBRARY_PATH', '')}"
        flags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
        self.proc = subprocess.Popen(args, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, env=env,
                                     creationflags=flags, shell=str(exe).endswith(".cmd"))
        _LAUFEND.add(self.proc)
        if self.closed:
            self.__exit__(None, None, None)
            raise LlmInstallError("Start abgebrochen")
        url = f"http://127.0.0.1:{port}"
        deadline = time.time() + 600  # große Modelle brauchen zum Laden eine Weile
        while time.time() < deadline:
            if self.closed:
                raise LlmInstallError("Start abgebrochen")
            if self.proc.poll() is not None:
                raise LlmInstallError("Sprachmodell-Server ist beim Start abgestürzt")
            try:
                with urllib.request.urlopen(url + "/health", timeout=2) as r:
                    if r.status == 200:
                        return url
            except Exception:
                time.sleep(0.5)
        self.__exit__(None, None, None)
        raise LlmInstallError("Sprachmodell-Server antwortet nicht")

    def __exit__(self, *exc):
        self.closed = True
        if self.proc and self.proc.poll() is None:
            self.proc.terminate()
            try:
                self.proc.wait(timeout=20)
            except subprocess.TimeoutExpired:
                self.proc.kill()
        _LAUFEND.discard(self.proc)


def main(argv=None):
    """`python -m tacita.llm_runtime <modell>`: Installation als eigener Prozess, Fortschritt als JSON-Zeilen."""
    argv = argv if argv is not None else sys.argv[1:]
    from .hardware import _gpus
    model = argv[0]
    last = [0.0]

    def progress(what, done, total):
        now = time.time()
        if now - last[0] > 0.5 or done >= total:
            last[0] = now
            print(json.dumps({"was": what, "erledigt": done, "gesamt": total}), flush=True)

    try:
        install(model, gpu=bool(_gpus()), progress=progress)
    except Exception as e:
        print(json.dumps({"fehler": str(e)}), flush=True)
        sys.exit(1)
    shutil.rmtree(datenordner() / "downloads", ignore_errors=True)
    print(json.dumps({"fertig": model}), flush=True)


if __name__ == "__main__":
    main()
