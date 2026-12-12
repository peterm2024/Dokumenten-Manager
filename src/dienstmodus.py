"""
Dienstmodus (Etappe 10, KONZEPT_DIENSTMODUS, Peter 17.11.2026): KID startet ohne Hauptfenster direkt in die
Hintergrund-Automatik. Gedacht für einen Rechner, an dem niemand sitzt (Touch-Panel in der Firma): Auf dem Schirm steht
nur das Statusfenster der Hintergrund-Automatik, keine Dokumentenliste und keine Vorschau.

Start: `KID.exe --dienst` (bzw. `python main.py --dienst`), z.B. als Verknüpfung im Autostart-Ordner. Einstellungen,
Sammlung und Sammlungssperre (einzelstart) wie beim normalen Start; die Sammlung richtet man vorher einmal mit
Oberfläche ein (KI-Adresse, Modelle). Autostart und Neustart aus der Oberfläche heraus: `autostart.py`
(Einstellungen → Vollautomatik).

`DienstApp` ist der schlanke Stellvertreter des Hauptfensters (gui.DokumentenVerwaltung) für den
AutoPilotService: Einstellungen, Sammlung, Protokoll, Ordner-Wächter, Index, Verschieben. Den Tag-Katalog liest der
Dienst selbst aus tags.json (tag_katalog), Werkzeuge gibt es keine, und es wird nie etwas „gerade bearbeitet“.
Das unsichtbare Tk-Wurzelfenster bleibt, damit `root.after` (Statusfenster, Hauptthread) wie gewohnt trägt.

Die Hintergrund-Automatik ist hier immer an (`AutoPilotService(immer_an=True)`), die Einstellung
`auto_pilot_enabled` wird weder gelesen noch verändert. Beenden: Knopf „Dienst beenden“ im Statusfenster (mit
Rückfrage) - danach endet der ganze Prozess.

Sperre über Rechnergrenzen (Schritt 4, posteingang_sperre.py): Beim Start Hinweis in den Posteingang und Lebenszeichen
in den Daten-Ordner, jede Minute aufgefrischt (`dienst_ohne_bildschirm.Lebenszeichen`); überwacht schon ein KID auf einem anderen Rechner, startet der Dienst
nicht. Beim Beenden verschwinden beide Dateien.

Übergabe an die Oberfläche (Etappe 18 Teil 1, Peter 12.12.2026): Startet jemand KID über die Verknüpfung, während der
Dienst läuft, setzt das neue KID das Übergabe-Signal der Sammlung (`einzelstart`); der Dienst sieht es binnen einer halben
Sekunde, beendet sich wie mit „Dienst beenden“, und das neue KID öffnet die Oberfläche (`warte_auf_uebergabe`). Beim
Schließen der Oberfläche startet main.py wieder den Dienst. Dasselbe vom Dienst aus: Knopf „Zur Standardansicht wechseln“
im Statusfenster (`zur_oberflaeche`, neuer Prozess mit `--vom-dienst`).

Nach der Anmeldung ist ein Netzlaufwerk oft noch nicht da: Ist die eingerichtete Sammlung nicht erreichbar, wartet der
Dienst bis zu `WARTEN_S` Sekunden darauf (Peter 25.11.2026: „soll warten, zumindest eine Zeit lang“), mit einem kleinen
Fenster auf dem Schirm. Erst danach meldet er einen Fehler.
"""

import os
from sprache import _, n_
import queue
import threading
import time
import tkinter as tk
import traceback
from tkinter import messagebox, ttk

import app_paths
import auto_pilot
import autostart
import einzelstart
import fehlerfaenger
import ollama_client
import posteingang_sperre
import ui_theme
import vollautomatik_fenster
from app_logger import AppLogger
from auto_pilot_service import AutoPilotService
from config import Config
from dienst_ohne_bildschirm import KeineWerkzeuge, Lebenszeichen
from fehlerfaenger import Fehlerfaenger
from file_operations import FileOperations
from folder_monitor import FolderMonitor
from index_manager import IndexManager
from ui_utils import UIUtils

TITEL = _("KID – Hintergrund-Automatik")
# Fenstersuche in main.py: auch ein Dienst, der noch in der anderen Sprache gestartet wurde (Sprache gilt ab Neustart)
TITEL_ALLE = (TITEL, "KID – Hintergrund-Automatik")
SCHALTER = autostart.SCHALTER
WARTEN_S = 600          # so lange auf eine nicht erreichbare Sammlung warten
PRUEFEN_S = 5           # Pause zwischen zwei Versuchen
UEBERGABE_PRUEFEN_MS = 500      # so oft schaut der Dienst nach dem Übergabe-Signal
UEBERGABE_WARTEN_S = 120        # so lange wartet die Oberfläche höchstens, bis der Dienst die Sammlung freigibt


