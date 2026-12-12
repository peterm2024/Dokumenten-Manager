"""Löschen aus der Trefferliste (Peter 08.12.2026, FALLSTRICKE #168): Die Suche bleibt stehen, die nächste Zeile ist markiert."""
import os
import shutil
import tempfile
import tkinter as tk
import unittest
from tkinter import ttk
from unittest.mock import MagicMock, patch

import app_paths
import folder_manager
from file_operations import FileOperations


class Liste:
    """Nachbau der Dokumentenliste: iid -> Werte (rel_path an Stelle 4)."""

    def __init__(self, zeilen):
        self.zeilen = dict(zeilen)
        self.auswahl = ()

    def get_children(self, _=""):
        return tuple(self.zeilen)

    def item(self, iid, was=None):
        return self.zeilen[iid]

    def selection(self):
        return self.auswahl

    def selection_set(self, iid):
        self.auswahl = (iid,)

    def see(self, iid):
        pass


class TestNachzueglerBeimNeuaufbau(unittest.TestCase):
    """Wird beim Neuaufbau die markierte Zeile (der Hauptordner) selbst gelöscht, stellt Tk zwei <<TreeviewSelect>> zu -
    beide dürfen die Suche nicht beenden, auch wenn dazwischen update_idletasks läuft (die neu ausgeführte Suche über
    aktivitaet.atme). Mit echtem, unsichtbarem Tk-Baum: Die Reihenfolge der Warteschlange lässt sich nicht nachbauen."""

    def setUp(self):
        self.root = tk.Tk()
        self.root.withdraw()
        self.addCleanup(self.root.destroy)
        baum = ttk.Treeview(self.root)
        app = MagicMock()
        app.root, app.tree_folders, app.master_folder = self.root, baum, "C:/Sammlung"
        app.search_manager.is_search_active.return_value = True
        self.fm = folder_manager.FolderManager.__new__(folder_manager.FolderManager)
        self.fm.app = app
        self.fm.ignore_next_select = False
        app.folder_manager = self.fm
        baum.bind("<<TreeviewSelect>>", self.fm.on_folder_select)
        baum.selection_set(baum.insert("", "end", text="Sammlung", values=("C:/Sammlung", "")))
        self.root.update()
        app.search_manager.reset_search.reset_mock()

    def test_zwei_nachzuegler_beenden_die_suche_nicht(self):
        baum = self.fm.app.tree_folders
        baum.delete(*baum.get_children())                       # wie refresh_folder_tree
        baum.insert("", "end", text="Sammlung", values=("C:/Sammlung", ""))
        self.assertTrue(self.fm._select_and_open_path("C:/Sammlung", laden=False))
        self.root.update_idletasks()                            # Suche neu ausführen (aktivitaet.atme)
        self.root.update()
        self.fm.app.search_manager.reset_search.assert_not_called()
        baum.selection_set(baum.insert("", "end", text="Anderer", values=("C:/Anderer", "")))
        self.root.update()                                      # danach wieder ein echter Ordnerwechsel
        self.fm.app.search_manager.reset_search.assert_called_once()


class TestLoeschenAusDerSuche(unittest.TestCase):

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.master = os.path.join(self.tmp, "Sammlung")
        os.makedirs(os.path.join(self.master, "Post"))
        for name in ("a.pdf", "b.pdf", "c.pdf"):
            open(os.path.join(self.master, "Post", name), "wb").close()
        self.app = MagicMock()
        self.app.master_folder = self.master
        self.app.current_preview_path = os.path.join(self.master, "Post", "b.pdf")
        self.liste = Liste({n: ("", "", "", n, os.path.join("Post", n + ".pdf")) for n in "abc"})
        self.liste.auswahl = ("b",)
        self.app.tree_files = self.liste
        self.app.search_manager.is_search_active.return_value = True
        # Die neu ausgeführte Suche findet das gelöschte Dokument nicht mehr
        self.app.search_manager.apply_filters.side_effect = lambda: self.liste.zeilen.pop("b", None)
        self.ops = FileOperations(self.app)

    def _loesche(self):
        with patch("file_operations.bestaetigung.frage", return_value=True), \
                patch("file_operations.messagebox") as box:
            self.ops.delete_file()
        return box

    def test_suche_bleibt_und_naechste_zeile_ist_markiert(self):
        self.app.tree_folders.selection.return_value = ("wurzel",)
        self.app.tree_folders.item.return_value = (self.master, "")
        box = self._loesche()
        self.assertFalse(os.path.exists(os.path.join(self.master, "Post", "b.pdf")))
        self.app.folder_manager._select_and_open_path.assert_called_once_with(self.master, laden=False)
        self.app.search_manager.apply_filters.assert_called_once()
        self.app.folder_manager.on_folder_select.assert_not_called()
        self.assertEqual(self.liste.selection(), ("c",))
        box.showerror.assert_not_called()

    def test_markierter_papierkorb_loescht_treffer_nicht_endgueltig(self):
        trash = app_paths.trash_dir(self.master)
        os.makedirs(trash, exist_ok=True)
        self.app.tree_folders.selection.return_value = ("papierkorb",)
        self.app.tree_folders.item.return_value = (trash, "")
        box = self._loesche()
        box.askyesno.assert_not_called()
        self.assertEqual(os.listdir(trash), ["b.pdf"])


if __name__ == "__main__":
    unittest.main()
