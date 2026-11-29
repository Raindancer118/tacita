"""Ersatzwerte statt Platzhalter ("hiding in plain sight").

Rutscht ein echter Name durch, steht er zwischen lauter erfundenen, gleich aussehenden Namen und ist nicht mehr als
echt erkennbar. Vgl. Carrell et al. und die Markov-Surrogate-Studie (Electronics 2025, PMC12536513).
Ersatzwerte sind je Entität im ganzen Bestand gleich und aus einem geheimen Schlüssel des Arbeitsordners abgeleitet.
Daten und seltene Erkrankungen werden nie erfunden, dort bleibt der Platzhalter.
"""
from __future__ import annotations

import hashlib
import hmac
import random
import re
import secrets
from pathlib import Path

VORNAMEN = """Anna Lena Marie Sophie Julia Laura Lea Hannah Sarah Lisa Katharina Johanna Clara Emma Mia Paula Nina Carla
Helga Ingrid Renate Ursula Brigitte Monika Gisela Elke Petra Sabine Andrea Claudia Martina Susanne Birgit Heike Anke
Ayşe Fatma Zeynep Elif Merve Olga Natalia Irina Agnieszka Katarzyna Maria Elena Fatima Amira Mei Lin Yuki Thi Hoa
Lukas Leon Paul Jonas Felix Maximilian Elias Noah Ben Finn Tim Jan Moritz Niklas David Tobias Florian Sebastian
Klaus Jürgen Wolfgang Peter Michael Thomas Andreas Stefan Frank Uwe Rainer Dieter Horst Manfred Werner Günter Heinz
Mehmet Mustafa Ahmet Emre Murat Ali Omar Karim Igor Dmitri Sergej Piotr Tomasz Marek Luca Marco Jan Wei Minh Kenji""".split()
NACHNAMEN = """Müller Schmidt Schneider Fischer Weber Meyer Wagner Becker Schulz Hoffmann Schäfer Koch Bauer Richter Klein
Wolf Schröder Neumann Schwarz Zimmermann Braun Krüger Hofmann Hartmann Lange Schmitt Werner Schmitz Krause Meier Lehmann
Schmid Schulze Maier Köhler Herrmann König Walter Mayer Huber Kaiser Fuchs Peters Lang Scholz Möller Weiß Jung Hahn
Schubert Vogel Friedrich Keller Günther Frank Berger Winkler Roth Beck Lorenz Baumann Franke Albrecht Schuster Simon
Ludwig Böhm Winter Kraus Martin Schumacher Krämer Vogt Stein Jäger Otto Sommer Groß Seidel Heinrich Brandt Haas
Schreiber Graf Schulte Dietrich Ziegler Kuhn Kühn Pohl Engel Horn Busch Bergmann Thomas Voigt Sauer Arnold Wolff
Yılmaz Kaya Demir Şahin Çelik Yıldız Öztürk Aydın Özdemir Arslan Doğan Kılıç Nowak Kowalski Wiśniewski Wójcik Kamińska
Ivanov Petrov Smirnov Popescu Rossi Russo Ferrari Esposito García Martínez Nguyen Tran Pham Le Wang Li Zhang Chen
Liu Kim Park Lee Tanaka Sato Haddad Khoury Hassan Ibrahim Rahman Kovač Horvat Novak Papadopoulos Jansen""".split()
ORTE = """Achern Alfeld Altdorf Anklam Arnsberg Aurich Backnang Bergheim Bingen Borken Bruchsal Bünde Celle Coesfeld
Dachau Delmenhorst Detmold Dillingen Döbeln Dorsten Eberswalde Emden Emmendingen Erding Eschwege Euskirchen Freising
Friedberg Fulda Geldern Gifhorn Goslar Greiz Gütersloh Hameln Hanau Hattingen Heide Herford Hof Husum Itzehoe Jever
Kamenz Kempten Kleve Korbach Landau Leer Lemgo Lingen Lörrach Lüneburg Meppen Minden Mosbach Nauen Nienburg Nordhorn
Oberursel Olpe Peine Pirna Plauen Prenzlau Rastatt Rheine Riesa Rinteln Saalfeld Schwerte Seesen Siegburg Soest
Stade Sulingen Torgau Uelzen Vechta Verden Waren Weiden Wesel Winsen Wismar Zeitz Zittau""".split()
STRASSEN = """Ahornweg Amselstraße Birkenallee Blumenstraße Brunnenweg Buchenring Dorfstraße Eichendorffstraße Feldweg
Fliederweg Gartenstraße Goethestraße Grüner Weg Hauptstraße Heideweg Hochstraße Kirchgasse Lessingstraße Lindenstraße
Mühlenweg Parkstraße Rosenweg Schillerstraße Schulstraße Sonnenhang Tannenweg Talstraße Uferweg Waldstraße
Wiesengrund""".replace("Grüner Weg", "Grüner_Weg").split()
STRASSEN = [s.replace("_", " ") for s in STRASSEN]
GATTUNG = re.compile(r"(?i)^(?:klinikum|klinik|kliniken|krankenhaus|kreiskrankenhaus|praxis|gemeinschaftspraxis|mvz|"
                     r"labor|apotheke|zentrum|universitätsklinikum|uniklinik|hospital|clinic|medical|center|centre|"
                     r"st\.|sankt|am|an|der|die|das|im|in|für|und|of|the|and|dr\.|med\.)$")
