"""Dienstmodus (dienstmodus.py, Etappe 10 Schritt 3): KID ohne Hauptfenster direkt in der Hintergrund-Automatik.
Schnelle Kern-Tests ohne echtes Tk-Fenster; Bedienung und Aussehen prüft Peter (T10g.67)."""

import os
import tempfile
import threading
import time
import unittest
from unittest.mock import MagicMock, patch

import dienstmodus
import vollautomatik_fenster
from auto_pilot_service import AutoPilotService


class TestStartschalter(unittest.TestCase):
    def test_nur_mit_schalter(self):
        self.assertTrue(dienstmodus.ist_dienststart(["KID.exe", "--dienst"]))
        self.assertFalse(dienstmodus.ist_dienststart(["KID.exe"]))
        self.assertFalse(dienstmodus.ist_dienststart(["--dienst"]))    # argv[0] ist das Programm selbst
        self.assertFalse(dienstmodus.ist_dienststart(None))


class TestImmerAn(unittest.TestCase):
    def test_dienstmodus_laeuft_auch_bei_ausgeschalteter_einstellung(self):
        app = MagicMock()
        app.config.get.side_effect = lambda k, d=None: False       # auto_pilot_enabled aus
        self.assertFalse(AutoPilotService(app).ist_aktiv())
        self.assertTrue(AutoPilotService(app, immer_an=True).ist_aktiv())


class TestStatusfenster(unittest.TestCase):
    def test_oeffnet_im_dienstmodus_ohne_einstellung_und_ohne_sichtbares_hauptfenster(self):
        app = MagicMock(dienstmodus=True, vollautomatik_fenster=None)
        app.config.get.side_effect = lambda k, d=None: False
        app.root.winfo_viewable.return_value = False                 # Wurzelfenster bleibt unsichtbar
        with patch.object(vollautomatik_fenster, "VollautomatikFenster") as fenster:
            vollautomatik_fenster.synchronisiere(app, beim_start=True)
        fenster.assert_called_once()
        app.root.after.assert_not_called()                           # wartet nicht auf ein Hauptfenster

    def test_ohne_dienstmodus_bleibt_es_bei_der_einstellung(self):
        app = MagicMock(spec=["config", "root", "vollautomatik_fenster"], vollautomatik_fenster=None)
        app.config.get.side_effect = lambda k, d=None: False
        with patch.object(vollautomatik_fenster, "VollautomatikFenster") as fenster:
            vollautomatik_fenster.synchronisiere(app)
        fenster.assert_not_called()


