"""
Fenster „Ordner-Tags…“ (Rechtsklick auf einen Ordner; Etappe 17 Schritt 3, KONZEPT_TAGS_FUER_VIELE Teil B Bauschritt 2):
Peter legt fest, welche Tags jedes Dokument bekommt, das die Vollautomatik in diesen Ordner oder einen Unterordner
ablegt. Tags der Elternordner stehen grau darüber, Vorschläge (Tags, die fast alle Dokumente hier schon tragen) lassen
sich anhaken. „Speichern und anwenden“ schreibt die Tags auch in die Dokumente, die schon im Ordner liegen.

Regeln und Rechnung stehen GUI-frei in `ordner_tags`; geschrieben wird je Dokument über PDFHandler.save_metadata wie
bei der Mehrfach-Vergabe im Tag-Baum (save_manager.ergaenze_tags_fuer_auswahl) - Titel und übrige Tags bleiben.
"""
import os
import tkinter as tk
from tkinter import messagebox, ttk

import aktivitaet
import app_paths
import ordner_tags
from pdf_handler import PDFHandler
from tag_autocomplete import TagAutocomplete
from ui_utils import UIUtils
from sprache import _, n_

MENUE_ORDNER_TAGS = _("Ordner-Tags…")


def _tag_liste(text):
    return [t.strip() for t in str(text or "").replace(";", ",").split(",") if t.strip() and t.strip() != "---"]


def dokumente_im_ordner(app, ordner_abs):
    """[(Pfad relativ zur Sammlung, Tags)] aller Dokumente im Ordner und seinen Unterordnern - aus dem Index, sonst
    von der Platte (search_manager._iter_documents), ohne Papierkorb."""
    master = app.master_folder
    rel = os.path.relpath(ordner_abs, master)
    # Mit Trenner vergleichen: „Versicherung“ darf „Versicherungsmakler“ nicht mitnehmen (pfad_schluessel kürzt ihn)
    praefix = "" if rel == "." else app_paths.pfad_schluessel(rel) + "/"
    aus = []
    for doc in app.search_manager._iter_documents(master):
        if praefix and not app_paths.pfad_schluessel(doc["rel_path"]).startswith(praefix):
            continue
        if app_paths.is_trash_path(doc["rel_path"], master):
            continue
        aus.append((doc["rel_path"], _tag_liste(doc.get("keywords", ""))))
    return aus


def wende_an(app, plan):
    """Tags laut `plan` ([(Pfad relativ, neue Tag-Liste)]) in die PDFs schreiben. Liest jedes PDF frisch und ergänzt
    nur (zwischendurch von Hand geänderte Tags bleiben). :return: (geschrieben, gescheitert)."""
    master = app.master_folder
    geschrieben = gescheitert = 0
    app.is_saving = True
    try:
        with aktivitaet.phase(_("Ordner-Tags: {n} Dokumente…").format(n=len(plan))) as phase:
            for n, (rel, tags) in enumerate(plan, 1):
                phase.melde(_("Ordner-Tags: {n}/{gesamt}…").format(n=n, gesamt=len(plan)))
                aktivitaet.atme()
                pfad = os.path.join(master, rel)
                meta = PDFHandler.get_metadata(pfad) if os.path.exists(pfad) else None
                if meta is None:
                    gescheitert += 1
                    continue
                neu, geaendert = ordner_tags.ergaenzt(_tag_liste(meta.get("keywords")), tags)
                if not geaendert:
                    continue
                erfolg, _msg = PDFHandler.save_metadata(pfad, meta.get("title", ""), ", ".join(neu), still=True)
                if erfolg:
                    geschrieben += 1
                else:
                    gescheitert += 1
    finally:
        app.root.after(1500, lambda: setattr(app, "is_saving", False))
    return geschrieben, gescheitert


