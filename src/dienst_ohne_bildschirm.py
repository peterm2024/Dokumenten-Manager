"""
Ablagedienst ohne Bildschirm (Etappe 16, KONZEPT_NAS_DIENST): KID legt auf einem Rechner ohne Oberfläche ab, etwa in einem
Container auf dem NAS. Dritte Startart neben Oberfläche und Dienstmodus, derselbe Ablage-Kern (`AutoPilotService`), aber
ohne tkinter - weder hier noch in einem der geladenen Module (tests/test_modulgrenzen.py).

Zwei Betriebsarten:
- **vorlesen** (Etappe 16 Schritt 7d, mit `KID_AUSTAUSCH`): Der Dienst öffnet keine Sammlung, er liest Scans aus dem
  Eingang des Austausch-Ordners vor und gibt sie in den Ausgang; abgelegt wird am PC (`nas_vorlesen.py`,
  `Vorlesestelle`). Sein Log steht in `Dienst/dienst.log` im Austausch-Ordner. Fehlt der Austausch-Ordner (Freigabe
  nicht eingehängt), endet der Prozess wie unten nach `NEUSTART_NACH_S` mit Code 2.
- **ablegen** (mit `KID_SAMMLUNG`, Schritt 3-6): Der Dienst legt selbst in einer Sammlung ab, wie unten beschrieben.

Start: `python src/dienst_ohne_bildschirm.py`. Einstellungen über die Umgebung:
- `KID_AUSTAUSCH` Pfad des Austausch-Ordners (Betriebsart vorlesen; hat Vorrang)
- `KID_SAMMLUNG`  Pfad der Sammlung (Betriebsart ablegen)
- `KID_KI`        Adresse des KI-Servers, z.B. http://192.168.1.10:11434
- `KID_WECKEN`    MAC der Netzwerkkarte des KI-Servers (optional): Liegt Post da und schläft der Server, weckt ihn der
                  Dienst per Wake-on-LAN. Im Container nur mit `network_mode: host` (der Rundruf muss ins Heimnetz).
Alles Weitere (Modell, Zweitmeinung, …) bei Bedarf in `settings.json` im Dienst-Ordner, gleiche Schlüssel wie am PC.

Alles, was der Dienst schreibt, liegt in der Sammlung oder in ihrem Daten-Ordner, im Unterordner `Dienst` (eigener
Suchindex, `dienst.log`). Auf einem NAS kann die Sammlung verschlüsselt sein - Volltext und Dateinamen gehören dann nicht in
ein Docker-Volume daneben. Aus demselben Grund stehen auf der Konsole (Container-Protokoll) nur Zustände, nie Dateinamen.

Der Dienst arbeitet nur an einer erkannten Sammlung (`was_fehlt`) und legt sie nie selbst an: Ist der verschlüsselte Ordner
nach einem NAS-Neustart noch zu, fehlt sie - sonst entstünde daneben eine leere. Nach `NEUSTART_NACH_S` beendet sich der
Prozess mit Code 2; der Container startet neu und sieht einen inzwischen geöffneten Ordner.

Was sonst `root.after` auf den Hauptthread bringt, geht hier durch eine Warteschlange (`Warteschlange`), die der
Hauptthread abarbeitet. Das Statusfenster vertritt `Konsolenanzeige`: Zustände wie „KI-Server wird geweckt“ als eine Zeile
auf der Konsole, ohne Namen.
"""

import logging
import os
import queue
import signal
import sys
import threading
import time
import traceback

import app_paths
import auto_pilot
import nas_austausch
import ollama_client
import posteingang_sperre
import server_wecken
import sicher_speichern
from app_logger import AppLogger
from auto_pilot_service import AutoPilotService
from config import Config
from folder_monitor import FolderMonitor
from index_manager import IndexManager
from nas_vorlesen import Vorlesedienst

PRUEFEN_S = 30              # Pause zwischen zwei Blicken, solange die Sammlung fehlt oder ein anderer sie überwacht
NEUSTART_NACH_S = 600       # so lange auf die Sammlung warten, dann Prozessende (Code 2) für einen Neustart des Containers
CODE_OK, CODE_FALSCH_EINGERICHTET, CODE_SAMMLUNG_FEHLT, CODE_ABSTURZ = 0, 1, 2, 3

