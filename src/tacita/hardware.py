"""Hardware erkennen und daraus Einstellungen für Leistung, Ausgewogenheit oder Energiesparen vorschlagen."""
from __future__ import annotations

import json
import os
import platform
import shutil
import subprocess
import urllib.request
from dataclasses import asdict, dataclass, field

import psutil

# Auswahl für die App. Nur Modelle, die mit der GLiNER-Bibliothek laufen und Deutsch können, stehen vorn.
KI_MODELLE = [
    {"id": "urchade/gliner_multi_pii-v1", "name": "GLiNER Multi PII", "size_mb": 1160,
     "languages": "Deutsch, Englisch und 4 weitere", "min_ram_gb": 6,
     "note": "Standard. Gemessen an deutschen und englischen Arztbriefen"},
    {"id": "E3-JSI/gliner-multi-pii-domains-v1", "name": "GLiNER Multi PII Domains", "size_mb": 2310,
     "languages": "Deutsch, Englisch und 7 weitere", "min_ram_gb": 12,
     "note": "Größer, mit Gesundheitsdaten trainiert. In unseren Tests fand Tacita damit weniger (Deutsch 94,7 % "
             "statt 99,5 %)"},
    {"id": "knowledgator/gliner-pii-edge-v1.0", "name": "GLiNER PII Edge", "size_mb": 500,
     "languages": "nur Englisch", "min_ram_gb": 4,
     "note": "Sehr klein und sparsam, für rein englische Bestände"},
]
STANDARD_MODELL = KI_MODELLE[0]["id"]
ZWEITMODELL = {"id": "LukasKunhardt/german-clinical-deid-base", "name": "German Clinical De-ID", "size_mb": 440,
               "languages": "Deutsch", "min_ram_gb": 4,
               "note": "Zweiter Detektor, auf deutsche Klinikbriefe trainiert"}


# Regler »Schnell oder gründlich« für die KI-Erkennung. Nur gemessene Stufen: weitere Modelle kommen erst dazu,
# wenn sie auf SPARCLING-DE nachweislich mehr finden.
KI_STUFEN = [
    {"id": "schnell", "name": "Ein KI-Modell (GLiNER)",
     "beschreibung": "Schneller, findet etwas weniger",
     "modelle": [STANDARD_MODELL],
     "options": {"ki_modell": STANDARD_MODELL, "ki_zweitmodell": ""}},
    {"id": "gruendlich", "name": "Zwei KI-Modelle (GLiNER und Klinik-Sprachmodell)",
     "beschreibung": "Das zweite ist auf deutsche Klinikbriefe trainiert. Findet mehr, braucht länger",
     "modelle": [STANDARD_MODELL, ZWEITMODELL["id"]],
     "options": {"ki_modell": STANDARD_MODELL, "ki_zweitmodell": ZWEITMODELL["id"]}},
]


def ki_stufe(options: dict) -> str:
    """Welche Stufe passt zu den Einstellungen? Leer bei eigener Auswahl (z. B. per einstellungen.yaml)."""
    for st in KI_STUFEN:
        if all((options.get(k) or "") == v for k, v in st["options"].items()):
            return st["id"]
    return ""


GB_PRO_PROZESS = 0.6  # Seite bei 300 dpi rendern plus Tesseract
GB_GRUNDLAST = 3.0  # System, Engine, KI-Modell


@dataclass
class Hardware:
    cpu_name: str
    cores_logical: int
    cores_physical: int
    ram_gb: float
    gpus: list[dict] = field(default_factory=list)
    battery: bool = False
    on_battery: bool = False
    ollama: bool = False
    ollama_models: list[str] = field(default_factory=list)

    @property
    def vram_gb(self) -> float:
        return max((g.get("vram_gb") or 0 for g in self.gpus), default=0.0)

    def summary(self) -> str:
        parts = [f"{self.cores_logical} Kerne", f"{self.ram_gb:.0f} GB Arbeitsspeicher"]
        for g in self.gpus:
            parts.append(f"{g['name']} ({g['vram_gb']:.0f} GB)" if g.get("vram_gb") else g["name"])
        if self.battery:
            parts.append("Akku" if self.on_battery else "Netzbetrieb")
        return " · ".join(parts)


def _run(cmd: list[str], timeout: float = 5) -> str:
    try:
        flags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
        return subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, creationflags=flags).stdout
    except (OSError, subprocess.SubprocessError):
        return ""


def _gpus() -> list[dict]:
    gpus = []
    if shutil.which("nvidia-smi"):
        for line in _run(["nvidia-smi", "--query-gpu=name,memory.total", "--format=csv,noheader,nounits"]).splitlines():
            name, _, mem = line.rpartition(",")
            if name.strip():
                gpus.append({"name": name.strip(), "vram_gb": round(float(mem) / 1024, 1) if mem.strip() else 0.0})
    if not gpus and os.name == "nt":
        # AMD, Intel: Win32_VideoController.AdapterRAM endet bei 4 GB, der Treiber trägt den echten Wert
        # als 64-Bit-Zahl in die Registry ein
        out = _run(["powershell", "-NoProfile", "-Command", _ADAPTERS_PS])
        gpus = _parse_adapters(out)
    return gpus


