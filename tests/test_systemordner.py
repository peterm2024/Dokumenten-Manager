"""Systemordner eines NAS oder von Windows gehören nie zur Sammlung (app_paths.begehe, Etappe 16 Schritt 1)."""

import glob
import os
import re
import tempfile
import unittest
from unittest.mock import MagicMock, patch

import app_paths
import dateinamen
import ordner_finden
from folder_manager import FolderManager
from index_manager import IndexManager
from search_manager import SearchManager
from tools import dubletten_finder

SRC = os.path.dirname(os.path.abspath(app_paths.__file__))
# Durchgänge, die nicht durch die Sammlung gehen (Mail-Quellen liegen woanders), und der Durchgang selbst
OS_WALK_ERLAUBT = {"app_paths.py": 1, "mail_import.py": 1, "mail_lesen.py": 1, "mail_quellen.py": 1}


class TestDurchgang(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.master = os.path.join(tmp.name, "Sammlung")
        for teile in (("Bank",), ("Bank", "@eaDir"), ("#recycle", "Alt"), ("$RECYCLE.BIN",), ("System Volume Information",),
                      ("Recycle",)):
            ordner = os.path.join(self.master, *teile)
            os.makedirs(ordner)
            with open(os.path.join(ordner, "x.pdf"), "wb") as f:
                f.write(b"%PDF-1.4 kein echtes PDF")

    def test_schreibweise_egal_aber_nur_ganze_namen(self):
        for name in ("@eaDir", "@EADIR", "#recycle", "$Recycle.Bin", "lost+found"):
            self.assertTrue(app_paths.ist_systemordner(name), name)
        for name in ("Recycle", "eaDir", "#recycle alt", "Bank", "@Bank"):
            self.assertFalse(app_paths.ist_systemordner(name), name)

    def test_nie_ablageziel(self):
        self.assertEqual(ordner_finden.sammle_ordnerliste(self.master), ["Bank", "Recycle"])

    def test_nicht_im_index_und_nicht_in_der_live_suche(self):
        app = MagicMock(master_folder=self.master)
        index = IndexManager(app)
        self.addCleanup(index.close)
        erwartet = {os.path.join("Bank", "x.pdf"), os.path.join("Recycle", "x.pdf")}
        self.assertEqual({d["rel_path"] for d in index.iter_documents()}, erwartet)
        self.assertEqual({d["rel_path"] for d in SearchManager._iter_documents_live(self.master)}, erwartet)

    def test_nicht_in_werkzeugen(self):
        erwartet = [os.path.join(self.master, n, "x.pdf") for n in ("Bank", "Recycle")]
        self.assertEqual(dubletten_finder.sammle_pdfs(self.master), erwartet)
        self.assertEqual(dateinamen.sammle_pdfs(self.master, rekursiv=True), erwartet)

    def test_nicht_im_ordnerbaum(self):
        app = MagicMock(master_folder=self.master)
        app.tree_folders.insert.side_effect = lambda parent, wo, **k: k["text"]
        FolderManager(app)._fuelle("", self.master, False)
        self.assertEqual([a.kwargs["text"] for a in app.tree_folders.insert.call_args_list], ["Bank", "Recycle"])

    def test_ordnerbaum_alphabetisch_wie_im_explorer(self):
        """Schritt 6c: NTFS liefert Ordner sortiert, eine Sammlung auf dem NAS (SMB) oder unter Linux nicht."""
        for name in ("_Alt", "zeitung", "Arzt", "Zahnarzt"):
            os.makedirs(os.path.join(self.master, name))
        echt = os.scandir

        class Ungeordnet:                                 # wie ein Linux-Dateisystem: eigene Reihenfolge
            def __init__(self, pfad):
                with echt(pfad) as eintraege:
                    self.eintraege = sorted(eintraege, key=lambda e: e.name, reverse=True)

            def __enter__(self):
                return iter(self.eintraege)

            def __exit__(self, *_):
                return False

            def __iter__(self):
                return iter(self.eintraege)

        app = MagicMock(master_folder=self.master)
        app.tree_folders.insert.side_effect = lambda parent, wo, **k: k["text"]
        with patch("folder_manager.os.scandir", Ungeordnet):
            FolderManager(app)._fuelle("", self.master, False)
        # wie NTFS: ohne Rücksicht auf Groß/klein, „_“ nach den Buchstaben
        self.assertEqual([a.kwargs["text"] for a in app.tree_folders.insert.call_args_list if a.args[0] == ""],
                         ["Arzt", "Bank", "Recycle", "Zahnarzt", "zeitung", "_Alt"])


class TestJederNimmtDenDurchgang(unittest.TestCase):
    def test_kein_eigenes_os_walk_durch_die_sammlung(self):
        zu_viele = {}
        for pfad in glob.glob(os.path.join(SRC, "**", "*.py"), recursive=True):
            with open(pfad, encoding="utf-8") as f:
                n = len(re.findall(r"in os\.walk\(", f.read()))
            if n > OS_WALK_ERLAUBT.get(os.path.basename(pfad), 0):
                zu_viele[os.path.relpath(pfad, SRC)] = n
        self.assertEqual(zu_viele, {}, "durch die Sammlung bitte mit app_paths.begehe (ohne Systemordner)")


if __name__ == "__main__":
    unittest.main()
