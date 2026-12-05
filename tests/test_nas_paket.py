"""Paket für den Ablagedienst auf dem NAS (nas_paket.py, Etappe 16 Schritt 6). Nur Musterwerte."""
import os
import shutil
import subprocess
import tempfile
import unittest
from unittest.mock import patch
from datetime import datetime

import nas_paket as np

WURZEL = np.WURZEL


def _lies(*teile):
    with open(os.path.join(WURZEL, *teile), encoding="utf-8") as f:
        return f.read()


BEISPIEL = _lies("nas", "einstellungen.beispiel.env")


class TestEinstellungen(unittest.TestCase):
    def test_muster_ist_gueltig(self):
        werte = np.lies_einstellungen(BEISPIEL)
        self.assertEqual(werte["KID_ORDNER"], "/volume1/KID")
        self.assertEqual(werte["KID_WECKEN"], "")                      # das Muster weckt niemanden

    def test_fehler_werden_genannt(self):
        for text, erwartet in (
                (BEISPIEL.replace("KID_WECKEN=", "KID_WECKEN=00:11:22"), "KID_WECKEN"),
                (BEISPIEL.replace("KID_ORDNER=/volume1/KID", "KID_ORDNER=C:/KID"), "KID_ORDNER"),
                (BEISPIEL.replace("KID_UID=1030", "KID_UID=kid"), "KID_UID"),
                (BEISPIEL.replace("KID_AUSTAUSCH_NAME=Austausch", "KID_AUSTAUSCH_NAME=a/b"), "KID_AUSTAUSCH_NAME"),
                (BEISPIEL.replace("KID_KI=http://", 'KID_KI="http://'), "Anführungszeichen"),
                (BEISPIEL + "KID_MODELL=x\n", "unbekannte"),
                (BEISPIEL.replace("KID_GID=100\n", ""), "Es fehlen: KID_GID")):
            with self.subTest(erwartet=erwartet), self.assertRaises(np.Fehler) as f:
                np.lies_einstellungen(text)
            self.assertIn(erwartet, str(f.exception))


class TestCompose(unittest.TestCase):
    def setUp(self):
        self.compose = np.compose_aus_vorlage(_lies("nas", "compose.yaml"), np.lies_einstellungen(BEISPIEL))

    def test_werte_eingesetzt_und_vormerkungen_drin(self):
        """Die Vormerkungen aus Schritt 3 und 4 (KONZEPT_NAS_DIENST): Neustart, /tmp im Speicher, Netz des NAS für den
        Weck-Rundruf, Benutzer des NAS-Kontos - seit Schritt 7d nur der Austausch-Ordner, keine Sammlung."""
        self.assertNotIn("${", self.compose)
        for zeile in ('user: "1030:100"', "network_mode: host", '- "/volume1/KID/Austausch:/austausch"',
                      'KID_AUSTAUSCH: "/austausch"', 'KID_KI: "http://192.168.1.10:11434"',
                      "restart: unless-stopped", "- /tmp", "cap_drop: [ALL]", "pull_policy: build"):
            self.assertIn(zeile, self.compose)

    def test_umgebung_passt_zum_dienst(self):
        dienst = _lies("src", "dienst_ohne_bildschirm.py")
        for name in ("KID_AUSTAUSCH", "KID_KI", "KID_WECKEN"):
            self.assertIn(f'"{name}"', dienst)
            self.assertIn(f"{name}:", self.compose)
        dockerfile = _lies("nas", "Dockerfile")
        self.assertIn('"src/dienst_ohne_bildschirm.py"', dockerfile)
        self.assertIn("TZ=Europe/Berlin", dockerfile)

    def test_platzhalter_ohne_wert(self):
        with self.assertRaises(np.Fehler):
            np.compose_aus_vorlage("user: ${KID_NIRGENDS}", {})


class TestAnforderungen(unittest.TestCase):
    def test_nur_was_der_dienst_braucht_mit_denselben_versionen(self):
        alle = _lies("requirements.txt")
        dienst = np.dienst_anforderungen(alle).splitlines()
        self.assertEqual([z.split("==")[0].lower() for z in dienst], list(np.DIENST_PAKETE))
        self.assertTrue(all(z in alle.splitlines() for z in dienst))
        self.assertNotIn("libpff", "".join(dienst))

    def test_ohne_feste_version_oder_fehlend(self):
        with self.assertRaises(np.Fehler):
            np.dienst_anforderungen("PyMuPDF>=1.0\nPillow==1\nwatchdog==1\n")
        with self.assertRaises(np.Fehler):
            np.dienst_anforderungen("Pillow==1\nwatchdog==1\n")


@unittest.skipUnless(os.path.isfile(os.path.join(WURZEL, "tessdata", "deu.traineddata"))
                     and shutil.which("git") and os.path.isdir(os.path.join(WURZEL, ".git")),
                     "braucht git und tessdata/ (nur im Entwickler-Repo)")