class TestStatusfensterNurImDienstUeberAllem(unittest.TestCase):
    """B1 (Peter 21.11.2026): „Vollautomatik läuft“ lag über ALLEN Programmen. Jetzt nur im Dienstmodus; mit
    Hauptfenster kommt es nach vorn, sobald KID den Fokus bekommt - nicht, solange das Mail-Fenster offen ist."""

    def _app(self):
        app = MagicMock(spec=["root", "vollautomatik_fenster"])
        app.vollautomatik_fenster.winfo_exists.return_value = True
        app.vollautomatik_fenster.winfo_viewable.return_value = True
        return app

    def test_topmost_nur_im_dienstmodus(self):
        import inspect
        quelle = inspect.getsource(vollautomatik_fenster.VollautomatikFenster.__init__)
        teile = [t.split("else:")[0] for t in quelle.split("if self._dienst:")[1:]]    # seit Etappe 18 mehrere Blöcke
        self.assertTrue(any('self.attributes("-topmost", True)' in t for t in teile))
        self.assertNotIn('-topmost', quelle.split("if self._dienst:")[0])
        self.assertIn("vorn_halten(app)", quelle)

    def test_kid_im_fokus_holt_es_ueber_das_hauptfenster(self):
        app = self._app()
        vollautomatik_fenster.vorn_halten(app)
        vollautomatik_fenster.vorn_halten(app)               # zweites Fenster: nicht doppelt binden
        self.assertEqual(app.root.bind.call_count, 1)
        ereignis, rueckruf = app.root.bind.call_args.args
        self.assertEqual((ereignis, app.root.bind.call_args.kwargs.get("add")), ("<FocusIn>", "+"))
        rueckruf(None)
        app.vollautomatik_fenster.lift.assert_called_once_with(app.root)

    def test_mail_fenster_offen_haelt_es_zurueck(self):
        app = self._app()
        app.vollautomatik_fenster._dienst = False
        vollautomatik_fenster.zuruecktreten(app, True)
        vollautomatik_fenster.nach_vorn(app)
        app.vollautomatik_fenster.lift.assert_not_called()
        app.vollautomatik_fenster.attributes.assert_not_called()   # mit Hauptfenster nie -topmost
        vollautomatik_fenster.zuruecktreten(app, False)
        vollautomatik_fenster.nach_vorn(app)
        app.vollautomatik_fenster.lift.assert_called_once_with(app.root)

    def test_im_dienstmodus_weiter_ueber_topmost(self):
        app = self._app()
        app.vollautomatik_fenster._dienst = True
        vollautomatik_fenster.zuruecktreten(app, True)
        app.vollautomatik_fenster.attributes.assert_called_with("-topmost", False)
        vollautomatik_fenster.zuruecktreten(app, False)
        app.vollautomatik_fenster.attributes.assert_called_with("-topmost", True)


class _Einstellungen(dict):
    def get(self, k, d=None):
        return super().get(k, d)


class TestNurKurzZeigen(unittest.TestCase):
    """Schritt 2: Dokumente im Statusfenster nur kurz zeigen (KONZEPT_DIENSTMODUS F1-F3)."""

    def test_standard_mit_oberflaeche_nie_ausblenden_im_dienst_30_s(self):
        leer = _Einstellungen()
        self.assertIsNone(vollautomatik_fenster.anzeigedauer(leer, dienst=False))
        self.assertEqual(vollautomatik_fenster.anzeigedauer(leer, dienst=True), 30)

    def test_eingestellte_werte_und_unbrauchbares(self):
        e = _Einstellungen(vollautomatik_anzeigedauer=60, dienst_anzeigedauer=0)
        self.assertEqual(vollautomatik_fenster.anzeigedauer(e, dienst=False), 60)
        self.assertEqual(vollautomatik_fenster.anzeigedauer(e, dienst=True), 0)       # 0 = gar nicht zeigen
        kaputt = _Einstellungen(vollautomatik_anzeigedauer="viel", dienst_anzeigedauer=-5)
        self.assertIsNone(vollautomatik_fenster.anzeigedauer(kaputt, dienst=False))
        self.assertEqual(vollautomatik_fenster.anzeigedauer(kaputt, dienst=True), 30)
        nie = _Einstellungen(dienst_anzeigedauer=None)
        self.assertIsNone(vollautomatik_fenster.anzeigedauer(nie, dienst=True))

    def test_restzeit_ab_dem_ersten_erscheinen(self):
        self.assertIsNone(vollautomatik_fenster.restzeit(None, 100.0, 500.0))
        self.assertEqual(vollautomatik_fenster.restzeit(30, 100.0, 110.0), 20.0)
        self.assertEqual(vollautomatik_fenster.restzeit(30, 100.0, 140.0), 0.0)
        self.assertEqual(vollautomatik_fenster.restzeit(0, 100.0, 100.0), 0.0)

    def test_fensterfaktor_begrenzt(self):
        self.assertEqual(vollautomatik_fenster.fenster_faktor(_Einstellungen()), 1.5)
        self.assertEqual(vollautomatik_fenster.fenster_faktor(_Einstellungen(dienst_fenster_faktor=9)), 3.0)
        self.assertEqual(vollautomatik_fenster.fenster_faktor(_Einstellungen(dienst_fenster_faktor="x")), 1.5)

    def test_auswahl_der_einstellungen_passt_zu_den_regeln(self):
        for _text, wert in vollautomatik_fenster.DAUER_WAHL:
            self.assertEqual(vollautomatik_fenster.anzeigedauer(_Einstellungen(dienst_anzeigedauer=wert), True), wert)


