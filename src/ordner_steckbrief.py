"""
Ordner-Steckbrief (KONZEPT_ORDNER_STECKBRIEF.md, Idee Peter 14.11.2026).

Je Ablageordner die Merkmale, die in seinen Dokumenten wiederkehren und ihn von den anderen Ordnern unterscheiden,
seit 05.12.2026 nach festen Feldern (KONZEPT „Felder“, `merkmale`): Absender (IBAN, Adresse, Postfach, USt-IdNr.,
Gläubiger-ID, Steuernummer, Handelsregister), Beziehung (beschriftete Nummern wie Kunden-, Vertrags-,
Versicherungsnummer, Aktenzeichen), Gegenstand (Kennzeichen, FIN, Flurstück). Unbeschriftete Kennungen zählen nicht mehr
- im Trockenlauf 1b waren sie 81 % der Merkmale und als Stimme ein Münzwurf. Gezählt vom Code aus dem Volltext der abgelegten Dokumente - keine KI. Ein Merkmal gehört
zu einem Ordner, wenn es in mindestens MIN_DOKUMENTE seiner Dokumente und zu mindestens MIN_ANTEIL nur dort steht;
die eigene Adresse oder IBAN steht überall und fällt so von selbst heraus.

Der Steckbrief wird berechnet, nicht gespeichert (Grundsatz des Konzepts): wer ihn braucht, baut ihn aus dem Index
(`baue`). Gespeichert werden nur Korrekturen des Menschen - ausgeschlossene Merkmale (Wiki).

Verwechslungen der Texterkennung (26.11.2026, FAHRPLAN Etappe 16 Einschub A): Bei Scans in niedriger Auflösung liest
die Texterkennung D, O und 0 zufällig mal so, mal so - dieselbe USt-IdNr. stand als 0E000000099, OE000000099 und
DEO00000099 in den Prüfbriefen. Verglichen wird darum über `schluessel` (O/D/Q = 0, I/L = 1, S = 5, B = 8, Z = 2): alle
Schreibweisen sind ein Merkmal. Angezeigt wird die Schreibweise, die einem Muster entspricht (USt-IdNr. DE + 9 Ziffern,
IBAN mit gültiger Prüfziffer - dafür wird aus 0E/OE vor Ziffern auch DE erwogen), sonst die häufigste (`anzeige`).

Nur Standardbibliothek (tests/test_modulgrenzen.py): kein Tkinter, kein PyMuPDF.
"""

import collections
import os
import re

import nummernformate
from app_paths import pfad_schluessel

MIN_DOKUMENTE = 2      # in so vielen Dokumenten des Ordners muss ein Merkmal stehen
MIN_ANTEIL = 0.8       # ... und so viele seiner Vorkommen müssen in diesem Ordner liegen

# Felder, die im Steckbrief abstimmen (KONZEPT „Felder“, Peter 04.12.2026), genaueste zuerst: Unter dieser Art zeigt das
# Wiki ein Merkmal, das unter mehreren gefunden wurde. Unbeschriftete Kennungen gibt es nicht mehr („Kennungen ganz
# weg“) - früher gespeicherte Ausschlüsse mit der Art „Kennung“ gelten weiter (verglichen wird über den Schlüssel).
# Beschriftete Nummern tragen seit Schritt 2 (05.12.2026) ihre Beschriftung als Art („Kundennummer“, „Kontonummer“ -
# Peter: „Nummer = Kontonummer“); sie stehen nicht in ARTEN und gelten als Rubrik B.
ARTEN = ("IBAN", "USt-IdNr.", "Gläubiger-ID", "Versichertennr.", "Steuer-ID", "Steuernummer", "Handelsregister",
         "Nummer", "Aktenzeichen", "Kennzeichen", "FIN", "Flurstück", "Postfach", "Empfänger", "Adresse", "Name",
         "Domain")
# Nur angezeigt, stimmen nie ab (KONZEPT „Felder“): den Namen wertet schon das Ablage-Gedächtnis aus, eine Domain hat
# eine Firma mit mehreren Ordnern bei Peter überall, die Steuer-ID gehört zur Person
NUR_ANZEIGE = ("Name", "Domain", "Steuer-ID")
# Rubriken: A Absender (wer schreibt?), B Beziehung (was verbindet mich mit ihm?), C Gegenstand (worum geht es?)
RUBRIKEN = (("A", "Absender", "wer schreibt?"), ("B", "Beziehung", "was verbindet mich mit ihm?"),
            ("C", "Gegenstand", "worum geht es?"))
_RUBRIK_A = {"Name", "Domain", "IBAN", "USt-IdNr.", "Gläubiger-ID", "Steuernummer", "Handelsregister", "Postfach",
             "Adresse"}
_RUBRIK_C = {"Kennzeichen", "FIN", "Flurstück"}


