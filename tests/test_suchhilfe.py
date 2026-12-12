"""Suchhilfe: ↓ im Suchfeld öffnet ein Menü mit Status (Untermenü) und Platzhalter-Datum (Peter 08.12.2026)."""
import os
import tempfile
import unittest
from unittest.mock import MagicMock

import suchsyntax
from search_manager import SearchManager
from suchfeld import mit_einschub, suchhilfe_eintraege

PLATZHALTER = "1900-01-01"


class TestMenueInhalt(unittest.TestCase):

    def test_status_als_untermenue_mit_beliebigem_status(self):
        status, platzhalter = suchhilfe_eintraege(["Offen", "In Arbeit"], True)
        unter = status["unter"]
        self.assertEqual([e and e["einfuegen"] for e in unter],
                         ["status:Offen", 'status:"In Arbeit"', None, "status:*"])
        self.assertEqual(platzhalter["einfuegen"], "datum:platzhalter")
        self.assertTrue(platzhalter["aktiv"])

    def test_ohne_eingestellten_platzhalter_ausgegraut(self):
        platzhalter = suchhilfe_eintraege([], False)[1]
        self.assertFalse(platzhalter["aktiv"])
        self.assertIn("nicht gesetzt", platzhalter["text"])


class TestEinschub(unittest.TestCase):

    def test_leeres_feld(self):
        self.assertEqual(mit_einschub("", 0, "status:*"), ("status:* ", 9))

    def test_hinter_einem_wort_und_mittendrin(self):
        self.assertEqual(mit_einschub("rechnung", 8, "status:Offen"), ("rechnung status:Offen ", 22))
        self.assertEqual(mit_einschub("rechnung arzt", 9, "status:*"), ("rechnung status:* arzt", 18))

    def test_vor_einem_wort_ohne_leerzeichen(self):
        self.assertEqual(mit_einschub("arzt", 0, "status:*"), ("status:* arzt", 9))


class TestSyntax(unittest.TestCase):

    def test_trennen(self):
        f = suchsyntax.trenne_platzhalter
        self.assertEqual(f("Datum:Platzhalter  strom"), ("strom", True))
        self.assertEqual(f("strom"), ("strom", False))
        self.assertEqual(f("xdatum:platzhalter"), ("xdatum:platzhalter", False))   # nur als eigenes Wort
        self.assertEqual(suchsyntax.ohne_filter("status:offen datum:platzhalter kfz"), "kfz")


class TestSucheNachPlatzhalter(unittest.TestCase):

    def _suche(self, text):
        app = MagicMock()
        app.use_ocr_var.get.return_value = False
        werte = {"use_index": False, "platzhalter_datum": PLATZHALTER}
        app.config.get.side_effect = lambda key, default=None: werte.get(key, default)
        manager = SearchManager(app)

        def dok(rel, titel, datum, status=""):
            return {"rel_path": rel, "name": os.path.basename(rel), "title": titel, "keywords": "",
                    "kid_date": datum, "creation_date": "", "scan_zeit_embedded": "", "kid_id": "",
                    "mtime": 0, "status": status}
        manager._iter_documents = lambda master: [dok("A/strom.pdf", "Strom", PLATZHALTER, "Bezahlen"),
                                                  dok("B/arzt.pdf", "Arzt", PLATZHALTER),
                                                  dok("C/brief.pdf", "Brief", "2026-01-02")]
        with tempfile.TemporaryDirectory() as master:
            return sorted(r[4] for r in manager.execute_search(master, text, "", "", []))

    def test_nur_dokumente_mit_platzhalter(self):
        self.assertEqual(self._suche("datum:platzhalter"), ["A/strom.pdf", "B/arzt.pdf"])
        self.assertEqual(self._suche("datum:platzhalter arzt"), ["B/arzt.pdf"])
        self.assertEqual(self._suche("datum:platzhalter status:*"), ["A/strom.pdf"])

    def test_filterwort_ist_kein_suchbegriff(self):
        manager = SearchManager(MagicMock())
        manager._angezeigt = ("datum:platzhalter kfz", "", "", ())
        self.assertEqual(manager.aktive_suchbegriffe(), ["kfz"])


if __name__ == "__main__":
    unittest.main()