class TestVorschauWaechstMit(unittest.TestCase):
    """Peter 25.11.2026: Im maximierten Statusfenster blieben die Vorschaubilder klein. Ohne echtes Fenster geprüft."""

    def _fenster(self, breite=410, hoehe=441, text=215, zustand="normal"):
        """Stellvertreter mit Basisgröße 170 x 226; `text` ist die Höhe von allem außer der Vorschau."""
        f = MagicMock(_aufgebaut=True, _basis_thumb=(170, 226), _thumb_breite=170, _thumb_hoehe=226, _fest=0,
                      _letzte_groesse=None, _quelle=None, _quelle_links=None, _rahmen=[MagicMock(), MagicMock()],
                      _spalten_zeilen=[MagicMock()], _breite_zeilen=[MagicMock()], _breite=410, text=text)
        f._px.side_effect = lambda n: n
        f.state.return_value = zustand
        f._maximiert.side_effect = lambda: f.state() == "zoomed"
        f.winfo_width.return_value, f.winfo_height.return_value = breite, hoehe
        f.winfo_reqheight.side_effect = lambda: f._thumb_hoehe + f.text
        f._passe_vorschau_an.side_effect = lambda: self._passe_an(f)
        return f

    @staticmethod
    def _passe_an(f):
        vollautomatik_fenster.VollautomatikFenster._passe_vorschau_an(f)
        return f._thumb_breite, f._thumb_hoehe

    def test_masse_behalten_das_verhaeltnis_und_werden_nie_kleiner_als_die_basis(self):
        masse = vollautomatik_fenster.vorschau_masse
        self.assertEqual(masse(340, 1000, 170, 226), (340, 452))       # die Breite begrenzt
        self.assertEqual(masse(1000, 452, 170, 226), (340, 452))       # die Höhe begrenzt
        self.assertEqual(masse(50, 50, 170, 226), (170, 226))
        self.assertEqual(masse(-10, -10, 170, 226), (170, 226))

    def test_normale_fenstergroesse_bleibt_wie_bisher(self):
        self.assertEqual(self._passe_an(self._fenster()), (170, 226))

    def test_grosses_fenster_vergroessert_rahmen_bild_und_umbruch(self):
        f = self._fenster(2560, 1400, text=300)
        f._quelle, f._quelle_links = "bild", "bild links"
        breite, hoehe = self._passe_an(f)
        self.assertEqual((breite, hoehe), (827, 1100))                 # 1400 - 300 Text
        for rahmen in f._rahmen:
            rahmen.configure.assert_called_with(width=839, height=1108)
        f._spalten_zeilen[0].configure.assert_called_with(wraplength=839)
        f._breite_zeilen[0].configure.assert_called_with(wraplength=2530)
        self.assertEqual([a.args[0] for a in f._skaliert.call_args_list], ["bild", "bild links"])

    def test_beide_spalten_passen_in_die_fensterbreite(self):
        f = self._fenster(1440, 3000)
        self.assertLessEqual(2 * (self._passe_an(f)[0] + 12 + 8) + 24, 1440)

    def test_kurzer_text_laesst_die_vorschau_nicht_springen(self):
        f = self._fenster(2560, 1400, text=400)
        vorher = self._passe_an(f)
        f.text = 250
        self.assertEqual(self._passe_an(f), vorher)
        f.winfo_height.return_value = 1500                             # neue Fenstergröße: neu rechnen
        self.assertEqual(self._passe_an(f)[1], 1250)

    def test_schmalerer_umbruch_verlaengert_den_text_und_wird_nachgezogen(self):
        f = self._fenster(1100, 967)
        f._thumb_breite, f._thumb_hoehe = 501, 667                     # schon groß, dann kommt langer Text dazu
        f.winfo_reqheight.side_effect = lambda: f._thumb_hoehe + (310 if f._thumb_breite > 495 else 360)
        self._passe_an(f)
        self.assertLessEqual(f.winfo_reqheight(), 967)

    def test_minimiert_oder_vor_dem_platzieren_aendert_sich_nichts(self):
        self.assertEqual(self._passe_an(self._fenster(2560, 1400, zustand="iconic")), (170, 226))
        f = self._fenster(2560, 1400)
        f._aufgebaut = False
        self.assertEqual(self._passe_an(f), (170, 226))

    def test_ausgeblendetes_dokument_kommt_beim_vergroessern_nicht_zurueck(self):
        f = self._fenster(2560, 1400)
        f._quelle, f._quelle_links, f._bild, f._bild_links = "geheim", "geheim", "geheim", "geheim"
        vollautomatik_fenster.VollautomatikFenster._blende_rechts_aus(f)
        vollautomatik_fenster.VollautomatikFenster._blende_links_aus(f)
        self.assertEqual([f._quelle, f._quelle_links, f._bild, f._bild_links], [None] * 4)
        self._passe_an(f)
        f._skaliert.assert_not_called()

    def test_geleertes_feld_kommt_beim_vergroessern_nicht_zurueck(self):
        f = self._fenster(2560, 1400)
        f._quelle = f._bild = "geheim"
        vollautomatik_fenster.VollautomatikFenster._zeige_dokument(f, None)
        self.assertEqual((f._quelle, f._bild), (None, None))

    def test_fertiges_dokument_nimmt_seine_vorlage_mit_nach_links(self):
        f = self._fenster()
        f._quelle, f._bild = "vorlage", "bild"
        f._rest.return_value = None
        vollautomatik_fenster.VollautomatikFenster._uebernimm_links(f, "C:/x/a.pdf", "Ordner/a.pdf", None)
        self.assertEqual((f._bild_links, f._quelle_links), ("bild", "vorlage"))

    def test_langer_text_macht_die_vorschau_kleiner_statt_das_fenster_groesser(self):
        f = self._fenster(1100, 900, text=250)
        self._passe_an(f)
        f.text = 400
        vollautomatik_fenster.VollautomatikFenster._passe_groesse_an(f)
        self.assertEqual(f._thumb_hoehe, 500)
        f.geometry.assert_not_called()

    def test_von_hand_breiter_gezogen_bleibt_breiter_und_maximiert_bleibt_maximiert(self):
        f = self._fenster(900, 441, text=400)
        with patch.object(vollautomatik_fenster.UIUtils, "_begrenzt_auf_monitor", return_value=(5, 6)):
            vollautomatik_fenster.VollautomatikFenster._passe_groesse_an(f)
            f.geometry.assert_called_once_with("900x626+5+6")
            f.geometry.reset_mock()
            f.state.return_value = "zoomed"
            vollautomatik_fenster.VollautomatikFenster._passe_groesse_an(f)
            f.geometry.assert_not_called()

    def test_ziehen_am_rand_passt_nur_einmal_an(self):
        f = self._fenster()
        f._einpassen_id = None
        f.after.side_effect = ["a1", "a2"]
        for breite in (500, 501):
            ereignis = MagicMock(widget=f, width=breite, height=441)
            vollautomatik_fenster.VollautomatikFenster._groesse_geaendert(f, ereignis)
        f.after_cancel.assert_called_once_with("a1")
        f.after.reset_mock()
        vollautomatik_fenster.VollautomatikFenster._groesse_geaendert(f, MagicMock(width=1, height=1))   # anderes Element
        f.after.assert_not_called()

    def test_nach_dem_maximieren_bekommt_der_text_wieder_platz(self):
        f = self._fenster()
        f._war_maximiert = True
        vollautomatik_fenster.VollautomatikFenster._einpassen(f)
        f._passe_groesse_an.assert_called_once()
        vollautomatik_fenster.VollautomatikFenster._einpassen(f)       # von Hand kleiner gezogen: bleibt so
        f._passe_groesse_an.assert_called_once()


