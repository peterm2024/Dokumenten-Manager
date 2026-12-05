"""
Betriebsart „vorlesen“ des Dienstes auf dem NAS (Etappe 16 Schritt 7d, KONZEPT_NAS_DIENST „Entscheidung 29.11.2026“).

Der Dienst öffnet keine Sammlung mehr. Er nimmt Scans aus `Eingang/` des Austausch-Ordners (nas_austausch.py), ergänzt
die Texterkennung, lässt die KI lesen, holt IMMER die Zweitmeinung zur Ordnerwahl - ob sie gebraucht wird, hängt von
Aliasen und Gedächtnis ab, die nur der PC kennt - und schreibt beides als Lesung ins PDF (`vorgelesen.py`, Feld
`KID_GELESEN`). Erst danach kommt die Datei per Umbenennen nach `Ausgang/`: Dort liegt nie eine halb geschriebene Datei.
Abgelegt wird nur am PC (Schritt 7b, 7e).

Grundlage ist die Arbeitsgrundlage, die KID am PC schreibt: Tag-Katalog und Kategorien für das Lesen, die Ordnerliste
(unverändert in der Schreibweise des PCs, damit die Rangliste am PC Zeichen für Zeichen passt) und die Modelle.

Der Dienst hält nichts fest. Was er nicht vorlesen kann - keine Arbeitsgrundlage, KI-Server nicht erreichbar (und kein
Weckversuch läuft), Server ohne Grafikkarte, Seite nicht darstellbar, unerwartete Antwort -, gibt er nach der
Texterkennung UNGELESEN in den Ausgang: Dann liegt die Post wenigstens am PC, und KID dort liest sie selbst wie ohne NAS.
Nur während eines Weckversuchs (bis 5 Minuten) und bei einem Verbindungsabbruch mitten in der Runde bleibt sie im Eingang.

Wiederverwendet aus `AutoPilotService`: Schleife mit Ruhezeit, „fertig geschrieben?“, Wecken per Wake-on-LAN,
Texterkennung. Ersetzt wird nur die Runde; ein Protokoll für Angehörige gibt es hier nicht (keine Sammlung), alles
steht im Log des Dienstes.
"""
import os
import time
from datetime import datetime

import auto_pilot
import nas_austausch
import ollama_client
import sicher_speichern
import vorgelesen
from auto_pilot_service import STAPEL_GROESSE, WIEDERHOLUNG_NACH_FEHLER, AutoPilotService
from pdf_handler import PDFHandler


def pdfs_im_eingang(eingang):
    """PDFs direkt im Eingang (nicht rekursiv, ohne versteckte), sortiert - wie der Posteingang einer Sammlung."""
    try:
        with os.scandir(eingang) as eintraege:
            return sorted(e.path for e in eintraege
                          if e.is_file() and e.name.lower().endswith(".pdf") and not e.name.startswith("."))
    except OSError:
        return []


def freier_name(ordner, name):
    """Pfad im Ordner, der noch nicht belegt ist: `name`, sonst `Name (2).pdf`, `Name (3).pdf`, … - Umbenennen
    überschreibt unter Linux stillschweigend."""
    stamm, endung = os.path.splitext(name)
    ziel, n = os.path.join(ordner, name), 1
    while os.path.exists(ziel):
        n += 1
        ziel = os.path.join(ordner, f"{stamm} ({n}){endung}")
    return ziel


def runden_einstellungen(config, grundlage):
    """Einstellungen des Dienstes (Adresse, Wecken) plus die Modelle aus der Arbeitsgrundlage. Steht dort kein
    Entscheidungsmodell, gilt wie am PC der Standard (auto_pilot.wirksames_entscheidungsmodell)."""
    werte = dict(config)
    if grundlage.get("ki_modell"):
        werte["ollama_model"] = grundlage["ki_modell"]
    werte.pop("ki_entscheidungsmodell", None)
    if grundlage.get("ki_entscheidungsmodell") is not None:
        werte["ki_entscheidungsmodell"] = grundlage["ki_entscheidungsmodell"]
    return werte


