"""Tests für nas_vorlesen.py (Etappe 16 Schritt 7d): der Dienst auf dem NAS liest vor, der PC legt ab. Nur Musterdaten."""
import os
import shutil
import tempfile
import unittest
import urllib.error
from unittest.mock import MagicMock, patch

import auto_pilot
import auto_pilot_service
import nas_austausch
import nas_vorlesen
import server_wecken
import sicher_speichern
import vorgelesen
from pdf_handler import PDFHandler

# Wie KID am PC unter Windows sie schreibt - der Dienst gibt sie unverändert weiter, auch unter Linux
ORDNERLISTE = ["S - T", "S - T\\Stadtwerke Musterstadt", "F - G\\Finanzamt Musterstadt"]
ANTWORT = {"title": "Stromrechnung", "datum": "2026-11-02", "absender": "Stadtwerke Musterstadt",
           "ordnername": "Stadtwerke Musterstadt", "tags": ["Rechnung"], "empfaenger": "", "objekte": []}
RANG = [("S - T\\Stadtwerke Musterstadt", 0.93), ("F - G\\Finanzamt Musterstadt", 0.04)]


class _App:
    def __init__(self, austausch, config):
        self.austausch, self.config = austausch, config
        self.logger = MagicMock()
        self.root = MagicMock()
        self.root.after.side_effect = lambda ms, fn: fn()


class _Basis(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.austausch = os.path.join(self.tmp, "Austausch")
        self.eingang, self.ausgang = nas_austausch.eingang(self.austausch), nas_austausch.ausgang(self.austausch)
        os.makedirs(self.eingang)
        self.grundlage = {"version": nas_austausch.VERSION, "sammlung": "abc", "known_tags": ["Rechnung"],
                          "kategorien": None, "ordnerliste": ORDNERLISTE, "ki_modell": "lesemodell:9b",
                          "ki_entscheidungsmodell": "entscheider:9b"}
        sicher_speichern.schreibe_json(nas_austausch.grundlage_pfad(self.austausch), self.grundlage)
        self.app = _App(self.austausch, {"ollama_url": "http://muster:1"})
        self.dienst = nas_vorlesen.Vorlesedienst(self.app)
        for ziel, wert in (("auto_pilot_service.STABIL_MINDESTALTER", -1),
                           ("pdf_handler.PDFHandler.braucht_texterkennung", MagicMock(return_value=False)),
                           ("ollama_client.gpu_status", MagicMock(return_value=("gpu", "")))):
            p = patch(ziel, wert)
            p.start()
            self.addCleanup(p.stop)

    def _scan(self, name="Scan 001.pdf"):
        import fitz
        pfad = os.path.join(self.eingang, name)
        with fitz.open() as doc:
            doc.new_page().insert_text((72, 72), "Stadtwerke Musterstadt - Rechnung")
            doc.save(pfad)
        return pfad

    def _runde(self, erreichbar=True, antwort=ANTWORT, rang=RANG):
        with patch("ollama_client.is_reachable", return_value=erreichbar), \
                patch("ollama_client.suggest_filing", return_value=antwort) as lesen, \
                patch("ollama_client.waehle_ordner", return_value=rang) as waehlen:
            anzahl = self.dienst.eine_runde()
        return anzahl, lesen, waehlen

    def _lesung(self, name="Scan 001.pdf"):
        return vorgelesen.entpacke(PDFHandler.lies_gelesen(os.path.join(self.ausgang, name)))


class TestHelfer(unittest.TestCase):
    def test_pdfs_im_eingang_flach_ohne_versteckte(self):
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp, True)
        for name in ("b.pdf", "A.PDF", ".versteckt.pdf", "bild.jpg"):
            open(os.path.join(tmp, name), "wb").close()
        os.makedirs(os.path.join(tmp, "unter"))
        open(os.path.join(tmp, "unter", "c.pdf"), "wb").close()
        self.assertEqual([os.path.basename(p) for p in nas_vorlesen.pdfs_im_eingang(tmp)], ["A.PDF", "b.pdf"])
        self.assertEqual(nas_vorlesen.pdfs_im_eingang(os.path.join(tmp, "fehlt")), [])

    def test_freier_name_ueberschreibt_nie(self):
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp, True)
        self.assertEqual(nas_vorlesen.freier_name(tmp, "Scan.pdf"), os.path.join(tmp, "Scan.pdf"))
        for name in ("Scan.pdf", "Scan (2).pdf"):
            open(os.path.join(tmp, name), "wb").close()
        self.assertEqual(nas_vorlesen.freier_name(tmp, "Scan.pdf"), os.path.join(tmp, "Scan (3).pdf"))

    def test_modelle_aus_der_arbeitsgrundlage(self):
        config = {"ollama_url": "x", "ki_entscheidungsmodell": "alt"}
        werte = nas_vorlesen.runden_einstellungen(config, {"ki_modell": "lese:9b", "ki_entscheidungsmodell": ""})
        self.assertEqual((werte["ollama_model"], werte["ki_entscheidungsmodell"]), ("lese:9b", ""))   # leer = aus
        werte = nas_vorlesen.runden_einstellungen(config, {"ki_modell": "lese:9b", "ki_entscheidungsmodell": None})
        self.assertNotIn("ki_entscheidungsmodell", werte)       # nicht eingetragen = Standard wie am PC
        self.assertEqual(config["ki_entscheidungsmodell"], "alt")


