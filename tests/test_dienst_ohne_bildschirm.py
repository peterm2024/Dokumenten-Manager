"""Ablagedienst ohne Bildschirm (dienst_ohne_bildschirm.py, Etappe 16 Schritt 3). Nur Musterdaten, keine Fenster."""

import json
import logging
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from datetime import datetime
from unittest.mock import MagicMock, patch

import app_paths
import dienst_ohne_bildschirm as dienst_modul
import posteingang_sperre
import sicher_speichern
from dienst_ohne_bildschirm import Ablagedienst, Warteschlange
from index_manager import IndexManager

SRC = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src")


class MitSammlung(unittest.TestCase):
    def setUp(self):
        self.basis = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.basis, ignore_errors=True)
        self.master = os.path.join(self.basis, "Sammlung")
        self.posteingang = os.path.join(self.master, "0_Posteingang")
        os.makedirs(self.posteingang)
        sicher_speichern.schreibe_json(app_paths.tags_path(self.master), [{"text": "Rechnung", "children": []}])
        stufe = dienst_modul.konsole.level
        self.addCleanup(dienst_modul.konsole.setLevel, stufe)
        self.gesagt = []
        ohr = logging.Handler()
        ohr.emit = lambda r: self.gesagt.append(r.getMessage())
        dienst_modul.konsole.addHandler(ohr)
        dienst_modul.konsole.setLevel(logging.INFO)
        dienst_modul.konsole.propagate = False
        self.addCleanup(setattr, dienst_modul.konsole, "propagate", True)
        self.addCleanup(dienst_modul.konsole.removeHandler, ohr)

    def _sperre(self, rechner="PC-01", alter_s=0):
        zeit = datetime.fromtimestamp(time.time() - alter_s).strftime("%Y-%m-%d %H:%M:%S")
        sicher_speichern.schreibe_json(app_paths.posteingang_sperre_path(self.master),
                                       {"rechner": rechner, "pid": 1, "seit": zeit, "lebenszeichen": zeit})


class TestWarteschlange(unittest.TestCase):
    def test_der_reihe_nach_und_ein_fehler_haelt_sie_nicht_auf(self):
        stopp, gelaufen, logger = threading.Event(), [], MagicMock()
        schlange = Warteschlange()
        schlange.after(0, lambda: gelaufen.append(1))
        schlange.after(0, lambda: 1 / 0)
        schlange.after(0, lambda: gelaufen.append(threading.current_thread()))
        schlange.after(0, stopp.set)
        schlange.laufe(stopp, logger)
        self.assertEqual(gelaufen, [1, threading.current_thread()])
        logger.error.assert_called_once()

    def test_verzoegertes_gibt_es_nicht(self):
        with self.assertRaises(ValueError):
            Warteschlange().after(500, print)


class TestSammlungErkennen(MitSammlung):
    def test_alles_da(self):
        self.assertEqual(dienst_modul.was_fehlt(self.master), "")

    def test_sammlung_nicht_da(self):
        self.assertIn("nicht erreichbar", dienst_modul.was_fehlt(os.path.join(self.basis, "Andere")))

    def test_leerer_ordner_ist_keine_sammlung(self):
        # Ein geschlossener verschlüsselter Ordner sieht im Container wie ein leerer aus
        leer = os.path.join(self.basis, "Leer")
        os.makedirs(os.path.join(leer, "0_Posteingang"))
        self.assertIn("nicht eingerichtet", dienst_modul.was_fehlt(leer))
        self.assertEqual(sorted(os.listdir(self.basis)), ["Leer", "Sammlung", "Sammlung-Daten"])    # nichts angelegt

    def test_ohne_posteingang(self):
        os.rmdir(self.posteingang)
        self.assertIn("ohne Posteingang", dienst_modul.was_fehlt(self.master))

    def test_anderer_ueberwacht(self):
        self._sperre()
        self.assertIn("PC-01", Ablagedienst(self.master).hindernis())
        self._sperre(alter_s=posteingang_sperre.VERWAIST_NACH_S + 5)
        self.assertEqual(Ablagedienst(self.master).hindernis(), "")


