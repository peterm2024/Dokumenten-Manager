"""
Wiki von Hand, neuer Aufbau, Schritt N3 (KONZEPT_WIKI_VON_HAND.md, 12.11.2026): Die KI liest ausgesuchte Dokumente und
listet auf, wer und was darin vorkommt - der Mensch hakt an, was ins Wiki soll.

Fenster „Aus dem Dokument“ über dem Wiki-Fenster (höchstens eines). Ein Hintergrund-Lauf (`Lauf`, Meldungen über ein
Postfach, kein Tkinter im Thread) fragt je Dokument die KI (wissen_ki.baue_prompt / lies_json) und lässt den Code
prüfen (wissen_ki.pruefe_dinge). Die Vollautomatik pausiert solange. Höchstens `wissen_ki.HOECHSTENS` Dokumente je Lauf.

Die Liste zeigt je „Ding“ eine Zeile (Schublade: Bezeichnung) und darunter seine Angaben mit Zitat und Dokument:
- Was es im Wiki schon gibt, ist als „schon im Wiki“ markiert: Es bekommt nur die neuen Angaben und das Dokument als
  Beleg, kein zweiter Eintrag entsteht. Erkannt wird es an denselben Zitaten aus demselben Dokument (auch nach einer
  Umbenennung, `wissen_ki.finde_ueber_zitate`), sonst am Namen in beliebiger Schreibweise (`finde_eintrag`).
- Seit W4 (23.11.2026) sind die Angaben Zeilen Merkmal | Wert | Zitat. Steht eine Angabe mit demselben Merkmal und Wert
  schon im Eintrag (`wissen_ki.bekannte_angabe`), erscheint sie grau ohne Haken als „schon im Wiki“ und das Dokument
  wird beim Übernehmen nur eine weitere Quelle; ist es das schon, erscheint sie gar nicht. Was dort sonst sinngleich
  oder mit demselben Zitat steht, erscheint wie bisher nicht noch einmal (`neue_angaben`). Nennen mehrere Dokumente
  desselben Laufs dieselbe Angabe, werden sie alle ihre Quellen (`quellen`). Ein Dokument, das nur Angaben mit schon
  vielen Quellen trägt (die eigene Adresse), wird nicht Beleg des Eintrags.
- Was nichts Neues bringt (Eintrag, alle Angaben und das Dokument als Beleg stehen schon im Wiki), erscheint seit
  24.11.2026 gar nicht mehr, die Statuszeile zählt es (`_ohne_neues`). Neue Einträge aus demselben Dokument werden
  trotzdem mit ihm verbunden.
- „Zuordnen…“ ändert das von Hand: ein anderer vorhandener Eintrag, oder ein neuer Eintrag in einer Schublade nach Wahl.
- Was der Mensch beim Übernehmen abgehakt lässt, merkt sich das Wiki je Dokument als abgelehnt (`wissen.ablehnen`,
  ebenso „Entfernen“ einer Angabe aus einem Dokument im Wiki-Fenster). Ein neuer Lauf über dasselbe Dokument zeigt es
  nicht wieder (`wissen_ki.ist_abgelehnt`); ein Eintrag, von dem nur Abgelehntes käme, fällt ganz weg. Schlecht
  erkannte Einträge, die der Mensch gar nicht angehakt hatte, gelten nicht als abgelehnt.
- Eine Schublade, die es noch nicht gibt, ist als „neue Schublade“ markiert und entsteht erst mit dem Übernehmen.
- Seit 25.11.2026 (W7b) merkt sich das Wiki, welche Dokumente gelesen sind (`wissen.merke_gelesen`, dabei bekommen sie
  ihre Dokument-ID): beim Übernehmen - ohne Haken heißt der Knopf „Nichts davon übernehmen“ - oder gleich, wenn es nichts zu
  übernehmen gibt. Nicht beim bloßen Schließen und nicht, was nicht gelesen werden konnte.
- Dinge aus schlecht erkanntem Text (`wissen_ki.text_guete`) sind markiert und nicht vorgehakt.
- Ein Klick in die erste Spalte hakt an oder ab; die Bezeichnung lässt sich vor dem Übernehmen ändern (Doppelklick
  auf den Eintrag). Ein Doppelklick auf eine Angabe zeigt ihr Dokument im Hauptfenster.
„Übernehmen“ legt die angehakten Dinge an bzw. ergänzt sie, trägt die Dokumente als Belege ein und verbindet auf Wunsch
die Einträge aus demselben Dokument. Vorher steht nichts im Wiki. Ins Protokoll nur Zahlen.
"""
import collections
import os
import queue
import threading
import time
import tkinter as tk
import tkinter.messagebox as mb
import tkinter.simpledialog as simpledialog
from tkinter import ttk

import ollama_client
import wissen
import wissen_ki
from pdf_handler import PDFHandler
from ui_utils import Tooltip, UIUtils
from sprache import _, n_

HAKEN, OHNE_HAKEN = "☑", "☐"


def dokumente_aus_belegen(app, belege):
    """Belege eines Eintrags → Dokumente für den Lauf ([{rel_path, titel}], Zahl nicht gefundener). Je Dokument einmal."""
    index = getattr(app, "index_manager", None)
    dokumente, fehlt, gesehen = [], 0, set()
    for b in belege:
        rel = index.pfad_zur_kid_id(b["kid_id"]) if index else None
        if not rel:
            fehlt += 1
        elif rel not in gesehen:
            gesehen.add(rel)
            dokumente.append({"rel_path": rel, "titel": b["titel"]})
    return dokumente, fehlt


def _schluessel(angabe):
    """Zum Vergleichen zweier Angaben aus verschiedenen Dokumenten (Peter 19.11.2026: „Musterstr. 8, D-…“ und
    „Musterstr. 8 …“ standen beide da)."""
    if "wert" not in angabe:
        return angabe["text"].casefold()
    return wissen.merkmal_kern(angabe["merkmal"]), wissen_ki.kern(angabe["wert"])