def rubrik(art):
    """A, B oder C (RUBRIKEN) zur angezeigten Art eines Merkmals - Beschriftungen und Unbekanntes sind B."""
    return "A" if art in _RUBRIK_A else "C" if art in _RUBRIK_C else "B"


# Beschriftung -> Art: Kürzel ausgeschrieben, die Endung vereinheitlicht („Kd.-Nr.“ = „Kunden-Nr.“ = „Kundennummer“)
_KUERZEL = {"kd": "kunden", "vertr": "vertrags", "vers": "versicherungs", "mitgl": "mitglieds", "zaehler": "zähler"}
_ENDUNG = {"nummer": "nummer", "nr": "nummer", "nr.": "nummer", "zeichen": "zeichen", "id": "-ID",
           "kennung": "kennung", "referenz": "referenz", "": ""}


def _beschriftung(bezeichnung, endung):
    vorne = bezeichnung.lower()
    vorne = _KUERZEL.get(vorne, vorne)
    if vorne.startswith("schaden"):
        vorne = "schaden"
    if vorne == "konto" and not endung:
        return "Kontonummer"                        # „Konto 589 011 600“ in der Fußzeile
    return (vorne + _ENDUNG.get(endung.lower(), endung.lower())).capitalize()


_IBAN = re.compile(r"\b[A-Z]{2}\d{2}(?:[ ]?[0-9A-Z]{4}){3,7}(?:[ ]?[0-9A-Z]{1,3})?\b")
# B Beziehung: Nummern nur mit Beschriftung - bewusst ohne Rechnungs-, Beleg-, Buchungs-, Auftrags-, Bestellnummer,
# die wechseln mit jedem Brief. Der Wert: Großbuchstaben, Ziffern, Trennzeichen; weitere Teile nach einem Leerzeichen
# nur mit Ziffer vorn („4711 0815“) oder als Kürzel vor einer Ziffer („3 O 123/24“) - sonst lief er in das nächste Wort
# („556677 Rechnungsnummer 20…“) oder die nächste Beschriftung derselben Zeile
_WERT = r"(?-i:([A-Z0-9][A-Z0-9./\-]*(?: (?:\d[A-Z0-9./\-]*|[A-Z]{1,3}(?= \d)))*))"
_BESCHRIFTET = re.compile(
    r"(?i)\b(kunden|kd|vertrags|vertr|versicherungs(?:schein)?|vers|mitglieds|mitgl|policen|mandats|versicherten|"
    r"personal|zähler|zaehler|objekt|vertragskonto|kundenkonto|beitragskonto|konto|debitoren|darlehens|"
    r"bauspar(?:vertrags)?|depot|schadens?|patienten|teilnehmer|abonnenten|renten(?:versicherungs)?|steuer|spender|"
    r"verbrauchsstellen|anlagen)[-\s.]*(nummer|nr\.?|zeichen|id|kennung|referenz|(?<=konto))\s*[:.;,]?\s*" + _WERT)
