"""Die Engine ist die Schnittstelle für den Rust-Client: JSON-Zeilen über stdin/stdout, kein Netzwerk."""
import json
import os
import queue
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest

from conftest import ARZTBRIEF, RECHNUNG, make_digital, make_scan


class Engine:
    def __init__(self, ws: Path):
        # stderr in eine Datei: eine ungelesene Pipe läuft voll und blockiert die Engine (unter Windows schneller)
        self.log = (ws.parent / "engine-stderr.log").open("w+", encoding="utf-8")
        env = dict(os.environ, TACITA_HANG_DUMP="90")
        self.p = subprocess.Popen([sys.executable, "-m", "tacita.engine", str(ws)], stdin=subprocess.PIPE,
                                  stdout=subprocess.PIPE, stderr=self.log, text=True, encoding="utf-8", env=env)
        self.events: list[dict] = []
        self.lines: queue.Queue = queue.Queue()
        threading.Thread(target=self._read, daemon=True).start()

    def _read(self):
        for line in self.p.stdout:
            self.lines.put(line)
        self.lines.put(None)

    def next_event(self, timeout: float = 240) -> dict:
        try:
            line = self.lines.get(timeout=timeout)
        except queue.Empty:
            self.p.kill()
            self.log.seek(0)
            raise AssertionError(f"Engine antwortet nicht. Log:\n{self.log.read()[-6000:]}") from None
        if line is None:
            self.log.seek(0)
            raise AssertionError(f"Engine beendet: {self.log.read()[-3000:]}")
        return json.loads(line)  # jede Zeile auf stdout muss gültiges JSON sein

    def send(self, **cmd):
        self.p.stdin.write(json.dumps(cmd) + "\n")
        self.p.stdin.flush()

    def until(self, name: str, timeout: float = 600) -> dict:
        end = time.time() + timeout
        while time.time() < end:
            ev = self.next_event()
            self.events.append(ev)
            if ev["event"] == name:
                return ev
            if ev["event"] == "error":
                raise AssertionError(ev)
        raise AssertionError(f"kein {name}")

    def close(self):
        self.send(cmd="quit")
        self.p.wait(timeout=60)
        self.log.close()


def test_engine_run_with_live_preview_and_questions(workspace):
    make_digital(workspace / "Eingang" / "brief.pdf", ARZTBRIEF)
    make_scan(workspace / "Eingang" / "rechnung.pdf", RECHNUNG)
    e = Engine(workspace)
    try:
        ready = e.until("ready")
        assert ready["version"]
        e.send(cmd="start")
        done = e.until("done")
        names = [ev["event"] for ev in e.events]
        assert "phase" in names and "progress" in names
        previews = [ev for ev in e.events if ev["event"] == "preview"]
        assert {p["doc"] for p in previews} == {"brief.pdf", "rechnung.pdf"}
        for p in previews:
            assert Path(p["image"]).exists()
            assert p["boxes"] and all(0 <= b[0] < b[2] <= 1 and 0 <= b[1] < b[3] <= 1 for b in p["boxes"])
        docs = {ev["doc"]: ev for ev in e.events if ev["event"] == "doc_done"}
        assert set(docs) == {"brief.pdf", "rechnung.pdf"}
        assert done["summary"]["ok"] + done["summary"]["pruefen"] == 2

        e.send(cmd="state")
        state = e.until("state")
        assert "Kreiskrankenhaus Ammerland" in [t["text"] for t in state["terms"]]
        assert state["documents"] and state["questions"] is not None
    finally:
        e.close()


def test_terms_and_answers_change_the_result(workspace):
    make_digital(workspace / "Eingang" / "brief.pdf", ARZTBRIEF)
    e = Engine(workspace)
    try:
        e.until("ready")
        e.send(cmd="add_term", text="Kardiologie", category="")
        e.until("state")
        e.send(cmd="start")
        e.until("done")
        assert "Kardiologie" not in (workspace / "Ausgang" / "brief.txt").read_text(encoding="utf-8")

        e.send(cmd="state")
        state = e.until("state")
        q = next(q for q in state["suggestions"] if "Weserland" in q["text"])
        e.send(cmd="answer", text=q["text"], category=q["category"], decision="behalten")
        e.until("state")
        e.send(cmd="start")
        e.until("done")
        assert "Weserland" in (workspace / "Ausgang" / "brief.txt").read_text(encoding="utf-8")
    finally:
        e.close()


def test_stray_prints_do_not_break_the_protocol(workspace):
    e = Engine(workspace)
    try:
        e.until("ready")
        e.send(cmd="debug_print")  # simuliert eine Bibliothek, die auf stdout schreibt
        e.send(cmd="state")
        e.until("state")
        e.send(cmd="unbekannt")
        ev = e.next_event()
        assert ev["event"] == "error"
    finally:
        e.close()


