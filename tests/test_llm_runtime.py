import json
import stat
import sys
from pathlib import Path

import pytest

from tacita import llm_runtime as rt
from tacita.hardware import Hardware


def hw(**kw):
    base = dict(cpu_name="x", cores_logical=16, cores_physical=8, ram_gb=32.0, gpus=[], battery=False,
                on_battery=False, ollama=False, ollama_models=[])
    base.update(kw)
    return Hardware(**base)


def test_catalog_is_pinned_and_explained():
    ids = [m["id"] for m in rt.MODELLE]
    assert ids[0] == "qwen3-4b"
    assert {"qwen3.8-27b", "qwen3.8-27b-q8", "qwen4-35b-a3b", "mistral-small-4", "qwen3.5-122b"} <= set(ids)
    sizes = [m["size"] for m in rt.MODELLE]
    assert sizes == sorted(sizes), "die Liste zeigt die Modelle nach Größe"
    for m in rt.MODELLE:
        assert len(m["revision"]) == 40 and m["size"] > 10**9 and m["lizenz"] == "Apache 2.0"
        assert m["warum"].endswith(".") and len(m["warum"]) < 200, m["id"]
        assert m["files"] and all(len(f["sha256"]) == 64 for f in m["files"])
        assert m["size"] == sum(f["size"] for f in m["files"])
    assert all(len(v["sha256"]) == 64 for v in rt.LAUFZEITEN.values())


def test_steps_follow_hardware():
    assert not any(s["passt"] for s in rt.stufen(hw(ram_gb=8.0))), "8 GB RAM ohne GPU: kein Platz"
    small = rt.stufen(hw(ram_gb=12.0))
    assert [s["id"] for s in small if s["passt"]] == ["qwen3-4b", "qwen3-8b", "gemma4-e4b", "qwen3.5-9b"]
    laptop = rt.stufen(hw(ram_gb=31.0, gpus=[{"name": "Quadro T1000", "vram_gb": 4.0}]))
    ids = {s["id"]: s for s in laptop}
    assert ids["gemma4-26b"]["passt"] and ids["gemma4-26b"]["tempo"] == "langsam"
    assert ids["qwen3-4b"]["tempo"] == "langsam", "4 GB Grafikspeicher reichen nicht mit Reserve"
    assert not ids["qwen3.5-122b"]["passt"]
    big = rt.stufen(hw(ram_gb=64.0, gpus=[{"name": "RTX 4090", "vram_gb": 24.0}]))
    fast = {s["id"] for s in big if s["tempo"] == "schnell"}
    assert "qwen3.8-27b" in fast and "qwen3.8-27b-q8" not in fast
    assert all(s["warum"] for s in big)


def test_recommendation_prefers_proven_german():
    assert rt.empfehlung(hw(ram_gb=8.0)) is None, "ohne Reserve kein Sprachmodell empfehlen"
    assert rt.empfehlung(hw(ram_gb=31.0, gpus=[{"name": "T1000", "vram_gb": 4.0}])) is None, "auf der CPU zu langsam"
    assert rt.empfehlung(hw(ram_gb=16.0, gpus=[{"name": "RTX 3060", "vram_gb": 12.0}])) == "gemma4-12b"
    assert rt.empfehlung(hw(ram_gb=32.0, gpus=[{"name": "RTX 4070 Ti", "vram_gb": 16.0}])) == "mistral-small-3.2"
    assert rt.empfehlung(hw(ram_gb=64.0, gpus=[{"name": "RTX 4090", "vram_gb": 24.0}])) == "qwen3.8-27b"
    assert rt.empfehlung(hw(ram_gb=64.0, gpus=[{"name": "RTX 5090", "vram_gb": 32.0}])) == "qwen3.8-27b-q8"
    # Größere Modelle sind im Deutschen nicht gemessen: auch auf 96 GB bleibt die belegte Wahl
    assert rt.empfehlung(hw(ram_gb=256.0, gpus=[{"name": "RTX PRO 6000", "vram_gb": 96.0}])) == "qwen3.8-27b-q8"


