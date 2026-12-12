import os
import shutil
import tempfile
import time
import tkinter as tk
import types
import unittest
from unittest.mock import patch

from tools import begleitet_erfassen as be
from tests.plattform import WINDOWS
from tests import plattform


def threads_beenden():
    """Hintergrund-Threads der Fenster abwarten und alle Verweise aufs Test-Tk im HAUPT-Thread abräumen: stirbt ein
    Tk-Objekt später in einem fremden Thread (Thread-Ende oder Garbage Collector, z.B. im Fehlerfänger-Test), bricht
    „Tcl_AsyncDelete: async handler deleted by the wrong thread“ die ganze Suite ab."""
    import gc
    import threading
    from ui_utils import UIUtils
    for faden in threading.enumerate():
        if faden is not threading.main_thread() and faden.daemon:
            faden.join(5)
    UIUtils._einzelfenster.clear()
    gc.collect()


class Einstellungen(dict):
    def get(self, schluessel, vorgabe=None):
        return super().get(schluessel, vorgabe)

    def set(self, schluessel, wert):
        self[schluessel] = wert


def vorschlag(pfad, sicher=True, ziel=plattform.pfad("M - N - O - P - Q - R\\Musterversicherung")):
    return {"pdf_path": pfad, "titel": "Beitragsrechnung", "titel_korrekturen": [], "tags": ["Versicherung"],
            "neue_tags": [], "tag_ersetzungen": [], "datum": "2025-01-15" if sicher else "",
            "absender": "Musterversicherung AG",
            "ordnername": "Musterversicherung", "zielordner": ziel, "ordner_neu": False, "ordner_per_alias": False,
            "ordner_gedaechtnis": 0, "ordner_hinweis": "", "objekte": [], "sicher": sicher,
            "neuer_dateiname": "20250115_Beitragsrechnung.pdf" if sicher else "",
            "probleme": [] if sicher else ["kein plausibles Dokumentdatum erkannt"]}


