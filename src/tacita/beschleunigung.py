"""KI-Modelle (GLiNER, Klinik-Modell) auf der Grafikkarte.

Mitgeliefert ist torch für den Prozessor. Mit einer NVIDIA-Karte lässt sich per Klick die CUDA-Fassung derselben
torch-Version nachinstallieren (rund 2 GB). Ob die KI dann wirklich auf die Karte geht, entscheidet choose_device:
das Sprachmodell hat Vorrang, denn es profitiert am meisten. Auf einer T1000 (4 GB) mit Vollprüfung bleibt die KI
deshalb auf dem Prozessor, im Turbo darf sie auf die Karte."""
from __future__ import annotations

import json
import subprocess
import sys

CUDA = "cu132"  # passt zu Treibern ab CUDA 13.2, Turing (T1000, RTX 20xx) und neuer
GB_KI = 2.0  # GLiNER und Klinik-Modell samt Arbeitsspeicher auf der Karte
RESERVE_GB = 0.8  # Treiber, Bildschirm, Puffer


def choose_device(enabled: bool, cuda: bool, total_gb: float, llm_gb: float) -> str:
    """llm_gb: Grafikspeicher, den ein gleichzeitig laufendes Sprachmodell braucht (0, wenn keins läuft)."""
    if not enabled or not cuda:
        return "cpu"
    return "cuda" if total_gb >= GB_KI + llm_gb + RESERVE_GB else "cpu"


def nvidia_gb() -> float:
    """Grafikspeicher der größten NVIDIA-Karte per nvidia-smi. Ohne torch, damit kein CUDA-Kontext entsteht."""
    from .hardware import _gpus
    return max((g["vram_gb"] for g in _gpus() if "nvidia" in g["name"].lower() or g["vram_gb"]), default=0.0)


def ki_device(settings) -> str:
    if not settings.opt("ki_gpu"):
        return "cpu"
    total = nvidia_gb()
    if not total:
        return "cpu"
    try:
        import torch
        cuda = torch.version.cuda is not None and torch.cuda.is_available()
    except Exception:
        return "cpu"
    llm = settings.opt("sprachmodell") or {}
    llm_gb = 0.0
    if llm.get("aktiv") and llm.get("quelle", "tacita") == "tacita":
        from . import llm_runtime
        llm_gb = llm_runtime.gb(llm.get("stufe") or "qwen3-4b") + 0.6  # Modell plus Kontextspeicher
    return choose_device(True, cuda, total, llm_gb)


def status() -> dict:
    """Für die App: ist die CUDA-Fassung installiert? Liest nur die Paket-Metadaten. torch wird bewusst nicht
    geladen: Windows sperrt geladene DLLs, pip könnte torch sonst nicht mehr ersetzen."""
    from importlib.metadata import PackageNotFoundError, version
    try:
        v = version("torch")
    except PackageNotFoundError:
        return {"paket": False, "version": "", "karte": False}
    paket = "+cu" in v
    return {"paket": paket, "version": v, "karte": paket and nvidia_gb() > 0}


def pip_command(python: str, current: str, variant: str) -> list[str]:
    base = current.split("+")[0]
    # Die eigene Laufzeit (python-build-standalone) ist als EXTERNALLY-MANAGED markiert, pip verweigert sonst (PEP 668)
    return [python, "-m", "pip", "install", "--disable-pip-version-check", "--progress-bar", "off",
            "--break-system-packages", f"torch=={base}+{variant}", "--index-url", f"https://download.pytorch.org/whl/{variant}"]


def main(argv=None):
    """`python -m tacita.beschleunigung install|remove`: eigener Prozess ohne Netzsperre, JSON-Zeilen."""
    argv = argv if argv is not None else sys.argv[1:]
    from importlib.metadata import version
    variant = CUDA if argv and argv[0] == "install" else "cpu"

    def say(**kw):
        print(json.dumps(kw, ensure_ascii=False), flush=True)
    subprocess.run([sys.executable, "-m", "ensurepip", "--upgrade"], capture_output=True)
    proc = subprocess.Popen(pip_command(sys.executable, version("torch"), variant), text=True,
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    last = ""
    for line in proc.stdout:
        line = line.strip()
        if line.startswith(("Downloading", "Collecting", "Installing", "Successfully")):
            say(was=line[:120])
        last = line or last
    code = proc.wait()
    if code:
        say(fehler=last[-300:])
    sys.exit(code)


if __name__ == "__main__":
    main()