def test_settings_via_engine(workspace):
    e = Engine(workspace)
    try:
        e.until("ready")
        e.send(cmd="state")
        assert e.until("state")["options"]["datumsangaben"] == "behalten"
        e.send(cmd="set_option", key="datumsangaben", value="schwaerzen")
        assert e.until("state")["options"]["datumsangaben"] == "schwaerzen"
        e.send(cmd="set_option", key="datumsangaben", value="quatsch")
        ev = e.next_event()
        assert ev["event"] == "error" and "datumsangaben" in ev["message"]
    finally:
        e.close()


def test_hardware_and_profiles_via_engine(workspace):
    e = Engine(workspace)
    try:
        e.until("ready")
        e.send(cmd="hardware")
        hw = e.until("hardware")
        assert hw["hardware"]["cores_logical"] >= 1 and hw["recommended"] in {"leistung", "ausgewogen", "sparsam"}
        assert hw["ki_modelle"][0]["id"] == "urchade/gliner_multi_pii-v1"
        e.send(cmd="apply_profile", name="sparsam")
        state = e.until("state")
        sparsam = next(p for p in hw["profiles"] if p["name"] == "sparsam")
        assert state["options"]["prozesse"] == sparsam["options"]["prozesse"]
        e.send(cmd="download_model", model="evil/model")
        assert e.next_event()["event"] == "error"
    finally:
        e.close()


def test_state_reports_whether_the_ki_model_is_ready(workspace):
    e = Engine(workspace)
    try:
        e.until("ready")
        e.send(cmd="state")
        assert e.until("state")["ki_ready"] is True  # Testordner: KI aus
        e.send(cmd="set_option", key="ki_erkennung", value=True)
        e.send(cmd="set_option", key="ki_modell", value="niemand/gibt-es-nicht")
        e.until("state")
        assert e.until("state")["ki_ready"] is False
    finally:
        e.close()


def test_language_model_steps_in_hardware_event(workspace):
    e = Engine(workspace)
    try:
        e.until("ready")
        e.send(cmd="hardware")
        hw = e.until("hardware")
        assert [s["id"] for s in hw["sprachstufen"]][0] == "qwen3-4b"
        assert all({"passt", "tempo", "gb", "installiert"} <= set(s) for s in hw["sprachstufen"])
        e.send(cmd="install_llm", model="nicht-im-katalog")
        assert e.next_event()["event"] == "error"
    finally:
        e.close()


def test_focus_events_show_documents_from_the_first_phase(workspace):
    make_scan(workspace / "Eingang" / "scan.pdf", ARZTBRIEF)
    e = Engine(workspace)
    try:
        e.until("ready")
        e.send(cmd="start")
        e.until("done")
        focus = [ev for ev in e.events if ev["event"] == "focus"]
        assert focus and focus[0]["phase"] == "lesen" and focus[0]["doc"] == "scan.pdf"
        assert Path(focus[0]["pages"][0]["image"]).exists()
        assert focus[0]["pages"][0]["boxes"] == [], "beim Lesen noch keine KI-Funde"
        rules = {r[4] for r in focus[0]["pages"][0]["rules"]}
        assert {"TELEFON", "GEBURTSDATUM"} <= rules, f"Regel-Funde sind sofort sichtbar: {rules}"
        assert all(0 <= r[0] < r[2] <= 1 and 0 <= r[1] < r[3] <= 1 for r in focus[0]["pages"][0]["rules"])
    finally:
        e.close()


def test_stop_interrupts_a_blocking_model_call():
    """Eine Sprachmodell-Anfrage kann Minuten dauern, Anhalten darf darauf nicht warten."""
    import threading
    import time as _t

    import pytest

    from tacita.pipeline import Cancelled, _interruptible
    cancel = threading.Event()

    def check():
        if cancel.is_set():
            raise Cancelled()
    threading.Timer(0.2, cancel.set).start()
    t0 = _t.monotonic()
    with pytest.raises(Cancelled):
        _interruptible(lambda: _t.sleep(30), check)
    assert _t.monotonic() - t0 < 2
    assert _interruptible(lambda: 42, lambda: None) == 42
    with pytest.raises(ValueError):
        _interruptible(lambda: (_ for _ in ()).throw(ValueError("x")), lambda: None)


