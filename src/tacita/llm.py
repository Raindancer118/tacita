"""Optionale zweite Meinung durch ein lokales Sprachmodell (Ollama, LM Studio, llama.cpp-Server).

Das Modell liest jede Seite ganz und nennt in JSON, was geschwärzt wird. Die Balken setzt Tacita selbst: jede genannte
Stelle wird über die unscharfe Begriffssuche im Seitentext gefunden, auch mit Lesefehlern."""
from __future__ import annotations

import json
import math
import re
import urllib.error
import urllib.request
from urllib.parse import urlparse

from .netguard import is_local

PROMPT = """Du schwärzt ein deutsches medizinisches Dokument (Arztbrief, Befund, Rechnung) nach DSGVO. Lies die Seite
vollständig, Zeile für Zeile, auch Kopf- und Fußzeilen, Adressfelder, Tabellen und Unterschriften.
Finde jede Angabe, die einen Menschen erkennbar macht:
- PERSON: Patienten, Angehörige, Ärzte, Personal, auch einzelne Vor- oder Nachnamen und Namenskürzel
- ORGANISATION: Kliniken, Praxen, Labore, Krankenkassen, Firmen, Schulen, Arbeitgeber
- ORT: Städte, Stadtteile, Gemeinden
- ADRESSE: Straße mit Hausnummer, Postleitzahl, Postfach
- KENNUMMER: Versicherten-, Patienten-, Fall-, Akten-, Rechnungs- und Auftragsnummern, Kennzeichen
- TELEFON, EMAIL, IBAN, URL
- GEBURTSDATUM
Nicht schwärzen: Diagnosen, Krankheiten (auch Eigennamen wie Morbus Parkinson), Medikamente, Laborwerte, Beträge,
Fachabteilungen und Berufsbezeichnungen ohne Namen, Behandlungsdaten.
Gib jede Angabe genau so zurück, wie sie im Text steht, auch mit Tipp- und Lesefehlern, und jede nur einmal.
Im Zweifel schwärzen: eine Angabe zu viel ist besser als eine zu wenig.
Antworte nur mit JSON in dieser Form, ohne weiteren Text:
{"schwaerzen": [{"text": "Hans Behrendt", "kategorie": "PERSON"}]}
Gibt es nichts zu schwärzen: {"schwaerzen": []}

Seite:
"""

KORREKTUR = """Deine Antwort war ungültig: {fehler}
Antworte noch einmal auf dieselbe Seite, nur mit gültigem JSON in der Form
{{"schwaerzen": [{{"text": "...", "kategorie": "PERSON"}}]}}, jede Angabe nur einmal, ohne weiteren Text."""

PROMPT_BILD = PROMPT.replace("Seite:\n", "") + """
Du siehst die Seite zusätzlich als Bild. Achte besonders auf das, was die Texterkennung unten nicht oder falsch
gelesen hat: Handschrift, Stempel, Unterschriften mit lesbarem Namen, Etiketten, Fotos von Menschen.
Gib für solche Stellen zusätzlich "box" an: [x0, y0, x1, y1] in Tausendsteln der Bildbreite und -höhe, links oben
ist [0, 0]. Ein Foto eines Menschen bekommt den Text "Foto" und die Kategorie PERSON.
Beispiel: {"schwaerzen": [{"text": "Dr. Quast", "kategorie": "PERSON", "box": [120, 840, 380, 880]}]}

Text der Seite laut Texterkennung:
"""

KORREKTUR_BOX = """ Ein "box" ist eine Liste aus vier ganzen Zahlen [x0, y0, x1, y1] zwischen 0 und 1000 mit x0 < x1
und y0 < y1."""

PROMPT_ANGRIFF = """Du prüfst einen geschwärzten deutschen medizinischen Text auf Datenschutz. Geschwärztes steht dort
als Platzhalter wie [PATIENT], [PERSON_1] oder [ADRESSE_2]. Versuche, die Menschen im Text trotzdem wiederzuerkennen,
so wie es ein Nachbar, Kollege oder Journalist mit diesem Text könnte.
Melde jede Stelle im Klartext, die allein oder zusammen mit anderen verrät, um wen es geht: übersehene Namen,
Spitznamen, Adressen, Kennnummern, seltene Berufe oder Ämter mit Ort, Arbeitgeber, Vereine, auffällige Ereignisse,
genaue Daten mit Bezug zur Person.
Nicht melden: Platzhalter in eckigen Klammern, Diagnosen, Medikamente, Laborwerte, Fachabteilungen.
Gib jede Stelle wörtlich zurück, wie sie im Text steht, mit einem kurzen Grund.
Antworte nur mit JSON: {"hinweise": [{"text": "einziger Hufschmied in Wiesbrock", "grund": "seltener Beruf mit Ort"}]}
Findest du nichts: {"hinweise": []}

Text:
"""

