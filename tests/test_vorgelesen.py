"""Tests für vorgelesen.py und den Weg ins PDF (Etappe 16 Schritt 7a, KONZEPT_NAS_DIENST L1). Alle Werte erfunden."""
import base64
import json
import os
import shutil
import tempfile
import unittest
from unittest.mock import patch

import fitz

import auto_pilot
import vorgelesen
from pdf_handler import PDFHandler
from tests import plattform

KI = {"titel": "Abschlag | Strom: März", "datum": "2026-03-01", "absender": "Stadtwerke Musterstadt GmbH",
      "ordnername": "Stadtwerke Musterstadt", "tags": ["Strom", "Abschlag"], "objekte": []}
RANG = [("S - T/Stadtwerke Musterstadt", 0.91), ("F - G/Finanzamt", 0.04)]


class TestFormat(unittest.TestCase):
    def test_hin_und_zurueck(self):
        feld = vorgelesen.verpacke(KI, RANG, "qwen3.5:9b", "clef-flash:9b", "abc123")
        self.assertNotIn("|", feld)
        self.assertNotIn(":", feld)                # Trennzeichen des subject
        self.assertEqual(vorgelesen.entpacke(feld), {
            "ki_antwort": KI, "rangliste": RANG, "lesemodell": "qwen3.5:9b",
            "entscheidungsmodell": "clef-flash:9b", "ordner_kennung": "abc123"})

    def test_ohne_zweitmeinung(self):
        self.assertIsNone(vorgelesen.entpacke(vorgelesen.verpacke(KI))["rangliste"])
        self.assertIsNone(vorgelesen.entpacke(vorgelesen.verpacke(KI, []))["rangliste"])

    def test_kaputt_oder_fremd_heisst_selbst_lesen(self):
        def roh(daten):
            return base64.urlsafe_b64encode(json.dumps(daten).encode()).decode()
        for text in ("", None, "kein base64 !!", roh("nur Text"), roh({"v": 99, "ki": KI}), roh({"v": 1, "ki": None}),
                     base64.urlsafe_b64encode(b"\xff\xfe").decode()):
            self.assertIsNone(vorgelesen.entpacke(text), text)

    def test_unbrauchbare_rangliste_zaehlt_wie_keine(self):
        for rang in ([["Ordner"]], [["Ordner", "hoch"]], [[1, 0.5]], [["Ordner", True]], "Ordner"):
            feld = base64.urlsafe_b64encode(json.dumps({"v": 1, "ki": KI, "rang": rang}).encode()).decode()
            gelesen = vorgelesen.entpacke(feld)
            self.assertEqual(gelesen["ki_antwort"], KI)
            self.assertIsNone(gelesen["rangliste"], rang)

    def test_ordner_kennung(self):
        a = vorgelesen.ordner_kennung(["S - T\\Stadtwerke", "F - G/Finanzamt"])
        self.assertEqual(a, vorgelesen.ordner_kennung(["F - G\\Finanzamt", "s - t/stadtwerke/"]))
        self.assertNotEqual(a, vorgelesen.ordner_kennung(["F - G/Finanzamt"]))
        self.assertEqual(len(a), 16)


class TestImPdf(unittest.TestCase):
    def setUp(self):
        self.ordner = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.ordner, True)
        self.pdf = os.path.join(self.ordner, "Scan_0001.pdf")
        with fitz.open() as doc:
            doc.new_page().insert_text((72, 72), "Stadtwerke Musterstadt, Abschlag")
            doc.save(self.pdf)
        self.assertTrue(PDFHandler.write_custom_metadata(self.pdf, {"title": "Scan", "KID_Absender": "Stadtwerke"},
                                                         still=True))
        self.vorher = PDFHandler.get_metadata(self.pdf)

    def test_schreiben_lesen_und_andere_felder_bleiben(self):
        feld = vorgelesen.verpacke(KI, RANG, "qwen3.5:9b", "clef-flash:9b", "abc123")
        self.assertTrue(PDFHandler.schreibe_gelesen(self.pdf, feld))
        self.assertEqual(PDFHandler.lies_gelesen(self.pdf), feld)
        self.assertEqual(vorgelesen.entpacke(PDFHandler.lies_gelesen(self.pdf))["rangliste"], RANG)
        nachher = PDFHandler.get_metadata(self.pdf)
        for schluessel in ("title", "KID_ID", "KID_Absender", "KID_ScanZeitpunkt"):
            self.assertEqual(nachher[schluessel], self.vorher[schluessel], schluessel)

    def test_jedes_spaetere_speichern_verwirft_die_lesung(self):
        PDFHandler.schreibe_gelesen(self.pdf, vorgelesen.verpacke(KI))
        self.assertTrue(PDFHandler.write_custom_metadata(self.pdf, {"title": "Abschlag März"}, still=True))
        self.assertEqual(PDFHandler.lies_gelesen(self.pdf), "")
        self.assertEqual(PDFHandler.get_metadata(self.pdf)["KID_ID"], self.vorher["KID_ID"])

    def test_ohne_lesung_leer(self):
        self.assertEqual(PDFHandler.lies_gelesen(self.pdf), "")
        self.assertEqual(PDFHandler.lies_gelesen(os.path.join(self.ordner, "fehlt.pdf")), "")