def lege_zusammen(je_dokument):
    """Dinge aus mehreren Dokumenten zusammenlegen: gleiche Bezeichnung (Schreibweise egal) = ein Ding.
    :param je_dokument: [(dokument, [Dinge aus wissen_ki.pruefe_dinge], schlecht_erkannt)]
    :return: [{schublade, bezeichnung, angaben: [{merkmal, wert, text, zitat, dok, weitere}], doks: [dokument], schlecht}] -
             `schlecht`, wenn alle Quellen schlecht erkannt sind; `weitere` [(dokument, zitat)] = andere Dokumente mit
             derselben Angabe. Reine Funktion."""
    gruppen = collections.OrderedDict()
    for dok, dinge, schlecht in je_dokument:
        for d in dinge:
            g = gruppen.setdefault(d["bezeichnung"].casefold(), {"schublade": d["schublade"], "bezeichnung": d["bezeichnung"],
                                                                 "angaben": [], "doks": [], "schlecht": True,
                                                                 "aufgezaehlt": True})
            g["schlecht"] = g["schlecht"] and schlecht
            g["aufgezaehlt"] = g["aufgezaehlt"] and d.get("aufgezaehlt", False)
            if dok not in g["doks"]:
                g["doks"].append(dok)
            for a in d["angaben"]:                   # gleich wie in pruefe_dinge: Merkmal und Wert, Schreibweise egal
                da = next((x for x in g["angaben"] if _schluessel(a) == _schluessel(x)), None)
                if da is None:
                    g["angaben"].append(dict(a, dok=dok, weitere=[]))
                elif all(d2 != dok for d2, _z in quellen(da)):
                    da["weitere"].append((dok, a["zitat"]))
    return list(gruppen.values())


def quellen(angabe):
    """Alle Quellen einer Angabe des Laufs: [(dokument, zitat)], je Dokument eine."""
    return [(angabe["dok"], angabe["zitat"])] + list(angabe.get("weitere", ()))


def mit_quellen(angabe, auswahl):
    """Dieselbe Angabe nur mit diesen Quellen ([(dokument, zitat)], nicht leer)."""
    return dict(angabe, dok=auswahl[0][0], zitat=auswahl[0][1], weitere=list(auswahl[1:]))


class Lauf:
    """Liest die Dokumente nacheinander (Hintergrund-Thread) und legt Meldungen ins Postfach:
    ("stand", n, gesamt, sekunden_bisher), ("fertig", ergebnis) oder ("fehler", text)."""

    def __init__(self, app, dokumente, base_url, model, schubladen, bekannte, merkmale=()):
        self.app, self.dokumente = app, dokumente[:wissen_ki.HOECHSTENS]
        self.base_url, self.model = base_url, model
        self.schubladen, self.bekannte, self.merkmale = list(schubladen), list(bekannte), list(merkmale)
        self.postfach = queue.Queue()
        self.abbrechen = threading.Event()

    def starte(self):
        threading.Thread(target=self.arbeite, daemon=True).start()

    def arbeite(self):
        index = getattr(self.app, "index_manager", None)
        je_dokument, verworfen, zahlen = [], collections.Counter(), collections.Counter()
        ohne_text, gescheitert = [], []
        start = time.time()
        for n, dok in enumerate(self.dokumente):
            if self.abbrechen.is_set():
                zahlen["abgebrochen"] = 1
                break
            self.postfach.put(("stand", n, len(self.dokumente), time.time() - start))
            try:
                text = index.wiki_text(dok["rel_path"])[0] if index else ""
            except Exception:                                 # noqa: BLE001 - Index gesperrt: Dokument zählt als ohne Text
                text = ""
            if len(text.strip()) < wissen_ki.MIN_TEXT:
                zahlen["ohne_text"] += 1
                ohne_text.append(dok)
                continue
            schlecht = wissen_ki.text_guete(text) < wissen_ki.GUETE_MIN
            prompt = wissen_ki.baue_prompt(text, dok["titel"], self.schubladen, self.bekannte, self.merkmale)
            try:
                antwort, _sek = wissen_ki.lies_json(prompt, self.base_url, self.model)
            except OSError as fehler:                          # Server weg: der ganze Lauf endet hier
                self.postfach.put(("fehler", _("Der KI-Server antwortet nicht ({fehler}).").format(
                    fehler=type(fehler).__name__)))
                return
            except wissen_ki.UnbrauchbareAntwort:
                zahlen["unbrauchbar"] += 1
                gescheitert.append(dok)
                continue
            except Exception:                                 # noqa: BLE001 - ein Dokument darf den Lauf nicht beenden
                zahlen["fehler"] += 1
                gescheitert.append(dok)
                continue
            dinge, weg = wissen_ki.pruefe_dinge(antwort, text)
            wissen_ki.einheitliche_merkmale(dinge, self.merkmale)
            self.merkmale += [a["merkmal"] for d in dinge for a in d["angaben"] if a["merkmal"] not in self.merkmale]
            verworfen.update(weg)
            zahlen["gelesen"] += 1
            zahlen["schlecht"] += schlecht
            je_dokument.append((dok, dinge, schlecht))
        zahlen["sekunden"] = round(time.time() - start)
        self.postfach.put(("fertig", {"dinge": lege_zusammen(je_dokument), "verworfen": verworfen, "zahlen": zahlen,
                                      "gelesen": [dok for dok, _dinge, _schlecht in je_dokument],
                                      "ohne_text": ohne_text, "gescheitert": gescheitert}))