class TestWarten(MitSammlung):
    def setUp(self):
        super().setUp()
        for name, wert in (("PRUEFEN_S", 0.01), ("NEUSTART_NACH_S", 0.05)):
            p = patch.object(dienst_modul, name, wert)
            p.start()
            self.addCleanup(p.stop)

    def test_sofort(self):
        self.assertTrue(Ablagedienst(self.master).warte())
        self.assertEqual(self.gesagt, [])

    def test_sammlung_kommt_spaeter(self):
        beiseite = self.master + "_zu"
        os.rename(self.master, beiseite)
        threading.Timer(0.02, os.rename, (beiseite, self.master)).start()
        with patch.object(dienst_modul, "NEUSTART_NACH_S", 10):
            self.assertTrue(Ablagedienst(self.master).warte())
        self.assertEqual(len(self.gesagt), 2, self.gesagt)         # eine Meldung, solange sie fehlt, nicht bei jedem Blick
        self.assertEqual(self.gesagt[1], "bereit")

    def test_zu_lange_weg_beendet_fuer_einen_neustart(self):
        d = Ablagedienst(os.path.join(self.basis, "Andere"))
        self.assertEqual(d.laufe(), dienst_modul.CODE_SAMMLUNG_FEHLT)
        self.assertFalse(os.path.exists(app_paths.data_dir(d.master_folder)))

    def test_auf_einen_anderen_dienst_wartet_er_ohne_ende(self):
        self._sperre()
        d = Ablagedienst(self.master)
        threading.Timer(0.3, d.stopp.set).start()
        anfang = time.monotonic()
        self.assertFalse(d.warte())
        self.assertGreater(time.monotonic() - anfang, 0.25)        # NEUSTART_NACH_S (0,05 s) zählt hier nicht
        self.assertEqual(d.code, dienst_modul.CODE_OK)


class TestKonsolenanzeige(unittest.TestCase):
    """Etappe 16 Schritt 4: Zustände wie „KI-Server wird geweckt“ erscheinen im Container-Protokoll - einmal je
    Wechsel und ohne Namen."""

    def test_eine_zeile_je_wechsel_ohne_namen(self):
        anzeige = dienst_modul.Konsolenanzeige()
        with self.assertLogs(dienst_modul.konsole, level="INFO") as ohr:
            anzeige.melde(None, "warten")
            anzeige.melde(None, "warten")
            anzeige.melde(None, "server_wecken")
            anzeige.melde(None, "server_wecken", pfad="/s/Geheim.pdf", gesamt=1)
            anzeige.melde(None, "texterkennung", pfad="/s/Geheim.pdf", nummer=1, gesamt=1)
            anzeige.melde(None, "analyse", pfad="/s/Geheim.pdf", nummer=1, gesamt=1)
            anzeige.melde(None, "fertig", pfad="/s/Geheim.pdf", ziel="Bank/Geheim.pdf", text="Abgelegt: Geheim.pdf")
            anzeige.melde(None, "warten")
        zeilen = [r.getMessage() for r in ohr.records]
        self.assertEqual(zeilen, ["wartet auf Post", "KI-Server schläft - Weck-Signal gesendet, warte bis 5 Minuten",
                                  "ergänzt die Texterkennung", "wartet auf Post"])
        anzeige.synchronisiere(None, True)                        # kein Fenster, nichts zu tun


