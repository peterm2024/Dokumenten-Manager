"""
Austausch mit dem Dienst auf dem NAS (Etappe 16 Schritt 7, KONZEPT_NAS_DIENST.md „Entscheidung 29.11.2026“).

Das NAS liest Scans vor, KID am PC legt ab. Grundregel: jede Datei hat zu jeder Zeit genau einen Schreiber. Im
Austausch-Ordner auf dem NAS (außerhalb jeder Sammlung) liegen:

    Eingang/               Scanner und Explorer legen hinein, nur der Dienst nimmt heraus (7d)
    Ausgang/               der Dienst legt Vorgelesenes hinein, nur KID am PC nimmt heraus (7e)
    arbeitsgrundlage.json  schreibt nur KID am PC (7c): Tag-Katalog, Kategorien, Ordnerliste, Modelle
    Dienst/                schreibt nur der Dienst (7d): sein Log

Eingerichtet wird der Austausch je Sammlung (`nas_austausch.json` im Daten-Ordner, nicht in settings.json): Eine
andere geöffnete Sammlung (KID-Test) hat die Datei nicht und tauscht nichts aus. Die Einrichtung trägt eine
zufällige Kennung der Sammlung, die auch in der Arbeitsgrundlage steht - zeigt versehentlich eine zweite Sammlung auf
denselben Austausch-Ordner, schreibt KID nicht und sagt es (Zustand "fremd").

KID legt auf der Freigabe nie selbst Ordner an: Fehlt der Austausch-Ordner (NAS aus, Freigabe nicht verbunden), wird
nicht geschrieben (Zustand "fehlt") und in der nächsten Runde wieder versucht.

Die Ordnerliste steht in der Schreibweise des PCs (`ordner_finden.sammle_ordnerliste`, unter Windows mit `\\`): Der
Dienst gibt sie unverändert an die KI, und die Rangliste der Zweitmeinung muss am PC Zeichen für Zeichen zu den eigenen
Ordnern passen (`vorgelesen.ordner_kennung`, `auto_pilot.gespeicherte_rangliste`).
"""
import hashlib
import json
import logging
import os
import secrets
import threading
import weakref
from datetime import datetime

import app_paths
import ollama_client
import sicher_speichern
import tag_katalog
from ordner_finden import sammle_ordnerliste

VERSION = 1
EINGANG = "Eingang"
AUSGANG = "Ausgang"
GRUNDLAGE = "arbeitsgrundlage.json"
DIENST = "Dienst"
INTERVALL_S = 60            # so oft schaut KID am PC, ob sich die Arbeitsgrundlage geändert hat

_log = logging.getLogger("DocManager")


def eingang(austausch):
    return os.path.join(austausch, EINGANG)


def ausgang(austausch):
    return os.path.join(austausch, AUSGANG)


def grundlage_pfad(austausch):
    return os.path.join(austausch, GRUNDLAGE)


def dienst_ordner(austausch):
    return os.path.join(austausch, DIENST)


# ---------------------------------------------------------------- Einrichtung je Sammlung

def lade_einrichtung(master):
    """{"ordner": Austausch-Ordner, "kennung": Kennung der Sammlung} oder None (nicht eingerichtet, unlesbar)."""
    try:
        daten = sicher_speichern.lade_json(app_paths.nas_austausch_path(master))
    except (OSError, ValueError):
        return None
    if not isinstance(daten, dict) or not str(daten.get("ordner") or "").strip() or not daten.get("kennung"):
        return None
    return {"ordner": str(daten["ordner"]).strip(), "kennung": str(daten["kennung"])}


def richte_ein(master, ordner):
    """Austausch-Ordner für diese Sammlung festlegen; die Kennung bleibt, wenn es schon eine gibt. Leerer Ordner =
    Austausch aus (Datei weg). :return: die neue Einrichtung oder None"""
    pfad = app_paths.nas_austausch_path(master)
    ordner = (ordner or "").strip()
    if not ordner:
        try:
            os.remove(pfad)
        except OSError:
            pass
        return None
    alt = lade_einrichtung(master)
    einrichtung = {"ordner": ordner, "kennung": alt["kennung"] if alt else secrets.token_hex(8)}
    sicher_speichern.schreibe_json(pfad, einrichtung, ensure_ascii=False, indent=2)
    return einrichtung


# ---------------------------------------------------------------- Arbeitsgrundlage (PC schreibt, Dienst liest)

def baue_grundlage(master, einrichtung, config):
    """Inhalt der Arbeitsgrundlage, None ohne lesbaren Tag-Katalog (dann lieber nichts als einen leeren Katalog).
    `stand` gehört nicht zum Fingerabdruck (`fingerabdruck`)."""
    knoten = tag_katalog.lade(app_paths.tags_path(master))
    if knoten is None:
        return None
    katalog = tag_katalog.katalog_fuer_dienst(knoten)
    wert = config.get("ki_entscheidungsmodell", None)
    return {"version": VERSION, "sammlung": einrichtung["kennung"],
            "sammlung_name": os.path.basename(os.path.normpath(master)),
            "known_tags": katalog["known_tags"], "kategorien": katalog["kategorien"],
            "ordnerliste": sammle_ordnerliste(master),
            "ki_modell": ollama_client.eingestelltes_modell(config),
            "ki_entscheidungsmodell": None if wert is None else str(wert).strip(),
            "stand": datetime.now().strftime("%Y-%m-%d %H:%M:%S")}