_AKTENZEICHEN = re.compile(r"(?i)\b(?:aktenzeichen|az\b\.?|gesch[äa]ftszeichen|unser zeichen)\s*[:.;,]?\s*" + _WERT)
# Tabellen im Briefkopf: Die Textebene liest sie spaltenweise - erst alle Beschriftungen („Rechnungs-Nr.“,
# „Kundennr.“), dann alle Werte (oder umgekehrt). Ohne Auflösung bekam die Kundennummer den Wert der Rechnungsnummer
# (Peter 05.12.2026: „Kundennummer fehlt ganz“, „kommt in mehreren Dokumenten vor, wird aber nur in zwei gefunden“).
_NUR_BESCHRIFTUNG = re.compile(r"(?i)^[^\d\n]{2,30}?(?:nr|nummer|kennz|kennzeichen)\s*[.,:;]?\s*$")
_PLZ_ORT = re.compile(r"^\s*\d{5}\s+[A-ZÄÖÜ][a-zäöüß]")      # Anschriftfeld zwischen den Spalten
# A Absender: Nummern nach Format (nummernformate) - nur diese, unbeschriftet zählt sonst nichts
_KANDIDAT = re.compile(r"\b[A-Z0-9][A-Z0-9./\-]{4,}[A-Z0-9]\b")
_NACH_FORMAT = ("USt-IdNr.", "Gläubiger-ID", "Steuernummer", "Versichertennr.")   # nicht Steuer-ID: gehört zur Person
# Formate mit festen Buchstaben (DE…, …ZZZ…) sind auch ohne gültige Prüfziffer eindeutig genug (die Prüfbriefe nutzen
# Musternummern) und werden auch aus dem Schlüssel zurückgewonnen („0E000000099“)
_FESTE_BUCHSTABEN = ("USt-IdNr.", "Gläubiger-ID")
_TELEFON_DAVOR = re.compile(r"(?i)\b(?:tel(?:efon)?|fax|mobil|handy|durchwahl|fon)\b[^\n]{0,25}$")   # „Tel. 089/123/4567“
# danach nur Leerraum oder Satzzeichen: „HRB 2023^“ ist „HRB 20231“ mit verlesener letzter Ziffer (Peter 05.12.2026:
# „Handelsregister falsch gelesen?“) - lieber kein Merkmal als ein falsches
_HANDELSREGISTER = re.compile(r"\bHR ?([AB]) ?(\d{2,6})(?=[\s,.;)]|$)")
_POSTFACH = re.compile(r"(?i)\bpostfach\s*(\d[\d ]{2,9}\d)[ ,]{0,3}\n?[ ]*(\d{5})\b")   # nur mit PLZ: Nummern
#                                                                       allein wiederholen sich von Ort zu Ort
# C Gegenstand
_KENNZEICHEN = re.compile(r"(?i)\b(?:kennzeichen|kennz\.?)\s*[:.;,]?\s*([A-ZÄÖÜ]{1,3}[- ][A-Z]{1,2}[- ]?\d{1,4}[EH]?)\b")
_FIN = re.compile(r"\b[A-HJ-NPR-Z0-9]{17}\b")
_FLURSTUECK = re.compile(r"(?i)\b(flurst[üu]ck(?:e|s)?(?:[-\s]*nr\.?)?)\s*[:.]?\s*(\d{1,5}(?:/\d{1,4})?)\b")
# Straße und Hausnummer. Seit 05.12.2026 (Rückmeldungen Peter: „Adresse fehlt komplett“, „Falsche Adresse“):
# - auch zweiteilig („Elgendorfer Str. 57“, „Münchner Platz 1“), vereinheitlicht zu „elgendorferstr. 57“
# - Hausnummer mit Lesefehlern der Texterkennung („Straßei3“ = 13, „Alleeio-12“ = 10): i/l = 1, o = 0, ohne Ziffer nur
#   direkt angehängt und mindestens zweistellig
# - Zusatzbuchstabe nur klein a-h („5a“, „5 a“) - „Str. 9 G D-35440“ war ein als G gelesener Trennpunkt
# [ ] statt \s im Zusatz: kein Zeilenumbruch in der Hausnummer
_STRASSEN_ENDUNG = r"(?:straße|strasse|str\.|weg|gasse|platz|allee|ring|damm)"
_STRASSE = re.compile(
    r"(?i)((?-i:\b[A-ZÄÖÜ][a-zäöüß\-]+er) " + _STRASSEN_ENDUNG + r"|\b[A-ZÄÖÜ][a-zäöüß\-]+" + _STRASSEN_ENDUNG + r")"
    r"(\s*)([\dIiLlOo]{1,4})(?:[ ]?((?-i:[a-h])))?(?![\wäöüß])")
_HAUSNUMMER_LESEFEHLER = str.maketrans("IiLlOo", "111100")
# Nicht gebaut (gemessen 05.12.2026 am Trockenlauf 1b): Adressen über Hausnummer + PLZ oder die ersten Buchstaben der
# Straße vergleichen, damit verlesene Straßennamen zusammenfinden - kostete jedes Mal abgefangene Fehler (77 -> 64-70).
# Empfänger statt Absender: Steht in den drei Zeilen davor eine Anrede („Herrn“, „Frau …“), ist es das Anschriftfeld.
# Die Adresse heißt dann „Empfänger“ (Rückmeldung Peter: „Falsche Adresse“), zählt aber weiter: Briefe derselben Firma
# an ein anderes Familienmitglied oder an eine alte eigene Adresse liegen oft in einem eigenen Ordner - weggelassen
# fing der Steckbrief im Trockenlauf 6 Fehlablagen weniger ab.
_ANREDE = re.compile(r"(?i)^\s*(?:herrn?|frau|familie|eheleute)\b.{0,40}$")
_WOERTLICH = ("Adresse", "Empfänger", "Domain", "Name")   # verglichen, wie sie sind (vereinheitlicht), nicht über
#                                                             den Nummern-Schlüssel
# Web- und Mail-Domain („www.musterbank.de“, „info@musterbank.de“) - nur angezeigt; zusammengefasst auf die letzten
# zwei Teile („service.musterbank.de“ = „musterbank.de“)
_DOMAIN = re.compile(r"(?i)(?:\bwww\.|https?://|@)((?:[a-z0-9äöü\-]+\.)+(?:de|com|net|org|eu|at|ch|info|biz))\b")
# Absenderzeile ohne Straße („… Lebensversicherungs-AG, 10850 Berlin“): Großkunden-PLZ gehört einer Firma allein
_FIRMA_PLZ_ORT = re.compile(r"(?i)\b(?:gmbh|ag|se|kg|mbh|e\.\s?v)\.?[ ]*[,•·][ ]*(\d{5})[ ]+([A-ZÄÖÜ][a-zäöüß\-]+)")