class TestEinstellungen(MitSammlung):
    def test_mac_zum_wecken_aus_der_umgebung(self):
        c = dienst_modul.lies_einstellungen(self.master, {"KID_WECKEN": " aa-bb-cc-11-22-33 "})
        self.assertEqual(c.get("ki_wol_mac"), "aa-bb-cc-11-22-33")
        self.assertFalse(dienst_modul.lies_einstellungen(self.master, {}).get("ki_wol_mac"))

    def test_umgebung_geht_vor_und_wird_nicht_gespeichert(self):
        pfad = os.path.join(app_paths.dienst_dir(self.master), "settings.json")
        sicher_speichern.schreibe_json(pfad, {"ollama_url": "http://alt:1", "ollama_model": "muster:1b"})
        c = dienst_modul.lies_einstellungen(self.master, {"KID_KI": " http://neu:2 "})
        self.assertEqual((c.get("ollama_url"), c.get("ollama_model")), ("http://neu:2", "muster:1b"))
        with open(pfad, encoding="utf-8") as f:
            self.assertEqual(json.load(f)["ollama_url"], "http://alt:1")

    def test_ohne_umgebung_gilt_die_datei(self):
        pfad = os.path.join(app_paths.dienst_dir(self.master), "settings.json")
        sicher_speichern.schreibe_json(pfad, {"ollama_url": "http://alt:1"})
        self.assertEqual(dienst_modul.lies_einstellungen(self.master, {}).get("ollama_url"), "http://alt:1")


class TestEigenerIndex(MitSammlung):
    def test_nie_der_gemeinsame_und_nie_eine_kopie_davon(self):
        gemeinsam = IndexManager(MagicMock(master_folder=self.master))
        self.assertEqual(gemeinsam._index_pfad(self.master), app_paths.geteilter_index_path(self.master))
        eigener = os.path.join(app_paths.dienst_dir(self.master), "index.sqlite")
        index = IndexManager(MagicMock(master_folder=self.master), index_pfad=eigener)
        with patch("index_manager.uebernimm_geteilten_index") as uebernahme:
            self.assertEqual(index._index_pfad(self.master), eigener)
        uebernahme.assert_not_called()


class TestLauf(MitSammlung):
    def setUp(self):
        super().setUp()
        self.d = Ablagedienst(self.master, {})
        for p in (patch.object(dienst_modul, "AutoPilotService"), patch.object(dienst_modul, "FolderMonitor")):
            setattr(self, p.attribute, p.start())
            self.addCleanup(p.stop)

    def test_start_und_ende(self):
        self.d.starte()
        self.AutoPilotService.assert_called_once_with(self.d, immer_an=True, anzeige=unittest.mock.ANY)
        self.assertIsInstance(self.AutoPilotService.call_args.kwargs["anzeige"], dienst_modul.Konsolenanzeige)
        self.FolderMonitor.return_value.start_watching.assert_called_once_with(self.posteingang)
        self.assertIsNotNone(posteingang_sperre.lies(self.master))
        self.d.beende()
        self.assertIsNone(posteingang_sperre.lies(self.master))
        self.AutoPilotService.return_value.stop.assert_called_once()
        with open(app_paths.protokoll_path(self.master), encoding="utf-8") as f:
            zeilen = f.read()
        self.assertIn("DIENST    gestartet - Ablage ohne Bildschirm", zeilen)
        self.assertIn("DIENST    beendet", zeilen)
        self.assertEqual(os.listdir(self.posteingang), [])          # der Hinweis für Menschen ist wieder weg
        self.assertTrue(os.path.isfile(os.path.join(app_paths.dienst_dir(self.master), "dienst.log")))
        self.assertFalse(os.path.exists(app_paths.geteilter_index_path(self.master)))

    def test_ohne_waechter_laeuft_er_trotzdem(self):
        self.FolderMonitor.return_value.start_watching.side_effect = OSError("inotify watch limit reached")
        self.d.starte()
        self.AutoPilotService.return_value.start.assert_called_once()
        self.d.beende()

    def test_sammlung_verschwindet(self):
        """Der verschlüsselte Ordner wird geschlossen: nichts mehr schreiben, Ende für einen Neustart."""
        self.d.starte()
        os.rename(self.master, self.master + "_zu")
        daten = app_paths.data_dir(self.master)

        def stand():
            return {n: os.path.getmtime(os.path.join(daten, n)) for n in os.listdir(daten) if n != "Dienst"}
        for n in stand():
            os.utime(os.path.join(daten, n), (1000000000, 1000000000))
        vorher = stand()
        self.d.pruefe_sperre()
        self.assertTrue(self.d.stopp.is_set())
        self.assertEqual(self.d.code, dienst_modul.CODE_SAMMLUNG_FEHLT)
        self.d.beende()
        self.assertEqual(stand(), vorher)
        self.assertFalse(os.path.exists(self.master))

    def test_verlorene_sperre_pausiert_und_geht_weiter(self):
        self.d.starte()
        self._sperre()
        self.d.pruefe_sperre()
        self.d.pruefe_sperre()
        self.AutoPilotService.return_value.pausieren.assert_called_once()
        os.remove(app_paths.posteingang_sperre_path(self.master))
        self.d.pruefe_sperre()
        self.AutoPilotService.return_value.fortsetzen.assert_called_once()
        self.d.beende()


