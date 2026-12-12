"""
Sprache der Oberfläche (Englische Version, Schritt E1, KONZEPT_ENGLISCH.md; Peter 10.12.2026: „Nur die Oberfläche
englisch“). Nur Standardbibliothek.

Der Quelltext bleibt deutsch: Jeder sichtbare Text läuft durch `_("…")`, die Übersetzung steht in
`sprachen/en.json` (deutscher Text -> englischer Text). Ein Text mit eingesetzten Werten wird mit Platzhaltern
geschrieben und danach gefüllt: `_("{n} Dokumente verschoben").format(n=n)` - ein f-String hätte keinen festen
Schlüssel. Fehlt eine Übersetzung, bleibt der deutsche Text (nie ein leeres Feld).

Welche Sprache gilt, steht beim ersten Aufruf fest und gilt bis zum Programmende (Menütexte werden beim Laden der
Module gebildet - eine andere Sprache wirkt nach einem Neustart):
1. Umgebungsvariable KID_SPRACHE (Tests, Entwickler),
2. Einstellung „sprache“ in settings.json (Arbeitsordner, sonst neben dem Programm),
3. Sprache von Windows: Deutsch -> „de“, alles andere -> „en“ - erst, wenn die Übersetzung fertig ist
   (`NACH_WINDOWS`, bis E6 aus: sonst bekäme ein Tester mit englischem Windows ein halb englisches KID; Peter
   10.12.2026). Bis dahin gilt ohne Einstellung Deutsch.

Was NICHT übersetzt wird (KONZEPT_ENGLISCH „Fallen“): Gründe im PDF (KID_GRUND) und ihre Erkennung, Namen der
Systemordner auf der Platte, KI-Prompts, Protokolle.
"""

import json
import os
import sys

EINSTELLUNG = "sprache"
SPRACHEN = {"de": "Deutsch", "en": "English"}
STANDARD = "de"
UMGEBUNG = "KID_SPRACHE"
NACH_WINDOWS = False   # Mit E6 (Übersetzung vollständig, KONZEPT_ENGLISCH) einschalten

_aktiv = None          # "de"/"en", beim ersten Aufruf bestimmt
_katalog = None        # {deutsch: übersetzung} der aktiven Sprache


def katalog_pfad(sprache):
    """sprachen/<sprache>.json - neben dem Quellcode bzw. in der EXE im Entpackordner (wie die Vorlagen)."""
    basis = getattr(sys, "_MEIPASS", None) or os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    return os.path.join(basis, "sprachen", f"{sprache}.json")


def lade_katalog(sprache):
    """{deutsch: übersetzung}; leer für Deutsch oder ohne Datei. Leere Übersetzungen zählen nicht."""
    if sprache == STANDARD:
        return {}
    try:
        with open(katalog_pfad(sprache), encoding="utf-8") as f:
            daten = json.load(f)
    except (OSError, ValueError):
        return {}
    return {k: v for k, v in daten.items() if isinstance(k, str) and isinstance(v, str) and v}


def windows_sprache():
    """„de“, wenn Windows deutsch spricht, sonst „en“ (außerhalb von Windows über die Umgebung)."""
    try:
        import ctypes
        langid = ctypes.windll.kernel32.GetUserDefaultUILanguage()
        return "de" if (langid & 0x3FF) == 0x07 else "en"
    except (AttributeError, OSError):
        wert = os.environ.get("LANG", "") or os.environ.get("LC_ALL", "")
        return "de" if wert.lower().startswith("de") else "en"


def _aus_einstellungen():
    """Die Einstellung „sprache“ - settings.json im Arbeitsordner (Fernsteuerung, Tests), sonst neben dem Programm."""
    basis = os.path.dirname(sys.executable) if getattr(sys, "frozen", False) else \
        os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    for pfad in ("settings.json", os.path.join(basis, "settings.json")):
        try:
            with open(pfad, encoding="utf-8") as f:
                wert = json.load(f).get(EINSTELLUNG)
        except (OSError, ValueError, AttributeError):
            continue
        if wert in SPRACHEN:
            return wert
    return None


def bestimme():
    """Die geltende Sprache nach der Reihenfolge oben."""
    wert = os.environ.get(UMGEBUNG, "").strip().lower()
    if wert in SPRACHEN:
        return wert
    return _aus_einstellungen() or (windows_sprache() if NACH_WINDOWS else STANDARD)


def aktive():
    global _aktiv, _katalog
    if _aktiv is None:
        _aktiv = bestimme()
        _katalog = lade_katalog(_aktiv)
    return _aktiv


def setze(sprache):
    """Sprache ausdrücklich setzen (Tests); sonst gilt `bestimme` beim ersten Aufruf."""
    global _aktiv, _katalog
    _aktiv = sprache if sprache in SPRACHEN else STANDARD
    _katalog = lade_katalog(_aktiv)


def _(text):
    """Der Text in der Sprache der Oberfläche; ohne Übersetzung der deutsche."""
    aktive()
    return _katalog.get(text, text)


def wie_angezeigt(text):
    """Wie `_`, aber für Texte in Variablen, deren Literal schon anderswo durch `_()` läuft (z.B. vergleicht die
    Menü-Hilfe ihre deutschen Einträge mit dem übersetzten Menü). Der Sammler sieht diese Aufrufe nicht."""
    aktive()
    return _katalog.get(text, text)


def n_(einzahl, mehrzahl, anzahl):
    """Einzahl oder Mehrzahl, übersetzt („1 Dokument“ / „{n} Dokumente“) - Platzhalter füllt der Aufrufer."""
    return _(einzahl if anzahl == 1 else mehrzahl)