class OrdnerTagsFenster(tk.Toplevel):
    def __init__(self, app, ordner_abs):
        super().__init__(app.root)
        self.withdraw()                                  # unsichtbar aufbauen (FALLSTRICKE #90)
        self.app = app
        self.ordner_abs = ordner_abs
        self.rel = os.path.relpath(ordner_abs, app.master_folder)
        self.eintraege = ordner_tags.lade(app.master_folder)
        self.dokumente = dokumente_im_ordner(app, ordner_abs)
        name = os.path.basename(ordner_abs) or ordner_abs
        self.title(_("Ordner-Tags: {name}").format(name=name))
        self.transient(app.root)

        knoepfe = ttk.Frame(self)                         # Knopfleiste vor dem dehnbaren Inhalt (side=BOTTOM)
        knoepfe.pack(side=tk.BOTTOM, fill=tk.X, padx=10, pady=(0, 10))
        ttk.Button(knoepfe, text=_("Abbrechen"), command=self.destroy).pack(side=tk.RIGHT)
        ttk.Button(knoepfe, text=_("Speichern"), command=self._speichern).pack(side=tk.RIGHT, padx=(0, 5))
        self.btn_anwenden = ttk.Button(knoepfe, text=n_("Speichern und auf das Dokument anwenden",
                                                       "Speichern und auf {n} Dokumente anwenden",
                                                       len(self.dokumente)).format(n=len(self.dokumente)),
                                       command=lambda: self._speichern(anwenden=True), style="Accent.TButton")
        self.btn_anwenden.pack(side=tk.RIGHT, padx=(0, 5))

        breite = UIUtils.px(self, 460)
        ttk.Label(self, text=_("Tags für jedes Dokument, das die Vollautomatik in „{name}“ oder einen Unterordner "
                               "ablegt (Komma-getrennt). Vorhandene Tags der Dokumente bleiben.").format(name=name),
                  wraplength=breite, justify=tk.LEFT).pack(fill=tk.X, padx=10, pady=(10, 4))
        geerbt = ordner_tags.geerbte(self.eintraege, self.rel)
        if geerbt:
            ttk.Label(self, text=_("Kommt schon von übergeordneten Ordnern: {tags}").format(tags=", ".join(geerbt)), foreground="gray40",
                      wraplength=breite, justify=tk.LEFT).pack(fill=tk.X, padx=10, pady=(0, 4))
        self.text = tk.Text(self, height=2, width=50, wrap="word", font="TkDefaultFont")
        self.text.insert("1.0", ", ".join(ordner_tags.eigene(self.eintraege, self.rel)))
        self.text.pack(fill=tk.BOTH, expand=True, padx=10, pady=(0, 6))
        self.autocomplete = TagAutocomplete(app, text=self.text, ausschluss_fn=self.tags,
                                            nach_uebernahme=self._haken_nachziehen, popup_parent=self)
        self.text.bind("<KeyRelease>", lambda e: self._haken_nachziehen(), add="+")
        self.text.bind("<Return>", lambda e: "break", add="+")      # eine Komma-Liste kennt keine Zeilen

        self.haken = {}
        vorschlaege = ordner_tags.vorschlaege([t for _r, t in self.dokumente])
        if vorschlaege:
            rahmen = ttk.Frame(self)
            rahmen.pack(fill=tk.X, padx=10, pady=(0, 6))
            ttk.Label(rahmen, text=_("Vorschläge - diese Tags tragen schon fast alle Dokumente hier:")).pack(anchor="w")
            for tag, anzahl in vorschlaege:
                var = tk.BooleanVar(value=self._hat(tag))
                ttk.Checkbutton(rahmen, text=_("{tag}   ({n} von {gesamt})").format(
                                    tag=tag, n=anzahl, gesamt=len(self.dokumente)), variable=var,
                                command=lambda t=tag, v=var: self._haken_geklickt(t, v)).pack(anchor="w", padx=(12, 0))
                self.haken[tag] = var
        elif len(self.dokumente) < ordner_tags.VORSCHLAG_AB_DOKUMENTEN:
            ttk.Label(self, text=_("Vorschläge gibt es ab {n} Dokumenten im Ordner.").format(
                n=ordner_tags.VORSCHLAG_AB_DOKUMENTEN), foreground="gray40").pack(
                anchor="w", padx=10, pady=(0, 6))

        self.bind("<Escape>", lambda e: self.destroy())
        UIUtils.position_near_mouse_auto(self)
        self.deiconify()
        self.grab_set()
        self.text.focus_set()
        self.text.mark_set("insert", "end")

    # ---------- Feld und Haken ----------
    def tags(self):
        return _tag_liste(self.text.get("1.0", tk.END))

    def _hat(self, tag):
        return any(t.casefold() == tag.casefold() for t in self.tags())

    def _setze(self, tags):
        self.text.delete("1.0", tk.END)
        self.text.insert("1.0", ", ".join(tags))

    def _haken_geklickt(self, tag, var):
        tags = [t for t in self.tags() if t.casefold() != tag.casefold()]
        self._setze(tags + [tag] if var.get() else tags)

    def _haken_nachziehen(self):
        for tag, var in self.haken.items():
            var.set(self._hat(tag))

    # ---------- Speichern ----------
    def _speichern(self, anwenden=False):
        self.eintraege = ordner_tags.mit_tags(self.eintraege, self.rel, self.tags())
        if not ordner_tags.speichere(self.app.master_folder, self.eintraege):
            messagebox.showerror(_("Ordner-Tags"), _("Die Ordner-Tags ließen sich nicht speichern (siehe Protokoll)."),
                                 parent=self)
            return
        neue = [t for t in self.tags() if t.casefold() not in {k.casefold() for k in self.app.tag_manager.get_known_tags()}]
        if neue:
            self.app.tag_manager.add_tags_to_catalog(neue)   # von Hand eingetragene neue Tags kommen in den Katalog
        name = os.path.basename(self.ordner_abs)
        if not anwenden:
            self.destroy()
            aktivitaet.erledigt(_("Ordner-Tags gespeichert: {name}").format(name=name))
            return
        plan = ordner_tags.plan_anwenden(self.dokumente, self.eintraege, self.app.tag_manager.get_tag_eltern())
        self.destroy()
        geschrieben, gescheitert = wende_an(self.app, plan) if plan else (0, 0)
        auswahl = [self.app.tree_files.item(i, "values")[4] for i in self.app.tree_files.selection()]
        self.app.save_manager._reload_and_restore(auswahl)
        if gescheitert:
            messagebox.showwarning(_("Ordner-Tags"), _("Ordner-Tags gespeichert. In {n} Dokumente geschrieben, "
                                                       "{fehler} ließen sich nicht schreiben (geschützt, geöffnet "
                                                       "oder verschwunden).").format(n=geschrieben, fehler=gescheitert),
                                   parent=self.app.root)
        else:
            aktivitaet.erledigt(_("Ordner-Tags gespeichert: {name}, in {n} Dokumente geschrieben").format(
                name=name, n=geschrieben))


def oeffne(app, ordner_abs):
    """Rechtsklick „Ordner-Tags…“: höchstens ein Fenster (UIUtils.einzelfenster)."""
    if not ordner_abs or app_paths.is_trash_path(ordner_abs, app.master_folder):
        return None
    return UIUtils.einzelfenster("OrdnerTags", lambda: OrdnerTagsFenster(app, ordner_abs), ordner_abs)