class TestWeckenImStatusfenster(unittest.TestCase):
    def test_sagt_dass_geweckt_wird(self):
        f = MagicMock()
        vollautomatik_fenster.VollautomatikFenster.melde(f, "server_wecken")
        self.assertIn("Weck-Signal", f.status_var.set.call_args.args[0])
        self.assertIsNone(f._countdown_ende)


class TestWartendePostImStatusfenster(unittest.TestCase):
    """Peter 26.11.2026: Das Dokument erscheint schon, wenn es erkannt ist - nicht erst, wenn der KI-Server da ist."""

    def test_server_weg_zeigt_das_wartende_dokument(self):
        for ereignis in ("server_weg", "server_wecken", "gpu_weg"):
            f = MagicMock()
            vollautomatik_fenster.VollautomatikFenster.melde(f, ereignis, pfad="/p/brief.pdf", gesamt=2)
            f._zeige_dokument.assert_called_once_with("/p/brief.pdf")
            self.assertIn("2 Dokument(e) warten", f.fortschritt_var.set.call_args.args[0])

    def test_texterkennung_zeigt_das_dokument(self):
        f = MagicMock()
        vollautomatik_fenster.VollautomatikFenster.melde(f, "texterkennung", pfad="/p/brief.pdf", nummer=1, gesamt=3)
        self.assertIn("Texterkennung", f.status_var.set.call_args.args[0])
        f.fortschritt_var.set.assert_called_with("Dokument 1 von 3")
        f._zeige_dokument.assert_called_once_with("/p/brief.pdf")

    def test_dasselbe_dokument_wird_nicht_neu_gerendert(self):
        f = MagicMock()
        f._rest.return_value = 30.0
        f._pfad_rechts, f._quelle = "/p/brief.pdf", object()
        with patch.object(vollautomatik_fenster, "HAS_PIL", True):
            vollautomatik_fenster.VollautomatikFenster._zeige_dokument(f, "/p/brief.pdf")
            f._render.assert_not_called()
            vollautomatik_fenster.VollautomatikFenster._zeige_dokument(f, "/p/anderer.pdf")
            f._render.assert_called_once_with("/p/anderer.pdf")