konsole = logging.getLogger("KID-Dienst")       # nur Zustände, nie Datei- oder Ordnernamen aus der Sammlung


class KeineWerkzeuge:
    """Ersatz für den ToolManager: In einem Dienst gibt es keine offenen Werkzeuge, die von Verschiebungen hören."""

    def notify_file_moved(self, alt, neu):
        pass


class Lebenszeichen:
    """Sperre über Rechnergrenzen (posteingang_sperre) während des Laufs halten; gemeinsam mit dem Dienstmodus
    (dienstmodus.DienstApp). Erwartet `master_folder`, `logger`, `auto_pilot_service`, `_lebenszeichen_stopp`."""

    _sperre_verloren = False

    def _lebenszeichen(self):
        """Hintergrund-Thread: Sperre jede Minute auffrischen. Hat sie inzwischen ein anderes KID (zwei Dienste fast
        gleichzeitig gestartet), pausiert dieser Dienst, bis sie wieder frei ist - eine Zeile im Protokoll."""
        while not self._lebenszeichen_stopp.wait(posteingang_sperre.LEBENSZEICHEN_S):
            self.pruefe_sperre()

    def pruefe_sperre(self):
        try:
            frei = posteingang_sperre.erneuere(self.master_folder)
        except OSError as e:
            self.logger.warning(f"Dienstmodus: Lebenszeichen nicht geschrieben ({e}).")
            return
        if not frei and not self._sperre_verloren:
            wer = posteingang_sperre.beschreibung(posteingang_sperre.lies(self.master_folder) or {})
            auto_pilot.protokolliere(self.master_folder, f"WARNUNG   Posteingang wird inzwischen von KID auf {wer} "
                                                         "überwacht - dieser Dienst pausiert", self.logger)
            self._sperre_verloren = True
            self.auto_pilot_service.pausieren()
            self.auto_pilot_service._status("fremd", text=f"Diesen Posteingang überwacht inzwischen KID auf {wer} - "
                                                          "hier pausiert die Hintergrund-Automatik.")
        elif frei and self._sperre_verloren:
            auto_pilot.protokolliere(self.master_folder, "OK        Posteingang wieder frei - Dienst läuft weiter",
                                     self.logger)
            self._sperre_verloren = False
            self.auto_pilot_service.fortsetzen()


class Warteschlange:
    """Steht an der Stelle von `root`: `after` reiht ein, `laufe` arbeitet im Hauptthread ab, bis `stopp` gesetzt ist."""

    def __init__(self):
        self._auftraege = queue.SimpleQueue()

    def after(self, ms, fn):
        if ms:
            raise ValueError("Ohne Bildschirm gibt es nur sofortige Aufträge")
        self._auftraege.put(fn)

    def laufe(self, stopp, logger=None):
        while not stopp.is_set():
            try:
                fn = self._auftraege.get(timeout=0.5)
            except queue.Empty:
                continue
            try:
                fn()
            except Exception as e:
                if logger is not None:
                    logger.error(f"Dienst: Auftrag gescheitert: {e}")


class Konsolenanzeige:
    """Steht an der Stelle des Statusfensters (Modul vollautomatik_fenster): meldet Zustandswechsel als eine Zeile auf
    der Konsole. Nur Zustände ohne Namen - Dateinamen trägt `melde` mit `pfad`/`ziel`, die bleiben hier ungenutzt."""

    ZUSTAENDE = {"warten": "wartet auf Post", "runde": "arbeitet", "server_weg": "KI-Server nicht erreichbar",
                 "server_wecken": "KI-Server schläft - Weck-Signal gesendet, warte bis 5 Minuten",
                 "texterkennung": "ergänzt die Texterkennung",
                 "gpu_weg": "KI-Server rechnet ohne Grafikkarte - pausiert", "fremd": "Posteingang von anderem KID überwacht",
                 # Betriebsart vorlesen (nas_vorlesen.py)
                 "ungelesen_grundlage": "keine Arbeitsgrundlage vom PC - gibt Post ungelesen weiter",
                 "ungelesen_server": "KI-Server nicht erreichbar - gibt Post ungelesen weiter",
                 "ungelesen_gpu": "KI-Server rechnet ohne Grafikkarte - gibt Post ungelesen weiter"}

    def __init__(self):
        self.letzter = None

    def melde(self, app, ereignis, **_daten):
        text = self.ZUSTAENDE.get(ereignis)
        if text and text != self.letzter:
            self.letzter = text
            konsole.info(text)

    def synchronisiere(self, app, beim_start=False):
        pass


