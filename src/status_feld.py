"""
Feld „Status“ im Eigenschaften-Panel (Etappe 17 Schritt 2, KONZEPT_DOKUMENTSTATUS.md): flaches Eingabefeld wie das Datum,
die Beschriftung „Status ▼“ (oder Alt+↓ im Feld) klappt die Werteliste auf. Eine Wahl aus der Liste, Return oder das
Verlassen des Feldes speichert sofort - nur den Status, nur in das Dokument, für das das Feld gefüllt wurde (auch wenn
inzwischen ein anderes angeklickt ist). Esc stellt den gespeicherten Wert wieder her. Ein neu getippter Wert kommt in
die Werteliste der Einstellungen.

Ohne Status steht grau „– kein Status –“ im Feld (Peter 05.12.2026), solange es nicht angeklickt ist. Der Platzhalter
ist nur Anzeige: Gelesen wird das Feld ausschließlich über `eingabe()`, die ihn als "" liefert.

Titel, Tags und deren Speicherweg (save_manager) bleiben unberührt: Der Status schreibt über
`PDFHandler.write_custom_metadata(pfad, {"KID_Status": …})`, das alle übrigen Felder behält.
"""
import os
import tkinter as tk
import tkinter.font as tkfont

import aktivitaet
import app_paths
import dokumentstatus
import ui_theme
from pdf_handler import PDFHandler
from ui_utils import Tooltip
from sprache import _

SPALTE = "status"         # Spalten-ID in der Dokumentenliste (layout_builder)
KEIN_STATUS = _("Kein Status")
# Ohne Status grau im Feld - nur Anzeige (dokumentstatus: ins PDF kommt nie ein Platzhalter)
LEER_IM_FELD = _("– kein Status –")
# Rechtsklick in der Dokumentenliste und „Status ▼“: zeigt alle Dokumente mit dem Status (status:… im Suchfeld)
MENUE_STATUS_SUCHEN = _("Alle mit diesem Status zeigen")


def status_der_zeile(tree, iid):
    """Gespeicherter Status einer Zeile der Dokumentenliste, "" ohne Status (Anzeige „–“). Die Spalte zählt auch,
    wenn sie ausgeblendet ist - die Werte stehen trotzdem in der Zeile."""
    spalten = list(tree["columns"])
    if SPALTE not in spalten:
        return ""
    werte = tree.item(iid, "values")
    i = spalten.index(SPALTE)
    wert = str(werte[i]) if len(werte) > i else ""
    return "" if wert in ("", dokumentstatus.LEER_IN_DER_LISTE) else wert


def zeile_aktualisieren(app, pfad, wert):
    """Die Listenzeile des Dokuments direkt nachführen, ohne Neuaufbau (wie Auto-Save und Datum)."""
    tree = getattr(app, "tree_files", None)
    if tree is None:
        return
    spalten = list(tree["columns"])
    if SPALTE not in spalten:
        return
    i = spalten.index(SPALTE)
    schluessel = app_paths.pfad_schluessel(os.path.relpath(pfad, app.master_folder))
    for item in tree.get_children():
        vals = list(tree.item(item, "values"))
        if len(vals) > 4 and app_paths.pfad_schluessel(vals[4]) == schluessel:
            vals += [""] * (len(spalten) - len(vals))
            vals[i] = dokumentstatus.anzeige(wert)
            tree.item(item, values=vals)
            break


# ---------- Viele Dokumente: Rechtsklick „Status setzen ▸“ (Bauschritt 4) ----------
MENUE_STATUS_SETZEN = _("Status setzen")


def fuelle_status_menue(app, menu, bisher):
    """Untermenü „Status setzen ▸“ für die Markierung neu füllen. `bisher` = {Pfad: gespeicherter Status} der
    markierten Dokumente; haben alle denselben, ist er angehakt."""
    menu.delete(0, tk.END)
    werte = dokumentstatus.werte(app.config.get(dokumentstatus.EINSTELLUNG_WERTE, None))
    gemeinsam = set(bisher.values())
    var = tk.StringVar(menu, value=gemeinsam.pop() if len(gemeinsam) == 1 else "\x00")
    menu._var = var                           # Variable lebt so lange wie das Menü
    for wert in werte:
        menu.add_radiobutton(label=wert, value=wert, variable=var,
                             command=lambda w=wert: setze_status_fuer(app, bisher, w))
    menu.add_separator()
    menu.add_radiobutton(label=KEIN_STATUS, value="", variable=var,
                         command=lambda: setze_status_fuer(app, bisher, ""))


