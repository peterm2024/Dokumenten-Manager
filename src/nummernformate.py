"""
Deutsche Nummern nach ihrem Schema erkennen (FAHRPLAN Etappe 16 Einschub D, Idee Peter 27.11.2026: „Die sind eigentlich
immer nach einem bestimmten Schema aufgebaut und haben idR auch eine bestimmte Länge“).

Für den Ordner-Steckbrief (ordner_steckbrief.anzeige): Die Texterkennung verwechselt bei niedriger Auflösung D, O und 0
(und I/1, S/5, B/8, Z/2). Aus dem Vergleichsschlüssel, in dem diese Zeichen als Ziffer stehen, baut `lesarten` die
Schreibweisen nach jedem passenden Schema zurück; wo das Schema eine Prüfziffer hat, entscheidet sie. `bestimme` nennt
das Format für die Anzeige („USt-IdNr.“ statt „Kennung“).

Formate, die nur an ihrer Form zu erkennen wären und dabei wie eine gewöhnliche Kundennummer aussehen (Steuer-ID: 11
Ziffern, Versichertennummer: Buchstabe + 9 Ziffern), gelten nur mit gültiger Prüfziffer. Die Prüfziffer-Verfahren sind
an veröffentlichten Beispielnummern geprüft (tests/test_nummernformate.py). Die Prüfdokumente haben erfundene Nummern
ohne gültige Prüfziffer - USt-IdNr., Gläubiger-ID und Steuernummer erkennt die Form trotzdem.

Nur Standardbibliothek (tests/test_modulgrenzen.py); kennt nur Zeichenketten, keine Dokumente.
"""

import re

# Die Ziffer, als die die Texterkennung einen Buchstaben liest
VERWECHSLUNG = str.maketrans("ODQILSBZ", "00011582")


def _mod97(text):
    return int("".join(str(int(z, 36)) for z in text)) % 97


def _mod11_10(ziffern):
    """Prüfziffer nach ISO 7064 MOD 11,10 (USt-IdNr., Steuer-ID)."""
    produkt = 10
    for z in ziffern:
        summe = (int(z) + produkt) % 10 or 10
        produkt = (2 * summe) % 11
    pruef = 11 - produkt
    return 0 if pruef == 10 else pruef


def _iban_ok(w):
    return _mod97(w[4:] + w[:4]) == 1


def _ust_ok(w):
    return _mod11_10(w[2:10]) == int(w[10])


def _glaeubiger_ok(w):
    return _mod97(w[7:] + w[:4]) == 1               # der Geschäftsbereich (Stelle 5-7) zählt nicht mit


def _steuer_id_ok(w):
    erste = w[:10]
    haeufig = sorted(erste.count(z) for z in set(erste))
    # genau eine Ziffer kommt zwei- oder dreimal vor, die übrigen einmal (Aufbau der Steuer-ID seit 2016)
    return w[0] != "0" and haeufig[-1] in (2, 3) and haeufig[:-1] == [1] * (len(haeufig) - 1) \
        and _mod11_10(erste) == int(w[10])


def _kvnr_ok(w):
    zahl = f"{ord(w[0]) - 64:02d}" + w[1:9]
    summe = 0
    for i, z in enumerate(zahl):
        produkt = int(z) * (1 if i % 2 == 0 else 2)
        summe += produkt // 10 + produkt % 10
    return summe % 10 == int(w[9])