class Verschieben:
    """Das Einzige, was der Dienst von FileOperations braucht."""

    @staticmethod
    def _verschiebe_ohne_duplikat(quelle, ziel):
        sicher_speichern.verschiebe(quelle, ziel)


def was_fehlt(master):
    """Woran es fehlt, damit der Dienst hier arbeiten darf (für Konsole und Protokoll, ohne Namen) - "" = nichts. Der
    Daten-Ordner ist die Kennung: Es gibt ihn erst, wenn ein KID mit Oberfläche die Sammlung eingerichtet hat."""
    if not os.path.isdir(master):
        return "Sammlung nicht erreichbar (verschlüsselter Ordner geschlossen?)"
    if not os.path.isfile(app_paths.tags_path(master)):
        return "Sammlung nicht eingerichtet - bitte einmal mit KID am PC öffnen"
    if auto_pilot.finde_posteingang(master) is None:
        return "Sammlung ohne Posteingang"
    return ""


def lies_einstellungen(master, umgebung):
    """settings.json aus dem Dienst-Ordner (falls vorhanden), darüber die Umgebung. Gespeichert wird nichts."""
    config = Config(os.path.join(app_paths.dienst_dir(master), "settings.json"))
    config.data["master_folder"] = master
    if umgebung.get("KID_KI", "").strip():
        config.data["ollama_url"] = umgebung["KID_KI"].strip()
    if umgebung.get("KID_WECKEN", "").strip():
        config.data[server_wecken.EINSTELLUNG_MAC] = umgebung["KID_WECKEN"].strip()
    return config