class TestVorlesen(_Basis):
    def test_liest_vor_und_legt_in_den_ausgang(self):
        self._scan()
        anzahl, lesen, waehlen = self._runde()
        self.assertEqual(anzahl, 1)
        self.assertEqual(os.listdir(self.eingang), [])
        self.assertEqual(os.listdir(self.ausgang), ["Scan 001.pdf"])
        self.assertEqual(lesen.call_args.kwargs["model"], "lesemodell:9b")
        self.assertEqual(lesen.call_args.kwargs["known_tags"], ["Rechnung"])
        # Zweitmeinung immer, mit der Ordnerliste des PCs Zeichen für Zeichen (ohne die Buchstabengruppe)
        self.assertEqual(waehlen.call_args.args[1], ORDNERLISTE[1:])
        self.assertEqual(waehlen.call_args.kwargs["model"], "entscheider:9b")
        lesung = self._lesung()
        self.assertEqual(lesung["ki_antwort"], ANTWORT)
        self.assertEqual(lesung["rangliste"], RANG)
        self.assertEqual((lesung["lesemodell"], lesung["entscheidungsmodell"]), ("lesemodell:9b", "entscheider:9b"))
        # am PC mit derselben Ordnerliste und demselben Modell gilt die mitgebrachte Rangliste (Schritt 7b)
        self.assertEqual(auto_pilot.gespeicherte_rangliste({"vorgelesen": lesung}, ORDNERLISTE, "entscheider:9b"), RANG)

    def test_datum_von_seite_2_reist_in_der_lesung_mit(self):
        """Etappe 17 Schritt 1b: Der NAS sucht wie der PC auf Seite 2 weiter; der PC sucht danach nicht noch einmal."""
        import fitz
        with fitz.open() as doc:
            doc.new_page().insert_text((72, 72), "Stadtwerke Musterstadt - Rechnung")
            doc.new_page().insert_text((72, 72), "Musterstadt, den 12.03.2024")
            doc.save(os.path.join(self.eingang, "Scan 001.pdf"))
        with patch("ollama_client.lies_datum", return_value="2024-03-12") as datum:
            self._runde(antwort=dict(ANTWORT, datum=""))
        datum.assert_called_once()
        ki = self._lesung()["ki_antwort"]
        self.assertEqual((ki["datum"], ki["datum_seite"], ki["datum_seiten_gelesen"]), ("2024-03-12", 2, True))
        with patch("ollama_client.lies_datum") as nochmal:
            self.assertIs(auto_pilot.datum_von_weiteren_seiten("egal.pdf", ki, "http://x", "m"), ki)
        nochmal.assert_not_called()

    def test_art_reist_in_der_lesung_mit(self):
        """Etappe 17 Schritt 1b Punkt 3: ohne Datum fragt der NAS auch nach der Art; der PC fragt danach nicht noch einmal."""
        self._scan()
        with patch("ollama_client.lies_art", return_value=("Info", "2019-05")) as art:
            self._runde(antwort=dict(ANTWORT, datum=""))
        art.assert_called_once()
        ki = self._lesung()["ki_antwort"]
        self.assertEqual((ki["art"], ki["art_monat"]), ("Info", "2019-05"))
        with patch("ollama_client.lies_art") as nochmal:
            self.assertIs(auto_pilot.dokumentart_erfragen("egal.pdf", ki, b"png", "http://x", "m"), ki)
        nochmal.assert_not_called()

    def test_zweitmeinung_gescheitert_lesung_ohne_rangliste(self):
        self._scan()
        with patch("ollama_client.is_reachable", return_value=True), \
                patch("ollama_client.suggest_filing", return_value=ANTWORT), \
                patch("ollama_client.waehle_ordner", side_effect=urllib.error.HTTPError("u", 404, "x", {}, None)):
            self.assertEqual(self.dienst.eine_runde(), 1)
        lesung = self._lesung()
        self.assertEqual(lesung["ki_antwort"], ANTWORT)
        self.assertIsNone(lesung["rangliste"])

    def test_entscheidungsmodell_aus_keine_zweitmeinung(self):
        self.grundlage["ki_entscheidungsmodell"] = ""
        sicher_speichern.schreibe_json(nas_austausch.grundlage_pfad(self.austausch), self.grundlage)
        self._scan()
        _, _, waehlen = self._runde()
        waehlen.assert_not_called()
        self.assertEqual(self._lesung()["ki_antwort"], ANTWORT)

    def test_gleicher_name_im_ausgang(self):
        os.makedirs(self.ausgang)
        open(os.path.join(self.ausgang, "Scan 001.pdf"), "wb").close()      # noch nicht vom PC geholt
        self._scan()
        self._runde()
        self.assertEqual(sorted(os.listdir(self.ausgang)), ["Scan 001 (2).pdf", "Scan 001.pdf"])
        self.assertEqual(os.path.getsize(os.path.join(self.ausgang, "Scan 001.pdf")), 0)
        self.assertIsNotNone(self._lesung("Scan 001 (2).pdf"))