def test_auto_means_the_recommendation():
    """Ohne eigene Wahl arbeitet Tacita gründlich: mit dem empfohlenen Modell, sonst dem kleinsten."""
    gpu = hw(ram_gb=64.0, gpus=[{"name": "RTX 4090", "vram_gb": 24.0}])
    assert rt.aufgeloest("auto", gpu) == "qwen3.8-27b"
    assert rt.aufgeloest("", gpu) == "qwen3.8-27b"
    assert rt.aufgeloest("gemma4-12b", gpu) == "gemma4-12b"
    assert rt.aufgeloest("auto", hw(ram_gb=16.0)) == "qwen3-4b"


def test_a_model_in_several_files_counts_only_when_complete(tmp_path, monkeypatch):
    monkeypatch.setattr(rt, "datenordner", lambda: tmp_path)
    exe = tmp_path / "laufzeit" / rt.BUILD / "llama-server"
    exe.parent.mkdir(parents=True)
    exe.write_text("")
    paths = rt.dateien("qwen4-35b-a3b")
    m = next(m for m in rt.MODELLE if m["id"] == "qwen4-35b-a3b")
    assert len(paths) == 3 and paths[0].name.endswith("00001-of-00003.gguf")
    assert rt._model_path("qwen4-35b-a3b") == paths[0], "llama-server lädt die übrigen Teile selbst"
    for p, f in zip(paths[:2], m["files"]):
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(b"x")
        p.with_name(p.name + ".ok").write_text(f["sha256"])
    assert not rt.installiert("qwen4-35b-a3b")
    paths[2].write_bytes(b"x")
    paths[2].with_name(paths[2].name + ".ok").write_text(m["files"][2]["sha256"])
    assert rt.installiert("qwen4-35b-a3b")
    rt.entfernen("qwen4-35b-a3b")
    assert not any(p.exists() for p in paths) and not list(paths[0].parent.glob("*.ok"))


def test_an_installed_model_gets_the_new_runtime(tmp_path, monkeypatch):
    """Nach einem Update fehlt die neue Laufzeit, das Modell liegt aber schon da: Tacita holt nur die Laufzeit nach
    und räumt die alte weg, statt das Modell als nicht installiert zu zeigen."""
    monkeypatch.setattr(rt, "datenordner", lambda: tmp_path)
    old = tmp_path / "laufzeit" / "b12845"
    old.mkdir(parents=True)
    (old / "llama-server").write_text("")
    m = rt.MODELLE[0]
    for p, f in zip(rt.dateien(m["id"]), m["files"]):
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(b"x")
        p.with_name(p.name + ".ok").write_text(f["sha256"])
    assert rt.laufzeit_fehlt()
    fetched = []

    def fake_download(url, target, sha256, size, progress):
        fetched.append(url)
        import tarfile, io, zipfile
        target.parent.mkdir(parents=True, exist_ok=True)
        if target.name.endswith(".zip"):
            with zipfile.ZipFile(target, "w") as z:
                z.writestr("llama-server.exe", "")
        else:
            with tarfile.open(target, "w:gz") as t:
                info = tarfile.TarInfo("build/bin/llama-server")
                t.addfile(info, io.BytesIO(b""))
    monkeypatch.setattr(rt, "download", fake_download)
    rt.laufzeit_nachholen(gpu=True, progress=lambda *a: None)
    assert len(fetched) == 1 and rt.BUILD in fetched[0]
    assert rt.installiert(m["id"]) and not rt.laufzeit_fehlt()
    assert not old.exists(), "alte Laufzeit weggeräumt"


def test_runtime_variant():
    assert rt.laufzeit_name(windows=True, gpu=True).endswith("win-vulkan-x64.zip")
    assert rt.laufzeit_name(windows=False, gpu=False).endswith("ubuntu-x64.tar.gz")


def test_download_verifies_checksum(tmp_path, monkeypatch):
    src = tmp_path / "quelle.bin"
    src.write_bytes(b"abc" * 1000)
    import hashlib
    good = hashlib.sha256(src.read_bytes()).hexdigest()
    target = tmp_path / "ziel.bin"
    seen = []
    rt.download(src.as_uri(), target, good, len(src.read_bytes()), lambda d, t: seen.append(d))
    assert target.read_bytes() == src.read_bytes() and seen
    with pytest.raises(rt.LlmInstallError):
        rt.download(src.as_uri(), tmp_path / "x.bin", "0" * 64, 3000, lambda d, t: None)
    assert not (tmp_path / "x.bin").exists(), "manipulierte Datei wird gelöscht"