class Ablagedienst(Lebenszeichen):
    """Stellvertreter des Hauptfensters für den AutoPilotService, ohne Bildschirm."""

    dienstmodus = True

    def __init__(self, master, umgebung=None):
        self.master_folder = os.path.abspath(master)
        self.umgebung = os.environ if umgebung is None else umgebung
        self.root = Warteschlange()
        self.stopp = threading.Event()
        self.code = CODE_OK
        # Was der AutoPilotService beim Hauptfenster abfragt - hier gibt es nichts zu bearbeiten
        self.is_moving = False
        self.is_saving = False
        self.current_preview_path = None
        self.save_manager = None
        self.tag_manager = None
        self.tool_manager = KeineWerkzeuge()
        self.file_ops = Verschieben()
        self.auto_pilot_service = None
        self._gemeldet = ""

    # ---------------------------------------------------------------- Warten
    def _melde_einmal(self, text):
        if text != self._gemeldet:
            self._gemeldet = text
            konsole.info(text or "bereit")

    def hindernis(self):
        """Warum der Dienst jetzt nicht beginnen darf; "" = los."""
        fehlt = was_fehlt(self.master_folder)
        if fehlt:
            return fehlt
        fremd = posteingang_sperre.fremd_aktiv(self.master_folder)
        return f"Posteingang überwacht KID auf {posteingang_sperre.beschreibung(fremd)}" if fremd else ""

    def warte(self):
        """Wartet, bis nichts mehr im Weg ist. False = beenden: abgebrochen oder Sammlung zu lange nicht da."""
        ende = time.monotonic() + NEUSTART_NACH_S
        while not self.stopp.is_set():
            hindernis = self.hindernis()
            self._melde_einmal(hindernis)
            if not hindernis:
                return True
            if was_fehlt(self.master_folder) and time.monotonic() >= ende:     # nur ein anderer überwacht: weiter warten
                self.code = CODE_SAMMLUNG_FEHLT
                return False
            self.stopp.wait(PRUEFEN_S)
        return False

    # ---------------------------------------------------------------- Lauf
    def starte(self):
        ordner = app_paths.dienst_dir(self.master_folder)
        os.makedirs(ordner, exist_ok=True)
        self.config = lies_einstellungen(self.master_folder, self.umgebung)
        self.logger = AppLogger()
        self.logger.set_log_file(os.path.join(ordner, "dienst.log"))
        self.logger.info("Dienst ohne Bildschirm gestartet.")
        ollama_client.setze_langsamen_modus(bool(self.config.get("ki_cpu_erlauben", False)))
        self.posteingang = auto_pilot.finde_posteingang(self.master_folder)
        posteingang_sperre.belege(self.master_folder, self.posteingang)
        self._lebenszeichen_stopp = threading.Event()
        self.index_manager = IndexManager(self, index_pfad=os.path.join(ordner, app_paths.INDEX_FILE_NAME))
        # Nur der Posteingang: Ein Wächter über die ganze Sammlung bräuchte unter Linux je Ordner einen Platz (inotify)
        self.monitor = FolderMonitor(lambda: None)
        try:
            self.monitor.start_watching(self.posteingang)
        except OSError as e:
            self.logger.warning(f"Dienst: Ordner-Wächter nicht möglich ({e}) - sieht jede Minute nach.")
        auto_pilot.protokolliere(self.master_folder, "DIENST    gestartet - Ablage ohne Bildschirm", self.logger)
        self.auto_pilot_service = AutoPilotService(self, immer_an=True, anzeige=Konsolenanzeige())
        self.auto_pilot_service.start()
        threading.Thread(target=self._lebenszeichen, name="Posteingang-Sperre", daemon=True).start()
        konsole.info("läuft")

    def pruefe_sperre(self):
        """Ist die Sammlung weg (verschlüsselter Ordner geschlossen), nichts mehr schreiben, sondern neu starten."""
        fehlt = was_fehlt(self.master_folder)
        if fehlt:
            self._melde_einmal(fehlt)
            self.code = CODE_SAMMLUNG_FEHLT
            self.stopp.set()
            return
        super().pruefe_sperre()

    def beende(self):
        self._lebenszeichen_stopp.set()
        self.auto_pilot_service.stop()
        self.monitor.stop_watching()
        self.index_manager.close()
        if not was_fehlt(self.master_folder):
            posteingang_sperre.gib_frei(self.master_folder, self.posteingang)
            auto_pilot.protokolliere(self.master_folder, "DIENST    beendet", self.logger)
        self.logger.info("Dienst ohne Bildschirm beendet.\n" + "-" * 40)
        self.logger.schliesse()
        konsole.info("beendet")

    def laufe(self):
        """Bis `stopp` gesetzt wird (SIGTERM, Sammlung weg). :return: Code für das Prozessende"""
        if self.warte():
            self.starte()
            try:
                self.root.laufe(self.stopp, self.logger)
            finally:
                self.beende()
        return self.code


def einstellungen_aus_umgebung(umgebung):
    """Betriebsart vorlesen: nur Adresse und Wecken aus der Umgebung - die Modelle kommen aus der Arbeitsgrundlage."""
    config = {"ollama_url": umgebung.get("KID_KI", "").strip() or ollama_client.DEFAULT_URL}
    if umgebung.get("KID_WECKEN", "").strip():
        config[server_wecken.EINSTELLUNG_MAC] = umgebung["KID_WECKEN"].strip()
    return config


