import tkinter as tk
import aktivitaet
import tkinter.font as tkfont
from tkinter import ttk
import versionspruefung
from ui_utils import UIUtils, Tooltip
import ui_theme
from sprache import _

# Pos1/Ende in Liste und Vorschau: so weit blättern, dass jedes Dokument an seinem Anfang/Ende landet
SEITEN_BIS_ENDE = 100000


def passe_hoehe_an(textfeld, vorbild):
    """Innenabstand eines tk.Text so erhöhen, dass es so hoch ist wie `vorbild` (z.B. ein ttk.Entry)."""
    fehlt = vorbild.winfo_reqheight() - textfeld.winfo_reqheight()
    if fehlt > 0:
        textfeld.configure(pady=int(textfeld.cget("pady")) + fehlt // 2)
from tag_autocomplete import TagAutocomplete
from suchfeld import SuchFeld, suchhilfe_eintraege
import dokumentstatus
from titel_datum import EINSTELLUNG_PLATZHALTER
from ki_status import KiLed
from help_window import open_help
from dokument_eigenschaften import EigenschaftenPanel
from status_feld import StatusFeld, MENUE_STATUS_SETZEN, MENUE_STATUS_SUCHEN
from ordner_tags_fenster import MENUE_ORDNER_TAGS
from folder_manager import MENUE_ORDNER_LOESCHEN
from file_operations import MENUE_VERSCHIEBEN_NACH

# Sichtbare Spalten der Dokumentenliste beim ersten Start und nach „Fensteraufteilung zurücksetzen“
# (eine Quelle für beide; „tags“ gehört seit 25.10.2026 dazu - Peter, Release-Check T0.10)
STANDARD_SPALTEN = ("datum", "titel", "tags", "status", "ordner")
# Spalten, die nach einem Update EINMAL eingeblendet werden (Spalte, davor einsetzen) - danach entscheidet das
# Spaltenmenü; gemerkt in settings.json „spalten_eingeblendet“. Status: Etappe 17 Schritt 2 (05.12.2026)
NEU_EINBLENDEN = (("status", "ordner"),)
EINSTELLUNG_EINGEBLENDET = "spalten_eingeblendet"
# Alle Spalten der Dokumentenliste. Neue Spalten nur ANHÄNGEN (der Code greift per Index auf values zu) und auch in
# settings_editor.COLUMN_LABELS eintragen - sonst scheitert dort jedes Häkchen an der neuen Spalte (Release-Check
# v0.9.39, T0.9: KeyError 'status'; Test prüft das)
ALLE_SPALTEN = ("datum", "titel", "tags", "name", "path", "ordner", "scan_zeit", "qualitaet", "erfasst", "status")

# Spaltenbreiten der Dokumentenliste in 100-%-Pixeln - auf dem Bildschirm immer über UIUtils.px()
# hochgerechnet, gespeichert (settings.json "column_widths") wieder durch die Skalierung geteilt.
# Vorher galten sie als echte Pixel: bei 125 % Skalierung + 125 % Textgröße war das Datum
# abgeschnitten („27.04.202“, Release-Check T0.16, 25.10.2026, FALLSTRICKE #77).
STANDARD_BREITEN = {"datum": 85, "titel": 250, "tags": 180, "name": 180, "path": 150, "ordner": 140,
                    "scan_zeit": 85, "qualitaet": 90, "erfasst": 110, "status": 90}
MINDEST_BREITEN = {"datum": 85, "titel": 150, "tags": 180, "name": 100, "path": 80, "ordner": 80,
                   "scan_zeit": 85, "qualitaet": 60, "erfasst": 110, "status": 60}
GESPEICHERTE_SPALTEN = ("datum", "titel", "tags", "name", "path", "ordner")


def neue_spalten_einblenden(sichtbar, schon_eingeblendet):
    """Sichtbare Spalten nach einem Update: jede Spalte aus NEU_EINBLENDEN, die noch nie eingeblendet wurde, vor
    ihren Nachbarn setzen (fehlt der, ans Ende). :return: (sichtbare Spalten, eingeblendete Spalten) - beide neu."""
    sichtbar, gemerkt = list(sichtbar), list(schon_eingeblendet or [])
    for spalte, vor in NEU_EINBLENDEN:
        if spalte in gemerkt:
            continue
        gemerkt.append(spalte)
        if spalte not in sichtbar:
            sichtbar.insert(sichtbar.index(vor) if vor in sichtbar else len(sichtbar), spalte)
    return sichtbar, gemerkt


def breiten_fuer_bildschirm(breiten, skalierung):
    """100-%-Breiten (Standard oder gespeichert) -> Bildschirm-Pixel."""
    return {spalte: int(round(wert * skalierung)) for spalte, wert in breiten.items()}


def breiten_zum_speichern(breiten, skalierung):
    """Bildschirm-Pixel -> 100-%-Breiten für settings.json (Gegenstück zu breiten_fuer_bildschirm)."""
    return {spalte: int(round(wert / skalierung)) for spalte, wert in breiten.items()}


class LayoutBuilder:
    def __init__(self, root, app):
        """
        Kapselt den gesamten visuellen Aufbau der Tkinter-GUI.
        :param root: Das Haupt-Tkinter-Fenster.
        :param app: Die Instanz der Hauptanwendung (DokumentenVerwaltung).
        """
        self.root = root
        self.app = app

    def build(self):
        """Führt den kompletten Layout-Aufbau durch."""
        self._setup_menu()
        self._setup_ui()

    def _setup_column_menu(self, headings):
        """
        Baut das Rechtsklick-Menü der Dokumentenlisten-Kopfzeile zum Ein-/Ausblenden
        von Spalten. Die Auswahl wird als 'visible_columns' in der settings.json
        persistiert; die Datenspalten (values) bleiben immer vollständig, nur die
        Anzeige (displaycolumns) wird gefiltert.
        :param headings: Dict Spalten-ID -> Anzeigename für die Menü-Beschriftung.
        """
        self.app.column_vars = {}
        menu = tk.Menu(self.app.root, tearoff=0)
        visible = list(self.app.tree_files["displaycolumns"])

        def apply_columns():
            chosen = [c for c in self.app.tree_files["columns"] if self.app.column_vars[c].get()]
            if not chosen:  # Mindestens eine Spalte muss sichtbar bleiben
                chosen = ["titel"]
                self.app.column_vars["titel"].set(True)
            vorher = list(self.app.tree_files["displaycolumns"])
            self.app.tree_files["displaycolumns"] = chosen
            self.app.config.set("visible_columns", chosen)
            # Textqualität wird nur bei sichtbarer Spalte gelesen (folder_manager) -
            # beim Einblenden die Liste einmal neu füllen, sonst bleibt sie leer
            if "qualitaet" in chosen and "qualitaet" not in vorher and hasattr(self.app, "folder_manager"):
                self.app.folder_manager.on_folder_select(None)

        for col in self.app.tree_files["columns"]:
            var = tk.BooleanVar(value=(col in visible))
            self.app.column_vars[col] = var
            menu.add_checkbutton(label=headings[col], variable=var, command=apply_columns)

        def show_column_menu(event):
            if self.app.tree_files.identify_region(event.x, event.y) == "heading":
                menu.tk_popup(event.x_root, event.y_root)

        # add="+": das bestehende Button-3-Binding (Datei-Kontextmenü) bleibt aktiv;
        # es reagiert nur auf Zeilen, dieses hier nur auf die Kopfzeile.
        self.app.tree_files.bind("<Button-3>", show_column_menu, add="+")

    def _setup_menu(self):
        """Konfiguriert die obere Menüleiste (Datei, Ansicht, Einstellungen)."""
        self.app.menu_bar = tk.Menu(self.root)
        
        # Datei-Menü
        self.app.file_menu = tk.Menu(self.app.menu_bar, tearoff=0)
        # Bezeichnungen seit 07.09.2026 in Klartext (Nutzerwunsch: "ich tue mir mit den
        # Bedeutungen schwer") - der Hauptordner heißt in der Oberfläche "Sammlung".
        self.app.file_menu.add_command(label=_("Sammlung öffnen (Hauptordner wählen)..."), command=self.app.folder_manager.choose_master_folder)
        self.app.file_menu.add_command(label=_("Standard-Ordnerstruktur in der Sammlung anlegen..."), command=self.app.folder_manager.create_default_folders)
        self.app.file_menu.add_separator()
        self.app.file_menu.add_command(label=_("Einstellungen..."), command=self.app.oeffne_einstellungen)
        self.app.file_menu.add_separator()
        self.app.file_menu.add_command(label=_("Protokoll-Datei (Log) öffnen"), command=self.app.open_log_file)
        self.app.file_menu.add_separator()
        self.app.file_menu.add_command(label=_("Beenden"), command=self.app.on_closing)
        self.app.menu_bar.add_cascade(label=_("Datei"), menu=self.app.file_menu)

        # Ansicht-Menü
        self.app.view_menu = tk.Menu(self.app.menu_bar, tearoff=0)
        self.app.view_menu.add_command(label=_("Vorschau einpassen (Auto-Zoom, auch Doppelklick auf die Seite)"), command=self.app.preview_manager.reset_zoom)
        self.app.view_menu.add_separator()
        self.app.view_menu.add_checkbutton(label=_("Papierkorb im Ordnerbaum anzeigen"), variable=self.app.show_trash_var, command=self.app.folder_manager.toggle_show_trash)
        self.app.view_menu.add_checkbutton(label=_("Mails ausblenden"), variable=self.app.mails_ausblenden_var,
                                           command=self.app.folder_manager.toggle_mails)
        self.app.view_menu.add_checkbutton(label=_("Kurzbefehle anzeigen (F1)"), variable=self.app.kurzbefehle.var,
                                           command=self.app.kurzbefehle.anwenden)
        self.app.view_menu.add_separator()
        self.app.view_menu.add_command(label=_("Fensteraufteilung zurücksetzen (Standard-Layout)"), command=self.app.reset_layout)
        self.app.menu_bar.add_cascade(label=_("Ansicht"), menu=self.app.view_menu)

        # Das frühere "Einstellungen"-Menü wurde entfernt: Hauptordner und Standard-
        # Ordnerstruktur liegen im Datei-Menü, alle übrigen Einstellungen im Settings-
        # Editor-Tool, das seit 07.09.2026 ebenfalls über Datei -> Einstellungen... öffnet.

        # Hilfe-Menü (das Tools-Menü fügt sich zur Laufzeit DAVOR ein, siehe ToolManager)
        self.app.help_menu = tk.Menu(self.app.menu_bar, tearoff=0)
        self.app.help_menu.add_command(label=_("Schnellstart"), command=lambda: open_help(self.app, 0))
        self.app.help_menu.add_command(label=_("Funktionsumfang"), command=lambda: open_help(self.app, 1))
        self.app.help_menu.add_command(label=_("Tags: Sinn und Grenzen"), command=lambda: open_help(self.app, 2))
        self.app.help_menu.add_command(label=_("Menü-Übersicht (jeder Eintrag erklärt)"), command=lambda: open_help(self.app, 3))
        self.app.help_menu.add_separator()
        # Fernzugriff auf den KI-Server: Erklärung samt klickbarem Tailscale-Link steht
        # im Funktionsumfang (help_window, Abschnitt "KI-Server aus der Ferne").
        self.app.help_menu.add_command(label=_("KI auf dem eigenen PC (Ollama lokal)"),
                                       command=lambda: open_help(self.app, 1, abschnitt="KI auf dem eigenen PC"))
        self.app.help_menu.add_command(label=_("KI-Server aus der Ferne (Tailscale)"),
                                       command=lambda: open_help(self.app, 1, abschnitt="KI-Server aus der Ferne"))
        self.app.help_menu.add_separator()
        self.app.help_menu.add_command(label=_("Auf neue Version prüfen..."),
                                       command=lambda: versionspruefung.pruefe(self.app))
        self.app.help_menu.add_command(label=_("Über..."), command=lambda: open_help(self.app, 4))
        self.app.menu_bar.add_cascade(label=_("Hilfe"), menu=self.app.help_menu)

        # Aktivitätsanzeige: ausgegrauter Eintrag ganz rechts, zeigt die laufende Phase
        # in Klartext („Lese Ordner … 12/80", „Wartet auf deine Antwort: …"), siehe aktivitaet.py.
        # Der ToolManager fügt „Tools" VOR „Hilfe" ein und lässt diesen Eintrag am Ende.
        self.app.menu_bar.add_command(label=aktivitaet.RUHE_TEXT, state="disabled")
        self.app.aktivitaet = aktivitaet.Anzeige(
            self.root, self.app.menu_bar, self.app.menu_bar.index("end"),
            erfolg_feld=lambda text, dauer_ms: UIUtils.erfolgsfeld(self.root, text, dauer_ms))
        aktivitaet.registriere(self.app.aktivitaet)

        self.root.config(menu=self.app.menu_bar)

    def _setup_ui(self):
        """Baut das gesamte Tkinter-Layout mit PanedWindows, Treeviews, Canvas und der Filterleiste auf."""
        self.app.main_pane = ttk.PanedWindow(self.root, orient=tk.HORIZONTAL)
        # Doppelklick auf den rechten Greifer passt die Seite ein (preview_manager)
        self.app.main_pane.bind("<Double-Button-1>", lambda e: self.app.preview_manager.on_sash_doppelklick(e))
        self.app.main_pane.pack(fill=tk.BOTH, expand=True, padx=10, pady=10)

        self.app.col1_pane = ttk.PanedWindow(self.app.main_pane, orient=tk.VERTICAL)
        self.app.main_pane.add(self.app.col1_pane, weight=0)

        self.app.col2_pane = ttk.PanedWindow(self.app.main_pane, orient=tk.VERTICAL)
        self.app.main_pane.add(self.app.col2_pane, weight=0) 

        # Die Knopf-Stile „Danger“ (Reset-„✖“) und „Accent“ (Speichern) stehen seit 17.11.2026 in ui_theme.

        # Bewusst OHNE LabelFrame-Überschrift (31.08.2026): Dateiname/Seite/Zoom stehen in
        # der Fenster-Titelleiste (preview_manager.setze_vorschau_info) - bei 125-%-Schrift
        # kostete die Kopfzeile spürbar Vorschau-Höhe.
        self.app.col3_frame = ttk.Frame(self.app.main_pane)
        self.app.main_pane.add(self.app.col3_frame, weight=1)

        # Ordnerbaum
        # Die fünf Bereichs-Rahmen tragen seit 13.09.2026 keine Titel mehr (Nutzerwunsch:
        # Platz sparen - Ordnerbaum, Tag-Baum, Suchleiste, Liste und Eigenschaften erklären
        # sich durch ihren Inhalt). Seit 17.11.2026 auch ohne Rahmen (helles Design, Peter: „Ohne Rahmen finde ich
        # auch am schönsten“) - die Gliederung tragen die feinen Kanten der Listen und Felder (ui_theme).
        frame_folders = ttk.Frame(self.app.col1_pane)
        self.app.col1_pane.add(frame_folders, weight=1)

        # Senkrechte Bildlaufleiste wie beim Tag-Baum und der Dokumentenliste (Nutzerfund
        # 01.09.2026: der Ordnerbaum war der einzige ohne - aufgeklappte Buchstabengruppen
        # ragten unten aus dem Feld und man kam nur per Mausrad weiter).
        scroll_folders_y = ttk.Scrollbar(frame_folders, orient="vertical")
        self.app.tree_folders = ttk.Treeview(frame_folders, selectmode="extended", columns=("path", "count"),
                                             displaycolumns=("count",), yscrollcommand=scroll_folders_y.set)
        scroll_folders_y.config(command=self.app.tree_folders.yview)
        self.app.tree_folders.heading("#0", text=_("Ordner"), anchor="w")
        self.app.tree_folders.heading("count", text="📄")
        self.app.tree_folders.column("#0", width=UIUtils.px(self.app.root, 150), stretch=True)
        self.app.tree_folders.column("count", width=UIUtils.px(self.app.root, 35), stretch=False, anchor="center")
        scroll_folders_y.pack(side=tk.RIGHT, fill=tk.Y, padx=(0, ui_theme.BEREICH_PX), pady=ui_theme.BEREICH_PX)
        self.app.tree_folders.pack(side=tk.LEFT, fill=tk.BOTH, expand=True, padx=(ui_theme.BEREICH_PX, 0), pady=ui_theme.BEREICH_PX)
        
        self.app.tree_folders.tag_configure("drop_target", background="#0078D7", foreground="white")
        self.app.tree_folders.tag_configure("trash_folder", foreground="#a0a0a0", font=("", 10, "italic"))
        
        self.app.tree_folders.bind("<<TreeviewSelect>>", self.app.folder_manager.on_folder_select)

        # --- NEU: Fängt den Klick auf das Aufklapp-Dreieck ab ---
        self.app.tree_folders.bind("<Button-1>", self.app.folder_manager.on_tree_click)

        # --- NEU: Kontextmenü für den Ordnerbaum ---
        # Die Befehle wirken auf den rechtsgeklickten Ordner (kontext_pfad), nicht auf die Auswahl - der Rechtsklick
        # wählt nicht aus (04.12.2026). Grau hinterlegt, solange das Menü offen ist.
        fm = self.app.folder_manager
        self.app.tree_folders.tag_configure("kontext_ziel", background=ui_theme.FARBEN["knopf_hover"])
        self.app.folder_context_menu = tk.Menu(self.root, tearoff=0)
        self.app.folder_context_menu.add_command(label=_("Neuer Unterordner..."), command=lambda: fm.create_new_folder(fm.kontext_pfad))
        self.app.folder_context_menu.add_command(label=_("Umbenennen (F2)"), command=lambda: fm.rename_folder(fm.kontext_pfad))
        self.app.folder_context_menu.add_command(label=_("Zusammenführen mit…"), command=lambda: fm.merge_folder(fm.kontext_pfad))
        self.app.folder_context_menu.add_command(label=MENUE_ORDNER_LOESCHEN, command=lambda: fm.loesche_leeren_ordner(fm.kontext_pfad))
        self.app.folder_context_menu.add_command(label=MENUE_ORDNER_TAGS, command=lambda: fm.ordner_tags_bearbeiten(fm.kontext_pfad))
        self.app.folder_context_menu.add_separator()
        self.app.folder_context_menu.add_command(label=_("Im Explorer / Finder öffnen"), command=lambda: fm.open_folder_in_explorer(fm.kontext_pfad))
        self.app.folder_context_menu.add_separator()
        self.app.folder_context_menu.add_command(label=_("Alle Unterordner aufklappen"), command=self.app.folder_manager.expand_all_folders)
        self.app.folder_context_menu.add_command(label=_("Alle Unterordner zuklappen"), command=self.app.folder_manager.collapse_all_folders)
        self.app.folder_context_menu.add_command(label=_("Aktualisieren"), command=self.app.folder_manager.refresh_folder_tree)

        # Rechtsklick öffnet das Menü, F2 triggert die Umbenennen-Funktion direkt
        self.app.tree_folders.bind("<Button-3>", self.app.folder_manager.show_folder_context_menu)
        self.app.tree_folders.bind("<F2>", lambda e: self.app.folder_manager.rename_folder())

        # Tag-Editor
        frame_tags = ttk.Frame(self.app.col1_pane)
        self.app.col1_pane.add(frame_tags, weight=1)
        
        mode_frame = tk.Frame(frame_tags)
        mode_frame.pack(fill=tk.X, padx=ui_theme.BEREICH_PX, pady=(ui_theme.BEREICH_PX, 0))
        
        self.app.tag_mode_var = tk.StringVar(value="assign")
        rb_assign = ttk.Radiobutton(mode_frame, text=_("🏷️ Zuweisen"), variable=self.app.tag_mode_var, value="assign", command=self.app.tag_manager.on_tag_mode_change)
        rb_filter = ttk.Radiobutton(mode_frame, text=_("🔍 Filtern"), variable=self.app.tag_mode_var, value="filter", command=self.app.tag_manager.on_tag_mode_change)
        rb_assign.pack(side=tk.LEFT, expand=True)
        rb_filter.pack(side=tk.LEFT, expand=True)
        
        # Echtes Suchfeld über dem Tag-Baum statt eines gebastelten Headers: ein ttk.Entry
        # bekommt den blauen Fokus-Rahmen automatisch vom Theme (genau wie entry_search bei
        # der Volltextsuche) - kein eigenes Fokus-Styling nötig. Tippen synchronisiert live
        # mit dem Baum darunter (siehe TagManager.on_tag_search_changed).
        self.app.entry_tag_search = ttk.Entry(frame_tags)
        self.app.entry_tag_search.insert(0, self.app.tag_manager.TAG_SEARCH_PLACEHOLDER)
        self.app.entry_tag_search.pack(side=tk.TOP, fill=tk.X, padx=ui_theme.BEREICH_PX, pady=(ui_theme.BEREICH_PX, 0))
        self.app.entry_tag_search.bind("<FocusIn>", lambda e: UIUtils.clear_placeholder(self.app.entry_tag_search, self.app.tag_manager.TAG_SEARCH_PLACEHOLDER))
        self.app.entry_tag_search.bind("<FocusOut>", lambda e: UIUtils.add_placeholder(self.app.entry_tag_search, self.app.tag_manager.TAG_SEARCH_PLACEHOLDER))
        self.app.entry_tag_search.bind("<KeyRelease>", self.app.tag_manager.on_tag_search_changed)
        self.app.entry_tag_search.bind("<Escape>", self.app.tag_manager.reset_tag_search)
        # Enter übergibt den Tastatur-Fokus an den Baum (Leertaste kann den gefundenen Tag
        # dann direkt zu-/abschalten); umgekehrt springt der Fokus beim Loslegen im Baum
        # zurück ins Suchfeld (siehe on_tag_tree_typed, unten am tree_tags-Binding-Block).
        self.app.entry_tag_search.bind("<Return>", self.app.tag_manager.on_tag_search_return)
        # F2/Strg+I direkt aus dem Suchfeld auf den gefundenen Tag (siehe on_tag_search_shortcut)
        self.app.entry_tag_search.bind("<F2>", lambda e: self.app.tag_manager.on_tag_search_shortcut(e, self.app.tag_editor.rename_tag))
        self.app.entry_tag_search.bind("<Control-i>", lambda e: self.app.tag_manager.on_tag_search_shortcut(e, self.app.tag_editor.ignoriere_tag))

        scroll_tags_y = ttk.Scrollbar(frame_tags, orient="vertical")
        # Eigener, dauerhafter Style-Name (statt zwischen "Treeview"/"FilterTree.Treeview" zu wechseln):
        # erbt über die ttk-Style-Kaskade weiterhin den Tk-8.6.9-Fix auf "Treeview" (siehe gui.py).
        # show="tree" (ohne "headings"): den Header brauchen wir aktuell nicht, das Suchfeld
        # oben übernimmt seine Rolle.
        self.app.tree_tags = ttk.Treeview(frame_tags, selectmode="extended", show="tree", style="Tags.Treeview", yscrollcommand=scroll_tags_y.set)
        scroll_tags_y.config(command=self.app.tree_tags.yview)

        scroll_tags_y.pack(side=tk.RIGHT, fill=tk.Y, padx=(0, ui_theme.BEREICH_PX), pady=ui_theme.BEREICH_PX)
        self.app.tree_tags.pack(side=tk.LEFT, fill=tk.BOTH, expand=True, padx=(ui_theme.BEREICH_PX, 0), pady=ui_theme.BEREICH_PX)
        
        self.app.tree_tags.tag_configure("active_tag", font=("", 10, "bold"), foreground="#0055a4")
        self.app.tree_tags.tag_configure("temp_tag", font=("", 10, "italic"), foreground="#0055a4")
        self.app.tree_tags.tag_configure("separator_tag", foreground="#cccccc")
        
        self.app.tag_editor.load_tags()
        
        self.app.tree_tags.bind("<<TreeviewSelect>>", self.app.tag_manager.on_tag_select)
        self.app.tree_tags.bind("<Double-1>", self.app.tag_manager.on_tag_double_click)
        self.app.tree_tags.bind("<space>", self.app.tag_manager.on_space_toggle)
        # Lostippen im Baum schickt den Fokus zurück ins Suchfeld (siehe entry_tag_search
        # oben) und übernimmt das erste Zeichen. add="+", damit Leertaste/Navigation/
        # Kürzel unangetastet bleiben (FALLSTRICKE #19).
        self.app.tree_tags.bind("<KeyPress>", self.app.tag_manager.on_tag_tree_typed, add="+")
        self.app.tree_tags.bind("<Button-3>", self.app.tag_editor.show_menu)
        self.app.tree_tags.bind("<F2>", self.app.tag_editor.rename_tag)
        self.app.tree_tags.bind("<Delete>", self.app.tag_editor.delete_tag)
        self.app.tree_tags.bind("<Control-i>", self.app.tag_editor.ignoriere_tag)
        self.app.tree_tags.bind("<Control-x>", self.app.tag_editor.cut_tag)
        self.app.tree_tags.bind("<Control-v>", self.app.tag_editor.paste_tag)
        self.app.tree_tags.bind("<Alt-Up>", self.app.tag_editor.move_tag_up)
        self.app.tree_tags.bind("<Alt-Down>", self.app.tag_editor.move_tag_down)

        # Such- & Filterleiste
        frame_search = ttk.Frame(self.app.col2_pane)
        self.app.col2_pane.add(frame_search, weight=0)

        search_inner = tk.Frame(frame_search)
        search_inner.pack(fill=tk.X, padx=ui_theme.BEREICH_PX, pady=ui_theme.BEREICH_PX)

        # LED „KI verbunden / KI nicht erreichbar" ganz rechts (ki_status.py, 13.09.2026);
        # ZUERST gepackt, damit bei schmalem Fenster das Suchfeld schrumpft und nicht die LED.
        # Gefüttert wird sie von gui.py, sobald der KiStatus-Thread läuft.
        self.app.ki_led = KiLed(search_inner)
        self.app.ki_led.pack(side=tk.RIGHT, padx=(10, 8))  # rechts etwas Luft zum Rand (Peter 13.09.2026)

        # Seit 13.09.2026 ein einzeiliges Text-Feld (suchfeld.SuchFeld) statt ttk.Entry:
        # bekannte Tags im Suchtext erscheinen blau-fett wie im Tag-Baum, und dieselbe
        # Autovervollständigung wie im Tags-Feld schlägt beim Tippen Tags vor.
        # Statt des Labels „Text:“ steht seit 15.11.2026 grau „Suche…“ im leeren Feld (Peter: Suchleiste kürzer).
        self.app.entry_search = SuchFeld(search_inner, self.app.tag_manager.get_known_tags, platzhalter=_("Suche…"),
                                         width=15)
        self.app.entry_search.pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(0, 2))
        # Reset direkt neben dem Suchfeld, klein und nur als „✖“ (Peter 15.11.2026). Gleich nach dem Suchfeld
        # gepackt: Wird die Leiste zu schmal, nimmt pack den zuletzt gepackten Elementen den Platz weg - vorher
        # verschwand hier der Reset-Knopf hinter den Datumsfeldern (Fund aus dem Release-Check v0.9.30).
        btn_reset_search = ttk.Button(search_inner, text="✖", width=2, command=self.app.search_manager.reset_search,
                                      style="Danger.TButton")
        btn_reset_search.pack(side=tk.LEFT, padx=(0, 10))
        Tooltip(btn_reset_search, _("Reset"))
        # Gesucht wird erst mit Return (Peter 01.11.2026) - Tippen sucht nicht, nur ein geleertes Feld
        # setzt die angezeigte Suche sofort zurück (search_manager.feld_geleert)
        self.app.entry_search.bind("<KeyRelease>", self.app.search_manager.feld_geleert, add="+")

        def nach_tag_uebernahme():
            self.app.entry_search.markiere_tags()
            self.app.search_manager.trigger_search()

        self.app.such_autocomplete = TagAutocomplete(self.app, text=self.app.entry_search, trenner=None,
                                                     nach_uebernahme=nach_tag_uebernahme)

        # ↓ ohne offene Tag-Vorschläge öffnet die Suchhilfe (Status, Platzhalter-Datum - Peter 08.12.2026). NACH der
        # Autovervollständigung gebunden: Sind deren Vorschläge offen, blättert ↓ dort und stoppt per "break".
        def suchhilfe(event):
            return self.app.entry_search.oeffne_suchhilfe(
                suchhilfe_eintraege(dokumentstatus.werte(self.app.config.get(dokumentstatus.EINSTELLUNG_WERTE, None)),
                                    bool(self.app.config.get(EINSTELLUNG_PLATZHALTER, ""))),
                nachher=self.app.search_manager.faerbe_suchfeld)

        self.app.entry_search.bind("<Down>", suchhilfe, add="+")

        # Return im einzeiligen Feld: kein Zeilenumbruch, sondern sofort suchen. NACH der
        # Autovervollständigung binden - deren Return-Handler übernimmt zuerst einen
        # offenen Vorschlag und stoppt dann per "break".
        def suche_sofort(event):
            self.app.search_manager.apply_filters()
            return "break"

        self.app.entry_search.bind("<Return>", suche_sofort, add="+")
        self.app.entry_search.bind("<KP_Enter>", suche_sofort, add="+")

        # --- NEU: OCR Checkbox wird nur 1x beim Start gezeichnet ---
        self.app.use_ocr_var = tk.BooleanVar(value=False)
        chk_ocr = ttk.Checkbutton(
            search_inner, 
            text=_("Inhalt (OCR)"), 
            variable=self.app.use_ocr_var,
            command=self.app.search_manager.trigger_search
        )
        chk_ocr.pack(side=tk.LEFT, padx=(0, 10))
        # -----------------------------------------------------------

        tk.Label(search_inner, text=_("Von:")).pack(side=tk.LEFT, padx=(0,5))
        self.app.entry_date_from = ttk.Entry(search_inner, width=11)
        self.app.entry_date_from.pack(side=tk.LEFT, padx=(0,10))
        self.app.entry_date_from.insert(0, UIUtils.DATUM_PLATZHALTER)
        self.app.entry_date_from.bind("<FocusIn>", lambda e: UIUtils.clear_placeholder(self.app.entry_date_from, UIUtils.DATUM_PLATZHALTER))
        self.app.entry_date_from.bind("<FocusOut>", lambda e: UIUtils.add_placeholder(self.app.entry_date_from, UIUtils.DATUM_PLATZHALTER))
        self.app.entry_date_from.bind("<KeyRelease>", self.app.search_manager.feld_geleert)
        self.app.entry_date_from.bind("<Return>", lambda e: self.app.search_manager.apply_filters())
        self.app.entry_date_from.bind("<KP_Enter>", lambda e: self.app.search_manager.apply_filters())

        tk.Label(search_inner, text=_("Bis:")).pack(side=tk.LEFT, padx=(0,5))
        self.app.entry_date_to = ttk.Entry(search_inner, width=11)
        self.app.entry_date_to.pack(side=tk.LEFT, padx=(0,10))
        # Suchfeld so hoch wie die Datumsfelder: es ist ein tk.Text (20 px), die ttk-Felder sind 28 px hoch - es
        # saß niedriger mittig in der Zeile, die Abstände darüber/darunter wirkten größer als anderswo (Peter
        # 17.11.2026: Trennräume vereinheitlichen). Berechnet, damit es auch bei 125 % Textgröße passt.
        passe_hoehe_an(self.app.entry_search, self.app.entry_date_to)
        self.app.entry_date_to.insert(0, UIUtils.DATUM_PLATZHALTER)
        self.app.entry_date_to.bind("<FocusIn>", lambda e: UIUtils.clear_placeholder(self.app.entry_date_to, UIUtils.DATUM_PLATZHALTER))
        self.app.entry_date_to.bind("<FocusOut>", lambda e: UIUtils.add_placeholder(self.app.entry_date_to, UIUtils.DATUM_PLATZHALTER))
        self.app.entry_date_to.bind("<KeyRelease>", self.app.search_manager.feld_geleert)
        self.app.entry_date_to.bind("<Return>", lambda e: self.app.search_manager.apply_filters())
        self.app.entry_date_to.bind("<KP_Enter>", lambda e: self.app.search_manager.apply_filters())

        # Hinweis auf die gröberen Eingaben (Nutzerwunsch 01.09.2026): "2020"/"2022" grenzt
        # auf ganze Jahre ein, "07.2020" auf einen Monat - im Bis-Feld jeweils bis zum Ende.
        # Seit 13.09.2026 als Tooltip statt Dauertext (Platz in der Suchleiste).
        datums_hinweis = _('Tag.Monat.Jahr, oder gröber: "2020" = ganzes Jahr, "07.2020" = ganzer Monat '
                           '- im Bis-Feld jeweils bis zum Ende.')
        Tooltip(self.app.entry_date_from, datums_hinweis)
        Tooltip(self.app.entry_date_to, datums_hinweis)

        # Feste Breite: die Suchleiste soll nicht springen, wenn die Zahl erscheint oder wächst
        self.app.lbl_treffer = tk.Label(search_inner, text="", width=13, anchor="w")
        self.app.lbl_treffer.pack(side=tk.LEFT, padx=(10, 0))
        such_hinweis = _('Tippfehler werden verziehen. Mehrere Wörter müssen alle vorkommen.\n'
                         '"Wort" in Anführungszeichen findet nur genau dieses Wort, "zwei Wörter" genau diese Folge.\n'
                         '* und ? sind Platzhalter. Gesucht wird mit der Eingabetaste.\n'
                         'status:offen zeigt alle Dokumente mit diesem Status (Wortanfang genügt, status:* = alle mit '
                         'einem Status), auch zusammen mit Suchwörtern.')
        Tooltip(self.app.entry_search, such_hinweis)
        Tooltip(self.app.entry_search.platzhalter, such_hinweis)   # liegt über dem leeren Feld


        # Dokumenten Grid
        frame_files = ttk.Frame(self.app.col2_pane)
        self.app.col2_pane.add(frame_files, weight=2)
        frame_files.grid_rowconfigure(0, weight=1)
        frame_files.grid_columnconfigure(0, weight=1)
        
        # WICHTIG: neue Spalten immer ANHÄNGEN, nie dazwischen einfügen — der restliche
        # Code greift per festem Index auf values zu (z.B. values[4] = rel_path), Anhängen
        # hält die bestehenden Indizes stabil. Sichtbarkeit wird separat über
        # displaycolumns gesteuert.
        columns = ALLE_SPALTEN
        self.app.tree_files = ttk.Treeview(frame_files, columns=columns, show="headings", selectmode="extended")

        # Sichtbare Spalten aus der Config (Standard: STANDARD_SPALTEN); neue Spalten einmal dazu
        visible = self.app.config.get("visible_columns", list(STANDARD_SPALTEN))
        visible = [c for c in visible if c in columns] or list(STANDARD_SPALTEN)
        gemerkt = self.app.config.get(EINSTELLUNG_EINGEBLENDET, [])
        visible_neu, gemerkt_neu = neue_spalten_einblenden(visible, gemerkt)
        if gemerkt_neu != list(gemerkt or []):
            self.app.config.set(EINSTELLUNG_EINGEBLENDET, gemerkt_neu)
            if visible_neu != visible:
                self.app.config.set("visible_columns", visible_neu)
            visible = visible_neu
        self.app.tree_files["displaycolumns"] = visible

        scroll_y = ttk.Scrollbar(frame_files, orient="vertical", command=self.app.tree_files.yview)
        scroll_x = ttk.Scrollbar(frame_files, orient="horizontal", command=self.app.tree_files.xview)
        self.app.tree_files.configure(yscrollcommand=scroll_y.set, xscrollcommand=scroll_x.set)

        self.app.tree_files.grid(row=0, column=0, sticky="nsew", padx=(ui_theme.BEREICH_PX, 0), pady=(ui_theme.BEREICH_PX, 0))
        scroll_y.grid(row=0, column=1, sticky="ns", padx=(0, ui_theme.BEREICH_PX), pady=(ui_theme.BEREICH_PX, 0))
        scroll_x.grid(row=1, column=0, sticky="ew", padx=(ui_theme.BEREICH_PX, 0), pady=(0, ui_theme.BEREICH_PX))

        # Headings & Spalteneinstellungen
        headings = {"datum": _("Datum"), "titel": _("Titel"), "tags": _("Tags"), "name": _("Dateiname"),
                    "path": _("Pfad (relativ)"), "ordner": _("Ordner"), "scan_zeit": _("Scan-Zeitpunkt"),
                    "qualitaet": _("Textqualität"), "erfasst": _("Erfasst"), "status": _("Status")}
        for col, text in headings.items():
            # die Wahl bleibt über den Neuaufbau der Liste hinaus (folder_manager.merke_sortierung)
            self.app.tree_files.heading(col, text=text, command=lambda _col=col: UIUtils.sort_treeview(
                self.app.tree_files, _col, False, lambda c, r: self.app.folder_manager.merke_sortierung(c, r)))

        # Minimale Spaltenbreiten: Defaults, überschreibbar per settings.json
        # (Key "column_min_widths", z.B. {"titel": 200})
        # Alle Breiten in 100-%-Pixeln, hochgerechnet mit der Skalierung (siehe STANDARD_BREITEN)
        skalierung = UIUtils.skalierung(self.app.root)
        min_widths = dict(MINDEST_BREITEN)
        min_widths.update(self.app.config.get("column_min_widths", {}))
        breiten = dict(STANDARD_BREITEN)
        breiten.update({k: v for k, v in self.app.config.get("column_widths", {}).items() if k in breiten})
        min_widths = breiten_fuer_bildschirm(min_widths, skalierung)
        breiten = breiten_fuer_bildschirm(breiten, skalierung)
        for col, breite in breiten.items():
            self.app.tree_files.column(col, width=breite, minwidth=min_widths[col], stretch=False,
                                       anchor="e" if col == "qualitaet" else "w")
        
        self.app.tree_files.tag_configure("dragged", font=("", 10, "italic"))
        self.app.tree_files.tag_configure("trash_file", foreground="#a0a0a0", font=("", 10, "italic"))
        
        # --- NEU: Farbe für lokale Suchtreffer ---
        self.app.tree_files.tag_configure("search_local", foreground="steelblue")

        # --- NEU: Pastell-Farben für abwechselnde Zeilen ---
        self.app.tree_files.tag_configure("row_even", background="#E8F0FE") # Leichtes Blau
        self.app.tree_files.tag_configure("row_odd", background="#E6F4EA")  # Leichtes Grün

        # --- NEU: Kennzeichnung für Dokumente ohne eigene Titel/Tags/Datum (noch nie bearbeitet) ---
        self.app.tree_files.tag_configure("untouched", foreground="#E07800")

        # Events binden
        self.app.tree_files.bind("<<TreeviewSelect>>", self.app.on_file_select)
        self.app.tree_files.bind("<Button-3>", self.app.file_ops.show_context_menu)
        self.app.tree_files.bind("<Double-1>", self.app.file_ops.on_tree_double_click)
        self.app.tree_files.bind("<F2>", self.app.file_ops.rename_file)
        self.app.tree_files.bind("<Delete>", self.app.file_ops.delete_file)
        self.app.tree_files.bind("<Return>", self.app.file_ops.open_file_native)
        self.app.tree_files.bind("<Key>", self.app.datum_aus_liste_tippen)
        self.app.tree_files.bind("<ButtonPress-1>", self.app.file_ops.on_drag_start)
        self.app.tree_files.bind("<B1-Motion>", self.app.file_ops.on_drag_motion)
        self.app.tree_files.bind("<ButtonRelease-1>", self.app.file_ops.on_drag_stop)

        # Rechtsklick auf die Kopfzeile: Spalten ein-/ausblenden (persistiert in settings.json).
        # WICHTIG: muss NACH dem Button-3-Binding oben registriert werden — bind() ohne
        # add="+" ersetzt alle vorherigen Bindings desselben Events (siehe FALLSTRICKE #19).
        self._setup_column_menu(headings)

        # Hinweis: Der PDF-Inspektor hängt sich als Tool-Plugin selbst unten an
        # dieses Menü an (🛠-Einträge via ToolManager.populate_context_menu).
        self.app.file_context_menu = tk.Menu(self.root, tearoff=0)
        self.app.file_context_menu.add_command(label=_("Öffnen (Enter / Doppelklick)"), command=self.app.file_ops.open_file_native)
        self.app.file_context_menu.add_command(label=_("Im Ordner anzeigen (Explore...)"), command=self.app.file_ops.open_in_explorer)
        self.app.file_context_menu.add_command(label=MENUE_VERSCHIEBEN_NACH, command=self.app.file_ops.verschieben_nach)
        self.app.file_context_menu.add_separator()
        # „Status setzen ▸“ für die ganze Markierung - die Einträge füllt file_ops.show_context_menu bei jedem Öffnen
        self.app.menu_status_setzen = tk.Menu(self.app.file_context_menu, tearoff=0)
        self.app.file_context_menu.add_cascade(label=MENUE_STATUS_SETZEN, menu=self.app.menu_status_setzen)
        self.app.file_context_menu.add_command(label=MENUE_STATUS_SUCHEN, command=self.app.file_ops.suche_status_der_zeile)
        self.app.file_context_menu.add_separator()
        self.app.file_context_menu.add_command(label=_("Wiederherstellen..."), command=self.app.file_ops.restore_file)
        self.app.file_context_menu.add_separator()
        self.app.file_context_menu.add_command(label=_("Umbenennen (F2)"), command=self.app.file_ops.rename_file)
        self.app.file_context_menu.add_command(label=_("Löschen (Entf)"), command=self.app.file_ops.delete_file)

        # Eigenschaften-Panel: seit 14.09.2026 EINE Tabelle mit Linien (dokument_eigenschaften.py).
        # Das Panel besitzt den Raster-Frame `tabelle`; Titel, Tags und Datum werden hier MIT
        # diesem Frame als Master angelegt (flache tk-Widgets ohne eigenen Rand, damit sie wie
        # Zellen wirken) und dem Panel übergeben, das sie zusammen mit den grauen
        # schreibgeschützten Zellen anordnet. Darunter die Knopfzeile Speichern / Auto-Save / Details.
        frame_props = ttk.Frame(self.app.col2_pane)
        self.app.col2_pane.add(frame_props, weight=0)
        # Knopfzeile ZUERST und unten verankert (Regel aus ui_utils: Knopfleisten vor dem dehnbaren
        # Inhalt mit side=BOTTOM packen) - sonst schiebt die aufgeklappte Tabelle Speichern/Details
        # aus dem Bereich (Peter 15.09.2026). Das Panel fordert zusätzlich beim Aufklappen den
        # nötigen Platz vom PanedWindow an, so dass sich der Bereich nach oben entfaltet.
        knopfzeile = ttk.Frame(frame_props)
        knopfzeile.pack(side=tk.BOTTOM, fill=tk.X, padx=ui_theme.BEREICH_PX, pady=(0, ui_theme.BEREICH_PX))
        self.app.eigenschaften_panel = EigenschaftenPanel(self.app, frame_props, chk_parent=knopfzeile)
        tabelle = self.app.eigenschaften_panel.tabelle
        tabelle.pack(side=tk.TOP, fill=tk.X, padx=ui_theme.BEREICH_PX, pady=(ui_theme.BEREICH_PX, 2))

        default_font = tkfont.nametofont("TkDefaultFont")
        self.app.entry_title = tk.Entry(tabelle, relief="flat", bd=0, font=default_font)
        self.app.entry_title.bind("<KeyRelease>", self.app.save_manager.trigger_autosave)

        # Einzeilig seit 07.09.2026 (Nutzerwunsch: Platz für die Detail-Eigenschaften darunter);
        # bleibt ein Text-Widget wegen Autovervollständigung und Live-Sync - ohne Umbruch
        # scrollt es beim Tippen waagerecht mit.
        self.app.entry_tags = tk.Text(tabelle, height=1, wrap="none", font=default_font, relief="flat", bd=0,
                                      padx=UIUtils.px(tabelle, 2), pady=UIUtils.px(tabelle, 3))  # padx wie der Text-Einzug eines Entry

        def on_tags_keyrelease(event):
            # Beim Tippen nur die Baum-Hervorhebung live mitführen und die Änderung
            # vormerken - der Auto-Save wird bewusst NICHT pro Tastendruck getriggert,
            # sonst landen halbfertige Tags ("Rech" statt "Rechnung") im PDF und in
            # der Zuletzt-benutzt-Liste. Gespeichert wird erst bei Bestätigung
            # (Return/Enter, Fokus-Verlust) oder Dateiwechsel (flush_pending).
            self.app.tag_manager.sync_tag_tree_selection(event)
            if event.keysym not in ("Up", "Down", "Left", "Right", "Home", "End", "Return", "KP_Enter",
                                    "Escape", "Tab", "Shift_L", "Shift_R", "Control_L", "Control_R"):
                self.app.save_manager.mark_dirty()

        self.app.entry_tags.bind("<KeyRelease>", on_tags_keyrelease)

        # Autovervollständigung mit existierenden Tags (Dropdown unter dem Cursor)
        self.app.tag_autocomplete = TagAutocomplete(self.app)

        # Bestätigung: erst Return/Enter oder Fokus-Verlust löst den Auto-Save aus.
        # WICHTIG: nach dem TagAutocomplete binden - dessen Return-Handler läuft dann
        # zuerst und stoppt per "break", wenn er einen Vorschlag übernimmt.
        def on_tags_confirm(event):
            self.app.save_manager.commit_pending_edits()
            return "break"  # verhindert Zeilenumbruch im Tags-Feld

        self.app.entry_tags.bind("<Return>", on_tags_confirm, add="+")
        self.app.entry_tags.bind("<KP_Enter>", on_tags_confirm, add="+")
        self.app.entry_tags.bind("<FocusOut>", self.app.save_manager.commit_pending_edits, add="+")
        
        # Dokumenten-Datum: seit 31.08.2026 bei den Eigenschaften statt über der Vorschau (Enter
        # speichert wie bisher); als bearbeitbare Zelle im Raster, teilt sich die Zeile mit
        # Scan-Zeitpunkt, Seiten und Größe (Standard-Aufteilung).
        # B4e (21.11.2026): der Kalender klappt unter dieser Zelle auf. Sein Auslöser „▼“ sitzt in der Beschriftung
        # „Datum ▼“ (unten, beschriftung_klickbar) - im Feld nahm er bei 125 % ein Drittel der Breite, „2026-07-20“
        # wurde abgeschnitten (61 statt 100 px, Release-Check T0.16, Peter 22.11.2026)
        self.app.datum_zelle = tk.Frame(tabelle, bg=ui_theme.FARBEN["flaeche"])
        self.app.date_entry = tk.Entry(self.app.datum_zelle, relief="flat", bd=0, font=default_font)
        self.app.date_entry.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        self.app.date_entry.bind("<Alt-Down>", self.app.datum_kalender)
        self.app.date_entry.bind("<Return>", self.app.save_manual_date)
        # Orange hinterlegt = nur vermutet (FALLSTRICKE #86): Ziffer in der Liste springt ins Feld,
        # Klick ins Feld markiert alles, Esc stellt den Vorschlag wieder her
        self.app.date_entry_hintergrund = self.app.date_entry.cget("background")
        self.app.date_entry.bind("<FocusIn>", self.app.datum_feld_betreten, add="+")
        self.app.date_entry.bind("<Escape>", self.app.datum_vorschlag_zurueck)
        Tooltip(self.app.date_entry,
                _("Orange hinterlegt = aus dem Dokument gelesenes, vermutetes Datum - noch nicht gespeichert. "
                  "Zum Ändern einfach in der Dokumentenliste das richtige Datum tippen (Esc = zurück). "
                  "Return speichert; Speichern von Titel/Tags und mit Auto-Save das Weiterklicken auch."))

        # Dokumentstatus (Etappe 17 Schritt 2): wie das Datum eine bearbeitbare Zelle im Raster, „Status ▼“ klappt
        # die Werteliste auf (status_feld.py)
        self.app.status_feld = StatusFeld(self.app, tabelle)

        self.app.eigenschaften_panel.setze_eingabefelder(
            feste=[(_("Titel"), self.app.entry_title), (_("Tags"), self.app.entry_tags)],
            fluss={"datum": self.app.datum_zelle, "dokumentstatus": self.app.status_feld.zelle})
        self.app.eigenschaften_panel.beschriftung_klickbar(
            "dokumentstatus", self.app.status_feld.liste_aufklappen,
            _("Status-Liste aufklappen (auch Alt+↓ im Feld) - die Wahl wird sofort gespeichert"))
        self.app.btn_kalender = self.app.eigenschaften_panel.beschriftung_klickbar(
            "datum", self.app.datum_kalender, _("Kalender aufklappen (auch Alt+↓ im Feld) - ein Klick auf einen "
                                                "Tag speichert ihn"))

        # Knopfzeile unter der Tabelle: Speichern, Auto-Save, Details (klappt die Zone
        # „nur ausgeklappt“ der Tabelle ein/aus, siehe dokument_eigenschaften.py)
        self.app.btn_save = ttk.Button(knopfzeile, text=_("Speichern"), command=self.app.save_manager.save_selected, style="Accent.TButton")
        self.app.btn_save.pack(side=tk.LEFT)
        self.app.chk_autosave = ttk.Checkbutton(knopfzeile, text=_("Auto-Save"), variable=self.app.autosave_var, command=self.app.save_manager.toggle_autosave)
        self.app.chk_autosave.pack(side=tk.LEFT, padx=8)
        self.app.eigenschaften_panel.chk.pack(side=tk.LEFT)
        self.app.eigenschaften_panel.leiste_mail.pack(side=tk.LEFT, padx=(UIUtils.px(knopfzeile, 16), 0))

        if self.app.autosave_var.get():
            self.app.btn_save.config(state=tk.DISABLED)

        # (Das Dokumenten-Datum sitzt seit 31.08.2026 unten bei den Eigenschaften -
        # die eigene Zeile hier oben kostete Vorschau-Höhe, siehe MANUELLE_TESTS 10k.)
        # Vorschau-Bereich
        self.app.preview_inner = tk.Frame(self.app.col3_frame, bg=ui_theme.FARBEN["vorschau"])
        self.app.preview_inner.pack(fill=tk.BOTH, expand=True, padx=ui_theme.BEREICH_PX, pady=ui_theme.BEREICH_PX)

        # Hellgrauer Grund hinter der Seite (helles Design, 17.11.2026; vorher mittelgrau #8f8f8f)
        self.app.canvas_preview = tk.Canvas(self.app.preview_inner, bg=ui_theme.FARBEN["vorschau"],
                                            highlightthickness=0)
        # Die Leiste steht für das GANZE Dokument, nicht nur die aktuelle Seite (Nutzerwunsch
        # 25.10.2026) - der PreviewManager rechnet zwischen Seiten- und Dokument-Bildlauf um
        self.app.scroll_preview = ttk.Scrollbar(self.app.preview_inner, orient="vertical",
                                                command=self.app.preview_manager.on_scrollbar)
        self.app.canvas_preview.configure(yscrollcommand=self.app.preview_manager.on_canvas_yview)
        # Waagerecht nur bei Bedarf (gezoomte Seite breiter als die Vorschau) - blendet sich selbst ein/aus
        self.app.scroll_preview_x = ttk.Scrollbar(self.app.preview_inner, orient="horizontal",
                                                  command=self.app.canvas_preview.xview)
        self.app.canvas_preview.configure(xscrollcommand=self.app.preview_manager.on_canvas_xview)

        self.app.scroll_preview.pack(side=tk.RIGHT, fill=tk.Y)
        self.app.canvas_preview.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)

        self.app.canvas_preview.bind("<Configure>", self.app.preview_manager.on_canvas_resize)
        self.app.canvas_preview.bind("<MouseWheel>", self.app.preview_manager.on_preview_mousewheel)
        # Linux MouseWheel Bindings
        self.app.canvas_preview.bind("<Button-4>", self.app.preview_manager.on_preview_mousewheel)
        self.app.canvas_preview.bind("<Button-5>", self.app.preview_manager.on_preview_mousewheel)
        # Optional: Auch für den Zoom unter Linux
        self.app.canvas_preview.bind("<Control-Button-4>", self.app.preview_manager.on_zoom_mousewheel)
        self.app.canvas_preview.bind("<Control-Button-5>", self.app.preview_manager.on_zoom_mousewheel)
        self.app.canvas_preview.bind("<Control-MouseWheel>", self.app.preview_manager.on_zoom_mousewheel)
        self.app.canvas_preview.bind("<ButtonPress-1>", self.app.preview_manager.on_canvas_click)
        self.app.canvas_preview.bind("<B1-Motion>", self.app.preview_manager.on_canvas_drag)
        self.app.canvas_preview.bind("<Double-Button-1>", self.app.preview_manager.reset_zoom)

        self.app.col3_frame.bind("<Double-Button-1>", self.app.preview_manager.reset_zoom)

        self.root.bind("<Prior>", lambda e: self.app.preview_manager.flip_page(-3, e))
        self.root.bind("<Next>",  lambda e: self.app.preview_manager.flip_page(3, e))
        self.root.bind("<Left>",  lambda e: self.app.preview_manager.flip_page(-1, e))
        self.root.bind("<Right>", lambda e: self.app.preview_manager.flip_page(1, e))
        # Pos1/Ende: erste/letzte Seite (der Sprung wird in _blaettern auf das Dokument begrenzt)
        self.root.bind("<Home>", lambda e: self.app.preview_manager.flip_page(-SEITEN_BIS_ENDE, e))
        self.root.bind("<End>", lambda e: self.app.preview_manager.flip_page(SEITEN_BIS_ENDE, e))
        # Dokumentenliste: ↑/↓ wählen, ←/→ und Bild↑/↓ blättern die Vorschau - mit "break", sonst scrollte
        # die Liste bei Bild↑/↓ mit. Ordner- und Tag-Baum behalten ihre Tasten (flip_page, Peter 28.10.2026)
        for taste, delta in (("<Prior>", -3), ("<Next>", 3), ("<Left>", -1), ("<Right>", 1)):
            self.app.tree_files.bind(taste, lambda e, d=delta: (self.app.preview_manager.flip_page(d, e), "break")[1])
        # Pos1/Ende springen in Liste und Bäumen auf den ersten/letzten (sichtbaren) Eintrag, wie im Explorer -
        # in der Liste also aufs erste/letzte DOKUMENT, nicht auf die Seite (Peter 28.10.2026)
        self.app.tree_files.bind("<Home>", lambda e: UIUtils.baum_springen(self.app.tree_files, ende=False))
        self.app.tree_files.bind("<End>", lambda e: UIUtils.baum_springen(self.app.tree_files, ende=True))
        # Shift + ↑/↓/Bild↑/Bild↓/Pos1/Ende erweitern die Markierung wie im Explorer (Peter 08.12.2026) - der
        # ttk-Treeview kennt das nicht; ohne diese Bindungen blätterte Shift+Bild↑/↓ die Vorschau (<Prior>/<Next>)
        tf = self.app.tree_files
        self.app.tree_files.bind("<Shift-Up>", lambda e: UIUtils.shift_markieren(tf, schritt=-1))
        self.app.tree_files.bind("<Shift-Down>", lambda e: UIUtils.shift_markieren(tf, schritt=1))
        self.app.tree_files.bind("<Shift-Prior>", lambda e: UIUtils.shift_markieren(tf, seite=-1))
        self.app.tree_files.bind("<Shift-Next>", lambda e: UIUtils.shift_markieren(tf, seite=1))
        self.app.tree_files.bind("<Shift-Home>", lambda e: UIUtils.shift_markieren(tf, ende=False))
        self.app.tree_files.bind("<Shift-End>", lambda e: UIUtils.shift_markieren(tf, ende=True))
        # Strg+A markiert alle Dokumente der Liste (Peter 22.11.2026). Nur selection_set - on_file_select feuert
        # Tkinter selbst (Render-Deadlock-Regel, CLAUDE.md); "break", damit <Key> (Datum tippen) nichts sieht.
        def alle_markieren(_event=None):
            self.app.tree_files.selection_set(self.app.tree_files.get_children())
            return "break"
        self.app.tree_files.bind("<Control-a>", alle_markieren)
        self.app.tree_files.bind("<Control-A>", alle_markieren)   # mit Feststelltaste
        self.app.tree_folders.bind("<Home>", lambda e: UIUtils.baum_springen(self.app.tree_folders, ende=False))
        self.app.tree_folders.bind("<End>", lambda e: UIUtils.baum_springen(self.app.tree_folders, ende=True))
        self.app.tree_tags.bind("<Home>", lambda e: UIUtils.baum_springen(self.app.tree_tags, ende=False))
        self.app.tree_tags.bind("<End>", lambda e: UIUtils.baum_springen(self.app.tree_tags, ende=True))
        
        self.app.current_preview_path = None