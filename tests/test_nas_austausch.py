"""Tests für nas_austausch.py (Etappe 16 Schritt 7c): Einrichtung je Sammlung und Arbeitsgrundlage für den Dienst."""
import gc
import json
import os
import shutil
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

import app_paths
import nas_austausch
from tests import plattform


class _Basis(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.master = os.path.join(self.tmp, "Sammlung")
        for ordner in ("0_Posteingang", plattform.pfad("S - T\\Stadtwerke Musterstadt"), plattform.pfad("F - G\\Finanzamt")):
            os.makedirs(os.path.join(self.master, ordner))
        self.tags = app_paths.tags_path(self.master)
        os.makedirs(os.path.dirname(self.tags), exist_ok=True)
        self._tags([{"text": "Rechnung", "children": []}])
        self.austausch = os.path.join(self.tmp, "NAS", "Scan")
        os.makedirs(self.austausch)
        self.config = {"ollama_model": "qwen3.5:9b"}

    def _tags(self, knoten):
        with open(self.tags, "w", encoding="utf-8") as f:
            json.dump(knoten, f)


class TestEinrichtung(_Basis):
    def test_je_sammlung_mit_bleibender_kennung(self):
        self.assertIsNone(nas_austausch.lade_einrichtung(self.master))
        e = nas_austausch.richte_ein(self.master, " " + self.austausch + " ")
        self.assertEqual(e["ordner"], self.austausch)
        self.assertEqual(nas_austausch.lade_einrichtung(self.master), e)
        self.assertEqual(nas_austausch.richte_ein(self.master, self.austausch + "2")["kennung"], e["kennung"])
        self.assertIsNone(nas_austausch.richte_ein(self.master, ""))       # leer = aus
        self.assertIsNone(nas_austausch.lade_einrichtung(self.master))

    def test_andere_sammlung_ist_nicht_eingerichtet(self):
        nas_austausch.richte_ein(self.master, self.austausch)
        andere = os.path.join(self.tmp, "KID-Test")
        os.makedirs(andere)
        self.assertIsNone(nas_austausch.lade_einrichtung(andere))
        self.assertEqual(nas_austausch.Grundlagenpflege().aktualisiere(andere, self.config), "aus")


class TestGrundlage(_Basis):
    def setUp(self):
        super().setUp()
        self.einrichtung = nas_austausch.richte_ein(self.master, self.austausch)
        self.pflege = nas_austausch.Grundlagenpflege()

    def test_schreibt_katalog_ordnerliste_und_modelle(self):
        self.assertEqual(self.pflege.aktualisiere(self.master, self.config), "geschrieben")
        daten = nas_austausch.lies_grundlage(self.austausch)
        self.assertEqual(daten["sammlung"], self.einrichtung["kennung"])
        self.assertEqual(daten["known_tags"], ["Rechnung"])
        self.assertIn(plattform.pfad("S - T\\Stadtwerke Musterstadt"), daten["ordnerliste"])   # Schreibweise des PCs
        self.assertNotIn("0_Posteingang", daten["ordnerliste"])
        self.assertEqual(daten["ki_modell"], "qwen3.5:9b")
        self.assertIsNone(daten["ki_entscheidungsmodell"])          # nicht eingetragen = Standard des Dienstes

    def test_schreibt_nur_bei_aenderung(self):
        self.pflege.aktualisiere(self.master, self.config)
        with patch("sicher_speichern.schreibe_json") as schreibe, \
                patch("nas_austausch.lies_grundlage") as lies:      # nicht jede Minute übers Netz lesen
            self.assertEqual(self.pflege.aktualisiere(self.master, self.config), "gleich")
            schreibe.assert_not_called()
            lies.assert_not_called()
        self._tags([{"text": "Rechnung", "children": []}, {"text": "Strom", "children": []}])
        self.assertEqual(self.pflege.aktualisiere(self.master, self.config), "geschrieben")
        self.assertIn("Strom", nas_austausch.lies_grundlage(self.austausch)["known_tags"])
        # ein frisch gestartetes KID erkennt den gleichen Inhalt auf dem NAS
        with patch("sicher_speichern.schreibe_json") as schreibe:
            self.assertEqual(nas_austausch.Grundlagenpflege().aktualisiere(self.master, self.config), "gleich")
            schreibe.assert_not_called()

    def test_fehlender_ordner_wird_nicht_angelegt(self):
        shutil.rmtree(self.austausch)
        self.assertEqual(self.pflege.aktualisiere(self.master, self.config), "fehlt")
        self.assertFalse(os.path.exists(self.austausch))

    def test_grundlage_einer_anderen_sammlung_bleibt_unberuehrt(self):
        with open(nas_austausch.grundlage_pfad(self.austausch), "w", encoding="utf-8") as f:
            json.dump({"version": nas_austausch.VERSION, "sammlung": "andere", "ordnerliste": []}, f)
        self.assertEqual(self.pflege.aktualisiere(self.master, self.config), "fremd")
        self.assertEqual(nas_austausch.lies_grundlage(self.austausch)["sammlung"], "andere")

    def test_ohne_lesbaren_katalog_nichts(self):
        os.remove(self.tags)
        self.assertEqual(self.pflege.aktualisiere(self.master, self.config), "katalog")
        self.assertIsNone(nas_austausch.lies_grundlage(self.austausch))

    def test_lies_grundlage_kaputt_oder_fremde_version(self):
        pfad = nas_austausch.grundlage_pfad(self.austausch)
        for inhalt in ("kein json", json.dumps({"version": 99, "ordnerliste": []}), json.dumps([1, 2])):
            with open(pfad, "w", encoding="utf-8") as f:
                f.write(inhalt)
            self.assertIsNone(nas_austausch.lies_grundlage(self.austausch), inhalt)

    def test_stand_zaehlt_nicht_zum_fingerabdruck(self):
        a = {"version": 1, "known_tags": ["X"], "stand": "2026-11-29 10:00:00"}
        self.assertEqual(nas_austausch.fingerabdruck(a), nas_austausch.fingerabdruck(dict(a, stand="morgen")))
        self.assertNotEqual(nas_austausch.fingerabdruck(a), nas_austausch.fingerabdruck(dict(a, known_tags=["Y"])))


class _App:
    def __init__(self, master, config):
        self.master_folder, self.config = master, config


class TestThread(_Basis):
    def _thread(self):
        return [t for t in threading.enumerate() if t.name == "NAS-Austausch"]

    def test_schreibt_und_endet_mit_dem_fenster(self):
        nas_austausch.richte_ein(self.master, self.austausch)
        vorher = set(self._thread())
        app = _App(self.master, self.config)
        with patch.object(nas_austausch, "INTERVALL_S", 0.05):
            nas_austausch.starte(app)
            neu = [t for t in self._thread() if t not in vorher]
            self.assertEqual(len(neu), 1)
            ende = time.monotonic() + 3
            while nas_austausch.lies_grundlage(self.austausch) is None and time.monotonic() < ende:
                time.sleep(0.02)
            self.assertIsNotNone(nas_austausch.lies_grundlage(self.austausch))
            del app                                             # der Thread hält das Fenster nicht fest
            gc.collect()
            neu[0].join(3)
        self.assertFalse(neu[0].is_alive())

    def test_stopp_beendet_den_thread(self):
        vorher = set(self._thread())
        app = _App(self.master, self.config)        # Fenster bleibt da - nur der Stopp darf den Thread beenden
        with patch.object(nas_austausch, "INTERVALL_S", 0.05):
            stopp = nas_austausch.starte(app)
            neu = [t for t in self._thread() if t not in vorher]
            stopp.set()
            neu[0].join(3)
            self.assertFalse(neu[0].is_alive())
        self.assertIsNotNone(app)


if __name__ == "__main__":
    unittest.main()