# Zeichen, die die Texterkennung mit einer Ziffer verwechselt - im Schlüssel stehen sie als diese Ziffer
_VERWECHSLUNG = nummernformate.VERWECHSLUNG
_GLAEUBIGER_ID = re.compile(r"[A-Z0-9]{2}\d{2}(?=[Z2]{3})[2]{0,2}Z")   # an Stelle 5-7 „ZZZ“ (auch als 2 verlesen)


def schluessel(art, wert):
    """Vergleichsform eines Merkmals: Nummern, Kennungen und IBANs ohne Trennzeichen (Leerzeichen, Punkt, Strich,
    Schrägstrich) und ohne die Verwechslungen der Texterkennung, Adressen wie sie sind (schon vereinheitlicht)."""
    wert = wert or ""
    return wert if art in _WOERTLICH else _norm_kennung(wert).translate(_VERWECHSLUNG)


def merkmal_schluessel(art, wert):
    """
    Wer ist dasselbe Merkmal? (Gruppe, schluessel). Derselbe Wert ist ein Merkmal, ob er als IBAN, beschriftete Nummer
    oder Kennung gefunden wurde - zwei Suchmuster fanden dieselben Ziffern („Steuernummer: 123/456/78901“ ist Nummer
    und Kennung), und ein verlesener Brief kennt sie vielleicht nur als Kennung (Peter 27.11.2026: „eine IBAN ist nicht
    immer eine Kennung“ - darum nur bei gleichem Wert, verschiedene Werte bleiben verschiedene Merkmale). Adressen
    bleiben für sich - als Absender- oder Empfängeradresse gefunden ist es dieselbe.
    """
    return ("Adresse" if art in _WOERTLICH else "Nummer"), schluessel(art, wert)


def _genaueste_art(arten):
    """Die angezeigte Art eines Merkmals, das unter mehreren gefunden wurde: IBAN vor Nummer vor Kennung."""
    return next((a for a in ARTEN if a in arten), next(iter(sorted(arten)), "Nummer"))


def _schreibweise(roh):
    """Die Schreibweise aus dem Dokument für die Anzeige: Trennzeichen bleiben („123/456/78901“, „DE12 3456 …“),
    Leerraum einfach, groß, ohne Satzzeichen am Rand."""
    return " ".join(roh.split()).strip(" ./-").upper()


def anzeige(art, schreibweisen):
    """Die Schreibweise, die ein Merkmal in der Anzeige bekommt (siehe `anzeige_mit_format`)."""
    return anzeige_mit_format(art, schreibweisen)[0]


def anzeige_mit_format(art, schreibweisen):
    """
    Schreibweise und Format (nummernformate, Einschub D) eines Merkmals für die Anzeige. Erwogen werden die gelesenen
    Schreibweisen und die aus dem Schlüssel nach einem bekannten Format zurückgewonnenen (auch wenn kein Dokument sie
    richtig las); es gewinnt eine mit passender Form, dann die häufigste. (Ob die Prüfziffer gilt, unterscheidet die
    Lesarten eines Merkmals nicht: Länge und Form lassen für einen Schlüssel nur ein Format zu.)
    :param schreibweisen: {Schreibweise: Anzahl Dokumente}
    :return: (Schreibweise, Formatname oder None)
    """
    kandidaten = dict(schreibweisen)
    if art in _WOERTLICH or not kandidaten:
        return (max(sorted(kandidaten), key=kandidaten.get) if kandidaten else ""), None
    formate = {w: nummernformate.bestimme(w) for w in kandidaten}
    gelesen = {nummernformate.kompakt(w) for w in kandidaten}
    for wert, name, gueltig in nummernformate.lesarten(schluessel(art, next(iter(kandidaten)))):
        if nummernformate.kompakt(wert) not in gelesen:   # sonst die gelesene Schreibweise (mit Trennzeichen)
            kandidaten[wert], formate[wert] = 0, (name, gueltig)

    def rang(wert):
        return formate[wert][0] is not None, kandidaten[wert]
    # bei Gleichstand gewinnt die erste in der Sortierung - Leerzeichen, Punkt, Strich und Schrägstrich stehen vor
    # Ziffern und Buchstaben, also die Schreibweise mit Trennzeichen
    bester = max(sorted(kandidaten), key=rang)
    name = formate[bester][0]
    return (nummernformate.anzeige_fuer(name, bester) if name else bester), name


def _ziffern(text):
    return sum(c.isdigit() for c in text)


