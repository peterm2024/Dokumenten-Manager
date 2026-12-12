"""Tests für ordner_steckbrief.py und Regel D (auto_pilot.wende_steckbrief_an) - KONZEPT_ORDNER_STECKBRIEF.md.
Alle Nummern, IBANs und Adressen sind erfunden."""
import os
import unittest
from unittest.mock import MagicMock, patch

import auto_pilot
import ordner_steckbrief as osb
from tests import plattform
from tests.plattform import nur_windows

STADTWERKE = plattform.pfad("S - T\\Stadtwerke Musterstadt")
VERSICHERUNG = plattform.pfad("V - W\\Musterversicherung")
ORDNER = [STADTWERKE, VERSICHERUNG, plattform.pfad("A - B\\Finanzamt")]

BRIEF_STADTWERKE = """Stadtwerke Musterstadt GmbH, Werkstraße 7, 12345 Musterstadt
Kundennummer: 4711 0815   Vertragskonto 99887766
Rechnung vom 03.02.2024, Betrag 123,45 EUR. IBAN DE12 3456 7890 1234 5678 90
Max Mustermann, Musterweg 3, 12345 Musterstadt"""
BRIEF_VERSICHERUNG = """Musterversicherung AG, Policenallee 1
Versicherungsnummer: HV-2023-55512   Max Mustermann, Musterweg 3, 12345 Musterstadt"""


