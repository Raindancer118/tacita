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


def test_catalog_is_pinned_and_ordered_fast_to_strong():
    assert [m["id"] for m in rt.MODELLE][0] == "qwen3-4b"
    for m in rt.MODELLE:
        assert len(m["sha256"]) == 64 and len(m["revision"]) == 40 and m["size"] > 10**9
    assert all(len(v["sha256"]) == 64 for v in rt.LAUFZEITEN.values())


def test_steps_follow_hardware():
    assert not any(s["passt"] for s in rt.stufen(hw(ram_gb=8.0))), "8 GB RAM ohne GPU: kein Platz"
    small = rt.stufen(hw(ram_gb=12.0))
    assert [s["id"] for s in small if s["passt"]] == ["qwen3-4b", "gemma4-e4b", "qwen3-8b"]
    laptop = rt.stufen(hw(ram_gb=31.0, gpus=[{"name": "Quadro T1000", "vram_gb": 4.0}]))
    ids = {s["id"]: s for s in laptop}
    assert ids["gemma4-26b"]["passt"] and ids["gemma4-26b"]["tempo"] == "langsam"
    assert ids["qwen3-4b"]["tempo"] == "langsam", "4 GB Grafikspeicher reichen nicht mit Reserve"
    assert not ids["gemma4-31b"]["passt"] or ids["gemma4-31b"]["tempo"] == "sehr langsam"
    big = rt.stufen(hw(ram_gb=64.0, gpus=[{"name": "RTX 4090", "vram_gb": 24.0}]))
    assert all(s["passt"] for s in big) and {s["tempo"] for s in big} == {"schnell"}


def test_recommendation():
    assert rt.empfehlung(hw(ram_gb=8.0)) is None, "ohne Reserve kein Sprachmodell empfehlen"
    assert rt.empfehlung(hw(ram_gb=31.0, gpus=[{"name": "T1000", "vram_gb": 4.0}])) is None, "auf der CPU zu langsam"
    assert rt.empfehlung(hw(ram_gb=64.0, gpus=[{"name": "RTX 4090", "vram_gb": 24.0}])) == "gemma4-31b"
    assert rt.empfehlung(hw(ram_gb=16.0, gpus=[{"name": "RTX 3060", "vram_gb": 12.0}])) == "gemma4-12b"
    assert rt.empfehlung(hw(ram_gb=32.0, gpus=[{"name": "RTX 4070 Ti", "vram_gb": 16.0}])) == "gemma4-26b"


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
        body = json.dumps({"choices": [{"message": {"content": '{"funde": [{"text": "Kowalczyk", "kategorie": "PERSON"}]}'}}]}).encode()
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
    model = tmp_path / "modelle" / rt.MODELLE[0]["file"]
    model.parent.mkdir(parents=True)
    model.write_bytes(b"gguf")
    (model.parent / (model.name + ".ok")).write_text(rt.MODELLE[0]["sha256"])
    assert rt.installiert("qwen3-4b")
    with rt.Server("qwen3-4b") as url:
        assert url.startswith("http://127.0.0.1:")
        from tacita.llm import ask
        assert ask(url, "egal", "Physiotherapie bei Jens Kowalczyk") == [("Kowalczyk", "PERSON")]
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
    model = tmp_path / "modelle" / rt.MODELLE[0]["file"]
    model.parent.mkdir(parents=True)
    model.write_bytes(b"gguf")
    (model.parent / (model.name + ".ok")).write_text(rt.MODELLE[0]["sha256"])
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
    model = tmp_path / "modelle" / rt.MODELLE[0]["file"]
    model.parent.mkdir(parents=True)
    model.write_bytes(b"gguf")
    (model.parent / (model.name + ".ok")).write_text(rt.MODELLE[0]["sha256"])
    with rt.Server("qwen3-4b") as url:
        assert url.startswith("http://127.0.0.1:")
    assert not rt._LAUFEND, "beide Startversuche aufgeräumt"


def test_full_pass_only_asks_for_names():
    """Nummern, Kontaktdaten und Daten finden die Regeln zuverlässiger. Das Modell soll nur schreiben, was nur es
    kann: jedes gesparte Ausgabewort spart auf schwacher Hardware spürbar Zeit."""
    from tacita.llm import PROMPT, parse
    task = PROMPT.split("Antworte")[0]
    for word in ("Personen", "Einrichtungen", "Orte"):
        assert word in task
    assert "TELEFON" not in PROMPT and "GEBURTSDATUM" not in PROMPT
    assert parse('{"funde": [{"text": "0421 555", "kategorie": "TELEFON"}]}') == [("0421 555", "TELEFON")]


def test_long_pages_are_split_at_line_breaks():
    from tacita.llm import chunks
    text = "".join(f"Zeile {i} mit etwas Text\n" for i in range(1000))
    parts = chunks(text, 6000)
    assert all(len(p) <= 6000 for p in parts) and "".join(parts) == text
    assert chunks("kurz", 6000) == ["kurz"]
    assert all(len(p) <= 100 for p in chunks("x" * 250, 100))


def test_line_format_is_parsed_and_json_still_works():
    from tacita.llm import PROMPT, parse
    assert "PERSON: " in PROMPT and "JSON" not in PROMPT
    out = parse("PERSON: Zakia Khalil\nORGANISATION: Asklepios Klinik Potsdam\nORT: Potsdam\nDIAGNOSE: Hypertonie\n"
                "Hier noch ein Satz\nPERSON:  \n")
    assert out == [("Zakia Khalil", "PERSON"), ("Asklepios Klinik Potsdam", "ORGANISATION"), ("Potsdam", "ORT")]
    assert parse("KEINE") == []
    assert parse("<think>x</think>\n- PERSON: Klara Dittrich") == [("Klara Dittrich", "PERSON")]
    assert parse('{"funde": [{"text": "Hoffmann", "kategorie": "PERSON"}]}') == [("Hoffmann", "PERSON")]


def test_answer_stops_at_the_first_repeated_line():
    """Kleine Modelle verfallen am Ende manchmal in eine Schleife. Die erste Wiederholung beendet die Antwort."""
    import threading
    import time
    from http.server import BaseHTTPRequestHandler, HTTPServer

    from tacita.llm import ask

    class Loop(BaseHTTPRequestHandler):
        def do_POST(self):
            self.rfile.read(int(self.headers["Content-Length"]))
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.end_headers()
            pieces = ["PERSON: Tim ", "Müller\n", "ORT: Koblenz\n"] + ["ORGANISATION: Klinik für Nephrologie\n"] * 500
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
        hits = ask(f"http://127.0.0.1:{srv.server_port}", "x", "Text")
        assert time.time() - t0 < 2, "nicht bis zum Ende der Schleife gewartet"
        assert hits == [("Tim Müller", "PERSON"), ("Koblenz", "ORT"), ("Klinik für Nephrologie", "ORGANISATION")]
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