def _norm_kennung(text):
    return re.sub(r"[\s./\-]", "", text).upper()


def merkmale(text):
    """
    Merkmale eines Dokuments nach den Feldern des Konzepts (KONZEPT_ORDNER_STECKBRIEF.md „Felder“, Peter 04.12.2026):
    A Absender - IBAN, Adresse, Postfach mit PLZ, USt-IdNr., Gläubiger-ID, Steuernummer (nach Format), Handelsregister;
    B Beziehung - beschriftete Nummern (Kunden-, Vertrags-, Versicherungsnummer …), Aktenzeichen,
    Krankenversichertennummer; C Gegenstand - Kfz-Kennzeichen, Fahrzeug-Ident-Nummer, Flurstück (Objektadressen sind
    Adressen). Unbeschriftete Kennungen zählen nicht mehr, die Steuer-ID auch beschriftet nicht (gehört zur Person).
    Ob ein Merkmal etwas taugt, entscheidet erst der Vergleich über die Ordner (`Steckbriefe`). Nummern behalten die
    Schreibweise aus dem Dokument mit ihren Trennzeichen (`_schreibweise`), verglichen werden sie über `schluessel`;
    Straßen klein, 'straße'/'strasse' -> 'str.'.
    :return: Menge von (Art, Wert)
    """
    text = _tabellen_aufloesen(text or "")
    aus = set()
    for treffer in _IBAN.findall(text):
        wert = _norm_kennung(treffer)
        if _GLAEUBIGER_ID.match(wert):
            continue                                # Gläubiger-ID (DE98ZZZ…) sieht aus wie eine IBAN, ist keine
        if 15 <= len(wert) <= 34 and _ziffern(wert) >= 10:
            aus.add(("IBAN", _schreibweise(treffer)))
    for bezeichnung, endung, roh in _BESCHRIFTET.findall(text):
        roh = roh.split("  ")[0]
        if _ziffern(_norm_kennung(roh)) < 3:
            continue
        steuer = bezeichnung.lower() == "steuer"
        if (steuer and endung.lower() == "id") or nummernformate.bestimme(roh) == ("Steuer-ID", True):
            aus.add(("Steuer-ID", _schreibweise(roh)))        # persönlich: nur anzeigen (NUR_ANZEIGE)
            continue
        aus.add(("Steuernummer" if steuer else _beschriftung(bezeichnung, endung), _schreibweise(roh)))
    for roh in _AKTENZEICHEN.findall(text):
        roh = roh.split("  ")[0]
        if _ziffern(_norm_kennung(roh)) >= 3:
            aus.add(("Aktenzeichen", _schreibweise(roh)))
    for treffer in _KANDIDAT.finditer(text):
        roh = treffer.group()
        if _TELEFON_DAVOR.search(text, text.rfind("\n", 0, treffer.start()) + 1, treffer.start()):
            continue
        name, gueltig = nummernformate.bestimme(roh)
        if name in _NACH_FORMAT and (gueltig or name == "Steuernummer" or name in _FESTE_BUCHSTABEN):
            aus.add((name, _schreibweise(roh)))
            continue
        if name == "Steuer-ID" and gueltig:
            aus.add((name, _schreibweise(roh)))                # nur anzeigen
            continue
        name = next((n for _w, n, _g in nummernformate.lesarten(schluessel("Nummer", roh))
                     if n in _FESTE_BUCHSTABEN), None)
        if name:
            aus.add((name, _schreibweise(roh)))
    for buchstabe, nummer in _HANDELSREGISTER.findall(text):
        aus.add(("Handelsregister", f"HR{buchstabe} {nummer}"))
    for nummer, plz in _POSTFACH.findall(text):
        aus.add(("Postfach", f"{' '.join(nummer.split())} {plz}"))
    for kennzeichen in _KENNZEICHEN.findall(text):
        aus.add(("Kennzeichen", " ".join(kennzeichen.split()).upper()))
    for fin in _FIN.findall(text):
        if sum(c.isalpha() for c in fin) >= 3 and _ziffern(fin) >= 5:
            aus.add(("FIN", fin))
    for _bezeichnung, nummer in _FLURSTUECK.findall(text):
        aus.add(("Flurstück", f"Flurstück {nummer}"))
    for domain in _DOMAIN.findall(text):
        aus.add(("Domain", ".".join(domain.lower().split(".")[-2:])))
    aus |= _adressen(text)
    return aus