class TestMerkmale(unittest.TestCase):
    def test_unbeschriftete_kennungen_zaehlen_nicht(self):
        """Peter 04.12.2026: „Kennungen ganz weg“ - im Trockenlauf 1b waren 913 von 1132 Merkmalen unbeschriftete
        Zahlen (Rechnungs-, Beleg-, Bearbeiternummern, Bruchstücke), als Stimme ein Münzwurf. Früher kamen auch
        Bruchstücke wie „2.23456“ (Hausnummer mit PLZ) und Telefonnummern dazu (Peter 27.11.2026)."""
        fusszeile = ("Beispielbank eG\nBankplatz 2.23456 Beispielhausen\nTelefon 02345 6789-0\n"
                     "Fax: 02345 6789-112\nUSt-IdNr. 0E000000099 000000099\nReferenz 7788.9900")
        self.assertEqual(osb.merkmale(fusszeile), {("Adresse", "bankplatz 2"), ("USt-IdNr.", "0E000000099")})
        for text in ("Vorgang 6789-0 vom Mai", "Akte 12.34567 vom Mai", "Rechnungsnummer: 2024-12345",
                     "Beleg 99887766", "Buchungsnummer 556677889", "Auftragsnummer AB-2024-0815"):
            self.assertEqual(osb.merkmale(text), set(), text)

    def test_beschriftete_nummern(self):
        """Rubrik B: Nummern, die mich mit dem Absender verbinden - jeder Vertrag ein eigenes Merkmal."""
        m = osb.merkmale("Kd.-Nr.: 556677 Rechnungsnummer 2024-0001 Mandatsreferenz MR-0099887 Az. 3 O 123/24\n"
                         "Versicherungsschein-Nr. 123 456 789 vom 01.02.2024\nVertragskonto 99887766")
        # der Wert endet vor dem nächsten Wort; die Art ist die vereinheitlichte Beschriftung (Schritt 2, Peter
        # 05.12.2026: „Nummer = Kontonummer“)
        self.assertEqual(m, {("Kundennummer", "556677"), ("Mandatsreferenz", "MR-0099887"),
                             ("Aktenzeichen", "3 O 123/24"), ("Versicherungsscheinnummer", "123 456 789"),
                             ("Vertragskonto", "99887766")})
        self.assertIn(("Kundennummer", "12345678"), osb.merkmale("Kundennummer\n12345678\nSeite 1"))
        self.assertEqual(osb.merkmale("Kundennummer: bitte angeben"), set())
        self.assertEqual(osb.merkmale("Konto 589 011 600"), {("Kontonummer", "589 011 600")})
        self.assertEqual(osb.merkmale("Vers.-Nr. 4711"), {("Versicherungsnummer", "4711")})
        # verglichen wird weiter nur über den Wert: dieselbe Nummer unter zwei Beschriftungen ist ein Merkmal
        self.assertEqual(osb.merkmal_schluessel("Kundennummer", "4711 0815"), osb.merkmal_schluessel("Nummer", "47110815"))

    def test_nummern_nach_format(self):
        """Rubrik A und B: Nummern mit festem Aufbau zählen auch unbeschriftet - die Steuer-ID nie (gehört zur Person,
        steht bei Finanzamt, Arbeitgeber, Rentenversicherung): sie wird seit Schritt 2 nur angezeigt."""
        self.assertEqual(osb.merkmale("USt-IdNr. DE000000099"), {("USt-IdNr.", "DE000000099")})
        self.assertEqual(osb.merkmale("Gläubiger-ID DE98ZZZ09999999999"), {("Gläubiger-ID", "DE98ZZZ09999999999")})
        self.assertEqual(osb.merkmale("St.-Nr. 123/456/78901"), {("Steuernummer", "123/456/78901")})
        self.assertIn(("Versichertennr.", "A123456780"), osb.merkmale("Versichertennummer: A123456780"))
        self.assertEqual(osb.merkmale("Tel. 089/123/45678"), set())                   # Telefon mit Schrägstrichen
        # 86095742719: erfunden, besteht die Prüfziffer der Steuer-ID
        for text in ("Ihre Steuer-ID: 86 095 742 719", "Steuernummer 86095742719", "Identifikationsnummer 86095742719",
                     "86095742719", "Steuer-ID: 86 095 742 718"):          # verlesen: Prüfziffer falsch, Beschriftung zählt
            self.assertEqual({a for a, _w in osb.merkmale(text)}, {"Steuer-ID"}, text)

    def test_nur_angezeigte_felder_stimmen_nie_ab(self):
        """KONZEPT „Felder“: Name, Domain und Steuer-ID stehen im Steckbrief, die Vollautomatik richtet sich nie nach
        ihnen (gemessen: die Domain kostete im Trockenlauf 15 unnötige Rückfragen für 2 abgefangene Fehler)."""
        brief = "Muster AG, www.musterbank.de, service@musterbank.de\nIhre Steuer-ID: 86 095 742 719"
        self.assertEqual(osb.merkmale(brief), {("Domain", "musterbank.de"), ("Steuer-ID", "86 095 742 719")})
        s = osb.Steckbriefe()
        for _ in range(3):
            s.hinzu(STADTWERKE, osb.merkmale(brief) | {("Name", "Muster AG")})
        self.assertEqual({m[0] for m in s.von_ordner(STADTWERKE)}, {"Domain", "Steuer-ID", "Name"})   # angezeigt
        self.assertEqual(s.vorschlag(osb.merkmale(brief) | {("Name", "Muster AG")}), (None, 0))      # stimmt nicht ab
        self.assertEqual(s.vorschlag({("Kundennummer", "86095742719")}), (None, 0))   # auch nicht unter anderer Art
        # umgekehrt: im Ordner unter einer zählenden Beschriftung, im neuen Dokument als Steuer-ID - zählt nicht
        t = osb.Steckbriefe()
        for _ in range(2):
            t.hinzu(VERSICHERUNG, {("Kundennummer", "86095742719")})
        self.assertEqual(t.vorschlag({("Kundennummer", "86095742719")}), (VERSICHERUNG, 1))
        self.assertEqual(t.vorschlag({("Steuer-ID", "86 095 742 719")}), (None, 0))
        # Reihenfolge nach Rubrik, auch wenn die Art einer späteren Rubrik in ARTEN weiter vorn steht
        for _ in range(2):
            t.hinzu(VERSICHERUNG, {("Versichertennr.", "A123456780"), ("Steuernummer", "123/456/78901")})
        self.assertEqual([osb.rubrik(m[0]) for m in t.von_ordner(VERSICHERUNG)], ["A", "B", "B"])
        self.assertEqual([osb.rubrik(a) for a in ("Name", "Domain", "Kontonummer", "Steuer-ID", "Empfänger", "FIN")],
                         ["A", "A", "B", "B", "B", "C"])

    def test_postfach_handelsregister_gegenstand(self):
        self.assertEqual(osb.merkmale("Postfach 12 34 56, 80001 Musterstadt"), {("Postfach", "12 34 56 80001")})
        self.assertEqual(osb.merkmale("Postfach 123456"), set())          # ohne PLZ: wiederholt sich von Ort zu Ort
        self.assertEqual(osb.merkmale("Amtsgericht Musterstadt HRB 12345"), {("Handelsregister", "HRB 12345")})
        self.assertEqual(osb.merkmale("amtl. Kennzeichen: M-AB 1234"), {("Kennzeichen", "M-AB 1234")})
        self.assertEqual(osb.merkmale("FIN WVWZZZ1JZXW000001"), {("FIN", "WVWZZZ1JZXW000001")})
        self.assertEqual(osb.merkmale("Flurstück Nr. 123/4, Gemarkung Musterdorf"), {("Flurstück", "Flurstück 123/4")})
        self.assertEqual(osb.schluessel("Flurstück", "Flurstück 123/4"),
                         osb.schluessel("Flurstück", "Flurstück 123/4".upper()))

    def test_tabelle_spaltenweise_gelesen(self):
        """Rückmeldung Peter 05.12.2026: „Kundennummer fehlt ganz“ / „wird nur in zwei Dokumenten gefunden“ - die
        Textebene liest Tabellen im Briefkopf spaltenweise, die Kundennummer bekam den Wert der Rechnungsnummer."""
        danach = "Rechnungs.-Nr.\nKundennr.\n278.258\n2130050\n12345 Musterstadt\nRechnungsdatum : 12.01.2017"
        self.assertEqual({w for a, w in osb.merkmale(danach) if a == "Kundennummer"}, {"2130050"})
        dazwischen = "Beleg-Nr,\nAuftrags-Nr,\nKunden-Nr,\n495640906/31,07.2012\n294729931\n12345 Musterstadt\n24757665\nVersandart"
        self.assertEqual({w for a, w in osb.merkmale(dazwischen) if a == "Kundennummer"}, {"24757665"})
        davor = "450706064 / 15.08.2016\n250833060\n24757665\nRechnungs-Nr.\nAuftrags-Nr.\nKunden-Nr.\nVersandart"
        self.assertEqual({w for a, w in osb.merkmale(davor) if a == "Kundennummer"}, {"24757665"})
        # einzeln: Wert in der nächsten Zeile, auch hinter einem als Semikolon gelesenen Doppelpunkt
        self.assertIn(("Kundennummer", "552587459"), osb.merkmale("Ihre Kundennummer; \n552587459\nSehr geehrter"))
        self.assertIn(("Spendernummer", "0999515"), osb.merkmale("Spender-Nr.: 0999515   Quittungs-Nr.: 11935897"))
        self.assertIn(("Kennzeichen", "XY-AB 123"), osb.merkmale("Amtl. Kennz. : XY-AB 123"))

    def test_handelsregister_nicht_abgeschnitten(self):
        """Rückmeldung Peter 05.12.2026: „Handelsregister falsch gelesen?“ - aus „HRB 2023^“ (letzte Ziffer verlesen)
        wurde ein zweites Merkmal „HRB 2023“ neben „HRB 20231“."""
        self.assertEqual(osb.merkmale("Registergericht: Stuttgart HRB 2023^"), set())
        self.assertEqual(osb.merkmale("Registergericht Stuttgart HRB 20231."), {("Handelsregister", "HRB 20231")})

    def test_adressen_aus_dem_briefkopf(self):
        """Rückmeldungen Peter 05.12.2026: „Adresse fehlt komplett“, „Falsche Adresse“, „Adresse unvollständig“."""
        # zweiteilig - gleich wie zusammengeschrieben
        self.assertEqual(osb.merkmale("Muster AG\nMusterdorfer Str. 57\n12345 Musterstadt"),
                         {("Adresse", "musterdorferstr. 57")})
        self.assertEqual(osb.merkmale("Muster AG, Musterdorferstraße 57"), {("Adresse", "musterdorferstr. 57")})
        # Hausnummer mit Lesefehlern, Trennpunkt als G gelesen
        self.assertEqual(osb.merkmale("Hilfe e.V. G Musterstraßei3 G 12345 Musterstadt"), {("Adresse", "musterstr. 13")})
        self.assertEqual(osb.merkmale("Versand GmbH G Bahnhofstr. 9 G D-35440 Musterstadt"),
                         {("Adresse", "bahnhofstr. 9")})
        self.assertEqual(osb.merkmale("am Bahnhofsplatz im Zentrum"), set())
        self.assertEqual(osb.merkmale("Abfahrt Innerer Ring II Richtung Nord"), set())   # II ist keine Hausnummer 11
        # Anschriftfeld: heißt „Empfänger“, zählt aber (Briefe an ein anderes Familienmitglied liegen oft woanders)
        self.assertEqual(osb.merkmale("SIE\nHerrn Max Mustermann\nMusterweg 3\n12345 Musterstadt"),
                         {("Empfänger", "musterweg 3")})
        self.assertEqual(osb.merkmale("Frau\nErika Mustermann\nMusterweg 3\n12345 Musterstadt"),
                         {("Empfänger", "musterweg 3")})
        self.assertEqual(osb.merkmal_schluessel("Empfänger", "musterweg 3"), osb.merkmal_schluessel("Adresse", "musterweg 3"))
        s = osb.Steckbriefe()
        for brief in ("Herrn\nMax Mustermann\nMusterweg 3", "Max Mustermann, Musterweg 3"):
            s.hinzu(STADTWERKE, osb.merkmale(brief))
        self.assertEqual(s.von_ordner(STADTWERKE), [("Empfänger", "musterweg 3", 2, False)])   # ein Merkmal
        # Absenderzeile ohne Straße: Großkunden-PLZ
        self.assertEqual(osb.merkmale("Muster Lebensversicherungs-AG, 10850 Musterstadt"),
                         {("Adresse", "10850 musterstadt")})

    def test_schreibweise_mit_trennzeichen(self):
        """Peter 27.11.2026: „Bei der Steuernummer sind die ‚/‘ auch wichtig“ - angezeigt wie im Dokument, verglichen
        ohne Trennzeichen."""
        self.assertIn(("Steuernummer", "123/456/78901"), osb.merkmale("Steuernummer: 123/456/78901\nBei Rückfragen"))
        self.assertEqual(osb.schluessel("Nummer", "123/456/78901"), osb.schluessel("Kennung", "12345678901"))
        self.assertEqual(osb.schluessel("Nummer", "4711 0815"), osb.schluessel("Nummer", "47110815"))
        self.assertEqual(osb.anzeige("Nummer", {"12345678901": 2, "123/456/78901": 1}), "123/456/78901")
        self.assertEqual(osb.anzeige("Kennung", {"KD-4711": 1, "KD4711": 1}), "KD-4711")       # Gleichstand: mit Trenner
        s = osb.Steckbriefe()
        for nummer in ("123/456/78901", "123/456/78901", "123 456 78901"):
            s.hinzu("Finanzamt", osb.merkmale(f"Steuernummer: {nummer}\nBescheid"))
        self.assertIn(("Steuernummer", "123/456/78901", 3, False), s.von_ordner("Finanzamt"))

    def test_nummern_iban_adressen(self):
        m = osb.merkmale(BRIEF_STADTWERKE)
        self.assertIn(("Kundennummer", "4711 0815"), m)       # Schreibweise aus dem Dokument (Vergleich: schluessel)
        self.assertIn(("IBAN", "DE12 3456 7890 1234 5678 90"), m)
        self.assertIn(("Adresse", "werkstr. 7"), m)           # straße -> str., klein
        self.assertIn(("Adresse", "musterweg 3"), m)

    def test_adresse_am_zeilenende_gleich_wie_mit_komma(self):
        # KID-Test 15.11.2026: im Anschriftfeld folgt der Ort in der nächsten Zeile - „musterweg 3\n“ zählte als
        # anderes Merkmal als „musterweg 3“ und teilte die Stimmen
        self.assertIn(("Adresse", "musterweg 3"), osb.merkmale("Max Mustermann\nMusterweg 3\n12345 Musterstadt"))
        self.assertIn(("Adresse", "hauptstr. 5a"), osb.merkmale("Hauptstraße 5 a, 12345 Musterstadt"))

    def test_datum_jahr_und_betrag_sind_keine_kennung(self):
        werte = {w for _, w in osb.merkmale("Am 03.02.2024 im Jahr 2024 zahlten Sie 1234,56 EUR")}
        self.assertNotIn("03022024", werte)
        self.assertNotIn("2024", werte)
        self.assertFalse(any(w.startswith("1234") for w in werte), werte)

    def test_leerer_text(self):
        self.assertEqual(osb.merkmale(None), set())
        self.assertEqual(osb.merkmale(""), set())


