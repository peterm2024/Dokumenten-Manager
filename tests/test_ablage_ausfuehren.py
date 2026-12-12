"""Unsichere Dokumente kommen nach Befund in einen Unterordner von 0_Unsicher (Peter 07./08.12.2026)."""
import os
import shutil
import tempfile
import unittest
from unittest.mock import patch

import ablage_ausfuehren as aa
import auto_pilot


class TestUnsicherUnterordner(unittest.TestCase):

    def test_vorrang_absender_vor_ordner_vor_datum(self):
        self.assertEqual(aa.unsicher_unterordner(["kein plausibles Dokumentdatum erkannt",
                                                  "Zweitmeinung zum Ordner: die KI hält 'X' für passender",
                                                  "Absender nur als Kürzel erkannt: 'HZ'"]), "Absender")
        self.assertEqual(aa.unsicher_unterordner(["kein plausibles Dokumentdatum erkannt",
                                                  "Ordner-Steckbrief: 1 Merkmal wie in 'X'"]), "Ordner")
        self.assertEqual(aa.unsicher_unterordner(["kein plausibles Dokumentdatum erkannt"]), "Datum")
        self.assertEqual(aa.unsicher_unterordner(["kein Titel erkannt"]), "Sonstiges")
        self.assertEqual(aa.unsicher_unterordner([auto_pilot.PROBLEM_ZURUECKGESTELLT]), "Sonstiges")
        self.assertEqual(aa.unsicher_unterordner([]), "Sonstiges")
        self.assertEqual(aa.UNSICHER_UNTERORDNER, ("Absender", "Ordner", "Datum", "Sonstiges"))

    def test_gleichlauf_mit_den_problemtexten_von_auto_pilot(self):
        """Ändert jemand einen Problemtext in auto_pilot, darf das Dokument nicht still in „Sonstiges“ rutschen."""
        for anfang in auto_pilot._ORDNER_PROBLEM_PRAEFIXE:
            self.assertIn(aa.unsicher_unterordner([anfang + " ..."]), ("Absender", "Ordner"), anfang)
        self.assertEqual(aa.unsicher_unterordner([auto_pilot._PROBLEM_ANLEITUNG]), "Ordner")
        self.assertEqual(aa.unsicher_unterordner([auto_pilot._PROBLEM_KEIN_DATUM]), "Datum")


class TestGelbeZeileBleibtImUnterordner(unittest.TestCase):
    """Peter 08.12.2026: Gelbe Zeilen der Ablage-Vorschau aus 0_Unsicher\\Absender landeten flach in 0_Unsicher."""

    def setUp(self):
        self.master = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.master, True)
        schreiben = patch.object(aa.PDFHandler, "write_custom_metadata", return_value=True)
        schreiben.start()
        self.addCleanup(schreiben.stop)

    def _liegt_in(self, *teile):
        ordner = os.path.join(self.master, "0_Unsicher", *teile[:-1])
        os.makedirs(ordner, exist_ok=True)
        pfad = os.path.join(ordner, teile[-1])
        open(pfad, "wb").close()
        return pfad

    def _ausfuehren(self, pfad, probleme):
        e = {"pdf_path": pfad, "sicher": False, "probleme": probleme, "titel": "Brief"}
        verschoben = []
        ergebnis = aa.fuehre_entscheidung_aus(e, self.master, lambda q, z: (verschoben.append(z), shutil.move(q, z)))
        self.assertTrue(ergebnis["erfolg"], ergebnis["fehler"])
        return ergebnis["neuer_pfad"], verschoben

    def test_gleicher_befund_bleibt_liegen(self):
        pfad = self._liegt_in("Absender", "brief.pdf")
        neu, verschoben = self._ausfuehren(pfad, ["kein Zielordner und kein Absender erkannt"])
        self.assertEqual((neu, verschoben), (pfad, []))

    def test_anderer_befund_wechselt_den_unterordner(self):
        pfad = self._liegt_in("Absender", "brief.pdf")
        neu, _ = self._ausfuehren(pfad, ["kein plausibles Dokumentdatum erkannt"])
        self.assertEqual(neu, os.path.join(self.master, "0_Unsicher", "Datum", "brief.pdf"))

    def test_flach_liegendes_kommt_in_den_unterordner(self):
        pfad = self._liegt_in("brief.pdf")
        neu, _ = self._ausfuehren(pfad, ["Zweitmeinung zum Ordner: die KI hält 'X' für passender (94%)"])
        self.assertEqual(neu, os.path.join(self.master, "0_Unsicher", "Ordner", "brief.pdf"))


class TestDatumTrotzUnsicher(unittest.TestCase):
    """Peter 08.12.2026: Ein gefundenes Datum kommt auch bei unsicher Abgelegtem ins PDF - außer das Datum ist das
    Problem. Tags und Dateiname bleiben, wie sie sind."""

    def setUp(self):
        self.master = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.master, True)
        self.pdf = os.path.join(self.master, "0_Posteingang", "scan.pdf")
        os.makedirs(os.path.dirname(self.pdf))
        open(self.pdf, "wb").close()

    def _geschrieben(self, probleme, datum="2005-06-20", im_pdf=None, **extra):
        e = dict({"pdf_path": self.pdf, "sicher": False, "probleme": probleme, "titel": "Brief", "datum": datum,
                  "tags": ["Rechnung"], "neuer_dateiname": "20050620_Brief.pdf"}, **extra)
        with patch.object(aa.PDFHandler, "write_custom_metadata", return_value=True) as schreiben, \
                patch.object(aa.PDFHandler, "get_metadata", return_value=im_pdf or {}):
            ergebnis = aa.fuehre_entscheidung_aus(e, self.master, shutil.move)
        self.pdf = ergebnis["neuer_pfad"]
        return schreiben.call_args[0][1]

    def test_ordnerproblem_datum_wird_geschrieben(self):
        felder = self._geschrieben(["Zweitmeinung zum Ordner: die KI hält 'X' für passender (94%)"])
        self.assertEqual(felder["KID_DokumentenDatum"], "2005-06-20")
        self.assertNotIn("keywords", felder)                                  # Tags warten auf die Prüfung
        self.assertEqual(os.path.basename(self.pdf), "scan.pdf")              # nicht umbenannt

    def test_datumsproblem_oder_unplausibel_ohne_datum(self):
        self.assertNotIn("KID_DokumentenDatum", self._geschrieben(
            ["kein Zielordner und kein Absender erkannt", auto_pilot._PROBLEM_KEIN_DATUM]))
        self.assertNotIn("KID_DokumentenDatum", self._geschrieben(["kein Titel erkannt"], datum="2099-01-01"))
        self.assertNotIn("KID_DokumentenDatum", self._geschrieben(["kein Titel erkannt"], datum=""))

    def test_gespeichertes_datum_bleibt(self):
        self.assertNotIn("KID_DokumentenDatum", self._geschrieben(
            ["kein Titel erkannt"], im_pdf={"KID_DokumentenDatum": "2005-07-01"}))

    def test_nie_das_platzhalter_datum(self):
        self.assertNotIn("KID_DokumentenDatum", self._geschrieben(
            [auto_pilot.PROBLEM_ZURUECKGESTELLT], datum="1900-01-01", datum_herkunft="Platzhalter"))
        self.assertNotIn("KID_DokumentenDatum", self._geschrieben(
            [auto_pilot.PROBLEM_ZURUECKGESTELLT], datum="2005-06-20", datum_herkunft="Platzhalter"))


if __name__ == "__main__":
    unittest.main()