def _adressen(text):
    """Straßenadressen (im Anschriftfeld als „Empfänger“) und Absenderzeilen mit Großkunden-PLZ (siehe _STRASSE)."""
    aus = set()
    zeilen_mit_strasse = set()
    for treffer in _STRASSE.finditer(text):
        strasse, abstand, nummer, zusatz = treffer.groups()
        if not any(c.isdigit() for c in nummer) and (abstand or len(nummer) < 2):
            continue                                # „Straße in …“, „Platz im …“: keine Hausnummer
        anfang = text.rfind("\n", 0, treffer.start()) + 1
        zeilen_mit_strasse.add(anfang)
        davor = text[:anfang].split("\n")[-4:-1]
        art = "Empfänger" if any(_ANREDE.match(z) for z in davor) else "Adresse"    # Anschriftfeld
        strasse = " ".join(strasse.lower().split()).replace("strasse", "str.").replace("straße", "str.")
        strasse = re.sub(r"er (?=" + _STRASSEN_ENDUNG + ")", "er", strasse)   # „elgendorfer str.“ = „…erstr.“
        aus.add((art, f"{strasse} {nummer.translate(_HAUSNUMMER_LESEFEHLER)}{zusatz or ''}"))
    for treffer in _FIRMA_PLZ_ORT.finditer(text):
        if text.rfind("\n", 0, treffer.start()) + 1 not in zeilen_mit_strasse:
            aus.add(("Adresse", f"{treffer.group(1)} {treffer.group(2).lower()}"))
    return aus


def _werte_block(zeilen, start, schritt, anzahl):
    """Zeilennummern von `anzahl` Wertzeilen ab `start` (schritt +1 oder -1), sortiert; None, wenn es nicht so viele
    sind. Eine PLZ-Ort-Zeile zwischen den Werten (Anschriftfeld daneben) wird übersprungen."""
    gefunden = []
    k = start
    while 0 <= k < len(zeilen) and len(gefunden) < anzahl:
        wert = zeilen[k].strip().lstrip(":;").strip()
        if _PLZ_ORT.match(zeilen[k]) and gefunden:
            pass
        elif wert and (wert[0].isdigit() or wert[0].isupper()) and _ziffern(wert) >= 3:
            gefunden.append(k)
        else:
            break
        k += schritt
    return sorted(gefunden) if len(gefunden) == anzahl else None


def _tabellen_aufloesen(text):
    """Spaltenweise gelesene Tabellen (mehrere Beschriftungszeilen hintereinander, die Werte als Block danach oder
    davor) zurück zu „Beschriftung Wert“ je Zeile. Einzelne Beschriftungen mit dem Wert in der nächsten Zeile findet
    _BESCHRIFTET selbst."""
    zeilen = text.split("\n")
    i = 0
    while i < len(zeilen):
        j = i
        while j < len(zeilen) and _NUR_BESCHRIFTUNG.match(zeilen[j]):
            j += 1
        if j - i >= 2:
            werte = _werte_block(zeilen, j, 1, j - i) or _werte_block(zeilen, i - 1, -1, j - i)
            if werte:
                for k, w in zip(range(i, j), werte):
                    zeilen[k] = zeilen[k].rstrip() + " " + zeilen[w].strip().lstrip(":;").strip()
                for w in werte:
                    zeilen[w] = ""
        i = max(j, i + 1)
    return "\n".join(zeilen)