def ist_dienststart(argv):
    """True, wenn KID im Dienstmodus starten soll (Schalter `--dienst` irgendwo in der Kommandozeile)."""
    return SCHALTER in (argv or [])[1:]


def wartezeit(argv):
    """Sekunden, die der Start auf die Sammlung wartet: nach „Jetzt im Dienstmodus starten“ bzw. „Zur Standardansicht
    wechseln“, bis das alte KID zu ist."""
    if autostart.NEUSTART in (argv or [])[1:]:
        return 20
    return UEBERGABE_WARTEN_S if vom_dienst(argv) else 0


def vom_dienst(argv):
    """True, wenn die Oberfläche aus dem Dienst heraus gestartet wurde (danach wieder in den Dienst)."""
    return autostart.VOM_DIENST in (argv or [])[1:]


def warte_auf_uebergabe(root, sammlung, sekunden=UEBERGABE_WARTEN_S):
    """Verknüpfung bei laufendem Dienst (Etappe 18): kleines Fenster, bis der Dienst die Sammlung freigibt.
    :return: True, wenn sie jetzt diesem KID gehört"""
    fenster = tk.Toplevel(root)
    fenster.withdraw()                        # unsichtbar aufbauen, dann zeigen (FALLSTRICKE #90)
    fenster.title(TITEL)
    rand = UIUtils.px(fenster, 16)
    ttk.Label(fenster, text=_("KID übernimmt von der Hintergrund-Automatik …")).pack(anchor="w", padx=rand, pady=(rand, 4))
    ttk.Label(fenster, text=_("Gleich öffnet sich das gewohnte Fenster. Nach dem Schließen legt KID wieder im "
                              "Hintergrund ab."), foreground="gray40", wraplength=UIUtils.px(fenster, 420),
              justify="left").pack(anchor="w", padx=rand, pady=(0, rand))
    fenster.update_idletasks()
    b, h = fenster.winfo_reqwidth(), fenster.winfo_reqheight()
    fenster.geometry(f"+{max(0, (fenster.winfo_screenwidth() - b) // 2)}+{max(0, (fenster.winfo_screenheight() - h) // 2)}")
    fenster.deiconify()
    ende = time.monotonic() + sekunden
    try:
        while time.monotonic() < ende:
            if einzelstart.belege(sammlung):
                return True
            root.update()
            time.sleep(0.2)
        return False
    finally:
        fenster.destroy()


class WarteFenster(tk.Toplevel):
    """Das einzige Fenster, solange der Dienst auf die Sammlung wartet: Lebenszeichen, Restzeit, „Abbrechen“."""

    def __init__(self, root, abbrechen):
        super().__init__(root)
        self.withdraw()                       # unsichtbar aufbauen, erst platzieren, dann zeigen (FALLSTRICKE #90)
        self.title(TITEL)
        self.protocol("WM_DELETE_WINDOW", abbrechen)
        rand = UIUtils.px(self, 16)
        ttk.Label(self, text=_("Warte auf die Dokumenten-Sammlung")).pack(anchor="w", padx=rand, pady=(rand, 4))
        self.lbl = ttk.Label(self, foreground="gray40", justify="left", wraplength=UIUtils.px(self, 420))
        self.lbl.pack(anchor="w", padx=rand)
        ttk.Button(self, text=_("Abbrechen"), command=abbrechen).pack(anchor="e", padx=rand, pady=rand)
        self.zeige(WARTEN_S)
        self.update_idletasks()
        b, h = self.winfo_reqwidth(), self.winfo_reqheight()
        self.geometry(f"+{max(0, (self.winfo_screenwidth() - b) // 2)}+{max(0, (self.winfo_screenheight() - h) // 2)}")
        self.deiconify()
        self.attributes("-topmost", True)     # wie das Statusfenster im Dienstmodus

    def zeige(self, rest_s):
        self.lbl.config(text=warte_text(rest_s))