class Vorlesestelle:
    """Stellvertreter des Hauptfensters für die Betriebsart vorlesen (Etappe 16 Schritt 7d): keine Sammlung, keine
    Sperre, kein Suchindex - nur der Austausch-Ordner."""

    dienstmodus = True

    def __init__(self, austausch, umgebung=None):
        self.austausch = os.path.abspath(austausch)
        self.umgebung = os.environ if umgebung is None else umgebung
        self.master_folder = None
        self.root = Warteschlange()
        self.stopp = threading.Event()
        self.code = CODE_OK
        self.auto_pilot_service = None
        self._gemeldet = None

    def _melde_einmal(self, text):
        if text != self._gemeldet:
            self._gemeldet = text
            konsole.info(text or "bereit")

    def hindernis(self):
        """"" = los. Den Austausch-Ordner selbst legt der Dienst nie an (Freigabe nicht eingehängt?)."""
        return "" if os.path.isdir(self.austausch) else "Austausch-Ordner nicht erreichbar"

    def warte(self):
        """Wie Ablagedienst.warte: False = beenden (abgebrochen oder Austausch-Ordner zu lange nicht da)."""
        ende = time.monotonic() + NEUSTART_NACH_S
        while not self.stopp.is_set():
            hindernis = self.hindernis()
            self._melde_einmal(hindernis)
            if not hindernis:
                return True
            if time.monotonic() >= ende:
                self.code = CODE_SAMMLUNG_FEHLT
                return False
            self.stopp.wait(PRUEFEN_S)
        return False

    def _wache(self):
        """Hintergrund-Thread: Verschwindet der Austausch-Ordner, nichts mehr schreiben, sondern neu starten."""
        while not self.stopp.wait(PRUEFEN_S):
            hindernis = self.hindernis()
            if hindernis:
                self._melde_einmal(hindernis)
                self.code = CODE_SAMMLUNG_FEHLT
                self.stopp.set()

    def starte(self):
        eingang = nas_austausch.eingang(self.austausch)
        for ordner in (eingang, nas_austausch.ausgang(self.austausch), nas_austausch.dienst_ordner(self.austausch)):
            os.makedirs(ordner, exist_ok=True)
        self.config = einstellungen_aus_umgebung(self.umgebung)
        self.logger = AppLogger()
        self.logger.set_log_file(os.path.join(nas_austausch.dienst_ordner(self.austausch), "dienst.log"))
        self.logger.info("Dienst ohne Bildschirm gestartet - Betriebsart vorlesen.")
        ollama_client.setze_langsamen_modus(False)
        self.monitor = FolderMonitor(lambda: None)
        try:
            self.monitor.start_watching(eingang)
        except OSError as e:
            self.logger.warning(f"Dienst: Ordner-Wächter nicht möglich ({e}) - sieht jede Minute nach.")
        self.auto_pilot_service = Vorlesedienst(self, anzeige=Konsolenanzeige())
        self.auto_pilot_service.start()
        threading.Thread(target=self._wache, name="Austausch-Wache", daemon=True).start()
        konsole.info("läuft - liest vor")

    def beende(self):
        self.auto_pilot_service.stop()
        self.monitor.stop_watching()
        self.logger.info("Dienst ohne Bildschirm beendet.\n" + "-" * 40)
        self.logger.schliesse()
        konsole.info("beendet")

    def laufe(self):
        """Bis `stopp` gesetzt wird (SIGTERM, Austausch-Ordner weg). :return: Code für das Prozessende"""
        if self.warte():
            self.starte()
            try:
                self.root.laufe(self.stopp, self.logger)
            finally:
                self.beende()
        return self.code


def main(umgebung=None):
    umgebung = os.environ if umgebung is None else umgebung
    logging.basicConfig(stream=sys.stdout, format="%(asctime)s  %(message)s", datefmt="%Y-%m-%d %H:%M:%S")
    konsole.setLevel(logging.INFO)
    # Dateinamen nur ins dienst.log, nie auf die Konsole (auch nicht vor dem Start oder aus einem Thread)
    intern = logging.getLogger("DocManager")
    intern.propagate = False
    intern.addHandler(logging.NullHandler())
    threading.excepthook = lambda a: intern.error("".join(traceback.format_exception(a.exc_type, a.exc_value, a.exc_traceback)))
    austausch = umgebung.get("KID_AUSTAUSCH", "").strip()
    master = umgebung.get("KID_SAMMLUNG", "").strip()
    if austausch:
        dienst = Vorlesestelle(austausch, umgebung)
    elif master:
        dienst = Ablagedienst(master, umgebung)
    else:
        konsole.error("KID_AUSTAUSCH (Austausch-Ordner zum Vorlesen) oder KID_SAMMLUNG (Sammlung zum Ablegen) fehlt.")
        return CODE_FALSCH_EINGERICHTET
    for name in ("SIGTERM", "SIGINT"):
        signal.signal(getattr(signal, name), lambda *_: dienst.stopp.set())
    konsole.info(f"Start, Ortszeit {time.strftime('%d.%m.%Y %H:%M')} ({time.tzname[time.localtime().tm_isdst > 0]})")
    try:
        return dienst.laufe()
    except Exception as e:
        intern.error(traceback.format_exc())
        konsole.error(f"Abgebrochen: {type(e).__name__} (Einzelheiten im dienst.log)")
        return CODE_ABSTURZ


if __name__ == "__main__":
    sys.exit(main())