class TestAmPc(unittest.TestCase):
    """Schritt 7b: KID am PC nutzt eine vorhandene Lesung statt die KI zu fragen - und fragt selbst, wenn sie nicht
    passt (andere Ordnerliste, anderes Entscheidungsmodell, keine Lesung)."""
    ORDNER = [plattform.pfad("S - T\\Stadtwerke Musterstadt"), plattform.pfad("F - G\\Finanzamt")]

    def setUp(self):
        self.ordner = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.ordner, True)
        self.pdf = os.path.join(self.ordner, "Scan_0001.pdf")
        with fitz.open() as doc:
            doc.new_page().insert_text((72, 72), "Stadtwerke Musterstadt, Musterstraße 1, 12345 Musterstadt")
            doc.save(self.pdf)
        self.rang = [(self.ORDNER[0], 0.93), (self.ORDNER[1], 0.02)]

    def _mit_lesung(self, entscheidungsmodell="clef-flash:9b", ordner=None):
        feld = vorgelesen.verpacke(KI, self.rang, "qwen3.5:9b", entscheidungsmodell,
                                   vorgelesen.ordner_kennung(self.ORDNER if ordner is None else ordner))
        self.assertTrue(PDFHandler.schreibe_gelesen(self.pdf, feld))

    def test_lesung_ersetzt_den_ki_aufruf(self):
        self._mit_lesung()
        with patch("ollama_client.suggest_filing") as ki:
            gelesen = auto_pilot.lies_dokument(self.pdf, [], "http://127.0.0.1:9", "m")
        ki.assert_not_called()
        self.assertEqual(gelesen["ki_antwort"], KI)
        self.assertIsNotNone(gelesen["png"])                               # Seite 1 trotzdem dargestellt
        self.assertEqual(gelesen["vorgelesen"]["rangliste"], self.rang)
        self.assertIn("musterstadt", " ".join(gelesen["woerter"]).lower())  # Textebene wie immer nachgerechnet

    def test_ohne_lesung_fragt_der_pc_die_ki(self):
        with patch("ollama_client.suggest_filing", return_value=KI) as ki:
            gelesen = auto_pilot.lies_dokument(self.pdf, [], "http://127.0.0.1:9", "m")
        ki.assert_called_once()
        self.assertIsNone(gelesen["vorgelesen"])

    def test_passende_rangliste_ohne_ki_aufruf(self):
        self._mit_lesung()
        with patch("ollama_client.suggest_filing"):
            gelesen = auto_pilot.lies_dokument(self.pdf, [], "http://127.0.0.1:9", "m")
        with patch("ollama_client.waehle_ordner") as wahl, patch("auto_pilot.braucht_zweitmeinung", return_value=True):
            ranglisten = auto_pilot.zweitmeinungen_fuer_stapel([gelesen], self.ORDNER, "http://127.0.0.1:9",
                                                               "clef-flash:9b")
            auto_pilot.entscheide_gelesen(gelesen, self.ORDNER, "http://127.0.0.1:9",
                                          entscheidungsmodell="clef-flash:9b")
        wahl.assert_not_called()
        self.assertEqual(ranglisten, {self.pdf: self.rang})

    def test_unpassende_rangliste_fragt_selbst(self):
        for modell, ordner in (("anderes:4b", None), ("clef-flash:9b", self.ORDNER[:1])):
            with self.subTest(modell=modell, ordner=ordner):
                self._mit_lesung(modell, ordner)
                with patch("ollama_client.suggest_filing"):
                    gelesen = auto_pilot.lies_dokument(self.pdf, [], "http://127.0.0.1:9", "m")
                self.assertIsNone(auto_pilot.gespeicherte_rangliste(gelesen, self.ORDNER, "clef-flash:9b"))
                with patch("ollama_client.waehle_ordner", return_value=[(self.ORDNER[1], 0.8)]) as wahl, \
                        patch("auto_pilot.braucht_zweitmeinung", return_value=True):
                    auto_pilot.entscheide_gelesen(gelesen, self.ORDNER, "http://127.0.0.1:9",
                                                  entscheidungsmodell="clef-flash:9b")
                wahl.assert_called_once()

    def test_ohne_zweitmeinung_keine_rangliste(self):
        self._mit_lesung()
        with patch("ollama_client.suggest_filing"):
            gelesen = auto_pilot.lies_dokument(self.pdf, [], "http://127.0.0.1:9", "m")
        self.assertIsNone(auto_pilot.gespeicherte_rangliste(gelesen, self.ORDNER, ""))
        self.assertEqual(auto_pilot.zweitmeinungen_fuer_stapel([gelesen], self.ORDNER, "http://127.0.0.1:9", ""), {})


if __name__ == "__main__":
    unittest.main()
