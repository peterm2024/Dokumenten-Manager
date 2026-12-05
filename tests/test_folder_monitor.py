"""
Tests für folder_monitor.py: Welche Watchdog-Ereignisse lösen den GUI-Abgleich aus?
Ein bloßes „Ordner geändert" (DirModifiedEvent) darf es NICHT (FALLSTRICKE #68: doppeltes
Neulesen des Posteingangs nach jeder Vollautomatik-Ablage).
"""

import os
import shutil
import tempfile
import time
import unittest
from unittest.mock import MagicMock, patch

from watchdog.events import (DirCreatedEvent, DirDeletedEvent, DirModifiedEvent, FileClosedEvent,
                             FileClosedNoWriteEvent, FileCreatedEvent, FileOpenedEvent,
                             FileDeletedEvent, FileModifiedEvent, FileMovedEvent)

import folder_monitor


class TestSyncHandler(unittest.TestCase):
    def setUp(self):
        self.callback = MagicMock()
        self.handler = folder_monitor.SyncHandler(self.callback)

    def test_datei_ereignisse_loesen_abgleich_aus(self):
        for ereignis in (FileCreatedEvent("C:/x/a.pdf"), FileModifiedEvent("C:/x/a.pdf"),
                         FileDeletedEvent("C:/x/a.pdf"), FileMovedEvent("C:/x/a.pdf", "C:/y/a.pdf")):
            self.callback.reset_mock()
            self.handler.on_any_event(ereignis)
            self.assertEqual(self.callback.call_count, 1, ereignis)

    def test_ordner_anlegen_und_loeschen_loesen_abgleich_aus(self):
        for ereignis in (DirCreatedEvent("C:/x/neu"), DirDeletedEvent("C:/x/alt")):
            self.callback.reset_mock()
            self.handler.on_any_event(ereignis)
            self.assertEqual(self.callback.call_count, 1, ereignis)

    def test_bloss_ordner_geaendert_wird_ignoriert(self):
        self.handler.on_any_event(DirModifiedEvent("C:/x/0_Posteingang"))
        self.callback.assert_not_called()

    def test_bloss_gelesene_datei_wird_ignoriert(self):
        # FALLSTRICKE #106: Windows meldet die neue Zugriffszeit als „geändert“, jeder erste Klick baute die Liste neu auf
        with tempfile.TemporaryDirectory() as ordner:
            pfad = os.path.join(ordner, "a.pdf")
            with open(pfad, "wb") as f:
                f.write(b"x")
            os.utime(pfad, (time.time(), time.time() - 3600))
            self.handler.on_any_event(FileModifiedEvent(pfad))
            self.callback.assert_not_called()
            # Eine echte Änderung setzt die Änderungszeit auf jetzt
            os.utime(pfad, None)
            self.handler.on_any_event(FileModifiedEvent(pfad))
            self.assertEqual(self.callback.call_count, 1)
            # Neu, verschoben und gelöscht zählen immer, auch mit alter Änderungszeit (etwa kopiert)
            os.utime(pfad, (time.time(), time.time() - 3600))
            for ereignis in (FileCreatedEvent(pfad), FileMovedEvent(pfad, pfad + "2"), FileDeletedEvent(pfad)):
                self.callback.reset_mock()
                self.handler.on_any_event(ereignis)
                self.assertEqual(self.callback.call_count, 1, ereignis)

    def test_bloss_geoeffnete_datei_wird_ignoriert(self):
        # Linux (inotify) meldet jedes Öffnen und Schließen - auch das Lesen durch KID selbst (Etappe 16, FALLSTRICKE #149)
        for ereignis in (FileOpenedEvent("/x/a.pdf"), FileClosedNoWriteEvent("/x/a.pdf"), FileClosedEvent("/x/a.pdf")):
            self.handler.on_any_event(ereignis)
        self.callback.assert_not_called()

    def test_ist_nur_zugriff_grenze(self):
        with tempfile.TemporaryDirectory() as ordner:
            pfad = os.path.join(ordner, "a.pdf")
            with open(pfad, "wb") as f:
                f.write(b"x")
            jetzt = os.path.getmtime(pfad)
            grenze = folder_monitor.MAX_ALTER_GEAENDERT
            self.assertFalse(folder_monitor.ist_nur_zugriff(FileModifiedEvent(pfad), jetzt=jetzt + grenze))
            self.assertTrue(folder_monitor.ist_nur_zugriff(FileModifiedEvent(pfad), jetzt=jetzt + grenze + 1))
        # Nicht prüfbar: Das Ereignis gilt, lieber einmal zu oft neu lesen als eine Änderung verpassen
        self.assertFalse(folder_monitor.ist_nur_zugriff(FileModifiedEvent(pfad)))
        self.assertFalse(folder_monitor.ist_nur_zugriff(DirModifiedEvent(ordner)))

    def test_ist_reines_ordner_ereignis(self):
        self.assertTrue(folder_monitor.ist_reines_ordner_ereignis(DirModifiedEvent("C:/x")))
        self.assertFalse(folder_monitor.ist_reines_ordner_ereignis(FileModifiedEvent("C:/x/a.pdf")))
        self.assertFalse(folder_monitor.ist_reines_ordner_ereignis(DirCreatedEvent("C:/x/neu")))


