"""Englische Version (KONZEPT_ENGLISCH, Schritt E1, Peter 10.12.2026: „Nur die Oberfläche englisch“)."""
import ast
import json
import os
import re
import shutil
import tempfile
import unittest
from unittest.mock import patch

import sprache
import sprache_sammeln

# Module, deren sichtbare Texte vollständig durch _() laufen - wächst mit jedem Schritt (E2-E5)
# E2 (10.12.2026): Hauptfenster - Menüs, Suchleiste, Liste, Eigenschaften, Kurzbefehle, Speichern, Vorschau
UMGESTELLT = ["vollautomatik_fenster.py", "layout_builder.py", "gui.py", "dokument_eigenschaften.py",
              "status_feld.py", "kurzbefehle.py", "ki_status.py", "ui_utils.py", "aktivitaet.py", "tool_manager.py",
              "search_manager.py", "save_manager.py", "preview_manager.py",
              # E3: Meldungen und Rückfragen im Kern
              "file_operations.py", "folder_manager.py", "ordner_tags_fenster.py", "tag_editor.py", "tag_manager.py",
              "versionspruefung.py", "dienstmodus.py", "fehlerfaenger.py", "index_manager.py", "ollama_client.py",
              "auto_pilot_service.py", "pdf_handler.py", "suchfeld.py",
              # E4a: Mails importieren (samt Texten aus mail_quellen/mail_import), Einstellungen
              os.path.join("tools", "mails_importieren.py"), "mail_quellen.py", "mail_import.py",
              os.path.join("tools", "settings_editor.py"),
              # E4b: das Wiki samt Unterfenstern, Eingabefehlern (wissen) und Gründen der Wiki-KI
              *[os.path.join("tools", f"wiki{teil}.py") for teil in ("", "_ablageordner", "_dinge", "_lesen",
                                                                     "_schubladen", "_suche", "_uebersicht")],
              "wissen.py", "wissen_ki.py", "posteingang_sperre.py"]
PLATZHALTER = re.compile(r"\{(\w*)[^{}]*\}")


class TestKatalog(unittest.TestCase):

    def setUp(self):
        self.texte = sprache_sammeln.alle_texte()
        self.katalog = sprache_sammeln.lade_katalog()

    def test_nur_feste_texte_in_der_uebersetzung(self):
        # _(f"…") oder _(variable) hätte keinen festen Schlüssel - Platzhalter und .format() verwenden
        self.assertEqual(self.texte.get(None, []), [])

    def test_jeder_text_ist_uebersetzt(self):
        fehlt = sorted(t for t in self.texte if t and not self.katalog.get(t))
        self.assertEqual(fehlt, [], "python sprache_sammeln.py, dann die Übersetzung in sprachen/en.json eintragen")

    def test_platzhalter_und_zeilen_stimmen_ueberein(self):
        for deutsch, englisch in self.katalog.items():
            if englisch:
                self.assertEqual(sorted(PLATZHALTER.findall(deutsch)), sorted(PLATZHALTER.findall(englisch)), deutsch)
                self.assertEqual(deutsch.count("\n"), englisch.count("\n"), deutsch)

    def test_katalog_ist_gueltiges_json_ohne_unbenutztes(self):
        with open(sprache_sammeln.KATALOG, encoding="utf-8") as f:
            json.load(f)
        self.assertEqual(sorted(t for t in self.katalog if t not in self.texte), [])


