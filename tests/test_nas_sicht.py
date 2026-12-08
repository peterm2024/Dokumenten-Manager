"""
Dieselbe Sammlung von Windows und vom NAS (Linux) aus gesehen (Etappe 16 Schritt 3a): Schreibweise, Pfadtrenner,
Namenslänge. Das Linux-Verhalten lässt sich unter Windows echt prüfen - ein einzelner Ordner darf dort zwischen Groß- und
Kleinschreibung unterscheiden (`fsutil file setCaseSensitiveInfo`, ohne Adminrechte, nur für den Temp-Ordner des Tests).
"""
import os
import posixpath
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

import ablage_ausfuehren
import ablage_gedaechtnis
import app_paths
import auto_pilot
import ordner_aliase
import ordner_steckbrief
import titel_datum
from pdf_handler import PDFHandler

SRC = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src")


def lege_an(pfad, inhalt=b"x"):
    os.makedirs(os.path.dirname(pfad), exist_ok=True)
    with open(pfad, "wb") as f:
        f.write(inhalt)


class MitGrossKlein(unittest.TestCase):
    """Temp-Sammlung, in der „Allianz“ und „allianz“ zwei Ordner sind (wie auf dem NAS)."""

    def setUp(self):
        self.basis = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.basis, ignore_errors=True)
        if sys.platform == "win32":
            subprocess.run(["fsutil.exe", "file", "setCaseSensitiveInfo", self.basis, "enable"], capture_output=True,
                           creationflags=subprocess.CREATE_NO_WINDOW)
        self.master = os.path.join(self.basis, "Sammlung")
        os.makedirs(os.path.join(self.master, "Probe", "innen"))
        for ordner in (self.master, os.path.join(self.master, "Probe")):
            if os.path.isdir(os.path.join(self.master, "PROBE")) or os.path.isdir(os.path.join(ordner, "INNEN")):
                self.skipTest("Ordner mit Unterschied zwischen Groß- und Kleinschreibung lässt sich hier nicht anlegen")
        shutil.rmtree(os.path.join(self.master, "Probe"))


class TestNamenUndPfade(MitGrossKlein):

    def test_vorhandener_name(self):
        os.makedirs(os.path.join(self.master, "Musterbank"))
        self.assertEqual(app_paths.vorhandener_name(self.master, "musterBANK"), "Musterbank")
        self.assertEqual(app_paths.vorhandener_name(self.master, "Musterbank"), "Musterbank")
        self.assertIsNone(app_paths.vorhandener_name(self.master, "Musterkasse"))
        self.assertIsNone(app_paths.vorhandener_name(os.path.join(self.master, "gibt es nicht"), "x"))

    def test_genaue_schreibweise_geht_vor(self):
        for name in ("Musterbank", "MUSTERBANK"):
            os.makedirs(os.path.join(self.master, name))
        self.assertEqual(app_paths.vorhandener_name(self.master, "Musterbank"), "Musterbank")
        self.assertEqual(app_paths.vorhandener_name(self.master, "musterbank"), "MUSTERBANK")     # immer derselbe

    def test_existiert(self):
        lege_an(os.path.join(self.master, "Brief.pdf"))
        self.assertTrue(app_paths.existiert(os.path.join(self.master, "brief.PDF")))
        self.assertFalse(app_paths.existiert(os.path.join(self.master, "brief2.pdf")))

    def test_wirklicher_pfad(self):
        os.makedirs(os.path.join(self.master, "M - N", "Musterbank"))
        erwartet = os.path.join(self.master, "M - N", "Musterbank")
        for relativ in ("m - n/musterbank", "m - n\\musterbank", os.path.join("M - N", "Musterbank")):
            self.assertEqual(app_paths.wirklicher_pfad(self.master, relativ), erwartet)
        self.assertEqual(app_paths.wirklicher_pfad(self.master, "m - n/Neu"), os.path.join(self.master, "M - N", "Neu"))