OHNE_ERSATZ = {"GEBURTSDATUM", "DATUM", "SELTENE_ERKRANKUNG", "BEGRIFF", "GESCHWAERZT"}


class Surrogates:
    def __init__(self, key_path: Path):
        key_path.parent.mkdir(parents=True, exist_ok=True)
        if not key_path.exists():
            key_path.write_bytes(secrets.token_bytes(32))
        self.key = key_path.read_bytes()

    def _rng(self, entity: str, salt: str = "") -> random.Random:
        digest = hmac.new(self.key, f"{entity}|{salt}".encode(), hashlib.sha256).digest()
        return random.Random(int.from_bytes(digest, "big"))

    def value(self, category: str, entity: str, original: str) -> str:
        if category in OHNE_ERSATZ:
            return f"[{category}]"
        rng = self._rng(entity)
        if category == "PERSON":
            return self._person(rng, original)
        if category in ("ORT",):
            return rng.choice(ORTE)
        if category == "ORGANISATION":
            words = original.split()
            return " ".join(w if GATTUNG.match(w) else self._rng(entity, w).choice(ORTE) for w in words) \
                or rng.choice(ORTE)
        if category == "ADRESSE":
            return self._address(rng, original)
        if category == "EMAIL":
            return f"{rng.choice(VORNAMEN).lower()}.{rng.choice(NACHNAMEN).lower()}@mail-{rng.randint(10, 99)}.de"\
                .translate(str.maketrans("äöüşçğıéáńśłý", "aousçgieanslý"))
        if category == "URL":
            return f"www.{rng.choice(ORTE).lower()}-praxis.de"
        return _same_shape(rng, original)  # Telefon, Kennnummern, IBAN

    def _person(self, rng: random.Random, original: str) -> str:
        first, last = rng.choice(VORNAMEN), rng.choice(NACHNAMEN)
        parts = [p for p in re.split(r"[\s,]+", original) if p]
        if "," in original and len(parts) >= 2:
            return f"{last}, {first}"
        if len(parts) == 1:
            return last
        if re.fullmatch(r"[A-ZÄÖÜ]\.(?:-[A-ZÄÖÜ]\.)?", parts[0]):
            return f"{first[0]}. {last}"
        return f"{first} {last}"

    def _address(self, rng: random.Random, original: str) -> str:
        m = re.match(r"((?:[A-Z]{1,2}-)?)(\d{4,5})(\s.*)?$", original.strip())
        if m:
            plz = "".join(str(rng.randint(0, 9)) for _ in m.group(2))
            return f"{m.group(1)}{plz}" + (f" {rng.choice(ORTE)}" if m.group(3) else "")
        if re.search(r"\d", original):
            return f"{rng.choice(STRASSEN)} {rng.randint(1, 180)}{rng.choice(['', '', '', 'a', 'b'])}"
        return rng.choice(STRASSEN)


def _same_shape(rng: random.Random, original: str) -> str:
    """Ziffern bleiben Ziffern, Buchstaben Buchstaben, Trennzeichen bleiben. IBAN-Länderkennung bleibt."""
    out = []
    keep_prefix = 2 if re.match(r"[A-Z]{2}\d{2}", original) else 0
    for i, c in enumerate(original):
        if i < keep_prefix:
            out.append(c)
        elif c.isdigit():
            out.append(str(rng.randint(0, 9)))
        elif c.isalpha():
            out.append(rng.choice("ABCDEFGHJKLMNPRSTUVWXYZ") if c.isupper() else rng.choice("abcdefghkmnprstuvwxyz"))
        else:
            out.append(c)
    result = "".join(out)
    return result if result != original else _same_shape(random.Random(rng.random()), original)
