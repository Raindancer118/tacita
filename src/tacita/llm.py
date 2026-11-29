"""Optionale zweite Meinung durch ein lokales Sprachmodell (Ollama, LM Studio, llama.cpp-Server).

Das Modell schlägt nur Textstellen vor. Geschwärzt wird deterministisch über die unscharfe Begriffssuche."""
from __future__ import annotations

import json
import re
import urllib.request
from urllib.parse import urlparse

from .netguard import is_local

PROMPT = """Du bekommst einen Ausschnitt aus einem deutschen medizinischen Dokument (Arztbrief, Befund, Rechnung).
Finde ALLE Angaben, mit denen sich eine Person identifizieren lässt: Namen von Patienten, Angehörigen, Ärzten und
Personal, Namen von Kliniken, Praxen, Laboren, Adressen, Orte, Telefonnummern, E-Mail-Adressen, Geburtsdaten,
Versicherten-, Patienten-, Fall-, Rechnungs- und Kontonummern.
Nicht dazu gehören: Diagnosen, Krankheitsnamen (auch Eponyme wie Morbus Parkinson), Medikamente, Laborwerte,
Fachabteilungen, Beträge, Behandlungsdaten.
Gib die Fundstellen exakt so zurück, wie sie im Text stehen, auch mit Tippfehlern.
Antworte nur mit JSON: {"funde": [{"text": "...", "kategorie": "PERSON|ORGANISATION|ADRESSE|ORT|TELEFON|EMAIL|GEBURTSDATUM|KENNUMMER"}]}

Text:
"""

KATEGORIEN = {"PERSON", "ORGANISATION", "ADRESSE", "ORT", "TELEFON", "EMAIL", "GEBURTSDATUM", "KENNUMMER"}


class LlmError(RuntimeError):
    pass


def check_endpoint(url: str):
    host = urlparse(url).hostname or ""
    if not is_local(host):
        raise LlmError(f"Sprachmodell-Adresse {url} ist nicht lokal. Erlaubt sind nur dieser Rechner und das Heimnetz.")


def ask(url: str, model: str, text: str, timeout: float = 300) -> list[tuple[str, str]]:
    check_endpoint(url)
    body = json.dumps({
        "model": model, "temperature": 0, "stream": False,
        "response_format": {"type": "json_object"},
        "messages": [{"role": "user", "content": PROMPT + text}],
    }).encode()
    req = urllib.request.Request(url.rstrip("/") + "/v1/chat/completions", body,
                                 {"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            content = json.loads(resp.read())["choices"][0]["message"]["content"]
    except Exception as e:
        raise LlmError(f"Sprachmodell nicht erreichbar: {e}") from e
    return parse(content)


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
    content = re.sub(r"<think>.*?</think>", "", content, flags=re.S)
    m = re.search(r"\{.*\}", content, re.S)
    if not m:
        return []
    try:
        data = json.loads(m.group(0))
    except json.JSONDecodeError:
        return []
    out = []
    for item in data.get("funde", []) if isinstance(data, dict) else []:
        if isinstance(item, dict) and isinstance(item.get("text"), str) and item["text"].strip():
            cat = str(item.get("kategorie", "")).upper()
            if cat in KATEGORIEN:  # unbekannte Kategorie: meist eine Halluzination, nicht schwärzen
                out.append((item["text"].strip(), cat))
    return out