class TestAblageInVorhandeneOrdner(MitGrossKlein):

    def setUp(self):
        super().setUp()
        self.pdf = os.path.join(self.master, "0_Posteingang", "scan.pdf")
        lege_an(self.pdf)
        patcher = patch.object(PDFHandler, "write_custom_metadata", return_value=True)
        patcher.start()
        self.addCleanup(patcher.stop)

    def _entscheidung(self, zielordner, **mehr):
        return dict({"pdf_path": self.pdf, "titel": "Rechnung", "datum": "2026-01-02", "absender": "Musterbank", "tags": [],
                     "zielordner": zielordner, "ordner_neu": False, "neuer_dateiname": "20260102_Rechnung.pdf",
                     "sicher": True, "probleme": []}, **mehr)

    def test_andere_schreibweise_legt_keinen_zweiten_ordner_an(self):
        os.makedirs(os.path.join(self.master, "M - N", "Musterbank"))
        for neu in (False, True):
            with self.subTest(ordner_neu=neu):
                lege_an(self.pdf)
                e = self._entscheidung("m - n/MUSTERBANK", ordner_neu=neu)
                ergebnis = ablage_ausfuehren.fuehre_entscheidung_aus(e, self.master, shutil.move)
                self.assertTrue(ergebnis["erfolg"], ergebnis["fehler"])
                self.assertTrue(e["sicher"])
                self.assertEqual(os.path.dirname(ergebnis["neuer_pfad"]), os.path.join(self.master, "M - N", "Musterbank"))
                self.assertEqual(e["zielordner"], os.path.join("M - N", "Musterbank"))
                self.assertEqual(os.listdir(os.path.join(self.master, "M - N")), ["Musterbank"])

    def test_gleicher_name_in_anderer_schreibweise_ist_ein_konflikt(self):
        lege_an(os.path.join(self.master, "Musterbank", "20260102_RECHNUNG.pdf"))
        ergebnis = ablage_ausfuehren.fuehre_entscheidung_aus(self._entscheidung("Musterbank"), self.master, shutil.move)
        self.assertEqual(os.path.basename(ergebnis["neuer_pfad"]), "20260102_Rechnung_1.pdf")

    def test_unsicher_ordner_in_anderer_schreibweise(self):
        os.makedirs(os.path.join(self.master, "0_UNSICHER"))
        e = self._entscheidung("", sicher=False, probleme=["kein Titel erkannt"])
        ergebnis = ablage_ausfuehren.fuehre_entscheidung_aus(e, self.master, shutil.move)
        self.assertEqual(ergebnis["neuer_pfad"], os.path.join(self.master, "0_UNSICHER", "Sonstiges", "scan.pdf"))

    def test_fehlender_ordner_bleibt_unsicher(self):
        e = self._entscheidung("Musterkasse")
        ablage_ausfuehren.fuehre_entscheidung_aus(e, self.master, shutil.move)
        self.assertFalse(e["sicher"])
        self.assertFalse(os.path.exists(os.path.join(self.master, "Musterkasse")))