class TestPruefplatz(unittest.TestCase):
    def setUp(self):
        self.root = tk.Tk()
        self.root.withdraw()
        self.addCleanup(threads_beenden)                 # nach root.destroy
        self.addCleanup(self.root.destroy)
        self.addCleanup(threads_beenden)   # vor root.destroy: kein Tk-Objekt stirbt in einem Thread
        self.sammlung = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.sammlung, True)
        for ordner in ("0_Posteingang", "0_Unsicher", plattform.pfad("M - N - O - P - Q - R\\Musterversicherung")):
            os.makedirs(os.path.join(self.sammlung, ordner))
        self.pfade = []
        for name in ("20250101_a.pdf", "20250102_b.pdf", "20250103_c.pdf"):
            pfad = os.path.join(self.sammlung, "0_Posteingang", name)
            open(pfad, "wb").close()
            self.pfade.append(pfad)
        self.ausgefuehrt = []
        self.vorschlaege = {}                        # Dateiname -> abweichender Vorschlag
        self.dienst = types.SimpleNamespace(pausen=0, angestossen=0)
        self.dienst.pausieren = lambda: setattr(self.dienst, "pausen", self.dienst.pausen + 1)
        self.dienst.fortsetzen = lambda: setattr(self.dienst, "pausen", self.dienst.pausen - 1)
        self.dienst.anstossen = lambda: setattr(self.dienst, "angestossen", self.dienst.angestossen + 1)
        self.gezeigt = []
        self.app = types.SimpleNamespace(
            root=self.root, master_folder=self.sammlung, config=Einstellungen(), auto_pilot_service=self.dienst,
            file_ops=types.SimpleNamespace(_verschiebe_ohne_duplikat=None), is_moving=False,
            folder_manager=types.SimpleNamespace(zeige_dokument=self._zeige, refresh_folder_tree=lambda: None,
                                                 sync_ui=lambda: self.neu_aufgebaut.append(
                                                     self.app.current_preview_path)),
            current_preview_path=None)
        self.neu_aufgebaut = []                      # je Neuaufbau von Baum + Liste: die dabei vorgemerkte Auswahl
        patcher = [
            patch("tools.begleitet_erfassen.auto_pilot.lies_dokument",
                  side_effect=lambda pfad, *a, **k: {"pdf_path": pfad, "png": b"x", "ki_antwort": {}, "schreibschutz": None}),
            patch("tools.begleitet_erfassen.auto_pilot.entscheide_gelesen",
                  side_effect=lambda gelesen, *a, **k: self.vorschlaege.get(
                      os.path.basename(gelesen["pdf_path"]),
                      vorschlag(gelesen["pdf_path"], sicher=not gelesen["pdf_path"].endswith("b.pdf")))),
            patch("tools.begleitet_erfassen.auto_pilot.fuehre_entscheidung_aus", side_effect=self._ausfuehren),
            patch("tools.begleitet_erfassen.auto_pilot.protokolliere_ergebnis"),
            patch("tools.begleitet_erfassen.mb.askyesno", return_value=True),
            patch("tools.begleitet_erfassen.mb.showinfo"),
            patch("tools.begleitet_erfassen.PDFHandler.scan_tag", return_value="2025-02-01"),
        ]
        # transient zu einem versteckten Hauptfenster = unsichtbar (nur im Test, in KID ist es sichtbar)
        aus = patch("ui_utils.UIUtils.werkzeugfenster")
        aus.start()
        self.addCleanup(aus.stop)
        for p in patcher:
            p.start()
            self.addCleanup(p.stop)

    def _zeige(self, pfad):
        """Wie das Hauptfenster: merkt sich das gezeigte Dokument (current_preview_path)."""
        self.gezeigt.append(pfad)
        self.app.current_preview_path = pfad

    def _ausfuehren(self, e, *args, **kwargs):
        self.ausgefuehrt.append((os.path.basename(e["pdf_path"]), e["sicher"], e["zielordner"], e["datum"]))
        return {"erfolg": True, "neuer_pfad": os.path.join(self.sammlung, e["zielordner"], "x.pdf"), "fehler": None}

    def warte(self, bedingung, sekunden=5):
        ende = time.time() + sekunden
        while time.time() < ende:
            self.root.update()
            if bedingung():
                return
            time.sleep(0.02)
        self.fail("Zeitüberschreitung")

    def test_ablauf_ablegen_korrigieren_zurueckstellen(self):
        f = be.BegleitetFenster(self.app, self.pfade)
        self.addCleanup(f._schliessen)
        self.assertEqual(self.dienst.pausen, 1)                               # Vollautomatik pausiert
        self.warte(lambda: f.entscheidung is not None)
        self.assertEqual(self.gezeigt[-1], self.pfade[0])                     # Hauptfenster zeigt das Dokument
        self.assertEqual(f.lbl_status.cget("bg"), be.GRUEN)
        f._ablegen()                                                          # 1: grün, so übernommen
        self.warte(lambda: f.entscheidung is not None and f.nr == 1)
        self.assertEqual(f.lbl_status.cget("bg"), be.GELB)                    # 2: gelb, Datum fehlt
        self.assertEqual(f.eingaben["datum"].get(), "2025-02-01")             # Scandatum vorgeschlagen
        self.assertIn("Scandatum", f.lbl_datum_hinweis.cget("text"))
        if WINDOWS:                                       # ohne Fenstermanager (Linux-Container) hat niemand den Fokus
            self.assertEqual(str(f.focus_get()), str(f.eingaben["datum"]))
        f.eingaben["datum"].delete(0, tk.END)
        f.eingaben["datum"].insert(0, "03.02.2025")
        f._ablegen()
        self.warte(lambda: f.entscheidung is not None and f.nr == 2)
        f._zurueckstellen()                                                   # 3: nach 0_Unsicher
        self.assertEqual(self.ausgefuehrt, [
            ("20250101_a.pdf", True, plattform.pfad("M - N - O - P - Q - R\\Musterversicherung"), "2025-01-15"),
            ("20250102_b.pdf", True, plattform.pfad("M - N - O - P - Q - R\\Musterversicherung"), "2025-02-03"),
            ("20250103_c.pdf", False, plattform.pfad("M - N - O - P - Q - R\\Musterversicherung"), "2025-01-15")])
        self.assertEqual((f.abgelegt, f.zurueckgestellt, f.nr), (2, 1, 3))
        self.assertEqual(f.gedaechtnis.frage("Musterversicherung AG")[0], plattform.pfad("M - N - O - P - Q - R\\Musterversicherung"))
        self.assertIn("Fertig: 2 abgelegt", f.lbl_status.cget("text"))
        f._schliessen()
        self.assertEqual(self.dienst.pausen, 0)                               # Vollautomatik läuft weiter

    def test_b4_rueckfrage_legt_alias_an(self):
        ziel = plattform.pfad("M - N - O - P - Q - R\\Musterversicherung")
        b = os.path.join(self.sammlung, "0_Posteingang", "20250102_b.pdf")
        self.vorschlaege["20250102_b.pdf"] = dict(vorschlag(b), absender="Landesbrand Musterland",
                                                   zielordner=plattform.pfad("K - L\\Landesbrand Musterland"), ordner_neu=True)
        f = be.BegleitetFenster(self.app, self.pfade)
        self.addCleanup(f._schliessen)
        self.warte(lambda: f.entscheidung is not None)
        f._ablegen()                                                          # a: Musterversicherung AG -> ziel
        self.warte(lambda: f.entscheidung is not None and f.nr == 1)
        f.eingaben["ziel"].delete(0, tk.END)
        f.eingaben["ziel"].insert(0, ziel)                                    # b: korrigiert in denselben Ordner
        f.eingaben["datum"].delete(0, tk.END)
        f.eingaben["datum"].insert(0, "02.01.2025")
        with patch("tools.begleitet_erfassen.mb.askyesno", return_value=True) as frage:
            f._ablegen()
        self.assertIn("derselbe Absender wie „Musterversicherung AG“", frage.call_args[0][1])
        self.assertEqual(f.aliase, {"Landesbrand Musterland": ziel})
        import ordner_aliase
        self.assertEqual(ordner_aliase.lade_aliase(self.sammlung), {"Landesbrand Musterland": ziel})

    def test_rest_der_vollautomatik_geben(self):
        f = be.BegleitetFenster(self.app, self.pfade)
        self.warte(lambda: f.entscheidung is not None)
        f._rest_abgeben()
        self.assertFalse(f.winfo_exists())
        self.assertEqual((self.app.config.get("auto_pilot_enabled"), self.dienst.angestossen, self.dienst.pausen),
                         (True, 1, 0))


    def test_anderes_dokument_im_hauptfenster_wird_nicht_abgelegt(self):
        """Peter 08.12.2026: Prüfplatz bei Dokument 5, Hauptfenster zeigte ein anderes - Ablegen hätte ungesehen
        abgelegt. Jetzt: erst wieder zeigen, nicht ablegen, Hinweis."""
        f = be.BegleitetFenster(self.app, self.pfade)
        self.addCleanup(f._schliessen)
        self.warte(lambda: f.entscheidung is not None)
        self.app.current_preview_path = self.pfade[2]          # z.B. in der Liste ein anderes angeklickt
        f._ablegen()
        self.assertEqual(self.ausgefuehrt, [])
        self.assertEqual(self.app.current_preview_path, self.pfade[0])   # wieder gezeigt
        self.assertEqual(f.abweichung.winfo_manager(), "pack")
        f._ablegen()                                              # zweiter Anlauf: jetzt stimmt es
        self.assertEqual(len(self.ausgefuehrt), 1)

    def test_warnung_erst_nach_einer_halben_sekunde(self):
        f = be.BegleitetFenster(self.app, self.pfade)
        self.addCleanup(f._schliessen)
        self.warte(lambda: f.entscheidung is not None)
        f._gezeigt_um -= be.SELBST_ZURUECK_S                  # später: ein Klick in die Liste, keine Nachwirkung
        self.app.current_preview_path = self.pfade[1]
        for _ in range(be.ABWEICHUNG_AB - 1):                 # kurzer Neuaufbau der Liste: still
            f._pruefe_anzeige()
        self.assertEqual(f.abweichung.winfo_manager(), "")
        f._pruefe_anzeige()
        self.assertEqual(f.abweichung.winfo_manager(), "pack")
        self.assertIn("anderes Dokument", f.lbl_abweichung.cget("text"))
        self.app.current_preview_path = self.pfade[0]
        f._pruefe_anzeige()
        self.assertEqual(f.abweichung.winfo_manager(), "")

    def test_kurz_nach_dem_weiterschalten_selbst_zurueckholen(self):
        """Peter 10.12.2026: nach dem Ablegen stand die erste Listenzeile im Hauptfenster - in den ersten Sekunden
        holt der Prüfplatz sein Dokument einmal still zurück."""
        f = be.BegleitetFenster(self.app, self.pfade)
        self.addCleanup(f._schliessen)
        self.warte(lambda: f.entscheidung is not None)
        self.app.current_preview_path = self.pfade[2]
        f._pruefe_anzeige()
        self.assertEqual(self.app.current_preview_path, self.pfade[0])
        self.assertEqual(f.abweichung.winfo_manager(), "")
        self.app.current_preview_path = self.pfade[2]          # ein zweites Mal: nicht mehr still
        for _ in range(be.ABWEICHUNG_AB):
            f._pruefe_anzeige()
        self.assertEqual(f.abweichung.winfo_manager(), "pack")

    def test_liste_nach_jedem_ablegen_neu_auch_nach_dem_letzten(self):
        """Peter 10.12.2026: nach dem letzten Dokument stand das abgelegte noch in der Liste - nur der Baum war neu
        (und dabei die Ordnerwahl weg), die Liste lud erst das nächste Dokument nach. Der Neuaufbau wählt gleich das
        nächste Dokument (FALLSTRICKE #172/#173)."""
        f = be.BegleitetFenster(self.app, self.pfade)
        self.addCleanup(f._schliessen)
        for nr in range(3):
            self.warte(lambda: f.entscheidung is not None and f.nr == nr)
            f._ablegen() if nr == 0 else f._zurueckstellen()      # b ist gelb (Datum fehlt); zurückstellen geht immer
        self.assertEqual(self.neu_aufgebaut, [self.pfade[1], self.pfade[2], self.pfade[2]])
        self.assertIn("Fertig", f.lbl_status.cget("text"))

    def test_waehrend_der_rueckfrage_bleibt_das_abgelegte_zu_sehen(self):
        """Peter 10.12.2026: Während „Gleicher Absender?“ zeigte das Hauptfenster schon das nächste Dokument und der
        Prüfplatz warnte rot „liegt nicht mehr an seinem Platz“ - Liste erst nach der Rückfrage neu, keine Warnung."""
        ziel = plattform.pfad("M - N - O - P - Q - R\\Musterversicherung")
        b = os.path.join(self.sammlung, "0_Posteingang", "20250102_b.pdf")
        self.vorschlaege["20250102_b.pdf"] = dict(vorschlag(b), absender="Landesbrand Musterland",
                                                   zielordner=plattform.pfad("K - L\\Landesbrand Musterland"), ordner_neu=True)
        f = be.BegleitetFenster(self.app, self.pfade)
        self.addCleanup(f._schliessen)
        self.warte(lambda: f.entscheidung is not None)
        f._ablegen()
        self.warte(lambda: f.entscheidung is not None and f.nr == 1)
        f.eingaben["ziel"].delete(0, tk.END)
        f.eingaben["ziel"].insert(0, ziel)                    # Korrektur -> Rückfrage „Gleicher Absender?“
        f.eingaben["datum"].delete(0, tk.END)
        f.eingaben["datum"].insert(0, "02.01.2025")
        waehrenddessen = []

        def frage(titel, *a, **k):
            if titel == "Gleicher Absender?":
                os.remove(b)                                     # wie in echt: schon verschoben
                angezeigt = self.app.current_preview_path
                self.app.current_preview_path = self.pfade[2]    # z.B. ein Neuaufbau durch den Watchdog
                for _ in range(be.ABWEICHUNG_AB + 1):
                    f._pruefe_anzeige()
                waehrenddessen.append((len(self.neu_aufgebaut), angezeigt, f.abweichung.winfo_manager()))
            return True
        with patch("tools.begleitet_erfassen.mb.askyesno", side_effect=frage):
            f._ablegen()
        self.assertEqual(waehrenddessen, [(1, b, "")])         # nur der Neuaufbau nach a; b noch zu sehen, still
        self.assertEqual(self.neu_aufgebaut[-1], self.pfade[2])   # danach Liste neu mit c
        self.assertEqual(f.nr, 2)

    def test_liste_nach_dateiname_wie_der_pruefplatz(self):
        sortiert = []
        self.app.folder_manager.sortiere_nach_wahl = lambda spalte=None, absteigend=None: sortiert.append(
            (spalte, absteigend))
        f = be.BegleitetFenster(self.app, self.pfade)
        self.addCleanup(f._schliessen)
        self.assertEqual(sortiert, [("name", False)])

    def test_ordner_aus_unsicher_ohne_rest_abgeben(self):
        ordner = os.path.join(self.sammlung, "0_Unsicher")
        f = be.BegleitetFenster(self.app, self.pfade, ordner)
        self.addCleanup(f._schliessen)
        self.assertEqual(f.btn_rest.winfo_manager(), "")       # die Vollautomatik liest nur den Posteingang
        self.assertIn("0_Unsicher", f.title())
        self.assertFalse(f.ist_verwerfbar())                   # mittendrin bleibt es stehen
        g = be.BegleitetFenster(self.app, self.pfade)
        self.addCleanup(g._schliessen)
        self.assertEqual(g.btn_rest.winfo_manager(), "pack")