FAKE_SERVER = """
import json, sys
from http.server import BaseHTTPRequestHandler, HTTPServer
port = int(sys.argv[sys.argv.index("--port") + 1])
class H(BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200); self.end_headers(); self.wfile.write(b'{"status":"ok"}')
    def do_POST(self):
        n = int(self.headers["Content-Length"]); self.rfile.read(n)
        body = json.dumps({"choices": [{"message": {"content": '{"schwaerzen": [{"text": "Kowalczyk", "kategorie": "PERSON"}]}'}}]}).encode()
        self.send_response(200); self.send_header("Content-Length", str(len(body))); self.end_headers(); self.wfile.write(body)
    def log_message(self, *a): pass
HTTPServer(("127.0.0.1", port), H).serve_forever()
"""


def test_server_lifecycle_with_fake_binary(tmp_path, monkeypatch):
    monkeypatch.setattr(rt, "datenordner", lambda: tmp_path)
    runtime = tmp_path / "laufzeit" / rt.BUILD
    runtime.mkdir(parents=True)
    script = runtime / "fake.py"
    script.write_text(FAKE_SERVER)
    exe = runtime / ("llama-server.cmd" if sys.platform == "win32" else "llama-server")
    if sys.platform == "win32":
        exe.write_text(f'@"{sys.executable}" "{script}" %*\n')
    else:
        exe.write_text(f'#!/bin/sh\nexec "{sys.executable}" "{script}" "$@"\n')
        exe.chmod(exe.stat().st_mode | stat.S_IEXEC)
    model = rt.dateien("qwen3-4b")[0]
    model.parent.mkdir(parents=True)
    model.write_bytes(b"gguf")
    (model.parent / (model.name + ".ok")).write_text(rt.MODELLE[0]["files"][0]["sha256"])
    assert rt.installiert("qwen3-4b")
    with rt.Server("qwen3-4b") as url:
        assert url.startswith("http://127.0.0.1:")
        from tacita.llm import Leser
        with Leser(url, "egal") as leser:
            assert leser.lesen("Physiotherapie bei Jens Kowalczyk").result(10) == [("Kowalczyk", "PERSON")]
    assert not rt.installiert("gemma4-31b")


def test_server_closed_during_start_does_not_survive(tmp_path, monkeypatch):
    """Anhalten während das Modell lädt: der Server-Prozess darf nicht als Waise weiterlaufen."""
    import threading
    monkeypatch.setattr(rt, "datenordner", lambda: tmp_path)
    runtime = tmp_path / "laufzeit" / rt.BUILD
    runtime.mkdir(parents=True)
    exe = runtime / ("llama-server.cmd" if sys.platform == "win32" else "llama-server")
    script = runtime / "slow.py"
    script.write_text("import time\ntime.sleep(60)\n")  # antwortet nie auf /health
    if sys.platform == "win32":
        exe.write_text(f'@"{sys.executable}" "{script}" %*\n')
    else:
        exe.write_text(f'#!/bin/sh\nexec "{sys.executable}" "{script}" "$@"\n')
        exe.chmod(exe.stat().st_mode | stat.S_IEXEC)
    model = rt.dateien("qwen3-4b")[0]
    model.parent.mkdir(parents=True)
    model.write_bytes(b"gguf")
    (model.parent / (model.name + ".ok")).write_text(rt.MODELLE[0]["files"][0]["sha256"])
    server = rt.Server("qwen3-4b")
    errors = []
    t = threading.Thread(target=lambda: errors.append(pytest.raises(rt.LlmInstallError, server.__enter__)))
    t.start()
    import time
    for _ in range(50):
        if server.proc is not None:
            break
        time.sleep(0.1)
    server.__exit__(None, None, None)
    t.join(10)
    assert not t.is_alive() and errors
    assert server.proc.poll() is not None


