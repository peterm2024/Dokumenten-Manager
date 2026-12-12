"""
Kurzbefehl-Fenster (Peters Idee 28.10.2026: „Ich bin mir oft nicht sicher, was für Möglichkeiten ich
im aktuell aktiven Bereich habe“): ein kleines, zuschaltbares Fenster im Vordergrund, das zum Bereich
unter Tastatur-Fokus oder Maus die gültigen Tasten und Mausaktionen zeigt, darunter grau die überall
gültigen. Ein/aus über Ansicht → „Kurzbefehle anzeigen (F1)“ oder F1, Zustand und Position werden gemerkt.

EINE Quelle für die Inhalte: BEREICHE/UEBERALL unten. Tasten-Einträge tragen ihre Bindung
(Widget-Attribut, Sequenz) - tests/test_kurzbefehle.py prüft, dass es sie im Code wirklich gibt.
"""

import tkinter as tk
import tkinter.font as tkfont

from ui_utils import UIUtils
from sprache import _

EINSTELLUNG_AN = "kurzbefehle_anzeigen"
EINSTELLUNG_POSITION = "kurzbefehle_position"


def _e(taste, wirkung, bindung=None):
    """Ein Katalog-Eintrag; bindung = (Widget-Attribut des Hauptfensters, Tk-Sequenz) für den Test."""
    return {"taste": taste, "wirkung": wirkung, "bindung": bindung}


UEBERALL = [
    _e(_("← / →"), _("Vorschau: Seite zurück / vor (nicht in Bäumen und Eingabefeldern)"), ("root", "<Left>")),
    _e(_("Bild↑ / Bild↓"), _("Vorschau: 3 Seiten zurück / vor (ebenso)"), ("root", "<Prior>")),
    _e(_("Pos1 / Ende"), _("Vorschau: erste / letzte Seite (nicht in Liste, Bäumen, Eingabefeldern)"), ("root", "<Home>")),
    _e(_("F1"), _("dieses Fenster ein / aus"), ("root", "<F1>")),
    _e(_("Menü: verweilen"), _("Erklärung zum Menüeintrag")),
    _e(_("Doppelklick roter KI-Punkt"), _("KI-Server wecken (Suchleiste rechts)")),
]