def setze_status_fuer(app, bisher, wert):
    """
    Status `wert` ("" = keiner) in alle Dokumente aus `bisher` ({Pfad: bisheriger Status}) schreiben - nur
    KID_STATUS, alle übrigen Felder bleiben (write_custom_metadata). Dokumente, die ihn schon haben, werden nicht
    angefasst. Reiner Erfolg meldet sich in der Leiste, sonst ein Fenster mit den Zahlen (geschützte oder geöffnete
    PDFs, verschwundene Dateien). :return: Anzahl geschriebener Dokumente.
    """
    wert = dokumentstatus.bereinige(wert, dokumentstatus.werte(app.config.get(dokumentstatus.EINSTELLUNG_WERTE, None)))
    offen = [p for p, alt in bisher.items() if (alt or "") != wert]
    if not offen:
        return 0
    geschrieben, fehlt, gescheitert = [], 0, 0
    app.is_saving = True                      # der Watchdog baut währenddessen nichts neu auf
    try:
        with aktivitaet.phase(_("Setze Status bei {n} Dokumenten…").format(n=len(offen))) as phase:
            for n, pfad in enumerate(offen, 1):
                phase.melde(_("Setze Status {n}/{gesamt}…").format(n=n, gesamt=len(offen)))
                aktivitaet.atme()
                if not os.path.exists(pfad):
                    fehlt += 1
                elif PDFHandler.write_custom_metadata(pfad, {"KID_Status": wert}, still=True):
                    geschrieben.append(pfad)
                else:
                    gescheitert += 1
    finally:
        app.root.after(1500, lambda: setattr(app, "is_saving", False))
    for pfad in geschrieben:
        zeile_aktualisieren(app, pfad, wert)
    feld = getattr(app, "status_feld", None)
    if feld is not None:
        feld.von_aussen_gesetzt(geschrieben, wert)
    was = _("Status „{wert}“").format(wert=wert) if wert else _("Status entfernt")
    if not fehlt and not gescheitert:
        aktivitaet.erledigt(_("{was}: {n} Dokumente").format(was=was, n=len(geschrieben)))
    else:
        from tkinter import messagebox
        zeilen = [_("{was}: {n} von {gesamt} Dokumenten.").format(was=was, n=len(geschrieben), gesamt=len(offen))]
        if gescheitert:
            zeilen.append(_("{n} ließen sich nicht schreiben (geschützt oder in einem anderen Programm "
                            "geöffnet).").format(n=gescheitert))
        if fehlt:
            zeilen.append(_("{n} gibt es an ihrem Ort nicht mehr.").format(n=fehlt))
        app.logger.warning(f"Status setzen: {len(geschrieben)} von {len(offen)} geschrieben, {gescheitert} gescheitert, "
                           f"{fehlt} nicht mehr da")
        messagebox.showwarning(MENUE_STATUS_SETZEN, "\n".join(zeilen), parent=app.root)
    return len(geschrieben)


