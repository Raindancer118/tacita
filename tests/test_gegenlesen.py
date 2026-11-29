"""Gegenlesen: ein Sprachmodell prüft zweifelhafte KI-Funde im Kontext und darf sie freigeben."""
from tacita.detect import Finding
from tacita.gegenlesen import candidates, parse_answer, question, review


def f(text, category="PERSON", source="ki", words=(0,)):
    return Finding(0, "ocr", tuple(words), category, f"{category}:{text}", source, 0.9, text)


def test_only_model_guesses_are_candidates():
    fs = [f("Krebs"), f("Parkinson", source="deid"), f("0421 555", "TELEFON", "regel"), f("Behrendt", source="begriff"),
          f("Dr. med. Hans Peter Krebs"), f("Weserland", "ORGANISATION", "sprachmodell"),
          f("Morbus Fabry", "SELTENE_ERKRANKUNG", "selten"), f("Krebs", source="dokument")]
    assert [x.text for x in candidates(fs)] == ["Krebs", "Parkinson", "Weserland"]


def test_answers():
    assert parse_answer("Ja") is True
    assert parse_answer("nein.") is False
    assert parse_answer("<think>hmm</think>\nNein, das ist eine Diagnose") is False
    assert parse_answer("Vielleicht") is None
    assert parse_answer("") is None
    q = question("Krebs", "Verdacht auf »Krebs« der Lunge")
    assert "»Krebs«" in q and "ja oder nein" in q


def test_review_frees_what_the_model_rejects(tmp_path):
    doc = [f("Krebs", words=(3,)), f("Krebs", source="dokument", words=(9,)), f("Krebs", source="begriff", words=(12,)),
           f("Wacker", words=(20,)), f("Huber", words=(30,))]
    asked = []

    def ask(prompt):
        asked.append(prompt)
        if "»Krebs«" in prompt:
            return "nein"
        return "ja" if "»Wacker«" in prompt else "keine Ahnung"
    out, freed = review({"a.pdf": doc}, lambda rel, x: f"… »{x.text}« …", ask, tmp_path)
    kept = [(x.text, x.source) for x in out["a.pdf"]]
    assert ("Krebs", "begriff") in kept, "eigene Begriffe bleiben immer geschwärzt"
    assert ("Krebs", "ki") not in kept and ("Krebs", "dokument") not in kept, "Fund und seine Kopien sind frei"
    assert ("Wacker", "ki") in kept and ("Huber", "ki") in kept, "ja oder unklar: bleibt geschwärzt"
    assert [(x.text, ctx) for x, ctx in freed["a.pdf"]] == [("Krebs", "… »Krebs« …")]
    n = len(asked)
    review({"a.pdf": doc}, lambda rel, x: f"… »{x.text}« …", ask, tmp_path)
    assert len(asked) == n, "Antworten kommen aus dem Zwischenspeicher"


def test_same_question_is_asked_once_per_run(tmp_path):
    docs = {f"{i}.pdf": [f("Pädiatrische", "ORGANISATION")] for i in range(5)}
    asked = []
    review(docs, lambda rel, x: "Klinik für »Pädiatrische« Infektiologie",
           lambda p: asked.append(p) or "nein", tmp_path)
    assert len(asked) == 1


def test_model_failure_keeps_everything_redacted(tmp_path):
    def broken(_prompt):
        raise TimeoutError("Sprachmodell antwortet nicht")
    out, freed = review({"a.pdf": [f("Krebs")]}, lambda rel, x: "»Krebs«", broken, tmp_path)
    assert [x.text for x in out["a.pdf"]] == ["Krebs"] and not freed
    assert not list(tmp_path.iterdir()), "ein Fehler wird nicht als Antwort gespeichert"


def test_pipeline_review_turns_releases_into_questions(workspace, monkeypatch):
    from types import SimpleNamespace

    from tacita import llm, pipeline
    from tacita.config import load_settings
    from tacita.ocr import Word
    s = load_settings(workspace)
    words = [Word(t, i * 10, 0, i * 10 + 8, 10, 95.0, "1") for i, t in
             enumerate("Verdacht auf Krebs der Lunge bei Herrn Wacker".split())]
    monkeypatch.setattr(pipeline, "load_pages", lambda _s, _sha: [SimpleNamespace(streams={"ocr": words})])
    monkeypatch.setattr(pipeline, "llm_available", lambda _s: True)
    starts = []
    monkeypatch.setattr(pipeline, "_load_model", lambda *_a: starts.append(1) or "http://127.0.0.1:9")
    monkeypatch.setattr(llm, "answer", lambda _u, _m, prompt: "nein" if "»Krebs«" in prompt else "ja")
    findings = {"a.pdf": [f("Krebs", words=(2,)).to_list(), f("Wacker", words=(7,)).to_list()]}
    suggestions, events = [], []
    out, freed = pipeline._review(s, {"a.pdf": {"sha": "x"}}, findings, suggestions, events.append, lambda: None)
    assert [v[7] for v in out["a.pdf"]] == ["Wacker"]
    assert len(starts) == 1
    q = suggestions[0]
    assert (q.text, q.status, q.sources, q.doc) == ("Krebs", "vorschlag", "gegenlesen", "a.pdf")
    assert "»Krebs«" in q.context and "Lunge" in q.context
    assert any(e.get("name") == "gegenlesen" for e in events)


def test_without_language_model_nothing_is_released(workspace, monkeypatch):
    from tacita import pipeline
    from tacita.config import load_settings
    monkeypatch.setattr(pipeline, "llm_available", lambda _s: False)
    findings = {"a.pdf": [f("Krebs").to_list()]}
    out, freed = pipeline._review(load_settings(workspace), {}, findings, [], lambda e: None, lambda: None)
    assert out == findings and freed == {}
