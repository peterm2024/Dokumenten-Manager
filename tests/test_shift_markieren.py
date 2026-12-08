"""Shift + Pfeil/Bild/Pos1/Ende erweitern die Markierung der Dokumentenliste (Peter 08.12.2026) - ohne echtes Fenster."""
import unittest

from ui_utils import UIUtils


class Liste:
    """Nachbau der Treeview-Methoden, die shift_markieren braucht; 5 Zeilen sichtbar."""

    def __init__(self, n=20):
        self.kinder = [f"z{i}" for i in range(n)]
        self.auswahl, self.fokus, self.oben = (), "", 0

    def get_children(self, _=""):
        return tuple(self.kinder)

    def selection(self):
        return self.auswahl

    def selection_set(self, items):
        self.auswahl = tuple(items)

    def focus(self, item=None):
        if item is None:
            return self.fokus
        self.fokus = item

    def see(self, item):
        pass

    def winfo_height(self):
        return 100

    def identify_row(self, y):
        return self.kinder[min(len(self.kinder) - 1, self.oben + (0 if y < 50 else 5))]

    def klick(self, i):
        self.auswahl, self.fokus = (self.kinder[i],), self.kinder[i]


class TestShiftMarkieren(unittest.TestCase):

    def test_zeilenweise_hin_und_zurueck(self):
        b = Liste()
        b.klick(5)
        UIUtils.shift_markieren(b, schritt=1)
        UIUtils.shift_markieren(b, schritt=1)
        self.assertEqual(b.selection(), ("z5", "z6", "z7"))
        UIUtils.shift_markieren(b, schritt=-1)
        UIUtils.shift_markieren(b, schritt=-1)
        UIUtils.shift_markieren(b, schritt=-1)           # über den Anker hinaus nach oben
        self.assertEqual(b.selection(), ("z4", "z5"))

    def test_pos1_ende_und_seite(self):
        b = Liste()
        b.klick(5)
        UIUtils.shift_markieren(b, ende=True)
        self.assertEqual((b.selection()[0], b.selection()[-1], b.focus()), ("z5", "z19", "z19"))
        UIUtils.shift_markieren(b, ende=False)
        self.assertEqual(b.selection(), tuple(f"z{i}" for i in range(6)))
        b.klick(5)
        UIUtils.shift_markieren(b, seite=1)                # 5 Zeilen sichtbar
        self.assertEqual(b.selection(), tuple(f"z{i}" for i in range(5, 11)))

    def test_klick_setzt_neuen_anker(self):
        b = Liste()
        b.klick(2)
        UIUtils.shift_markieren(b, schritt=1)
        b.klick(10)                                        # neuer Klick: alte Markierung weg
        UIUtils.shift_markieren(b, schritt=-1)
        self.assertEqual(b.selection(), ("z9", "z10"))

    def test_nach_shift_klick_weiter_mit_tasten(self):
        b = Liste()
        b.auswahl, b.fokus = ("z3", "z4", "z5", "z6"), "z6"      # so hinterlässt es Shift+Klick von z3 auf z6
        UIUtils.shift_markieren(b, schritt=1)
        self.assertEqual(b.selection(), ("z3", "z4", "z5", "z6", "z7"))

    def test_rand_und_leere_liste(self):
        b = Liste(3)
        b.klick(2)
        UIUtils.shift_markieren(b, schritt=1)
        self.assertEqual(b.selection(), ("z2",))
        self.assertEqual(UIUtils.shift_markieren(Liste(0), schritt=1), "break")


if __name__ == "__main__":
    unittest.main()