class Steckbriefe:
    """Merkmal -> in welchen Ordnern es wie oft steht. Lernt dazu (`hinzu`), fragt per `vorschlag`. Ein Merkmal ist
    intern `merkmal_schluessel` (Gruppe, schluessel), damit jede Schreibweise der Texterkennung mitzählt und derselbe
    Wert nicht als IBAN und Kennung zweimal."""

    def __init__(self, mindest=MIN_DOKUMENTE, anteil=MIN_ANTEIL, ausgeschlossen=()):
        """:param ausgeschlossen: (Ordner, Art, Wert), die der Mensch verworfen hat (Wiki) - zählen nie, auch nicht in
        einer anderen Schreibweise"""
        self.mindest = mindest
        self.anteil = anteil
        self._ausgeschlossen = {(pfad_schluessel(o), *merkmal_schluessel(a, w)) for o, a, w in ausgeschlossen}
        self._index = collections.defaultdict(collections.Counter)
        self._schreibweisen = collections.defaultdict(collections.Counter)   # Merkmal -> {Wert: Anzahl}
        self._arten = collections.defaultdict(set)                          # Merkmal -> Arten, unter denen gefunden
        self._namen = {}          # pfad_schluessel -> Ordnername wie in der Sammlung

    @staticmethod
    def _schluessel(merkmal_menge):
        return {merkmal_schluessel(art, wert) for art, wert in merkmal_menge}

    def hinzu(self, ordner, merkmal_menge):
        """Ein abgelegtes Dokument zählen (seine Merkmale stehen jetzt in `ordner`) - ohne die fremden Kennungen
        einer Liste (ohne_listen_kennungen)."""
        if not ordner:
            return
        merkmal_menge = ohne_listen_kennungen(merkmal_menge)
        ordner_schluessel = pfad_schluessel(ordner)
        self._namen.setdefault(ordner_schluessel, ordner)
        for art, wert in merkmal_menge:
            self._schreibweisen[merkmal_schluessel(art, wert)][wert] += 1
            self._arten[merkmal_schluessel(art, wert)].add(art)
        for merkmal in self._schluessel(merkmal_menge):      # zwei Schreibweisen in einem Dokument zählen einmal
            self._index[merkmal][ordner_schluessel] += 1

    def anzeige(self, art, wert):
        """Die angezeigte Schreibweise des Merkmals, zu dem `wert` gehört."""
        merkmal = merkmal_schluessel(art, wert)
        return anzeige(_genaueste_art(self._arten.get(merkmal) or {art}), self._schreibweisen.get(merkmal) or {wert: 1})

    def _besitzer(self, merkmal):
        """Ordner (pfad_schluessel), zu dem das Merkmal gehört, oder None."""
        zaehler = self._index.get(merkmal)
        if not zaehler:
            return None
        ordner, n = zaehler.most_common(1)[0]
        if n < self.mindest or n / sum(zaehler.values()) < self.anteil:
            return None
        if (ordner, *merkmal) in self._ausgeschlossen:
            return None
        return ordner

    def vorschlag(self, merkmal_menge):
        """
        Ordner, auf den die Merkmale eines neuen Dokuments eindeutig zeigen, oder None. Eindeutig heißt: der
        bestbelegte Ordner hat mindestens doppelt so viele passende Merkmale wie der zweite (so gemessen).
        :return: (Ordnername oder None, Anzahl passender Merkmale)
        """
        stimmen = collections.Counter()
        merkmal_menge = ohne_listen_kennungen(merkmal_menge)
        for merkmal in self._schluessel({(a, w) for a, w in merkmal_menge if a not in NUR_ANZEIGE}):
            if self._arten.get(merkmal) and self._arten[merkmal] <= set(NUR_ANZEIGE):
                continue                                # im Bestand nur als Anzeige-Feld bekannt
            ordner = self._besitzer(merkmal)
            if ordner:
                stimmen[ordner] += 1
        if not stimmen:
            return None, 0
        (bester, n1), *rest = stimmen.most_common()
        if rest and rest[0][1] * 2 > n1:
            return None, 0
        return self._namen[bester], n1

    def von_ordner(self, ordner):
        """Die Merkmale eines Ordners für die Anzeige: [(Art, Wert, Anzahl Dokumente, ausgeschlossen)], sortiert."""
        ordner_schluessel = pfad_schluessel(ordner)
        aus = []
        for merkmal, zaehler in self._index.items():
            n = zaehler.get(ordner_schluessel, 0)
            if n >= self.mindest and n / sum(zaehler.values()) >= self.anteil:
                art = _genaueste_art(self._arten[merkmal])
                wert, name = anzeige_mit_format(art, self._schreibweisen[merkmal])
                angezeigt = name or art
                aus.append(((rubrik(angezeigt), ARTEN.index(art) if art in ARTEN else len(ARTEN), angezeigt),
                            angezeigt, wert, n, (ordner_schluessel, *merkmal) in self._ausgeschlossen))
        # sortiert nach Rubrik und gefundener Art, angezeigt unter dem erkannten Format („USt-IdNr.“ statt „Kennung“)
        return [m[1:] for m in sorted(aus, key=lambda m: (m[0], -m[3], m[2]))]

    def schliesse_aus(self, ordner, art, wert):
        """Merkmal für diesen Ordner verwerfen (das Wiki speichert es dauerhaft, hier nur für die offene Anzeige)."""
        self._ausgeschlossen.add((pfad_schluessel(ordner), *merkmal_schluessel(art, wert)))

    def lasse_zu(self, ordner, art, wert):
        self._ausgeschlossen.discard((pfad_schluessel(ordner), *merkmal_schluessel(art, wert)))

    def ordner(self):
        """Ordnernamen mit mindestens einem Merkmal."""
        return sorted({self._namen[o] for z in self._index.values() for o in z
                       if self._besitzer_ist(o, z)}, key=str.lower)

    def _besitzer_ist(self, ordner, zaehler):
        n = zaehler.get(ordner, 0)
        return n >= self.mindest and n / sum(zaehler.values()) >= self.anteil


# Listen-Dokumente (Peter 09.12.2026): Ein Kontoauszug druckt bei jeder Lastschrift die Gläubiger-ID des Abbuchenden
# mit, eine Sammelüberweisung die IBAN jedes Empfängers. Der Steckbrief lernte diese fremden Kennungen als Merkmal des
# Kontoauszug-Ordners und schickte die Beitragsrechnung eines Versicherers dorthin zur Rückfrage. Stehen in EINEM
# Dokument mindestens LISTE_AB verschiedene Kennungen derselben Art, gehören sie Dritten und zählen nicht. Gemessen an
# der echten Sammlung: 78 von 1.972 abgelegten Dokumenten betroffen, kein Ordner verliert seinen Steckbrief (bei 2
# verlöre einer).
LISTE_AB = 3
_LISTEN_ARTEN = ("Gläubiger-ID", "IBAN", "USt-IdNr.")