class TestBauen(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.ziel = os.path.join(self.tmp, "paket")

    def test_paket(self):
        commit = np.baue(self.ziel, BEISPIEL, datetime(2026, 11, 28, 9, 0))
        kopf = subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=WURZEL, capture_output=True,
                              text=True).stdout.strip()
        self.assertEqual(commit, kopf)
        for teil in ("Dockerfile", "compose.yaml", "requirements-dienst.txt", "paket.txt",
                     "kid/src/dienst_ohne_bildschirm.py", "kid/tessdata/deu.traineddata", "kid/LICENSE",
                     "kid/tags_default.json", "kid/icon/app.ico"):
            self.assertTrue(os.path.isfile(os.path.join(self.ziel, teil)), teil)
        self.assertFalse(os.path.exists(os.path.join(self.ziel, "kid", "tests")))
        with open(os.path.join(self.ziel, "paket.txt"), encoding="utf-8") as f:
            self.assertEqual(f.read(), f"{np.KENNUNG}\nCommit {commit}\nGebaut 2026-11-28 09:00\n")
        for name in ("compose.yaml", "Dockerfile"):           # Linux liest sie; Git checkt nas/ mit CRLF aus
            with open(os.path.join(self.ziel, name), "rb") as f:
                self.assertNotIn(b"\r", f.read(), name)

    def test_testpaket_nur_oeffentlich(self):
        """Schritt 6c: die Suite im Container - mit dem öffentlichen Stand, ohne Arbeitsnotizen."""
        np.baue(self.ziel, BEISPIEL, tests=True)
        kid = os.path.join(self.ziel, "kid")
        for teil in ("tests/test_nas_paket.py", "src/dienst_ohne_bildschirm.py", "nas_paket.py", "tessdata/deu.traineddata",
                     "ENTWICKLER.md"):
            self.assertTrue(os.path.isfile(os.path.join(kid, teil)), teil)
        for privat in ("FAHRPLAN.md", "ToDo.txt", "CLAUDE.md", "konzepte", "MANUELLE_TESTS.md", "README.md"):
            self.assertFalse(os.path.exists(os.path.join(kid, privat)), privat)
        self.assertEqual(os.listdir(os.path.join(self.ziel, "ergebnis")), [])
        with open(os.path.join(self.ziel, "Dockerfile"), encoding="utf-8") as f:
            self.assertIn("xvfb-run -a python -m unittest discover", f.read())
        with open(os.path.join(self.ziel, "compose.yaml"), encoding="utf-8") as f:
            compose = f.read()
        self.assertIn("container_name: kid-tests", compose)
        self.assertIn('- "./ergebnis:/ergebnis"', compose)
        self.assertIn('restart: "no"', compose)
        self.assertIn("pull_policy: build", compose)          # sonst testet ein zweiter Lauf den alten Stand

    def test_testpaket_mit_arbeitsstand(self):
        """Korrekturen vor dem Commit unter Linux prüfen: der Stand geht an den Spiegel, paket.txt sagt es."""
        gesehen = []
        with patch("nas_paket._oeffentlicher_stand", lambda stand: gesehen.append(stand) or {"tests/a.py": b""}):
            np.baue(self.ziel, BEISPIEL, tests=True, stand="abc123")
        self.assertEqual(gesehen, ["abc123"])
        with open(os.path.join(self.ziel, "paket.txt"), encoding="utf-8") as f:
            self.assertIn("Arbeitsstand (nicht committet)", f.read())
        self.assertTrue(np.arbeitsstand())                     # ein Commit-Kennzeichen oder HEAD, schreibt nichts

    def test_ersetzt_nur_ein_frueheres_paket(self):
        np.baue(self.ziel, BEISPIEL)
        with open(os.path.join(self.ziel, "alt.txt"), "w") as f:
            f.write("weg")
        np.baue(self.ziel, BEISPIEL)
        self.assertFalse(os.path.exists(os.path.join(self.ziel, "alt.txt")))
        fremd = os.path.join(self.tmp, "fremd")
        os.makedirs(fremd)
        with open(os.path.join(fremd, "wichtig.txt"), "w") as f:
            f.write("bleibt")
        with self.assertRaises(np.Fehler):
            np.baue(fremd, BEISPIEL)
        self.assertEqual(os.listdir(fremd), ["wichtig.txt"])

    def test_falsche_einstellungen_aendern_nichts(self):
        np.baue(self.ziel, BEISPIEL)
        with self.assertRaises(np.Fehler):
            np.baue(self.ziel, BEISPIEL.replace("KID_UID=1030", "KID_UID=x"))
        self.assertTrue(os.path.isfile(os.path.join(self.ziel, "compose.yaml")))


if __name__ == "__main__":
    unittest.main()
