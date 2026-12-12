"""Dokumentenliste merkt sich ihre Sortierung; zeige_dokument wählt nach einem Ordnerwechsel gleich das Ziel
(Peter 10.12.2026: Begleitet erfassen - Liste nach Datum, Prüfplatz nach Dateiname, nach dem Ablegen stand die erste
Zeile im Hauptfenster)."""
import os
import tkinter as tk
import unittest
from tkinter import ttk
from unittest.mock import MagicMock

import folder_manager
from ui_utils import UIUtils


class Einstellungen(dict):
    def get(self, k, v=None):
        return super().get(k, v)

    def set(self, k, v):
        self[k] = v


class TestSortierungMerken(unittest.TestCase):

    def setUp(self):
        self.root = tk.Tk()
        self.root.withdraw()
        self.addCleanup(self.root.destroy)
        self.baum = ttk.Treeview(self.root, columns=("datum", "name"), show="headings")
        for datum, name in (("01.03.2026", "c.pdf"), ("01.01.2020", "a.pdf"), ("15.06.2024", "b.pdf")):
            self.baum.insert("", "end", values=(datum, name))
        self.fm = folder_manager.FolderManager.__new__(folder_manager.FolderManager)
        self.fm.app = MagicMock(tree_files=self.baum, config=Einstellungen())

    def namen(self):
        return [self.baum.set(i, "name") for i in self.baum.get_children()]

    def test_gemerkte_sortierung_gilt_beim_neuaufbau(self):
        self.fm.sortiere_nach_wahl("name", False)
        self.assertEqual(self.namen(), ["a.pdf", "b.pdf", "c.pdf"])
        self.assertEqual(self.fm.app.config[folder_manager.EINSTELLUNG_SORTIERUNG], ["name", False])
        # zweiter Klick auf denselben Kopf kehrt um - und wird ebenfalls gemerkt
        UIUtils.sort_treeview(self.baum, "name", True, self.fm.merke_sortierung)
        self.assertEqual(self.fm.app.config[folder_manager.EINSTELLUNG_SORTIERUNG], ["name", True])
        self.fm.sortiere_nach_wahl()                                     # Neuaufbau: nach der gemerkten Wahl
        self.assertEqual(self.namen(), ["c.pdf", "b.pdf", "a.pdf"])

    def test_unbekanntes_ergibt_den_standard(self):
        spalten = ("datum", "name")
        self.assertEqual(folder_manager.gemerkte_sortierung(None, spalten), folder_manager.STANDARD_SORTIERUNG)
        self.assertEqual(folder_manager.gemerkte_sortierung(["gibtsnicht", False], spalten),
                         folder_manager.STANDARD_SORTIERUNG)
        self.assertEqual(folder_manager.gemerkte_sortierung(["name", 0], spalten), ("name", False))


class TestZeigeDokumentNachOrdnerwechsel(unittest.TestCase):

    def test_ziel_ist_vor_dem_neuaufbau_gemerkt(self):
        master = os.path.abspath("Sammlung")
        pfad = os.path.join(master, "0_Unsicher", "Absender", "dok.pdf")
        fm = folder_manager.FolderManager.__new__(folder_manager.FolderManager)
        fm.app = MagicMock(master_folder=master, current_preview_path=os.path.join(master, "weg.pdf"))
        fm.app.tree_folders.selection.return_value = ()                  # nach refresh_folder_tree nichts markiert
        beim_neuaufbau = []
        fm._select_and_open_path = lambda ordner, *a, **k: beim_neuaufbau.append(fm.app.current_preview_path) or True
        with unittest.mock.patch("os.path.exists", return_value=True), \
                unittest.mock.patch.object(folder_manager.index_manager, "mails_ausgeblendet", return_value=False):
            fm.zeige_dokument(pfad)
        self.assertEqual([os.path.normcase(p) for p in beim_neuaufbau], [os.path.normcase(pfad)])


if __name__ == "__main__":
    unittest.main()