GANZER_LAUF = r"""
import sys, threading, time, os
sys.modules["tkinter"] = None                  # wie im Container: kein tkinter
sys.path.insert(0, sys.argv[1])
from unittest.mock import patch
import auto_pilot, auto_pilot_service, dienst_ohne_bildschirm as d
auto_pilot_service.STABIL_MINDESTALTER = auto_pilot_service.RUHEZEIT_NACH_EREIGNIS = 0.1
antwort = {"title": "Geheimer Kontoauszug", "date": "", "datum": "2026-01-02", "absender": "Musterbank", "ordnername": "Musterbank",
           "tags": [], "empfaenger": "", "objekte": []}
echt = d.Ablagedienst
def merken(*a):
    dienst = echt(*a)
    def ende():
        for _ in range(200):
            time.sleep(0.1)
            if os.path.isfile(os.path.join(sys.argv[2], "M - N", "musterbank", "20260102_Geheimer Kontoauszug.pdf")):
                break
        dienst.stopp.set()
    threading.Thread(target=ende, daemon=True).start()
    return dienst
with patch.object(d, "Ablagedienst", merken), patch("ollama_client.is_reachable", return_value=True), \
        patch("ollama_client.gpu_status", return_value=("gpu", "")), patch("ollama_client.suggest_filing", return_value=antwort), \
        patch("auto_pilot.wirksames_entscheidungsmodell", return_value=""):
    code = d.main({"KID_SAMMLUNG": sys.argv[2], "KID_KI": "http://muster:1"})
print("tkinter geladen:", [m for m in sys.modules if "tk" in m.lower() and sys.modules[m] is not None and "token" not in m.lower()])
sys.exit(code)
"""


class TestGanzerLauf(MitSammlung):
    def _start(self, *args, umgebung=None):
        flags = {"creationflags": subprocess.CREATE_NO_WINDOW} if sys.platform == "win32" else {}
        return subprocess.run([sys.executable, *args], capture_output=True, timeout=60,
                              env=dict(os.environ, PYTHONIOENCODING="utf-8", **(umgebung or {})), **flags)

    def test_legt_ab_ohne_tkinter_und_ohne_namen_auf_der_konsole(self):
        import fitz
        os.makedirs(os.path.join(self.master, "M - N", "musterbank"))
        pfad = os.path.join(self.posteingang, "Scan mit Namen.pdf")
        with fitz.open() as doc:
            doc.new_page().insert_text((72, 72), "Muster")
            doc.save(pfad)
        e = self._start("-c", GANZER_LAUF, SRC, self.master)
        aus = e.stdout.decode("utf-8", "replace") + e.stderr.decode("utf-8", "replace")
        self.assertEqual(e.returncode, dienst_modul.CODE_OK, aus)
        self.assertTrue(os.path.isfile(os.path.join(self.master, "M - N", "musterbank", "20260102_Geheimer Kontoauszug.pdf")), aus)
        self.assertEqual(os.listdir(self.posteingang), [])
        self.assertIn("tkinter geladen: []", aus)
        for erwartet in ("läuft", "beendet", "Ortszeit"):
            self.assertIn(erwartet, aus)
        for geheim in ("Scan mit Namen", "Kontoauszug", "musterbank", self.master):
            self.assertNotIn(geheim.lower(), aus.lower())
        self.assertTrue(os.path.isfile(os.path.join(app_paths.dienst_dir(self.master), "index.sqlite")))
        self.assertFalse(os.path.exists(app_paths.geteilter_index_path(self.master)))
        with open(os.path.join(app_paths.dienst_dir(self.master), "dienst.log"), encoding="utf-8") as f:
            self.assertIn("Scan mit Namen.pdf", f.read())
        with open(app_paths.protokoll_path(self.master), encoding="utf-8") as f:
            self.assertIn("abgelegt  Scan mit Namen.pdf", f.read())

    def test_ohne_sammlung_sagt_er_es(self):
        e = self._start(os.path.join(SRC, "dienst_ohne_bildschirm.py"), umgebung={"KID_SAMMLUNG": "", "KID_AUSTAUSCH": ""})
        self.assertEqual(e.returncode, dienst_modul.CODE_FALSCH_EINGERICHTET)
        aus = e.stdout.decode("utf-8", "replace")
        self.assertIn("KID_AUSTAUSCH", aus)
        self.assertIn("KID_SAMMLUNG", aus)