BEREICHE = {
    "dokumentenliste": (_("Dokumentenliste"), [
        _e(_("↑ / ↓"), _("anderes Dokument")),
        _e(_("← / → / Bild↑ / Bild↓"), _("Vorschau blättern")),   # Bindung in einer Schleife (layout_builder)
        _e(_("Pos1 / Ende"), _("erstes / letztes Dokument"), ("tree_files", "<Home>")),
        _e(_("Strg / Shift + Klick"), _("mehrere Dokumente markieren")),
        _e(_("Shift + ↑ / ↓"), _("Markierung zeilenweise erweitern"), ("tree_files", "<Shift-Down>")),
        _e(_("Shift + Bild↑ / Bild↓"), _("Markierung seitenweise erweitern"), ("tree_files", "<Shift-Next>")),
        _e(_("Shift + Pos1 / Ende"), _("bis zum ersten / letzten Dokument markieren"), ("tree_files", "<Shift-End>")),
        _e(_("Strg+A"), _("alle Dokumente markieren"), ("tree_files", "<Control-a>")),
        _e(_("0 – 9"), _("oranges (vermutetes) Datum überschreiben"), ("tree_files", "<Key>")),
        _e(_("F2"), _("Datei umbenennen"), ("tree_files", "<F2>")),
        _e(_("Entf"), _("in den Papierkorb"), ("tree_files", "<Delete>")),
        _e(_("Return / Doppelklick"), _("im PDF-Programm öffnen"), ("tree_files", "<Return>")),
        _e(_("Ziehen auf Ordner"), _("verschieben"), ("tree_files", "<ButtonRelease-1>")),
        _e(_("Alt + Ziehen auf Dokument"), _("dessen Tags übertragen")),
        _e(_("Rechtsklick"), _("Menü (auch KI-Werkzeuge)"), ("tree_files", "<Button-3>")),
        _e(_("Klick Spaltenkopf"), _("sortieren")),
        _e(_("Rechtsklick Spaltenkopf"), _("Spalten ein- / ausblenden")),
        _e(_("Doppelklick Spaltengrenze"), _("Spaltenbreite anpassen"), ("tree_files", "<Double-1>")),
    ]),
    "ordnerbaum": (_("Ordnerbaum"), [
        _e(_("Klick"), _("Ordner öffnen")),
        _e(_("Klick auf ▷ / ← →"), _("auf- / zuklappen, ohne zu öffnen"), ("tree_folders", "<Button-1>")),
        _e(_("Pos1 / Ende"), _("erster / letzter Ordner"), ("tree_folders", "<Home>")),
        _e(_("F2"), _("Ordner umbenennen"), ("tree_folders", "<F2>")),
        _e(_("Rechtsklick"), _("Menü: neu, zusammenführen, auf-/zuklappen …"), ("tree_folders", "<Button-3>")),
        _e(_("Dokument hierher ziehen"), _("Dokument verschieben")),
    ]),
    "tagsuche": (_("Tag-Suche"), [
        _e(_("Tippen"), _("Tag-Baum filtern"), ("entry_tag_search", "<KeyRelease>")),
        _e(_("Return"), _("in den Tag-Baum, dort Leertaste = zuweisen"), ("entry_tag_search", "<Return>")),
        _e(_("Esc"), _("Suche leeren"), ("entry_tag_search", "<Escape>")),
        _e(_("F2"), _("gefundenes Tag umbenennen"), ("entry_tag_search", "<F2>")),
        _e(_("Strg+I"), _("gefundenes Tag ignorieren"), ("entry_tag_search", "<Control-i>")),
    ]),
    "tagbaum": (_("Tag-Baum"), [
        _e(_("Doppelklick / Leertaste"), _("Tag zuweisen / entfernen"), ("tree_tags", "<space>")),
        _e(_("Tippen"), _("springt in die Tag-Suche"), ("tree_tags", "<KeyPress>")),
        _e(_("F2"), _("Tag umbenennen"), ("tree_tags", "<F2>")),
        _e(_("Entf"), _("Tag löschen"), ("tree_tags", "<Delete>")),
        _e(_("Strg+I"), _("Tag ignorieren (KI schlägt es nicht mehr vor)"), ("tree_tags", "<Control-i>")),
        _e(_("Strg+X / Strg+V"), _("Tag ausschneiden / woanders einfügen"), ("tree_tags", "<Control-x>")),
        _e(_("Alt+↑ / Alt+↓"), _("Tag nach oben / unten"), ("tree_tags", "<Alt-Up>")),
        _e(_("Pos1 / Ende"), _("erstes / letztes Tag"), ("tree_tags", "<Home>")),
        _e(_("Rechtsklick"), _("Menü (neu, Kategorie, Synonym …)"), ("tree_tags", "<Button-3>")),
    ]),
    "suchfeld": (_("Suchfeld"), [
        _e(_("Return"), _("suchen (Tippen allein sucht nicht)"), ("entry_search", "<Return>")),
        _e(_("Feld leeren"), _("Suche zurücksetzen"), ("entry_search", "<KeyRelease>")),
        _e(_("\"zwei Wörter\""), _("genau diese Wortfolge")),
        _e(_("↓ / ↑, dann Return"), _("Tag-Vorschlag übernehmen")),
        _e(_("↓ (ohne Tag-Vorschläge)"), _("Suchhilfe: Status, Platzhalter-Datum (→ Untermenü)"),
           ("entry_search", "<Down>")),
        _e(_("status:Offen  datum:platzhalter"), _("nur Dokumente mit diesem Status / mit Platzhalter-Datum")),
        _e(_("Haken „Inhalt (OCR)“"), _("auch im Dokumenttext suchen")),
    ]),
    "suchdatum": (_("Zeitraum (Von / Bis)"), [
        _e(_("TT.MM.JJJJ"), _("genauer Tag"), ("entry_date_from", "<KeyRelease>")),
        _e(_("JJJJ"), _("ganzes Jahr, z.B. Von 2020 Bis 2022")),
        _e(_("Return"), _("suchen"), ("entry_date_from", "<Return>")),
    ]),
    "titel": (_("Titel"), [
        _e(_("Tippen"), _("wird automatisch gespeichert (Auto-Save)"), ("entry_title", "<KeyRelease>")),
        _e(_("Tab"), _("weiter zu den Tags")),
    ]),
    "tags": (_("Tags-Feld"), [
        _e(_("Komma"), _("trennt die Tags")),
        _e(_("↓ / ↑"), _("Vorschlag wählen")),
        _e(_("Return / Tab"), _("Vorschlag übernehmen, sonst speichern"), ("entry_tags", "<Return>")),
        _e(_("Esc"), _("Vorschläge schließen")),
    ]),
    "datum": (_("Datumsfeld"), [
        _e(_("Return"), _("Datum speichern, zurück in die Liste"), ("date_entry", "<Return>")),
        _e(_("Esc"), _("vermutetes Datum zurückholen"), ("date_entry", "<Escape>")),
        _e(_("Alt + ↓ / Klick auf „Datum ▼“"), _("Kalender aufklappen, Klick auf einen Tag speichert"),
           ("date_entry", "<Alt-Down>")),
        _e(_("31.1.25 / 2025-01-31"), _("beide Schreibweisen gehen")),
        _e(_("orange hinterlegt"), _("nur vermutet, noch nicht gespeichert")),
    ]),
    "vorschau": (_("Vorschau"), [
        _e(_("Mausrad"), _("scrollen, am Seitenende blättern"), ("canvas_preview", "<MouseWheel>")),
        _e(_("← / → / Bild↑ / Bild↓"), _("1 / 3 Seiten zurück / vor (nach Klick in die Vorschau)"), ("root", "<Next>")),
        _e(_("Pos1 / Ende"), _("erste / letzte Seite (nach Klick in die Vorschau)"), ("root", "<End>")),
        _e(_("Strg + Mausrad"), _("zoomen"), ("canvas_preview", "<Control-MouseWheel>")),
        _e(_("Ziehen"), _("Seite verschieben"), ("canvas_preview", "<ButtonPress-1>")),
        _e(_("Doppelklick"), _("Zoom zurück (einpassen)"), ("canvas_preview", "<Double-Button-1>")),
        _e(_("Doppelklick rechter Greifer"), _("ganze Seite einpassen")),
    ]),
    "eigenschaften": (_("Eigenschaften"), [
        _e(_("Rechtsklick"), _("Kopieren / Alles kopieren")),
        _e(_("Verweilen"), _("abgeschnittenen Wert ganz zeigen")),
        _e(_("Haken „Details“"), _("weitere Zeilen ein / aus")),
    ]),
}