KORREKTUR_ANGRIFF = """Deine Antwort war ungültig: {fehler}
Antworte noch einmal auf denselben Text, nur mit gültigem JSON in der Form
{{"hinweise": [{{"text": "...", "grund": "..."}}]}}, ohne weiteren Text."""

KATEGORIEN = {"PERSON", "ORGANISATION", "ORT", "ADRESSE", "KENNUMMER", "TELEFON", "EMAIL", "IBAN", "URL",
              "GEBURTSDATUM"}

# llama.cpp macht daraus eine Grammatik: das Modell kann dann nur Text in dieser Form erzeugen. Abgeschnittene
# Antworten (Wiederholungsschleife bis max_tokens) und fremde Server ohne Schema-Unterstützung fängt pruefen().
SCHEMA = {"type": "object", "required": ["schwaerzen"], "additionalProperties": False, "properties": {
    "schwaerzen": {"type": "array", "items": {
        "type": "object", "required": ["text", "kategorie"], "additionalProperties": False,
        "properties": {"text": {"type": "string", "minLength": 1, "maxLength": 120},
                       "kategorie": {"type": "string", "enum": sorted(KATEGORIEN)}}}}}}
SCHEMA_BILD = json.loads(json.dumps(SCHEMA))
SCHEMA_BILD["properties"]["schwaerzen"]["items"]["properties"]["box"] = {
    "type": "array", "minItems": 4, "maxItems": 4, "items": {"type": "integer", "minimum": 0, "maximum": 1000}}
SCHEMA_ANGRIFF = {"type": "object", "required": ["hinweise"], "additionalProperties": False, "properties": {
    "hinweise": {"type": "array", "items": {
        "type": "object", "required": ["text", "grund"], "additionalProperties": False,
        "properties": {"text": {"type": "string", "minLength": 1, "maxLength": 160},
                       "grund": {"type": "string", "maxLength": 160}}}}}}
VERSUCHE = 3  # erste Antwort plus zwei Korrekturen, danach muss ein Mensch drüberschauen
MAX_TOKENS = 1500


class LlmError(RuntimeError):
    pass


def check_endpoint(url: str):
    host = urlparse(url).hostname or ""
    if not is_local(host):
        raise LlmError(f"Sprachmodell-Adresse {url} ist nicht lokal. Erlaubt sind nur dieser Rechner und das Heimnetz.")


def reachable(url: str, timeout: float = 5) -> bool:
    """Antwortet dort überhaupt ein Server? Jede HTTP-Antwort zählt, auch 404."""
    try:
        check_endpoint(url)
        with urllib.request.urlopen(url.rstrip("/") + "/v1/models", timeout=timeout):
            return True
    except urllib.error.HTTPError:
        return True
    except (OSError, LlmError, ValueError):
        return False


class UngueltigeAntwort(LlmError):
    def __init__(self, fehler: str, raw: str = ""):
        super().__init__(f"Antwort des Sprachmodells ungültig: {fehler}")
        self.fehler, self.raw = fehler, raw


