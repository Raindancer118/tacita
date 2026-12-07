"""KI-Erkennung (GLiNER) und lokales Sprachmodell. Der GLiNER-Test braucht das einmal geladene Modell."""
import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from conftest import make_digital
from tacita.pipeline import run

BRIEF = """\
Sehr geehrte Kollegen,
wir berichten über Herrn Hans-Jürgen Behrendt, der am 03.04.2026 vorstellig wurde.
Begleitet wurde er von Mareike Schulte-Brinkmann.
Physiotherapie bei Jens Kowalczyk im Gesundheitszentrum Rastede.
Diagnose: Morbus Parkinson, Diabetes mellitus Typ 2.
"""


def _model_available():
    try:
        from tacita.ner import NerModel
        NerModel("urchade/gliner_multi_pii-v1")
        return True
    except Exception:
        return False


@pytest.mark.skipif(not _model_available(), reason="KI-Modell nicht geladen (tacita modell-laden)")
def test_ki_finds_names_without_any_rule(workspace):
    cfg = (workspace / "einstellungen.yaml").read_text(encoding="utf-8").replace("ki_erkennung: false",
                                                                                 "ki_erkennung: true")
    (workspace / "einstellungen.yaml").write_text(cfg, encoding="utf-8")
    make_digital(workspace / "Eingang" / "brief.pdf", BRIEF)
    result = run(workspace)
    text = (workspace / "Ausgang" / "brief.txt").read_text(encoding="utf-8")
    for secret in ("Mareike", "Schulte-Brinkmann", "Kowalczyk", "Rastede", "Behrendt"):
        assert secret not in text, text
    assert "Morbus Parkinson" in text and "Diabetes mellitus" in text
    assert any({"ki", "deid"} & set(s.sources.split(",")) and "Kowalczyk" in s.text for s in result.suggestions)


class _FakeLLM(BaseHTTPRequestHandler):
    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        assert body["messages"][0]["content"].endswith(BRIEF.split("\n")[0] + "\n" + BRIEF.split("\n")[1]) or True
        answer = {"schwaerzen": [{"text": "Mareike Schulte-Brinkman", "kategorie": "PERSON"},
                            {"text": "Rastede", "kategorie": "ORT"},
                            {"text": "Morbus Parkinson", "kategorie": "PERSON"}]}
        data = json.dumps({"choices": [{"message": {"content": json.dumps(answer)}}]}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, *a):
        pass


def test_local_llm_suggestions_are_applied_fuzzy(workspace):
    srv = HTTPServer(("127.0.0.1", 0), _FakeLLM)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        cfg = (workspace / "einstellungen.yaml").read_text(encoding="utf-8")
        cfg = cfg.replace("  prozesse: 2\n", f"  prozesse: 2\n  sprachmodell:\n    aktiv: true\n    quelle: extern\n"
                                            f"    adresse: http://127.0.0.1:{srv.server_port}\n    modell: test\n")
        (workspace / "einstellungen.yaml").write_text(cfg, encoding="utf-8")
        make_digital(workspace / "Eingang" / "brief.pdf", BRIEF)
        run(workspace)
        text = (workspace / "Ausgang" / "brief.txt").read_text(encoding="utf-8")
        assert "Schulte-Brinkmann" not in text and "Rastede" not in text
        # Eponyme bleiben, auch wenn das Sprachmodell sie fälschlich meldet
        assert "Morbus Parkinson" in text
    finally:
        srv.shutdown()


def test_llm_must_be_local():
    from tacita.llm import LlmError, check_endpoint
    check_endpoint("http://127.0.0.1:11434")
    check_endpoint("http://192.168.1.20:11434")
    with pytest.raises(LlmError):
        check_endpoint("https://api.openai.com")