VORLESELAUF = r"""
import sys, threading, time, os
sys.modules["tkinter"] = None                  # wie im Container: kein tkinter
sys.path.insert(0, sys.argv[1])
from unittest.mock import patch
import auto_pilot_service, dienst_ohne_bildschirm as d, nas_austausch
auto_pilot_service.STABIL_MINDESTALTER = auto_pilot_service.RUHEZEIT_NACH_EREIGNIS = 0.1
antwort = {"title": "Geheimer Kontoauszug", "datum": "2026-01-02", "absender": "Musterbank", "ordnername": "Musterbank",
           "tags": [], "empfaenger": "", "objekte": []}
echt = d.Vorlesestelle
def merken(*a):
    dienst = echt(*a)
    def ende():
        for _ in range(200):
            time.sleep(0.1)
            if os.path.isfile(os.path.join(nas_austausch.ausgang(sys.argv[2]), "Scan mit Namen.pdf")):
                break
        dienst.stopp.set()
    threading.Thread(target=ende, daemon=True).start()
    return dienst
with patch.object(d, "Vorlesestelle", merken), patch("ollama_client.is_reachable", return_value=True), \
        patch("ollama_client.gpu_status", return_value=("gpu", "")), patch("ollama_client.suggest_filing", return_value=antwort), \
        patch("ollama_client.waehle_ordner", return_value=[("M - N\\Musterbank", 0.9)]):
    code = d.main({"KID_AUSTAUSCH": sys.argv[2], "KID_KI": "http://muster:1"})
print("tkinter geladen:", [m for m in sys.modules if "tk" in m.lower() and sys.modules[m] is not None and "token" not in m.lower()])
sys.exit(code)
"""