def test_inbox_shows_page_thumbnails(workspace):
    make_scan(workspace / "Eingang" / "a.pdf", ARZTBRIEF)
    (workspace / "Eingang" / "Ordner").mkdir()
    make_scan(workspace / "Eingang" / "Ordner" / "b.pdf", ARZTBRIEF)
    (workspace / "Eingang" / "notiz.pages").write_text("nicht unterstützt")
    e = Engine(workspace)
    try:
        e.until("ready")
        e.send(cmd="inbox", limit=1)
        ev = e.until("inbox")
        assert [d["doc"] for d in ev["docs"]] == ["Ordner/b.pdf"], "neueste zuerst, nur unterstützte Dateien"
        assert ev["more"] == 1 and ev["total"] == 2
        img = Path(ev["docs"][0]["image"])
        assert img.exists() and ".tacita" in img.parts and ev["docs"][0]["pages"] == 1
        e.send(cmd="inbox", limit=10)
        again = e.until("inbox")
        assert {d["doc"] for d in again["docs"]} == {"a.pdf", "Ordner/b.pdf"}
    finally:
        e.close()


def test_live_images_are_throttled_for_large_batches(tmp_path, monkeypatch):
    """Bei 6000 Dokumenten kostet jedes Live-Bild Zeit, gerendert wird nur so oft, wie die App zeigen kann."""
    from tacita import live
    clock = [100.0]
    monkeypatch.setattr(live.time, "monotonic", lambda: clock[0])
    monkeypatch.setattr(live, "_last_render", 0.0)
    assert live.due()
    assert not live.due(), "direkt danach nicht noch einmal"
    clock[0] += live.MIN_INTERVAL + 0.01
    assert live.due()


def test_inbox_updates_itself_when_files_change(workspace):
    """Wer Dateien in den Eingang legt oder löscht, sieht das in der App sofort, ohne Befehl."""
    e = Engine(workspace)
    try:
        e.until("ready")
        doc = make_scan(workspace / "Eingang" / "neu.pdf", ARZTBRIEF)
        ev = e.until("inbox", timeout=15)
        assert [d["doc"] for d in ev["docs"]] == ["neu.pdf"]
        state = [x for x in e.events if x["event"] == "state"][-1]
        assert state["inbox"] == 1, "Stand kommt vor den Miniaturen"
        doc.unlink()
        ev = e.until("inbox", timeout=15)
        assert ev["docs"] == [] and ev["total"] == 0
    finally:
        e.close()


def test_engine_stops_its_work_when_the_app_disappears(workspace):
    """App geschlossen oder abgestürzt: kein Lauf und kein Sprachmodell-Server dürfen weiterrechnen."""
    for i in range(6):
        make_scan(workspace / "Eingang" / f"s{i}.pdf", ARZTBRIEF)
    e = Engine(workspace)
    e.until("ready")
    e.send(cmd="start")
    e.until("phase")
    e.p.stdin.close()  # so sieht es aus, wenn die App verschwindet
    t0 = time.time()
    e.p.wait(timeout=60)
    assert time.time() - t0 < 30, "Engine hat nach dem Ende der Verbindung weitergerechnet"


def test_language_model_servers_are_tracked_for_cleanup():
    from tacita import llm_runtime as rt
    assert hasattr(rt, "stop_all")
    rt.stop_all()  # ohne laufende Server: nichts passiert


def test_umlauts_from_the_app_arrive_intact(workspace):
    # Die App schickt rohes UTF-8 (serde_json maskiert nichts). Unter Windows las Python die stdin-Pipe mit der
    # Systemcodepage, aus „Müßig“ wurde „MÃ¼ÃŸig“.
    e = Engine(workspace)
    try:
        e.until("ready")
        e.p.stdin.write(json.dumps({"cmd": "add_term", "text": "Jürgen Müßig"}, ensure_ascii=False) + "\n")
        e.p.stdin.flush()
        state = e.until("state")
        assert "Jürgen Müßig" in [t["text"] for t in state["terms"]]
    finally:
        e.close()


def test_stdin_lines_are_split_across_chunks():
    from tacita.engine import _split_lines
    chunks = [b'{"a": 1}\n{"b"', b': "\xc3\xbc"}\n', b"\n", b'{"c": 3}']
    assert list(_split_lines(chunks)) == ['{"a": 1}\n', '{"b": "ü"}\n', "\n", '{"c": 3}']


CHILD_LOADS_NUMPY = """
import os, sys, threading
from tacita.engine import _stdin_lines
def load():
    import numpy  # noqa: F401  (bringt OpenBLAS mit eigener C-Laufzeit mit)
    print("geladen", flush=True)
    os._exit(0)
threading.Thread(target=load, daemon=True).start()
for _ in _stdin_lines():
    pass
"""


