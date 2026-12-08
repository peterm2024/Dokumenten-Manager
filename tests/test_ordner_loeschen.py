"""„Löschen (nur wenn leer)“ im Ordnerbaum (Peter 08.12.2026: nach falscher Ablage bleibt ein unnützer Ordner)."""
import os
import shutil
import tempfile
import unittest

import app_paths
import folder_manager
import ordner_aliase
import ordner_tags


class TestOrdnerLoeschbar(unittest.TestCase):

    def setUp(self):
        self.master = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.master, True)

    def _ordner(self, *teile):
        pfad = os.path.join(self.master, *teile)
        os.makedirs(pfad, exist_ok=True)
        return pfad

    def test_nur_leere_ordner(self):
        leer = self._ordner("F - G", "Unnuetz")
        self.assertTrue(folder_manager.ordner_loeschbar(leer, self.master))
        open(os.path.join(leer, "brief.pdf"), "wb").close()
        self.assertFalse(folder_manager.ordner_loeschbar(leer, self.master))

    def test_unterordner_zaehlt_als_inhalt(self):
        oben = self._ordner("F - G")
        self._ordner("F - G", "Absender")
        self.assertFalse(folder_manager.ordner_loeschbar(oben, self.master))

    def test_reste_des_explorers_zaehlen_nicht_andere_versteckte_schon(self):
        ordner = self._ordner("Unnuetz")
        open(os.path.join(ordner, "Thumbs.db"), "wb").close()
        open(os.path.join(ordner, "desktop.ini"), "wb").close()
        self.assertTrue(folder_manager.ordner_loeschbar(ordner, self.master))
        open(os.path.join(ordner, ".notiz"), "wb").close()
        self.assertFalse(folder_manager.ordner_loeschbar(ordner, self.master))

    def test_systemordner_nie(self):
        self.assertFalse(folder_manager.ordner_loeschbar(self.master, self.master))
        self.assertFalse(folder_manager.ordner_loeschbar(self._ordner("0_Posteingang"), self.master))
        self.assertFalse(folder_manager.ordner_loeschbar(self._ordner("0_Unsicher"), self.master))
        self.assertTrue(folder_manager.ordner_loeschbar(self._ordner("0_Unsicher", "Datum"), self.master))
        papierkorb = app_paths.trash_dir(self.master)
        os.makedirs(papierkorb, exist_ok=True)
        self.addCleanup(shutil.rmtree, app_paths.data_dir(self.master), True)
        self.assertFalse(folder_manager.ordner_loeschbar(papierkorb, self.master))

    def test_fehlender_ordner(self):
        self.assertFalse(folder_manager.ordner_loeschbar(os.path.join(self.master, "gibt-es-nicht"), self.master))


class TestAufraeumenDahinter(unittest.TestCase):
    """Zeigt ein Alias oder eine Ordner-Tag-Regel auf den gelöschten Ordner, geht sie mit."""

    def setUp(self):
        self.master = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.master, True)
        self.addCleanup(shutil.rmtree, app_paths.data_dir(self.master), True)

    def test_aliase_auf_den_ordner_gehen_mit(self):
        ordner_aliase.speichere_alias(self.master, "HZA LA", os.path.join("F - G", "Unnuetz"))
        ordner_aliase.speichere_alias(self.master, "Musterkasse", os.path.join("M", "Musterkasse"))
        self.assertEqual(ordner_aliase.loesche_aliase_auf_ordner(self.master, os.path.join("F - G", "Unnuetz")), 1)
        self.assertEqual(list(ordner_aliase.lade_aliase(self.master)), ["Musterkasse"])
        self.assertEqual(ordner_aliase.loesche_aliase_auf_ordner(self.master, os.path.join("F - G", "Unnuetz")), 0)

    def test_ordner_tag_regel_geht_mit_unterordner_anderer_bleiben(self):
        ordner_tags.speichere(self.master, {"F - G/Unnuetz": ["Steuer"], "F - G/Unnuetz2": ["Bank"]})
        self.assertTrue(ordner_tags.ordner_geloescht(self.master, os.path.join(self.master, "F - G", "Unnuetz")))
        self.assertEqual(ordner_tags.lade(self.master), {"F - G/Unnuetz2": ["Bank"]})
        self.assertFalse(ordner_tags.ordner_geloescht(self.master, os.path.join(self.master, "F - G", "Unnuetz")))


if __name__ == "__main__":
    unittest.main()