class TestUngelesenWeiter(_Basis):
    """Der Dienst hält nichts fest: was er nicht vorlesen kann, liest der PC selbst."""

    def _ungelesen(self):
        self.assertEqual(os.listdir(self.eingang), [])
        self.assertEqual(os.listdir(self.ausgang), ["Scan 001.pdf"])
        self.assertEqual(PDFHandler.lies_gelesen(os.path.join(self.ausgang, "Scan 001.pdf")), "")

    def test_server_nicht_erreichbar(self):
        self._scan()
        anzahl, lesen, _ = self._runde(erreichbar=False)
        self.assertEqual(anzahl, 1)
        lesen.assert_not_called()
        self._ungelesen()

    def test_ohne_arbeitsgrundlage(self):
        os.remove(nas_austausch.grundlage_pfad(self.austausch))
        self._scan()
        _, lesen, _ = self._runde()
        lesen.assert_not_called()
        self._ungelesen()

    def test_ohne_grafikkarte(self):
        self._scan()
        with patch("ollama_client.gpu_status", return_value=("cpu", "100% CPU")):
            _, lesen, _ = self._runde()
        lesen.assert_not_called()
        self._ungelesen()

    def test_unerwarteter_fehler_beim_lesen(self):
        self._scan()
        with patch("ollama_client.is_reachable", return_value=True), \
                patch("ollama_client.suggest_filing", side_effect=ValueError("kaputte Antwort")), \
                patch("ollama_client.waehle_ordner") as waehlen:
            self.assertEqual(self.dienst.eine_runde(), 1)
        waehlen.assert_not_called()
        self._ungelesen()


class TestBleibtImEingang(_Basis):
    def test_waehrend_des_weckens(self):
        self.app.config[server_wecken.EINSTELLUNG_MAC] = "02:00:00:00:00:01"
        self._scan()
        with patch("server_wecken.sende") as sende:
            anzahl, lesen, _ = self._runde(erreichbar=False)
        sende.assert_called_once()
        self.assertEqual(anzahl, 0)
        self.assertEqual(os.listdir(self.eingang), ["Scan 001.pdf"])
        self.assertFalse(os.path.exists(self.ausgang))

    def test_verbindung_mitten_in_der_runde_weg(self):
        self._scan("Scan 001.pdf")
        self._scan("Scan 002.pdf")
        erreichbar = iter([True, False])
        with patch("ollama_client.is_reachable", side_effect=lambda *_: next(erreichbar)), \
                patch("ollama_client.suggest_filing", side_effect=urllib.error.URLError("weg")):
            self.assertEqual(self.dienst.eine_runde(), 0)
        self.assertEqual(sorted(os.listdir(self.eingang)), ["Scan 001.pdf", "Scan 002.pdf"])

    def test_noch_nicht_fertig_geschrieben(self):
        self._scan()
        with patch("auto_pilot_service.STABIL_MINDESTALTER", 3600):
            anzahl, lesen, _ = self._runde()
        self.assertEqual(anzahl, 0)
        lesen.assert_not_called()
        self.assertEqual(self.dienst._unfertige, 1)


class TestOhneSammlung(_Basis):
    def test_kein_protokoll_ohne_sammlung(self):
        with patch("auto_pilot.protokolliere") as protokoll:
            self.dienst._protokolliere(None, "WARNUNG   etwas")
        protokoll.assert_not_called()
        self.app.logger.info.assert_called()

    def test_erbt_die_schleife_des_ablagedienstes(self):
        self.assertTrue(issubclass(nas_vorlesen.Vorlesedienst, auto_pilot_service.AutoPilotService))
        self.assertTrue(self.dienst.ist_aktiv())


if __name__ == "__main__":
    unittest.main()
