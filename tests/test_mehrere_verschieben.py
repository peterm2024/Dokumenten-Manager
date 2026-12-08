"""Mehrere Dokumente auf einmal verschieben (Peter 08.12.2026: per Ziehen und per Rechtsklick „Verschieben nach…“)."""
import os
import shutil
import tempfile
import unittest

from file_operations import neuer_ordner_rel, plane_verschieben


class TestPlaneVerschieben(unittest.TestCase):

    def setUp(self):
        self.master = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.master, True)
        self.ziel = os.path.join(self.master, "Ziel")
        os.makedirs(self.ziel)

    def _datei(self, *teile):
        pfad = os.path.join(self.master, *teile)
        os.makedirs(os.path.dirname(pfad), exist_ok=True)
        open(pfad, "wb").close()
        return pfad

    def test_alle_markierten_kommen_mit(self):
        a, b = self._datei("A", "eins.pdf"), self._datei("A", "zwei.pdf")
        self.assertEqual(plane_verschieben([a, b], self.ziel),
                         [(a, os.path.join(self.ziel, "eins.pdf")), (b, os.path.join(self.ziel, "zwei.pdf"))])

    def test_nie_ueberschreiben_auch_nicht_untereinander(self):
        self._datei("Ziel", "brief.pdf")
        a, b = self._datei("A", "brief.pdf"), self._datei("B", "brief.pdf")     # Suchtreffer aus zwei Ordnern
        ziele = [z for _, z in plane_verschieben([a, b], self.ziel)]
        self.assertEqual(ziele, [os.path.join(self.ziel, "brief_1.pdf"), os.path.join(self.ziel, "brief_2.pdf")])

    def test_was_schon_im_ziel_liegt_entfaellt(self):
        drin, a = self._datei("Ziel", "da.pdf"), self._datei("A", "neu.pdf")
        self.assertEqual(plane_verschieben([drin, a], self.ziel), [(a, os.path.join(self.ziel, "neu.pdf"))])


class TestNeuerOrdnerBeimVerschieben(unittest.TestCase):
    """Peter 08.12.2026: Ein getippter, nicht vorhandener Ordner wird nach kurzer Rückfrage angelegt."""

    ORDNER = ["A - B - C - D - E", "F - G - H - I - J", os.path.join("F - G - H - I - J", "Finanzamt")]

    def test_einzelner_name_kommt_in_seine_buchstabengruppe(self):
        self.assertEqual(neuer_ordner_rel("Hauptzollamt Landshut", self.ORDNER),
                         os.path.join("F - G - H - I - J", "Hauptzollamt Landshut"))

    def test_pfad_bleibt_wie_getippt_aber_bereinigt(self):
        self.assertEqual(neuer_ordner_rel("A - B - C - D - E/Apotheke: Neu", self.ORDNER),
                         os.path.join("A - B - C - D - E", "Apotheke Neu"))
        self.assertEqual(neuer_ordner_rel("../../Windows", self.ORDNER), "Windows")   # nie aus der Sammlung heraus

    def test_ohne_buchstabengruppen_flach_und_leeres_nichts(self):
        self.assertEqual(neuer_ordner_rel("Zoll", []), "Zoll")
        self.assertEqual(neuer_ordner_rel(" / ", self.ORDNER), "")


if __name__ == "__main__":
    unittest.main()
