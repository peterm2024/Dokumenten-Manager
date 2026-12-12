"""Zwei KID auf derselben Sammlung: zwei Vollautomatiken im selben Posteingang (ARCHITEKTUR_REVIEW.md, R3).

Die Sperre gilt zwischen Prozessen, darum prüfen echte Prozesse sie.
"""
import os
import subprocess
import sys
import tempfile
import threading
import tkinter as tk
import unittest
from unittest.mock import MagicMock, patch

import einzelstart
import main
from tests.plattform import nur_windows

SRC = os.path.dirname(os.path.abspath(einzelstart.__file__))
PROBE = "import sys; sys.path.insert(0, sys.argv[1]); import einzelstart; print(einzelstart.belege(sys.argv[2]), flush=True)"
HALTE = PROBE + "; sys.stdin.read()"
# Der python.exe der .venv ist nur ein Starter: Ihn zu beenden träfe nicht sofort den Prozess, der die Sperre hält
PYTHON = getattr(sys, "_base_executable", sys.executable)


def _frag_anderen_prozess(sammlung):
    return subprocess.run([PYTHON, "-c", PROBE, SRC, sammlung], capture_output=True, text=True, timeout=60).stdout.strip()


class _Halter:
    """Ein zweiter Prozess, der die Sperre hält, bis er endet."""

    def __init__(self, sammlung):
        self.p = subprocess.Popen([PYTHON, "-c", HALTE, SRC, sammlung], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
        self.antwort = self.p.stdout.readline().strip()

    def beende(self):
        self.p.stdin.close()
        self.p.stdout.close()
        self.p.wait(timeout=30)

    def toete(self):
        self.p.kill()
        self.p.stdin.close()
        self.p.stdout.close()
        self.p.wait(timeout=30)


@nur_windows("benannter Windows-Mutex (einzelstart)")
class TestSperre(unittest.TestCase):
    def setUp(self):
        self.sammlung = os.path.join(tempfile.gettempdir(), f"KID-Test-Sperre-{os.getpid()}-{self.id()}")
        self.addCleanup(einzelstart.freigeben)

    def test_zweiter_prozess_bekommt_die_sammlung_nicht(self):
        self.assertTrue(einzelstart.belege(self.sammlung))
        self.assertEqual(_frag_anderen_prozess(self.sammlung), "False")

    def test_andere_sammlung_bleibt_frei(self):
        self.assertTrue(einzelstart.belege(self.sammlung))
        self.assertEqual(_frag_anderen_prozess(self.sammlung + "-andere"), "True")

    def test_schreibweise_des_pfads_zaehlt_nicht(self):
        self.assertTrue(einzelstart.belege(self.sammlung))
        self.assertEqual(_frag_anderen_prozess(self.sammlung.upper() + os.sep), "False")

    def test_wird_frei_wenn_der_halter_abstuerzt(self):
        h = _Halter(self.sammlung)
        self.assertEqual(h.antwort, "True")
        self.assertFalse(einzelstart.belege(self.sammlung))
        h.toete()
        self.assertTrue(einzelstart.belege(self.sammlung))

    def test_wird_frei_wenn_der_halter_endet(self):
        h = _Halter(self.sammlung)
        h.beende()
        self.assertTrue(einzelstart.belege(self.sammlung))

    def test_wartet_bis_das_alte_kid_zu_ist(self):
        h = _Halter(self.sammlung)
        threading.Timer(0.8, h.beende).start()
        self.assertFalse(einzelstart.belege(self.sammlung))
        self.assertTrue(einzelstart.belege(self.sammlung, 20))

    def test_gibt_nach_der_wartezeit_auf(self):
        h = _Halter(self.sammlung)
        self.addCleanup(h.beende)
        self.assertFalse(einzelstart.belege(self.sammlung, 0.4))

    def test_eigene_sammlung_erneut_belegen_geht(self):
        self.assertTrue(einzelstart.belege(self.sammlung))
        self.assertTrue(einzelstart.belege(self.sammlung))

    def test_wechsel_gibt_die_alte_sammlung_frei(self):
        self.assertTrue(einzelstart.belege(self.sammlung))
        self.assertTrue(einzelstart.belege(self.sammlung + "-neu"))
        self.assertEqual(_frag_anderen_prozess(self.sammlung), "True")
        self.assertEqual(_frag_anderen_prozess(self.sammlung + "-neu"), "False")

    def test_gescheiterter_wechsel_behaelt_die_alte_sammlung(self):
        ziel = self.sammlung + "-belegt"
        h = _Halter(ziel)
        self.addCleanup(h.beende)
        self.assertTrue(einzelstart.belege(self.sammlung))
        self.assertFalse(einzelstart.belege(ziel))
        self.assertEqual(_frag_anderen_prozess(self.sammlung), "False")


@nur_windows("Fenstersuche über user32")
class TestFenster(unittest.TestCase):
    def test_findet_das_laufende_fenster_am_titelanfang(self):
        root = tk.Tk()
        self.addCleanup(root.destroy)
        root.title(f"KID-Fenstertest {os.getpid()} v1.2.3 - dokument.pdf")
        root.update()
        self.assertTrue(einzelstart._finde_fenster(f"KID-Fenstertest {os.getpid()}"))
        self.assertIsNone(einzelstart._finde_fenster("KID-Fenster, das es nicht gibt"))


class TestStart(unittest.TestCase):
    def test_zweiter_start_baut_kein_fenster_auf(self):
        alt = os.getcwd()
        self.addCleanup(os.chdir, alt)
        with tempfile.TemporaryDirectory() as ordner:
            with patch("main.tk.Tk") as tk_fenster, patch("main.DokumentenVerwaltung") as gui, \
                    patch("app_paths.app_dir", return_value=ordner), \
                    patch("einzelstart.belege", return_value=False), \
                    patch("einzelstart.bitte_dienst_aufhoeren", return_value=False), \
                    patch("einzelstart.hole_nach_vorn") as nach_vorn:
                main.main()
            os.chdir(alt)
        gui.assert_not_called()
        nach_vorn.assert_called_once()
        tk_fenster.return_value.mainloop.assert_not_called()

    def test_erster_start_laeuft_normal(self):
        alt = os.getcwd()
        self.addCleanup(os.chdir, alt)
        with tempfile.TemporaryDirectory() as ordner:
            with patch("main.tk.Tk") as tk_fenster, patch("main.DokumentenVerwaltung") as gui, \
                    patch("app_paths.app_dir", return_value=ordner), \
                    patch("einzelstart.belege", return_value=True), \
                    patch("fehlerfaenger.absturz_protokoll_starten"), patch("autostart.starte_dienst") as starte:
                main.main()
            os.chdir(alt)
        gui.assert_called_once()
        tk_fenster.return_value.mainloop.assert_called_once()
        starte.assert_not_called()

    def _main(self, argv, belegt, gui_wert=None, nach_vorn=()):
        """main.main() ohne echte Fenster und Prozesse. :return: (starte_dienst, Meldungen, belege)"""
        alt = os.getcwd()
        self.addCleanup(os.chdir, alt)
        with tempfile.TemporaryDirectory() as ordner:
            with patch("main.tk.Tk"), patch("main.DokumentenVerwaltung", return_value=gui_wert), \
                    patch("app_paths.app_dir", return_value=ordner), patch.object(sys, "argv", argv), \
                    patch("einzelstart.belege", return_value=not belegt) as belege, \
                    patch("einzelstart.bitte_dienst_aufhoeren", return_value=False), \
                    patch("einzelstart.hole_nach_vorn", side_effect=lambda titel: titel in nach_vorn), \
                    patch("main.messagebox.showinfo") as meldung, \
                    patch("fehlerfaenger.absturz_protokoll_starten"), patch("autostart.starte_dienst") as starte:
                main.main()
            os.chdir(alt)
        return starte, meldung, belege

    def test_nach_der_oberflaeche_startet_der_dienst_nur_auf_wunsch(self):
        for wunsch, anzahl in ((True, 1), (False, 0)):
            starte, _, belege = self._main(["KID.exe"], False, MagicMock(dienst_danach=wunsch))
            self.assertEqual(starte.call_count, anzahl)
            self.assertEqual(belege.call_args.args[1], 0)        # ein gewöhnlicher Start wartet nicht

    def test_doppelklick_bei_laufendem_dienst_sagt_was_zu_tun_ist(self):
        import dienstmodus
        _, meldung, _ = self._main(["KID.exe"], True, nach_vorn=(dienstmodus.TITEL,))
        self.assertIn("Dienst beenden", meldung.call_args.args[1])
        _, meldung, _ = self._main(["KID.exe"], True, nach_vorn=(main.APP_NAME,))
        meldung.assert_not_called()                              # Oberfläche offen: nur nach vorn holen, wie bisher

    def test_neustart_im_dienstmodus_wartet_auf_das_alte_kid(self):
        _, _, belege = self._main(["KID.exe", "--dienst", "--neustart"], True)
        self.assertGreater(belege.call_args.args[1], 0)


BITTE = ("import sys; sys.path.insert(0, sys.argv[1]); import einzelstart; "
         "print(einzelstart.bitte_dienst_aufhoeren(sys.argv[2]), flush=True)")


@nur_windows("benanntes Windows-Ereignis (einzelstart)")
class TestUebergabeSignal(unittest.TestCase):
    """Etappe 18: Ein über die Verknüpfung gestartetes KID bittet den Dienst derselben Sammlung aufzuhören."""

    def setUp(self):
        self.sammlung = os.path.join(tempfile.gettempdir(), f"KID-Test-Uebergabe-{os.getpid()}-{self.id()}")
        self.addCleanup(einzelstart.dienst_signal_freigeben)

    def _bitte_aus_anderem_prozess(self, sammlung):
        return subprocess.run([PYTHON, "-c", BITTE, SRC, sammlung], capture_output=True, text=True,
                              timeout=60).stdout.strip()

    def test_signal_kommt_aus_einem_anderen_prozess_an(self):
        self.assertTrue(einzelstart.dienst_signal_anlegen(self.sammlung))
        self.assertFalse(einzelstart.dienst_soll_aufhoeren())
        self.assertEqual(self._bitte_aus_anderem_prozess(self.sammlung.upper()), "True")   # Schreibweise egal
        self.assertTrue(einzelstart.dienst_soll_aufhoeren())

    def test_ohne_dienst_gibt_es_niemanden_zu_bitten(self):
        self.assertEqual(self._bitte_aus_anderem_prozess(self.sammlung), "False")
        self.assertFalse(einzelstart.dienst_soll_aufhoeren())

    def test_andere_sammlung_stoert_den_dienst_nicht(self):
        self.assertTrue(einzelstart.dienst_signal_anlegen(self.sammlung))
        self.assertEqual(self._bitte_aus_anderem_prozess(self.sammlung + "-andere"), "False")
        self.assertFalse(einzelstart.dienst_soll_aufhoeren())


class TestUebergabeBeimStart(unittest.TestCase):
    """main.main() bei laufendem Dienst (Etappe 18 Teil 1) - ohne echte Fenster und Prozesse."""

    def _main(self, argv, belegt, dienst_laeuft=False, uebergabe=True, app=None):
        alt = os.getcwd()
        self.addCleanup(os.chdir, alt)
        with tempfile.TemporaryDirectory() as ordner:
            with patch("main.tk.Tk"), patch("main.DokumentenVerwaltung", return_value=app or MagicMock(dienst_danach=False)) as gui, \
                    patch("main.dienstmodus.DienstApp", return_value=app) as dienst_app, \
                    patch("app_paths.app_dir", return_value=ordner), patch.object(sys, "argv", argv), \
                    patch("einzelstart.belege", return_value=not belegt) as belege, \
                    patch("einzelstart.bitte_dienst_aufhoeren", return_value=dienst_laeuft) as bitte, \
                    patch("main.dienstmodus.warte_auf_uebergabe", return_value=uebergabe) as warte, \
                    patch("einzelstart.hole_nach_vorn", return_value=False), \
                    patch("main.messagebox.showinfo") as meldung, patch("fehlerfaenger.absturz_protokoll_starten"), \
                    patch("autostart.starte_dienst") as starte_dienst, \
                    patch("autostart.starte_oberflaeche") as starte_oberflaeche:
                main.main()
            os.chdir(alt)
        return dict(gui=gui, dienst_app=dienst_app, belege=belege, bitte=bitte, warte=warte, meldung=meldung,
                    starte_dienst=starte_dienst, starte_oberflaeche=starte_oberflaeche)

    def test_verknuepfung_loest_den_dienst_ab_und_danach_laeuft_er_wieder(self):
        r = self._main(["KID.exe"], belegt=True, dienst_laeuft=True)
        r["warte"].assert_called_once()
        r["gui"].assert_called_once()
        r["meldung"].assert_not_called()
        r["starte_dienst"].assert_called_once()

    def test_antwortet_der_dienst_nicht_sagt_kid_was_zu_tun_ist(self):
        r = self._main(["KID.exe"], belegt=True, dienst_laeuft=True, uebergabe=False)
        r["gui"].assert_not_called()
        self.assertIn("Dienst beenden", r["meldung"].call_args.args[1])
        r["starte_dienst"].assert_not_called()

    def test_belegt_von_einer_oberflaeche_bittet_niemanden(self):
        r = self._main(["KID.exe"], belegt=True, dienst_laeuft=False)
        r["warte"].assert_not_called()
        r["gui"].assert_not_called()
        r["starte_dienst"].assert_not_called()

    def test_freie_sammlung_startet_ohne_uebergabe_und_ohne_dienst_danach(self):
        r = self._main(["KID.exe"], belegt=False)
        r["bitte"].assert_not_called()
        r["gui"].assert_called_once()
        r["starte_dienst"].assert_not_called()

    def test_ein_zweiter_dienst_loest_den_ersten_nicht_ab(self):
        r = self._main(["KID.exe", "--dienst"], belegt=True, dienst_laeuft=True)
        r["bitte"].assert_not_called()
        r["dienst_app"].assert_not_called()

    def test_vom_dienst_gestartet_wartet_und_kehrt_danach_zurueck(self):
        r = self._main(["KID.exe", "--vom-dienst"], belegt=False)
        self.assertGreater(r["belege"].call_args.args[1], 0)
        r["gui"].assert_called_once()
        r["starte_dienst"].assert_called_once()

    def test_knopf_im_dienst_startet_danach_die_oberflaeche(self):
        for wunsch, anzahl in ((True, 1), (False, 0)):
            r = self._main(["KID.exe", "--dienst"], belegt=False,
                           app=MagicMock(gestartet=True, oberflaeche_danach=wunsch))
            self.assertEqual(r["starte_oberflaeche"].call_count, anzahl)
            r["starte_dienst"].assert_not_called()


class TestSammlungWechseln(unittest.TestCase):
    def test_belegte_sammlung_wird_nicht_geoeffnet(self):
        from folder_manager import FolderManager
        app = MagicMock()
        app.master_folder = "D:/Alt"
        fm = FolderManager(app)
        with patch("einzelstart.belege", return_value=False), patch("folder_manager.messagebox") as mb, \
                tempfile.TemporaryDirectory() as ziel:
            self.assertFalse(fm._sammlung_belegen(ziel))
            mb.showwarning.assert_called_once()


if __name__ == "__main__":
    unittest.main()