class TestSteckbriefe(unittest.TestCase):
    def _bestand(self, ausgeschlossen=()):
        ablagen = [(STADTWERKE + plattform.pfad("\\r1.pdf"), BRIEF_STADTWERKE), (STADTWERKE + plattform.pfad("\\r2.pdf"), BRIEF_STADTWERKE),
                   (VERSICHERUNG + plattform.pfad("\\v1.pdf"), BRIEF_VERSICHERUNG), (VERSICHERUNG + plattform.pfad("\\v2.pdf"), BRIEF_VERSICHERUNG),
                   (plattform.pfad("0_Unsicher\\x.pdf"), BRIEF_STADTWERKE), (plattform.pfad("S - T\\lose.pdf"), BRIEF_STADTWERKE)]
        return osb.baue(ablagen, ORDNER, ausgeschlossen=ausgeschlossen)

    def test_vorschlag_ueber_wiederkehrende_merkmale(self):
        ordner, n = self._bestand().vorschlag(osb.merkmale("Ihre Kundennummer 4711-0815, neue Abschlagszahlung"))
        self.assertEqual(ordner, STADTWERKE)
        self.assertEqual(n, 1)

    def test_eigene_adresse_unterscheidet_nicht(self):
        # Musterweg 3 steht in beiden Ordnern - nur 50 % in einem, also kein Merkmal
        self.assertEqual(self._bestand().vorschlag({("Adresse", "musterweg 3")}), (None, 0))
        self.assertNotIn("musterweg 3", [w for _, w, _, _ in self._bestand().von_ordner(STADTWERKE)])
        self.assertIn("werkstr. 7", [w for _, w, _, _ in self._bestand().von_ordner(STADTWERKE)])

    def test_ein_dokument_reicht_nicht(self):
        s = osb.Steckbriefe()
        s.hinzu(STADTWERKE, osb.merkmale(BRIEF_STADTWERKE))
        self.assertEqual(s.vorschlag(osb.merkmale(BRIEF_STADTWERKE)), (None, 0))
        s.hinzu(STADTWERKE, osb.merkmale(BRIEF_STADTWERKE))
        self.assertEqual(s.vorschlag(osb.merkmale(BRIEF_STADTWERKE))[0], STADTWERKE)

    def test_nur_ablageziele_zaehlen(self):
        # 0_Unsicher und ein Dokument direkt in der Buchstabengruppe sind keine Stimme: Werkstraße liegt 2x im Ordner
        merkmale = dict(((w, n) for _, w, n, _ in self._bestand().von_ordner(STADTWERKE)))
        self.assertEqual(merkmale["werkstr. 7"], 2)

    def test_mehrdeutig_gibt_keinen_vorschlag(self):
        s = osb.Steckbriefe()
        for _ in range(2):
            s.hinzu(STADTWERKE, {("Nummer", "111111"), ("Nummer", "222222"), ("Nummer", "333333")})
            s.hinzu(VERSICHERUNG, {("Nummer", "999999")})
        self.assertEqual(s.vorschlag({("Nummer", "111111"), ("Nummer", "999999")}), (None, 0))      # 1 : 1
        self.assertEqual(s.vorschlag({("Nummer", "111111"), ("Nummer", "222222"), ("Nummer", "999999")}),
                         (STADTWERKE, 2))                                                            # 2 : 1
        for _ in range(2):
            s.hinzu(VERSICHERUNG, {("Nummer", "888888")})
        self.assertEqual(s.vorschlag({("Nummer", "111111"), ("Nummer", "222222"), ("Nummer", "333333"),
                                      ("Nummer", "999999"), ("Nummer", "888888")}), (None, 0))       # 3 : 2

    def test_ausgeschlossenes_merkmal_zaehlt_nicht(self):
        s = self._bestand(ausgeschlossen=[(STADTWERKE, "Nummer", "47110815")])
        self.assertEqual(s.vorschlag({("Nummer", "47110815")}), (None, 0))
        angezeigt = [m for m in s.von_ordner(STADTWERKE) if m[1] == "4711 0815"]
        self.assertEqual(angezeigt[0][3], True)               # das Wiki zeigt es als ausgeschlossen (alte Form gespeichert)

    def test_ordnernamen_wie_in_der_sammlung(self):
        s = osb.Steckbriefe()
        for _ in range(2):
            s.hinzu(plattform.pfad("S - T\\Stadtwerke Musterstadt"), {("Nummer", "123456")})
        self.assertEqual(s.vorschlag({("Nummer", "123456")})[0], plattform.pfad("S - T\\Stadtwerke Musterstadt"))
        self.assertEqual(s.ordner(), [plattform.pfad("S - T\\Stadtwerke Musterstadt")])