class Format:
    """
    :param name: Anzeige im Steckbrief
    :param vorlage: je Stelle ein fester Buchstabe, „9“ für eine Ziffer oder „A“ für einen Buchstaben
    :param pruefe: Prüfziffer-Test oder None (dann zählt nur die Form)
    :param nur_gueltig: das Format gilt nur mit gültiger Prüfziffer (Form allein zu häufig)
    :param gruppen: Anzeige in Vierergruppen (IBAN)
    """

    def __init__(self, name, vorlage, pruefe=None, nur_gueltig=False, gruppen=False):
        self.name, self.vorlage, self.pruefe = name, vorlage, pruefe
        self.nur_gueltig, self.gruppen = nur_gueltig, gruppen
        muster = "".join("\\d" if z == "9" else "[A-Z]" if z == "A" else re.escape(z) for z in vorlage)
        self._form = re.compile(muster)

    def passt(self, kompakt):
        """None: passt nicht; sonst True/False = Prüfziffer gültig (ohne Prüfziffer: True)."""
        if not self._form.fullmatch(kompakt):
            return None
        gueltig = self.pruefe(kompakt) if self.pruefe else True
        return None if self.nur_gueltig and not gueltig else gueltig

    def anzeige(self, kompakt):
        return " ".join(kompakt[i:i + 4] for i in range(0, len(kompakt), 4)) if self.gruppen else kompakt

    def aus_dem_schluessel(self, schluessel):
        """
        Die Schreibweise nach dieser Vorlage, die den Schlüssel ergibt, oder None. Zurückgewonnen werden nur FESTE
        Buchstaben der Vorlage (das „DE“, das „ZZZ“). Wo irgendein Buchstabe stehen darf, erfindet sie keinen: Am
        Korpus wurde sonst aus der Ziffernfolge „0123456789“ eine „Versichertennummer“ D123456789, weil eine der drei
        Lesarten (O, D, Q) die Prüfziffer zufällig bestand.
        """
        if len(schluessel) != len(self.vorlage):
            return None
        aus = []
        for soll, ist in zip(self.vorlage, schluessel):
            if soll == "9" and ist.isdigit():
                aus.append(ist)
            elif soll == "A":
                aus.append(ist)                      # ob das ein Buchstabe ist, prüft danach `passt` (die Form)
            elif soll not in "9A" and soll.translate(VERWECHSLUNG) == ist:
                aus.append(soll)
            else:
                return None
        return "".join(aus)


# Reihenfolge = Vorrang, wenn eine Schreibweise auf mehrere passt
FORMATE = (
    Format("IBAN", "DE" + "9" * 20, _iban_ok, gruppen=True),
    Format("Gläubiger-ID", "DE99ZZZ" + "9" * 11, _glaeubiger_ok),
    Format("USt-IdNr.", "DE" + "9" * 9, _ust_ok),
    Format("Steuer-ID", "9" * 11, _steuer_id_ok, nur_gueltig=True),
    Format("Versichertennr.", "A" + "9" * 9, _kvnr_ok, nur_gueltig=True),
)
# Steuernummer: je Bundesland anders gegliedert, ohne Prüfziffer - erkannt nur in der Schreibweise mit Schrägstrichen
STEUERNUMMER = re.compile(r"\d{2,3}/\d{3,4}/\d{4,5}")
_ANDERE_IBAN = re.compile(r"[A-Z]{2}\d{2}[A-Z0-9]{11,30}")     # IBAN anderer Länder: nur die Prüfziffer


def kompakt(wert):
    """Ohne Trennzeichen (Leerzeichen, Punkt, Strich, Schrägstrich), groß."""
    return re.sub(r"[\s./\-]", "", wert or "").upper()


def bestimme(wert):
    """
    Format einer Schreibweise. :return: (Name, Prüfziffer gültig) oder (None, False)
    """
    if STEUERNUMMER.fullmatch((wert or "").strip()):
        return "Steuernummer", True
    k = kompakt(wert)
    for fmt in FORMATE:
        gueltig = fmt.passt(k)
        if gueltig is not None:
            return fmt.name, gueltig
    if _ANDERE_IBAN.fullmatch(k) and _iban_ok(k):
        return "IBAN", True
    return None, False


def lesarten(schluessel):
    """Schreibweisen nach einem bekannten Format, aus dem Schlüssel zurückgewonnen - auch wenn kein Dokument sie richtig
    las. Mit Prüfziffer nur die gültigen. [(Schreibweise für die Anzeige, Formatname, Prüfziffer gültig)]"""
    aus = []
    for fmt in FORMATE:
        k = fmt.aus_dem_schluessel(schluessel)
        gueltig = fmt.passt(k) if k else None
        if gueltig is not None:
            aus.append((fmt.anzeige(k), fmt.name, gueltig))
    return aus


def anzeige_fuer(name, wert):
    """Die Schreibweise `wert` so, wie das Format sie zeigt (IBAN in Vierergruppen), sonst unverändert."""
    fmt = next((f for f in FORMATE if f.name == name), None)
    return fmt.anzeige(kompakt(wert)) if fmt and fmt.gruppen else wert
