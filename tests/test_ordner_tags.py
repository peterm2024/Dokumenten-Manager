"""Ordner-Tags (KONZEPT_TAGS_FUER_VIELE Teil B, Bauschritt 1): Speichern, Vererbung, Umbenennen, Vorschläge."""
import os
import shutil
import tempfile
import unittest

import app_paths
import ordner_tags as ot
from tests import plattform


class TestRegeln(unittest.TestCase):
    E = {"Versicherung": ["Versicherung"], "Versicherung/Muster AG": ["Haftpflicht", "versicherung"],
         "Wohnen/Musterstraße 1": ["Musterstraße 1"]}

    def test_schluessel(self):
        self.assertEqual(ot.schluessel("A\\B\\"), "A/B")
        self.assertEqual(ot.schluessel("./A/B"), "A/B")
        self.assertEqual(ot.schluessel("."), "")
        self.assertEqual(ot.schluessel(""), "")

    def test_unterordner_erben(self):
        self.assertEqual(ot.tags_fuer(self.E, "Versicherung\\Muster AG"), ["Versicherung", "Haftpflicht"])
        self.assertEqual(ot.tags_fuer(self.E, "Versicherung/Muster AG/2024"), ["Versicherung", "Haftpflicht"])
        self.assertEqual(ot.geerbte(self.E, "Versicherung/Muster AG"), [])               # hat es selbst auch
        self.assertEqual(ot.geerbte(self.E, "Versicherung/Muster AG/2024"), ["Versicherung", "Haftpflicht"])
        self.assertEqual(ot.eigene(self.E, "versicherung/MUSTER ag"), ["Haftpflicht", "versicherung"])   # Groß/klein egal
        self.assertEqual(ot.tags_fuer(self.E, "Gesundheit"), [])
        self.assertEqual(ot.tags_fuer(self.E, "Versicherungsmakler"), [])        # nur ganze Ordnernamen

    def test_setzen_und_entfernen(self):
        neu = ot.mit_tags(self.E, "Gesundheit", ["Arzt", " arzt ", ""])
        self.assertEqual(neu["Gesundheit"], ["Arzt"])
        self.assertNotIn("Gesundheit", self.E)                                     # Original bleibt
        self.assertNotIn("Versicherung", ot.mit_tags(self.E, "versicherung", []))

    def test_umbenennen_nimmt_unterordner_mit(self):
        neu = ot.umbenannt(self.E, "Versicherung", "Versicherungen")
        self.assertEqual(sorted(neu), ["Versicherungen", "Versicherungen/Muster AG", "Wohnen/Musterstraße 1"])
        neu = ot.umbenannt({"A/B": ["x"], "A/Bx": ["y"]}, "A/B", "A/C")
        self.assertEqual(neu, {"A/C": ["x"], "A/Bx": ["y"]})                      # ähnlicher Name bleibt
        self.assertEqual(ot.umbenannt(self.E, "", "X"), self.E)                     # die Sammlung selbst nie

    def test_vorschlaege(self):
        listen = [["Versicherung", "Haftpflicht"]] * 9 + [["Versicherung"]]
        self.assertEqual(ot.vorschlaege(listen), [("Versicherung", 10), ("Haftpflicht", 9)])
        self.assertEqual(ot.vorschlaege([["a"], ["a"]]), [])                        # unter 3 Dokumenten keine
        self.assertEqual(ot.vorschlaege([["a"], ["a"], ["b"]]), [])                 # 2 von 3 < 90 %
        self.assertEqual(ot.vorschlaege([["Arzt"], ["arzt"], ["Arzt"]]), [("Arzt", 3)])   # häufigste Schreibweise

    def test_ergaenzen(self):
        self.assertEqual(ot.ergaenzt(["Rechnung"], ["rechnung", "Gas"]), (["Rechnung", "Gas"], True))
        self.assertEqual(ot.ergaenzt(["Rechnung", "Gas"], ["gas"]), (["Rechnung", "Gas"], False))


