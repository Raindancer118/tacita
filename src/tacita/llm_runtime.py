"""Eingebautes Sprachmodell: llama.cpp-Server plus GGUF-Modell, auf Klick installiert, nur auf 127.0.0.1.

Versionen und Prüfsummen sind fest eingetragen: eine manipulierte Datei wird nicht gestartet.
Die Modelle sind nach Stärke geordnet (schnell -> gründlich). Größere Modelle finden laut DeidSharp
(arXiv 2611.12709) mehr: Gemma 4B/12B/26B 88,6/93,4/96,8 % Recall allein, im Ensemble entsprechend mehr.
"""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import socket
import subprocess
import sys
import tarfile
import time
import urllib.request
import zipfile
from pathlib import Path

BUILD = "b12845"
_GH = f"https://github.com/ggml-org/llama.cpp/releases/download/{BUILD}/"
LAUFZEITEN = {
    f"llama-{BUILD}-bin-win-vulkan-x64.zip":
        {"sha256": "b285c881a21883a3aa61687c2b09046c54dfd423137f35b2cca651936c422693", "size": 39399649},
    f"llama-{BUILD}-bin-win-cpu-x64.zip":
        {"sha256": "0e6d18f59279131ba101d7ec8d6000cdf7bd8700a448874659a1808ed0b9c6a0", "size": 25413690},
    f"llama-{BUILD}-bin-ubuntu-vulkan-x64.tar.gz":
        {"sha256": "ac8bd88c03ee9b7507ac63132d95919b2ab6b7fb76a7f861404c95c74912018c", "size": 37393784},
    f"llama-{BUILD}-bin-ubuntu-x64.tar.gz":
        {"sha256": "aa5efce2c045895d4df5ce053874aaffe2e3bbba93e75d0f8ba4306b87fcaffe", "size": 23590777},
}

# aktiv = Milliarden Parameter, die pro Token rechnen (bestimmt das Tempo), gesamt = Speicherbedarf
MODELLE = [
    {"id": "qwen3-4b", "name": "Qwen3 4B", "repo": "Qwen/Qwen3-4B-GGUF",
     "revision": "bc640142c66e1fdd12af0bd68f40445458f3869b", "file": "Qwen3-4B-Q4_K_M.gguf",
     "size": 2497280256, "sha256": "7485fe6f11af29433bc51cab58009521f205840f5b4ae3a32fa7f92e8534fdf5",
     "aktiv": 4, "lizenz": "Apache 2.0"},
    {"id": "gemma4-e4b", "name": "Gemma 4 E4B", "repo": "google/gemma-4-E4B-it-qat-q4_0-gguf",
     "revision": "4b4a2c1d584be7264f87aac328a1bc739ce81b6c", "file": "gemma-4-E4B_q4_0-it.gguf",
     "size": 5154941280, "sha256": "676c35070db6dbe52f93e9c864ee0fba4eddea94b9c875d9cb10daff453fbaee",
     "aktiv": 4, "lizenz": "Apache 2.0"},
    {"id": "qwen3-8b", "name": "Qwen3 8B", "repo": "Qwen/Qwen3-8B-GGUF",
     "revision": "7c41481f57cb95916b40956ab2f0b139b296d974", "file": "Qwen3-8B-Q4_K_M.gguf",
     "size": 5027783488, "sha256": "d98cdcbd03e17ce47681435b5150e34c1417f50b5c0019dd560e4882c5745785",
     "aktiv": 8, "lizenz": "Apache 2.0"},
    {"id": "gemma4-12b", "name": "Gemma 4 12B", "repo": "google/gemma-4-12B-it-qat-q4_0-gguf",
     "revision": "29d097773436b69ff9feafd636ab4cf873786537", "file": "gemma-4-12b-it-qat-q4_0.gguf",
     "size": 6975879296, "sha256": "93567e57a8fe10b23569b9d9ec38cd005deedf71e29477c421a4b83f418a538b",
     "aktiv": 12, "lizenz": "Apache 2.0"},
    {"id": "gemma4-26b", "name": "Gemma 4 26B (MoE)", "repo": "google/gemma-4-26B-A4B-it-qat-q4_0-gguf",
     "revision": "d1c082be9cf3c8a514acf63b8761f4b41935842e", "file": "gemma-4-26B_q4_0-it.gguf",
     "size": 14439363584, "sha256": "3eca3b8f6d7baf218a7dd6bba5fb59a56ee25fe2d567b6f5f589b4f697eca51d",
     "aktiv": 4, "lizenz": "Apache 2.0"},
    {"id": "gemma4-31b", "name": "Gemma 4 31B", "repo": "google/gemma-4-31B-it-qat-q4_0-gguf",
     "revision": "59dde24573e7e61570dba08b18a2e1fe246955ed", "file": "gemma-4-31B_q4_0-it.gguf",
     "size": 17651001568, "sha256": "179cfb99212709597eae5929112cfca677e1bbf566178b479ae1da0c4772874b",
     "aktiv": 31, "lizenz": "Apache 2.0"},
]
_BY_ID = {m["id"]: m for m in MODELLE}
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


