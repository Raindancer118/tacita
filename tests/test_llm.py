"""Das Sprachmodell liest jede Seite ganz und sagt in JSON, was geschwärzt wird. Ungültige Antworten gehen mit der
Fehlermeldung zurück an das Modell, die übrigen Seiten laufen derweil weiter."""
import json
import threading

import pytest

from tacita import llm


def antwort(*funde):
    return json.dumps({"schwaerzen": [{"text": t, "kategorie": k} for t, k in funde]})


def test_a_valid_answer_lists_what_to_redact():
    assert llm.pruefen(antwort(("Behrendt", "PERSON"), ("Lindenallee 7", "ADRESSE"))) == [
        ("Behrendt", "PERSON"), ("Lindenallee 7", "ADRESSE")]
    assert llm.pruefen('{"schwaerzen": []}') == []


@pytest.mark.parametrize("raw, grund", [
    ('{"schwaerzen": [{"text": "Behrendt", "kategorie": "PERSON"}', "JSON"),  # abgeschnitten
    ("Hier sind die Namen: Behrendt", "JSON"),
    ('{"funde": []}', "schwaerzen"),
    ('{"schwaerzen": [{"name": "Behrendt"}]}', "text"),
    ('{"schwaerzen": [{"text": "Behrendt", "kategorie": "PATIENT"}]}', "PATIENT"),
])
def test_an_invalid_answer_says_what_is_wrong(raw, grund):
    with pytest.raises(llm.UngueltigeAntwort) as e:
        llm.pruefen(raw)
    assert grund in e.value.fehler


def test_thinking_and_code_fences_around_the_json_are_fine():
    raw = "<think>hm</think>\n```json\n" + antwort(("Hoffmann", "PERSON")) + "\n```"
    assert llm.pruefen(raw) == [("Hoffmann", "PERSON")]


class FakeServer:
    """Antwortet je Seite der Reihe nach mit den vorgegebenen Antworten und merkt sich jede Anfrage."""

    def __init__(self, answers: dict[str, list[str]], hold: str | None = None):
        self.answers = {k: list(v) for k, v in answers.items()}
        self.calls: list[tuple[str, list]] = []
        self.lock = threading.Lock()
        self.hold = hold
        self.released = threading.Event()

    def __call__(self, _url, _model, messages, timeout=300, schema=None):
        page = next(k for k in self.answers if k in messages[0]["content"])
        with self.lock:
            self.calls.append((page, messages))
            n = sum(1 for p, _ in self.calls if p == page)
        if page == self.hold and n > 1:
            assert self.released.wait(5), "die anderen Seiten kamen nicht durch"
        return self.answers[page][min(n, len(self.answers[page])) - 1]


def test_an_invalid_answer_is_sent_back_and_corrected(monkeypatch):
    fake = FakeServer({"Seite A": ["{kaputt", antwort(("Behrendt", "PERSON"))]})
    monkeypatch.setattr(llm, "frage", fake)
    with llm.Leser("http://127.0.0.1:1", "m") as leser:
        assert leser.lesen("Seite A").result(5) == [("Behrendt", "PERSON")]
    retry = fake.calls[1][1]
    assert retry[1] == {"role": "assistant", "content": "{kaputt"}
    assert retry[2]["role"] == "user" and "ungültig" in retry[2]["content"] and "JSON" in retry[2]["content"]


def test_other_pages_go_on_while_one_is_corrected(monkeypatch):
    fake = FakeServer({"Seite A": ["{kaputt", antwort(("Behrendt", "PERSON"))],
                       "Seite B": [antwort(("Hoffmann", "PERSON"))],
                       "Seite C": [antwort()]}, hold="Seite A")
    monkeypatch.setattr(llm, "frage", fake)
    with llm.Leser("http://127.0.0.1:1", "m", parallel=2) as leser:
        a, b, c = (leser.lesen(f"Seite {x}") for x in "ABC")
        assert b.result(5) == [("Hoffmann", "PERSON")] and c.result(5) == []
        fake.released.set()
        assert a.result(5) == [("Behrendt", "PERSON")]


def test_after_several_invalid_answers_the_page_fails_instead_of_passing(monkeypatch):
    fake = FakeServer({"Seite A": ["{kaputt"]})
    monkeypatch.setattr(llm, "frage", fake)
    with llm.Leser("http://127.0.0.1:1", "m") as leser:
        with pytest.raises(llm.UngueltigeAntwort):
            leser.lesen("Seite A").result(5)
    assert len(fake.calls) == llm.VERSUCHE