@pytest.mark.skipif(os.name != "nt", reason="Windows serialisiert synchrone Zugriffe auf dieselbe Pipe")
def test_reading_commands_does_not_block_dll_loads_in_other_threads():
    # In der Win11-VM hing „KI-Modell wird geladen“ endlos: der Hauptthread las blockierend von der stdin-Pipe,
    # der Lade-Thread kam beim Import von numpy nicht weiter.
    p = subprocess.Popen([sys.executable, "-c", CHILD_LOADS_NUMPY], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                         text=True)
    out = []  # stdin bleibt offen wie bei der App, sonst endet die Leseschleife sofort
    reader = threading.Thread(target=lambda: out.append(p.stdout.readline()), daemon=True)
    reader.start()
    reader.join(60)
    p.kill()
    assert out and out[0].strip() == "geladen", "numpy-Import hängt, solange die Engine auf Befehle wartet"


def test_ki_steps_say_exactly_what_is_missing():
    """Die App beschriftet den Knopf mit dem, was fehlt, und seiner echten Größe (nicht der ganzen Stufe)."""
    from tacita.engine import ki_stufen
    from tacita.hardware import STANDARD_MODELL, ZWEITMODELL

    steps = {s["id"]: s for s in ki_stufen({STANDARD_MODELL})}
    assert steps["schnell"]["installed"] and steps["schnell"]["fehlt"] == [] and steps["schnell"]["fehlt_mb"] == 0
    assert steps["gruendlich"]["fehlt"] == [ZWEITMODELL["id"]]
    assert steps["gruendlich"]["fehlt_mb"] == ZWEITMODELL["size_mb"]


def test_state_names_the_size_of_missing_ki_models(workspace):
    from tacita.engine import _size_mb
    e = Engine(workspace)
    try:
        e.until("ready")
        e.send(cmd="state")
        st = e.until("state")
        assert st["ki_missing_mb"] == sum(_size_mb(m) for m in st["ki_missing"])
    finally:
        e.close()


def test_a_finished_download_selects_and_switches_on_that_model(workspace):
    from tacita.config import load_settings, set_option
    from tacita.engine import after_llm_install
    set_option(workspace, "sprachmodell.stufe", "gemma4-e4b")
    after_llm_install(workspace, "qwen3-4b")
    cfg = load_settings(workspace).opt("sprachmodell")
    assert cfg["stufe"] == "qwen3-4b" and cfg["aktiv"] is True and cfg["quelle"] == "tacita"


def test_auto_stays_when_the_download_is_what_auto_picks(workspace):
    """»Automatisch wählen« lädt das empfohlene Modell. Danach soll es automatisch bleiben, damit eine neue
    Grafikkarte später ihr eigenes Modell bekommt."""
    from tacita.config import load_settings
    from tacita.engine import after_llm_install
    after_llm_install(workspace, "qwen3-4b")  # ohne Grafikkarte: »auto« ist das kleinste Modell
    assert load_settings(workspace).opt("sprachmodell").get("stufe", "auto") == "auto"
    after_llm_install(workspace, "gemma4-12b")
    assert load_settings(workspace).opt("sprachmodell")["stufe"] == "gemma4-12b"


def test_after_an_update_the_new_runtime_is_fetched_without_changing_the_choice(workspace, monkeypatch):
    """Neue llama.cpp-Version: Modelle liegen schon da, nur die Laufzeit fehlt. Die Engine holt sie selbst."""
    from tacita import engine as eng
    from tacita import llm_runtime
    from tacita.config import load_settings, set_option
    set_option(workspace, "sprachmodell.stufe", "gemma4-12b")
    monkeypatch.setattr(llm_runtime, "laufzeit_fehlt", lambda: True)
    monkeypatch.setattr(llm_runtime, "_modell_da", lambda m: m == "qwen3-4b")
    started = []
    e = eng.Engine.__new__(eng.Engine)
    e.ws = workspace
    monkeypatch.setattr(eng.Engine, "_install_llm", lambda self, m, waehlen=True: started.append((m, waehlen)))
    t = e.laufzeit_pruefen()
    t.join(5)
    assert started == [("qwen3-4b", False)]
    assert load_settings(workspace).opt("sprachmodell")["stufe"] == "gemma4-12b"
    monkeypatch.setattr(llm_runtime, "laufzeit_fehlt", lambda: False)
    assert e.laufzeit_pruefen() is None


def test_engine_tells_the_app_which_files_it_can_read(workspace):
    """Die App nimmt beim Hineinziehen nur, was die Engine auch lesen kann."""
    from tacita.document import SUPPORTED
    e = Engine(workspace)
    try:
        ev = e.until("ready")
        assert sorted(ev["formats"]) == sorted(SUPPORTED) and ".pdf" in ev["formats"]
    finally:
        e.close()
