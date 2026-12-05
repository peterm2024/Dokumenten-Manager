"""Tests für nummernformate.py (FAHRPLAN Etappe 16 Einschub D). Die gültigen Nummern sind veröffentlichte
Beispielnummern (Bankenverband, Bundeszentralamt für Steuern, Bundesbank), keine echten Daten."""
import unittest

import nummernformate as nf

GUELTIG = {
    "IBAN": "DE89370400440532013000",
    "USt-IdNr.": "DE136695976",
    "Steuer-ID": "86095742719",
    "Gläubiger-ID": "DE98ZZZ09999999999",
    "Versichertennr.": "A123456780",
}


def _letzte_ziffer_falsch(wert):
    return wert[:-1] + str((int(wert[-1]) + 1) % 10)


class TestBestimme(unittest.TestCase):
    def test_veroeffentlichte_beispielnummern(self):
        for name, wert in GUELTIG.items():
            self.assertEqual(nf.bestimme(wert), (name, True), name)
        self.assertEqual(nf.bestimme("DE89 3704 0044 0532 0130 00"), ("IBAN", True))   # mit Leerzeichen
        self.assertEqual(nf.bestimme("GB82WEST12345698765432"), ("IBAN", True))        # andere Länder: Prüfziffer

    def test_falsche_pruefziffer(self):
        # Form allein reicht bei IBAN, USt-IdNr. und Gläubiger-ID (die Prüfdokumente haben erfundene Nummern) ...
        for name in ("IBAN", "USt-IdNr.", "Gläubiger-ID"):
            self.assertEqual(nf.bestimme(_letzte_ziffer_falsch(GUELTIG[name])), (name, False), name)
        # ... Steuer-ID und Versichertennummer sähen ohne Prüfziffer aus wie jede Kundennummer
        for name in ("Steuer-ID", "Versichertennr."):
            self.assertEqual(nf.bestimme(_letzte_ziffer_falsch(GUELTIG[name])), (None, False), name)

    def test_steuer_id_braucht_die_ziffernhaeufigkeit(self):
        # 10 verschiedene Ziffern vorn: keine Steuer-ID, auch wenn die Prüfziffer nach MOD 11,10 stimmt
        vorn = "1234567890"
        wert = vorn + str(nf._mod11_10(vorn))
        self.assertEqual(nf.bestimme(wert), (None, False))

    def test_mod11_10_zwischensumme_null(self):
        """ISO 7064 MOD 11,10: Ist eine Zwischensumme 0, zählt sie als 10. Von Hand für 1 0 0 0 0 0 0 0 (Produkt ab 10):
        1→2, 0→4, 0→8, 0→5, 0→10, 0: (0+10) mod 10 = 0 → 10 → 9, 0→7, 0→3; Prüfziffer 11 - 3 = 8."""
        self.assertEqual(nf._mod11_10("10000000"), 8)

    def test_steuernummer_nur_mit_schraegstrichen(self):
        self.assertEqual(nf.bestimme("123/456/78901"), ("Steuernummer", True))
        self.assertEqual(nf.bestimme("12345678901")[0], None)
        self.assertEqual(nf.bestimme("KD-4711"), (None, False))


class TestLesarten(unittest.TestCase):
    def test_feste_buchstaben_aus_dem_schluessel(self):
        """Die Texterkennung las „0E136695976“ - im Schlüssel steht D als 0, zurück kommt die gültige USt-IdNr."""
        self.assertEqual(nf.lesarten("0E136695976"), [("DE136695976", "USt-IdNr.", True)])
        self.assertEqual(nf.lesarten("0E9822209999999999"), [("DE98ZZZ09999999999", "Gläubiger-ID", True)])
        self.assertEqual(nf.lesarten("0E89370400440532013000"), [("DE89 3704 0044 0532 0130 00", "IBAN", True)])
        self.assertEqual(nf.lesarten("4711"), [])

    def test_erfindet_keinen_beliebigen_buchstaben(self):
        """Korpus 27.11.2026: Aus einer Ziffernfolge wurde eine „Versichertennummer“ D…, weil eine der drei Lesarten
        der führenden 0 (O, D, Q) die Prüfziffer zufällig bestand."""
        ziffern = next(f"12345678{d}" for d in range(10) if nf._kvnr_ok(f"D12345678{d}"))
        self.assertEqual(nf.bestimme("D" + ziffern), ("Versichertennr.", True))   # so gelesen: ja
        self.assertEqual(nf.lesarten("0" + ziffern), [])                         # nur Ziffern gelesen: nein

    def test_gelesener_buchstabe_bleibt(self):
        """Versichertennummer mit verlesener Prüfziffer (O statt 0): der Buchstabe vorn bleibt, wie er gelesen wurde."""
        self.assertEqual(nf.lesarten("A123456780"), [("A123456780", "Versichertennr.", True)])

    def test_anzeige(self):
        self.assertEqual(nf.anzeige_fuer("IBAN", "DE89370400440532013000"), "DE89 3704 0044 0532 0130 00")
        self.assertEqual(nf.anzeige_fuer("Steuernummer", "123/456/78901"), "123/456/78901")
        self.assertEqual(nf.anzeige_fuer(None, "KD-4711"), "KD-4711")


if __name__ == "__main__":
    unittest.main()
