"""Kennzeichnung in der Dokumentenliste (titel_datum.zeile_orange)."""
import unittest


class TestZeileOrange(unittest.TestCase):
    """Peter 08.12.2026: Dokumente mit Platzhalter-Datum stehen orange in der Liste wie unbearbeitete."""

    def test_unbearbeitet_oder_platzhalter(self):
        from titel_datum import zeile_orange
        p = "1950-01-01"
        self.assertTrue(zeile_orange("", "", "", p))                               # nie bearbeitet
        self.assertTrue(zeile_orange("Rechnung", "Strom", p, p))                   # Datum = Platzhalter
        self.assertFalse(zeile_orange("Rechnung", "", "2025-03-01", p))            # fertig
        self.assertFalse(zeile_orange("Rechnung", "", p, ""))                      # Einstellung aus
        self.assertFalse(zeile_orange("Rechnung", "", "2025-03-01", None))


if __name__ == "__main__":
    unittest.main()