class TestTageszaehler(unittest.TestCase):
    def test_zaehlt_und_beginnt_um_mitternacht_neu(self):
        import datetime
        dienst = AutoPilotService(MagicMock())
        montag, dienstag = datetime.date(2026, 11, 16), datetime.date(2026, 11, 17)
        dienst.zaehle(True, montag)
        dienst.zaehle(False, montag)
        dienst.zaehle(True, montag)
        self.assertEqual(dienst.zaehler_heute(montag), (2, 1))
        self.assertEqual(dienst.zaehler_heute(dienstag), (0, 0))
        dienst.zaehle(False, dienstag)
        self.assertEqual(dienst.zaehler_heute(dienstag), (0, 1))

    def test_zeile_ohne_inhalte(self):
        import datetime
        self.assertEqual(vollautomatik_fenster.zaehler_text(3, 1, datetime.datetime(2026, 11, 17, 14, 32)),
                         "Heute: 3 abgelegt, 1 unsicher · zuletzt nachgesehen 14:32")


class TestOhneSammlung(unittest.TestCase):
    def test_meldet_und_startet_nicht(self):
        root = MagicMock()
        einstellungen = MagicMock()
        einstellungen.get.side_effect = lambda k, d=None: None
        with patch.object(dienstmodus, "Config", return_value=einstellungen), \
                patch.object(dienstmodus.messagebox, "showerror") as meldung, \
                patch.object(dienstmodus, "AutoPilotService") as dienst:
            app = dienstmodus.DienstApp(root)
        self.assertFalse(app.gestartet)
        meldung.assert_called_once()
        root.destroy.assert_called_once()
        dienst.assert_not_called()