_ADAPTERS_PS = (
    "Get-ItemProperty 'HKLM:\\SYSTEM\\CurrentControlSet\\Control\\Class\\"
    "{4d36e968-e325-11ce-bfc1-08002be10318}\\0*' -ErrorAction SilentlyContinue | "
    "ForEach-Object { \"$($_.DriverDesc)|$($_.'HardwareInformation.qwMemorySize')\" }"
)


def _parse_adapters(out: str) -> list[dict]:
    """Zeilen »Name|Bytes« aus der Registry, ohne Microsofts Basisadapter und doppelte Einträge."""
    gpus, seen = [], set()
    for line in out.splitlines():
        name, _, mem = line.strip().partition("|")
        name = name.strip()
        if not name or "basic" in name.lower() or name in seen:
            continue
        seen.add(name)
        try:
            gb = round(int(mem) / 1024 ** 3, 1)
        except ValueError:
            gb = 0.0
        gpus.append({"name": name, "vram_gb": gb})
    return gpus


def _cpu_name() -> str:
    if os.name == "nt":
        return platform.processor() or "Prozessor"
    try:
        with open("/proc/cpuinfo", encoding="utf-8") as f:
            for line in f:
                if line.startswith("model name"):
                    return line.split(":", 1)[1].strip()
    except OSError:
        pass
    return platform.processor() or "Prozessor"


def ollama_models(url: str) -> list[str] | None:
    """Installierte Modelle eines lokalen Ollama, None wenn keins läuft."""
    try:
        with urllib.request.urlopen(url.rstrip("/") + "/api/tags", timeout=2) as resp:
            return [m["name"] for m in json.loads(resp.read()).get("models", [])]
    except Exception:
        return None


def detect(ollama_url: str = "http://127.0.0.1:11434") -> Hardware:
    bat = psutil.sensors_battery() if hasattr(psutil, "sensors_battery") else None
    models = ollama_models(ollama_url)
    return Hardware(
        cpu_name=_cpu_name(),
        cores_logical=psutil.cpu_count() or 1,
        cores_physical=psutil.cpu_count(logical=False) or psutil.cpu_count() or 1,
        ram_gb=round(psutil.virtual_memory().total / 2**30, 1),
        gpus=_gpus(),
        battery=bat is not None,
        on_battery=bool(bat is not None and not bat.power_plugged),
        ollama=models is not None,
        ollama_models=models or [],
    )


def _workers(hw: Hardware, share: float) -> int:
    by_ram = max(1, int((hw.ram_gb - GB_GRUNDLAST) / GB_PRO_PROZESS))
    wanted = hw.cores_logical - 1 if share >= 1 else int(hw.cores_logical * share)
    return max(1, min(wanted, by_ram))


def _language_model(hw: Hardware, level: str) -> tuple[str | None, list[str]]:
    """Stufe der eingebauten Modellleiter für ein Profil. Zweiter Wert: Hinweise (z. B. noch nicht installiert)."""
    from . import llm_runtime as rt
    best = rt.empfehlung(hw)
    if best is None or level == "sparsam":
        return None, []
    ids = [m["id"] for m in rt.MODELLE]
    choice = best
    if level == "ausgewogen":  # eine Stufe kleiner, die ebenfalls zügig läuft
        ok = [s["id"] for s in rt.stufen(hw) if s["tempo"] == "schnell"]
        smaller = [i for i in ok if ids.index(i) < ids.index(best)]
        choice = smaller[-1] if smaller else best
    name = next(m["name"] for m in rt.MODELLE if m["id"] == choice)
    if rt.installiert(choice):
        return ("auto" if choice == best else choice), []
    return None, [f"Mit Sprachmodell {name} noch gründlicher (in den Einstellungen per Klick installierbar)"]


def suggest(hw: Hardware) -> dict:
    big_model_ok = hw.ram_gb >= 16
    profiles = []
    for name, title, share, vram_cap, desc in (
        ("leistung", "Maximale Leistung", 1.0, 99.0,
         "Am schnellsten, braucht am meisten Strom."),
        ("ausgewogen", "Ausgewogen", 0.5, 12.0,
         "Der Rechner bleibt nebenher gut benutzbar."),
        ("sparsam", "Energiesparend", 0.25, 0.0,
         "Gut für Akkubetrieb oder Läufe über Nacht."),
    ):
        llm, hints = _language_model(hw, name)
        options = {
            "prozesse": _workers(hw, share),
            "ki_erkennung": True,
            "ki_modell": STANDARD_MODELL,
            "pruefung": "voll",
            "sprachmodell.aktiv": llm is not None,
        }
        if llm:
            options["sprachmodell.quelle"] = "tacita"
            options["sprachmodell.stufe"] = llm
        if name == "leistung" and not big_model_ok:
            hints.append("Für das größere KI-Modell fehlt Arbeitsspeicher (ab 16 GB)")
        profiles.append({"name": name, "title": title, "description": desc, "options": options, "hints": hints})
    if hw.on_battery:
        recommended = "sparsam"
    elif hw.battery:
        recommended = "ausgewogen"  # Laptop am Netz: Lüfter und Wärme im Blick
    else:
        recommended = "leistung"
    return {"hardware": {**asdict(hw), "summary": hw.summary()}, "profiles": profiles, "recommended": recommended}


def installed_models() -> set[str]:
    try:
        from huggingface_hub import scan_cache_dir
        return {r.repo_id for r in scan_cache_dir().repos if r.repo_type == "model"}
    except Exception:
        return set()