class TestDatei(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.master = os.path.join(self.tmp, "Sammlung")
        os.makedirs(os.path.join(self.master, "Versicherung", "Muster AG"))
        os.makedirs(app_paths.data_dir(self.master), exist_ok=True)

    def test_speichern_und_laden(self):
        self.assertEqual(ot.lade(self.master), {})                                  # keine Datei
        self.assertTrue(ot.speichere(self.master, {"Versicherung\\Muster AG": ["Haftpflicht"], "Leer": []}))
        self.assertEqual(ot.lade(self.master), {"Versicherung/Muster AG": ["Haftpflicht"]})
        with open(app_paths.ordner_tags_path(self.master), encoding="utf-8") as f:
            self.assertIn('"Versicherung/Muster AG"', f.read())                       # NAS liest dieselbe Datei

    def test_beschaedigte_datei_gibt_leere_regeln(self):
        with open(app_paths.ordner_tags_path(self.master), "w", encoding="utf-8") as f:
            f.write("{kaputt")
        self.assertEqual(ot.lade(self.master), {})

    def test_umbenennen_in_kid_fuehrt_die_datei_nach(self):
        ot.speichere(self.master, {"Versicherung": ["Versicherung"], "Versicherung/Muster AG": ["Haftpflicht"]})
        alt = os.path.join(self.master, "Versicherung")
        neu = os.path.join(self.master, "Versicherungen")
        os.rename(alt, neu)
        self.assertTrue(ot.ordner_umbenannt(self.master, alt, neu))
        self.assertEqual(ot.tags_fuer(ot.lade(self.master), "Versicherungen/Muster AG"), ["Versicherung", "Haftpflicht"])
        self.assertFalse(ot.ordner_umbenannt(self.master, os.path.join(self.master, "Gibtsnicht"),
                                             os.path.join(self.master, "Auch")))    # nichts betroffen


class TestAnwenden(unittest.TestCase):
    E = {"Versicherung": ["Versicherung"], "Versicherung/Muster AG": ["Haftpflicht"]}
    ELTERN = {"haftpflicht": ["Versicherung"], "gas": ["Energie"]}

    def test_oberkategorien_davor(self):
        self.assertEqual(ot.mit_oberkategorien(["Haftpflicht", "Gas"], self.ELTERN),
                         ["Versicherung", "Haftpflicht", "Energie", "Gas"])
        self.assertEqual(ot.mit_oberkategorien(["Neu"], None), ["Neu"])

    def test_plan_nur_wo_sich_etwas_aendert(self):
        a = "Versicherung\\Muster AG\\a.pdf"                                        # Windows-Trenner wie im Index
        doks = [(a, ["Rechnung"]),
                ("Versicherung/Muster AG/2024/b.pdf", ["Versicherung", "Haftpflicht"]),   # hat schon alles
                ("Versicherung/c.pdf", []),
                ("Gesundheit/d.pdf", [])]                                                        # keine Regel
        plan = ot.plan_anwenden(doks, self.E, self.ELTERN)
        self.assertEqual(plan, [(a, ["Rechnung", "Versicherung", "Haftpflicht"]),
                                ("Versicherung/c.pdf", ["Versicherung"])])

    def test_dokument_direkt_in_der_sammlung(self):
        self.assertEqual(ot.plan_anwenden([("a.pdf", [])], {"": ["Alles"]}), [("a.pdf", ["Alles"])])


class TestDokumenteImOrdner(unittest.TestCase):
    def test_nur_ordner_und_unterordner_ohne_papierkorb(self):
        import types
        import ordner_tags_fenster as fenster
        master = plattform.pfad("C:\\Sammlung")
        a = os.path.join("Versicherung", "a.pdf")
        b = os.path.join("Versicherung", "Muster AG", "b.pdf")
        doks = [{"rel_path": a, "keywords": "Rechnung, Gas"},
                {"rel_path": b, "keywords": "---"},
                {"rel_path": os.path.join("Versicherungsmakler", "c.pdf"), "keywords": ""},   # nur ähnlicher Name
                {"rel_path": os.path.join("Gesundheit", "d.pdf"), "keywords": ""}]
        app = types.SimpleNamespace(master_folder=master,
                                    search_manager=types.SimpleNamespace(_iter_documents=lambda m: doks))
        gefunden = fenster.dokumente_im_ordner(app, os.path.join(master, "Versicherung"))
        self.assertEqual(gefunden, [(a, ["Rechnung", "Gas"]), (b, [])])
        self.assertEqual(len(fenster.dokumente_im_ordner(app, master)), 4)          # die ganze Sammlung


if __name__ == "__main__":
    unittest.main()
