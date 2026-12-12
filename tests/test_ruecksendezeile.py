"""Rücksendezeile nach DIN 5008 als Absender-Vorschlag (Peter 09.12.2026: „Ok, als Vorschlag einbauen“)."""
import os
import shutil
import tempfile
import unittest

import auto_pilot
from ablage_ausfuehren import unsicher_unterordner
from ordner_finden import ruecksende_name
from pdf_handler import PDFHandler
from tests import plattform
from tests.test_auto_pilot import VORHANDENE_ORDNER, _ki_antwort

ZEILE = "Gentilia Versicherung AG, Musterstraße 1, 12345 Musterstadt"


class TestName(unittest.TestCase):

    def test_kleine_zeile_ueber_dem_anschriftfeld(self):
        zeilen = [("Gentilia", 120, 15, 20),                         # Briefkopf rechts oben
                  (ZEILE, 25, 50, 7),                                 # Rücksendezeile Form B
                  ("Herrn Max Mustermann", 25, 58, 11), ("Musterweg 3, 54321 Musterdorf", 25, 66, 11)]
        self.assertEqual(ruecksende_name(zeilen), "Gentilia Versicherung AG")

    def test_ausserhalb_der_zone_oder_ohne_name(self):
        self.assertEqual(ruecksende_name([(ZEILE, 25, 120, 7)]), "")                 # mitten im Text
        self.assertEqual(ruecksende_name([(ZEILE, 140, 50, 7)]), "")                 # rechte Spalte
        self.assertEqual(ruecksende_name([("Musterstraße 1, 12345 Musterstadt", 25, 50, 7)]), "")   # nur Anschrift
        self.assertEqual(ruecksende_name([("Bay. LfSt, Postfach 1, 12345 Musterstadt", 25, 50, 7)]), "")   # Kürzel
        self.assertEqual(ruecksende_name([]), "")

    def test_kleinste_schrift_gewinnt(self):
        # die eigene Anschrift (groß, mit Komma) liegt auch in der Zone - die Rücksendezeile ist kleiner
        self.assertEqual(ruecksende_name([("Max Mustermann, Musterweg 3, 54321 Musterdorf", 25, 60, 11),
                                          (ZEILE, 25, 50, 7)]), "Gentilia Versicherung AG")


class TestLageAusDemPdf(unittest.TestCase):

    def test_zeile_mit_millimetern(self):
        import fitz
        ordner = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, ordner, True)
        pfad = os.path.join(ordner, "brief.pdf")
        doc = fitz.open()
        seite = doc.new_page(width=595.28, height=841.89)                    # A4
        mm = 72 / 25.4
        seite.insert_text((25 * mm, 50 * mm), ZEILE, fontsize=7)
        doc.save(pfad)
        doc.close()
        zeilen = PDFHandler.zeilen_mit_lage(pfad)
        self.assertEqual(len(zeilen), 1)
        text, x, y, groesse = zeilen[0]
        self.assertEqual(text, ZEILE)
        self.assertAlmostEqual(x, 25, delta=1)
        self.assertAlmostEqual(y, 48, delta=3)                                 # Oberkante der Zeile
        self.assertAlmostEqual(groesse, 7, delta=0.5)
        self.assertEqual(ruecksende_name(zeilen), "Gentilia Versicherung AG")
        self.assertEqual(PDFHandler.zeilen_mit_lage(os.path.join(ordner, "fehlt.pdf")), [])


class TestVorschlag(unittest.TestCase):

    def test_ohne_ki_absender_vorgewaehlt_aber_unsicher(self):
        e = auto_pilot.baue_entscheidung("dok.pdf", _ki_antwort(absender=""), VORHANDENE_ORDNER,
                                         ruecksendezeile="Gentilia Versicherung AG")
        self.assertFalse(e["sicher"])
        self.assertEqual(e["zielordner"], plattform.pfad("A - B - C\\Gentilia"))
        grund = [p for p in e["probleme"] if p.startswith(auto_pilot._PROBLEM_RUECKSENDEZEILE)]
        self.assertEqual(len(grund), 1, e["probleme"])
        self.assertEqual(unsicher_unterordner(e["probleme"]), "Absender")
        # ein Klick auf den Zielordner bestätigt den Vorschlag
        bestaetigt = auto_pilot.wende_zielordner_an(e, e["zielordner"], VORHANDENE_ORDNER)
        self.assertTrue(bestaetigt["sicher"], bestaetigt["probleme"])

    def test_vom_lesen_bis_zur_entscheidung(self):
        gelesen = {"pdf_path": "dok.pdf", "png": b"x", "schreibschutz": None, "ki_antwort": _ki_antwort(absender=""),
                   "ruecksendezeile": "Gentilia Versicherung AG"}
        e = auto_pilot.entscheide_gelesen(gelesen, VORHANDENE_ORDNER, "")
        self.assertEqual(e["zielordner"], plattform.pfad("A - B - C\\Gentilia"))
        self.assertFalse(e["sicher"])

    def test_ki_absender_hat_vorrang(self):
        mit = auto_pilot.baue_entscheidung("dok.pdf", _ki_antwort(), VORHANDENE_ORDNER, ruecksendezeile="Andere GmbH")
        ohne = auto_pilot.baue_entscheidung("dok.pdf", _ki_antwort(), VORHANDENE_ORDNER)
        self.assertEqual((mit["zielordner"], mit["sicher"], mit["probleme"]),
                         (ohne["zielordner"], ohne["sicher"], ohne["probleme"]))


if __name__ == "__main__":
    unittest.main()