def ohne_listen_kennungen(merkmal_menge):
    """Die Merkmale eines Dokuments ohne die Kennungen einer Liste (LISTE_AB oder mehr derselben Art)."""
    # verschiedene Kennungen, nicht Schreibweisen („DE12 3456…“ und „DE123456…“ sind eine)
    anzahl = collections.Counter(art for art, _ in {(a, merkmal_schluessel(a, w)) for a, w in merkmal_menge
                                                    if a in _LISTEN_ARTEN})
    if not any(n >= LISTE_AB for n in anzahl.values()):
        return merkmal_menge
    return {(art, wert) for art, wert in merkmal_menge if anzahl.get(art, 0) < LISTE_AB}


def baue(ablagen, ablageziele, ausgeschlossen=()):
    """
    Steckbriefe aus dem Bestand.
    :param ablagen: [(rel_pfad, text), ...] - Volltext der Dokumente (Index)
    :param ablageziele: Ordner, die als Ziel zählen (auto_pilot.ordner_fuer_zweitmeinung) - wie beim Ablage-Gedächtnis
                        sind Dokumente im Posteingang, in 0_Unsicher, im Papierkorb oder direkt in einer
                        Buchstabengruppe keine Stimme
    """
    ziele = {pfad_schluessel(z): z for z in ablageziele}
    steckbriefe = Steckbriefe(ausgeschlossen=ausgeschlossen)
    for rel_pfad, text in ablagen:
        ordner = ziele.get(pfad_schluessel(os.path.dirname(rel_pfad)))
        if ordner:
            steckbriefe.hinzu(ordner, merkmale(text))
    return steckbriefe


def ansicht(ablagen, ablageziele, ausgeschlossen=(), namen=None):
    """
    Für den Wiki-Bereich „Ablageordner“: wie `baue`, dazu je Ordner seine Dokumente mit ihren Merkmalen - daraus
    zeigt das Fenster die Belege eines Merkmals (`belege`).
    :param namen: {rel_pfad: Absendername} - gespeicherter Absender der Dokumente (KID_ABSENDER, wie beim
        Ablage-Gedächtnis), als Merkmal „Name“ nur angezeigt; gleiche Absender in einer Schreibweise (der Aufrufer
        vereinheitlicht sie)
    :return: (Steckbriefe, {Ordnername: [(rel_pfad, Merkmal-Menge), ...]})
    """
    ziele = {pfad_schluessel(z): z for z in ablageziele}
    namen = {pfad_schluessel(p): n for p, n in (namen or {}).items() if n}
    steckbriefe = Steckbriefe(ausgeschlossen=ausgeschlossen)
    dokumente = collections.defaultdict(list)
    for rel_pfad, text in ablagen:
        ordner = ziele.get(pfad_schluessel(os.path.dirname(rel_pfad)))
        if ordner:
            menge = merkmale(text)
            if pfad_schluessel(rel_pfad) in namen:
                menge.add(("Name", namen[pfad_schluessel(rel_pfad)]))
            steckbriefe.hinzu(ordner, menge)
            dokumente[ordner].append((rel_pfad, menge))
    return steckbriefe, dict(dokumente)


def belege(dokumente, ordner, art, wert):
    """Die Dokumente des Ordners, in denen das Merkmal steht, in welcher Schreibweise auch immer (rel_pfade,
    sortiert). :param dokumente: aus `ansicht`"""
    gesucht = merkmal_schluessel(art, wert)
    return sorted((p for p, menge in dokumente.get(ordner, ()) if gesucht in Steckbriefe._schluessel(menge)),
                  key=str.lower)


def lade(index_manager, ablageziele, ausgeschlossen=(), logger=None):
    """
    Steckbriefe der aktuellen Sammlung aus dem Volltext-Index (IndexManager.ablage_texte, aus jedem Thread). Ein
    Fehler liefert leere Steckbriefe - dann entscheiden Regeln und Zweitmeinung wie bisher, die Ablage darf daran
    nie hängen bleiben (wie ablage_gedaechtnis.lade).
    """
    try:
        ablagen = index_manager.ablage_texte() if index_manager is not None else []
    except Exception as e:
        if logger is not None:
            logger.warning(f"Ordner-Steckbriefe nicht lesbar: {e}")
        ablagen = []
    return baue(ablagen, ablageziele, ausgeschlossen=ausgeschlossen)