class DingeFenster(tk.Toplevel):
    """Was kommt in den Dokumenten vor? Startet den Lauf sofort; `wiki` ist das Wiki-Fenster."""

    def __init__(self, wiki, dokumente):
        super().__init__(wiki)
        self.withdraw()                                   # erst aufbauen, dann zeigen (FALLSTRICKE #90)
        UIUtils.werkzeugfenster(self, wiki)
        self.wiki, self.app = wiki, wiki.app
        self.title(n_("Aus dem Dokument", "Aus {n} Dokumenten", len(dokumente)).format(n=len(dokumente)))
        self.dinge, self.ziel = [], {}                    # Dinge des Laufs; Nr. → vorhandener Eintrag (schon im Wiki)
        self._gelesen = []                                # Dokumente, die die KI in diesem Lauf gelesen hat
        self.ausgeblendet = []                            # ohne Neues: [(Dokumente, Id des Eintrags, vorgehakt)]
        self.dinge_an, self.angaben_an = set(), set()     # angehakt: Nr. des Dings bzw. (Nr., Nr. der Angabe)
        self._dienst = getattr(self.app, "auto_pilot_service", None)
        self._pausiert = False
        self._baue()
        self.protocol("WM_DELETE_WINDOW", self._schliessen)
        self.update_idletasks()
        UIUtils.position_near_mouse(self, UIUtils.px(self, 1000), UIUtils.px(self, 560))
        self.deiconify()
        config = self.app.config
        self.lauf = Lauf(self.app, dokumente, config.get("ollama_url", ollama_client.DEFAULT_URL),
                         ollama_client.eingestelltes_modell(config),
                         [a["name"] for a in wiki.wissen.arten()], [e["bezeichnung"] for e in wiki.wissen.liste()],
                         wiki.wissen.merkmale())
        weg = len(dokumente) - len(self.lauf.dokumente)
        self._hinweis_menge = (" " + _("(die ersten {n}; {weitere} weitere bitte in einem zweiten Lauf)").format(
            n=wissen_ki.HOECHSTENS, weitere=weg) if weg > 0 else "")
        if self._dienst is not None:
            self._dienst.pausieren()
            self._pausiert = True
        self._laeuft = True
        self.lauf.starte()
        self._melde_stand(0, len(self.lauf.dokumente), 0)
        self._hole()

    # ---------------------------------------------------------------- Aufbau
    def _baue(self):
        rand = UIUtils.px(self, 10)
        unten = ttk.Frame(self)                           # Knopfleiste VOR dem dehnbaren Inhalt mit side=BOTTOM
        unten.pack(side=tk.BOTTOM, fill=tk.X, padx=rand, pady=(4, rand))
        self.btn_abbrechen = ttk.Button(unten, text=_("Abbrechen"), command=self._schliessen)
        self.btn_abbrechen.pack(side=tk.RIGHT)
        self.btn_uebernehmen = ttk.Button(unten, text=_("Übernehmen"), command=self._uebernehmen, state=tk.DISABLED)
        self.btn_uebernehmen.pack(side=tk.RIGHT, padx=6)
        self.btn_name = ttk.Button(unten, text=_("Bezeichnung ändern…"), command=self._umbenennen, state=tk.DISABLED)
        self.btn_name.pack(side=tk.LEFT)
        self.btn_ziel = ttk.Button(unten, text=_("Zuordnen…"), command=self._zuordnen_menue, state=tk.DISABLED)
        self.btn_ziel.pack(side=tk.LEFT, padx=(6, 0))
        Tooltip(self.btn_ziel, _("Den markierten Eintrag einem vorhandenen Wiki-Eintrag zuordnen (er wird dann ergänzt) "
                               "oder als neuen Eintrag in eine andere Schublade legen."))
        self.menue_ziel = tk.Menu(self, tearoff=0)
        Tooltip(self.btn_name, _("Den Namen des markierten Eintrags vor dem Übernehmen ändern (auch per Doppelklick). "
                               "Heißt er dann wie ein vorhandener Eintrag, wird dieser ergänzt."))
        self.var_verbinden = tk.BooleanVar(value=True)
        chk = ttk.Checkbutton(unten, text=_("Einträge aus demselben Dokument verbinden"), variable=self.var_verbinden)
        chk.pack(side=tk.LEFT, padx=12)
        Tooltip(chk, _("Die übernommenen Einträge stehen danach gegenseitig unter „Verbunden mit“ - etwa das Haus und "
                     "die Firma, die dort etwas geprüft hat."))
        self.lbl_status = ttk.Label(self, foreground="gray40", wraplength=UIUtils.px(self, 960), justify=tk.LEFT)
        self.lbl_status.pack(fill=tk.X, padx=rand, pady=(rand, 2))
        self.balken = ttk.Progressbar(self, mode="determinate")
        self.balken.pack(fill=tk.X, padx=rand, pady=(0, 4))
        rahmen = ttk.Frame(self)
        rahmen.pack(fill=tk.BOTH, expand=True, padx=rand)
        self.tree = ttk.Treeview(rahmen, columns=("wert", "zitat", "quelle"), selectmode="browse")
        self.tree.heading("#0", text=_("Eintrag und Merkmal"), anchor="w")
        self.tree.heading("wert", text=_("Wert"), anchor="w")
        self.tree.heading("zitat", text=_("im Dokument"), anchor="w")
        self.tree.heading("quelle", text=_("Dokument"), anchor="w")
        for spalte, breite in (("#0", 340), ("wert", 240), ("zitat", 270), ("quelle", 110)):
            self.tree.column(spalte, width=UIUtils.px(self, breite), anchor="w")
        self.tree.tag_configure("ding", font=("", UIUtils.schriftgroesse(self, 0), "bold"))
        self.tree.tag_configure("aus", foreground="gray55")
        rolle = ttk.Scrollbar(rahmen, orient=tk.VERTICAL, command=self.tree.yview)
        self.tree.configure(yscrollcommand=rolle.set)
        rolle.pack(side=tk.RIGHT, fill=tk.Y)
        self.tree.pack(fill=tk.BOTH, expand=True)
        self.tree.bind("<Button-1>", self._klick)
        self.tree.bind("<Double-1>", lambda _e: self._doppelklick())
        self.tree.bind("<Button-3>", self._menue)
        self.tree.bind("<space>", lambda _e: self._schalte_markierte())
        self.tree.bind("<<TreeviewSelect>>", lambda _e: self._summe())

    # ---------------------------------------------------------------- Lauf
    def _hole(self):
        """Postfach des Laufs abholen (Haupt-Thread)."""
        if not self.winfo_exists():
            return
        try:
            while True:
                meldung = self.lauf.postfach.get_nowait()
                if meldung[0] == "stand":
                    self._melde_stand(*meldung[1:])
                elif meldung[0] == "fertig":
                    self._fertig(meldung[1])
                    return
                elif meldung[0] == "fehler":
                    self._lauf_ende()
                    self.lbl_status.config(text=meldung[1] + " " + _("Bitte prüfen, ob der KI-Server läuft, und es "
                                                                       "noch einmal versuchen."))
                    self._log("Wiki-KI: Lauf abgebrochen, KI-Server antwortet nicht", "warning")
                    return
        except queue.Empty:
            pass
        self._after = self.after(100, self._hole)

    def _melde_stand(self, n, gesamt, sekunden):
        self.balken.config(maximum=max(1, gesamt), value=n)
        je = sekunden / n if n else wissen_ki.SEKUNDEN_JE_DOKUMENT
        dauer = wissen_ki.dauer_text(je * (gesamt - n))
        text = (_("Die KI liest das Dokument, noch {dauer}…").format(dauer=dauer) if gesamt == 1 else
                _("Die KI liest Dokument {nr} von {gesamt}, noch {dauer}…").format(nr=n + 1, gesamt=gesamt, dauer=dauer))
        self.lbl_status.config(text=text + self._hinweis_menge
                               + ("  - " + _("wird abgebrochen…") if self.lauf.abbrechen.is_set() else ""))

    def _lauf_ende(self):
        self._laeuft = False
        if self._pausiert:
            self._pausiert = False
            self._dienst.fortsetzen()
        self.btn_abbrechen.config(text=_("Schließen"))
        self.balken.pack_forget()

    def _fertig(self, ergebnis):
        self._lauf_ende()
        z, verworfen = ergebnis["zahlen"], ergebnis["verworfen"]
        self._gelesen = ergebnis["gelesen"]
        self.wiki.nach_lesen({}, [d["rel_path"] for d in ergebnis["ohne_text"]],
                             [d["rel_path"] for d in ergebnis["gescheitert"]])
        dinge, n_abgelehnt = self._ohne_abgelehnte(ergebnis["dinge"])
        for d in dinge:
            i, vorgehakt = len(self.dinge), not d["schlecht"] and not d["aufgezaehlt"]
            d["alle"] = list(d["angaben"])                # wie die KI sie nannte; „angaben“ = was davon neu ist
            self.dinge.append(d)
            self._ordne_zu(i, self._finde_ziel(d))
            if self._ohne_neues(i):
                self.dinge.pop()
                self.ausgeblendet.append((d["doks"], self.ziel.pop(i)["id"], vorgehakt))
            elif vorgehakt:
                self.dinge_an.add(i)
        n_ohne = len(self.ausgeblendet)
        n_angaben = sum(len(d["angaben"]) for d in self.dinge)
        n_bekannt = sum(len(d["bekannt"]) for d in self.dinge)
        teile = [n_("{n} Dokument gelesen in {s} s", "{n} Dokumente gelesen in {s} s", z['gelesen']).format(
                     n=z['gelesen'], s=z['sekunden']),
                 n_("{n} Eintrag mit {angaben} Angaben", "{n} Einträge mit {angaben} Angaben", len(self.dinge)).format(
                     n=len(self.dinge), angaben=n_angaben)]
        if n_bekannt:
            teile.append(n_("{n} Angabe schon im Wiki (nur weiterer Beleg)",
                            "{n} Angaben schon im Wiki (nur weiterer Beleg)", n_bekannt).format(n=n_bekannt))
        if n_ohne:
            teile.append(n_("{n} Eintrag ohne Neues ausgeblendet", "{n} Einträge ohne Neues ausgeblendet",
                            n_ohne).format(n=n_ohne))
        if n_abgelehnt:
            teile.append(n_("{n} früher abgelehnte Angabe ausgeblendet", "{n} früher abgelehnte Angaben ausgeblendet",
                            n_abgelehnt).format(n=n_abgelehnt))
        if sum(verworfen.values()):
            teile.append(_("{n} aussortiert ({gruende})").format(n=sum(verworfen.values()), gruende=", ".join(
                f"{n}× {wissen_ki.GRUENDE[g]}" for g, n in verworfen.most_common())))
        for schluessel, vorlage in (("ohne_text", _("{n} ohne erkannten Text")),
                                    ("schlecht", _("{n} mit schlecht erkanntem Text")),
                                    ("unbrauchbar", _("{n} KI-Antwort unbrauchbar")), ("fehler", _("{n} Fehler"))):
            if z.get(schluessel):
                teile.append(vorlage.format(n=z[schluessel]))
        if z.get("abgebrochen"):
            teile.append(_("abgebrochen"))
        self.lbl_status.config(text=" · ".join(teile) + ". " + (_("Bitte prüfen und abwählen, was nicht ins Wiki soll.")
                                                                if self.dinge else _("Alles davon steht schon im Wiki.")
                                                                if n_ohne else _("Nichts gefunden, das sich belegen lässt.")))
        self._log(f"Wiki-KI: {z['gelesen']} gelesen in {z['sekunden']} s, {len(self.dinge)} Dinge, {n_angaben} Angaben, "
                  f"{len(self.ziel)} schon im Wiki, {n_ohne} ohne Neues, {n_bekannt} Angaben schon im Wiki, "
                  f"{n_abgelehnt} früher abgelehnt, "
                  f"{sum(verworfen.values())} aussortiert ({dict(verworfen)}), "
                  f"{z.get('ohne_text', 0)} ohne Text, {z.get('schlecht', 0)} schlecht erkannt, "
                  f"{z.get('unbrauchbar', 0)} unbrauchbar, {z.get('fehler', 0)} Fehler")
        self._fuelle()
        if not self.dinge:                                # nichts zu entscheiden: gelesen
            self._vergib_ids()
            self._merke_gelesen()

    def _kid_id(self, dok):
        """Dokument-ID eines Dokuments des Laufs, nur gelesen (vergibt keine). "" ohne ID."""
        merk = self.__dict__.setdefault("_kids", {})
        if dok["rel_path"] not in merk:
            merk[dok["rel_path"]] = (PDFHandler.get_metadata(os.path.join(self.app.master_folder, dok["rel_path"]))
                                     .get("KID_ID") or "").strip()
        return merk[dok["rel_path"]]

    def _vergib_id(self, dok):
        """Dokument-ID lesen oder vergeben, "" wenn die Datei nicht schreibbar ist. Der erkannte Text gilt weiter."""
        if not self._kid_id(dok):
            pfad, index = os.path.join(self.app.master_folder, dok["rel_path"]), getattr(self.app, "index_manager", None)
            try:
                vorher = os.stat(pfad)
                self._kids[dok["rel_path"]] = PDFHandler.ensure_kid_id(pfad)
                if self._kids[dok["rel_path"]] and index is not None:
                    index.text_gilt_weiter(dok["rel_path"], vorher)
            except Exception as e:                        # noqa: BLE001 - Datei weg oder Index gesperrt: ohne ID/Text weiter
                self._log(f"Wiki-KI: Dokument-ID nicht vergeben oder Text nicht übernommen ({type(e).__name__})", "warning")
        return self._kid_id(dok)

    def _vergib_ids(self):
        for dok in self._gelesen:
            self._vergib_id(dok)

    def _merke_gelesen(self):
        """Das Wiki merkt sich die Dokumente des Laufs; ohne Dokument-ID geht es nicht, die kommen später zuletzt dran."""
        ids = {dok["rel_path"]: self._kid_id(dok) for dok in self._gelesen}
        self.wiki.wissen.merke_gelesen(ids.values())
        self.wiki.nach_lesen({p: k for p, k in ids.items() if k}, (), [p for p, k in ids.items() if not k])

    def _ohne_abgelehnte(self, dinge):
        """Früher Abgelehntes herausnehmen, je Dokument. :return: (Dinge, Zahl ausgeblendeter Angaben) - ein Ding, von
        dem nur Abgelehntes käme, fällt ganz weg; eine Angabe bleibt mit den Dokumenten, aus denen sie nicht abgelehnt
        wurde."""
        abgelehnte = self.wiki.wissen.abgelehnte([self._kid_id(dok) for d in dinge for dok in d["doks"]])
        if not abgelehnte:
            return dinge, 0
        bleiben, weg = [], 0
        for d in dinge:
            rest = []
            for a in d["angaben"]:
                offen = [(dok, zitat) for dok, zitat in quellen(a) if not wissen_ki.ist_abgelehnt(
                    dict(a, zitat=zitat), abgelehnte.get(self._kid_id(dok), []))]
                if offen:
                    rest.append(mit_quellen(a, offen))
            weg += len(d["angaben"]) - len(rest)
            if rest or not d["angaben"]:
                bleiben.append(dict(d, angaben=rest))
        return bleiben, weg

    # ---------------------------------------------------------------- Zuordnung
    def _finde_ziel(self, d):
        """Der vorhandene Eintrag zu einem Ding: erst über gemeinsame Zitate aus demselben Dokument (auch umbenannte
        Einträge), sonst über den Namen. Liest nur."""
        w = self.wiki.wissen
        kid_ids = [self._kid_id(dok) for dok in d["doks"]]
        kandidaten = [w.lade(e["id"]) for e in w.eintraege_mit_beleg(kid_ids)]
        ziel = wissen_ki.finde_ueber_zitate([z for a in d["alle"] for _dok, z in quellen(a)], [k for k in kandidaten if k])
        return ziel or wissen_ki.finde_eintrag(d["bezeichnung"], w.liste())

    def _ordne_zu(self, i, ziel):
        """Ding `i` gehört zu diesem vorhandenen Eintrag (oder None = neuer Eintrag): `angaben` = was dort fehlt (alle
        angehakt), `bekannt` = was dort mit demselben Merkmal und Wert schon steht, mit den Dokumenten, die noch keine
        Quelle davon sind."""
        d = self.dinge[i]
        self.ziel.pop(i, None)
        geladen = self.wiki.wissen.lade(ziel["id"]) if ziel else None
        if geladen is not None:
            self.ziel[i] = geladen
            rest, d["bekannt"] = [], []
            for a in d["alle"]:
                da = wissen_ki.bekannte_angabe(a, geladen)
                if da is None:
                    rest.append(a)
                    continue
                schon = {q["kid_id"] for q in da["quellen"]}
                dazu = [(dok, zitat) for dok, zitat in quellen(a) if not self._kid_id(dok) or self._kid_id(dok) not in schon]
                if dazu:
                    d["bekannt"].append(mit_quellen(a, dazu))
            d["angaben"] = wissen_ki.neue_angaben(rest, geladen)
        else:
            d["angaben"], d["bekannt"] = list(d["alle"]), []
        self.angaben_an = {(a, b) for a, b in self.angaben_an if a != i} | {(i, j) for j in range(len(d["angaben"]))}

    def _ohne_neues(self, i):
        """Brächte das Übernehmen von Ding `i` nichts? Es steht schon im Wiki, jede Angabe auch mit allen Dokumenten des
        Laufs als Quelle, und jedes Dokument ist Beleg (oder würde keiner, `_nur_viele`)."""
        d, ziel = self.dinge[i], self.ziel.get(i)
        if ziel is None or d["angaben"] or d["bekannt"]:
            return False
        belege = {b["kid_id"] for b in ziel["belege"]}
        return all((self._kid_id(dok) and self._kid_id(dok) in belege) or self._nur_viele(d, dok, ziel) for dok in d["doks"])

    def _zuordnen_menue(self):
        """„Zuordnen…“: Menü am Knopf - neuer Eintrag in einer Schublade oder ein vorhandener Eintrag."""
        markiert = self.tree.selection()
        if not markiert or not markiert[0].startswith("d:"):
            return
        i = int(markiert[0][2:])
        menue = self.menue_ziel
        for kind in menue.winfo_children():
            kind.destroy()
        menue.delete(0, "end")
        neu = tk.Menu(menue, tearoff=0)
        for a in self.wiki.wissen.arten():
            neu.add_command(label=a["name"], command=lambda n=a["name"]: self.zuordnen(i, schublade=n))
        menue.add_cascade(label=_("Neuer Eintrag in"), menu=neu)
        vorhanden = tk.Menu(menue, tearoff=0)
        gruppen = collections.OrderedDict()
        for e in self.wiki.wissen.liste():
            gruppen.setdefault(e["art_name"], []).append(e)
        for name, eintraege in gruppen.items():
            unter = tk.Menu(vorhanden, tearoff=0)
            for e in eintraege:
                unter.add_command(label=e["bezeichnung"], command=lambda z=e: self.zuordnen(i, ziel=z))
            vorhanden.add_cascade(label=name, menu=unter)
        menue.add_cascade(label=_("Vorhandenen Eintrag ergänzen"), menu=vorhanden,
                          state=tk.NORMAL if gruppen else tk.DISABLED)
        try:
            menue.tk_popup(self.btn_ziel.winfo_rootx(), self.btn_ziel.winfo_rooty() - UIUtils.px(self, 50))
        finally:
            menue.grab_release()

    def zuordnen(self, i, ziel=None, schublade=None):
        """Ding `i` von Hand zuordnen: `ziel` = vorhandener Eintrag (wird ergänzt), sonst neuer Eintrag in `schublade`."""
        if schublade:
            self.dinge[i]["schublade"] = schublade
        self._ordne_zu(i, ziel)
        self._fuelle()
        self.tree.selection_set(f"d:{i}")

    # ---------------------------------------------------------------- Liste
    def _ding_text(self, i):
        d = self.dinge[i]
        return f"{HAKEN if i in self.dinge_an else OHNE_HAKEN} {d['schublade']}: {d['bezeichnung']}"

    def _ding_hinweise(self, i):
        """Was es mit dem Eintrag auf sich hat (Spalte „Wert“ seiner Zeile), "" = neuer Eintrag ohne Besonderheit."""
        d, hinweise = self.dinge[i], []
        if i in self.ziel:
            z = self.ziel[i]
            gleich = wissen_ki.kern(z["bezeichnung"]) == wissen_ki.kern(d["bezeichnung"])
            wiki = _("schon im Wiki") if gleich else _("schon im Wiki als „{name}“").format(name=z['bezeichnung'])
            hinweise.append(wiki + ", " + (_("wird ergänzt") if d["angaben"] else _("nur weiterer Beleg")))
        elif d["schublade"].casefold() not in {a["name"].casefold() for a in self.wiki.wissen.arten()}:
            hinweise.append(_("neue Schublade"))
        if d["schlecht"]:
            hinweise.append(_("Text schlecht erkannt"))
        elif d["aufgezaehlt"]:
            hinweise.append(_("aus einer Aufzählung (z.B. Briefkopf)"))
        return ", ".join(hinweise)

    @staticmethod
    def _merkmal_und_wert(a):
        return (a["merkmal"], a["wert"]) if "wert" in a else ("", a["text"])

    def _ids(self, doks):
        """Dokument-ID statt Titel in der Spalte „Dokument“ (Peter 19.11.2026: kurz und eindeutig); bei mehreren die
        erste und die Zahl der übrigen - mehr passt nicht in die Spalte, alle stehen im Rechtsklick-Menü."""
        return (self._kid_id(doks[0]) or _("(noch ohne ID)")) + (f" +{len(doks) - 1}" if len(doks) > 1 else "")

    def _fuelle(self):
        self.tree.delete(*self.tree.get_children())
        for i, d in enumerate(self.dinge):
            an = i in self.dinge_an
            self.tree.insert("", tk.END, iid=f"d:{i}", text=self._ding_text(i), open=True,
                             tags=("ding",) if an else ("ding", "aus"),
                             values=(self._ding_hinweise(i), "", self._ids(d["doks"])))

            def ids(a, d=d):
                return self._ids([dok for dok, _z in quellen(a)]) if len(d["doks"]) > 1 else ""
            for j, a in enumerate(d["angaben"]):
                hakt = (i, j) in self.angaben_an
                merkmal, wert = self._merkmal_und_wert(a)
                self.tree.insert(f"d:{i}", tk.END, iid=f"a:{i}:{j}", tags=() if an and hakt else ("aus",),
                                 text=f"{HAKEN if hakt else OHNE_HAKEN} {merkmal}",
                                 values=(wert, f"„{a['zitat']}“", ids(a)))
            for j, a in enumerate(d["bekannt"]):              # kein Haken: geht mit dem Eintrag als weiterer Beleg
                self.tree.insert(f"d:{i}", tk.END, iid=f"b:{i}:{j}", tags=("aus",), text=_("✓ {merkmal} (schon im Wiki)").format(merkmal=a['merkmal']),
                                 values=(a["wert"], f"„{a['zitat']}“", ids(a)))
        self._summe()

    def _schalte(self, iid):
        teile = iid.split(":")
        if teile[0] == "d":
            self.dinge_an ^= {int(teile[1])}
        elif teile[0] == "a":
            self.angaben_an ^= {(int(teile[1]), int(teile[2]))}
        else:
            return                                        # „schon im Wiki“ hat keinen Haken
        markiert = self.tree.selection()
        self._fuelle()
        if markiert and self.tree.exists(markiert[0]):
            self.tree.selection_set(markiert[0])

    def _klick(self, event):
        """Ein Klick in die erste Spalte hakt die Zeile an oder ab (und markiert sie); ein Klick in die anderen
        Spalten markiert nur. Das Dreieck zum Auf- und Zuklappen bleibt, was es ist."""
        zeile = self.tree.identify_row(event.y)
        if zeile and self.tree.identify_column(event.x) == "#0" and "indicator" not in str(
                self.tree.identify_element(event.x, event.y)):
            self.tree.selection_set(zeile)
            self._schalte(zeile)
            return "break"
        return None

    def _schalte_markierte(self):
        for zeile in self.tree.selection():
            self._schalte(zeile)

    def _summe(self):
        n = len(self.dinge_an)
        ohne = _("Nichts davon übernehmen") if self.dinge else _("Übernehmen")
        self.btn_uebernehmen.config(text=n_("{n} Eintrag übernehmen", "{n} Einträge übernehmen", n).format(n=n) if n else ohne,
                                    state=tk.NORMAL if self.dinge and not self._laeuft else tk.DISABLED,
                                    style="Accent.TButton" if n else "TButton")
        markiert = self.tree.selection()
        for knopf in (self.btn_name, self.btn_ziel):
            knopf.config(state=tk.NORMAL if markiert and markiert[0].startswith("d:") else tk.DISABLED)

    def _doppelklick(self):
        """Auf einen Eintrag: Bezeichnung ändern. Auf eine Angabe: ihr Dokument im Hauptfenster zeigen (Peter
        13.11.2026), zum Vergleichen mit dem Zitat."""
        markiert = self.tree.selection()
        if not markiert:
            return
        if markiert[0].startswith("d:"):
            self._umbenennen()
            return
        self._zeige(self._doks_der_zeile(markiert[0])[0])

    def _doks_der_zeile(self, iid):
        """Die Dokumente einer Zeile: bei einer Angabe ihres, bei einem Eintrag alle, aus denen er stammt."""
        teile = iid.split(":")
        d = self.dinge[int(teile[1])]
        if teile[0] == "d":
            return list(d["doks"])
        return [dok for dok, _z in quellen(d["angaben" if teile[0] == "a" else "bekannt"][int(teile[2])])]

    def _zeige(self, dok):
        """Das Dokument im Hauptfenster zeigen, zum Vergleichen mit dem Zitat."""
        folder_manager = getattr(self.app, "folder_manager", None)
        if folder_manager is None or not folder_manager.zeige_dokument(os.path.join(self.app.master_folder, dok["rel_path"])):
            mb.showinfo(_("Aus dem Dokument"), _("Das Dokument ist in der Sammlung nicht (mehr) zu finden."), parent=self)

    def _kopiere_id(self, dok):
        self.clipboard_clear()
        self.clipboard_append(self._kid_id(dok))

    def baue_menue(self, iid):
        """Rechtsklick (Peter 19.11.2026: Angaben am Dokument überprüfen): Dokument zeigen, Dokument-ID kopieren - bei
        mehreren Dokumenten je eines als Untermenü. :return: das Menü (zum Testen getrennt vom Aufklappen)"""
        doks = self._doks_der_zeile(iid)
        menue = tk.Menu(self, tearoff=0)
        if len(doks) == 1:
            dok = doks[0]
            menue.add_command(label=_("Dokument zeigen"), command=lambda: self._zeige(dok))
            menue.add_command(label=_("Dokument-ID kopieren ({id})").format(id=self._ids([dok])),
                              command=lambda: self._kopiere_id(dok),
                              state=tk.NORMAL if self._kid_id(dok) else tk.DISABLED)
            return menue
        zeigen, kopieren = tk.Menu(menue, tearoff=0), tk.Menu(menue, tearoff=0)
        for dok in doks:
            zeigen.add_command(label=self._ids([dok]), command=lambda dok=dok: self._zeige(dok))
            kopieren.add_command(label=self._ids([dok]), command=lambda dok=dok: self._kopiere_id(dok),
                                 state=tk.NORMAL if self._kid_id(dok) else tk.DISABLED)
        menue.add_cascade(label=_("Dokument zeigen"), menu=zeigen)
        menue.add_cascade(label=_("Dokument-ID kopieren"), menu=kopieren)
        return menue

    def _menue(self, event):
        zeile = self.tree.identify_row(event.y)
        if not zeile:
            return
        self.tree.selection_set(zeile)
        self.baue_menue(zeile).tk_popup(event.x_root, event.y_root)

    def _umbenennen(self):
        markiert = self.tree.selection()
        if not markiert or not markiert[0].startswith("d:"):
            return
        i = int(markiert[0][2:])
        name = simpledialog.askstring(_("Bezeichnung ändern"), _("Wie soll der Eintrag heißen?"),
                                      initialvalue=self.dinge[i]["bezeichnung"], parent=self)
        name = " ".join((name or "").split())
        if not name or name == self.dinge[i]["bezeichnung"]:
            return
        self.dinge[i]["bezeichnung"] = name
        if i not in self.ziel:                            # heißt er jetzt wie ein vorhandener, wird der ergänzt
            self._ordne_zu(i, wissen_ki.finde_eintrag(name, self.wiki.wissen.liste()))
        self._fuelle()
        self.tree.selection_set(f"d:{i}")

    # ---------------------------------------------------------------- Übernehmen
    def _nur_viele(self, d, dok, ziel):
        """Trägt das Dokument nur Angaben, die der Eintrag schon aus vielen Dokumenten kennt (die eigene Adresse)? Dann
        wird es nicht Beleg des Eintrags (wie `wissen.angabe_hinzu`, Peter 19.11.2026)."""
        seine = [a for a in d["alle"] if any(x == dok for x, _z in quellen(a))]
        da = [wissen_ki.bekannte_angabe(a, ziel) for a in seine]
        return bool(da) and all(x is not None and len(x["quellen"]) >= wissen.MAX_BELEG_QUELLEN for x in da)

    def _uebernehmen(self):
        if not self.dinge or self._laeuft:
            return
        w = self.wiki
        if not w._weiter_trotz_aenderung():               # ungespeicherte Eingaben im Wiki: Nutzer hat abgebrochen
            return
        kid_ids, je_dok, erster = {}, collections.defaultdict(list), None
        zahlen = collections.Counter()
        self._vergib_ids()                                # auch für Abgelehntes und „gelesen“

        def kid_id(dok):
            if dok["rel_path"] not in kid_ids:
                kid_ids[dok["rel_path"]] = self._vergib_id(dok)
                zahlen["ohne_id"] += not kid_ids[dok["rel_path"]]
            return kid_ids[dok["rel_path"]]

        def datum(dok):
            """Dokumentdatum der Quelle (ordnet den Verlauf im Wiki), '' ohne."""
            if dok["rel_path"] not in daten:
                daten[dok["rel_path"]] = (PDFHandler.get_metadata(os.path.join(self.app.master_folder, dok["rel_path"]))
                                          .get("KID_DokumentenDatum") or "").strip()
            return daten[dok["rel_path"]]
        daten = {}

        for i in sorted(self.dinge_an):
            d = self.dinge[i]
            try:
                ziel = self.ziel.get(i)
                jetzt = w.wissen.lade(ziel["id"]) if ziel is not None else None
                if jetzt is not None:
                    eintrag_id = ziel["id"]
                    zahlen["ergaenzt"] += 1
                else:
                    eintrag_id = w.wissen.speichere(d["schublade"], d["bezeichnung"])
                    zahlen["neu"] += 1
                for dok in d["doks"]:
                    if kid_id(dok) and not (jetzt is not None and self._nur_viele(d, dok, jetzt)):
                        zahlen["belege"] += w.wissen.beleg_hinzu(eintrag_id, kid_id(dok), dok["titel"])
                    je_dok[dok["rel_path"]].append(eintrag_id)
                for a in [a for j, a in enumerate(d["angaben"]) if (i, j) in self.angaben_an] + d["bekannt"]:
                    angabe = (a["merkmal"], a["wert"]) if "wert" in a else a["text"]
                    for dok, zitat in quellen(a):         # steht die Angabe schon da, kommt nur die Quelle dazu
                        kid = kid_id(dok)
                        neu = w.wissen.angabe_hinzu(eintrag_id, angabe, kid, dok["titel"] if kid else "",
                                                    zitat if kid else "", datum(dok) if kid else "")
                        zahlen["angaben"] += neu is not None
                        zahlen["quellen"] += neu is None and bool(kid)
            except wissen.Eingabefehler as fehler:
                mb.showwarning(_("Aus dem Dokument"), _("„{name}“ ließ sich nicht übernehmen:").format(
                    name=d['bezeichnung']) + f"\n{fehler}", parent=self)
                continue
            erster = erster or eintrag_id
        # Was abgehakt blieb, ist abgelehnt - je Dokument gemerkt (schlecht erkannte, nie angehakte zählen nicht)
        abgelehnt = collections.defaultdict(list)
        for i, d in enumerate(self.dinge):
            if i not in self.dinge_an and (d["schlecht"] or d["aufgezaehlt"]):
                continue
            for j, a in enumerate(d["angaben"]):
                if i not in self.dinge_an or (i, j) not in self.angaben_an:
                    for dok, zitat in quellen(a):
                        abgelehnt[self._kid_id(dok)].append(dict(a, zitat=zitat))
        for kid, angaben in abgelehnt.items():
            zahlen["abgelehnt"] += w.wissen.ablehnen(kid, angaben)
        if self.var_verbinden.get():
            for ids in je_dok.values():
                for n, a in enumerate(ids):
                    for b in ids[n + 1:]:
                        if a != b:
                            zahlen["verbunden"] += w.wissen.verbinde(a, b)
            # Ausgeblendete nur mit Übernommenem verbinden, nie untereinander: Was der Mensch getrennt hat, bleibt getrennt
            for doks, alt, vorgehakt in self.ausgeblendet:
                if not vorgehakt or w.wissen.lade(alt) is None:
                    continue
                for a in {a for dok in doks for a in je_dok.get(dok["rel_path"], ())} - {alt}:
                    zahlen["verbunden"] += w.wissen.verbinde(a, alt)
        self._log(f"Wiki-KI: {zahlen['neu']} Einträge neu, {zahlen['ergaenzt']} ergänzt, {zahlen['angaben']} Angaben, "
                  f"{zahlen['quellen']} weitere Quellen, {zahlen['belege']} Belege, {zahlen['verbunden']} Verbindungen, {zahlen['abgelehnt']} abgelehnt gemerkt")
        self._merke_gelesen()
        if zahlen["ohne_id"]:
            mb.showwarning(_("Aus dem Dokument"), n_(
                "{n} Dokument ließ sich nicht als Beleg eintragen: Es bekommt keine Dokument-ID (schreibgeschützt oder "
                "gerade geöffnet?). Die Angaben stehen ohne Zitat im Wiki.",
                "{n} Dokumente ließen sich nicht als Beleg eintragen: Sie bekommen keine Dokument-ID (schreibgeschützt "
                "oder gerade geöffnet?). Die Angaben stehen ohne Zitat im Wiki.", zahlen['ohne_id']).format(
                n=zahlen['ohne_id']), parent=self)
        if erster and w.winfo_exists():
            w.nach_aenderung(erster)
        self._schliessen()

    # ---------------------------------------------------------------- Schließen, Protokoll
    def _schliessen(self):
        if self._laeuft:
            self.lauf.abbrechen.set()                     # das laufende Dokument liest die KI noch zu Ende
        self.destroy()

    def destroy(self):
        if getattr(self, "_after", None) is not None:     # sonst feuert das Abholen nach dem Schließen ins Leere
            self.after_cancel(self._after)
            self._after = None
        if getattr(self, "_laeuft", False):
            self.lauf.abbrechen.set()
        if getattr(self, "_pausiert", False):             # Vollautomatik nie angehalten zurücklassen
            self._pausiert = False
            self._dienst.fortsetzen()
        super().destroy()

    def _log(self, text, stufe="info"):
        """Nur Zahlen, nie Namen oder Werte (Datenschutz)."""
        logger = getattr(self.app, "logger", None)
        if logger is not None:
            getattr(logger, stufe)(text)