def test_the_request_asks_for_json_matching_the_schema(monkeypatch):
    sent = {}

    class Resp:
        headers = {"Content-Type": "application/json"}

        def __enter__(self):
            return self

        def __exit__(self, *a):
            pass

        def read(self):
            return json.dumps({"choices": [{"message": {"content": '{"schwaerzen": []}'}}]}).encode()

    def urlopen(req, timeout):
        sent.update(json.loads(req.data))
        return Resp()
    monkeypatch.setattr(llm.urllib.request, "urlopen", urlopen)
    assert llm.frage("http://127.0.0.1:1", "m", [{"role": "user", "content": "x"}]) == '{"schwaerzen": []}'
    schema = sent["response_format"]["json_schema"]["schema"]
    assert schema["required"] == ["schwaerzen"]
    assert set(schema["properties"]["schwaerzen"]["items"]["properties"]["kategorie"]["enum"]) == llm.KATEGORIEN
    assert sent["temperature"] == 0


def test_the_prompt_asks_for_everything_that_identifies_a_person():
    for word in ("PERSON", "ADRESSE", "KENNUMMER", "TELEFON", "Diagnosen", "JSON", "vollständig"):
        assert word in llm.PROMPT, word


def test_hesitant_tokens_make_a_finding_unsure():
    """Experimentell: Hat das Modell beim Schreiben eines Namens gezögert, gilt der Fund als unsicher."""
    import math
    pieces = [('{"schwaerzen": [{"text": "', 0.0), ("Beh", -0.01), ('rendt", "kategorie": "PERSON"}, ', 0.0),
              ('{"text": "', 0.0), ("Op", math.log(0.3)), ('fing", "kategorie": "ORT"}]}', -0.02)]
    raw = "".join(p for p, _ in pieces)
    hits = llm.pruefen(raw)
    p = llm.sicherheit(raw, pieces, hits)
    assert p[0] > 0.95 and abs(p[1] - 0.3) < 0.01


def test_the_reader_reports_how_sure_the_model_was(monkeypatch):
    import math
    raw = antwort(("Opfing", "ORT"))

    def frage(_u, _m, messages, timeout=300, wahrscheinlich=False):
        assert wahrscheinlich
        i = raw.index("Opfing")
        return raw, [(raw[:i], 0.0), ("Opfing", math.log(0.4)), (raw[i + 6:], 0.0)]
    monkeypatch.setattr(llm, "frage", frage)
    with llm.Leser("http://127.0.0.1:1", "m", sicherheit=True) as leser:
        [(text, cat, p)] = leser.lesen("Seite A").result(5)
    assert (text, cat) == ("Opfing", "ORT") and abs(p - 0.4) < 0.01


def test_the_page_image_goes_along_and_boxes_are_checked(monkeypatch):
    """Experimentell: das Modell sieht die Seite. Kästen in Tausendsteln, ein falscher Kasten geht zurück."""
    calls = []

    def frage(_u, _m, messages, timeout=300, wahrscheinlich=False, schema=llm.SCHEMA):
        calls.append((messages, schema))
        if len(calls) == 1:
            return json.dumps({"schwaerzen": [{"text": "Foto", "kategorie": "PERSON", "box": [500, 10, 400, 90]}]})
        return json.dumps({"schwaerzen": [{"text": "Dr. Quast", "kategorie": "PERSON", "box": [100, 200, 300, 250]},
                                          {"text": "Behrendt", "kategorie": "PERSON"}]})
    monkeypatch.setattr(llm, "frage", frage)
    with llm.Leser("http://127.0.0.1:1", "m") as leser:
        hits = leser.sehen("Seite A", b"\x89PNG").result(5)
    assert hits == [("Dr. Quast", "PERSON", [100, 200, 300, 250]), ("Behrendt", "PERSON", None)]
    first, schema = calls[0]
    parts = first[0]["content"]
    assert parts[0]["type"] == "text" and "Seite A" in parts[0]["text"] and "Handschrift" in parts[0]["text"]
    assert parts[1]["image_url"]["url"].startswith("data:image/png;base64,")
    assert "box" in schema["properties"]["schwaerzen"]["items"]["properties"]
    assert "box" in calls[1][0][2]["content"]
