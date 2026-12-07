"""Optionale zweite Meinung durch ein lokales Sprachmodell (Ollama, LM Studio, llama.cpp-Server).

Das Modell schlägt nur Textstellen vor. Geschwärzt wird deterministisch über die unscharfe Begriffssuche."""
from __future__ import annotations

import json
import re
import urllib.error
import urllib.request
from urllib.parse import urlparse

from .netguard import is_local

PROMPT = """Du bekommst einen Ausschnitt aus einem deutschen medizinischen Dokument (Arztbrief, Befund, Rechnung).
Finde alle NAMEN darin:
- Personen: Patienten, Angehörige, Ärzte, Personal (auch einzelne Vor- oder Nachnamen)
- Einrichtungen: Kliniken, Praxen, Labore, Krankenkassen, Firmen
- Orte: Städte, Stadtteile, Straßennamen
Telefonnummern, E-Mails, Nummern und Daten erkennt ein anderes Programm, die gehören NICHT in die Antwort.
Ebenfalls nicht: Diagnosen, Krankheiten (auch Morbus Parkinson), Medikamente, Fachabteilungen, Berufsbezeichnungen.
Gib jeden Namen genau so zurück, wie er im Text steht, auch mit Tippfehlern, und jeden nur einmal.
Antworte mit einer Zeile je Name, sonst nichts:
PERSON: Name
ORGANISATION: Name
ORT: Name
Gibt es keine Namen, antworte mit KEINE.

Text:
"""

# llama.cpp-Grammatik: nur Zeilen »KATEGORIE: Name« oder KEINE. Ohne sie fängt Qwen3 an, laut nachzudenken,
# und verbraucht das ganze Antwortbudget. Fremde Server ignorieren das Feld.
GRAMMATIK = r"""root ::= "KEINE" | zeile+
zeile ::= ("PERSON" | "ORGANISATION" | "ORT") ": " [^\n]+ "\n"
"""

KATEGORIEN = {"PERSON", "ORGANISATION", "ADRESSE", "ORT", "TELEFON", "EMAIL", "GEBURTSDATUM", "KENNUMMER"}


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


def ask(url: str, model: str, text: str, timeout: float = 300) -> list[tuple[str, str]]:
    check_endpoint(url)
    body = json.dumps({
        "model": model, "temperature": 0, "stream": True, "max_tokens": 400, "grammar": GRAMMATIK,
        "messages": [{"role": "user", "content": PROMPT + text}],
    }).encode()
    req = urllib.request.Request(url.rstrip("/") + "/v1/chat/completions", body,
                                 {"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            content = _read_until_repeat(resp)
    except Exception as e:
        raise LlmError(f"Sprachmodell nicht erreichbar: {e}") from e
    return parse(content)


def _read_until_repeat(resp) -> str:
    """Liest gestreamte Antworten (SSE) Zeile für Zeile und hört bei der ersten wiederholten Zeile auf: dann ist
    die Liste fertig und das Modell läuft nur noch im Kreis. Server ohne Streaming liefern einfach JSON."""
    if "event-stream" not in (resp.headers.get("Content-Type") or ""):
        return json.loads(resp.read())["choices"][0]["message"]["content"] or ""
    text, seen, checked = "", set(), 0
    for raw in resp:
        line = raw.decode("utf-8", "replace").strip()
        if not line.startswith("data:"):
            continue
        data = line[5:].strip()
        if data == "[DONE]":
            break
        try:
            delta = json.loads(data)["choices"][0].get("delta", {}).get("content") or ""
        except (json.JSONDecodeError, KeyError, IndexError):
            continue
        text += delta
        done = text.split("\n")[:-1]  # fertige Zeilen, die letzte ist noch unvollständig
        for i in range(checked, len(done)):
            key = done[i].strip()
            if key and key in seen:
                return "\n".join(done[:i])  # Wiederholung: Verbindung schließen beendet auch die Erzeugung
            seen.add(key)
        checked = len(done)
    return text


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


def parse(content: str) -> list[tuple[str, str]]:
    """Zeilenform »PERSON: Name« (knapp, schnell zu schreiben) oder das frühere JSON."""
    content = re.sub(r"<think>.*?</think>", "", content, flags=re.S)
    m = re.search(r"\{.*\}", content, re.S)
    if m:
        try:
            data = json.loads(m.group(0))
        except json.JSONDecodeError:
            data = None
        if isinstance(data, dict):
            out = []
            for item in data.get("funde", []):
                if isinstance(item, dict) and isinstance(item.get("text"), str) and item["text"].strip():
                    cat = str(item.get("kategorie", "")).upper()
                    if cat in KATEGORIEN:  # unbekannte Kategorie: meist eine Halluzination, nicht schwärzen
                        out.append((item["text"].strip(), cat))
            return out
    out = []
    for line in content.splitlines():
        m = re.match(r"\s*[-*•]?\s*([A-ZÄÖÜa-zäöü]+)\s*:\s*(.+?)\s*$", line)
        if m and m.group(1).upper() in KATEGORIEN and m.group(2).strip(" ,;") \
                and m.group(2).strip(" ,;").upper() != "KEINE":
            out.append((m.group(2).strip(" ,;"), m.group(1).upper()))
    return out