# Widget-Attribut des Hauptfensters (Punkt = verschachtelt) -> Bereich
WIDGETS = {
    "tree_files": "dokumentenliste",
    "tree_folders": "ordnerbaum",
    "entry_tag_search": "tagsuche",
    "tree_tags": "tagbaum",
    "entry_search": "suchfeld",
    "entry_date_from": "suchdatum",
    "entry_date_to": "suchdatum",
    "entry_title": "titel",
    "entry_tags": "tags",
    "date_entry": "datum",
    "canvas_preview": "vorschau",
    "eigenschaften_panel.tabelle": "eigenschaften",
}


def position_sichtbar(position, bildschirm_breite, bildschirm_hoehe, rand=100):
    """Liegt eine gemerkte Position '+x+y' noch auf dem Bildschirm? (Zweiter Monitor abgesteckt -> nein)"""
    try:
        _leer, x, y = position.split("+")
        x, y = int(x), int(y)
    except (AttributeError, ValueError):
        return False
    return 0 <= x <= bildschirm_breite - rand and 0 <= y <= bildschirm_hoehe - rand


def _attribut(app, pfad):
    obj = app
    for teil in pfad.split("."):
        obj = getattr(obj, teil, None)
        if obj is None:
            return None
    return obj


def bereich_fuer(app, widget):
    """
    Bereich eines Widgets: es selbst oder das nächste Eltern-Widget, das ein bekannter Bereich ist
    (Tk-Pfade wie '.!panedwindow.!frame2.!treeview'). Eingabefelder in der Eigenschaften-Tabelle
    (Titel, Datum) treffen vor der Tabelle. :return: Schlüssel aus BEREICHE oder None
    """
    bekannte = {}
    for attr, bereich in WIDGETS.items():
        w = _attribut(app, attr)
        if w is not None:
            bekannte[str(w)] = bereich
    pfad = str(widget) if widget is not None else ""
    while pfad:
        if pfad in bekannte:
            return bekannte[pfad]
        if pfad == ".":
            return None
        pfad = pfad.rsplit(".", 1)[0] or "."
    return None


