"""Autostart im Dienstmodus (autostart.py, Etappe 10 Schritt 9). Geprüft wird die echte Registry, aber in einem eigenen
Schlüssel - die Autostart-Liste des Rechners bleibt unberührt."""

import os
import subprocess
import sys
import unittest
from unittest.mock import patch

import autostart
from tests.plattform import nur_windows

try:
    import winreg
except ImportError:
    winreg = None

WURZEL = rf"Software\KID-Unittest-{os.getpid()}"


@unittest.skipUnless(winreg, "nur unter Windows")
class TestEintrag(unittest.TestCase):
    def setUp(self):
        self.addCleanup(self._weg, WURZEL)           # Aufräumen läuft rückwärts: die Wurzel zuletzt
        for name in ("RUN", "FREIGABE"):
            p = patch.object(autostart, name, rf"{WURZEL}\{name}")
            p.start()
            self.addCleanup(p.stop)
            self.addCleanup(self._weg, rf"{WURZEL}\{name}")

    @staticmethod
    def _weg(schluessel):
        try:
            winreg.DeleteKey(winreg.HKEY_CURRENT_USER, schluessel)
        except OSError:
            pass

    def _schreibe(self, schluessel, art, wert):
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, schluessel) as k:
            winreg.SetValueEx(k, autostart.NAME, 0, art, wert)

    def test_ein_und_aus(self):
        self.assertEqual(autostart.zustand(), autostart.AUS)
        autostart.setze(True)
        self.assertEqual(autostart.eingetragen(), autostart.befehl())
        self.assertEqual(autostart.zustand(), autostart.AN)
        autostart.setze(False)
        self.assertEqual((autostart.zustand(), autostart.eingetragen()), (autostart.AUS, ""))
        autostart.setze(False)                       # nichts eingetragen: kein Fehler

    def test_im_task_manager_abgeschaltet_und_wieder_ein(self):
        autostart.setze(True)
        self._schreibe(autostart.FREIGABE, winreg.REG_BINARY, b"\x03" + bytes(11))
        self.assertEqual(autostart.zustand(), autostart.ABGESCHALTET)
        self._schreibe(autostart.FREIGABE, winreg.REG_BINARY, b"\x02" + bytes(11))
        self.assertEqual(autostart.zustand(), autostart.AN)
        self._schreibe(autostart.FREIGABE, winreg.REG_BINARY, b"\x03" + bytes(11))
        autostart.setze(True)
        self.assertEqual(autostart.zustand(), autostart.AN)

    def test_anderes_kid_wird_erkannt_und_ersetzt(self):
        self._schreibe(autostart.RUN, winreg.REG_SZ, r"C:\Alt\DokumentenManager.exe --dienst")
        self.assertEqual(autostart.zustand(), autostart.ANDERES)
        autostart.setze(True)
        self.assertEqual(autostart.zustand(), autostart.AN)


class TestBefehl(unittest.TestCase):
    @nur_windows("Autostart startet die Windows-EXE")
    def test_exe_mit_leerzeichen_im_pfad(self):
        with patch.object(sys, "frozen", True, create=True), patch.object(sys, "executable", r"C:\Mein KID\KID.exe"):
            self.assertEqual(autostart.befehl(), r'"C:\Mein KID\KID.exe" --dienst')

    def test_quellcode_ohne_konsolenfenster(self):
        teile = autostart.programm()
        self.assertTrue(teile[1].endswith("main.py") and os.path.exists(teile[1]))
        if os.path.exists(os.path.join(os.path.dirname(sys.executable), "pythonw.exe")):
            self.assertTrue(teile[0].endswith("pythonw.exe"))

    @nur_windows("Autostart startet die Windows-EXE")
    def test_neustart_aus_der_exe_mit_eigenem_entpackordner(self):
        with patch.object(sys, "frozen", True, create=True), patch.object(sys, "executable", r"C:\KID\KID.exe"), \
                patch.object(subprocess, "Popen") as start:
            autostart.starte_dienst()
        self.assertEqual(start.call_args.args[0], [r"C:\KID\KID.exe", "--dienst", "--neustart"])
        self.assertEqual(start.call_args.kwargs["env"]["PYINSTALLER_RESET_ENVIRONMENT"], "1")
        self.assertEqual(start.call_args.kwargs["cwd"], r"C:\KID")


if __name__ == "__main__":
    unittest.main()