class TestWartenAufDieSammlung(unittest.TestCase):
    """Die eingerichtete Sammlung ist nicht erreichbar (Netzlaufwerk nach der Anmeldung): warten statt aufgeben. Ohne echte
    Fenster; `root.after` läuft nicht von selbst, die Schritte ruft der Test."""

    def setUp(self):
        self.ordner = os.path.join(tempfile.gettempdir(), f"KID-Warten-{os.getpid()}-{self.id()}")
        einstellungen = MagicMock()
        einstellungen.get.side_effect = lambda k, d=None: self.ordner if k == "master_folder" else d
        self.root, self.patches = MagicMock(), {}
        for name, ersatz in (("Config", MagicMock(return_value=einstellungen)), ("WarteFenster", MagicMock()),
                             ("ui_theme", MagicMock()), ("UIUtils", MagicMock()), ("messagebox", MagicMock()),
                             ("PRUEFEN_S", 0.02)):
            p = patch.object(dienstmodus, name, ersatz)
            self.patches[name] = p.start()
            self.addCleanup(p.stop)
        p = patch.object(dienstmodus.einzelstart, "dienst_signal_anlegen", return_value=False)   # kein echtes Signal
        p.start()
        self.addCleanup(p.stop)
        p = patch.object(dienstmodus.DienstApp, "_starte", autospec=True)
        self.starte = p.start()
        self.addCleanup(p.stop)
        self.addCleanup(lambda: os.path.isdir(self.ordner) and os.rmdir(self.ordner))

    def _app(self):
        app = dienstmodus.DienstApp(self.root)
        self.addCleanup(lambda: getattr(app, "_warten_stopp", threading.Event()).set())
        return app

    def test_erreichbar_startet_sofort_ohne_wartefenster(self):
        os.mkdir(self.ordner)
        self._app()
        self.starte.assert_called_once()
        self.patches["WarteFenster"].assert_not_called()

    def test_wartet_ohne_fehlermeldung(self):
        app = self._app()
        self.assertTrue(app.gestartet)               # main.py muss die mainloop laufen lassen
        self.patches["WarteFenster"].assert_called_once()
        self.patches["messagebox"].showerror.assert_not_called()
        self.starte.assert_not_called()
        self.root.destroy.assert_not_called()

    def test_startet_sobald_die_sammlung_da_ist(self):
        app = self._app()
        os.mkdir(self.ordner)
        ende = time.monotonic() + 5
        while app._postfach.empty() and time.monotonic() < ende:
            time.sleep(0.01)
        app._warten_schritt()
        self.starte.assert_called_once()
        self.assertIsNone(app.warte_fenster)
        self.patches["WarteFenster"].return_value.destroy.assert_called_once()

    def test_gibt_nach_der_wartezeit_mit_meldung_auf(self):
        app = self._app()
        app._warten_ende = time.monotonic() - 1
        app._warten_schritt()
        self.patches["messagebox"].showerror.assert_called_once()
        self.assertFalse(app.gestartet)
        self.assertTrue(app._warten_stopp.is_set())
        self.root.destroy.assert_called_once()
        self.starte.assert_not_called()

    def test_abbrechen_beendet_ohne_start(self):
        app = self._app()
        app._warten_abbrechen()
        self.assertTrue(app._warten_stopp.is_set())
        self.root.after_cancel.assert_called_once()
        self.root.quit.assert_called_once()

    def test_fehler_beim_spaeten_start_wird_gemeldet(self):
        app = self._app()
        self.starte.side_effect = OSError("weg")
        app._postfach.put(True)
        with patch.object(dienstmodus.fehlerfaenger, "startfehler_sichern", return_value="x.txt") as sichern:
            app._warten_schritt()
        sichern.assert_called_once()
        self.assertIn("weg", self.patches["messagebox"].showerror.call_args.args[1])
        self.root.destroy.assert_called_once()

    def test_text_nennt_die_restzeit_ohne_ordner(self):
        self.assertIn("noch 10 Minuten", dienstmodus.warte_text(600))
        self.assertIn("noch 3 Minuten", dienstmodus.warte_text(121))
        self.assertIn("noch eine Minute", dienstmodus.warte_text(5))



