# Dokumenten-Manager (KI Edition) - KID
# Copyright (C) 2026 Peter Metz
#
# Freie Software unter der GNU Affero General Public License v3.0 —
# siehe die Datei LICENSE im Projektverzeichnis. Bereitgestellt ohne
# jede Gewährleistung.

import os
import sys

# Die App-Module liegen in src/ (Aufräumen 05.09.2026), behalten aber ihre flachen
# Namen (import gui, import auto_pilot, ...) - src/ kommt dafür in den Suchpfad.
# In der EXE ist das wirkungslos (PyInstaller packt die Module direkt ein).
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "src"))

import tkinter as tk
from tkinter import messagebox
import app_paths
import autostart
import dienstmodus
import einzelstart
import fehlerfaenger
from config import Config
from gui import DokumentenVerwaltung
from help_window import APP_NAME
from sprache import _

def main():
    """
    Startpunkt der Anwendung. 
    Initialisiert das Tkinter-Hauptfenster und startet die DokumentenVerwaltung.
    """
    root = tk.Tk()
    try:
        # settings.json, Vorlagen und das Protokoll ohne Sammlung werden relativ zum Arbeitsverzeichnis
        # gesucht. Das bestimmt aber der Startweg und kann auch C:\Windows\System32 sein (FALLSTRICKE #102).
        os.chdir(app_paths.app_dir())
        # Zwei KID auf derselben Sammlung kämen sich in die Quere (einzelstart.py): Der zweite Doppelklick holt nur das erste nach vorn.
        dienst = dienstmodus.ist_dienststart(sys.argv)
        # Etappe 18: aus dem Dienst heraus gestartet („Zur Standardansicht wechseln“) oder ihn über die Verknüpfung
        # abgelöst - nach dem Schließen der Oberfläche läuft wieder der Dienst
        zurueck_in_dienst = dienstmodus.vom_dienst(sys.argv)
        sammlung = Config().get("master_folder") or app_paths.app_dir()
        belegt = einzelstart.belege(sammlung, dienstmodus.wartezeit(sys.argv))
        if not belegt and not dienst and einzelstart.bitte_dienst_aufhoeren(sammlung):
            root.withdraw()
            belegt = dienstmodus.warte_auf_uebergabe(root, sammlung)
            if belegt:
                zurueck_in_dienst = True
                root.deiconify()
            else:
                root.attributes("-topmost", True)
                messagebox.showinfo(dienstmodus.TITEL, _("Die Hintergrund-Automatik antwortet nicht. Bitte im "
                                                         "Statusfenster „Dienst beenden“ wählen und KID erneut starten."))
                root.destroy()
                return
        if not belegt:
            root.withdraw()
            root.attributes("-topmost", True)        # das Statusfenster des Dienstes liegt obenauf und verdeckte die Meldung
            if dienst:
                # Kein zweiter Dienst und kein Dienst neben einem offenen KID auf derselben Sammlung
                messagebox.showinfo(dienstmodus.TITEL, _("KID läuft für diese Sammlung schon - der Dienstmodus "
                                                         "startet deshalb nicht."))
            elif not einzelstart.hole_nach_vorn(APP_NAME) and any(einzelstart.hole_nach_vorn(t)
                                                                  for t in dienstmodus.TITEL_ALLE):
                messagebox.showinfo(dienstmodus.TITEL, _("KID läuft für diese Sammlung gerade im Dienstmodus.\n\nFür "
                                                         "die Oberfläche zuerst „Dienst beenden“ wählen, dann KID "
                                                         "erneut starten."))
            root.destroy()
            return
        fehlerfaenger.absturz_protokoll_starten(app_paths.app_dir())
        if dienst:
            # Dienstmodus (Etappe 10): ohne Hauptfenster direkt in die Hintergrund-Automatik
            app = dienstmodus.DienstApp(root)
            if not app.gestartet:
                return
        else:
            app = DokumentenVerwaltung(root)
    except Exception:
        # Absturz schon beim Aufbau des Hauptfensters: noch kein Logger, keine Konsole
        # (EXE) - Traceback neben die EXE schreiben und den Pfad anzeigen, damit ein
        # Beta-Tester etwas zum Mitschicken hat (fehlerfaenger.py, 13.09.2026).
        import traceback
        text = traceback.format_exc()
        pfad = fehlerfaenger.startfehler_sichern(text, app_paths.app_dir())
        root.withdraw()
        messagebox.showerror(
            _("Start fehlgeschlagen"),
            _("Das Programm konnte nicht gestartet werden.") + "\n\n"
            + text.strip().splitlines()[-1] + "\n\n"
            + (_("Die Einzelheiten stehen in:") + f"\n{pfad}" if pfad else text))
        raise
    root.mainloop()
    if dienst:
        if getattr(app, "oberflaeche_danach", False) is True:          # „Zur Standardansicht wechseln“ (Etappe 18)
            autostart.starte_oberflaeche()
    elif getattr(app, "dienst_danach", False) is True or zurueck_in_dienst:   # „is True“: ein Platzhalter im Test startet nie einen Dienst
        autostart.starte_dienst()          # „Jetzt im Dienstmodus starten“ (Einstellungen) bzw. zurück nach der Übergabe

if __name__ == "__main__":
    main()