class TestOrdnerStempel(unittest.TestCase):
    """Etappe 16 Schritt 6d-0, FALLSTRICKE #154: Über SMB meldet der Wächter keine Änderungen auf dem NAS selbst."""

    def test_stempel_aendert_sich_mit_dateien_und_ohne_systemordner(self):
        with tempfile.TemporaryDirectory() as wurzel:
            for name in ("A", os.path.join("A", "B"), "@eaDir"):
                os.makedirs(os.path.join(wurzel, name))
            alt = folder_monitor.ordner_stempel(wurzel)
            self.assertEqual(set(alt), {wurzel, os.path.join(wurzel, "A"), os.path.join(wurzel, "A", "B")})
            pfad = os.path.join(wurzel, "A", "B", "brief.pdf")
            with open(pfad, "wb") as f:
                f.write(b"x")
            os.utime(os.path.join(wurzel, "A", "B"), ns=(0, alt[os.path.join(wurzel, "A", "B")] + 10**9))  # grobe Uhr
            neu = folder_monitor.ordner_stempel(wurzel)
            self.assertNotEqual(neu, alt)
            self.assertEqual(neu[wurzel], alt[wurzel])
            self.assertEqual(folder_monitor.ordner_stempel(os.path.join(wurzel, "fehlt")), {})


class TestNachschau(unittest.TestCase):
    """Nachschauen per Ordner-Stempel nur bei einer Sammlung auf dem Netzlaufwerk; der Wächter ist hier abgeschaltet,
    damit nur das Nachschauen melden kann (wie bei einer Ablage durch den Dienst auf dem NAS)."""

    def setUp(self):
        patcher = [patch.object(folder_monitor, "Observer"), patch.object(folder_monitor, "NACHSCHAU_S", 0.05)]
        for p in patcher:
            p.start()
            self.addCleanup(p.stop)
        self.callback = MagicMock()
        self.monitor = folder_monitor.FolderMonitor(self.callback)
        self.addCleanup(self.monitor.stop_watching)
        self.wurzel = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.wurzel, True)

    def _warte_auf_meldung(self, sekunden=3):
        ende = time.monotonic() + sekunden
        while time.monotonic() < ende and not self.callback.called:
            time.sleep(0.02)
        return self.callback.called

    def test_netzlaufwerk_meldet_neue_ablage(self):
        with patch.object(folder_monitor.app_paths, "ist_netzlaufwerk", return_value=True):
            self.monitor.start_watching(self.wurzel)
        time.sleep(0.2)                                  # erster Stempel steht, ohne Änderung keine Meldung
        self.callback.assert_not_called()
        os.makedirs(os.path.join(self.wurzel, "Stadtwerke"))
        self.assertTrue(self._warte_auf_meldung())
        thread = self.monitor._nachschau[0]
        self.monitor.stop_watching()
        self.assertFalse(thread.is_alive())

    def test_lokale_sammlung_ohne_nachschau(self):
        with patch.object(folder_monitor.app_paths, "ist_netzlaufwerk", return_value=False):
            self.monitor.start_watching(self.wurzel)
        self.assertIsNone(self.monitor._nachschau)
        os.makedirs(os.path.join(self.wurzel, "Stadtwerke"))
        self.assertFalse(self._warte_auf_meldung(0.3))


if __name__ == "__main__":
    unittest.main()
