"""Angezeigter Ordner im Explorer verschoben (Peter 08.12.2026, FALLSTRICKE #166): KID darf nicht den alten Stand zeigen."""
import os
import shutil
import tempfile
import unittest
from unittest.mock import MagicMock, patch

import folder_manager


class TestNaechsterVorhandenerOrdner(unittest.TestCase):

    def setUp(self):
        self.master = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.master, True)
        os.makedirs(os.path.join(self.master, "K - L", "Krankenkasse"))

    def test_naechster_darueber(self):
        weg = os.path.join(self.master, "K - L", "Krankenkasse", "Audi", "Alt")
        self.assertEqual(folder_manager.naechster_vorhandener_ordner(weg, self.master),
                         os.path.join(self.master, "K - L", "Krankenkasse"))

    def test_vorhandener_bleibt_und_nie_ueber_die_sammlung_hinaus(self):
        da = os.path.join(self.master, "K - L")
        self.assertEqual(folder_manager.naechster_vorhandener_ordner(da, self.master), da)
        shutil.rmtree(os.path.join(self.master, "K - L"))
        self.assertEqual(folder_manager.naechster_vorhandener_ordner(os.path.join(self.master, "K - L", "X"),
                                                                     self.master), self.master)
        # Ist die Sammlung selbst weg (Laufwerk getrennt), nie in einen Ordner außerhalb springen
        shutil.rmtree(self.master)
        self.assertEqual(folder_manager.naechster_vorhandener_ordner(os.path.join(self.master, "K - L"), self.master),
                         self.master)


class TestSyncNachVerschwundenemOrdner(unittest.TestCase):
    """sync_ui ohne echtes Fenster: der markierte Ordner existiert nicht mehr."""

    def setUp(self):
        self.master = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.master, True)
        self.oben = os.path.join(self.master, "K - L")
        os.makedirs(self.oben)
        app = MagicMock()
        app.master_folder = self.master
        app.search_manager.is_search_active.return_value = False
        app.tree_folders.selection.return_value = ("i1",)
        app.tree_folders.item.return_value = (os.path.join(self.oben, "Verschoben"),)
        self.fm = folder_manager.FolderManager.__new__(folder_manager.FolderManager)
        self.fm.app = app
        self.fm.refresh_folder_tree = MagicMock()
        self.gewaehlt = []
        self.fm._select_and_open_path = lambda pfad, *a, **k: self.gewaehlt.append(pfad) or os.path.isdir(pfad)

    def test_springt_in_den_ordner_darueber(self):
        with patch.object(folder_manager.index_manager, "mails_ausgeblendet", return_value=False):
            self.fm.sync_ui()
        self.assertEqual(self.gewaehlt, [os.path.join(self.oben, "Verschoben"), self.oben])


if __name__ == "__main__":
    unittest.main()