def warte_text(rest_s):
    """Ohne Ordnernamen - der Schirm steht offen."""
    minuten = max(1, -(-int(rest_s) // 60))
    return n_("Sie ist noch nicht erreichbar (Netzlaufwerk?). KID versucht es von selbst weiter, noch eine Minute.",
              "Sie ist noch nicht erreichbar (Netzlaufwerk?). KID versucht es von selbst weiter, noch {n} Minuten.",
              minuten).format(n=minuten)


class DienstApp(Lebenszeichen):
    """Stellvertreter des Hauptfensters für die Hintergrund-Automatik. `gestartet` ist False, wenn es nichts zu tun gab
    (keine Sammlung eingerichtet, ein anderes KID überwacht sie) - dann ist das Wurzelfenster schon zerstört. Solange er auf
    die Sammlung wartet, ist es True (die mainloop muss laufen), aber `auto_pilot_service` noch None."""

    dienstmodus = True

    def __init__(self, root):
        self.root = root
        root.withdraw()
        root.title(TITEL)
        self.config = Config()
        self.master_folder = self.config.get("master_folder")
        # Was der AutoPilotService beim Hauptfenster abfragt - hier gibt es nichts zu bearbeiten
        self.is_moving = False
        self.is_saving = False
        self.current_preview_path = None
        self.save_manager = None
        self.tag_manager = None
        self.tool_manager = KeineWerkzeuge()
        self.vollautomatik_fenster = None
        self.posteingang = None
        self.auto_pilot_service = None
        self.warte_fenster = None
        self.gestartet = False
        self.oberflaeche_danach = False      # „Zur Standardansicht wechseln“: main.py startet danach die Oberfläche

        if not self.master_folder:
            messagebox.showerror(TITEL, _("Es ist keine Dokumenten-Sammlung eingerichtet.\n\n"
                                          "Bitte KID einmal normal starten und die Sammlung wählen, dann erneut im "
                                          "Dienstmodus starten."))
            root.destroy()
            return
        ui_theme.wende_an(root)      # dasselbe helle Design wie mit Oberfläche (Etappe 11) - vor dem ersten Fenster
        UIUtils.mindestgroesse_ueberall(root)        # B5: Mindestgröße wie mit Oberfläche
        # Etappe 18: ein über die Verknüpfung gestartetes KID darf den Dienst ablösen - auch, solange er noch wartet
        if einzelstart.dienst_signal_anlegen(self.master_folder):
            root.after(UEBERGABE_PRUEFEN_MS, self._uebergabe_pruefen)
        if os.path.isdir(self.master_folder):
            self._starte()
        else:
            self._warte_auf_sammlung()

    # ---------------------------------------------------------------- Warten auf die Sammlung
    def _warte_auf_sammlung(self):
        """Die Sammlung im Hintergrund suchen (ein Blick auf ein totes Netzlaufwerk kann viele Sekunden hängen)."""
        self.gestartet = True
        self._warten_stopp, self._postfach = threading.Event(), queue.Queue()
        self._warten_ende = time.monotonic() + WARTEN_S
        self.warte_fenster = WarteFenster(self.root, self._warten_abbrechen)
        stopp, postfach, ordner = self._warten_stopp, self._postfach, self.master_folder    # kein self im Thread (FALLSTRICKE #95)

        def suche():
            while not stopp.is_set():
                if os.path.isdir(ordner):
                    postfach.put(True)
                    return
                stopp.wait(PRUEFEN_S)
        threading.Thread(target=suche, name="Warten auf die Sammlung", daemon=True).start()
        self._warten_schritt()

    def _warten_schritt(self):
        """Hauptthread: gefunden, Zeit abgelaufen oder weiter warten."""
        rest = self._warten_ende - time.monotonic()
        if not self._postfach.empty():
            self._warten_zu()
            try:
                self._starte()
            except Exception:                 # main.py fängt nur den sofortigen Start ab - hier ginge der Fehler sonst verloren
                text = traceback.format_exc()
                pfad = fehlerfaenger.startfehler_sichern(text, app_paths.app_dir())
                messagebox.showerror(TITEL, _("Der Dienstmodus konnte nicht gestartet werden.") + "\n\n"
                                     + text.strip().splitlines()[-1] + (f"\n\n{pfad}" if pfad else ""))
                self.root.destroy()
        elif rest <= 0:
            self._warten_zu()
            messagebox.showerror(TITEL, _("Die Dokumenten-Sammlung ist seit {n} Minuten nicht erreichbar:\n{pfad}\n\n"
                                          "Der Dienstmodus startet deshalb nicht. Bitte Netzlaufwerk und Verbindung "
                                          "prüfen und KID erneut starten.").format(n=WARTEN_S // 60,
                                                                                    pfad=self.master_folder))
            self.gestartet = False
            self.root.destroy()
        else:
            self.warte_fenster.zeige(rest)
            self._warten_id = self.root.after(500, self._warten_schritt)

    def _warten_zu(self):
        self._warten_stopp.set()
        self.warte_fenster.destroy()
        self.warte_fenster = None

    def _warten_abbrechen(self):
        self.root.after_cancel(self._warten_id)
        self._warten_zu()
        self.root.quit()

    # ---------------------------------------------------------------- Start
    def _starte(self):
        root, self.gestartet = self.root, False
        app_paths.migrate_legacy_layout(self.master_folder)
        self.logger = AppLogger()
        self.logger.set_log_file(app_paths.log_path(self.master_folder))
        self.logger.info("Dienstmodus gestartet (ohne Hauptfenster, Hintergrund-Automatik).")
        self.fehlerfaenger = Fehlerfaenger(root, self.logger, self._oeffne_log).installieren()
        ollama_client.setze_langsamen_modus(bool(self.config.get("ki_cpu_erlauben", False)))

        # Sperre über Rechnergrenzen (Schritt 4, posteingang_sperre.py): überwacht schon ein KID auf einem anderen
        # Rechner diesen Posteingang (Sammlung auf dem Netzlaufwerk), startet der Dienst hier nicht
        fremd = posteingang_sperre.fremd_aktiv(self.master_folder)
        if fremd:
            wer = posteingang_sperre.beschreibung(fremd)
            self.logger.warning(f"Dienstmodus nicht gestartet: Posteingang wird schon von KID auf {wer} überwacht.")
            messagebox.showinfo(TITEL, _("Diesen Posteingang überwacht schon KID auf {wer}.\n\n"
                                         "Der Dienstmodus startet deshalb hier nicht.").format(wer=wer))
            root.destroy()
            return
        self.posteingang = auto_pilot.finde_posteingang(self.master_folder)
        try:
            posteingang_sperre.belege(self.master_folder, self.posteingang)
        except OSError as e:
            self.logger.warning(f"Dienstmodus: Sperre des Posteingangs nicht möglich ({e}) - läuft ohne.")
        self._lebenszeichen_stopp = threading.Event()
        self._sperre_verloren = False

        self.file_ops = FileOperations(self)          # nur _verschiebe_ohne_duplikat wird gebraucht
        self.index_manager = IndexManager(self)
        self.monitor = FolderMonitor(lambda: None)    # kein Ordnerbaum zu aktualisieren; der Dienst hört als Zuhörer
        self.monitor.start_watching(self.master_folder)

        auto_pilot.protokolliere(self.master_folder, "DIENST    gestartet - Hintergrund-Automatik ohne Hauptfenster",
                                 self.logger)
        self.auto_pilot_service = AutoPilotService(self, immer_an=True, anzeige=vollautomatik_fenster)
        self.auto_pilot_service.start()               # öffnet auch das Statusfenster (vollautomatik_fenster)
        threading.Thread(target=self._lebenszeichen, name="Posteingang-Sperre", daemon=True).start()
        self.gestartet = True

    # ---------------------------------------------------------------- Übergabe an die Oberfläche (Etappe 18)
    def _uebergabe_pruefen(self):
        """Zweimal je Sekunde: Will ein KID mit Oberfläche übernehmen, endet der Dienst wie mit „Dienst beenden“."""
        if not einzelstart.dienst_soll_aufhoeren():
            self.root.after(UEBERGABE_PRUEFEN_MS, self._uebergabe_pruefen)
            return
        if self.warte_fenster is not None:            # wartete noch auf die Sammlung: einfach aufhören
            self._warten_abbrechen()
            return
        if self.auto_pilot_service is None:           # nicht (mehr) gestartet
            self.root.quit()
            return
        auto_pilot.protokolliere(self.master_folder, "DIENST    übergibt an die Oberfläche (Verknüpfung)", self.logger)
        self.beenden()

    def zur_oberflaeche(self):
        """Knopf „Zur Standardansicht wechseln“: Dienst beenden, danach startet main.py die Oberfläche (sie wartet auf die
        Sammlung und startet beim Schließen wieder den Dienst)."""
        self.oberflaeche_danach = True
        auto_pilot.protokolliere(self.master_folder, "DIENST    wechselt zur Oberfläche (Knopf)", self.logger)
        self.beenden()

    def _oeffne_log(self):
        if os.path.exists(self.logger.log_file):
            os.startfile(self.logger.log_file)

    def beenden(self):
        """Hintergrund-Automatik anhalten, Protokollzeile, Prozess beenden."""
        try:
            self._lebenszeichen_stopp.set()
            self.auto_pilot_service.stop()
            posteingang_sperre.gib_frei(self.master_folder, self.posteingang)
            self.monitor.stop_watching()
            self.index_manager.close()
            auto_pilot.protokolliere(self.master_folder, "DIENST    beendet", self.logger)
            self.logger.info("Dienstmodus beendet.\n" + "-" * 40)
        finally:
            self.root.quit()