class StatusFeld:
    def __init__(self, app, tabelle):
        self.app = app
        self._pfad = None            # Dokument, für das das Feld gefüllt ist
        self._gespeichert = ""
        self._platzhalter = False    # steht gerade „– kein Status –“ im Feld?
        self.zelle = tk.Frame(tabelle, bg=ui_theme.FARBEN["flaeche"])
        self.entry = tk.Entry(self.zelle, relief="flat", bd=0, font=tkfont.nametofont("TkDefaultFont"))
        self.entry.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        self._schrift_normal = self.entry.cget("foreground")
        self.entry.bind("<Return>", self._return)
        self.entry.bind("<KP_Enter>", self._return)
        self.entry.bind("<Escape>", self.zurueck)
        self.entry.bind("<FocusIn>", self._fokus_rein, add="+")
        self.entry.bind("<FocusOut>", self._fokus_raus, add="+")
        self.entry.bind("<Alt-Down>", self.liste_aufklappen)
        Tooltip(self.entry, _("Bearbeitungsstand des Dokuments (Offen, Bezahlen, Erledigt …). Liste über „Status ▼“ "
                              "oder Alt+↓; ein eigener Wert wird einfach eingetippt. Return oder Verlassen des Feldes "
                              "speichert, Esc stellt den gespeicherten Wert wieder her. Alle Dokumente mit einem "
                              "Status findet status:offen im Suchfeld (oder „Status ▼“ → „Alle mit diesem Status "
                              "zeigen“)."))

    # ---------- Werte ----------
    def werte(self):
        return dokumentstatus.werte(self.app.config.get(dokumentstatus.EINSTELLUNG_WERTE, None))

    # ---------- Anzeigen ----------
    def zeige(self, pfad, status):
        """Feld für ein (anderes) Dokument füllen; eine noch nicht gespeicherte Eingabe gehört dem bisherigen."""
        self.uebernehmen()
        self._pfad = pfad
        self._gespeichert = status or ""
        self._setze_text(self._gespeichert)

    def leeren(self):
        self.uebernehmen()
        self._pfad = None
        self._gespeichert = ""
        self._setze_text("")

    def _setze_text(self, text, mit_platzhalter=None):
        """Feldinhalt setzen; leer und nicht angeklickt (bzw. `mit_platzhalter`) zeigt es grau den Platzhalter."""
        self.entry.delete(0, tk.END)
        if mit_platzhalter is None:
            mit_platzhalter = not self._hat_fokus()
        self._platzhalter = not text and self._pfad is not None and mit_platzhalter
        self.entry.insert(0, LEER_IM_FELD if self._platzhalter else text)
        self.entry.config(foreground=ui_theme.FARBEN["leise"] if self._platzhalter else self._schrift_normal)

    def _hat_fokus(self):
        try:
            return self.entry.focus_get() is self.entry
        except (KeyError, tk.TclError):         # Fokus in einem Aufklappmenü kennt Tk nicht als Widget
            return False

    def eingabe(self):
        """Was im Feld steht - der graue Platzhalter zählt als leer."""
        return "" if self._platzhalter else self.entry.get()

    def _fokus_rein(self, _event=None):
        if self._platzhalter:
            self._setze_text("", mit_platzhalter=False)

    def _fokus_raus(self, _event=None):
        self.uebernehmen()
        if not self.eingabe():
            self._setze_text("", mit_platzhalter=True)

    def zurueck(self, _event=None):
        self._setze_text(self._gespeichert)
        return "break"

    # ---------- Liste ----------
    def liste_aufklappen(self, _event=None):
        """Werte als Aufklappmenü unter dem Feld; die Wahl wird sofort gespeichert."""
        if self._pfad is None:
            return "break"
        menu = tk.Menu(self.zelle, tearoff=0)
        aktuell = tk.StringVar(menu, value=self._gespeichert)
        menu._var = aktuell                   # Variable lebt so lange wie das Menü
        for wert in self.werte():
            menu.add_radiobutton(label=wert, value=wert, variable=aktuell, command=lambda w=wert: self.waehle(w))
        if self._gespeichert and self._gespeichert not in self.werte():
            menu.add_radiobutton(label=self._gespeichert, value=self._gespeichert, variable=aktuell)
        menu.add_separator()
        menu.add_command(label=KEIN_STATUS, command=lambda: self.waehle(""))
        if self._gespeichert:
            menu.add_separator()
            status = self._gespeichert
            menu.add_command(label=MENUE_STATUS_SUCHEN, command=lambda: self.app.search_manager.suche_status(status))
        try:
            menu.tk_popup(self.zelle.winfo_rootx(), self.zelle.winfo_rooty() + self.zelle.winfo_height())
        finally:
            menu.grab_release()
        return "break"

    def waehle(self, wert):
        self._setze_text(wert)
        self.uebernehmen()

    # ---------- Speichern ----------
    def _return(self, _event=None):
        self.uebernehmen()
        tree = getattr(self.app, "tree_files", None)
        if tree is not None:
            tree.focus_set()                  # wie beim Datum: gleich mit den Pfeiltasten weiter
        return "break"

    def uebernehmen(self):
        """Eingabe speichern, falls sie sich vom gespeicherten Wert unterscheidet. :return: True, wenn geschrieben."""
        if self._pfad is None:
            return False
        werte = self.werte()
        wert = dokumentstatus.bereinige(self.eingabe(), werte)
        if wert == self._gespeichert:
            if self.eingabe() != wert:
                self._setze_text(wert)
            return False
        pfad = self._pfad
        if not os.path.exists(pfad):
            self.app.logger.warning(f"Status nicht gespeichert - Datei gibt es dort nicht mehr: {pfad}")
            self._setze_text(self._gespeichert)
            return False
        self.app.is_saving = True
        try:
            with aktivitaet.phase(_("Speichere Status {name}…").format(name=os.path.basename(pfad))):
                erfolg = PDFHandler.write_custom_metadata(pfad, {"KID_Status": wert})
        finally:
            self.app.root.after(1500, lambda: setattr(self.app, "is_saving", False))
        if not erfolg:
            self._setze_text(self._gespeichert)
            return False
        self._gespeichert = wert
        self._setze_text(wert)
        neu = dokumentstatus.mit_neuem_wert(werte, wert)
        if neu is not None:
            self.app.config.set(dokumentstatus.EINSTELLUNG_WERTE, neu)
        zeile_aktualisieren(self.app, pfad, wert)
        name = os.path.basename(pfad)
        aktivitaet.erledigt(_("Status „{wert}“ gespeichert: {name}").format(wert=wert, name=name) if wert
                            else _("Status entfernt: {name}").format(name=name))
        return True

    def von_aussen_gesetzt(self, pfade, wert):
        """Der Status wurde für mehrere Dokumente gesetzt (Rechtsklick „Status setzen ▸“): ist das gezeigte darunter,
        das Feld nachführen - ohne erneut zu schreiben."""
        if self._pfad is None:
            return
        schluessel = app_paths.pfad_schluessel(self._pfad)
        if any(app_paths.pfad_schluessel(p) == schluessel for p in pfade):
            self._gespeichert = wert
            self._setze_text(wert)
