"""Tests für sicherung_pruefen.py (Etappe 17 Schritt 4, 05.12.2026): die Rückspielprobe muss jede kaputte oder
unvollständige Kopie melden, darf aber nicht Alarm schlagen, nur weil seit der Sicherung weitergearbeitet wurde -
und gibt keine Dokumentnamen aus."""
import contextlib
import io
import os
import shutil
import sqlite3
import tempfile
import time
import unittest

import sicherung_pruefen as s
from pdf_handler import PDFHandler

ALT, SICHERUNG, SPAETER = 1_000_000, 1_000_100, 1_000_500        # Änderungszeiten


class TestVergleiche(unittest.TestCase):
    def setUp(self):
        self.inhalt_gleich = {"a.pdf": True, "b.pdf": True, "c.pdf": False, "d.pdf": False, "x/index.sqlite": False}

    def vergleiche(self, original, kopie, egal=lambda rel: False):
        return s.vergleiche(original, kopie, lambda rel: self.inhalt_gleich.get(rel, True),
                            s.stand_der_sicherung(kopie), egal)

    def test_kategorien(self):
        original = {"a.pdf": (10, ALT), "b.pdf": (10, ALT),
                    "c.pdf": (10, SPAETER),          # nach der Sicherung geändert
                    "d.pdf": (10, ALT),              # alt, Inhalt aber anders
                    "e.pdf": (10, ALT),              # alt, fehlt in der Kopie
                    "f.pdf": (10, SPAETER)}          # nach der Sicherung dazugekommen
        kopie = {"a.pdf": (10, ALT), "b.pdf": (10, SICHERUNG), "c.pdf": (10, SICHERUNG), "d.pdf": (10, ALT),
                 "weg.pdf": (10, ALT)}
        erg = self.vergleiche(original, kopie)
        self.assertEqual(erg["gleich"], ["a.pdf", "b.pdf"])
        self.assertEqual(erg["neuer"], ["c.pdf"])
        self.assertEqual(erg["ABWEICHUNG"], ["d.pdf"])
        self.assertEqual(erg["FEHLT"], ["e.pdf"])
        self.assertEqual(erg["neu"], ["f.pdf"])
        self.assertEqual(erg["nur Kopie"], ["weg.pdf"])

    def test_andere_groesse_ist_nie_gleich(self):
        """Der Inhaltsvergleich wird bei anderer Größe gar nicht erst gefragt."""
        gefragt = []
        erg = s.vergleiche({"a.pdf": (10, ALT)}, {"a.pdf": (11, ALT)}, lambda rel: gefragt.append(rel) or True, ALT)
        self.assertEqual(erg["ABWEICHUNG"], ["a.pdf"])
        self.assertEqual(gefragt, [])

    def test_zwei_sekunden_ungenau_ist_nicht_neuer(self):
        """FAT/exFAT auf USB-Platten speichern Zeiten auf 2 s genau - das ist keine Änderung nach der Sicherung."""
        self.inhalt_gleich["d.pdf"] = False
        erg = self.vergleiche({"d.pdf": (10, SICHERUNG + 2)}, {"d.pdf": (10, SICHERUNG)})
        self.assertEqual(erg["ABWEICHUNG"], ["d.pdf"])
        erg = self.vergleiche({"e.pdf": (10, SICHERUNG + 2)}, {"d.pdf": (10, SICHERUNG)})
        self.assertEqual(erg["FEHLT"], ["e.pdf"])

    def test_neu_aufbaubare_dateien_sind_egal(self):
        erg = self.vergleiche({"x/index.sqlite": (10, ALT), "y/dokumenten_manager.log": (5, ALT)},
                              {"x/index.sqlite": (10, ALT), "z.json": (1, ALT)}, egal=s._ist_egal)
        self.assertEqual(sorted(erg["egal"]), ["x/index.sqlite", "y/dokumenten_manager.log"])
        self.assertEqual(erg["FEHLT"] + erg["ABWEICHUNG"], [])

    def test_leere_kopie_hat_keinen_stand(self):
        self.assertIsNone(s.stand_der_sicherung({}))
        erg = self.vergleiche({"a.pdf": (10, ALT)}, {})
        self.assertEqual(erg["neu"], ["a.pdf"])        # ohne Stand gilt alles als neu - main meldet die leere Kopie


def _pdf(pfad, text="Brief"):
    import fitz
    doc = fitz.open()
    doc.new_page().insert_text((72, 72), text)
    doc.save(pfad)
    doc.close()


