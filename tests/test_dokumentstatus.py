"""Dokumentstatus (Etappe 17 Schritt 2, KONZEPT_DOKUMENTSTATUS.md): Feld KID_STATUS im PDF und Spalte im Index.
Nur synthetische Daten."""
import os
import shutil
import sqlite3
import tempfile
import tkinter as tk
import types
import unittest
from tkinter import ttk
from unittest.mock import MagicMock, patch

import fitz

import app_paths
import dokument_eigenschaften as de
import dokumentstatus
import layout_builder
import status_feld
import suchsyntax
from index_manager import IndexManager
from pdf_handler import PDFHandler
from search_manager import SearchManager
from status_feld import StatusFeld


def leeres_pdf(pfad, text="Rechnung Musterfirma"):
    doc = fitz.open()
    doc.new_page().insert_text((72, 72), text)
    doc.save(pfad)
    doc.close()


def status(pfad):
    return PDFHandler.get_metadata(pfad)["KID_Status"]


class TestFeldImPdf(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.pfad = os.path.join(self.tmp, "rechnung.pdf")
        leeres_pdf(self.pfad)

    def test_ohne_status_leer(self):
        self.assertEqual(status(self.pfad), "")
        self.assertEqual(PDFHandler.get_document_info(self.pfad)["KID_Status"], "")

    def test_setzen_und_lesen(self):
        PDFHandler.write_custom_metadata(self.pfad, {"KID_Status": "Bezahlen"}, still=True)
        self.assertEqual(status(self.pfad), "Bezahlen")
        self.assertEqual(PDFHandler.get_document_info(self.pfad)["KID_Status"], "Bezahlen")

    def test_bleibt_bei_jedem_anderen_speichern(self):
        PDFHandler.write_custom_metadata(self.pfad, {"KID_Status": "Einreichen"}, still=True)
        PDFHandler.save_metadata(self.pfad, "Arztrechnung", "Arzt", still=True)
        self.assertEqual(status(self.pfad), "Einreichen")
        PDFHandler.write_custom_metadata(self.pfad, {"KID_Grund": "", "KID_Absender": "Musterpraxis"}, still=True)
        self.assertEqual(status(self.pfad), "Einreichen")
        PDFHandler.schreibe_gelesen(self.pfad, "x")                    # auch die Lesung vom NAS lässt ihn stehen
        self.assertEqual(status(self.pfad), "Einreichen")

    def test_bewusst_leeren_und_aendern(self):
        PDFHandler.write_custom_metadata(self.pfad, {"KID_Status": "Offen"}, still=True)
        PDFHandler.write_custom_metadata(self.pfad, {"KID_Status": "Erledigt"}, still=True)
        self.assertEqual(status(self.pfad), "Erledigt")
        PDFHandler.write_custom_metadata(self.pfad, {"KID_Status": ""}, still=True)
        self.assertEqual(status(self.pfad), "")

    def test_trennzeichen_zerstoert_keine_anderen_felder(self):
        PDFHandler.write_custom_metadata(self.pfad, {"KID_Status": "In Arbeit|KID_ID:FALSCH\n"}, still=True)
        self.assertEqual(status(self.pfad), "In Arbeit KID_ID:FALSCH")
        self.assertNotEqual(PDFHandler.get_metadata(self.pfad)["KID_ID"], "FALSCH")


class TestIndex(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.master = os.path.join(self.tmp, "KID")
        os.makedirs(self.master)
        app = MagicMock()
        app.master_folder = self.master
        app.config.get.side_effect = lambda key, default=None: default
        self.manager = IndexManager(app)
        self.addCleanup(self.manager.close)
        self.pfad = os.path.join(self.master, "rechnung.pdf")
        leeres_pdf(self.pfad)

    def test_suche_und_ordnerliste_kennen_den_status(self):
        PDFHandler.write_custom_metadata(self.pfad, {"KID_Status": "Bezahlen"}, still=True)
        self.assertEqual(self.manager.iter_documents()[0]["status"], "Bezahlen")
        self.assertEqual(self.manager.metadaten([self.pfad])[self.pfad]["KID_Status"], "Bezahlen")
        with patch("index_manager.PDFHandler.get_metadata") as lesen:     # zweites Mal aus dem Index
            self.assertEqual(self.manager.iter_documents()[0]["status"], "Bezahlen")
            self.assertEqual(self.manager.metadaten([self.pfad])[self.pfad]["KID_Status"], "Bezahlen")
        lesen.assert_not_called()
        PDFHandler.write_custom_metadata(self.pfad, {"KID_Status": "Erledigt"}, still=True)
        self.assertEqual(self.manager.iter_documents()[0]["status"], "Erledigt")

    def test_alte_index_datei_bekommt_die_spalte_ohne_neu_zu_lesen(self):
        """Ein Index von gestern (alle Spalten bis richtung): Spalte nachgetragen, frische Zeilen gelten weiter."""
        self.manager.iter_documents()
        self.manager.close()
        pfad = app_paths.index_path(self.master)
        con = sqlite3.connect(pfad)
        con.execute("ALTER TABLE files DROP COLUMN status")
        con.commit()
        con.close()
        with patch("index_manager.PDFHandler.get_metadata") as lesen:
            self.assertEqual(self.manager.iter_documents()[0]["status"], "")
        lesen.assert_not_called()



class TestWerteliste(unittest.TestCase):
    def test_ohne_einstellung_die_startliste(self):
        self.assertEqual(dokumentstatus.werte(None), list(dokumentstatus.STARTLISTE))
        self.assertIn("Abgelehnt", dokumentstatus.STARTLISTE)      # Peter 05.12.2026: bleibt
        self.assertEqual(dokumentstatus.werte(["Offen", " offen ", "", 3, "Prüfen"]), ["Offen", "Prüfen"])
        self.assertEqual(dokumentstatus.werte([]), [])             # bewusst geleert bleibt leer

    def test_bereinigen(self):
        self.assertEqual(dokumentstatus.bereinige("  in   arbeit ", dokumentstatus.STARTLISTE), "In Arbeit")
        self.assertEqual(dokumentstatus.bereinige("Steuer|2025"), "Steuer 2025")
        self.assertEqual(dokumentstatus.bereinige("   "), "")
        self.assertEqual(len(dokumentstatus.bereinige("x" * 100)), dokumentstatus.MAX_ZEICHEN)

    def test_neuer_wert(self):
        self.assertEqual(dokumentstatus.mit_neuem_wert(["Offen"], "Prüfen"), ["Offen", "Prüfen"])
        self.assertIsNone(dokumentstatus.mit_neuem_wert(["Offen"], "offen"))
        self.assertIsNone(dokumentstatus.mit_neuem_wert(["Offen"], ""))

    def test_verschieben(self):
        liste = ["Offen", "Bezahlen", "Erledigt"]
        self.assertEqual(dokumentstatus.verschoben(liste, 1, -1), (["Bezahlen", "Offen", "Erledigt"], 0))
        self.assertEqual(dokumentstatus.verschoben(liste, 1, 1), (["Offen", "Erledigt", "Bezahlen"], 2))
        self.assertEqual(dokumentstatus.verschoben(liste, 0, -1), (liste, 0))       # am Rand unverändert
        self.assertEqual(dokumentstatus.verschoben(liste, 2, 1), (liste, 2))
        self.assertEqual(liste, ["Offen", "Bezahlen", "Erledigt"])                 # Original bleibt

    def test_umbenennen(self):
        liste = ["Offen", "Bezahlen"]
        self.assertEqual(dokumentstatus.umbenannt(liste, 1, "  zahlen "), ["Offen", "zahlen"])
        self.assertEqual(dokumentstatus.umbenannt(liste, 0, "OFFEN"), ["OFFEN", "Bezahlen"])   # nur Schreibweise
        self.assertIsNone(dokumentstatus.umbenannt(liste, 1, "offen"))           # gibt es schon
        self.assertIsNone(dokumentstatus.umbenannt(liste, 1, "   "))
        self.assertIsNone(dokumentstatus.umbenannt(liste, 5, "Neu"))
        self.assertEqual(dokumentstatus.umbenannt(liste, 1, "a|b"), ["Offen", "a b"])

    def test_loeschen(self):
        self.assertEqual(dokumentstatus.ohne(["Offen", "Bezahlen", "Erledigt"], 1), ["Offen", "Erledigt"])
        self.assertEqual(dokumentstatus.ohne(["Offen"], 0), [])
        self.assertEqual(dokumentstatus.werte(dokumentstatus.ohne(["Offen"], 0)), [])   # bleibt leer


class TestAnzeige(unittest.TestCase):
    def test_spalte_wird_einmal_eingeblendet(self):
        sichtbar, gemerkt = layout_builder.neue_spalten_einblenden(["datum", "titel", "ordner"], [])
        self.assertEqual(sichtbar, ["datum", "titel", "status", "ordner"])
        self.assertEqual(gemerkt, ["status"])
        # einmal ausgeblendet bleibt ausgeblendet
        self.assertEqual(layout_builder.neue_spalten_einblenden(["datum"], ["status"]), (["datum"], ["status"]))
        self.assertEqual(layout_builder.neue_spalten_einblenden(["datum"], None)[0], ["datum", "status"])

    def test_eigenschaften_status_und_hinweis(self):
        info = {"seiten": 1, "KID_Status": "Bezahlen", "fehler": ""}
        e = de.sammle_eigenschaften(__file__, "x.pdf", lese_pdf=lambda p: info)
        self.assertEqual(e["dokumentstatus"], "Bezahlen")
        text = de.formatiere_eigenschaften(e)
        self.assertIn("Status:         Bezahlen", text)
        self.assertIn("Hinweis:        Unbearbeitet", text)        # die frühere Zeile „Status“

    def test_status_immer_sichtbar_und_beschriftungen_eindeutig(self):
        alt = {"immer": ["datum", "seiten"], "ausgeklappt": ["dokumentstatus"], "nie": []}
        self.assertIn("dokumentstatus", de.feldaufteilung(alt)["immer"])
        self.assertIn("dokumentstatus", de.feldaufteilung(None)["immer"])
        # Das Panel legt je Beschriftung EIN Label an - zwei gleiche Texte teilten sich eines
        texte = [bez for bez, _ in de.FELDER.values()]
        self.assertEqual(len(texte), len(set(texte)))


class _Config:
    def __init__(self):
        self.werte = {}

    def get(self, key, default=None):
        return self.werte.get(key, default)

    def set(self, key, value):
        self.werte[key] = value


class TestFeld(unittest.TestCase):
    """Das Feld schreibt nur den Status und nur in das Dokument, für das es gefüllt wurde."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.a = os.path.join(self.tmp, "a.pdf")
        self.b = os.path.join(self.tmp, "b.pdf")
        leeres_pdf(self.a)
        leeres_pdf(self.b)
        PDFHandler.save_metadata(self.a, "Titel A", "Tag A", still=True)
        self.root = tk.Tk()
        self.root.withdraw()
        self.addCleanup(self.root.destroy)
        spalten = ("datum", "titel", "tags", "name", "path", "ordner", "scan_zeit", "qualitaet", "erfasst", "status")
        tree = ttk.Treeview(self.root, columns=spalten)
        self.zeile = tree.insert("", "end", values=("", "Titel A", "Tag A", "a.pdf", "a.pdf", "", "", "", "", ""))
        self.app = types.SimpleNamespace(root=self.root, config=_Config(), logger=MagicMock(),
                                         master_folder=self.tmp, tree_files=tree, is_saving=False)
        self.feld = StatusFeld(self.app, tk.Frame(self.root))

    def tippe(self, text):
        self.feld._fokus_rein()                          # wie ein Klick ins Feld: der Platzhalter geht weg
        self.feld.entry.delete(0, tk.END)
        self.feld.entry.insert(0, text)

    def test_eingabe_gehoert_dem_bisherigen_dokument(self):
        self.feld.zeige(self.a, "")
        self.tippe("bezahlen")
        self.feld.zeige(self.b, "")                      # weitergeklickt, ohne Return
        self.assertEqual(status(self.a), "Bezahlen")     # Schreibweise aus der Liste
        self.assertEqual(status(self.b), "")
        self.assertEqual(self.feld.eingabe(), "")
        meta = PDFHandler.get_metadata(self.a)
        self.assertEqual((meta["title"], meta["keywords"]), ("Titel A", "Tag A"))   # sonst nichts angefasst
        self.assertEqual(self.app.tree_files.item(self.zeile, "values")[9], "Bezahlen")

    def test_platzhalter_nur_anzeige(self):
        """Peter 05.12.2026: ohne Status grau „– kein Status –“ - ins PDF kommt er nie."""
        self.feld.zeige(self.a, "")
        self.assertEqual(self.feld.entry.get(), dokumentstatus.LEER_IM_FELD)
        self.assertEqual(self.feld.eingabe(), "")
        self.feld._fokus_raus()                          # Verlassen speichert nichts
        self.feld.zeige(self.b, "")
        self.assertEqual(status(self.a), "")
        self.feld._fokus_rein()
        self.assertEqual(self.feld.entry.get(), "")      # angeklickt: leer zum Tippen
        self.feld._fokus_raus()
        self.assertEqual(self.feld.entry.get(), dokumentstatus.LEER_IM_FELD)
        self.feld.leeren()                               # kein Dokument: ganz leer
        self.assertEqual(self.feld.entry.get(), "")

    def test_liste_zeigt_strich_ohne_status(self):
        self.assertEqual(dokumentstatus.anzeige(""), dokumentstatus.LEER_IN_DER_LISTE)
        self.assertEqual(dokumentstatus.anzeige("Offen"), "Offen")
        PDFHandler.write_custom_metadata(self.a, {"KID_Status": "Offen"}, still=True)
        self.feld.zeige(self.a, "Offen")
        self.feld.waehle("")
        self.assertEqual(self.app.tree_files.item(self.zeile, "values")[9], dokumentstatus.LEER_IN_DER_LISTE)

    def test_unveraendert_wird_nicht_geschrieben(self):
        self.feld.zeige(self.a, "")
        with patch("status_feld.PDFHandler.write_custom_metadata") as schreiben:
            self.feld.uebernehmen()
            self.feld.leeren()
        schreiben.assert_not_called()

    def test_esc_stellt_zurueck_und_kein_status_leert(self):
        PDFHandler.write_custom_metadata(self.a, {"KID_Status": "Offen"}, still=True)
        self.feld.zeige(self.a, "Offen")
        self.tippe("Erledigt")
        self.feld.zurueck()
        self.feld.leeren()
        self.assertEqual(status(self.a), "Offen")
        self.feld.zeige(self.a, "Offen")
        self.feld.waehle("")
        self.assertEqual(status(self.a), "")

    def test_neuer_wert_kommt_in_die_liste(self):
        self.feld.zeige(self.a, "")
        self.tippe("Steuerberater")
        self.assertTrue(self.feld.uebernehmen())
        self.assertEqual(self.app.config.get(dokumentstatus.EINSTELLUNG_WERTE)[-1], "Steuerberater")

    def test_verschwundene_datei_wird_nicht_neu_angelegt(self):
        self.feld.zeige(self.a, "")
        os.remove(self.a)
        self.tippe("Offen")
        with patch("status_feld.PDFHandler.write_custom_metadata") as schreiben:    # kein Versuch, kein Fehlerfenster
            self.assertFalse(self.feld.uebernehmen())
        schreiben.assert_not_called()
        self.assertFalse(os.path.exists(self.a))
        self.assertEqual(self.feld.eingabe(), "")

class TestStatusImSuchfeld(unittest.TestCase):
    """Bauschritt 3: status:… im Suchfeld ist ein Filter, kein Suchbegriff (KONZEPT_DOKUMENTSTATUS Abschnitt 4)."""

    def test_trennen(self):
        f = suchsyntax.trenne_status
        self.assertEqual(f("status:offen"), ("", ["offen"]))
        self.assertEqual(f("Status:Bezahlen 2024 Arzt"), ("2024 Arzt", ["bezahlen"]))
        self.assertEqual(f('status:"In Arbeit" Kfz'), ("Kfz", ["in arbeit"]))
        self.assertEqual(f("status:* rechnung"), ("rechnung", ["*"]))
        self.assertEqual(f("status:"), ("", ["*"]))                       # leer = irgendein Status
        self.assertEqual(f("status:offen status:einr"), ("", ["offen", "einr"]))
        self.assertEqual(f("rechnung"), ("rechnung", []))
        self.assertEqual(f("xstatus:offen"), ("xstatus:offen", []))      # nur am Wortanfang

    def test_passt(self):
        p = suchsyntax.status_passt
        self.assertTrue(p("Einreichen", ["einr"]))
        self.assertTrue(p("In Arbeit", ["arbeit"]))                       # Anfang eines Wortes
        self.assertTrue(p("In Arbeit", ["in arbeit"]))
        self.assertFalse(p("Einreichen", ["reichen"]))                    # nicht mitten im Wort
        self.assertTrue(p("Prüfen", ["pruef"]))                           # Umlaute egal
        self.assertTrue(p("Offen", ["bezahlen", "offen"]))                # mehrere = ODER
        self.assertTrue(p("Termin", ["*"]))
        self.assertFalse(p("", ["*"]))                                    # ohne Status nie
        self.assertTrue(p("", []))                                        # ohne Filter immer

    def test_suchtext_fuer_einen_status(self):
        self.assertEqual(suchsyntax.status_suchtext("Offen"), "status:Offen")
        self.assertEqual(suchsyntax.status_suchtext("In Arbeit"), 'status:"In Arbeit"')
        text = suchsyntax.status_suchtext("In Arbeit")
        self.assertEqual(suchsyntax.trenne_status(text), ("", ["in arbeit"]))

    def test_split_terms_bleibt_fuer_die_mail_suche_unveraendert(self):
        self.assertEqual(suchsyntax.split_terms("status:offen"), ["status:offen"])


class TestSucheNachStatus(unittest.TestCase):
    def _suche(self, text, tags=()):
        app = MagicMock()
        app.use_ocr_var.get.return_value = False
        app.config.get.side_effect = lambda key, default=None: False if key == "use_index" else default
        manager = SearchManager(app)

        def dok(rel, titel, status, keywords=""):
            return {"rel_path": rel, "name": os.path.basename(rel), "title": titel, "keywords": keywords,
                    "kid_date": "2026-01-02", "creation_date": "", "scan_zeit_embedded": "", "kid_id": "",
                    "mtime": 0, "status": status}
        doks = [dok("A/arzt.pdf", "Rechnung Arzt", "Einreichen", "Arzt"),
                dok("B/strom.pdf", "Rechnung Strom", "Bezahlen"),
                dok("C/alt.pdf", "Rechnung alt", "Erledigt"),
                dok("D/brief.pdf", "Brief", "")]
        manager._iter_documents = lambda master: doks
        with tempfile.TemporaryDirectory() as master:
            return sorted(r[4] for r in manager.execute_search(master, text, "", "", list(tags)))

    def test_status_ueber_alle_ordner(self):
        self.assertEqual(self._suche("status:bezahlen"), ["B/strom.pdf"])
        self.assertEqual(self._suche("status:EINR"), ["A/arzt.pdf"])
        self.assertEqual(self._suche("status:*"), ["A/arzt.pdf", "B/strom.pdf", "C/alt.pdf"])

    def test_kombiniert_mit_suchwort_und_tag(self):
        self.assertEqual(self._suche("status:* strom"), ["B/strom.pdf"])
        self.assertEqual(self._suche("rechnung status:erledigt"), ["C/alt.pdf"])
        self.assertEqual(self._suche("status:*", tags=["arzt"]), ["A/arzt.pdf"])
        self.assertEqual(self._suche("status:offen"), [])

    def test_status_wort_ist_kein_suchbegriff(self):
        manager = SearchManager(MagicMock())
        manager._angezeigt = ("status:offen kfz", "", "", ())
        self.assertEqual(manager.aktive_suchbegriffe(), ["kfz"])          # Vorschau markiert nur „kfz“

    def test_suche_status_schreibt_ins_suchfeld_und_sucht(self):
        app = MagicMock()
        manager = SearchManager(app)
        manager.apply_filters = MagicMock()
        manager.suche_status("In Arbeit")
        app.entry_search.setze_text.assert_called_once_with('status:"In Arbeit"')
        manager.apply_filters.assert_called_once()
        manager.suche_status("")
        manager.apply_filters.assert_called_once()                        # ohne Status nichts


class TestStatusDerZeile(unittest.TestCase):
    class _Baum:
        def __init__(self, spalten, werte):
            self._spalten, self._werte = spalten, werte

        def __getitem__(self, schluessel):
            return self._spalten

        def item(self, iid, option):
            return self._werte

    def test_status_aus_der_zeile(self):
        spalten = ("datum", "titel", "tags", "name", "rel_path", "jahr", "scan", "erfasst", "x", "status")
        werte = ("01.01.2026", "T", "---", "a.pdf", "a.pdf", "2026", "", "", "", "Bezahlen")
        self.assertEqual(status_feld.status_der_zeile(self._Baum(spalten, werte), "i1"), "Bezahlen")
        werte = werte[:-1] + (dokumentstatus.LEER_IN_DER_LISTE,)
        self.assertEqual(status_feld.status_der_zeile(self._Baum(spalten, werte), "i1"), "")
        self.assertEqual(status_feld.status_der_zeile(self._Baum(spalten[:-1], werte[:-1]), "i1"), "")


class TestStatusFuerViele(unittest.TestCase):
    """Bauschritt 4: Rechtsklick „Status setzen ▸“ für die ganze Markierung (Aufbau wie TestFeld)."""

    def setUp(self):
        TestFeld.setUp(self)                              # derselbe Aufbau, ohne TestFelds Tests zu erben
        self.zeile_b = self.app.tree_files.insert("", "end", values=("", "", "", "b.pdf", "b.pdf", "", "", "", "", ""))
        PDFHandler.save_metadata(self.b, "Titel B", "Tag B", still=True)
        self.app.status_feld = self.feld

    def test_alle_markierten_bekommen_den_status_sonst_bleibt_alles(self):
        self.feld.zeige(self.b, "")                       # b ist gerade angezeigt
        with patch("status_feld.aktivitaet.erledigt") as erledigt:
            n = status_feld.setze_status_fuer(self.app, {self.a: "", self.b: ""}, "erledigt")
        self.assertEqual(n, 2)
        self.assertEqual((status(self.a), status(self.b)), ("Erledigt", "Erledigt"))   # Schreibweise der Liste
        meta = PDFHandler.get_metadata(self.b)
        self.assertEqual((meta["title"], meta["keywords"]), ("Titel B", "Tag B"))
        werte = [self.app.tree_files.item(z, "values")[9] for z in (self.zeile, self.zeile_b)]
        self.assertEqual(werte, ["Erledigt", "Erledigt"])
        self.assertEqual(self.feld.entry.get(), "Erledigt")  # das angezeigte Feld folgt
        erledigt.assert_called_once()

    def test_schon_gesetzte_werden_nicht_angefasst(self):
        with patch("status_feld.PDFHandler.write_custom_metadata", return_value=True) as schreiben:
            status_feld.setze_status_fuer(self.app, {self.a: "Offen", self.b: ""}, "Offen")
        self.assertEqual([c.args[0] for c in schreiben.call_args_list], [self.b])
        with patch("status_feld.PDFHandler.write_custom_metadata") as schreiben:
            self.assertEqual(status_feld.setze_status_fuer(self.app, {self.a: "Offen"}, "offen"), 0)
        schreiben.assert_not_called()

    def test_teilerfolg_meldet_die_zahlen(self):
        weg = os.path.join(self.tmp, "weg.pdf")
        echt = PDFHandler.write_custom_metadata
        with patch("status_feld.PDFHandler.write_custom_metadata",
                   side_effect=lambda p, d, still=False: False if p == self.b else echt(p, d, still=still)),                 patch("tkinter.messagebox.showwarning") as fenster:
            n = status_feld.setze_status_fuer(self.app, {self.a: "", self.b: "", weg: ""}, "Bezahlen")
        self.assertEqual(n, 1)
        self.assertEqual(status(self.a), "Bezahlen")
        text = fenster.call_args.args[1]
        self.assertIn("1 von 3", text)
        self.assertIn("1 ließen sich nicht schreiben", text)
        self.assertIn("1 gibt es an ihrem Ort nicht mehr", text)

    def test_feld_bleibt_wenn_das_gezeigte_nicht_markiert_war(self):
        self.feld.zeige(self.b, "")
        status_feld.setze_status_fuer(self.app, {self.a: ""}, "Offen")
        self.assertEqual(self.feld.eingabe(), "")
        self.assertEqual(self.feld.entry.get(), dokumentstatus.LEER_IM_FELD)

    def test_kein_status_fuer_alle(self):
        for pfad in (self.a, self.b):
            PDFHandler.write_custom_metadata(pfad, {"KID_Status": "Offen"}, still=True)
        status_feld.setze_status_fuer(self.app, {self.a: "Offen", self.b: "Offen"}, "")
        self.assertEqual((status(self.a), status(self.b)), ("", ""))

    def test_menue_werte_und_gemeinsamer_haken(self):
        menu = tk.Menu(self.root, tearoff=0)
        status_feld.fuelle_status_menue(self.app, menu, {self.a: "Termin", self.b: "Termin"})
        labels = [menu.entrycget(i, "label") for i in range(menu.index("end") + 1)
                  if menu.type(i) != "separator"]
        self.assertEqual(labels, list(dokumentstatus.STARTLISTE) + [status_feld.KEIN_STATUS])
        self.assertEqual(menu._var.get(), "Termin")
        status_feld.fuelle_status_menue(self.app, menu, {self.a: "Termin", self.b: ""})   # gemischt: kein Haken
        self.assertNotIn(menu._var.get(), dokumentstatus.STARTLISTE + ("",))
        self.assertEqual(menu.index("end") + 1, len(dokumentstatus.STARTLISTE) + 2)      # neu gefüllt, nicht angehängt



if __name__ == "__main__":
    unittest.main()