class TestOrdnerImRechtsklick(unittest.TestCase):
    """Peter 08.12.2026: „Begleitet erfassen“ auch für jeden Ordner in 0_Unsicher, per Rechtsklick."""

    def setUp(self):
        self.sammlung = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.sammlung, True)
        self.unsicher = os.path.join(self.sammlung, "0_Unsicher")
        self.post = os.path.join(self.sammlung, "0_Posteingang")
        self.anderer = os.path.join(self.sammlung, "A - B - C", "Bank")
        for ordner in (os.path.join(self.unsicher, "Absender"), os.path.join(self.unsicher, "Ordner"),
                       os.path.join(self.unsicher, "Datum"), os.path.join(self.post, "Unterordner"), self.anderer):
            os.makedirs(ordner)
        for teile in (("0_Unsicher", "Ordner", "b.pdf"), ("0_Unsicher", "Absender", "z.pdf"),
                      ("0_Unsicher", "Absender", "a.pdf"), ("0_Posteingang", "scan.pdf"),
                      ("0_Posteingang", "Unterordner", "nicht.pdf"), ("A - B - C", "Bank", "brief.pdf")):
            open(os.path.join(self.sammlung, *teile), "wb").close()

    def test_erlaubt_nur_posteingang_und_unsicher(self):
        erlaubt = lambda p: be.begleitet.ordner_erlaubt(self.sammlung, p)       # noqa: E731
        self.assertTrue(erlaubt(self.post))
        self.assertTrue(erlaubt(self.unsicher))
        self.assertTrue(erlaubt(os.path.join(self.unsicher, "Datum")))
        self.assertFalse(erlaubt(self.anderer))
        self.assertFalse(erlaubt(self.sammlung))

    def test_dokumente_unsicher_samt_unterordnern_posteingang_flach(self):
        namen = lambda p: [os.path.relpath(d, self.sammlung) for d in be.begleitet.dokumente_im_ordner(  # noqa: E731
            self.sammlung, p)]
        self.assertEqual(namen(self.unsicher), [os.path.join("0_Unsicher", "Absender", "a.pdf"),
                                                os.path.join("0_Unsicher", "Absender", "z.pdf"),
                                                os.path.join("0_Unsicher", "Ordner", "b.pdf")])
        self.assertEqual(namen(self.post), [os.path.join("0_Posteingang", "scan.pdf")])

    def test_grau_ohne_dokumente(self):
        werkzeug = be.BegleitetErfassenTool()
        app = types.SimpleNamespace(master_folder=self.sammlung)
        self.assertIn("folder_menu", werkzeug.menu_hooks)
        self.assertTrue(werkzeug.ordner_moeglich(app, os.path.join(self.unsicher, "Ordner")))
        self.assertFalse(werkzeug.ordner_moeglich(app, os.path.join(self.unsicher, "Datum")))   # leer
        self.assertFalse(werkzeug.ordner_moeglich(app, self.anderer))


if __name__ == "__main__":
    unittest.main()