class TestUebergabeAnDieOberflaeche(unittest.TestCase):
    """Etappe 18 Teil 1: Der Dienst gibt die Sammlung frei, wenn ein KID mit Oberfläche übernehmen will, und wechselt per
    Knopf selbst dorthin. Ohne echtes Tk: `root.after` ruft der Test."""

    def _app(self, laeuft=True, wartet=False):
        app = dienstmodus.DienstApp.__new__(dienstmodus.DienstApp)
        app.root, app.master_folder, app.logger = MagicMock(), "C:/Sammlung", MagicMock()
        app.auto_pilot_service = MagicMock() if laeuft else None
        app.warte_fenster = MagicMock() if wartet else None
        app.oberflaeche_danach = False
        app.beenden, app._warten_abbrechen = MagicMock(), MagicMock()
        p = patch.object(dienstmodus.auto_pilot, "protokolliere")
        self.protokoll = p.start()
        self.addCleanup(p.stop)
        return app

    def _pruefe(self, app, gewuenscht):
        with patch.object(dienstmodus.einzelstart, "dienst_soll_aufhoeren", return_value=gewuenscht):
            app._uebergabe_pruefen()

    def test_ohne_signal_schaut_er_wieder_nach(self):
        app = self._app()
        self._pruefe(app, False)
        app.root.after.assert_called_once_with(dienstmodus.UEBERGABE_PRUEFEN_MS, app._uebergabe_pruefen)
        app.beenden.assert_not_called()

    def test_mit_signal_endet_er_wie_mit_dienst_beenden(self):
        app = self._app()
        self._pruefe(app, True)
        app.beenden.assert_called_once()
        app.root.after.assert_not_called()
        self.assertIn("übergibt an die Oberfläche", self.protokoll.call_args.args[1])
        self.assertFalse(app.oberflaeche_danach)              # die Oberfläche läuft schon - nichts nachstarten

    def test_wartet_er_noch_auf_die_sammlung_hoert_er_einfach_auf(self):
        app = self._app(laeuft=False, wartet=True)
        self._pruefe(app, True)
        app._warten_abbrechen.assert_called_once()
        app.beenden.assert_not_called()

    def test_knopf_wechselt_zur_oberflaeche(self):
        app = self._app()
        app.zur_oberflaeche()
        self.assertTrue(app.oberflaeche_danach)
        app.beenden.assert_called_once()

    def test_startschalter(self):
        self.assertTrue(dienstmodus.vom_dienst(["KID.exe", "--vom-dienst"]))
        self.assertFalse(dienstmodus.vom_dienst(["KID.exe"]))
        self.assertGreater(dienstmodus.wartezeit(["KID.exe", "--vom-dienst"]), 0)
        self.assertEqual(dienstmodus.wartezeit(["KID.exe"]), 0)

    def test_statusfenster_hat_im_dienst_den_knopf(self):
        app = MagicMock(dienstmodus=True)
        fenster = vollautomatik_fenster.VollautomatikFenster.__new__(vollautomatik_fenster.VollautomatikFenster)
        fenster.app = app
        fenster._zur_oberflaeche()
        app.zur_oberflaeche.assert_called_once()

if __name__ == "__main__":
    unittest.main()