class Kurzbefehle:
    """Steuert das Fenster: an/aus (Menü, F1), verfolgt den aktiven Bereich, merkt Zustand und Position."""

    def __init__(self, app):
        self.app = app
        self.fenster = None
        self.inhalt = None
        self.bereich = "dokumentenliste"
        self._positions_timer = None
        self.var = tk.BooleanVar(value=bool(app.config.get(EINSTELLUNG_AN, False)))
        root = app.root
        root.bind_all("<FocusIn>", self._ereignis, add="+")
        root.bind_all("<Enter>", self._ereignis, add="+")
        root.bind("<F1>", self.umschalten)
        if self.var.get():
            root.after(800, self._zeigen)

    # ---------------------------------------------------------------- an / aus
    def umschalten(self, event=None):
        """F1: Fenster ein/aus."""
        self.var.set(not self.var.get())
        self.anwenden()
        return "break"

    def anwenden(self):
        """Menü-Häkchen bzw. umschalten: Zustand übernehmen, merken, Fenster zeigen/schließen."""
        self.app.config.set(EINSTELLUNG_AN, bool(self.var.get()))
        if self.var.get():
            self._zeigen()
        else:
            self._verstecken()

    def _schliessen_x(self):
        self.var.set(False)
        self.anwenden()

    # ---------------------------------------------------------------- Bereich verfolgen
    def _ereignis(self, event):
        try:
            bereich = bereich_fuer(self.app, event.widget)
        except (tk.TclError, AttributeError):
            return
        if bereich and bereich != self.bereich:
            self.bereich = bereich
            if self.fenster is not None:
                self._fuellen()

    # ---------------------------------------------------------------- Fenster
    def _zeigen(self):
        if self.fenster is not None:
            try:
                self.fenster.lift()
                return
            except tk.TclError:
                self.fenster = None
        root = self.app.root
        vorher = root.focus_get()
        bereich = bereich_fuer(self.app, vorher)
        if bereich:
            self.bereich = bereich
        f = tk.Toplevel(root)
        f.title(_("Kurzbefehle"))
        f.transient(root)
        try:
            f.attributes("-toolwindow", True)
        except tk.TclError:
            pass
        f.resizable(False, False)
        f.protocol("WM_DELETE_WINDOW", self._schliessen_x)
        f.bind("<F1>", self.umschalten)
        position = self.app.config.get(EINSTELLUNG_POSITION, "")
        if not position_sichtbar(position, root.winfo_screenwidth(), root.winfo_screenheight()):
            root.update_idletasks()
            x = root.winfo_rootx() + root.winfo_width() - UIUtils.px(root, 420)
            y = root.winfo_rooty() + root.winfo_height() - UIUtils.px(root, 470)
            position = f"+{max(x, 0)}+{max(y, 0)}"
        f.geometry(position)
        f.bind("<Configure>", self._position_spaeter)
        self.fenster = f
        self.inhalt = tk.Frame(f, padx=UIUtils.px(f, 10), pady=UIUtils.px(f, 8))
        self.inhalt.pack(fill=tk.BOTH, expand=True)
        self._fuellen()
        # Das neue Fenster soll die Tastatur nicht wegnehmen: Fokus zurück, wo er war
        if vorher is not None:
            root.after(50, lambda: self._fokus_zurueck(vorher))

    @staticmethod
    def _fokus_zurueck(widget):
        try:
            widget.focus_force()
        except tk.TclError:
            pass

    def _verstecken(self):
        if self.fenster is None:
            return
        self._position_merken()
        try:
            self.fenster.destroy()
        except tk.TclError:
            pass
        self.fenster = None
        self.inhalt = None

    def _position_spaeter(self, event=None):
        # <Configure> feuert bei jedem Pixel - gemerkt wird erst, wenn Ruhe ist (CLAUDE.md: Debounce)
        if self._positions_timer is not None:
            self.app.root.after_cancel(self._positions_timer)
        self._positions_timer = self.app.root.after(500, self._position_merken)

    def _position_merken(self):
        self._positions_timer = None
        try:
            if self.fenster is not None and self.fenster.winfo_exists():
                self.app.config.set(EINSTELLUNG_POSITION, f"+{self.fenster.winfo_x()}+{self.fenster.winfo_y()}")
        except tk.TclError:
            pass

    def _fuellen(self):
        if self.inhalt is None:
            return
        for kind in self.inhalt.winfo_children():
            kind.destroy()
        titel, eintraege = BEREICHE.get(self.bereich, BEREICHE["dokumentenliste"])
        fett = tkfont.nametofont("TkDefaultFont").copy()
        fett.configure(weight="bold")
        self._fett = fett   # Referenz halten, sonst räumt Python die Schrift ab
        breite = UIUtils.px(self.inhalt, 250)
        tk.Label(self.inhalt, text=_("Hier: {bereich}").format(bereich=titel), font=fett, anchor="w").grid(
            row=0, column=0, columnspan=2, sticky="w", pady=(0, UIUtils.px(self.inhalt, 4)))
        zeile = 1
        for eintrag in eintraege:
            tk.Label(self.inhalt, text=eintrag["taste"], font=fett, anchor="nw", justify="left").grid(
                row=zeile, column=0, sticky="nw", padx=(0, UIUtils.px(self.inhalt, 12)))
            tk.Label(self.inhalt, text=eintrag["wirkung"], anchor="nw", justify="left", wraplength=breite).grid(
                row=zeile, column=1, sticky="nw")
            zeile += 1
        tk.Frame(self.inhalt, height=1, bg="#c8c8c8").grid(
            row=zeile, column=0, columnspan=2, sticky="ew", pady=UIUtils.px(self.inhalt, 6))
        zeile += 1
        tk.Label(self.inhalt, text=_("Überall"), fg="#777777", anchor="w").grid(row=zeile, column=0, sticky="w")
        zeile += 1
        for eintrag in UEBERALL:
            tk.Label(self.inhalt, text=eintrag["taste"], fg="#777777", anchor="nw", justify="left").grid(
                row=zeile, column=0, sticky="nw", padx=(0, UIUtils.px(self.inhalt, 12)))
            tk.Label(self.inhalt, text=eintrag["wirkung"], fg="#777777", anchor="nw", justify="left",
                     wraplength=breite).grid(row=zeile, column=1, sticky="nw")
            zeile += 1