class TestUmgestellteModule(unittest.TestCase):

    def test_keine_unuebersetzten_texte(self):
        for name in UMGESTELLT:
            with self.subTest(name):
                self.assertEqual(sprache_sammeln.ohne_uebersetzung(os.path.join(sprache_sammeln.SRC, name)), [])

    def test_werkzeug_namen_uebersetzt(self):
        """E4a: Name und Menütext JEDES Werkzeugs stehen im Tools-Menü - auch bei Werkzeugen, deren Fenster noch
        deutsch sind. Ein neues Werkzeug ohne _() fiele sonst erst im englischen KID auf."""
        ordner = os.path.join(sprache_sammeln.SRC, "tools")
        for name in sorted(os.listdir(ordner)):
            if name.endswith(".py"):
                with self.subTest(name):
                    self.assertEqual(sprache_sammeln.rohe_werkzeug_namen(os.path.join(ordner, name)), [])

    def test_menue_suche_und_menue_beschriftung_gleich_uebersetzt(self):
        """entryconfig("Umbenennen (F2)") findet den Eintrag über seinen Text: Steht im Menü die Übersetzung, muss die
        Suche sie auch benutzen - und umgekehrt. Jede Suche über einen festen Text braucht darum _() und eine
        Beschriftung label=_() mit genau diesem Text (sonst TclError „bad menu entry index“, nur im englischen KID)."""
        beschriftet, gesucht, roh = set(), [], []
        for pfad in sprache_sammeln._quelldateien():
            with open(pfad, encoding="utf-8") as f:
                baum = ast.parse(f.read())
            name = os.path.basename(pfad)
            for k in ast.walk(baum):
                if not (isinstance(k, ast.Call) and isinstance(k.func, ast.Attribute)):
                    continue
                if k.func.attr.startswith("add_"):
                    for kw in k.keywords:
                        wert = kw.value
                        if (kw.arg == "label" and isinstance(wert, ast.Call) and getattr(wert.func, "id", "") == "_"
                                and wert.args and isinstance(wert.args[0], ast.Constant)):
                            beschriftet.add(wert.args[0].value)
                if k.func.attr in ("entryconfig", "entryconfigure", "entrycget", "index") and k.args:
                    erstes = k.args[0]
                    if isinstance(erstes, ast.Constant) and isinstance(erstes.value, str) and \
                            erstes.value not in ("end", "active", "last", "current"):
                        roh.append(f"{name}:{k.lineno} {erstes.value}")
                    elif isinstance(erstes, ast.Call) and getattr(erstes.func, "id", "") == "_":
                        gesucht.append((f"{name}:{k.lineno}", erstes.args[0].value))
        self.assertEqual(roh, [], "Menü-Suche über einen nicht übersetzten Text")
        self.assertEqual([stelle for stelle, text in gesucht if text not in beschriftet], [])

    def test_keine_wegwerf_variable_namens_unterstrich(self):
        """`for _ in …` oder `a, _ = …` überschriebe die Übersetzungsfunktion - in einer Funktion macht schon EINE
        solche Zuweisung `_` dort lokal, jedes `_("…")` davor stürzt mit UnboundLocalError ab. Gilt für jedes Modul,
        das `_` lädt, nicht nur für die fertig umgestellten."""
        for pfad in sprache_sammeln._quelldateien():
            with open(pfad, encoding="utf-8") as f:
                quelltext = f.read()
            if "from sprache import _" not in quelltext:
                continue
            baum = ast.parse(quelltext)
            belegt = [k.lineno for k in ast.walk(baum)
                      if isinstance(k, ast.Name) and k.id == "_" and isinstance(k.ctx, ast.Store)]
            belegt += [k.lineno for k in ast.walk(baum) if isinstance(k, ast.arg) and k.arg == "_"]
            self.assertEqual(belegt, [], os.path.relpath(pfad, sprache_sammeln.WURZEL))


class TestUmschalten(unittest.TestCase):

    def setUp(self):
        self.addCleanup(sprache.setze, "de")

    def test_englisch_und_rueckfall_auf_deutsch(self):
        sprache.setze("en")
        self.assertEqual(sprache._("Dienst beenden"), "Stop service")
        self.assertEqual(sprache._("Gibt es nicht im Katalog"), "Gibt es nicht im Katalog")
        self.assertEqual(sprache._("{n} Dokument(e) warten im Posteingang").format(n=3), "3 document(s) waiting in the inbox")
        sprache.setze("de")
        self.assertEqual(sprache._("Dienst beenden"), "Dienst beenden")
        sprache.setze("fr")                                     # unbekannt -> Deutsch
        self.assertEqual(sprache.aktive(), "de")

    def test_reihenfolge_umgebung_einstellung_windows(self):
        ordner = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, ordner, True)
        alt = os.getcwd()
        self.addCleanup(os.chdir, alt)
        os.chdir(ordner)
        with open("settings.json", "w", encoding="utf-8") as f:
            json.dump({sprache.EINSTELLUNG: "en"}, f)
        umgebung = os.environ.pop(sprache.UMGEBUNG, None)
        try:
            self.assertEqual(sprache.bestimme(), "en")               # Einstellung im Arbeitsordner
            os.environ[sprache.UMGEBUNG] = "de"
            self.assertEqual(sprache.bestimme(), "de")               # Umgebung geht vor
            os.environ.pop(sprache.UMGEBUNG)
            os.remove("settings.json")
            with patch("sprache.windows_sprache", return_value="en"), \
                    patch("sprache._aus_einstellungen", return_value=None):   # auch keine neben dem Programm
                with patch("sprache.NACH_WINDOWS", False):           # bis E6: ohne Einstellung Deutsch
                    self.assertEqual(sprache.bestimme(), "de")
                with patch("sprache.NACH_WINDOWS", True):
                    self.assertEqual(sprache.bestimme(), "en")
        finally:
            if umgebung is None:
                os.environ.pop(sprache.UMGEBUNG, None)
            else:
                os.environ[sprache.UMGEBUNG] = umgebung

    def test_einzahl_mehrzahl(self):
        self.assertEqual(sprache.n_("1 Dokument", "{n} Dokumente", 1), "1 Dokument")
        self.assertEqual(sprache.n_("1 Dokument", "{n} Dokumente", 4).format(n=4), "4 Dokumente")


if __name__ == "__main__":
    unittest.main()