class TestVergleichOhneNormcase(unittest.TestCase):
    """Wie unter Linux: os.path.normcase ändert nichts. Gemerktes von Windows (mit „\\“) muss trotzdem passen."""

    def setUp(self):
        # Unter Linux IST os.path schon posixpath - dort schaltete der Nachbau das normpath ab, das pfad_schluessel
        # selbst benutzt (Etappe 16 Schritt 6c). Nachgespielt wird darum nur unter Windows.
        if os.path is posixpath:
            return
        for ziel in ("os.path.normcase", "os.path.normpath"):
            patcher = patch(ziel, lambda p: p)
            patcher.start()
            self.addCleanup(patcher.stop)

    def test_pfad_schluessel(self):
        s = app_paths.pfad_schluessel
        self.assertEqual(s("M - N\\Musterbank"), s("m - n/musterbank"))
        self.assertEqual(s("M - N/Musterbank/"), s("M - N/./musterbank"))
        self.assertEqual(s("Müller"), s("MÜLLER"))
        self.assertNotEqual(s("Musterbank"), s("Musterbank 2"))
        self.assertEqual((s(""), s(None)), ("", ""))

    def test_gedaechtnis(self):
        g = ablage_gedaechtnis.baue([("m - n/MUSTERBANK/a.pdf", "Musterbank AG"), ("M - N/Musterbank/b.pdf", "Musterbank")],
                                    ["M - N\\Musterbank"])
        self.assertEqual(g.frage("Musterbank"), ("M - N\\Musterbank", 2, 2))

    def test_steckbrief_samt_ausschluss(self):
        text = "Kundennummer: 4711-0815"
        ablagen = [("m - n/MUSTERBANK/a.pdf", text), ("M - N/Musterbank/b.pdf", text)]
        ziele = ["M - N/Musterbank"]
        s = ordner_steckbrief.baue(ablagen, ziele)
        self.assertEqual(s.vorschlag(ordner_steckbrief.merkmale(text))[0], "M - N/Musterbank")
        alle = [("M - N\\musterbank", art, wert) for art, wert in ordner_steckbrief.merkmale(text)]
        s = ordner_steckbrief.baue(ablagen, ziele, ausgeschlossen=alle)
        self.assertEqual(s.vorschlag(ordner_steckbrief.merkmale(text)), (None, 0))
        s, dokumente = ordner_steckbrief.ansicht(ablagen, ziele)
        self.assertEqual(list(dokumente), ["M - N/Musterbank"])
        self.assertEqual({m[3] for m in s.von_ordner("m - n\\musterbank")}, {False})
        art, wert = next(iter(ordner_steckbrief.merkmale(text)))
        s.schliesse_aus("M - N\\MUSTERBANK", art, wert)
        # angezeigt unter der Beschriftung (Schritt 2, 05.12.2026)
        self.assertIn(("Kundennummer", wert, 2, True), s.von_ordner("M - N/Musterbank"))
        s.lasse_zu("M - N\\MUSTERBANK", art, wert)
        self.assertIn(("Kundennummer", wert, 2, False), s.von_ordner("M - N/Musterbank"))

    def test_gleicher_ordner_und_gleiche_datei(self):
        self.assertTrue(auto_pilot._gleicher_ordner("M - N\\Musterbank", "m - n/musterbank"))
        self.assertFalse(auto_pilot._gleicher_ordner("", ""))
        self.assertTrue(ablage_ausfuehren._gleicher_pfad("Ordner/Brief.pdf", "ordner/brief.PDF"))

    def test_papierkorb(self):
        with tempfile.TemporaryDirectory() as basis:
            master = os.path.join(basis, "Sammlung")
            os.makedirs(master)
            self.assertTrue(app_paths.is_trash_path(os.path.join(basis, "SAMMLUNG-daten", "papierkorb", "x.pdf"), master))
            self.assertFalse(app_paths.is_trash_path(os.path.join(master, "Papierkorb", "x.pdf"), master))


class TestGemerkteZielordner(unittest.TestCase):
    """aliase.json steht im gemeinsamen Daten-Ordner, geschrieben von Windows."""

    def test_trenner_beim_lesen(self):
        with tempfile.TemporaryDirectory() as basis:
            master = os.path.join(basis, "Sammlung")
            os.makedirs(master)
            ordner_aliase.speichere_alias(master, "Musterbank", "M - N\\Musterbank")
            with patch("os.sep", "/"):
                self.assertEqual(ordner_aliase.lade_aliase(master), {"Musterbank": "M - N/Musterbank"})
            with patch("os.sep", "\\"):
                self.assertEqual(ordner_aliase.lade_aliase(master), {"Musterbank": "M - N\\Musterbank"})

    def test_ganzer_pfad_geht_vor_gleichem_namen(self):
        ordner = ["A - B/Musterbank", "M - N/Musterbank"]
        self.assertEqual(ordner_aliase.loese_alias_ordner("m - n/musterBANK", ordner), "M - N/Musterbank")
        self.assertEqual(ordner_aliase.loese_alias_ordner("X - Y/Musterbank", ordner), "A - B/Musterbank")