class TestRueckspielprobe(unittest.TestCase):
    """Ende-zu-Ende mit echten Ordnern: Sammlung + Daten-Ordner, zurückgespielt als Kopie mit Änderungszeiten."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.sammlung = os.path.join(self.tmp, "Sammlung")
        self.daten = self.sammlung + "-Daten"
        os.makedirs(os.path.join(self.sammlung, "Versicherung"))
        os.makedirs(os.path.join(self.daten, "Papierkorb"))
        _pdf(os.path.join(self.sammlung, "Versicherung", "Geheimname Mustermann.pdf"))
        _pdf(os.path.join(self.sammlung, "Versicherung", "Zweiter Brief.pdf"), "Anderer Text")
        _pdf(os.path.join(self.daten, "Papierkorb", "geloescht.pdf"))
        with open(os.path.join(self.daten, "tags.json"), "w", encoding="utf-8") as f:
            f.write('{"Versicherung": {}}')
        with sqlite3.connect(os.path.join(self.daten, "wissen.sqlite")) as db:
            db.execute("CREATE TABLE eintrag (id INTEGER, name TEXT)")
            db.executemany("INSERT INTO eintrag VALUES (?, ?)", [(i, f"x{i}") for i in range(50)])
        with open(os.path.join(self.daten, "index.sqlite"), "wb") as f:
            f.write(b"egal")
        for wurzel in (self.sammlung, self.daten):
            for ordner, _, dateien in os.walk(wurzel):
                for d in dateien:
                    os.utime(os.path.join(ordner, d), (ALT, ALT))
        self.kopie = os.path.join(self.tmp, "Probe", "Sammlung")
        shutil.copytree(self.sammlung, self.kopie)                 # copy2: Änderungszeiten bleiben
        shutil.copytree(self.daten, self.kopie + "-Daten")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def lauf(self, *extra):
        aus = io.StringIO()
        with contextlib.redirect_stdout(aus):
            code = s.main([self.sammlung, self.kopie, *extra])
        return code, aus.getvalue()

    def k(self, *teile):
        return os.path.join(self.kopie, *teile)

    def test_heile_kopie_ist_brauchbar(self):
        code, aus = self.lauf()
        self.assertEqual(code, 0, aus)
        self.assertIn("Sammlung: gleich 2, FEHLT 0, ABWEICHUNG 0", aus)
        self.assertIn("wissen.sqlite: OK, Zeilen Kopie 50 / Original 50", aus)
        self.assertIn("Kopie brauchbar", aus)

    def test_keine_dokumentnamen_in_der_ausgabe(self):
        os.remove(self.k("Versicherung", "Geheimname Mustermann.pdf"))
        code, aus = self.lauf()
        self.assertEqual(code, 1)
        self.assertNotIn("Geheimname", aus)
        self.assertNotIn("Versicherung", aus)

    def test_fehlende_datei(self):
        os.remove(self.k("Versicherung", "Zweiter Brief.pdf"))
        code, aus = self.lauf()
        self.assertEqual(code, 1)
        self.assertIn("FEHLT 1", aus)
        self.assertIn("NICHT BRAUCHBAR", aus)

    def test_beschaedigte_pdf_gleicher_groesse(self):
        pfad = self.k("Versicherung", "Zweiter Brief.pdf")
        groesse = os.path.getsize(pfad)
        with open(pfad, "wb") as f:
            f.write(b"\0" * groesse)
        os.utime(pfad, (ALT, ALT))
        code, aus = self.lauf()
        self.assertEqual(code, 1)
        self.assertIn("ABWEICHUNG 1", aus)
        self.assertIn("defekt in der Kopie: 1", aus)

    def test_weitergearbeitet_ist_kein_mangel(self):
        """Nach der Sicherung geänderte und neue Dokumente sind erwartet - die Kopie bleibt brauchbar."""
        _pdf(os.path.join(self.sammlung, "Versicherung", "Zweiter Brief.pdf"), "Titel geändert")
        _pdf(os.path.join(self.sammlung, "Versicherung", "Neu.pdf"))
        jetzt = time.time()
        for name in ("Zweiter Brief.pdf", "Neu.pdf"):
            os.utime(os.path.join(self.sammlung, "Versicherung", name), (jetzt, jetzt))
        code, aus = self.lauf()
        self.assertEqual(code, 0, aus)
        self.assertIn("neuer 1, neu 1", aus)

    def test_kaputtes_wiki(self):
        pfad = self.k() + "-Daten"
        with open(os.path.join(pfad, "wissen.sqlite"), "r+b") as f:
            f.seek(0)
            f.write(b"kein SQLite mehr" * 4)
        os.utime(os.path.join(pfad, "wissen.sqlite"), (SPAETER, SPAETER))
        code, aus = self.lauf()
        self.assertEqual(code, 1)
        self.assertIn("wissen.sqlite: DatabaseError", aus)

    def test_wiki_mit_beschaedigtem_index(self):
        """Kopf heil, Inhalt kaputt: nur PRAGMA integrity_check merkt es (Index passt nicht mehr zur Tabelle)."""
        pfad = os.path.join(self.k() + "-Daten", "wissen.sqlite")
        with contextlib.closing(sqlite3.connect(pfad)) as db:
            db.execute("CREATE INDEX i ON eintrag(name)")
            db.commit()
            db.execute("PRAGMA writable_schema=ON")
            db.execute("UPDATE sqlite_master SET sql='CREATE INDEX i ON eintrag(id)' WHERE name='i'")
            db.commit()
        code, aus = self.lauf()
        self.assertEqual(code, 1)
        self.assertIn("wissen.sqlite: integrity_check: row", aus)

    def test_kopie_im_snapshot_ordner(self):
        """06.12.2026: direkt aus dem Snapshot-Ordner des NAS geprüft - „#“ im Pfad schnitt die file:-URI ab, jede
        heile Datenbank galt als OperationalError."""
        snapshot = os.path.join(self.tmp, "#snapshot", "GMT+01-2026.12.06-00.46.17")
        os.makedirs(snapshot)
        shutil.move(os.path.dirname(self.kopie), os.path.join(snapshot, "Probe"))
        self.kopie = os.path.join(snapshot, "Probe", "Sammlung")
        code, aus = self.lauf()
        self.assertEqual(code, 0, aus)
        self.assertIn("wissen.sqlite: OK, Zeilen Kopie 50 / Original 50", aus)

    def test_pruefung_gibt_die_datenbank_wieder_frei(self):
        pfad = os.path.join(self.k() + "-Daten", "wissen.sqlite")
        self.assertIsNone(s.pruefe_sqlite(pfad)[0])
        os.remove(pfad)                       # unter Windows nur möglich, wenn die Verbindung zu ist
        self.assertFalse(os.path.exists(pfad))

    def test_unlesbarer_tag_katalog(self):
        pfad = os.path.join(self.k() + "-Daten", "tags.json")
        with open(pfad, "w", encoding="utf-8") as f:
            f.write("{kaputt")
        code, aus = self.lauf()
        self.assertEqual(code, 1)
        self.assertIn("tags.json: unlesbar", aus)

    def test_suchindex_darf_fehlen(self):
        os.remove(os.path.join(self.k() + "-Daten", "index.sqlite"))
        code, aus = self.lauf()
        self.assertEqual(code, 0, aus)

    def test_leere_kopie(self):
        shutil.rmtree(self.kopie)
        os.makedirs(self.kopie)
        code, aus = self.lauf()
        self.assertEqual(code, 1)
        self.assertIn("Kopie leer", aus)

    def test_daten_kopie_woanders_und_bericht(self):
        woanders = os.path.join(self.tmp, "Daten-woanders")
        shutil.move(self.kopie + "-Daten", woanders)
        os.remove(self.k("Versicherung", "Zweiter Brief.pdf"))
        bericht = os.path.join(self.tmp, "bericht.txt")
        code, aus = self.lauf(f"--daten-kopie={woanders}", f"--bericht={bericht}")
        self.assertEqual(code, 1)
        self.assertIn("Daten-Ordner: gleich", aus)
        with open(bericht, encoding="utf-8") as f:
            self.assertIn("Sammlung\tFEHLT\tVersicherung/Zweiter Brief.pdf", f.read())

    def test_sammlung_gleich_kopie(self):
        aus = io.StringIO()
        with contextlib.redirect_stdout(aus):
            self.assertEqual(s.main([self.sammlung, self.sammlung]), 2)


class TestIstLesbar(unittest.TestCase):
    def test_pdf_und_muell(self):
        with tempfile.TemporaryDirectory() as tmp:
            gut, schlecht = os.path.join(tmp, "gut.pdf"), os.path.join(tmp, "schlecht.pdf")
            _pdf(gut)
            with open(schlecht, "wb") as f:
                f.write(b"%PDF-1.7 kaputt")
            self.assertTrue(PDFHandler.ist_lesbar(gut))
            self.assertFalse(PDFHandler.ist_lesbar(schlecht))
            self.assertFalse(PDFHandler.ist_lesbar(os.path.join(tmp, "fehlt.pdf")))


if __name__ == "__main__":
    unittest.main()