def test_server_args_keep_the_model_on_small_gpus():
    """4 GB Grafikspeicher: 8-Bit-Kontextspeicher und ein einziger Platz, damit das Modell ganz auf die GPU passt."""
    gpu = " ".join(rt.server_args(Path("m.gguf"), 4711, None))
    fit = " ".join(rt.server_args(Path("m.gguf"), 4711, None, full_gpu=False))
    for flag in ("-np 1", "-ctk q8_0", "-ctv q8_0", "-fa on", "--offline", "--host 127.0.0.1", "--port 4711"):
        assert flag in gpu and flag in fit, flag
    assert "-ngl 99" in gpu and "-c 4096" in gpu and "--fit" not in gpu
    assert "--fit on" in fit and "-ngl" not in fit
    assert "--threads" not in gpu
    assert rt.server_args(Path("m.gguf"), 1, 6)[-2:] == ["--threads", "6"]
    two = " ".join(rt.server_args(Path("m.gguf"), 4711, None, slots=2))
    assert "-np 2" in two and "-c 8192" in two, "zwei Plätze teilen sich den Kontext"


def test_a_big_card_gets_two_request_slots():
    small = hw(ram_gb=31.0, gpus=[{"name": "Quadro T1000", "vram_gb": 4.0}])
    big = hw(ram_gb=64.0, gpus=[{"name": "RTX 4090", "vram_gb": 24.0}])
    assert rt.plaetze("qwen3-4b", small) == 1
    assert rt.plaetze("qwen3-4b", big) == 2 and rt.plaetze("qwen3.8-27b", big) == 2
    assert rt.plaetze("gemma4-31b", hw(ram_gb=64.0, gpus=[{"name": "RX 7900 XT", "vram_gb": 20.0}])) == 1


def test_server_falls_back_when_the_gpu_is_too_small(tmp_path, monkeypatch):
    """Absturz mit voller GPU-Last (zu wenig Grafikspeicher): zweiter Start mit --fit."""
    monkeypatch.setattr(rt, "datenordner", lambda: tmp_path)
    runtime = tmp_path / "laufzeit" / rt.BUILD
    runtime.mkdir(parents=True)
    script = runtime / "fake.py"
    script.write_text("import sys\nif '-ngl' in sys.argv: sys.exit(1)\n" + FAKE_SERVER)
    exe = runtime / ("llama-server.cmd" if sys.platform == "win32" else "llama-server")
    if sys.platform == "win32":
        exe.write_text(f'@"{sys.executable}" "{script}" %*\n')
    else:
        exe.write_text(f'#!/bin/sh\nexec "{sys.executable}" "{script}" "$@"\n')
        exe.chmod(exe.stat().st_mode | stat.S_IEXEC)
    model = rt.dateien("qwen3-4b")[0]
    model.parent.mkdir(parents=True)
    model.write_bytes(b"gguf")
    (model.parent / (model.name + ".ok")).write_text(rt.MODELLE[0]["files"][0]["sha256"])
    with rt.Server("qwen3-4b") as url:
        assert url.startswith("http://127.0.0.1:")
    assert not rt._LAUFEND, "beide Startversuche aufgeräumt"


def test_long_pages_are_split_at_line_breaks():
    from tacita.llm import chunks
    text = "".join(f"Zeile {i} mit etwas Text\n" for i in range(1000))
    parts = chunks(text, 6000)
    assert all(len(p) <= 6000 for p in parts) and "".join(parts) == text
    assert chunks("kurz", 6000) == ["kurz"]
    assert all(len(p) <= 100 for p in chunks("x" * 250, 100))


