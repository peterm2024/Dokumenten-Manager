import os
import platform
import stat
import subprocess
import datetime
import json
import re
import tkinter as tk
from tkinter import filedialog, messagebox
import bestaetigung
import app_paths
import aktivitaet
from sprache import _, n_
import auto_pilot
import dokumentstatus
import einzelstart
import index_manager
import ordner_aliase
import ordner_tags
import ordner_tags_fenster
import posteingang_sperre
import scan_date
import sicher_speichern
from pdf_handler import PDFHandler
from titel_datum import EINSTELLUNG_PLATZHALTER, zeile_orange
from ui_utils import UIUtils


def formatiere_textqualitaet(prozent):
    """Anzeige der Textqualität in der Dokumentenliste: '92 %', bei None (kein bewertbarer Text) '—'."""
    return "—" if prozent is None else f"{int(prozent)} %"


def ist_versteckte_systemdatei(entry):
    """
    Windows-Systemdateien wie desktop.ini/Thumbs.db erkennen (Name oder
    Versteckt-/System-Attribut). Live-Fund 06.09.2026: Eine von Windows angelegte
    desktop.ini stand als "Dokument" in der Liste, wurde beim Ordnerwechsel
    auto-selektiert und bekam über die Datums-Automatik (auto_fill_on_click) einen
    PDF-Metadaten-Schreibversuch ("Failed to open stream"). Was der Explorer
    versteckt, gehört auch hier nicht in die Dokumentenliste.
    :param entry: os.DirEntry (oder ein Objekt mit .name und .stat()).
    """
    # .pdf.tmp: Rest eines abgebrochenen Schreibens. Das Original daneben ist heil (FALLSTRICKE #115), der nächste Schreibvorgang
    # überschreibt den Rest; als Dokument in der Liste hätte er nichts zu suchen (FALLSTRICKE #60).
    # Hinweis des Dienstes im Posteingang (posteingang_sperre): für den Explorer gedacht, in KID sagt es das Statusfenster
    # (Peter 29.11.2026 beim Probelauf 6d-1: stand als Zeile in der Liste und war als erste ausgewählt)
    if entry.name.lower() in ("desktop.ini", "thumbs.db", posteingang_sperre.HINWEIS_NAME.lower()) \
            or entry.name.lower().endswith(".pdf.tmp"):
        return True
    attribute = getattr(stat, "FILE_ATTRIBUTE_HIDDEN", 0) | getattr(stat, "FILE_ATTRIBUTE_SYSTEM", 0)
    try:
        return bool(entry.stat().st_file_attributes & attribute)
    except (OSError, AttributeError):
        return False

# Sortierung der Dokumentenliste (Peter 10.12.2026): bleibt über den Neuaufbau hinaus - vorher setzte jeder Ordnerwechsel
# auf „Datum absteigend“ zurück. „Begleitet erfassen“ stellt auf Dateiname um (seine Reihenfolge).
EINSTELLUNG_SORTIERUNG = "liste_sortierung"
STANDARD_SORTIERUNG = ("datum", True)


def gemerkte_sortierung(gespeichert, spalten):
    """(Spalte, absteigend) aus der Einstellung - Unbekanntes ergibt den Standard."""
    if isinstance(gespeichert, (list, tuple)) and len(gespeichert) == 2 and gespeichert[0] in spalten:
        return gespeichert[0], bool(gespeichert[1])
    return STANDARD_SORTIERUNG


SICHERUNGSHINWEIS = _(
    "Hinweis: Titel, Tags und Datum werden direkt in die PDF-Dateien geschrieben (in deren "
    "Metadaten, der Inhalt bleibt unverändert). Zum Kennenlernen des Programms am besten mit "
    "Kopien der Dokumente arbeiten. Gelöschte Dateien landen im Papierkorb der Sammlung.")


def enthaelt_pdfs(ordner, max_tiefe=3, max_eintraege=5000):
    """True, wenn im Ordner (bis max_tiefe Ebenen) mindestens eine PDF liegt - begrenzt, damit große Bestände den Dialog nicht verzögern."""
    start_tiefe = ordner.rstrip("\\/").count(os.sep)
    gesehen = 0
    try:
        for wurzel, unterordner, dateien in app_paths.begehe(ordner):
            if wurzel.count(os.sep) - start_tiefe >= max_tiefe:
                unterordner[:] = []
            for name in dateien:
                gesehen += 1
                if name.lower().endswith(".pdf"):
                    return True
                if gesehen >= max_eintraege:
                    return False
    except OSError:
        return False
    return False


def naechster_vorhandener_ordner(ordner, master_folder):
    """Der Ordner selbst oder der nächste noch vorhandene darüber, höchstens bis zur Sammlung (FALLSTRICKE #166)."""
    wurzel = app_paths.pfad_schluessel(master_folder)
    pfad = ordner
    while pfad and not os.path.isdir(pfad):
        oben = os.path.dirname(os.path.normpath(pfad))
        if oben == pfad or not app_paths.pfad_schluessel(oben).startswith(wurzel):
            return master_folder
        pfad = oben
    return pfad or master_folder


MENUE_ORDNER_LOESCHEN = _("Löschen (nur wenn leer)")
_WINDOWS_REST = ("desktop.ini", "thumbs.db")    # legt der Explorer selbst an - zählt beim Löschen nicht als Inhalt


def ordner_loeschbar(ordner, master_folder):
    """
    Darf „Löschen (nur wenn leer)“ diesen Ordner entfernen (Peter 08.12.2026)? Nur wenn nichts darin liegt außer den
    Resten des Explorers (desktop.ini, Thumbs.db) - keine Datei, kein Unterordner - und er weder die Sammlung selbst
    noch 0_Posteingang, 0_Unsicher oder der Papierkorb ist. Die Unterordner von 0_Unsicher dürfen weg, die Ablage
    legt sie bei Bedarf neu an.
    """
    if not ordner or not master_folder or app_paths.is_trash_path(ordner, master_folder):
        return False
    rel = app_paths.pfad_schluessel(os.path.relpath(ordner, master_folder))
    geschuetzt = {app_paths.pfad_schluessel(n) for n in (".", auto_pilot.POSTEINGANG_ORDNER, auto_pilot.UNSICHER_ORDNER)}
    if rel in geschuetzt or rel.startswith(app_paths.pfad_schluessel("..")):
        return False
    try:
        return all(name.lower() in _WINDOWS_REST and os.path.isfile(os.path.join(ordner, name))
                   for name in os.listdir(ordner))
    except OSError:
        return False