def frage(url: str, model: str, messages: list[dict], timeout: float = 300, wahrscheinlich: bool = False,
          schema: dict = SCHEMA):
    """Eine Anfrage, Antwort als Rohtext. JSON-Schema ist gesetzt, damit llama.cpp nur gültige Form erzeugt.
    wahrscheinlich: zusätzlich die Stücke der Antwort mit ihrer Log-Wahrscheinlichkeit, (text, [(stück, lp)])."""
    check_endpoint(url)
    body = json.dumps({
        "model": model, "temperature": 0, "stream": True, "max_tokens": MAX_TOKENS, "messages": messages,
        "response_format": {"type": "json_schema", "json_schema": {"name": "schwaerzen", "schema": schema}},
        **({"logprobs": True} if wahrscheinlich else {}),
    }).encode()
    req = urllib.request.Request(url.rstrip("/") + "/v1/chat/completions", body,
                                 {"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            text, pieces = _bis_zur_wiederholung(resp)
    except Exception as e:
        raise LlmError(f"Sprachmodell nicht erreichbar: {e}") from e
    return (text, pieces) if wahrscheinlich else text


_EINTRAG = re.compile(r"\{[^{}]*\}")


def _bis_zur_wiederholung(resp) -> tuple[str, list[tuple[str, float]]]:
    """Liest gestreamte Antworten (SSE) und hört beim ersten wiederholten Eintrag auf: dann ist die Liste fertig und
    das Modell läuft nur noch im Kreis. Die Liste bis dahin wird geschlossen und gilt. Ohne Streaming: JSON."""
    if "event-stream" not in (resp.headers.get("Content-Type") or ""):
        choice = json.loads(resp.read())["choices"][0]
        return choice["message"]["content"] or "", _stuecke(choice)
    text, seen, pos, pieces = "", set(), 0, []
    for raw in resp:
        line = raw.decode("utf-8", "replace").strip()
        if not line.startswith("data:"):
            continue
        data = line[5:].strip()
        if data == "[DONE]":
            break
        try:
            choice = json.loads(data)["choices"][0]
            text += choice.get("delta", {}).get("content") or ""
            pieces += _stuecke(choice)
        except (json.JSONDecodeError, KeyError, IndexError):
            continue
        for m in _EINTRAG.finditer(text, pos):
            key = re.sub(r"\s+", "", m.group())
            if key in seen:  # Verbindung schließen beendet auch die Erzeugung
                return text[:m.start()].rstrip().rstrip(",") + "]}", pieces
            seen.add(key)
            pos = m.end()
    return text, pieces


def _stuecke(choice: dict) -> list[tuple[str, float]]:
    lp = choice.get("logprobs") or {}
    return [(t.get("token", ""), float(t.get("logprob", 0.0))) for t in lp.get("content") or []]


def sicherheit(raw: str, pieces: list[tuple[str, float]], hits: list[tuple[str, str]]) -> list[float]:
    """Je Fund die kleinste Wahrscheinlichkeit der Token, aus denen sein Text besteht: Zögern beim Namen
    heißt, das Modell war sich nicht sicher. Ohne Angaben vom Server 1.0."""
    spans, pos = [], 0
    for p, lp in pieces:
        spans.append((pos, pos + len(p), lp))
        pos += len(p)
    out, start = [], 0
    for text, _cat in hits:
        i = raw.find(json.dumps(text, ensure_ascii=False)[1:-1], start)
        if i < 0 or not spans:
            out.append(1.0)
            continue
        j = i + len(text)
        lps = [lp for a, b, lp in spans if a < j and b > i]
        out.append(round(math.exp(min(lps)), 3) if lps else 1.0)
        start = j
    return out


def pruefen(raw: str, bild: bool = False) -> list[tuple]:
    """Antwort gegen das Schema prüfen. Wirft UngueltigeAntwort mit einem Satz, den das Modell verstehen kann."""
    data = _json(raw)
    if not isinstance(data, dict) or not isinstance(data.get("schwaerzen"), list):
        raise UngueltigeAntwort('es fehlt die Liste "schwaerzen" auf oberster Ebene', raw)
    out = []
    for i, item in enumerate(data["schwaerzen"], 1):
        if not isinstance(item, dict) or not isinstance(item.get("text"), str):
            raise UngueltigeAntwort(f'Eintrag {i} hat kein Feld "text" mit einer Zeichenkette', raw)
        cat = str(item.get("kategorie", "")).upper()
        if cat not in KATEGORIEN:
            raise UngueltigeAntwort(f'Eintrag {i} hat die unbekannte Kategorie "{item.get("kategorie")}", erlaubt: '
                                    + ", ".join(sorted(KATEGORIEN)), raw)
        hit = (item["text"].strip(), cat)
        if bild:
            box = item.get("box")
            if box is not None and not (isinstance(box, list) and len(box) == 4
                                        and all(isinstance(v, int) and 0 <= v <= 1000 for v in box)
                                        and box[0] < box[2] and box[1] < box[3]):
                raise UngueltigeAntwort(f'Eintrag {i} hat einen ungültigen "box" {box}.' + KORREKTUR_BOX, raw)
            hit += (box,)
        if hit[0] and hit not in out:
            out.append(hit)
    return out


def _json(raw: str):
    content = re.sub(r"<think>.*?</think>", "", raw, flags=re.S).strip()
    content = re.sub(r"^```(?:json)?\s*|\s*```$", "", content)
    try:
        return json.loads(content)
    except json.JSONDecodeError as e:
        raise UngueltigeAntwort(f"kein gültiges JSON ({e.msg}, Zeichen {e.pos})", raw) from None


def pruefen_angriff(raw: str) -> list[tuple[str, str]]:
    data = _json(raw)
    if not isinstance(data, dict) or not isinstance(data.get("hinweise"), list):
        raise UngueltigeAntwort('es fehlt die Liste "hinweise" auf oberster Ebene', raw)
    out = []
    for i, item in enumerate(data["hinweise"], 1):
        if not isinstance(item, dict) or not isinstance(item.get("text"), str):
            raise UngueltigeAntwort(f'Eintrag {i} hat kein Feld "text" mit einer Zeichenkette', raw)
        hit = (item["text"].strip(), str(item.get("grund") or "").strip())
        if hit[0] and hit not in out:
            out.append(hit)
    return out


# Art der Anfrage: Schema, Prüfung der Antwort, Korrekturtext
_ARTEN = {"bild": (SCHEMA_BILD, lambda raw: pruefen(raw, bild=True), KORREKTUR),
          "angriff": (SCHEMA_ANGRIFF, pruefen_angriff, KORREKTUR_ANGRIFF)}


class Leser:
    """Schickt Seiten parallel an das Sprachmodell. Eine ungültige Antwort geht mit der Fehlermeldung zurück an das
    Modell, hinten in die Warteschlange: die übrigen Seiten laufen derweil weiter.
    `with Leser(url, model) as l: l.lesen(text).result()`"""

    def __init__(self, url: str, model: str, parallel: int = 2, sicherheit: bool = False):
        from concurrent.futures import ThreadPoolExecutor
        self.url, self.model, self.sicherheit = url, model, sicherheit
        self.pool = ThreadPoolExecutor(parallel, thread_name_prefix="sprachmodell")

    def lesen(self, text: str):
        from concurrent.futures import Future
        fut: Future = Future()
        self._los(fut, [{"role": "user", "content": PROMPT + text}], 1)
        return fut

    def sehen(self, text: str, png: bytes):
        """Experimentell: die Seite zusätzlich als Bild. Ergebnis (text, kategorie, box oder None)."""
        import base64
        from concurrent.futures import Future
        fut: Future = Future()
        url = "data:image/png;base64," + base64.b64encode(png).decode()
        self._los(fut, [{"role": "user", "content": [{"type": "text", "text": PROMPT_BILD + text},
                                                      {"type": "image_url", "image_url": {"url": url}}]}], 1, "bild")
        return fut

    def angreifen(self, text: str):
        """Experimentell: im geschwärzten Text nach Stellen suchen, die die Person verraten. [(text, grund)]"""
        from concurrent.futures import Future
        fut: Future = Future()
        self._los(fut, [{"role": "user", "content": PROMPT_ANGRIFF + text}], 1, "angriff")
        return fut

    def _los(self, fut, messages, n, art=None):
        try:
            self.pool.submit(self._versuch, fut, messages, n, art)
        except RuntimeError as e:  # Pool schon geschlossen: Lauf angehalten
            fut.set_exception(LlmError(str(e)))

    def _versuch(self, fut, messages, n, art=None):
        if fut.cancelled():
            return
        korrektur = KORREKTUR
        try:
            if art:
                schema, pruefe, korrektur = _ARTEN[art]
                raw = frage(self.url, self.model, messages, schema=schema)
                fut.set_result(pruefe(raw))
            elif self.sicherheit:
                raw, pieces = frage(self.url, self.model, messages, wahrscheinlich=True)
                hits = pruefen(raw)
                fut.set_result([(t, c, p) for (t, c), p in zip(hits, sicherheit(raw, pieces, hits))])
            else:
                raw = frage(self.url, self.model, messages)
                fut.set_result(pruefen(raw))
        except UngueltigeAntwort as e:
            if n >= VERSUCHE:
                fut.set_exception(e)
            else:
                self._los(fut, messages[:1] + [{"role": "assistant", "content": raw},
                                               {"role": "user", "content": korrektur.format(fehler=e.fehler)}], n + 1,
                          art)
        except BaseException as e:  # noqa: BLE001 - landet beim Aufrufer
            fut.set_exception(e)

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.pool.shutdown(wait=False, cancel_futures=True)


def chunks(text: str, limit: int) -> list[str]:
    """Text an Zeilengrenzen in Stücke von höchstens limit Zeichen, damit nichts über den Kontext hinausläuft."""
    out, cur = [], ""
    for line in text.splitlines(keepends=True):
        while len(line) > limit:  # eine einzelne Riesenzeile hart teilen
            out += [cur] if cur else []
            cur, out = "", out + [line[:limit]]
            line = line[limit:]
        if len(cur) + len(line) > limit:
            out.append(cur)
            cur = ""
        cur += line
    return [c for c in out + [cur] if c.strip()]


def answer(url: str, model: str, prompt: str, timeout: float = 120) -> str:
    """Freie, kurze Antwort (Gegenlesen: ja oder nein). Wenige Tokens, deshalb auch auf der CPU schnell."""
    check_endpoint(url)
    body = json.dumps({"model": model, "temperature": 0, "stream": False, "max_tokens": 8,
                       "messages": [{"role": "user", "content": prompt}]}).encode()
    req = urllib.request.Request(url.rstrip("/") + "/v1/chat/completions", body,
                                 {"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read())["choices"][0]["message"]["content"] or ""
    except Exception as e:
        raise LlmError(f"Sprachmodell nicht erreichbar: {e}") from e