def test_a_looping_answer_is_cut_at_the_first_repeat():
    """Kleine Modelle verfallen am Ende manchmal in eine Schleife. Der erste wiederholte Eintrag beendet die
    Antwort, die Liste davor gilt, ohne auf das Antwortlimit zu warten."""
    import threading
    import time
    from http.server import BaseHTTPRequestHandler, HTTPServer

    from tacita.llm import frage, pruefen

    class Loop(BaseHTTPRequestHandler):
        def do_POST(self):
            self.rfile.read(int(self.headers["Content-Length"]))
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.end_headers()
            pieces = ['{"schwaerzen": [{"text": "Tim ', 'Müller", "kategorie": "PERSON"}, ',
                      '{"text": "Koblenz", "kategorie": "ORT"}'] + \
                     [', {"text": "Klinik für Nephrologie", "kategorie": "ORGANISATION"}'] * 500
            try:
                for piece in pieces:
                    chunk = {"choices": [{"delta": {"content": piece}}]}
                    self.wfile.write(f"data: {json.dumps(chunk)}\n\n".encode())
                    self.wfile.flush()
                    time.sleep(0.01)
                self.wfile.write(b"data: [DONE]\n\n")
            except (BrokenPipeError, ConnectionResetError):
                pass

        def log_message(self, *a):
            pass

    srv = HTTPServer(("127.0.0.1", 0), Loop)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        t0 = time.time()
        raw = frage(f"http://127.0.0.1:{srv.server_port}", "x", [{"role": "user", "content": "Text"}])
        assert time.time() - t0 < 2, "nicht bis zum Ende der Schleife gewartet"
        assert pruefen(raw) == [("Tim Müller", "PERSON"), ("Koblenz", "ORT"),
                                ("Klinik für Nephrologie", "ORGANISATION")]
    finally:
        srv.shutdown()


def test_an_installed_model_is_used_when_the_chosen_one_is_missing(monkeypatch):
    """Vater lud ein Modell herunter, eingestellt blieb ein anderes: Tacita arbeitete dann ohne Sprachmodell."""
    from tacita import llm_runtime as rt
    have = {"qwen3-4b", "gemma4-26b"}
    monkeypatch.setattr(rt, "installiert", lambda m: m in have)
    assert rt.nutzbar("gemma4-26b") == "gemma4-26b"
    assert rt.nutzbar("gemma4-12b") == "qwen3-4b", "nächstkleineres heruntergeladenes Modell"
    assert rt.nutzbar("gemma4-31b") == "gemma4-26b"
    have.clear()
    have.add("gemma4-26b")
    assert rt.nutzbar("qwen3-4b") == "gemma4-26b", "sonst das einzige vorhandene"
    have.clear()
    assert rt.nutzbar("qwen3-4b") is None


def _fake_runtime(tmp_path, monkeypatch, prelude=""):
    monkeypatch.setattr(rt, "datenordner", lambda: tmp_path)
    runtime = tmp_path / "laufzeit" / rt.BUILD
    runtime.mkdir(parents=True)
    script = runtime / "fake.py"
    script.write_text("import sys\n" + prelude + "\n" + FAKE_SERVER)
    exe = runtime / ("llama-server.cmd" if sys.platform == "win32" else "llama-server")
    if sys.platform == "win32":
        exe.write_text(f'@"{sys.executable}" "{script}" %*\n')
    else:
        exe.write_text(f'#!/bin/sh\nexec "{sys.executable}" "{script}" "$@"\n')
        exe.chmod(exe.stat().st_mode | stat.S_IEXEC)
    log = tmp_path / "args.txt"
    script.write_text(script.read_text().replace("import sys\n", f"import sys\nopen({str(log)!r}, 'a').write(' '.join(sys.argv) + '\\n')\n", 1))
    return log


def _install_fake(model_id):
    for p, f in zip(rt.dateien(model_id), next(m for m in rt.MODELLE if m["id"] == model_id)["files"]):
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(b"gguf")
        (p.parent / (p.name + ".ok")).write_text(f["sha256"])


def _install_extra(key):
    z = rt.ZUSATZ[key]
    p = rt.zusatz_pfad(key)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(b"gguf")
    (p.parent / (p.name + ".ok")).write_text(z["sha256"])