def _e(ziel, sicher=True, probleme=None, **mehr):
    e = {"pdf_path": "x.pdf", "titel": "Rechnung", "datum": "2024-02-03", "zielordner": ziel, "ordner_neu": False,
         "sicher": sicher, "probleme": probleme if probleme is not None else ([] if sicher else ["?"]),
         "neuer_dateiname": "20240203_Rechnung.pdf" if sicher else "", "ordner_per_alias": False}
    e.update(mehr)
    return e


BANK = plattform.pfad("A - B\\Beispielbank")


def _bankbrief(ust_id):
    return f"Beispielbank AG, Bankplatz 2, 12345 Musterstadt\nUSt-IdNr. {ust_id}\nIhr Kontoauszug"


class TestListenDokumente(unittest.TestCase):
    """Peter 09.12.2026: Ein Kontoauszug-Ordner lernte die Gläubiger-ID eines Versicherers (jede Lastschrift steht mit
    ihr im Auszug) und zog dessen Beitragsrechnung zur Rückfrage an sich. Fremde Kennungen einer Liste zählen nicht."""

    KONTO = plattform.pfad("K - L\\Musterbank\\Kontoauszug")
    IDS = ("DE98ZZZ09999999991", "DE98ZZZ09999999992", "DE98ZZZ09999999993")

    def _auszug(self):
        return "Kontoauszug\n" + "\n".join(f"Lastschrift Gläubiger-ID {g} Mandat 1" for g in self.IDS)

    def test_kennungen_einer_liste_zaehlen_nicht(self):
        s = osb.Steckbriefe()
        for _ in range(2):
            s.hinzu(self.KONTO, osb.merkmale(self._auszug()))
        rechnung = osb.merkmale(f"Beitragsrechnung, Gläubiger-ID {self.IDS[0]}")
        self.assertEqual(s.vorschlag(rechnung), (None, 0))

    def test_zwei_kennungen_bleiben_merkmale(self):
        # unter LISTE_AB: ein Absender mit zwei Konten bleibt erkennbar
        s = osb.Steckbriefe()
        zwei = "".join(f"IBAN DE12 3456 7890 1234 5678 9{i}\n" for i in (1, 2))
        for _ in range(2):
            s.hinzu(self.KONTO, osb.merkmale(zwei))
        self.assertEqual(s.vorschlag(osb.merkmale("IBAN DE12 3456 7890 1234 5678 91"))[0], self.KONTO)

    def test_schreibweisen_derselben_kennung_sind_eine(self):
        menge = {("IBAN", "DE12 3456 7890 1234 5678 91"), ("IBAN", "DE12345678901234567891"),
                 ("IBAN", "DE12 3456 7890 1234 5678 92")}
        self.assertEqual(osb.ohne_listen_kennungen(menge), menge)


