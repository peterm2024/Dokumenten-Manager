"""
Suchfeld der Volltextsuche (Nutzerwunsch 13.09.2026): dieselbe Tag-Autovervollständigung wie
im Tags-Feld und bekannte Tags im Suchtext blau-fett wie im Tag-Baum.

Ein ttk.Entry kann einzelne Wörter nicht einfärben, deshalb ist das Suchfeld seit dem
13.09.2026 ein einzeiliges tk.Text (wie das Tags-Feld). Damit der übrige Code (search_manager,
folder_manager, gui) weiter wie mit einem Entry arbeiten kann, bietet SuchFeld die
Entry-Aufrufe `get()` ohne Argumente und `delete(0, END)` an.

Reine Logik ohne Tk (testbar): `bekannte_tag_spannen(text, bekannte_tags)` liefert die
Zeichenbereiche der Wörter bzw. Anführungszeichen-Phrasen, die genau einem zuweisbaren Tag
entsprechen (Groß-/Kleinschreibung egal) - Phrasen wie "Musterstraße 12" werden samt
Anführungszeichen markiert.
"""

import re
import tkinter as tk
import tkinter.font as tkfont

import suchsyntax
from sprache import _

TAG_FARBE = "#0055a4"          # wie "active_tag" im Tag-Baum (layout_builder)
_TOKEN = re.compile(r'"[^"]*"?|\S+')


def bekannte_tag_spannen(text, bekannte_tags):
    """
    Zeichenbereiche [(anfang, ende), ...] aller Suchbegriffe, die genau einem bekannten Tag
    entsprechen. Ein Begriff ist ein Wort ohne Leerzeichen oder eine Phrase in
    Anführungszeichen; verglichen wird ohne Anführungszeichen und ohne Groß-/Kleinschreibung.
    Ein Stern-Platzhalter macht den Begriff nie zu einem Tag ("Rech*" bleibt schwarz).
    """
    if not text or not bekannte_tags:
        return []
    bekannt = {t.strip().casefold() for t in bekannte_tags if t and t.strip()}
    spannen = []
    for treffer in _TOKEN.finditer(text):
        begriff = treffer.group().strip('"').strip().casefold()
        if begriff and "*" not in begriff and begriff in bekannt:
            spannen.append((treffer.start(), treffer.end()))
    return spannen


# ---------------------------------------------------------------- Suchhilfe (↓ im Suchfeld, Peter 08.12.2026)
def suchhilfe_eintraege(status_werte, platzhalter_gesetzt):
    """
    Inhalt des Menüs, das ↓ im Suchfeld öffnet: nur Filter, die man sonst nicht sieht (Titel, Tags, Datum von/bis
    haben ihre eigenen Wege). Je Eintrag ein Dict: `text` (Beschriftung), `einfuegen` (Suchtext oder None),
    `hinweis` (grau rechts daneben, zeigt die Schreibweise), `aktiv`, `unter` (Untermenü, Liste wie diese).
    """
    status = [{"text": w, "einfuegen": suchsyntax.status_suchtext(w)} for w in status_werte]
    status.append(None)                                             # Trennlinie
    status.append({"text": _("Beliebiger Status"), "einfuegen": "status:*", "hinweis": "status:*"})
    return [
        {"text": _("Status"), "unter": status},
        {"text": _("Platzhalter-Datum (orange Zeilen)") if platzhalter_gesetzt
         else _("Platzhalter-Datum (in den Einstellungen nicht gesetzt)"),
         "einfuegen": suchsyntax.PLATZHALTER_SUCHTEXT, "hinweis": suchsyntax.PLATZHALTER_SUCHTEXT,
         "aktiv": bool(platzhalter_gesetzt)},
    ]


def mit_einschub(text, cursor, schnipsel):
    """(neuer Text, neue Cursorposition): `schnipsel` an der Schreibmarke als eigener Begriff - davor ein
    Leerzeichen, wenn dort ein Wort klebt, danach genau eins, damit man gleich weitertippen kann."""
    cursor = max(0, min(cursor, len(text)))
    vorne, hinten = text[:cursor], text[cursor:]
    if vorne and not vorne[-1].isspace():
        vorne += " "
    neu = vorne + schnipsel + ("" if hinten.startswith(" ") else " ") + hinten
    return neu, len(vorne) + len(schnipsel) + 1