def test_extras_are_pinned_and_belong_to_models():
    for key, z in rt.ZUSATZ.items():
        assert key.split(":")[0] in ("sehen", "entwurf")
        assert len(z["sha256"]) == 64 and z["size"] > 1e8 and len(z["revision"]) == 40
    ids = {m["id"] for m in rt.MODELLE}
    assert set(rt.SEHEN_FUER) <= ids and set(rt.SEHEN_FUER.values()) <= set(rt.ZUSATZ)
    assert {"gemma4-12b", "qwen3.8-27b", "qwen3.5-9b", "mistral-small-3.2"} <= set(rt.SEHEN_FUER)
    for model, draft in rt.ENTWURF_FUER.items():
        assert model in ids and (draft in rt.ZUSATZ or draft in ids)


def test_an_extra_is_installed_and_found(tmp_path, monkeypatch):
    monkeypatch.setattr(rt, "datenordner", lambda: tmp_path)
    assert rt.sehen_pfad("qwen3.8-27b-q8") is None
    _install_extra("sehen:qwen3.8")
    assert rt.sehen_pfad("qwen3.8-27b-q8") == rt.sehen_pfad("qwen3.8-27b") == rt.zusatz_pfad("sehen:qwen3.8")


def test_server_starts_with_eyes_and_draft_when_asked(tmp_path, monkeypatch):
    log = _fake_runtime(tmp_path, monkeypatch)
    _install_fake("qwen3.5-9b")
    _install_extra("sehen:qwen3.5-9b")
    _install_extra("entwurf:qwen3.5")
    with rt.Server("qwen3.5-9b", sehen=True, entwurf=True):
        pass
    args = log.read_text()
    assert "--mmproj" in args and str(rt.zusatz_pfad("sehen:qwen3.5-9b")) in args
    assert "-md" in args and str(rt.zusatz_pfad("entwurf:qwen3.5")) in args


def test_a_draft_the_server_rejects_is_dropped(tmp_path, monkeypatch):
    """Passt das Vokabular nicht, startet llama.cpp nicht. Dann ohne Entwurf, statt ohne Sprachmodell."""
    log = _fake_runtime(tmp_path, monkeypatch, "if '-md' in sys.argv: sys.exit(1)")
    _install_fake("qwen3.5-9b")
    _install_extra("entwurf:qwen3.5")
    with rt.Server("qwen3.5-9b", entwurf=True) as url:
        assert url.startswith("http://127.0.0.1:")
    lines = log.read_text().splitlines()
    assert "-md" in lines[0] and "-md" not in lines[-1]


def test_a_finished_part_file_is_taken_instead_of_asking_again(tmp_path, monkeypatch):
    """Abbruch nach dem letzten Byte, vor dem Umbenennen: der nächste Versuch fragte ab Dateiende und bekam 416."""
    import hashlib
    import urllib.error
    data = b"llama" * 1000
    sha = hashlib.sha256(data).hexdigest()
    target = tmp_path / "laufzeit.tar.gz"
    (tmp_path / "laufzeit.tar.gz.teil").write_bytes(data)

    def kein_netz(req, timeout=60):
        raise AssertionError("vollständige Datei braucht kein Netz")
    monkeypatch.setattr(rt.urllib.request, "urlopen", kein_netz)
    rt.download("https://x/laufzeit.tar.gz", target, sha, len(data), lambda d, t: None)
    assert target.read_bytes() == data

    # Größe unbekannt oder anders angegeben: der Server sagt 416, dann zählt die Prüfsumme
    (tmp_path / "b.teil").write_bytes(data)

    def antwort_416(req, timeout=60):
        raise urllib.error.HTTPError(req.full_url, 416, "Range Not Satisfiable", {}, None)
    monkeypatch.setattr(rt.urllib.request, "urlopen", antwort_416)
    rt.download("https://x/b", tmp_path / "b", sha, len(data) + 1, lambda d, t: None)
    assert (tmp_path / "b").read_bytes() == data


def test_draft_flags_match_llama_cpp_b13046():
    """b13046 hat --draft-max entfernt (Server bricht ab), gültig sind --spec-draft-n-max/-n-min."""
    args = rt.server_args(Path("m.gguf"), 1, None, True, 1, entwurf=Path("d.gguf"))
    assert "--draft-max" not in args and "--draft-min" not in args
    assert args[args.index("-md") + 1] == "d.gguf" and "--spec-draft-n-max" in args and "-ngld" in args