class TestVerwechslungenDerTexterkennung(unittest.TestCase):
    """Einschub A (Peter 26.11.2026): Bei „Scan niedrig“ stand dieselbe USt-IdNr. als 0E000000099, OE000000099 und
    DEO00000099 in den Prüfbriefen - Anzeige „0E000000099“ und zwei halbe Merkmale statt einem."""

    def test_schluessel_setzt_verwechselbare_zeichen_gleich(self):
        gleich = {osb.schluessel("Kennung", w) for w in ("0E000000099", "OE000000099", "DEO00000099", "DEOO0000099",
                                                         "DE000000099", "de000000099")}
        self.assertEqual(len(gleich), 1)
        self.assertEqual(osb.schluessel("IBAN", "DE89 37O4 0044 O532 0130 00".replace(" ", "")),
                         osb.schluessel("IBAN", "DE89370400440532013000"))
        self.assertNotEqual(osb.schluessel("Kennung", "DE000000099"), osb.schluessel("Kennung", "DE000000098"))
        self.assertEqual(osb.schluessel("Adresse", "bankplatz 2"), "bankplatz 2")   # Adressen bleiben, wie sie sind

    def test_anzeige_bevorzugt_ein_bekanntes_muster(self):
        self.assertEqual(osb.anzeige("Kennung", {"0E000000099": 3, "OE000000099": 1}), "DE000000099")
        # gültige IBAN-Prüfziffer schlägt die häufigere, falsch gelesene Schreibweise
        self.assertEqual(osb.anzeige("IBAN", {"DE89370400440532O13000": 3, "DE89370400440532013000": 1}),
                         "DE89 3704 0044 0532 0130 00")                                    # IBAN in Vierergruppen
        self.assertEqual(osb.anzeige("Kennung", {"0E1234567": 2, "OE1234567": 1}), "0E1234567")   # kein Muster: häufigste
        self.assertEqual(osb.anzeige("Kennung", {"KD5123": 2, "KDS123": 2}), "KD5123")         # Gleichstand: fest
        self.assertEqual(osb.anzeige("Adresse", {"bankplatz 2": 4}), "bankplatz 2")
        # Gläubiger-ID: in keinem Dokument richtig gelesen (Z als 2, D als 0) - aus dem Schlüssel zurückgewonnen
        self.assertEqual(osb.anzeige("IBAN", {"DE00ZZ200000012345": 2, "0E00Z2Z00000012345": 1}), "DE00ZZZ00000012345")

    def test_alle_schreibweisen_sind_ein_merkmal(self):
        s = osb.Steckbriefe()
        for ust_id in ("0E000000099", "0E000000099", "OE000000099", "0E000000099 und DEO00000099"):
            s.hinzu(BANK, osb.merkmale(_bankbrief(ust_id)))
        kennungen = [m for m in s.von_ordner(BANK) if m[0] != "Adresse"]
        self.assertEqual(kennungen, [("USt-IdNr.", "DE000000099", 4, False)])   # 4 Dokumente, nicht 3 + 1 + ...
        self.assertEqual(s.vorschlag(osb.merkmale("Rechnung, USt-IdNr. DE000000099")), (BANK, 1))

    def test_ausschluss_gilt_fuer_jede_schreibweise(self):
        s = osb.Steckbriefe(ausgeschlossen=[(BANK, "Kennung", "OE000000099")])   # so stand es früher in der Anzeige
        for ust_id in ("0E000000099", "OE000000099"):
            s.hinzu(BANK, osb.merkmale(_bankbrief(ust_id)))
        self.assertIn(("USt-IdNr.", "DE000000099", 2, True), s.von_ordner(BANK))
        self.assertEqual(s.vorschlag({("Kennung", "DE000000099")}), (None, 0))
        s.lasse_zu(BANK, "Kennung", "DE000000099")
        self.assertEqual(s.vorschlag({("Kennung", "DEO00000099")}), (BANK, 1))
        s.schliesse_aus(BANK, "Kennung", "DE000000099")
        self.assertEqual(s.vorschlag({("Kennung", "OE000000099")}), (None, 0))

    def test_belege_in_jeder_schreibweise(self):
        ablagen = [(os.path.join(BANK, f"brief{n}.pdf"), _bankbrief(w)) for n, w in enumerate(("0E000000099", "OE000000099"))]
        _s, dokumente = osb.ansicht(ablagen, [BANK])
        self.assertEqual(len(osb.belege(dokumente, BANK, "Kennung", "DE000000099")), 2)


FINANZAMT = plattform.pfad("F - G\\Finanzamt Musterstadt")