class TestNamenslaenge(unittest.TestCase):

    def test_kuerze_namen(self):
        self.assertEqual(app_paths.kuerze_namen("Brief", ".pdf"), "Brief.pdf")
        for stamm in ("ü" * 200, "x" + "ü" * 200, "x" * 200, "€" * 100):
            name = app_paths.kuerze_namen(stamm, "_1.pdf")
            self.assertLessEqual(len(name.encode("utf-8")), 143)
            self.assertGreater(len(name.encode("utf-8")), 139)
            self.assertTrue(name.endswith("_1.pdf"))
        self.assertEqual(app_paths.kuerze_namen("x" * 138 + ". y", ".pdf"), "x" * 138 + ".pdf")     # kein Punkt am Ende

    def test_dateiname_der_ablage(self):
        self.assertEqual(titel_datum.baue_dateiname("2026-01-02", "Rechnung"), "20260102_Rechnung.pdf")
        name = titel_datum.baue_dateiname("2026-01-02", "ü" * 100)
        self.assertLessEqual(len(name.encode("utf-8")), 143)
        self.assertTrue(name.startswith("20260102_ü") and name.endswith(".pdf"))

    def test_zaehler_verlaengert_nicht_ueber_die_grenze(self):
        with tempfile.TemporaryDirectory() as ordner:
            pfad = os.path.join(ordner, "x" * 139 + ".pdf")
            lege_an(pfad)
            frei = ablage_ausfuehren._naechster_freier_pfad(pfad)
            self.assertEqual(os.path.basename(frei), "x" * 137 + "_1.pdf")
            lege_an(frei)
            self.assertEqual(os.path.basename(ablage_ausfuehren._naechster_freier_pfad(pfad)), "x" * 137 + "_2.pdf")

    def test_temp_neben_der_datei(self):
        self.assertEqual(app_paths.temp_neben(os.path.join("a", "Brief.pdf")), os.path.join("a", "Brief.pdf.tmp"))
        name = os.path.basename(app_paths.temp_neben(os.path.join("a", "ü" * 69 + "x.pdf"), ".recapture_tmp"))
        self.assertLessEqual(len(name.encode("utf-8")), 143)
        self.assertTrue(name.endswith(".pdf.recapture_tmp"))     # so blenden Ordnerliste und Index sie weiter aus

    def test_pdfs_bekommen_ihre_temp_datei_nur_so(self):
        for datei in ("pdf_handler.py", os.path.join("tools", "pdf_editor.py")):
            with open(os.path.join(SRC, datei), encoding="utf-8") as f:
                self.assertEqual(re.findall(r'\+ "\.\w*tmp"', f.read()), [], datei)

    def test_metadaten_bei_laengstem_namen(self):
        import fitz
        with tempfile.TemporaryDirectory() as ordner:
            pfad = os.path.join(ordner, "x" * 139 + ".pdf")
            doc = fitz.open()
            doc.new_page()
            doc.save(pfad)
            doc.close()
            gesehen = []
            echt = PDFHandler.ersetze_datei

            def merke(temp, ziel, seiten):
                gesehen.append(len(os.path.basename(temp).encode("utf-8")))
                return echt(temp, ziel, seiten)
            with patch.object(PDFHandler, "ersetze_datei", side_effect=merke):
                self.assertTrue(PDFHandler.write_custom_metadata(pfad, {"title": "Muster"}, still=True))
            self.assertEqual(gesehen, [143])
            self.assertEqual(os.listdir(ordner), [os.path.basename(pfad)])


if __name__ == "__main__":
    unittest.main()