class SuchFeld(tk.Text):
    """Einzeiliges Suchfeld mit Entry-kompatiblem get()/delete() und Tag-Hervorhebung.

    Ist es leer, steht grau ein Platzhalter darin (Peter 15.11.2026: „Suche…“ statt des Labels „Text:“). Der
    Platzhalter ist ein Label über dem Feld, kein Text im Feld - get() liefert also nie den Platzhalter, und Suche,
    Autovervollständigung und Tag-Markierung bekommen ihn nie zu sehen. Ein Klick darauf setzt den Cursor ins Feld."""

    TAG_NAME = "bekanntes_tag"
    PLATZHALTER_FARBE = "#8a8a8a"

    def __init__(self, master, bekannte_tags_fn, platzhalter="", **kw):
        """
        :param bekannte_tags_fn: liefert die Liste der zuweisbaren Tags (TagManager.get_known_tags)
        :param platzhalter: grauer Hinweis im leeren Feld ("" = keiner)
        """
        kw.setdefault("height", 1)
        kw.setdefault("wrap", "none")
        kw.setdefault("undo", False)
        basis = tkfont.nametofont("TkDefaultFont")
        kw.setdefault("font", basis)
        super().__init__(master, **kw)
        self._bekannte_tags_fn = bekannte_tags_fn
        fett = tkfont.Font(font=basis)
        fett.configure(weight="bold")
        self._fett = fett   # Referenz halten, sonst räumt Tk die Schrift weg
        self.tag_configure(self.TAG_NAME, foreground=TAG_FARBE, font=fett)
        # Kein Zeilenumbruch im einzeiligen Feld: Return wird in layout_builder für die
        # Suche gebunden; hier nur der Schutz gegen "\n" durch Einfügen (Strg+V).
        self.bind("<<Paste>>", self._nach_einfuegen, add="+")
        self.bind("<KeyRelease>", lambda e: self.markiere_tags(), add="+")
        self.bind("<<Selection>>", self._auswahl_ohne_zeilenende, add="+")

        self.platzhalter = None
        if platzhalter:
            self.platzhalter = tk.Label(self, text=platzhalter, font=basis, foreground=self.PLATZHALTER_FARBE,
                                        background=self.cget("background"), borderwidth=0, padx=0, pady=0,
                                        cursor="xterm")
            self.platzhalter.bind("<Button-1>", self._platzhalter_klick)
            # <<Modified>> statt <KeyRelease>: kommt bei jeder Änderung (Taste, Einfügen, Autovervollständigung)
            # gleich beim Einfügen - sonst läge der Platzhalter bis zum Loslassen der Taste über dem ersten Zeichen
            self.bind("<<Modified>>", self._geaendert, add="+")
            self.pruefe_platzhalter()

    def _geaendert(self, _event=None):
        self.pruefe_platzhalter()
        self.edit_modified(False)                          # sonst kommt <<Modified>> nur beim ersten Mal

    # ---------------------------------------------------------------- Platzhalter
    def pruefe_platzhalter(self):
        """Platzhalter zeigen, wenn das Feld leer ist, sonst verbergen."""
        if self.platzhalter is None:
            return
        if super().get("1.0", "end-1c"):
            self.platzhalter.place_forget()
        else:
            rand = int(self.cget("padx") or 0) + int(self.cget("borderwidth") or 0) + 1
            self.platzhalter.place(x=rand, rely=0.5, anchor="w")

    def _auswahl_ohne_zeilenende(self, _event=None):
        """Die Auswahl endet am letzten Zeichen, nie auf dem unsichtbaren Zeilenende des tk.Text: Das färbte bei
        Doppelklick oder Strg+A die Zeile bis zum rechten Rand blau, im leeren Feld neben dem weißen Kasten des
        Platzhalters (Peter 22.11.2026, Rückmeldung). Im leeren Feld gibt es so gar keine Auswahl mehr."""
        auswahl = self.tag_ranges("sel")
        if auswahl and self.compare(auswahl[-1], ">", "end-1c"):
            self.tag_remove("sel", "end-1c", "end")

    def _platzhalter_klick(self, _event=None):
        self.focus_set()
        self.mark_set("insert", "1.0")
        return "break"

    def configure(self, cnf=None, **kw):
        """Wie Text.configure; eine neue Hintergrundfarbe (search_manager färbt das Feld je Suchzustand) gilt
        auch für den Platzhalter, sonst stünde er als Fleck im Feld."""
        ergebnis = super().configure(cnf, **kw)
        farbe = kw.get("background", kw.get("bg"))
        if farbe and self.platzhalter is not None:
            self.platzhalter.configure(background=farbe)
        return ergebnis

    config = configure

    # ---------------------------------------------------------------- Entry-Kompatibilität
    def get(self, *args):
        """Ohne Argumente wie ttk.Entry.get(): der ganze Text (ohne das abschließende Zeilenende)."""
        if not args:
            return super().get("1.0", "end-1c").replace("\n", " ")
        return super().get(*args)

    def insert(self, index, chars, *args):
        super().insert(index, chars, *args)
        self.pruefe_platzhalter()

    def delete(self, first, last=None):
        """Wie ttk.Entry.delete(0, END): alles löschen; sonst normales Text.delete."""
        if first == 0 or first == "0":
            super().delete("1.0", tk.END)
        elif last is None:
            super().delete(first)
        else:
            super().delete(first, last)
        self.pruefe_platzhalter()

    def setze_text(self, text):
        """Inhalt komplett ersetzen (z.B. Tests, Wizard) und Markierung erneuern."""
        super().delete("1.0", tk.END)
        super().insert("1.0", text.replace("\n", " "))
        self.markiere_tags()
        self.pruefe_platzhalter()

    # ---------------------------------------------------------------- Suchhilfe
    def oeffne_suchhilfe(self, eintraege, nachher=None):
        """Menü direkt unter dem Feld (↓, Peter 08.12.2026). Das Windows-Menü bringt die Bedienung mit: ↑/↓ wählt,
        → öffnet ein Untermenü, ← schließt es, Return übernimmt, Esc bricht ab. Übernommen wird als Text an der
        Schreibmarke (mit_einschub) - gesucht wird wie immer erst mit Return. `nachher` läuft nach dem Einfügen."""
        alt = getattr(self, "_suchhilfe_menue", None)
        if alt is not None:
            alt.destroy()
        menue = self._suchhilfe_menue = self._baue_menue(self, eintraege, nachher)
        try:
            menue.tk_popup(self.winfo_rootx(), self.winfo_rooty() + self.winfo_height())
        finally:
            menue.grab_release()
        return "break"

    def _baue_menue(self, parent, eintraege, nachher):
        menue = tk.Menu(parent, tearoff=0)
        for e in eintraege:
            if e is None:
                menue.add_separator()
            elif e.get("unter"):
                menue.add_cascade(label=e["text"], menu=self._baue_menue(menue, e["unter"], nachher))
            else:
                menue.add_command(label=e["text"], accelerator=e.get("hinweis", ""),
                                  state=tk.NORMAL if e.get("aktiv", True) else tk.DISABLED,
                                  command=lambda s=e["einfuegen"]: self.fuege_ein(s, nachher))
        return menue

    def fuege_ein(self, schnipsel, nachher=None):
        """Text aus der Suchhilfe an der Schreibmarke einsetzen, die Schreibmarke dahinter."""
        neu, pos = mit_einschub(self.get(), len(super().get("1.0", "insert")), schnipsel)
        self.setze_text(neu)
        self.mark_set("insert", f"1.0 + {pos} chars")
        self.see("insert")
        self.focus_set()
        if nachher is not None:
            nachher()

    # ---------------------------------------------------------------- Hervorhebung
    def markiere_tags(self):
        """Bekannte Tags im Suchtext blau-fett markieren (wie im Tag-Baum), alles andere normal."""
        self.tag_remove(self.TAG_NAME, "1.0", tk.END)
        text = self.get()
        try:
            bekannt = self._bekannte_tags_fn() or []
        except Exception:
            bekannt = []
        for anfang, ende in bekannte_tag_spannen(text, bekannt):
            self.tag_add(self.TAG_NAME, f"1.0 + {anfang} chars", f"1.0 + {ende} chars")

    def _nach_einfuegen(self, _event=None):
        # Nach dem Einfügen (Clipboard kann Zeilenumbrüche enthalten) in einer Zeile halten
        self.after_idle(self._einzeilig)

    def _einzeilig(self):
        text = super().get("1.0", "end-1c")
        if "\n" in text:
            self.setze_text(text.replace("\n", " "))
        self.pruefe_platzhalter()