class Vorlesedienst(AutoPilotService):
    """Liest Scans im Eingang vor und gibt sie in den Ausgang. `app` braucht `austausch`, `config` (dict),
    `logger`, `root` (`after`), optional `monitor` (Wächter auf dem Eingang)."""

    def __init__(self, app, anzeige=None):
        super().__init__(app, immer_an=True, anzeige=anzeige)
        self.austausch = app.austausch
        self._ungelesen_grund = None    # warum zuletzt ungelesen weitergegeben wurde (steht einmal im Log)
        self.vorgelesen = 0             # seit dem Start mit Lesung weitergegeben
        self.ungelesen = 0              # seit dem Start ohne Lesung weitergegeben

    def _protokolliere(self, master, zeile):
        """Kein Angehörigen-Protokoll ohne Sammlung - die Zeile geht ins Log des Dienstes."""
        self._log("info", f"Vorlesen: {zeile}")

    # ------------------------------------------------------------------ Runde
    def _runde(self):
        self.letzte_runde = datetime.now()
        self._unfertige = 0
        if self._pausen > 0:
            return 0
        faellige = [p for p in pdfs_im_eingang(nas_austausch.eingang(self.austausch)) if self._faellig(p)]
        kandidaten = [p for p in faellige
                      if self._ist_stabil(p) or (p in self._text_geprueft and self._text_geprueft[p] == self._dateistand(p))]
        self._unfertige = len(faellige) - len(kandidaten)
        if not kandidaten:
            self._status("warten")
            return 0

        grundlage = nas_austausch.lies_grundlage(self.austausch)
        base_url = self.app.config.get("ollama_url", ollama_client.DEFAULT_URL)
        erreichbar = ollama_client.is_reachable(base_url)
        weckt = grundlage is not None and not erreichbar and self._wecken(None, base_url)
        self._ergaenze_texterkennung(kandidaten)        # braucht keine KI - nutzt die Zeit, in der der Server aufwacht
        if self._abbrechen():
            return 0
        if weckt:
            self._status("server_wecken", gesamt=len(kandidaten))
            return 0
        if grundlage is None:
            return self._ungelesen_weiter(kandidaten, "ungelesen_grundlage",
                                          "keine gültige Arbeitsgrundlage vom PC im Austausch-Ordner")
        if not erreichbar:
            return self._ungelesen_weiter(kandidaten, "ungelesen_server", f"KI-Server {base_url} nicht erreichbar")
        self._weck_start, self._naechstes_wecken, self._weck_fehl_gemeldet, self._server_gemeldet = None, 0.0, False, False

        config = runden_einstellungen(self.app.config, grundlage)
        model = ollama_client.eingestelltes_modell(config)
        status, details = ollama_client.gpu_status(base_url, model)
        if status == "cpu" and not bool(config.get("ki_cpu_erlauben", False)):
            return self._ungelesen_weiter(kandidaten, "ungelesen_gpu",
                                          f"KI-Server rechnet ohne Grafikkarte ({details})")
        if self._ungelesen_grund is not None:
            self._log("info", "Vorlesen: KI-Server und Arbeitsgrundlage wieder da - liest wieder vor.")
            self._ungelesen_grund = None

        entscheidungsmodell = auto_pilot.wirksames_entscheidungsmodell(config, base_url)
        ordnerliste = list(grundlage["ordnerliste"])
        kennung = vorgelesen.ordner_kennung(ordnerliste)
        known_tags, kategorien = grundlage.get("known_tags") or [], grundlage.get("kategorien")
        anzahl = 0
        self._status("runde", gesamt=len(kandidaten))
        for anfang in range(0, len(kandidaten), STAPEL_GROESSE):
            # Je Modell ein Stapel: erst lesen, dann alle Zweitmeinungen - Ollama lädt sonst je Dokument um
            stapel, abbruch = self._lies_vor(kandidaten[anfang:anfang + STAPEL_GROESSE], known_tags, kategorien,
                                             base_url, model)
            for pfad, png, ki in stapel:
                if self._abbrechen():
                    return anzahl
                rang = None
                if ki is not None and entscheidungsmodell:
                    try:
                        rang = auto_pilot.hole_zweitmeinung({"png": png}, ordnerliste, base_url, entscheidungsmodell)
                    except Exception as e:      # ohne Rangliste fragt der PC selbst
                        self._log("warning", f"Vorlesen: Zweitmeinung für {os.path.basename(pfad)} gescheitert: {e}")
                feld = "" if ki is None else vorgelesen.verpacke(ki, rang, model, entscheidungsmodell, kennung)
                if self._gib_weiter(pfad, feld):
                    anzahl += 1
            if abbruch or self._abbrechen():
                break
        self._status("warten")
        return anzahl

    def _lies_vor(self, pfade, known_tags, kategorien, base_url, model):
        """Lesemodell für einen Stapel. :return: ([(pfad, png, ki_antwort oder None)], abgebrochen) - bei einem
        Verbindungsabbruch bleibt der Rest im Eingang (nächste Runde entscheidet neu)."""
        stapel = []
        for nummer, pfad in enumerate(pfade, start=1):
            if self._abbrechen():
                return stapel, True
            self._status("analyse", pfad=pfad, nummer=nummer, gesamt=len(pfade))
            png = PDFHandler.render_page_png(pfad)
            if png is None:
                self._log("warning", f"Vorlesen: Seite 1 von {os.path.basename(pfad)} nicht darstellbar - ungelesen weiter.")
                stapel.append((pfad, None, None))
                continue
            try:
                ki = ollama_client.suggest_filing(png, known_tags=known_tags, base_url=base_url, model=model,
                                                  kategorien=kategorien)
                ki = auto_pilot.datum_von_weiteren_seiten(pfad, ki, base_url, model)   # wie lies_dokument am PC
                ki = auto_pilot.dokumentart_erfragen(pfad, ki, png, base_url, model)
            except Exception as e:
                if not ollama_client.is_reachable(base_url):
                    self._log("warning", f"Vorlesen: Verbindung zum KI-Server verloren ({e}) - Rest bleibt im Eingang.")
                    return stapel, True
                self._log("warning", f"Vorlesen: {os.path.basename(pfad)} nicht gelesen ({e}) - ungelesen weiter.")
                ki = None
            stapel.append((pfad, png, ki if isinstance(ki, dict) else None))
        return stapel, False

    def _ungelesen_weiter(self, kandidaten, ereignis, grund):
        """Nach der Texterkennung ohne Lesung in den Ausgang - einmal ins Log je Grund."""
        if grund != self._ungelesen_grund:
            self._log("warning", f"Vorlesen: {grund} - Post geht ungelesen an den PC, KID liest sie dort selbst.")
            self._ungelesen_grund = grund
        self._status(ereignis, gesamt=len(kandidaten))
        anzahl = 0
        for pfad in kandidaten:
            if self._abbrechen():
                break
            if self._gib_weiter(pfad, ""):
                anzahl += 1
        return anzahl

    def _gib_weiter(self, pfad, feld):
        """Lesung ins PDF (wenn es eine gibt), dann per Umbenennen in den Ausgang. :return: True, wenn weitergegeben"""
        name = os.path.basename(pfad)
        if feld and not PDFHandler.schreibe_gelesen(pfad, feld):
            self._log("warning", f"Vorlesen: Lesung ließ sich nicht in {name} schreiben - ungelesen weiter.")
            feld = ""
        ausgang = nas_austausch.ausgang(self.austausch)
        try:
            os.makedirs(ausgang, exist_ok=True)
            sicher_speichern.verschiebe(pfad, freier_name(ausgang, name))
        except OSError as e:
            self._naechster_versuch[pfad] = time.monotonic() + WIEDERHOLUNG_NACH_FEHLER
            self._log("warning", f"Vorlesen: {name} ließ sich nicht in den Ausgang legen ({e}) - nächster Versuch später.")
            return False
        self._text_geprueft.pop(pfad, None)
        if feld:
            self.vorgelesen += 1
            self._log("info", f"Vorlesen: {name} vorgelesen und in den Ausgang gelegt.")
        else:
            self.ungelesen += 1
            self._log("info", f"Vorlesen: {name} ungelesen in den Ausgang gelegt.")
        return True