class TestVorlesen(MitSammlung):
    """Betriebsart vorlesen (Etappe 16 Schritt 7d): keine Sammlung, nur der Austausch-Ordner."""

    _start = TestGanzerLauf._start

    def test_liest_vor_ohne_tkinter_und_ohne_namen_auf_der_konsole(self):
        import fitz
        import nas_austausch
        import vorgelesen
        from pdf_handler import PDFHandler
        austausch = os.path.join(self.basis, "Austausch")
        os.makedirs(nas_austausch.eingang(austausch))
        sicher_speichern.schreibe_json(nas_austausch.grundlage_pfad(austausch), {
            "version": nas_austausch.VERSION, "sammlung": "x", "known_tags": [], "kategorien": None,
            "ordnerliste": ["M - N\\Musterbank"], "ki_modell": "lese:9b", "ki_entscheidungsmodell": "entscheide:9b"})
        with fitz.open() as doc:
            doc.new_page().insert_text((72, 72), "Muster")
            doc.save(os.path.join(nas_austausch.eingang(austausch), "Scan mit Namen.pdf"))
        e = self._start("-c", VORLESELAUF, SRC, austausch)
        aus = e.stdout.decode("utf-8", "replace") + e.stderr.decode("utf-8", "replace")
        self.assertEqual(e.returncode, dienst_modul.CODE_OK, aus)
        fertig = os.path.join(nas_austausch.ausgang(austausch), "Scan mit Namen.pdf")
        self.assertEqual(vorgelesen.entpacke(PDFHandler.lies_gelesen(fertig))["rangliste"], [("M - N\\Musterbank", 0.9)])
        self.assertEqual(os.listdir(nas_austausch.eingang(austausch)), [])
        self.assertIn("tkinter geladen: []", aus)
        self.assertIn("liest vor", aus)
        for geheim in ("Scan mit Namen", "Kontoauszug", "musterbank", austausch):
            self.assertNotIn(geheim.lower(), aus.lower())
        self.assertFalse(os.path.exists(app_paths.dienst_dir(self.master)))     # keine Sammlung angefasst
        with open(os.path.join(nas_austausch.dienst_ordner(austausch), "dienst.log"), encoding="utf-8") as f:
            self.assertIn("Scan mit Namen.pdf vorgelesen", f.read())

    def test_ohne_austausch_ordner_neustart(self):
        stelle = dienst_modul.Vorlesestelle(os.path.join(self.basis, "fehlt"), {})
        notbremse = threading.Timer(5, stelle.stopp.set)        # liefe er doch los, hinge sonst die Suite
        notbremse.start()
        self.addCleanup(notbremse.cancel)
        with patch.object(dienst_modul, "NEUSTART_NACH_S", 0):
            self.assertEqual(stelle.laufe(), dienst_modul.CODE_SAMMLUNG_FEHLT)
        self.assertFalse(os.path.exists(os.path.join(self.basis, "fehlt")))     # legt ihn nie selbst an
        self.assertIn("Austausch-Ordner nicht erreichbar", self.gesagt)

    def test_einstellungen_nur_adresse_und_wecken(self):
        config = dienst_modul.einstellungen_aus_umgebung({"KID_KI": " http://muster:1 ", "KID_WECKEN": "02:00:00:00:00:01"})
        self.assertEqual(config, {"ollama_url": "http://muster:1", "ki_wol_mac": "02:00:00:00:00:01"})
        self.assertEqual(dienst_modul.einstellungen_aus_umgebung({})["ollama_url"], dienst_modul.ollama_client.DEFAULT_URL)


class TestGemeinsamMitDemDienstmodus(unittest.TestCase):
    def test_dienstmodus_nutzt_dasselbe_lebenszeichen(self):
        import dienstmodus
        self.assertTrue(issubclass(dienstmodus.DienstApp, dienst_modul.Lebenszeichen))
        self.assertIs(dienstmodus.DienstApp.pruefe_sperre, dienst_modul.Lebenszeichen.pruefe_sperre)

    def test_mit_oberflaeche_bleibt_das_statusfenster(self):
        for datei in ("gui.py", "dienstmodus.py"):
            with open(os.path.join(SRC, datei), encoding="utf-8") as f:
                self.assertIn("anzeige=vollautomatik_fenster)", f.read(), datei)

    def test_mit_oberflaeche_bleiben_schreibfehler_ein_fenster(self):
        import gui  # noqa: F401 - setzt pdf_handler.melde_fehler
        import pdf_handler
        with patch("gui.messagebox.showerror") as fenster:
            pdf_handler._melde("Titel", "Text")
        fenster.assert_called_once_with("Titel", "Text")

    def test_auto_pilot_ohne_anzeige_meldet_nichts(self):
        from auto_pilot_service import AutoPilotService
        app = MagicMock()
        AutoPilotService(app)._status("warten")
        app.root.after.assert_not_called()


if __name__ == "__main__":
    unittest.main()