class TestGleicherWertEinMerkmal(unittest.TestCase):
    """Peter 27.11.2026: Die Steuernummer stand als Nummer und als Kennung da, die Gläubiger-ID als IBAN und Kennung.
    „Aber eine IBAN ist nicht immer eine Kennung“ - darum nur derselbe Wert ein Merkmal, verschiedene bleiben getrennt."""

    def test_nummer_und_kennung_mit_gleichem_wert(self):
        s = osb.Steckbriefe()
        s.hinzu(FINANZAMT, osb.merkmale("Steuernummer: 123/456/78901\nBescheid"))
        s.hinzu(FINANZAMT, osb.merkmale("Stcuemummer 123/456/78901\nBescheid"))   # Beschriftung verlesen: nur Kennung
        nummern = [m for m in s.von_ordner(FINANZAMT) if m[0] != "Adresse"]
        self.assertEqual(nummern, [("Steuernummer", "123/456/78901", 2, False)])
        self.assertEqual(s.vorschlag(osb.merkmale("Steuernummer: 123/456/78901")), (FINANZAMT, 1))   # eine Stimme

    def test_verschiedene_werte_bleiben_getrennt(self):
        s = osb.Steckbriefe()
        for _ in range(2):
            s.hinzu(FINANZAMT, {("IBAN", "DE89 3704 0044 0532 0130 00"), ("Kennung", "DE000000099")})
        self.assertEqual(sorted(m[0] for m in s.von_ordner(FINANZAMT)), ["IBAN", "USt-IdNr."])

    def test_glaeubiger_id_ist_keine_iban(self):
        for text in ("Gläubiger-ID DE98ZZZ09999999999", "Gläubiger-ID DE00ZZ200000012345"):
            arten = {a for a, _w in osb.merkmale(text)}
            self.assertEqual(arten, {"Gläubiger-ID"}, text)
        self.assertIn(("IBAN", "DE89 3704 0044 0532 0130 00"), osb.merkmale("IBAN DE89 3704 0044 0532 0130 00"))
        self.assertIn("IBAN", {a for a, _w in osb.merkmale("IBAN DE12 2220 0000 1234 5678 90")})   # 222 ist kein ZZZ

    def test_ausschluss_und_belege_ueber_die_art_hinweg(self):
        s = osb.Steckbriefe(ausgeschlossen=[(FINANZAMT, "Kennung", "12345678901")])
        for _ in range(2):
            s.hinzu(FINANZAMT, osb.merkmale("Steuernummer: 123/456/78901"))
        self.assertIn(("Steuernummer", "123/456/78901", 2, True), s.von_ordner(FINANZAMT))
        _s, dokumente = osb.ansicht([(os.path.join(FINANZAMT, "a.pdf"),"Stcuemummer 123/456/78901")], [FINANZAMT])
        self.assertEqual(len(osb.belege(dokumente, FINANZAMT, "Nummer", "123/456/78901")), 1)


class TestMarkierungAusDemWiki(unittest.TestCase):
    """Einschub B: das Fenster „Ablageordner“ sagt der Vorschau, welches Merkmal sie in welchem Dokument markiert."""

    def setUp(self):
        from tools import wiki_ablageordner
        self.f = MagicMock()
        self.F = wiki_ablageordner.AblageordnerFenster
        self.modul = wiki_ablageordner
        self.f.app.master_folder = plattform.pfad("C:\\Sammlung")
        self.vorschau = self.f._vorschau.return_value

    def test_beleg_klick_markiert_vor_dem_anzeigen(self):
        import os
        ablauf = MagicMock()
        self.f._markiere.side_effect = lambda *a: ablauf.markiere(*a)
        self.f.app.folder_manager.zeige_dokument.side_effect = lambda p: ablauf.zeige(p) or True
        self.f.tree_belege.selection.return_value = ("0",)
        self.f._belege = [plattform.pfad("Bank\\brief.pdf")]
        self.f._gewaehltes_merkmal.return_value = ("Kennung", "DE000000099", False)
        self.F._beleg_zeigen(self.f)
        pfad = os.path.join(plattform.pfad("C:\\Sammlung"), plattform.pfad("Bank\\brief.pdf"))
        self.assertEqual([c[0] for c in ablauf.mock_calls if c[0] in ("markiere", "zeige")], ["markiere", "zeige"])
        self.assertEqual(ablauf.mock_calls[0].args, (pfad, ("Kennung", "DE000000099", False)))

    def test_weitergeben_und_aufheben(self):
        self.F._markiere(self.f, plattform.pfad("C:\\Sammlung\\Bank\\brief.pdf"), ("IBAN", "DE89370400440532013000", False))
        self.vorschau.markiere_merkmal.assert_called_with(plattform.pfad("C:\\Sammlung\\Bank\\brief.pdf"), "IBAN",
                                                          "DE89370400440532013000")
        self.F._markiere(self.f)
        self.vorschau.markiere_merkmal.assert_called_with()

    @nur_windows("Groß/klein: unter Windows derselbe Pfad, unter Linux zwei Dateien")
    def test_anderes_merkmal_zieht_nur_im_beleg_mit(self):
        self.f._belege = [plattform.pfad("Bank\\brief.pdf")]
        self.f.app.current_preview_path = plattform.pfad("c:\\sammlung\\bank\\BRIEF.pdf")
        self.F._markierung_nachziehen(self.f, ("Kennung", "67890", False))
        self.f._markiere.assert_called_with(plattform.pfad("c:\\sammlung\\bank\\BRIEF.pdf"), ("Kennung", "67890", False))
        self.f.app.current_preview_path = plattform.pfad("C:\\Sammlung\\Bank\\anderer.pdf")
        self.F._markierung_nachziehen(self.f, ("Kennung", "67890", False))
        self.f._markiere.assert_called_with(None, None)
        self.F._markierung_nachziehen(self.f, None)
        self.f._markiere.assert_called_with(None, None)

    def test_beleg_in_vorschau(self):
        self.assertIsNone(self.modul.beleg_in_vorschau([plattform.pfad("Bank\\brief.pdf")], plattform.pfad("C:\\Sammlung"), None))
        self.assertEqual(self.modul.beleg_in_vorschau([plattform.pfad("Bank\\brief.pdf")], plattform.pfad("C:\\Sammlung"),
                                                      plattform.pfad("C:\\Sammlung\\Bank\\brief.pdf")), plattform.pfad("C:\\Sammlung\\Bank\\brief.pdf"))