class FolderManager:
    # --- Vorkompilierte Konstanten für massiven Performance-Boost ---
    PATTERN_NUMBERS = re.compile(r'\d+')

    def __init__(self, app):
        """
        Initialisiert den Controller für die Ordnerstruktur und Dateisystem-Navigation.
        :param app: Referenz auf die Hauptinstanz.
        """
        self.app = app
        # Ordner unter dem letzten Rechtsklick (absoluter Pfad). Das Kontextmenü wählt ihn NICHT aus, damit Auswahl und
        # Dokumentenliste stehen bleiben (Peter 04.12.2026); seine Befehle bekommen ihn über diesen Wert.
        self.kontext_pfad = None

    def choose_master_folder(self):
        """Fragt per Dialog ein Hauptverzeichnis ab und übernimmt es (uebernimm_hauptordner)."""
        path = filedialog.askdirectory(title=_("Sammlung öffnen"))
        if path:
            self.uebernimm_hauptordner(path)

    def uebernimm_hauptordner(self, path):
        """
        Macht 'path' zum Hauptordner der App: speichert ihn in der Config, richtet den
        KID-Daten-Ordner ein, lädt den Tag-Katalog der Sammlung und startet Logging +
        Watchdog neu. Gemeinsamer Weg für die Ordnerwahl per Dialog UND die
        Ersteinrichtung des Seniorenmodus (Schritt 5).
        """
        if not self._sammlung_belegen(path):
            return
        # Das angezeigte Dokument gehört zur bisherigen Sammlung: Anzeige leeren (ein offener Auto-Save läuft vorher),
        # sonst rechnete die nächste Suche seinen Pfad relativ zur neuen Sammlung - von \\NAS nach K: scheitert das
        # mit ValueError (Peter 02.12.2026, FALLSTRICKE #155). Ebenso die Dateiliste: Nach dem Neuaufbau ist kein
        # Ordner gewählt, sie zeigte sonst weiter die Zeilen der alten Sammlung - angeklickt „Keine Vorschau verfügbar“.
        if hasattr(self.app, "leere_dokumentanzeige"):
            self.app.leere_dokumentanzeige()
        for zeile in self.app.tree_files.get_children():
            self.app.tree_files.delete(zeile)
        # Sicherungshinweis (Beta-Vorbereitung 13.09.2026): Wer einen Ordner mit
        # vorhandenen PDFs zum ERSTEN Mal öffnet (noch kein Daten-Ordner), soll wissen,
        # dass das Programm in die Dateien selbst schreibt - einmal pro Sammlung.
        erstmals = not os.path.isdir(app_paths.data_dir(path))
        self.app.master_folder = path
        self.app.config.set("master_folder", path)
        if erstmals and enthaelt_pdfs(path):
            messagebox.showinfo(_("Sammlung zum ersten Mal geöffnet"),
                                _("'{pfad}' wird jetzt als Sammlung verwaltet.").format(pfad=path) + "\n\n"
                                + SICHERUNGSHINWEIS)

        # KID-Daten-Ordner der neuen Sammlung einrichten (inkl. Migration von Altbeständen)
        for action in app_paths.migrate_legacy_layout(path):
            self.app.logger.info(f"KID-Daten-Ordner: {action}")

        self.app.update_log_location()
        self.app.logger.info(f"Neuer Hauptordner gewählt: {path}")

        # Der Tag-Katalog gehört zur Sammlung: Katalog des neuen Hauptordners laden
        self.app.tag_editor.tags_file = app_paths.tags_path(path)
        self.app.tag_editor.load_tags()
        self.app.tag_manager.sync_tag_tree_selection()
        self.app.melde_beschaedigte()

        self.app.monitor.stop_watching()
        self.refresh_folder_tree()
        self.app.monitor.start_watching(self.app.master_folder)

    def _sammlung_belegen(self, path):
        """Hat ein anderes KID diese Sammlung offen, wird sie hier nicht geöffnet (einzelstart.py). Die bisherige bleibt dann offen."""
        if einzelstart.belege(path):
            return True
        messagebox.showwarning(_("Sammlung bereits geöffnet"),
                               _("'{pfad}' ist schon in einem anderen Fenster von KID geöffnet.\n\n"
                                 "Zwei Fenster auf derselben Sammlung kämen sich in die Quere. Bitte dort "
                                 "weiterarbeiten.").format(pfad=path))
        return False

    def ersteinrichtung_anbieten(self):
        """
        Seniorenmodus Schritt 5, Ersteinrichtung: Beim Start ohne (gültigen) Hauptordner
        wird EINMAL angeboten, 'Dokumente\\KID' anzulegen und komplett einzurichten -
        Standard-Ordnerstruktur inkl. Posteingang für den Scanner. Ein 'Nein' landet beim
        bisherigen Weg (Datei -> Sammlung öffnen) und wird nicht wiederholt
        genervt - die Frage kommt nur, solange kein Hauptordner gesetzt ist.
        """
        if self.app.master_folder and os.path.isdir(self.app.master_folder):
            return
        dokumente = os.path.join(os.path.expanduser("~"), "Documents")
        basis = dokumente if os.path.isdir(dokumente) else os.path.expanduser("~")
        kid = os.path.join(basis, "KID")

        # Existiert der Ordner schon MIT Inhalt, wird er NIE stillschweigend übernommen
        # (Live-Fund 04.09.2026: ein alter Test-Ordner 'Documents\KID' aus dem Juli wurde
        # kommentarlos zum Hauptordner, die neue Registerstruktur landete mitten in der
        # alten - der folgende Automatik-Lauf sortierte in den Mischmasch ein).
        if os.path.isdir(kid) and os.listdir(kid):
            if messagebox.askyesno(
                    _("Willkommen!"),
                    _("Es ist noch kein Dokumentenordner eingerichtet - und '{pfad}' existiert "
                      "bereits und ist nicht leer ({n} Einträge).\n\n"
                      "Damit nichts durcheinandergerät, wird er nicht automatisch übernommen.\n\n"
                      "Möchtest du jetzt selbst einen Dokumentenordner auswählen?\n"
                      "(sonst später über Datei → Sammlung öffnen...)").format(pfad=kid, n=len(os.listdir(kid))),
                    icon="warning"):
                self.choose_master_folder()
            return

        # Drei Wege (Nutzerwunsch 04.09.2026: den Zielordner auch selbst wählen können):
        # Ja = Standardordner anlegen, Nein = eigenen Ordner auswählen, Abbrechen = später.
        wahl = messagebox.askyesnocancel(
            _("Willkommen!"),
            _("Es ist noch kein Dokumentenordner eingerichtet.\n\n"
              "Soll ich '{pfad}' anlegen und fertig einrichten?\n"
              "(mit Posteingang für den Scanner und der Standard-Ablagestruktur)\n\n"
              "Ja  =  diesen Standardordner anlegen\n"
              "Nein  =  einen eigenen Ordner auswählen\n"
              "Abbrechen  =  später einrichten (Datei → Sammlung öffnen...)").format(pfad=kid) + "\n\n"
            + SICHERUNGSHINWEIS)
        if wahl is None:
            return
        if not wahl:
            # Eigener Ordner: Auswahl-Dialog; danach dieselbe Einrichtung wie beim
            # Standardweg (create_default_folders fragt bei nicht-leeren Ordnern selbst nach)
            self.choose_master_folder()
            if self.app.master_folder and os.path.isdir(self.app.master_folder):
                self.create_default_folders()
            return
        try:
            os.makedirs(kid, exist_ok=True)
        except OSError as e:
            messagebox.showerror(_("Ersteinrichtung"), _("Ordner konnte nicht angelegt werden:") + f"\n{e}")
            return
        self.uebernimm_hauptordner(kid)
        self.create_default_folders()

    def create_default_folders(self):
        """Erzeugt die Standard-Ordnerstruktur im Hauptverzeichnis anhand von folder_default.json (legt die Datei mit einer Fallback-Struktur an, falls sie noch fehlt oder beschädigt ist)."""
        if not self.app.master_folder or not os.path.isdir(self.app.master_folder):
            messagebox.showwarning(_("Hinweis"), _("Bitte wähle zuerst einen Hauptordner über 'Datei -> Sammlung "
                                                   "öffnen...' aus."))
            return

        existing_items = os.listdir(self.app.master_folder)
        if existing_items and not bestaetigung.frage(_("Ordner anlegen"), _("Soll die Standard-Ordnerstruktur in "
                                                                           "diesem Verzeichnis angelegt werden?")):
            return

        # Pfad zur JSON-Konfigurationsdatei
        json_path = "folder_default.json"
        
        # Fallback-Struktur, falls die JSON noch nicht existiert - identisch mit der
        # ausgelieferten folder_default.json (30.08.2026): Posteingang und Unsicher-Ordner
        # der Vollautomatik (Ziffern-Präfix sortiert vor den Buchstabengruppen), fünf
        # Buchstabengruppen zu je 5 Buchstaben in Listenform (Nutzerentscheidung
        # 30.08.2026: im Explorer lesbarer als "[A-F]" und gleichmäßiger gefüllt),
        # dazu nur Beispielordner, die es in jedem Haushalt wirklich gibt (kein
        # erfundener "Dr. Maier" - ein echter Absender "Maier" würde sonst per
        # Kernname dort einsortiert).
        default_structure = {
            auto_pilot.POSTEINGANG_ORDNER: {},
            auto_pilot.UNSICHER_ORDNER: {},
            "[0-9]": {},
            "A - B - C - D - E": {},
            "F - G - H - I - J": {"Finanzamt": {}},
            "K - L - M - N - O": {"Krankenkasse": {}},
            "P - Q - R - S - T": {"Stadtwerke": {}},
            "U - V - W - X - Y - Z": {},
        }

        # Mitgelieferte Vorlage (auch aus der gepackten EXE) hat Vorrang vor der Fallback-Struktur
        app_paths.ensure_default_file(json_path, getattr(self.app, "logger", None))

        # JSON-Datei erstellen, falls nicht vorhanden
        if not os.path.exists(json_path):
            try:
                sicher_speichern.schreibe_json(json_path, default_structure, indent=4, ensure_ascii=False)
                self.app.logger.info(f"Standard-Konfiguration '{json_path}' wurde neu erstellt.")
            except Exception as e:
                self.app.logger.error(f"Konnte '{json_path}' nicht erstellen: {e}")
                
        # JSON-Struktur laden
        structure_to_build = default_structure
        if os.path.exists(json_path):
            try:
                with open(json_path, 'r', encoding='utf-8') as f:
                    structure_to_build = json.load(f)
            except Exception as e:
                messagebox.showerror(_("Fehler"), _("Die Datei {datei} ist beschädigt:").format(datei=json_path)
                                     + f"\n{e}\n\n" + _("Es wird die Fallback-Struktur verwendet."))

        try:
            self.app.monitor.stop_watching()
            
            # --- Smarte, rekursive Ordner-Erstellung ---
            def build_structure(base_path, structure):
                """Legt rekursiv Ordner gemäß der (verschachtelten) JSON-Struktur an; akzeptiert zur Abwärtskompatibilität auch flache Listen."""
                if isinstance(structure, dict):
                    for folder_name, sub_structure in structure.items():
                        new_dir = os.path.join(base_path, folder_name)
                        os.makedirs(new_dir, exist_ok=True)
                        build_structure(new_dir, sub_structure)
                elif isinstance(structure, list):
                    # Abwärtskompatibilität, falls Listen in der JSON genutzt werden
                    for folder_name in structure:
                        new_dir = os.path.join(base_path, folder_name)
                        os.makedirs(new_dir, exist_ok=True)

            # Hat die Sammlung schon einen Posteingang (z.B. "00_Posteingang" aus einer älteren
            # Vorlage), keinen zweiten anlegen - die Vollautomatik nähme sonst den erstbesten.
            vorhandener_posteingang = auto_pilot.finde_posteingang(self.app.master_folder)
            if vorhandener_posteingang and isinstance(structure_to_build, dict):
                structure_to_build = {
                    name: sub for name, sub in structure_to_build.items()
                    if "posteingang" not in name.lower()
                    or os.path.normcase(os.path.join(self.app.master_folder, name)) == os.path.normcase(vorhandener_posteingang)
                }

            build_structure(self.app.master_folder, structure_to_build)
            
            self.refresh_folder_tree()
            # Erfolg ohne Meldungsfenster: Leiste + Log (Fenster-Durchsicht A2, Peter 21.11.2026)
            aktivitaet.erledigt(_("Ordnerstruktur angelegt"))
        except Exception as e:
            self.app.logger.error(f"Fehler beim Erstellen der Ordner: {e}")
            messagebox.showerror(_("Fehler"), _("Ordner konnten nicht erstellt werden:") + f"\n{e}")
        finally:
            if self.app.master_folder and os.path.isdir(self.app.master_folder):
                self.app.monitor.start_watching(self.app.master_folder)

    # ==========================================
    # WATCHDOG-SYNCHRONISATION
    # ==========================================
    def on_filesystem_event(self):
        """Watchdog-Callback: ignoriert Events während eigener Datei-Operationen (siehe is_moving/is_saving) und debounced den UI-Sync um 500ms."""
        if getattr(self.app, 'is_moving', False) or getattr(self.app, 'is_saving', False):
            return
        if hasattr(self, '_sync_timer'):
            self.app.root.after_cancel(self._sync_timer)
        self._sync_timer = self.app.root.after(500, self.sync_ui)

    def sync_ui(self):
        """Baut nach einer Dateisystem-Änderung entweder die aktiven Suchfilter neu auf oder aktualisiert den Ordnerbaum unter Beibehaltung der aktuellen Auswahl."""
        if self.app.search_manager.is_search_active():
            self.app.search_manager.apply_filters()
            return

        selected_folder_path = None
        selected_items = self.app.tree_folders.selection()
        if selected_items:
            selected_folder_path = self.app.tree_folders.item(selected_items[0], "values")[0]

        self.refresh_folder_tree()
        if selected_folder_path and not self._select_and_open_path(selected_folder_path):
            if not os.path.isdir(selected_folder_path):
                # Der angezeigte Ordner ist weg - im Explorer verschoben, umbenannt oder gelöscht (Peter 08.12.2026,
                # FALLSTRICKE #166): Liste und Details zeigten sonst weiter den alten Stand. Nächster Ordner darüber.
                ziel = naechster_vorhandener_ordner(selected_folder_path, self.app.master_folder)
                if not self._select_and_open_path(ziel):
                    self._select_and_open_path(self.app.master_folder)
            elif index_manager.mails_ausgeblendet(self.app):      # Die letzte sichtbare Datei des Ordners ist gegangen
                self._select_and_open_path(self.app.master_folder)

    # ==========================================
    # BAUM-GENERIERUNG UND REKURSIVES ZÄHLEN
    # ==========================================
    def toggle_show_trash(self):
        """Callback für die 'Papierkorb einblenden'-Menü-Checkbox - merkt sich die Wahl in der Config (wie Auto-Save), damit sie einen Neustart übersteht."""
        self.app.config.set("show_trash", self.app.show_trash_var.get())
        gewaehlt = self.app.tree_folders.selection()
        war_papierkorb = bool(gewaehlt) and app_paths.is_trash_path(
            self.app.tree_folders.item(gewaehlt[0], "values")[0], self.app.master_folder)
        self.refresh_folder_tree()
        # Ausgeblendet, während er gerade angezeigt wurde: sonst war im Baum nichts markiert, die
        # Liste zeigte aber weiter den Papierkorb (Fund T0.8, 25.10.2026) - auf den Hauptordner wechseln
        if war_papierkorb and not self.app.show_trash_var.get() and self.app.master_folder:
            self._select_and_open_path(self.app.master_folder)

    def toggle_mails(self):
        """Ansicht → „Mails ausblenden“: Dokumente bleiben, wo sie sind, nur Baum, Liste und Suche zeigen sie nicht
        (Peter 06.11.2026, FAHRPLAN Etappe 4b). Gemerkt wie der Papierkorb-Schalter."""
        self.app.config.set("mails_ausblenden", self.app.mails_ausblenden_var.get())
        gewaehlt = self.app.tree_folders.selection()
        ordner = self.app.tree_folders.item(gewaehlt[0], "values")[0] if gewaehlt else None
        self.refresh_folder_tree()
        suche = self.app.search_manager.is_search_active()
        if suche:
            self.app.search_manager.apply_filters()
        if not (ordner and self._select_and_open_path(ordner, laden=not suche)) and self.app.master_folder:
            self._select_and_open_path(self.app.master_folder, laden=not suche)

    def _offene_ordner(self, parent=""):
        """Pfade aller aktuell aufgeklappten Ordner-Knoten (rekursiv) - damit ein Neuaufbau den Aufklapp-Zustand wiederherstellen kann."""
        offen = []
        for child in self.app.tree_folders.get_children(parent):
            if self.app.tree_folders.item(child, "open"):
                offen.append(self.app.tree_folders.item(child, "values")[0])
            offen.extend(self._offene_ordner(child))
        return offen

    def _klappe_auf(self, pfade, parent=""):
        """Klappt nach einem Neuaufbau genau die Knoten wieder auf, deren Pfad in `pfade` steht."""
        for child in self.app.tree_folders.get_children(parent):
            if self.app.tree_folders.item(child, "values")[0] in pfade:
                self.app.tree_folders.item(child, open=True)
            self._klappe_auf(pfade, child)

    def refresh_folder_tree(self):
        """
        Baut den Ordnerbaum links komplett neu auf; blendet den Papierkorb (falls aktiviert)
        als ersten Eintrag ein. Der Aufklapp-Zustand der Ordner bleibt dabei erhalten
        (FALLSTRICKE #34): Der Neuaufbau wird auch vom Watchdog ausgelöst - etwa nach jedem
        im Explorer angelegten/gelöschten Ordner - und klappte bisher jedes Mal alles zu.
        Die Selektion stellt weiterhin der Aufrufer her (_select_and_open_path), weil
        selection_set() ein <<TreeviewSelect>> auslöst und damit das Dokumenten-Grid
        neu lädt - das soll nicht jeder Neuaufbau implizit tun.
        """
        offene_pfade = set(self._offene_ordner())
        for item in self.app.tree_folders.get_children(): self.app.tree_folders.delete(item)
        if not self.app.master_folder: return
        
        if hasattr(self.app, 'show_trash_var') and self.app.show_trash_var.get():
            trash_folder = app_paths.trash_dir(self.app.master_folder)

            if os.path.exists(trash_folder):
                count = len([f for f in os.listdir(trash_folder) if os.path.isfile(os.path.join(trash_folder, f))])
                count_str = str(count) if count > 0 else ""
                self.app.tree_folders.insert("", 0, text=_("🗑️ Papierkorb"), values=(trash_folder, count_str), tags=("trash_folder",))    

        root_node = self.app.tree_folders.insert("", "end", text=os.path.basename(self.app.master_folder), values=(self.app.master_folder, ""), open=True)
        self._populate_tree(root_node, self.app.master_folder)
        if offene_pfade:
            self._klappe_auf(offene_pfade)

    def _populate_tree(self, parent, path):
        """Füllt rekursiv einen Ordner-Knoten mit seinen Unterordnern und zählt PDFs direkt sowie in allen Unterordnern (Anzeige als Badge)."""
        return self._fuelle(parent, path, index_manager.mails_ausgeblendet(self.app))[0]

    def _ohne_mails(self, pdfs):
        """Wie viele der PDFs eines Ordners keine Mail-PDFs sind. Fragt den Index, nur ein unbekanntes PDF wird gelesen."""
        aus_index = index_manager.metadaten_sicher(self.app, pdfs)
        return sum(not (aus_index.get(p) or PDFHandler.get_metadata(p)).get("KID_Richtung") for p in pdfs)

    def _fuelle(self, parent, path, mails_aus):
        """(Zahl der sichtbaren PDFs, liegen hier nur ausgeblendete Mails?). Ein reiner Mail-Ordner verschwindet, auch der
        darüber, wenn darunter nichts anderes liegt. Ein wirklich leerer Ordner bleibt wie bisher sichtbar.
        Die Unterordner stehen alphabetisch wie im Explorer (Etappe 16 Schritt 6c): NTFS liefert sie so, eine Sammlung
        auf dem NAS (über SMB) oder unter Linux aber in der Reihenfolge ihres Dateisystems."""
        filtern = mails_aus and not os.path.basename(path).startswith("0_")
        pdfs = []
        subfolder_count = 0
        verborgen = False

        try:
            # wie NTFS: Großbuchstaben vergleichen; sorted liest den Iterator ganz, damit ist sein Griff zu
            for entry in sorted(os.scandir(path), key=lambda e: e.name.upper()):
                if entry.is_file() and entry.name.lower().endswith(".pdf"):
                    pdfs.append(entry.path)
                elif entry.is_dir() and not entry.name.startswith('.') and not app_paths.ist_systemordner(entry.name):
                    node = self.app.tree_folders.insert(parent, "end", text=entry.name, values=(entry.path, ""))
                    child_total, nur_mails = self._fuelle(node, entry.path, mails_aus)
                    subfolder_count += child_total
                    if nur_mails:
                        self.app.tree_folders.delete(node)
                        verborgen = True
        except PermissionError:
            pass

        direct_count = self._ohne_mails(pdfs) if filtern and pdfs else len(pdfs)
        verborgen = verborgen or direct_count < len(pdfs)
        total_count = direct_count + subfolder_count
        count_str = str(total_count) if total_count > 0 else ""

        self.app.tree_folders.item(parent, values=(path, count_str), tags=())
        return total_count, verborgen and not total_count
    # ==========================================

    def _select_and_open_path(self, target_path, parent="", laden=True):
        """
        Klappt rekursiv alle Vorfahren-Ordner eines Zielpfads auf und selektiert ihn, um ihn
        im Baum sichtbar zu machen (z.B. nach einer Suche oder einem Datei-Move).

        Verglichen wird schrägstrich- und großschreibungs-neutral (FALLSTRICKE #52): Der
        Hauptordner steht in settings.json mit Vorwärts-Schrägstrichen ('C:/…' — so liefern
        ihn Tk-Dateidialoge und testzustand.py), während os.path-Funktionen Backslashes
        erzeugen — ein roher startswith-Vergleich schlug dann still fehl und der Sprung
        zum Ordner unterblieb kommentarlos.
        """
        ziel = os.path.normcase(os.path.normpath(target_path))
        for item in self.app.tree_folders.get_children(parent):
            item_path = os.path.normcase(os.path.normpath(self.app.tree_folders.item(item, "values")[0]))
            if ziel == item_path or ziel.startswith(item_path + os.sep):
                self.app.tree_folders.item(item, open=True)
                if item_path == ziel:
                    self.app.tree_folders.selection_set(item)
                    if laden:
                        self.on_folder_select(None)
                    else:
                        # Nur markieren, Dokumentenliste NICHT neu laden (aktive Suche bleibt stehen):
                        # das <<TreeviewSelect>> dieses selection_set fängt das Such-Schutzschild ab -
                        # sonst beendete es über on_folder_select die Suche (Peter 25.10.2026)
                        self.ignore_next_select = True
                        self._still_bis_leerlauf()
                    return True
                if self._select_and_open_path(target_path, item, laden):
                    return True
        return False

    def _still_bis_leerlauf(self):
        """Ordner-Ereignisse, die schon in der Warteschlange stehen, nicht als Klick werten. Tk stellt <<TreeviewSelect>>
        nur in die Warteschlange; nach refresh_folder_tree kommen ZWEI, wenn die markierte Zeile selbst gelöscht wurde
        (der Hauptordner, wie meist beim Suchen) - das einmalige Schutzschild fing nur das erste ab, das zweite beendete
        die Suche (Peter 08.12.2026: nach jedem Löschen aus der Trefferliste Suche und Liste leer, FALLSTRICKE #168).
        Freigegeben wird per Zeitgeber `after(0)`, NICHT per after_idle: Die Suche danach ruft über aktivitaet.atme
        update_idletasks auf und hätte das Fenster geschlossen, bevor Tk die wartenden Ereignisse zustellt - ein
        Zeitgeber läuft erst, wenn die Warteschlange abgearbeitet ist."""
        self._still = True

        def wieder_frei():
            self._still = False
        try:
            self.app.root.after(0, wieder_frei)
        except (AttributeError, RuntimeError, tk.TclError):
            self._still = False

    def zeige_dokument(self, pfad):
        """
        Zeigt ein Dokument im Hauptfenster an (Vorschau rechts): wechselt nötigenfalls links in
        seinen Ordner und wählt die Zeile in der Dokumentenliste. Gemeinsamer Helfer für Werkzeug-
        Fenster (Ablage-Vorschau, Titel-Aufräumen), die zur Kontrolle das Original zeigen wollen.
        Bewusst nur selection_set/see: on_file_select feuert Tkinter selbst (FALLSTRICKE #8); eine
        bereits bestehende exakte Einzelauswahl wird nicht noch einmal gesetzt (löst kein Rendern aus).
        Nach einem Ordnerwechsel wird die Zeile erst per after_idle gewählt: der selection_set im
        Ordnerbaum feuert <<TreeviewSelect>> erst NACH dieser Funktion und füllt die Liste ein
        zweites Mal mit der ersten Zeile als Auswahl - sofort gewählt wäre die Zeile eine Viertel-
        sekunde später wieder weg (FALLSTRICKE #73). Liefert True, wenn Zeile bzw. Ordner gefunden wurden.
        """
        tree_files = getattr(self.app, "tree_files", None)
        tree_folders = getattr(self.app, "tree_folders", None)
        master = getattr(self.app, "master_folder", "")
        if not pfad or tree_files is None or not master or not os.path.exists(pfad):
            return False
        # Ein Link „Anhang der Mail: …“ darf nicht ins Leere gehen: Wer eine Mail sehen will, bekommt die Mails zurück
        if index_manager.mails_ausgeblendet(self.app) and index_manager.ist_ausgeblendet(
                os.path.relpath(pfad, master), PDFHandler.get_metadata(pfad).get("KID_Richtung")):
            self.app.mails_ausblenden_var.set(False)
            self.app.config.set("mails_ausblenden", False)
            self.refresh_folder_tree()
        ordner = os.path.dirname(os.path.abspath(pfad))
        if tree_folders is not None:
            gewaehlt = tree_folders.selection()
            aktuell = tree_folders.item(gewaehlt[0], "values")[0] if gewaehlt else ""
            if os.path.normcase(os.path.abspath(aktuell or master)) != os.path.normcase(ordner):
                # Das Ziel VOR dem Neuaufbau merken: jeder Neuaufbau (auch der nachgereichte über <<TreeviewSelect>>)
                # wählt dann gleich diese Zeile - sonst gewann je nach Zeitpunkt die erste Zeile der Liste (Peter
                # 10.12.2026: Begleitet erfassen zeigte nach dem Ablegen ein anderes Dokument)
                self.app.current_preview_path = os.path.join(master, os.path.relpath(pfad, master))
                if not self._select_and_open_path(ordner):
                    return False
                self.app.root.after_idle(self._waehle_dokumentzeile, pfad, 10)
                return True
        return self._waehle_dokumentzeile(pfad)

    def _waehle_dokumentzeile(self, pfad, versuche=0):
        """
        Zeile eines Dokuments in der Dokumentenliste wählen; True, wenn gefunden. Mit ``versuche`` > 0
        wird bei Nichtfinden alle 50 ms erneut geschaut: der Idle-Aufruf kann mitten im zweiten
        Listenaufbau landen (ein update_idletasks beim Zeichnen der Vorschau), wenn die Zeilen
        gerade gelöscht, aber noch nicht neu eingefügt sind (FALLSTRICKE #73).
        """
        tree_files = self.app.tree_files
        master = self.app.master_folder
        ziel = os.path.normcase(os.path.abspath(pfad))
        for item in tree_files.get_children(""):
            values = tree_files.item(item, "values")
            if len(values) > 4 and os.path.normcase(os.path.abspath(os.path.join(master, values[4]))) == ziel:
                if tree_files.selection() != (item,):
                    tree_files.selection_set(item)
                    tree_files.see(item)
                return True
        if versuche > 0:
            self.app.root.after(50, self._waehle_dokumentzeile, pfad, versuche - 1)
        return False

    def aktualisiere_textqualitaet(self, pfad):
        """
        Zeile eines Dokuments in der Liste nach einem Neu-Erfassen mit der frischen
        Textqualität versorgen (Nutzerwunsch 11.09.2026: Änderung sofort sichtbar), ohne
        die ganze Liste neu aufzubauen. Tut nichts, wenn die Spalte ausgeblendet ist oder
        das Dokument nicht in der Liste steht. Liefert den angezeigten Wert oder None.
        """
        if "qualitaet" not in list(self.app.tree_files["displaycolumns"]):
            return None
        rel = os.path.normcase(os.path.relpath(pfad, self.app.master_folder))
        for iid in self.app.tree_files.get_children(""):
            werte = self.app.tree_files.item(iid, "values")
            if len(werte) > 4 and os.path.normcase(werte[4]) == rel:
                anzeige = formatiere_textqualitaet(PDFHandler.get_textqualitaet(pfad))
                self.app.tree_files.set(iid, "qualitaet", anzeige)
                return anzeige
        return None

    def on_folder_select(self, event):
        """
        Lädt beim Anklicken eines Ordners dessen PDFs in das Dokumenten-Grid: liest Metadaten
        (Titel/Tags/Datum, mit Fallback auf Dateiname bzw. Änderungsdatum), sortiert absteigend
        nach Datum und färbt Zeilen nach geradem/ungeradem Jahr ein. Respektiert das Such-Schutzschild
        (ignore_next_select, siehe FALLSTRICKE #14) und bricht bei aktiver Suche zugunsten der
        Suchergebnisse ab.
        """
        # --- NEU: Prüfen, ob wir die Ordner-Navigation ignorieren sollen ---
        if getattr(self.app, 'folder_manager', None):
            if getattr(self.app.folder_manager, 'ignore_next_select', False):
                self.app.folder_manager.ignore_next_select = False # Einmal sperren, dann wieder frei
                return # Abbruch: Der Such-Modus hat Vorrang!
            if event is not None and getattr(self.app.folder_manager, '_still', False):
                return  # Nachzügler eines Neuaufbaus (_still_bis_leerlauf)

        # Klick auf einen Ordner, während die Liste Suchergebnisse zeigt: Suche beenden. Nur noch
        # getippter, nicht mit Return abgeschickter Text hält den Ordner nicht auf (Peter 01.11.2026)
        if event is not None and hasattr(self.app, 'search_manager') and self.app.search_manager.is_search_active():
            self.app.search_manager.reset_search()
            return

        items = self.app.tree_folders.selection()
        if not items: return
        
        path = self.app.tree_folders.item(items[0], "values")[0]
        old_selection_path = getattr(self.app, 'current_preview_path', None)
        
        for row in self.app.tree_files.get_children(): self.app.tree_files.delete(row)
        
        file_data_list = []
        global_tag_counts = {}
        qualitaet_sichtbar = "qualitaet" in list(self.app.tree_files["displaycolumns"])
        platzhalter = self.app.config.get(EINSTELLUNG_PLATZHALTER, "")

        # Aktivitätsanzeige: Ordnername + Zähler, damit man auf einem langsamen Rechner
        # sieht, dass die Liste noch gefüllt wird (jede PDF wird einzeln geöffnet)
        ordnername = os.path.basename(path.rstrip("\\/")) or path
        laufende_phase = aktivitaet.phase(_("Lese Ordner „{ordner}\"…").format(ordner=ordnername))
        laufende_phase.__enter__()
        gelesen = 0
        ohne_datum = {}  # Position in file_data_list -> Pfad: PDFs ohne gespeichertes Dokumentdatum
        mails_weg = index_manager.mails_ausgeblendet(self.app) and not ordnername.startswith("0_")
        try:
            dateien = [e for e in os.scandir(path)
                       if e.is_file() and not e.name.startswith('.') and not ist_versteckte_systemdatei(e)]
            # Titel/Tags/Daten aus dem Index, solange die Datei unverändert ist - sonst (und ohne
            # Index) wird das PDF wie früher selbst gelesen
            aus_index = index_manager.metadaten_sicher(
                self.app, [e.path for e in dateien if e.name.lower().endswith(".pdf")],
                lambda n, gesamt: (laufende_phase.melde(f"Lese Ordner „{ordnername}\" ({n} Dateien)…"),
                                   aktivitaet.atme()))
            for entry in dateien:
                gelesen += 1
                if gelesen % 5 == 0 and len(aus_index) < len(dateien):
                    laufende_phase.melde(f"Lese Ordner „{ordnername}\" ({gelesen} Dateien)…")
                    aktivitaet.atme()
                file_date = ""
                titel = ""
                raw_keywords = ""
                sortable_date = "00000000"
                is_untouched = False
                jahr = None
                scan_embedded = ""
                erfasst_roh = ""
                creation_date_raw = ""
                status = ""

                if entry.name.lower().endswith(".pdf"):
                    meta = aus_index.get(entry.path) or PDFHandler.get_metadata(entry.path)
                    if mails_weg and meta.get("KID_Richtung"):
                        continue
                    titel = meta.get("title", "")
                    raw_keywords = meta.get("keywords", "")
                    scan_embedded = meta.get("KID_ScanZeitpunkt", "")
                    erfasst_roh = meta.get("KID_Erfasst", "")
                    status = meta.get("KID_Status", "") or ""
                    creation_date_raw = meta.get("creationDate", "")

                    kid_date = meta.get("KID_DokumentenDatum", "") if meta else ""

                    # Orange: noch nie bearbeitet oder Datum = Platzhalter (titel_datum.zeile_orange)
                    is_untouched = zeile_orange(titel, raw_keywords, kid_date, platzhalter)

                    if kid_date:
                        nums = self.PATTERN_NUMBERS.findall(kid_date)
                        if len(nums) >= 3:
                            if len(nums[0]) == 4:
                                y, m, d = nums[0], nums[1], nums[2]
                            else:
                                d, m, y = nums[0], nums[1], nums[2]
                            file_date = f"{int(d):02d}.{int(m):02d}.{y}"
                            sortable_date = f"{y}{int(m):02d}{int(d):02d}"
                            jahr = int(y)
                        else:
                            file_date = kid_date

                if not file_date:
                    if entry.name.lower().endswith(".pdf"):
                        ohne_datum[len(file_data_list)] = entry.path
                    mtime = os.path.getmtime(entry.path)
                    dt_obj = datetime.datetime.fromtimestamp(mtime)
                    file_date = dt_obj.strftime("%d.%m.%Y")
                    sortable_date = dt_obj.strftime("%Y%m%d")
                    jahr = dt_obj.year

                if sortable_date == "00000000":
                    try:
                        nums = self.PATTERN_NUMBERS.findall(file_date)
                        if len(nums) >= 3:
                            sortable_date = f"{nums[2]}{int(nums[1]):02d}{int(nums[0]):02d}" if len(nums[0]) != 4 else f"{nums[0]}{int(nums[1]):02d}{int(nums[2]):02d}"
                            if jahr is None:
                                jahr = int(nums[0]) if len(nums[0]) == 4 else int(nums[2])
                    except (ValueError, IndexError):
                        sortable_date = "00000000"

                if not titel:
                    titel = entry.name

                splitted_tags = [t.strip() for t in raw_keywords.replace(";", ",").split(",") if t.strip()]
                for tag in splitted_tags:
                    global_tag_counts[tag] = global_tag_counts.get(tag, 0) + 1

                rel_path = os.path.relpath(entry.path, self.app.master_folder)
                scan_zeit = scan_date.format_scan_timestamp(entry.path, creation_date_raw=creation_date_raw, embedded=scan_embedded,
                                                         erfasst=erfasst_roh)
                # Textqualität nur lesen, wenn die Spalte sichtbar ist (ein zweiter
                # PDF-Zugriff je Datei - bei ausgeblendeter Spalte gespart)
                qualitaet = ""
                if qualitaet_sichtbar and entry.name.lower().endswith(".pdf"):
                    qualitaet = formatiere_textqualitaet(PDFHandler.get_textqualitaet(entry.path))
                file_data_list.append((sortable_date, file_date, titel, splitted_tags, entry.name, rel_path, is_untouched, jahr, scan_zeit, qualitaet,
                                       scan_date.erfasst_anzeige(erfasst_roh, scan_zeit), status))
            # Ohne gespeichertes Datum: das aus dem Seitentext vermutete statt des Datei-Datums
            # (Download-/Kopiertag), gemerkt im Index - FALLSTRICKE #86
            vermutet = index_manager.vermutete_daten_sicher(
                self.app, list(ohne_datum.values()),
                lambda n, gesamt: (laufende_phase.melde(f"Lese Dokumentdaten „{ordnername}\" ({n}/{gesamt})…"),
                                   aktivitaet.atme()))
            for i, pfad in ohne_datum.items():
                liste = index_manager.als_listendatum(vermutet.get(pfad))
                if liste:
                    zeile = list(file_data_list[i])
                    zeile[1], zeile[0], zeile[7] = liste
                    file_data_list[i] = tuple(zeile)
        except PermissionError:
            pass
        finally:
            laufende_phase.__exit__(None, None, None)

        file_data_list.sort(key=lambda x: x[0], reverse=True)
        # Grundordnung Datum absteigend; eine gemerkte andere Sortierung folgt nach dem Einfügen (sortiere_nach_wahl)
        UIUtils.set_sort_indicator(self.app.tree_files, "datum", True)

        for (sortable_date, file_date, titel, splitted_tags, name, rel_path, is_untouched, jahr, scan_zeit, qualitaet, erfasst,
             status) in file_data_list:
            if splitted_tags:
                splitted_tags.sort(key=lambda t: global_tag_counts.get(t, 0), reverse=True)
                sorted_tags_str = ", ".join(splitted_tags)
            else:
                sorted_tags_str = "---"

            # Jahr wird direkt bei der Datums-Ermittlung oben mitgeführt (statt später erneut
            # per Regex aus dem formatierten Text zurückgewonnen) - das war zuvor fehleranfällig
            # und ließ Dokumente bei jedem Parse-Fehler stumm auf Blau (row_even) zurückfallen.
            bg_tag = "row_even" if (jahr is None or jahr % 2 == 0) else "row_odd"

            row_tags = (bg_tag, "untouched") if is_untouched else (bg_tag,)

            # Überordner-Spalte: direkter Elternordner der Datei, im Root der Master-Ordnername
            parent_dir = os.path.dirname(rel_path)
            ordner = os.path.basename(parent_dir) if parent_dir else os.path.basename(self.app.master_folder)

            new_item = self.app.tree_files.insert("", "end", values=(file_date, titel, sorted_tags_str, name, rel_path, ordner, scan_zeit, qualitaet, erfasst,
                                                          dokumentstatus.anzeige(status)), tags=row_tags)

            if old_selection_path and os.path.join(self.app.master_folder, rel_path) == old_selection_path:
                self.app.tree_files.selection_set(new_item)
                self.app.tree_files.focus(new_item)

        self.sortiere_nach_wahl()
        if not self.app.tree_files.selection():
            all_items = self.app.tree_files.get_children()
            if all_items:
                first_item = all_items[0]
                self.app.tree_files.selection_set(first_item)
                self.app.tree_files.focus(first_item)
                if hasattr(self.app, 'on_file_select'):
                    self.app.on_file_select(None)
            else:
                # Ordner ohne Dokumente: alles zurücksetzen, Vorschau samt Cache (FALLSTRICKE #43) und auch die
                # Eigenschaften mit „Original-Mail öffnen“: Die standen sonst noch da (FALLSTRICKE #111)
                self.app.leere_dokumentanzeige()
        else:
            if hasattr(self.app, 'on_file_select'):
                self.app.on_file_select(None)

    def merke_sortierung(self, spalte, absteigend):
        """Klick auf einen Spaltenkopf (UIUtils.sort_treeview): die Wahl gilt auch nach dem nächsten Neuaufbau."""
        if [spalte, bool(absteigend)] != list(self.app.config.get(EINSTELLUNG_SORTIERUNG) or []):
            self.app.config.set(EINSTELLUNG_SORTIERUNG, [spalte, bool(absteigend)])

    def sortiere_nach_wahl(self, spalte=None, absteigend=None):
        """Liste nach der gemerkten (oder der übergebenen, dann gemerkten) Sortierung ordnen; die gewählte Zeile bleibt
        gewählt und wird ins Bild gescrollt."""
        baum = self.app.tree_files
        if spalte is None:
            spalte, absteigend = gemerkte_sortierung(self.app.config.get(EINSTELLUNG_SORTIERUNG), baum["columns"])
        if (spalte, absteigend) != STANDARD_SORTIERUNG:      # Datum absteigend hat der Neuaufbau schon
            UIUtils.sort_treeview(baum, spalte, absteigend, self.merke_sortierung)
        else:
            self.merke_sortierung(spalte, absteigend)
        auswahl = baum.selection()
        if auswahl:
            baum.see(auswahl[0])

    def on_tree_click(self, event):
        """Klickt der Nutzer exakt auf das Aufklapp-Dreieck, wird nur der Öffnen/Schließen-Zustand umgeschaltet, ohne die Zeile zu selektieren."""
        # Ein echter Klick auf einen Ordner ist ausdrückliche Navigation: ein noch scharfes
        # Such-Schutzschild (gesetzt beim Klick auf einen Treffer, ohne dass ein automatisches
        # Ordner-Ereignis folgte) darf ihn nicht verschlucken (FALLSTRICKE #74).
        self.ignore_next_select = False
        element = self.app.tree_folders.identify_element(event.x, event.y)
        if element == "Treeitem.indicator":
            item_id = self.app.tree_folders.identify_row(event.y)
            if item_id:
                is_open = self.app.tree_folders.item(item_id, "open")
                self.app.tree_folders.item(item_id, open=not is_open)
                return "break"

    def show_folder_context_menu(self, event):
        """Öffnet das Rechtsklick-Kontextmenü für Ordner; deaktiviert 'Neuer Unterordner'/'Umbenennen' für den Papierkorb-Systemordner.

        Der Rechtsklick wählt den Ordner NICHT aus (Peter 04.12.2026: einen Unterordner anlegen, ohne die Auswahl zu
        verlieren). Der Ordner steht in `kontext_pfad` und ist, solange das Menü offen ist, grau hinterlegt (Tag
        "kontext_ziel")."""
        baum = self.app.tree_folders
        iid = baum.identify_row(event.y)
        if iid:
            values = baum.item(iid, "values")
            self.kontext_pfad = values[0] if values else None
            if values and app_paths.is_trash_path(values[0], self.app.master_folder):
                self.app.folder_context_menu.entryconfig(_("Neuer Unterordner..."), state=tk.DISABLED)
                self.app.folder_context_menu.entryconfig(_("Umbenennen (F2)"), state=tk.DISABLED)
                self.app.folder_context_menu.entryconfig(_("Zusammenführen mit…"), state=tk.DISABLED)
                self.app.folder_context_menu.entryconfig(ordner_tags_fenster.MENUE_ORDNER_TAGS, state=tk.DISABLED)
            else:
                self.app.folder_context_menu.entryconfig(_("Neuer Unterordner..."), state=tk.NORMAL)
                self.app.folder_context_menu.entryconfig(_("Umbenennen (F2)"), state=tk.NORMAL)
                self.app.folder_context_menu.entryconfig(_("Zusammenführen mit…"), state=tk.NORMAL)
                self.app.folder_context_menu.entryconfig(ordner_tags_fenster.MENUE_ORDNER_TAGS, state=tk.NORMAL)

            self.app.folder_context_menu.entryconfig(
                MENUE_ORDNER_LOESCHEN, state=tk.NORMAL if values and ordner_loeschbar(values[0], self.app.master_folder)
                else tk.DISABLED)
            baum.item(iid, tags=self._tags(iid) + ("kontext_ziel",))
            try:
                self.app.folder_context_menu.tk_popup(event.x_root, event.y_root)
            finally:
                self.app.folder_context_menu.grab_release()
                # Ein Befehl kann den Baum inzwischen neu aufgebaut haben: nur das eigene Tag wieder abnehmen
                if baum.exists(iid):
                    baum.item(iid, tags=tuple(t for t in self._tags(iid) if t != "kontext_ziel"))

    def _tags(self, iid):
        tags = self.app.tree_folders.item(iid, "tags")
        return (tags,) if isinstance(tags, str) else tuple(tags or ())   # einzelnes Tag kommt als nackter String

    def _neu_aufbauen_mit_auswahl(self, umbenannt=None):
        """Ordnerbaum neu aufbauen und den markierten Ordner wieder markieren (Peter 04.12.2026: nach „Neuer
        Unterordner“ war nichts mehr markiert - Verschieben und Watchdog ließen die Dokumentenliste dann stehen, weil
        sie den Ordner über die Markierung finden). Die Liste wird nur neu geladen, wenn `umbenannt` = (alt, neu) den
        markierten Ordner selbst oder einen darüber betrifft - dann stimmen ihre Pfade nicht mehr."""
        baum = self.app.tree_folders
        auswahl = baum.selection()
        werte = baum.item(auswahl[0], "values") if auswahl else ()
        markiert = werte[0] if werte else None
        laden = False
        if markiert and umbenannt:
            alt, neu = (os.path.normcase(os.path.normpath(p)) for p in umbenannt)
            vergleich = os.path.normcase(os.path.normpath(markiert))
            if vergleich == alt or vergleich.startswith(alt + os.sep):
                markiert, laden = umbenannt[1] + os.path.normpath(markiert)[len(os.path.normpath(umbenannt[0])):], True
        self.refresh_folder_tree()
        if markiert:
            self._select_and_open_path(markiert, laden=laden)

    def _ordner_pfad(self, pfad=None):
        """Pfad für einen Ordner-Befehl: der übergebene (aus dem Rechtsklick), sonst der markierte Ordner (F2)."""
        if pfad:
            return pfad
        selected = self.app.tree_folders.selection()
        values = self.app.tree_folders.item(selected[0], "values") if selected else ()
        return values[0] if values else None

    def create_new_folder(self, pfad=None):
        parent_path = self._ordner_pfad(pfad)
        if not parent_path: return

        new_name = UIUtils.ask_string(_("Neuer Ordner"), _("Name des neuen Ordners:"), parent=self.app.root)
        if new_name:
            new_name = "".join(c for c in new_name if c not in r'\/:*?"<>|')
            new_path = os.path.join(parent_path, new_name)
            
            try:
                os.makedirs(new_path, exist_ok=True)
                self._neu_aufbauen_mit_auswahl()
                self.app.logger.info(f"Neuer Ordner erstellt: {new_path}")
            except Exception as e:
                messagebox.showerror(_("Fehler"), _("Konnte Ordner nicht erstellen:") + f"\n{e}")

    def rename_folder(self, pfad=None):
        """Benennt den ausgewählten Ordner um; schützt den Hauptordner und den Papierkorb-Systemordner explizit vor Umbenennung."""
        old_path = self._ordner_pfad(pfad)
        if not old_path: return

        if old_path == self.app.master_folder or app_paths.is_trash_path(old_path, self.app.master_folder):
            messagebox.showwarning(_("Hinweis"), _("Dieser System- oder Basisordner kann nicht umbenannt werden."))
            return

        old_name = os.path.basename(old_path)
        parent_path = os.path.dirname(old_path)
        
        new_name = UIUtils.ask_string(_("Ordner umbenennen"), _("Neuer Name für '{name}':").format(name=old_name),
                                      initialvalue=old_name, parent=self.app.root)
        if new_name and new_name != old_name:
            new_name = "".join(c for c in new_name if c not in r'\/:*?"<>|')
            new_path = os.path.join(parent_path, new_name)
            
            if os.path.exists(new_path):
                messagebox.showerror(_("Fehler"), _("Ein Ordner mit diesem Namen existiert bereits."))
                return
                
            try:
                self.app.is_moving = True
                os.rename(old_path, new_path)
                ordner_tags.ordner_umbenannt(self.app.master_folder, old_path, new_path)   # Regeln wandern mit
                self._neu_aufbauen_mit_auswahl(umbenannt=(old_path, new_path))
                self.app.logger.info(f"Ordner umbenannt: {old_path} -> {new_path}")
            except Exception as e:
                messagebox.showerror(_("Fehler"), _("Konnte Ordner nicht umbenennen. Ist noch eine Datei darin "
                                                    "geöffnet?") + f"\n{e}")
            finally:
                self.app.is_moving = False

    def ordner_tags_bearbeiten(self, pfad=None):
        """Rechtsklick „Ordner-Tags…“: Tags für neue Post in diesem Ordner (ordner_tags_fenster)."""
        ordner = self._ordner_pfad(pfad)
        if ordner:
            ordner_tags_fenster.oeffne(self.app, ordner)

    def merge_folder(self, pfad=None):
        """
        Rechtsklick "Zusammenführen mit…" (Nutzerwunsch 03.09.2026): bestehenden
        Ordner-Wildwuchs direkt im Baum aufräumen. Alle Dateien des gewählten Ordners
        wandern in einen vorhandenen Ziel-Ordner, der leere Ordner verschwindet, und
        die Zuordnung wird als Absender-Alias gemerkt (dieselbe Mechanik wie der
        Zielordner-Klick in der Ablage-Vorschau) - künftige Dokumente dieses Absenders
        landen damit gleich im Ziel-Ordner.
        """
        # Bewusster Griff ins Tool-Modul: die Ordner-Auswahl mit Tipp-Filter wohnt beim
        # Vorschau-Tool und soll nur einmal existieren (kein Import-Ringschluss).
        from tools.auto_filer import ZielordnerDialog

        quelle_abs = self._ordner_pfad(pfad)
        if not quelle_abs:
            return
        master = self.app.master_folder
        name = os.path.basename(quelle_abs)
        if quelle_abs == master or app_paths.is_trash_path(quelle_abs, master):
            messagebox.showwarning(_("Hinweis"), _("Dieser System- oder Basisordner kann nicht zusammengeführt "
                                                   "werden."))
            return
        try:
            eintraege = sorted(os.listdir(quelle_abs))
        except OSError as e:
            messagebox.showerror(_("Zusammenführen"), _("Ordner nicht lesbar:") + f"\n{e}")
            return
        if any(os.path.isdir(os.path.join(quelle_abs, e)) for e in eintraege):
            messagebox.showwarning(
                _("Zusammenführen"),
                _("'{name}' enthält Unterordner und wird deshalb nicht angefasst.\n"
                  "Bitte zuerst die Unterordner auflösen oder einzeln zusammenführen.").format(name=name))
            return

        quelle_rel = os.path.relpath(quelle_abs, master)
        ordnerliste = [o for o in auto_pilot.sammle_ordnerliste(master) if o != quelle_rel]
        dialog = ZielordnerDialog(
            self.app.root, ordnerliste, "", name, mit_reichweite=False,
            ueberschrift=_("'{name}' zusammenführen mit welchem vorhandenen Ordner?").format(name=name))
        self.app.root.wait_window(dialog)
        ziel_rel = dialog.ergebnis
        if not ziel_rel or ziel_rel == quelle_rel:
            return
        ziel_abs = os.path.join(master, ziel_rel)
        if not os.path.isdir(ziel_abs):
            # Zusammenführen heißt: in einen VORHANDENEN Ordner - für neue Namen gibt es "Umbenennen"
            messagebox.showwarning(_("Zusammenführen"), _("'{ordner}' ist kein vorhandener Ordner.").format(
                ordner=ziel_rel))
            return
        if not bestaetigung.frage(
                _("Zusammenführen"),
                n_("Eine Datei aus '{name}' nach '{ziel}' verschieben und den leeren Ordner löschen?",
                   "{n} Dateien aus '{name}' nach '{ziel}' verschieben und den leeren Ordner löschen?",
                   len(eintraege)).format(n=len(eintraege), name=name, ziel=ziel_rel) + "\n\n"
                + _("'{name}' wird zusätzlich als Zuordnung gemerkt (einsehbar in der Ablage-Vorschau unter "
                    "'Gemerkte Zuordnungen…').").format(name=name)):
            return

        self.app.is_moving = True
        fehler = 0
        try:
            for datei in eintraege:
                q = os.path.join(quelle_abs, datei)
                z = auto_pilot._naechster_freier_pfad(os.path.join(ziel_abs, datei))
                try:
                    self.app.file_ops._verschiebe_ohne_duplikat(q, z)
                    if hasattr(self.app, "tool_manager"):
                        self.app.tool_manager.notify_file_moved(q, z)
                except OSError as e:
                    fehler += 1
                    self.app.logger.error(f"Zusammenführen: {q} -> {z} fehlgeschlagen: {e}")
            try:
                os.rmdir(quelle_abs)   # klappt nur, wenn wirklich leer - sonst bleibt er stehen
            except OSError:
                pass
        finally:
            self.app.is_moving = False

        try:
            ordner_aliase.speichere_alias(master, name, ziel_rel)
        except OSError as e:
            messagebox.showwarning(_("Zusammenführen"),
                                   _("Dateien sind verschoben, aber die Zuordnung konnte nicht gemerkt werden:")
                                   + f"\n{e}")
        self.refresh_folder_tree()
        self._select_and_open_path(ziel_abs)
        self.app.logger.info(f"Ordner zusammengeführt: {quelle_rel} -> {ziel_rel} ({len(eintraege) - fehler} Datei(en))")
        if fehler:
            messagebox.showwarning(_("Zusammenführen"),
                                   n_("Eine Datei konnte nicht verschoben werden (siehe Log) - '{name}' bleibt "
                                      "deshalb bestehen.",
                                      "{n} Dateien konnten nicht verschoben werden (siehe Log) - '{name}' bleibt "
                                      "deshalb bestehen.", fehler).format(n=fehler, name=name))

    def loesche_leeren_ordner(self, pfad=None):
        """Rechtsklick „Löschen (nur wenn leer)“ (Peter 08.12.2026: ein unnützer Ordner nach falscher Ablage). Ohne
        Rückfrage - ein leerer Ordner ist mit „Neuer Unterordner“ sofort wieder da; `os.rmdir` entfernt ohnehin nur
        leere Ordner. Aliase und Ordner-Tags, die auf ihn zeigen, gehen mit."""
        ordner = self._ordner_pfad(pfad)
        master = self.app.master_folder
        if not ordner or not ordner_loeschbar(ordner, master):
            messagebox.showwarning(_("Ordner löschen"), _("Gelöscht werden nur leere Ordner - nicht die Sammlung "
                                                          "selbst, 0_Posteingang, 0_Unsicher oder der Papierkorb."))
            return
        rel = os.path.relpath(ordner, master)
        self.app.is_moving = True
        try:
            for name in os.listdir(ordner):
                if name.lower() not in _WINDOWS_REST:  # nie etwas anderes - kam inzwischen etwas dazu, scheitert rmdir
                    continue
                datei = os.path.join(ordner, name)
                os.chmod(datei, stat.S_IWRITE)         # der Explorer setzt sie gern schreibgeschützt
                os.remove(datei)
            os.rmdir(ordner)
        except OSError as e:
            messagebox.showerror(_("Ordner löschen"), _("Konnte den Ordner nicht löschen:") + f"\n{e}")
            return
        finally:
            self.app.is_moving = False
        try:
            aliase = ordner_aliase.loesche_aliase_auf_ordner(master, rel)
        except OSError as e:
            aliase = 0
            self.app.logger.warning(f"Ordner gelöscht, Zuordnungen nicht bereinigt: {e}")
        ordner_tags.ordner_geloescht(master, ordner)
        self.app.logger.info(f"Leeren Ordner gelöscht: {rel}" + (f" ({aliase} Zuordnung(en) entfernt)" if aliase else ""))
        # War er markiert (oder lag die Markierung darunter), wird der übergeordnete Ordner markiert
        auswahl = self.app.tree_folders.selection()
        werte = self.app.tree_folders.item(auswahl[0], "values") if auswahl else ()
        if werte and app_paths.pfad_schluessel(werte[0]) == app_paths.pfad_schluessel(ordner):
            self.refresh_folder_tree()
            self._select_and_open_path(os.path.dirname(ordner))
        else:
            self._neu_aufbauen_mit_auswahl()
        aktivitaet.erledigt(_("Ordner „{name}“ gelöscht").format(name=os.path.basename(ordner)))

    def open_folder_in_explorer(self, pfad=None):
        path = self._ordner_pfad(pfad)
        if path and os.path.exists(path):
            if platform.system() == "Windows":
                os.startfile(path)
            elif platform.system() == "Darwin":
                subprocess.call(["open", path])
            else:
                subprocess.call(["xdg-open", path])

    def expand_all_folders(self):
        self._set_tree_state(self.app.tree_folders.get_children(), True)

    def collapse_all_folders(self):
        self._set_tree_state(self.app.tree_folders.get_children(), False)

    def _set_tree_state(self, items, open_state):
        for item in items:
            self.app.tree_folders.item(item, open=open_state)
            self._set_tree_state(self.app.tree_folders.get_children(item), open_state)