def stufen(hw) -> list[dict]:
    """Jede Modellstufe mit: passt sie auf diesen Rechner, und wie schnell läuft sie ungefähr?"""
    out = []
    for m in MODELLE:
        need = _need_gb(m)
        on_gpu = hw.vram_gb - GPU_RESERVE_GB >= need
        in_ram = hw.ram_gb - RESERVE_GB >= need
        if on_gpu:
            tempo = "schnell"
        elif in_ram:
            # Gemessen auf einem 16-Thread-Laptop: Qwen3 4B auf der CPU braucht rund 4 Minuten pro Brief.
            # MoE (wenige aktive Parameter) hilft, bleibt aber langsam.
            tempo = "langsam" if m["aktiv"] <= 4 else "sehr langsam"
        else:
            tempo = None
        out.append({**{k: m[k] for k in ("id", "name", "size", "aktiv", "lizenz")}, "passt": tempo is not None,
                    "tempo": tempo, "gb": round(m["size"] / 1e9, 1), "installiert": installiert(m["id"])})
    return out


def empfehlung(hw) -> str | None:
    """Stärkstes Modell, das ganz auf die Grafikkarte passt. Auf der CPU ist ein Sprachmodell für große
    Bestände zu langsam, dann keine Empfehlung."""
    ok = [s for s in stufen(hw) if s["tempo"] == "schnell"]
    return ok[-1]["id"] if ok else None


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


def _model_path(model_id: str) -> Path:
    return datenordner() / "modelle" / _BY_ID[model_id]["file"]


def installiert(model_id: str) -> bool:
    p = _model_path(model_id)
    ok = p.with_name(p.name + ".ok")
    return _server_exe() is not None and p.exists() and ok.exists() and \
        ok.read_text().strip() == _BY_ID[model_id]["sha256"]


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


def download(url: str, target: Path, sha256: str, size: int, progress) -> None:
    """Lädt mit Fortsetzen nach Abbruch und prüft die Prüfsumme. Falsche Dateien werden gelöscht."""
    target.parent.mkdir(parents=True, exist_ok=True)
    part = target.with_name(target.name + ".teil")
    have = part.stat().st_size if part.exists() else 0
    req = urllib.request.Request(url, headers={"User-Agent": "Tacita"})
    if have and url.startswith("http"):
        req.add_header("Range", f"bytes={have}-")
    with urllib.request.urlopen(req, timeout=60) as resp:
        if have and getattr(resp, "status", 200) != 206:
            have = 0  # Server kann nicht fortsetzen
        with part.open("ab" if have else "wb") as f:
            done = have
            while chunk := resp.read(1 << 20):
                f.write(chunk)
                done += len(chunk)
                progress(done, size)
    h = hashlib.sha256()
    with part.open("rb") as f:
        while chunk := f.read(1 << 22):
            h.update(chunk)
    if h.hexdigest() != sha256:
        part.unlink(missing_ok=True)
        raise LlmInstallError(f"Prüfsumme von {target.name} stimmt nicht, Datei verworfen")
    part.replace(target)


def install(model_id: str, gpu: bool, progress) -> None:
    """Laufzeit (falls nötig) und Modell laden. progress(text, erledigt, gesamt)."""
    if model_id not in _BY_ID:
        raise LlmInstallError(f"Unbekanntes Modell: {model_id}")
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
    m = _BY_ID[model_id]
    if not installiert(model_id):
        url = f"https://huggingface.co/{m['repo']}/resolve/{m['revision']}/{m['file']}"
        path = _model_path(model_id)
        download(url, path, m["sha256"], m["size"], lambda d, t: progress(m["name"], d, t))
        path.with_name(path.name + ".ok").write_text(m["sha256"])


def entfernen(model_id: str) -> None:
    p = _model_path(model_id)
    for f in (p, p.with_name(p.name + ".ok"), p.with_name(p.name + ".teil")):
        f.unlink(missing_ok=True)


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def gb(model_id: str) -> float:
    """Dateigröße des Modells in GB, ungefähr der Bedarf an Grafikspeicher."""
    return next((m["size"] for m in MODELLE if m["id"] == model_id), 0) / 1e9


def server_args(model: Path, port: int, threads: int | None, full_gpu: bool = True) -> list[str]:
    """Erster Versuch: alle Schichten auf die GPU, 4096 Token (eine Seite plus Anweisung passt locker). Auf einer
    Quadro T1000 mit 4 GB dauert eine Seite so 16 s statt 2 Minuten. Passt das nicht, teilt --fit selbst auf.
    Kontextspeicher in 8 Bit und ein einziger Anfrage-Platz sparen in beiden Fällen Grafikspeicher."""
    args = ["-m", str(model), "--host", "127.0.0.1", "--port", str(port)]
    args += ["-ngl", "99", "-c", str(KONTEXT_GPU)] if full_gpu else ["--fit", "on", "-c", "8192"]
    args += ["-np", "1", "-ctk", "q8_0", "-ctv", "q8_0", "-fa", "on", "--reasoning-budget", "0", "--offline"]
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

    def __init__(self, model_id: str, threads: int | None = None):
        if not installiert(model_id):
            raise LlmInstallError(f"Sprachmodell {model_id} ist nicht installiert")
        self.model_id = model_id
        self.threads = threads
        self.proc: subprocess.Popen | None = None
        self.closed = False  # Anhalten während des Starts: der Server darf danach nicht weiterlaufen

    def __enter__(self) -> str:
        try:
            return self._start(full_gpu=True)
        except LlmInstallError:
            if self.closed:
                raise
            self.__exit__(None, None, None)
            self.closed = False
            return self._start(full_gpu=False)  # Grafikspeicher reicht nicht: GPU und CPU teilen

    def _start(self, full_gpu: bool) -> str:
        exe = _server_exe()
        port = _free_port()
        args = [str(exe)] + server_args(_model_path(self.model_id), port, self.threads, full_gpu)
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