class TestRegelD(unittest.TestCase):
    AEHNLICH = auto_pilot._PROBLEM_AEHNLICHER_ORDNER + " 'x'"

    def test_bestaetigt_sichere_ablage(self):
        e = _e(STADTWERKE)
        self.assertIs(auto_pilot.wende_steckbrief_an(e, STADTWERKE, None, ORDNER, 3), e)

    def test_sperrt_widersprechende_sichere_ablage(self):
        neu = auto_pilot.wende_steckbrief_an(_e(VERSICHERUNG), STADTWERKE, None, ORDNER, 2)
        self.assertFalse(neu["sicher"])
        self.assertEqual(neu["zielordner"], STADTWERKE)        # Steckbrief-Ordner vorgewählt
        self.assertEqual(neu["neuer_dateiname"], "")
        self.assertTrue(neu["probleme"][-1].startswith(auto_pilot._PROBLEM_STECKBRIEF), neu["probleme"])
        self.assertIn(VERSICHERUNG, neu["probleme"][-1])         # was KID wollte, steht dabei

    def test_rueckfrage_mit_zustimmender_vorwahl_wird_sicher(self):
        neu = auto_pilot.wende_steckbrief_an(_e(STADTWERKE, False, [self.AEHNLICH]), STADTWERKE, None, ORDNER, 2)
        self.assertTrue(neu["sicher"], neu["probleme"])
        self.assertEqual(neu["ordner_hinweis"], auto_pilot.STECKBRIEF_HINWEIS)
        self.assertFalse(neu["ordner_per_alias"])

    def test_rueckfrage_mit_zustimmender_zweitmeinung_wird_sicher(self):
        neu = auto_pilot.wende_steckbrief_an(_e("", False, ["kein Zielordner und kein Absender erkannt"]),
                                             STADTWERKE, [(STADTWERKE, 0.6), (VERSICHERUNG, 0.3)], ORDNER, 2)
        self.assertTrue(neu["sicher"], neu["probleme"])
        self.assertEqual(neu["zielordner"], STADTWERKE)

    def test_ohne_zweites_signal_nur_vorwahl(self):
        neu = auto_pilot.wende_steckbrief_an(_e(VERSICHERUNG, False, [self.AEHNLICH]), STADTWERKE,
                                             [(VERSICHERUNG, 0.7)], ORDNER, 2)
        self.assertFalse(neu["sicher"])
        self.assertEqual(neu["zielordner"], STADTWERKE)

    def test_anderer_grund_bleibt_rueckfrage(self):
        # Ein fehlendes Datum macht ein richtiger Ordner nicht besser
        e = _e(STADTWERKE, False, ["kein plausibles Dokumentdatum erkannt"])
        self.assertIs(auto_pilot.wende_steckbrief_an(e, STADTWERKE, None, ORDNER, 2), e)   # unverändert

    def test_alias_sammelordner_und_unbekannter_ordner_bleiben(self):
        for e in (_e(VERSICHERUNG, ordner_per_alias=True), _e(VERSICHERUNG, ordner_sammel=True)):
            self.assertIs(auto_pilot.wende_steckbrief_an(e, STADTWERKE, None, ORDNER, 2), e)
        e = _e(VERSICHERUNG)
        self.assertIs(auto_pilot.wende_steckbrief_an(e, "Gibt es nicht", None, ORDNER, 2), e)
        self.assertIs(auto_pilot.wende_steckbrief_an(e, None, None, ORDNER, 0), e)

    def test_zielordner_klick_raeumt_den_hinweis_weg(self):
        neu = auto_pilot.wende_steckbrief_an(_e(VERSICHERUNG), STADTWERKE, None, ORDNER, 2)
        bestaetigt = auto_pilot.wende_zielordner_an(neu, STADTWERKE, ORDNER)
        self.assertTrue(bestaetigt["sicher"], bestaetigt["probleme"])


class TestAnsicht(unittest.TestCase):
    """Schritt 3: Wiki-Bereich „Ablageordner“ - Belege je Merkmal, Ausschließen in der offenen Anzeige."""

    def setUp(self):
        self.s, self.dokumente = osb.ansicht(
            [(STADTWERKE + plattform.pfad("\\r1.pdf"), BRIEF_STADTWERKE), (STADTWERKE + plattform.pfad("\\r2.pdf"), BRIEF_STADTWERKE),
             (STADTWERKE + plattform.pfad("\\anders.pdf"), "Kundennummer: 1234 5678"), (VERSICHERUNG + plattform.pfad("\\v1.pdf"), BRIEF_VERSICHERUNG),
             (plattform.pfad("0_Unsicher\\x.pdf"), BRIEF_STADTWERKE)], ORDNER)

    def test_belege_eines_merkmals(self):
        self.assertEqual(osb.belege(self.dokumente, STADTWERKE, "Nummer", "47110815"),
                         [STADTWERKE + plattform.pfad("\\r1.pdf"), STADTWERKE + plattform.pfad("\\r2.pdf")])
        self.assertEqual(osb.belege(self.dokumente, "0_Unsicher", "Nummer", "47110815"), [])   # kein Ablageziel
        self.assertEqual(self.s.vorschlag({("Nummer", "47110815")}), (STADTWERKE, 1))       # zählt wie baue()

    def test_ausschliessen_und_zulassen(self):
        self.s.schliesse_aus(STADTWERKE.upper(), "Nummer", "47110815")
        self.assertEqual(self.s.vorschlag({("Nummer", "47110815")}), (None, 0))
        self.s.lasse_zu(STADTWERKE, "Nummer", "47110815")
        self.assertEqual(self.s.vorschlag({("Nummer", "47110815")}), (STADTWERKE, 1))

    def test_absendername_nur_angezeigt(self):
        """Schritt 2: der gespeicherte Absender (KID_ABSENDER) erscheint als „Name“ in Rubrik A, eine Schreibweise je
        Absender, und stimmt nie ab."""
        from tools import wiki_ablageordner as fenster
        r1, r2 = STADTWERKE + plattform.pfad("\\r1.pdf"), STADTWERKE + plattform.pfad("\\r2.pdf")
        namen = fenster.absender_namen([(r1, "Stadtwerke Musterstadt GmbH"), (r2, "Stadtwerke  Musterstadt"),
                                        (plattform.pfad("x\\y.pdf"), "Stadtwerke Musterstadt GmbH"), (r2 + "x", "")])
        self.assertEqual(set(namen.values()), {"Stadtwerke Musterstadt GmbH"})   # häufigste Schreibweise
        s, _d = osb.ansicht([(r1, BRIEF_STADTWERKE), (r2, BRIEF_STADTWERKE)], ORDNER, namen=namen)
        zeilen = fenster.merkmal_zeilen(s, STADTWERKE)
        self.assertIn(("A", "Name", "Stadtwerke Musterstadt GmbH", 2, "nur Anzeige", False), zeilen)
        self.assertEqual([z[0] for z in zeilen], sorted(z[0] for z in zeilen))   # nach Rubrik geordnet
        self.assertEqual(s.vorschlag({("Name", "Stadtwerke Musterstadt GmbH")}), (None, 0))
        self.assertEqual(fenster.ordner_zeilen(s)[0][1], len(zeilen) - 1)      # „nur Anzeige“ zählt links nicht mit

    def test_anzeigezeilen(self):
        from tools import wiki_ablageordner as fenster
        self.s.schliesse_aus(STADTWERKE, "Nummer", "47110815")
        zeilen = fenster.ordner_zeilen(self.s)
        self.assertEqual([z[0] for z in zeilen], [STADTWERKE])      # Versicherung: nur 1 Dokument, keine Merkmale
        gilt, aus = zeilen[0][1:]
        self.assertEqual(aus, 1)
        self.assertEqual(gilt, len(self.s.von_ordner(STADTWERKE)) - 1)
        self.assertEqual(fenster.ordner_zeilen(self.s, "versich"), [])
        merkmal = next(z for z in fenster.merkmal_zeilen(self.s, STADTWERKE) if z[2] == "4711 0815")
        self.assertEqual(merkmal, ("B", "Kundennummer", "4711 0815", 2, "ausgeschlossen", True))


