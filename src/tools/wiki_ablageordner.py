"""
Wiki-Bereich „Ablageordner“ (KONZEPT_ORDNER_STECKBRIEF.md Schritt 3, 15.11.2026): zeigt je Ablageordner seinen
Steckbrief - die Nummern, IBANs und Adressen, die in mindestens zwei seiner Dokumente und fast nur dort stehen
(ordner_steckbrief.py). Trägt ein neues Dokument dieselben Merkmale, schlägt die Vollautomatik diesen Ordner vor.

Links die Ordner mit Merkmalen (Suchfeld), rechts die Merkmale des gewählten Ordners mit der Zahl seiner Dokumente,
darunter die Belege des gewählten Merkmals (Doppelklick zeigt das Dokument im Hauptfenster). „Ausschließen“ verwirft
ein Merkmal für diesen Ordner - gespeichert im Wiki (wissen.merkmal_ausschliessen), Vollautomatik und Ablage-Vorschau
beachten es ab ihrer nächsten Runde; „Wieder zulassen“ nimmt das zurück. Ein Klick auf einen Beleg zeigt das Dokument im
Hauptfenster und markiert dort das Merkmal hellgrün (preview_manager.markiere_merkmal, Einschub B, 27.11.2026); die
Markierung zieht mit, wenn man ein anderes Merkmal desselben Dokuments wählt, und verschwindet mit dem Fenster.

Der Steckbrief wird beim Öffnen aus dem Volltext-Index berechnet (Hintergrund-Thread: beim ersten Mal liest der
Abgleich den Text der ganzen Sammlung), gespeichert wird nur der Ausschluss. Geöffnet aus dem Wiki-Fenster
(„Ablageordner…“), nicht modal. Ins Protokoll nur Zahlen, nie Merkmale oder Ordner.
"""
import os
import threading
import tkinter as tk
import tkinter.messagebox as mb
from tkinter import ttk

import ablage_gedaechtnis
import aktivitaet
import auto_pilot
import ordner_steckbrief
from ui_utils import Tooltip, UIUtils
from sprache import _

NUR_ANZEIGE_TEXT = _("nur Anzeige")


def ordner_zeilen(steckbriefe, suche=""):
    """[(Ordner, geltende Merkmale, ausgeschlossene)] - nur Ordner mit Merkmalen, das Suchwort im Ordnernamen. Felder,
    die nur angezeigt werden (Name, Domain, Steuer-ID), zählen hier nicht mit. Testbar ohne Tk."""
    suche = (suche or "").casefold().strip()
    zeilen = []
    for ordner in steckbriefe.ordner():
        if suche and suche not in ordner.casefold():
            continue
        merkmale = [m for m in steckbriefe.von_ordner(ordner) if m[0] not in ordner_steckbrief.NUR_ANZEIGE]
        aus = sum(1 for m in merkmale if m[3])
        zeilen.append((ordner, len(merkmale) - aus, aus))
    return zeilen


def merkmal_zeilen(steckbriefe, ordner):
    """[(Rubrik A/B/C, Art, Wert, Dokumente, Zustand-Text, ausgeschlossen)] für die rechte Liste, nach Rubrik sortiert
    (KONZEPT „Felder“ Schritt 2)."""
    zeilen = []
    for art, wert, n, aus in steckbriefe.von_ordner(ordner):
        zustand = (NUR_ANZEIGE_TEXT if art in ordner_steckbrief.NUR_ANZEIGE else _("ausgeschlossen") if aus
                   else _("zählt"))
        zeilen.append((ordner_steckbrief.rubrik(art), art, wert, n, zustand, aus))
    return zeilen


def absender_namen(ablagen):
    """{rel_pfad: Absender} aus den gespeicherten Absendern (IndexManager.ablage_absender), gleiche Absender
    (ablage_gedaechtnis.schluessel: „Muster GmbH“ = „Muster“) in ihrer häufigsten Schreibweise."""
    je_schluessel = {}
    for _rel, absender in ablagen:
        k = ablage_gedaechtnis.schluessel(absender)
        if k:
            je_schluessel.setdefault(k, {}).setdefault(" ".join(absender.split()), 0)
            je_schluessel[k][" ".join(absender.split())] += 1
    schreibweise = {k: max(sorted(z), key=z.get) for k, z in je_schluessel.items()}
    return {rel: schreibweise[ablage_gedaechtnis.schluessel(a)] for rel, a in ablagen
            if ablage_gedaechtnis.schluessel(a)}