def fingerabdruck(daten):
    return hashlib.sha256(json.dumps({k: v for k, v in daten.items() if k != "stand"}, sort_keys=True,
                                     ensure_ascii=False).encode("utf-8")).hexdigest()


def lies_grundlage(austausch):
    """Für den Dienst (7d): die Arbeitsgrundlage oder None (fehlt, kaputt, andere Version)."""
    try:
        with open(grundlage_pfad(austausch), encoding="utf-8") as f:
            daten = json.load(f)
    except (OSError, ValueError):
        return None
    if not isinstance(daten, dict) or daten.get("version") != VERSION or not isinstance(daten.get("ordnerliste"), list):
        return None
    return daten


class Grundlagenpflege:
    """Schreibt die Arbeitsgrundlage, wenn sich ihr Inhalt geändert hat - nie in einen fehlenden Ordner, nie über
    die Grundlage einer anderen Sammlung."""

    def __init__(self):
        self._geschrieben = {}      # Austausch-Ordner -> Fingerabdruck des zuletzt geschriebenen Inhalts

    def aktualisiere(self, master, config):
        """:return: Zustand - "aus" (nicht eingerichtet), "katalog" (tags.json unlesbar), "fehlt" (Austausch-Ordner
        nicht erreichbar), "fremd" (dort liegt die Grundlage einer anderen Sammlung), "gleich", "geschrieben" oder
        "fehler" (Schreiben gescheitert)"""
        einrichtung = lade_einrichtung(master) if master else None
        if einrichtung is None:
            return "aus"
        daten = baue_grundlage(master, einrichtung, config)
        if daten is None:
            return "katalog"
        austausch = einrichtung["ordner"]
        if not os.path.isdir(austausch):
            return "fehlt"
        abdruck = fingerabdruck(daten)
        if self._geschrieben.get(austausch) == abdruck:
            return "gleich"
        vorhanden = lies_grundlage(austausch)
        if vorhanden is not None and vorhanden.get("sammlung") != einrichtung["kennung"]:
            return "fremd"
        if vorhanden is not None and fingerabdruck(vorhanden) == abdruck:
            self._geschrieben[austausch] = abdruck
            return "gleich"
        try:
            sicher_speichern.schreibe_json(grundlage_pfad(austausch), daten, ensure_ascii=False, indent=1)
        except OSError:
            return "fehler"
        self._geschrieben[austausch] = abdruck
        return "geschrieben"


_MELDUNGEN = {
    "geschrieben": ("info", "NAS-Austausch: Arbeitsgrundlage für den Dienst aktualisiert."),
    "fehlt": ("warning", "NAS-Austausch: Austausch-Ordner nicht erreichbar - nächster Versuch in einer Minute."),
    "fremd": ("warning", "NAS-Austausch: Im Austausch-Ordner liegt die Arbeitsgrundlage einer anderen Sammlung - "
                         "nichts geschrieben. Bitte den Austausch-Ordner dieser Sammlung prüfen."),
    "katalog": ("warning", "NAS-Austausch: Tag-Katalog nicht lesbar - Arbeitsgrundlage nicht geschrieben."),
    "fehler": ("warning", "NAS-Austausch: Arbeitsgrundlage ließ sich nicht schreiben - nächster Versuch in einer Minute."),
}


def starte(app):
    """Hintergrund-Thread am PC (Hauptfenster): jede Minute die Arbeitsgrundlage pflegen. Ohne Einrichtung in der
    geöffneten Sammlung tut er nichts. Jeder Zustand steht nur einmal im Log, bis er wechselt. Kein Tkinter.
    Hält das Hauptfenster nur schwach (weakref) und je Runde nur kurz: Würde das letzte Tk-Objekt in diesem Thread
    freigegeben, bräche Tcl ab (FALLSTRICKE #95). :return: Stopp-Ereignis (Hauptfenster setzt es beim Schließen)"""
    pflege = Grundlagenpflege()
    stopp = threading.Event()
    verweis = weakref.ref(app)

    def schleife():
        zuletzt = None
        while True:
            fenster = verweis()
            if fenster is None:
                return
            master, config = getattr(fenster, "master_folder", None), fenster.config
            del fenster
            try:
                zustand = pflege.aktualisiere(master, config)
            except Exception as e:      # nie den Thread verlieren
                zustand = "fehler"
                _log.warning(f"NAS-Austausch: {e}")
            if zustand != zuletzt and zustand in _MELDUNGEN:
                stufe, text = _MELDUNGEN[zustand]
                getattr(_log, stufe)(text)
            zuletzt = zustand
            if stopp.wait(INTERVALL_S):
                return

    threading.Thread(target=schleife, name="NAS-Austausch", daemon=True).start()
    return stopp