class TestEinbau(unittest.TestCase):
    """Schritt 2: Steckbriefe aus dem Index, Regel D in entscheide_gelesen / entscheide_im_stapel."""

    def _steckbriefe(self):
        index = MagicMock()
        index.ablage_texte.return_value = [(STADTWERKE + plattform.pfad("\\r1.pdf"), BRIEF_STADTWERKE),
                                           (STADTWERKE + plattform.pfad("\\r2.pdf"), BRIEF_STADTWERKE)]
        return osb.lade(index, ORDNER)

    def _gelesen(self):
        return {"pdf_path": "neu.pdf", "png": b"png", "schreibschutz": None, "ki_antwort": {},
                "merkmale": osb.merkmale("Kundennummer: 4711 0815")}

    def test_lade_aus_dem_index(self):
        self.assertEqual(self._steckbriefe().vorschlag({("Nummer", "47110815")}), (STADTWERKE, 1))

    def test_lade_fehler_gibt_leere_steckbriefe(self):
        index, logger = MagicMock(), MagicMock()
        index.ablage_texte.side_effect = OSError("Index gesperrt")
        self.assertEqual(osb.lade(index, ORDNER, logger=logger).vorschlag({("Nummer", "47110815")}), (None, 0))
        logger.warning.assert_called_once()
        self.assertEqual(osb.lade(None, ORDNER).ordner(), [])

    def test_lies_dokument_sammelt_die_merkmale_aus_der_textebene(self):
        with patch("auto_pilot.PDFHandler.get_write_protection", return_value=None), \
                patch("auto_pilot.PDFHandler.render_page_png", return_value=None), \
                patch("auto_pilot.PDFHandler.get_fulltext", return_value=BRIEF_STADTWERKE):
            gelesen = auto_pilot.lies_dokument("neu.pdf", [], "http://x", "m")
        self.assertIn(("Kundennummer", "4711 0815"), gelesen["merkmale"])

    def test_entscheide_gelesen_sperrt_per_steckbrief(self):
        with patch("auto_pilot.baue_entscheidung", return_value=_e(VERSICHERUNG)):
            ohne = auto_pilot.entscheide_gelesen(self._gelesen(), ORDNER, "http://x")
            mit = auto_pilot.entscheide_gelesen(self._gelesen(), ORDNER, "http://x", steckbriefe=self._steckbriefe())
        self.assertTrue(ohne["sicher"])
        self.assertFalse(mit["sicher"])
        self.assertEqual(mit["zielordner"], STADTWERKE)

    def test_zweitmeinung_ist_das_zweite_signal(self):
        # Die Zweitmeinung allein ist zu schwach (60 %), mit dem Steckbrief zusammen gilt ihr erster Platz
        unsicher = _e("", False, ["kein Zielordner und kein Absender erkannt"])
        with patch("auto_pilot.baue_entscheidung", return_value=unsicher):
            e = auto_pilot.entscheide_gelesen(self._gelesen(), ORDNER, "http://x", entscheidungsmodell="clef",
                                              rangliste=[(STADTWERKE, 0.6), (VERSICHERUNG, 0.3)],
                                              steckbriefe=self._steckbriefe())
        self.assertTrue(e["sicher"], e["probleme"])
        self.assertEqual(e["ordner_hinweis"], auto_pilot.STECKBRIEF_HINWEIS)

    def test_im_stapel_nur_fuer_die_endgueltige_entscheidung(self):
        aufrufe = []

        def entscheide(g, ordner, url, **k):
            aufrufe.append(k.get("steckbriefe"))
            return {"ordner_neu": True, "sicher": True}
        steckbriefe = self._steckbriefe()
        with patch("auto_pilot.entscheide_gelesen", side_effect=entscheide):
            auto_pilot.entscheide_im_stapel(self._gelesen(), ORDNER, "http://x", "clef", rangliste=["alt"],
                                            ordner_stand=1, steckbriefe=steckbriefe)
        self.assertEqual(aufrufe, [None, steckbriefe])   # die Vorab-Prüfung „neuer Ordner?“ ohne Steckbrief


if __name__ == "__main__":
    unittest.main()