def beleg_in_vorschau(belege, master, aktueller_pfad):
    """Der Pfad des Belegs, den die Vorschau gerade zeigt, oder None. :param belege: rel_pfade (ordner_steckbrief.belege)"""
    if not aktueller_pfad:
        return None
    gesucht = os.path.normcase(os.path.abspath(aktueller_pfad))
    return next((aktueller_pfad for rel in belege
                 if os.path.normcase(os.path.abspath(os.path.join(master, rel))) == gesucht), None)


def lade_ansicht(app, wissen_db):
    """Steckbriefe samt Belegen der aktuellen Sammlung (aus jedem Thread). :return: (Steckbriefe, Dokumente)"""
    master = app.master_folder
    ziele = auto_pilot.ordner_fuer_zweitmeinung(auto_pilot.sammle_ordnerliste(master))
    index = getattr(app, "index_manager", None)
    ablagen = index.ablage_texte() if index is not None else []
    namen = absender_namen(index.ablage_absender()) if index is not None else {}
    return ordner_steckbrief.ansicht(ablagen, ziele, ausgeschlossen=wissen_db.ausgeschlossene_merkmale(), namen=namen)


class AblageordnerFenster(tk.Toplevel):
    def __init__(self, wiki):
        super().__init__(wiki)
        self.withdraw()                                   # erst aufbauen, dann zeigen (FALLSTRICKE #90)
        UIUtils.werkzeugfenster(self, wiki)
        self.app = wiki.app
        self.wissen = wiki.wissen
        self.title(_("Ablageordner"))
        self.steckbriefe = None
        self.dokumente = {}
        self._ordner = []                                 # Zeile i links = _ordner[i]
        self._merkmale = []                               # Zeile i rechts = _merkmale[i]
        self._belege = []                                 # Zeile i unten = _belege[i] (rel_pfad)
        self._baue()
        self.protocol("WM_DELETE_WINDOW", self.destroy)
        self.bind("<Escape>", lambda _e: self.destroy())
        self.update_idletasks()
        UIUtils.position_near_mouse(self, UIUtils.px(self, 900), UIUtils.px(self, 620))
        self.deiconify()
        self._lade()

    # ---------------------------------------------------------------- Aufbau
    def _baue(self):
        rand = UIUtils.px(self, 10)
        ttk.Label(self, wraplength=UIUtils.px(self, 860), justify=tk.LEFT, text=(
            _("Der Steckbrief eines Ordners: was in mindestens zwei seiner Dokumente und fast nur dort steht - wer "
            "schreibt (Absender), was mich mit ihm verbindet (Beziehung: Kunden-, Vertragsnummer …) und worum es "
            "geht (Gegenstand). Trägt ein neues Dokument dieselben Merkmale, schlägt die Vollautomatik diesen Ordner "
            "vor; grau: „nur Anzeige“ (Name, Domain, Steuer-ID) zählt dabei nie. Gehört ein Merkmal nicht zum "
            "Ordner, etwa weil es auch in anderen Ordnern gilt: ausschließen."))
        ).pack(fill=tk.X, padx=rand, pady=(rand, 4))

        unten = ttk.Frame(self)                           # Knopfleiste VOR dem dehnbaren Inhalt mit side=BOTTOM
        unten.pack(side=tk.BOTTOM, fill=tk.X, padx=rand, pady=(4, rand))
        ttk.Button(unten, text=_("Schließen"), command=self.destroy).pack(side=tk.RIGHT)
        self.status = ttk.Label(unten, foreground="gray40")
        self.status.pack(side=tk.LEFT)

        teiler = ttk.PanedWindow(self, orient=tk.HORIZONTAL)
        teiler.pack(fill=tk.BOTH, expand=True, padx=rand, pady=(4, 0))
        links = ttk.Frame(teiler)
        rechts = ttk.Frame(teiler)
        teiler.add(links, weight=2)
        teiler.add(rechts, weight=3)

        self.var_suche = tk.StringVar()
        suche = ttk.Entry(links, textvariable=self.var_suche)
        suche.pack(fill=tk.X, pady=(0, 4))
        Tooltip(suche, _("Ordner nach ihrem Namen filtern"))
        self.var_suche.trace_add("write", lambda *_args: self._fuelle_ordner())
        self.tree_ordner = ttk.Treeview(links, columns=("ordner", "anzahl"), show="headings", selectmode="browse")
        self.tree_ordner.heading("ordner", text=_("Ordner"), anchor="w")
        self.tree_ordner.heading("anzahl", text=_("Merkmale"), anchor="e")
        self.tree_ordner.column("ordner", width=UIUtils.px(self, 260), anchor="w")
        self.tree_ordner.column("anzahl", width=UIUtils.px(self, 80), anchor="e", stretch=False)
        self.tree_ordner.pack(fill=tk.BOTH, expand=True)
        self.tree_ordner.bind("<<TreeviewSelect>>", lambda _e: self._ordner_gewaehlt())

        innen = ttk.Frame(rechts)
        innen.pack(fill=tk.BOTH, expand=True, padx=(rand, 0))
        rahmen_belege = ttk.Frame(innen)                  # Belege unten, die Merkmale bekommen den Rest
        rahmen_belege.pack(side=tk.BOTTOM, fill=tk.X, pady=(8, 0))
        ttk.Label(rahmen_belege, text=_("Belege (Dokumente des Ordners mit diesem Merkmal)")).pack(anchor="w")
        self.tree_belege = ttk.Treeview(rahmen_belege, show="tree", height=6, selectmode="browse")
        self.tree_belege.pack(fill=tk.X, pady=(4, 0))
        self.tree_belege.bind("<<TreeviewSelect>>", lambda _e: self._beleg_zeigen())
        Tooltip(self.tree_belege, _("Ein Klick zeigt das Dokument im Hauptfenster und markiert dort das Merkmal (grün)"))

        kopf = ttk.Frame(innen)
        kopf.pack(fill=tk.X)
        self.lbl_ordner = ttk.Label(kopf, font=("", UIUtils.schriftgroesse(self, 1), "bold"))
        self.lbl_ordner.pack(side=tk.LEFT)
        self.btn_umschalten = ttk.Button(kopf, text=_("Ausschließen"), command=self._umschalten, state=tk.DISABLED)
        self.btn_umschalten.pack(side=tk.RIGHT)
        Tooltip(self.btn_umschalten, _("Das Merkmal zählt für diesen Ordner nicht mehr - Vollautomatik und "
                                     "Ablage-Vorschau beachten das ab ihrer nächsten Runde. Rückgängig mit "
                                     "„Wieder zulassen“."))
        spalten = (("art", _("Art"), 150), ("wert", _("Merkmal"), 220), ("n", _("Dokumente"), 80), ("zustand", "", 100))
        # Rubriken als aufgeklappte Elternzeilen (Absender, Beziehung, Gegenstand), die Merkmale darunter
        self.tree_merkmale = ttk.Treeview(innen, columns=[s[0] for s in spalten], show="tree headings",
                                          selectmode="browse")
        self.tree_merkmale.column("#0", width=UIUtils.px(self, 18), minwidth=UIUtils.px(self, 18), stretch=False)
        for spalte, text, breite in spalten:
            self.tree_merkmale.heading(spalte, text=text, anchor="e" if spalte == "n" else "w")
            self.tree_merkmale.column(spalte, width=UIUtils.px(self, breite), anchor="e" if spalte == "n" else "w",
                                      stretch=spalte == "wert")
        self.tree_merkmale.tag_configure("aus", foreground="gray50")
        self.tree_merkmale.tag_configure("rubrik", font=("", UIUtils.schriftgroesse(self, 0), "bold"))
        self.tree_merkmale.pack(fill=tk.BOTH, expand=True, pady=(4, 0))
        self.tree_merkmale.bind("<<TreeviewSelect>>", lambda _e: self._merkmal_gewaehlt())

    # ---------------------------------------------------------------- Laden (Hintergrund)
    def _lade(self):
        self.status.config(text=_("Lese den Volltext der Sammlung…"))

        def arbeit():
            try:
                with aktivitaet.phase(_("Wiki: Steckbriefe der Ablageordner…")):
                    ergebnis = lade_ansicht(self.app, self.wissen)
                fehler = None
            except Exception as e:                        # noqa: BLE001 - im Fenster sagen statt still leer
                ergebnis, fehler = None, type(e).__name__
            try:
                self.after(0, self._geladen, ergebnis, fehler)
            except (tk.TclError, RuntimeError):           # Fenster schon zu
                pass
        threading.Thread(target=arbeit, daemon=True).start()

    def _geladen(self, ergebnis, fehler):
        if not self.winfo_exists():
            return
        if fehler:
            self.status.config(text=_("Steckbriefe nicht lesbar ({fehler}).").format(fehler=fehler))
            self._log(f"Wiki: Steckbriefe nicht lesbar ({fehler})", "warning")
            return
        self.steckbriefe, self.dokumente = ergebnis
        self._fuelle_ordner()
        n_dokumente = sum(len(d) for d in self.dokumente.values())
        self.status.config(text=_("{ordner} Ordner mit Merkmalen, gezählt aus {dokumente} Dokumenten mit Text.").format(
            ordner=len(self._ordner), dokumente=n_dokumente))
        self._log(f"Wiki: Ablageordner geöffnet ({len(self._ordner)} Ordner mit Merkmalen)")

    # ---------------------------------------------------------------- Listen
    def _fuelle_ordner(self):
        if self.steckbriefe is None:
            return
        zeilen = ordner_zeilen(self.steckbriefe, self.var_suche.get())
        self._ordner = [z[0] for z in zeilen]
        self.tree_ordner.delete(*self.tree_ordner.get_children())
        for i, (ordner, gilt, aus) in enumerate(zeilen):
            self.tree_ordner.insert("", tk.END, iid=str(i), values=(ordner, _("{gilt} (+{aus} aus)").format(gilt=gilt, aus=aus) if aus else str(gilt)))
        self._zeige_ordner(None)

    def _gewaehlter_ordner(self):
        auswahl = self.tree_ordner.selection()
        return self._ordner[int(auswahl[0])] if auswahl else None

    def _ordner_gewaehlt(self):
        self._zeige_ordner(self._gewaehlter_ordner())

    def _zeige_ordner(self, ordner, waehle_merkmal=None):
        self.lbl_ordner.config(text=ordner or "")
        self.tree_merkmale.delete(*self.tree_merkmale.get_children())
        self._merkmale = []
        if ordner:
            zeilen = merkmal_zeilen(self.steckbriefe, ordner)
            for kuerzel, titel, frage in ordner_steckbrief.RUBRIKEN:
                if any(z[0] == kuerzel for z in zeilen):
                    self.tree_merkmale.insert("", tk.END, iid="rubrik_" + kuerzel, open=True, tags=("rubrik",),
                                              values=(titel, frage, "", ""))
            for i, (kuerzel, art, wert, n, zustand, aus) in enumerate(zeilen):
                self._merkmale.append((art, wert, aus, zustand == NUR_ANZEIGE_TEXT))
                self.tree_merkmale.insert("rubrik_" + kuerzel, tk.END, iid=str(i), values=(art, wert, n, zustand),
                                          tags=("aus",) if aus or zustand == NUR_ANZEIGE_TEXT else ())
                if waehle_merkmal == (art, wert):
                    self.tree_merkmale.selection_set(str(i))
        self._merkmal_gewaehlt()

    def _gewaehltes_merkmal(self):
        """(Art, Wert, ausgeschlossen) wie in ordner_steckbrief, oder None - auch bei einer Rubrik-Zeile."""
        auswahl = self.tree_merkmale.selection()
        if not auswahl or not auswahl[0].isdigit():
            return None
        art, wert, aus, _nur_anzeige = self._merkmale[int(auswahl[0])]
        return art, wert, aus

    def _nur_anzeige(self):
        auswahl = self.tree_merkmale.selection()
        return bool(auswahl and auswahl[0].isdigit() and self._merkmale[int(auswahl[0])][3])

    def _merkmal_gewaehlt(self):
        merkmal = self._gewaehltes_merkmal()
        ordner = self._gewaehlter_ordner()
        self.tree_belege.delete(*self.tree_belege.get_children())
        self._belege = []
        if not merkmal or not ordner:
            self.btn_umschalten.config(state=tk.DISABLED, text=_("Ausschließen"))
            self._markierung_nachziehen(None)
            return
        art, wert, aus = merkmal
        # „nur Anzeige“ stimmt ohnehin nie ab - nichts auszuschließen
        self.btn_umschalten.config(state=tk.DISABLED if self.wissen.nur_lesen or self._nur_anzeige() else tk.NORMAL,
                                   text=_("Wieder zulassen") if aus else _("Ausschließen"))   # nur_lesen: Schritt 5b
        self._belege = ordner_steckbrief.belege(self.dokumente, ordner, art, wert)
        for i, rel in enumerate(self._belege):
            self.tree_belege.insert("", tk.END, iid=str(i), text=os.path.basename(rel))
        self._markierung_nachziehen(merkmal)

    # ---------------------------------------------------------------- Aktionen
    def _umschalten(self):
        merkmal, ordner = self._gewaehltes_merkmal(), self._gewaehlter_ordner()
        if not merkmal or not ordner:
            return
        art, wert, aus = merkmal
        try:
            if aus:
                self.wissen.merkmal_zulassen(ordner, art, wert)
                self.steckbriefe.lasse_zu(ordner, art, wert)
            else:
                self.wissen.merkmal_ausschliessen(ordner, art, wert)
                self.steckbriefe.schliesse_aus(ordner, art, wert)
        except Exception as e:                            # noqa: BLE001 - Datei gesperrt o.ä.: sagen, nichts ändern
            mb.showerror(_("Ablageordner"), _("Konnte das Wiki nicht speichern ({fehler}).").format(
                fehler=type(e).__name__), parent=self)
            return
        self._log("Wiki: Steckbrief-Merkmal " + ("wieder zugelassen" if aus else "ausgeschlossen"))
        # Nur die Zahl links nachziehen: die Liste neu zu füllen löste ein spätes <<TreeviewSelect>> aus, das die
        # Auswahl rechts wieder verwürfe
        zeile = next((z for z in ordner_zeilen(self.steckbriefe) if z[0] == ordner), None)
        auswahl = self.tree_ordner.selection()
        if zeile and auswahl:
            self.tree_ordner.set(auswahl[0], "anzahl", _("{gilt} (+{aus} aus)").format(gilt=zeile[1], aus=zeile[2])
                                 if zeile[2] else str(zeile[1]))
        self._zeige_ordner(ordner, waehle_merkmal=(art, wert))

    def destroy(self):
        self._markiere()                                  # Fenster zu: die Markierung im Hauptfenster verschwindet
        super().destroy()

    def _vorschau(self):
        return getattr(self.app, "preview_manager", None)

    def _markiere(self, pfad=None, merkmal=None):
        """Merkmal im Dokument der Vorschau markieren (Einschub B, Idee Peter 26.11.2026); ohne Argumente: aufheben."""
        vorschau = self._vorschau()
        if vorschau is not None and hasattr(vorschau, "markiere_merkmal"):
            if pfad and merkmal:
                vorschau.markiere_merkmal(pfad, merkmal[0], merkmal[1])
            else:
                vorschau.markiere_merkmal()

    def _markierung_nachziehen(self, merkmal):
        """Anderes Merkmal gewählt: Zeigt die Vorschau gerade einen seiner Belege, dort markieren, sonst aufheben."""
        aktuell = getattr(self.app, "current_preview_path", None)
        master = getattr(self.app, "master_folder", None) or ""
        treffer = beleg_in_vorschau(self._belege, master, aktuell) if merkmal else None
        self._markiere(treffer, merkmal if treffer else None)

    def _beleg_zeigen(self):
        auswahl = self.tree_belege.selection()
        merkmal = self._gewaehltes_merkmal()
        if not auswahl or not merkmal:
            return
        pfad = os.path.join(self.app.master_folder, self._belege[int(auswahl[0])])
        self._markiere(pfad, merkmal)                     # vor dem Anzeigen: das erste Zeichnen markiert schon
        folder_manager = getattr(self.app, "folder_manager", None)
        if folder_manager is None or not folder_manager.zeige_dokument(pfad):
            mb.showinfo(_("Ablageordner"), _("Das Dokument ist in der Sammlung nicht (mehr) zu finden."), parent=self)

    def _log(self, text, stufe="info"):
        """Nur Zahlen, nie Merkmale oder Ordner (Datenschutz)."""
        logger = getattr(self.app, "logger", None)
        if logger is not None:
            getattr(logger, stufe)(text)
