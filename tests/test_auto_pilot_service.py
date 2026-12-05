"""
Tests für die Watchdog-Vollautomatik (auto_pilot_service.py, Seniorenmodus Schritt 4).
Der Dienst wird ohne Thread über eine_runde() geprüft; KI-Aufruf und Ausführung sind
gepatcht, das Dateisystem ist ein echter Temp-Ordner.
"""

import gc
import os
import shutil
import tempfile
import threading
import time
import unittest
from contextlib import ExitStack
from unittest.mock import MagicMock, patch

import app_paths
import auto_pilot_service
from auto_pilot_service import AutoPilotService


def _entscheidung(pfad, sicher=True):
    return {
        "pdf_path": pfad, "titel": "Rechnung", "titel_korrekturen": [], "tags": ["Rechnung"],
        "datum": "2026-06-18", "absender": "Gentilia", "ordnername": "Gentilia",
        "zielordner": "Gentilia", "ordner_neu": False, "ordner_per_alias": False, "ordner_hinweis": "",
        "neuer_dateiname": "20260618_Rechnung.pdf" if sicher else "", "sicher": sicher,
        "probleme": [] if sicher else ["kein plausibles Dokumentdatum erkannt"],
    }


class _analyse:
    """
    Ersetzt Lesen und Entscheiden der Vollautomatik (Stapelbetrieb je Modell: lies_dokument und
    entscheide_gelesen statt analysiere_dokument). side_effect wie früher bei analysiere_dokument:
    eine Exception scheitert beim Lesen, eine Funktion (pfad, known_tags, ordnerliste) liefert die
    Entscheidung. `with` liefert den Lese-Mock (ein Aufruf je gelesenem Dokument); mehrfach betretbar
    wie patch().
    """

    def __init__(self, side_effect=None):
        self.fehler = side_effect if isinstance(side_effect, BaseException) else None
        self.entscheide = (side_effect if callable(side_effect) and self.fehler is None
                           else (lambda pfad, *a: _entscheidung(pfad)))

    def _entscheide_gelesen(self, gelesen, ordnerliste, *a, **k):
        known_tags = a[3] if len(a) > 3 else k.get("known_tags")
        return self.entscheide(gelesen["pdf_path"], known_tags, ordnerliste)

    def __enter__(self):
        self._stapel = ExitStack()
        lesen = self._stapel.enter_context(patch(
            "auto_pilot.lies_dokument", side_effect=self.fehler or (lambda pfad, *a, **k: {
                "pdf_path": pfad, "png": b"png", "schreibschutz": None, "ki_antwort": {}})))
        self._stapel.enter_context(patch("auto_pilot.entscheide_gelesen", side_effect=self._entscheide_gelesen))
        return lesen

    def __exit__(self, *exc):
        return self._stapel.__exit__(*exc)


class TestAutoPilotService(unittest.TestCase):
    def setUp(self):
        # Liegengebliebene Tk-Objekte früherer Fenstertests JETZT im Haupt-Thread abräumen: Lief der Garbage Collector
        # zufällig im Dienst-Thread, brach „Tcl_AsyncDelete: async handler deleted by the wrong thread“ die ganze Suite
        # ab (FALLSTRICKE #95; wieder aufgetreten 22.11.2026, als die Arzt-Regel den Zeitpunkt der Bereinigung verschob)
        gc.collect()
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.master = os.path.join(self.tmp, "KID")
        self.posteingang = os.path.join(self.master, "0_Posteingang")
        os.makedirs(self.posteingang)
        os.makedirs(os.path.join(self.master, "Gentilia"))

        self.app = MagicMock()
        self.app.master_folder = self.master
        self.config = {"auto_pilot_enabled": True}
        self.app.config.get.side_effect = lambda k, d=None: self.config.get(k, d)
        self.app.root.after.side_effect = lambda ms, fn: fn()  # Hauptthread-Aufrufe sofort ausführen
        # Tag-Katalog wie in jeder Sammlung als tags.json im Daten-Ordner - der Dienst liest ihn dort (Etappe 10)
        self.tags_json = app_paths.tags_path(self.master)
        os.makedirs(os.path.dirname(self.tags_json), exist_ok=True)
        with open(self.tags_json, "w", encoding="utf-8") as f:
            f.write('[{"text": "Rechnung", "children": []}]')
        self.app.index_manager.wortschatz_der_sammlung.return_value = {}
        # Ohne explizite Vorgaben wären die MagicMock-Attribute "truthy" und jede
        # Datei gälte als "wird gerade bearbeitet" (Schutz vom 06.09.2026).
        self.app.current_preview_path = None
        self.app.save_manager.hat_offene_aenderung.return_value = False
        self.dienst = AutoPilotService(self.app)

        # Stabilitäts-Wartezeit im Test auf null, damit frisch angelegte Dateien sofort "fertig" sind
        patcher = patch.object(auto_pilot_service, "STABIL_MINDESTALTER", 0.0)
        patcher.start()
        self.addCleanup(patcher.stop)
        # Grafikkarten-Pruefung (FALLSTRICKE #67) im Test: Modell liegt im Grafikspeicher
        self.gpu = patch("ollama_client.gpu_status", return_value=("gpu", "5,5 GB im Grafikspeicher"))
        self.gpu.start()
        self.addCleanup(self.gpu.stop)
        # Zweitmeinung standardmäßig an, wenn der Server das Modell hat (15.11.2026) - im Test hat er es nicht
        self.modelle = patch("ollama_client.list_models", return_value=[])
        self.modelle.start()
        self.addCleanup(self.modelle.stop)

    def _lege_pdf(self, name="scan.pdf"):
        pfad = os.path.join(self.posteingang, name)
        with open(pfad, "wb") as f:
            f.write(b"%PDF-1.4 test")
        return pfad

    def _patch_pipeline(self, sicher=True, erfolg=True):
        analyse = _analyse(lambda pfad, *a: _entscheidung(pfad, sicher))
        ausfuehren = patch("auto_pilot.fuehre_entscheidung_aus",
                           return_value={"erfolg": erfolg, "neuer_pfad": os.path.join(self.master, "Gentilia", "x.pdf"),
                                         "fehler": None if erfolg else "kaputt"})
        erreichbar = patch("ollama_client.is_reachable", return_value=True)
        return analyse, ausfuehren, erreichbar

    def test_ausgeschaltet_tut_nichts(self):
        self.config["auto_pilot_enabled"] = False
        self._lege_pdf()
        a, b, c = self._patch_pipeline()
        with a as analyse, b, c:
            self.assertEqual(self.dienst.eine_runde(), 0)
            analyse.assert_not_called()

    def test_verarbeitet_stabile_datei_und_protokolliert(self):
        pfad = self._lege_pdf()
        a, b, c = self._patch_pipeline()
        with a as analyse, b as ausfuehren, c:
            self.assertEqual(self.dienst.eine_runde(), 1)
        analyse.assert_called_once()
        self.assertEqual(analyse.call_args[0][0], pfad)
        # still=True: nie eine Messagebox aus dem Hintergrund-Thread
        self.assertTrue(ausfuehren.call_args.kwargs.get("still"))
        self.assertEqual(self.dienst.verarbeitet, 1)
        self.assertEqual(self.dienst.zaehler_heute(), (1, 0))      # Tageszähler des Statusfensters (Etappe 10)
        self.app.tool_manager.notify_file_moved.assert_called_once()
        with open(app_paths.protokoll_path(self.master), encoding="utf-8") as f:
            protokoll = f.read()
        self.assertIn("abgelegt  scan.pdf", protokoll)

    def test_ordner_tags_stehen_im_protokoll(self):
        """KONZEPT_TAGS_FUER_VIELE B3: Wer sich über neue Tags wundert, sieht im Protokoll, dass sie aus seiner Regel kommen."""
        self._lege_pdf()

        def ausfuehren(entscheidung, *a, **k):
            entscheidung["ordner_tags"] = ["Versicherung", "Haftpflicht"]
            return {"erfolg": True, "neuer_pfad": os.path.join(self.master, "Gentilia", "x.pdf"), "fehler": None}
        a, _b, c = self._patch_pipeline()
        with a, patch("auto_pilot.fuehre_entscheidung_aus", side_effect=ausfuehren), c:
            self.assertEqual(self.dienst.eine_runde(), 1)
        with open(app_paths.protokoll_path(self.master), encoding="utf-8") as f:
            self.assertIn("(Ordner-Tags: Versicherung, Haftpflicht)", f.read())

    def test_steckbrief_lernt_jede_sichere_ablage_sofort_mit(self):
        """Ordner-Steckbrief (Etappe 9): wie das Gedächtnis zählt eine sichere Ablage ab dem nächsten Dokument der
        Runde; ins Protokoll kommt nur „Ordner aus dem Steckbrief“, nie eine Nummer."""
        for name in ("a.pdf", "b.pdf", "c.pdf"):
            self._lege_pdf(name)
        nummer = ("Nummer", "4711999")
        vorschlaege = []

        def entscheide(gelesen, ordnerliste, *a, **k):
            vorschlaege.append(k["steckbriefe"].vorschlag(gelesen["merkmale"])[0])
            return dict(_entscheidung(gelesen["pdf_path"]), ordner_hinweis="Ordner-Steckbrief")
        with patch("auto_pilot.lies_dokument", side_effect=lambda pfad, *a, **k: {
                    "pdf_path": pfad, "png": b"png", "schreibschutz": None, "ki_antwort": {}, "merkmale": {nummer}}), \
                patch("auto_pilot.entscheide_gelesen", side_effect=entscheide), \
                patch("auto_pilot.fuehre_entscheidung_aus", return_value={
                    "erfolg": True, "neuer_pfad": os.path.join(self.master, "Gentilia", "x.pdf"), "fehler": None}), \
                patch("ollama_client.is_reachable", return_value=True):
            self.assertEqual(self.dienst.eine_runde(), 3)
        self.assertEqual(vorschlaege, [None, None, "Gentilia"])     # ab zwei Dokumenten gehört die Nummer dazu
        with open(app_paths.protokoll_path(self.master), encoding="utf-8") as f:
            protokoll = f.read()
        self.assertEqual(protokoll.count("(Ordner aus dem Steckbrief)"), 3)
        self.assertNotIn("4711999", protokoll)

    def test_im_wiki_ausgeschlossenes_merkmal_zaehlt_nicht(self):
        """Schritt 3: „Ausschließen“ im Wiki-Bereich Ablageordner gilt ab der nächsten Runde der Vollautomatik."""
        import wissen
        self._lege_pdf()
        text = "Kundennummer: 4711 999"
        self.app.index_manager.ablage_texte.return_value = [(os.path.join("Gentilia", "a.pdf"), text),
                                                            (os.path.join("Gentilia", "b.pdf"), text)]
        vorschlaege = []

        def entscheide(gelesen, ordnerliste, *a, **k):
            vorschlaege.append(k["steckbriefe"].vorschlag({("Nummer", "4711999")})[0])
            return _entscheidung(gelesen["pdf_path"], sicher=False)
        pipeline = ExitStack()
        pipeline.enter_context(patch("auto_pilot.lies_dokument", side_effect=lambda pfad, *a, **k: {
            "pdf_path": pfad, "png": b"png", "schreibschutz": None, "ki_antwort": {}, "merkmale": set()}))
        pipeline.enter_context(patch("auto_pilot.entscheide_gelesen", side_effect=entscheide))
        pipeline.enter_context(patch("auto_pilot.fuehre_entscheidung_aus", return_value={
            "erfolg": False, "neuer_pfad": "", "fehler": "nur Test"}))
        pipeline.enter_context(patch("ollama_client.is_reachable", return_value=True))
        with pipeline:
            self.dienst.eine_runde()
            wissen.Wissen(self.master).merkmal_ausschliessen("Gentilia", "Nummer", "4711999")
            self.dienst._naechster_versuch.clear()                 # die gescheiterte Ablage gleich noch einmal
            self.dienst.eine_runde()
        self.assertEqual(vorschlaege, ["Gentilia", None])

    def test_datei_mit_offener_eingabe_wird_uebersprungen(self):
        """
        Live-Fund 06.09.2026: Der Dienst verschob die im Hauptfenster angezeigte
        Posteingang-Datei, während der Nutzer dort Titel/Tags tippte - das Auto-Save
        schrieb dann ins Leere. Bei offener, ungespeicherter Eingabe zu genau dieser
        Datei wird sie deshalb nicht angefasst.
        """
        pfad = self._lege_pdf()
        self.app.current_preview_path = pfad
        self.app.save_manager.hat_offene_aenderung.return_value = True
        a, b, c = self._patch_pipeline()
        with a as analyse, b, c:
            self.assertEqual(self.dienst.eine_runde(), 0)
            analyse.assert_not_called()
        # nach dem Speichern (bzw. Weiterklicken) holt die nächste Runde die Datei nach
        self.app.save_manager.hat_offene_aenderung.return_value = False
        with a as analyse, b, c:
            self.assertEqual(self.dienst.eine_runde(), 1)
            analyse.assert_called_once()

    def test_nur_angezeigte_datei_ohne_eingabe_wird_verarbeitet(self):
        """
        Nutzerfund 06.09.2026 direkt nach dem ersten Fix: Beim Öffnen des Posteingangs
        selektiert das Hauptfenster das erste Dokument automatisch - bloßes Anzeigen
        darf die Vollautomatik NICHT blockieren ("findet mein Dokument nicht").
        """
        pfad = self._lege_pdf()
        self.app.current_preview_path = pfad   # angezeigt, aber keine offene Eingabe
        a, b, c = self._patch_pipeline()
        with a as analyse, b, c:
            self.assertEqual(self.dienst.eine_runde(), 1)
            analyse.assert_called_once()

    def test_unsicher_wird_im_protokoll_begruendet(self):
        self._lege_pdf()
        a, b, c = self._patch_pipeline(sicher=False)
        with a, b, c:
            self.dienst.eine_runde()
        with open(app_paths.protokoll_path(self.master), encoding="utf-8") as f:
            self.assertIn("unsicher  scan.pdf", f.read())

    def _fertig_meldungen(self, sicher):
        """Führt eine Runde aus und liefert die 'fertig'-Meldungen ans Statusfenster."""
        self._lege_pdf()
        a, b, c = self._patch_pipeline(sicher=sicher)
        self.dienst.anzeige = MagicMock()
        with a, b, c:
            self.dienst.eine_runde()
        melde = self.dienst.anzeige.melde
        return [aufruf.kwargs for aufruf in melde.call_args_list if aufruf.args[1] == "fertig"]

    def test_statusfenster_bekommt_zielordner(self):
        """Das Fenster soll anzeigen, WOHIN einsortiert wurde (Nutzerwunsch 31.08.2026)."""
        fertig = self._fertig_meldungen(sicher=True)
        self.assertEqual(len(fertig), 1)
        self.assertEqual(fertig[0]["ziel"], os.path.join("Gentilia", "x.pdf"))
        self.assertEqual(fertig[0]["grund"], "")

    def test_statusfenster_bekommt_grund_bei_unsicher(self):
        fertig = self._fertig_meldungen(sicher=False)
        self.assertEqual(len(fertig), 1)
        self.assertIn("kein plausibles Dokumentdatum", fertig[0]["grund"])

    def test_dublette_im_zielordner_wird_trotzdem_sicher_abgelegt(self):
        """
        Peter 17.11.2026 (Etappe 10): „keine Dubletten mehr nach unsicher. Wir haben ja das Dublettentool dafür.“
        Bis dahin ging ein Dokument, das im Zielordner schon ähnlich lag, nach 0_Unsicher (Stufe B, 30.08.2026).
        """
        self._lege_pdf()
        a, b, c = self._patch_pipeline(sicher=True)
        pfad_alt = os.path.join(self.master, "Gentilia", "alt.pdf")
        with open(pfad_alt, "wb") as f:
            f.write(b"%PDF-1.4 test")            # dieselben Bytes wie der neue Scan
        with a, b as ausfuehren, c:
            self.assertEqual(self.dienst.eine_runde(), 1)
        entscheidung = ausfuehren.call_args[0][0]
        self.assertTrue(entscheidung["sicher"])
        self.assertNotIn("dublette_zu", entscheidung)
        with open(app_paths.protokoll_path(self.master), encoding="utf-8") as f:
            protokoll = f.read()
        self.assertIn("abgelegt  scan.pdf", protokoll)
        self.assertNotIn("Dublette", protokoll)

    def test_noch_wachsende_datei_wird_uebersprungen(self):
        pfad = self._lege_pdf()
        with patch.object(auto_pilot_service, "STABIL_MINDESTALTER", 3600.0):
            a, b, c = self._patch_pipeline()
            with a as analyse, b, c:
                self.assertEqual(self.dienst.eine_runde(), 0)
                analyse.assert_not_called()
        self.assertTrue(os.path.exists(pfad))

    def test_alte_aenderungszeit_heisst_noch_nicht_fertig(self):
        """Beim Kopieren über die NAS-Freigabe setzt Windows die alte Änderungszeit - entscheidend ist dann, wann die Datei
        zuletzt angefasst wurde (ctime, Etappe 16 Schritt 3)."""
        pfad = self._lege_pdf()
        os.utime(pfad, (time.time() - 3600, time.time() - 3600))
        with patch.object(auto_pilot_service, "STABIL_MINDESTALTER", 5.0):
            self.assertFalse(AutoPilotService._ist_stabil(pfad))
            echt = os.stat(pfad)
            with patch("auto_pilot_service.os.stat", return_value=MagicMock(
                    st_size=echt.st_size, st_mtime=time.time() - 3600, st_ctime=time.time() - 6)):
                self.assertTrue(AutoPilotService._ist_stabil(pfad))

    def test_unfertige_datei_fuehrt_zu_kurzer_wartezeit(self):
        # Release-Check T0.13: ohne Nachprüfen wartete eine frisch gescannte Datei ~60 s
        self.assertEqual(self.dienst.naechste_wartezeit(), auto_pilot_service.PRUEF_INTERVALL)
        self._lege_pdf()
        with patch.object(auto_pilot_service, "STABIL_MINDESTALTER", 3600.0):
            a, b, c = self._patch_pipeline()
            with a, b, c:
                self.dienst.eine_runde()
        self.assertEqual(self.dienst.naechste_wartezeit(), auto_pilot_service.NACHPRUEFEN_NACH)
        self.assertLess(auto_pilot_service.NACHPRUEFEN_NACH, 10)
        a, b, c = self._patch_pipeline()
        with a, b, c:
            self.dienst.eine_runde()   # jetzt fertig -> wieder das normale Intervall
        self.assertEqual(self.dienst.naechste_wartezeit(), auto_pilot_service.PRUEF_INTERVALL)

    def test_leere_datei_gilt_nicht_als_fertig(self):
        open(os.path.join(self.posteingang, "leer.pdf"), "wb").close()
        a, b, c = self._patch_pipeline()
        with a as analyse, b, c:
            self.dienst.eine_runde()
            analyse.assert_not_called()

    def test_server_weg_nur_ein_logeintrag_und_dateien_bleiben(self):
        self._lege_pdf()
        with patch("ollama_client.is_reachable", return_value=False), \
                _analyse() as analyse:
            self.dienst.eine_runde()
            self.dienst.eine_runde()
            analyse.assert_not_called()
        self.assertEqual(self.app.logger.warning.call_count, 1)
        # Wieder erreichbar: Info-Eintrag und Verarbeitung
        a, b, c = self._patch_pipeline()
        with a, b, c:
            self.assertEqual(self.dienst.eine_runde(), 1)
        self.assertTrue(any("wieder erreichbar" in str(c) for c in self.app.logger.info.call_args_list))

    # ------------------------------------------------------------ Wecken bei neuer Post (Etappe 16 Schritt 4, N3)
    def _weck_dienst(self, mac="AA:BB:CC:11:22:33"):
        self.config["ki_wol_mac"] = mac
        self.dienst = AutoPilotService(self.app, immer_an=True, anzeige=MagicMock())
        return self.dienst

    def _protokoll(self):
        pfad = app_paths.protokoll_path(self.master)
        if not os.path.exists(pfad):
            return ""
        with open(pfad, encoding="utf-8") as f:
            return f.read()

    def test_dienst_weckt_den_schlafenden_server_einmal_und_sieht_bald_nach(self):
        dienst = self._weck_dienst()
        self._lege_pdf()
        with patch("ollama_client.is_reachable", return_value=False), patch("server_wecken.sende") as sende, \
                _analyse() as analyse:
            self.assertEqual(dienst.eine_runde(), 0)
            dienst.eine_runde()
            dienst.eine_runde()
            analyse.assert_not_called()
        sende.assert_called_once_with("AA:BB:CC:11:22:33")
        self.assertEqual(dienst.naechste_wartezeit(), auto_pilot_service.WECK_NACHSEHEN_S)
        self.assertLess(auto_pilot_service.WECK_NACHSEHEN_S, auto_pilot_service.PRUEF_INTERVALL)
        protokoll = self._protokoll()
        self.assertEqual(protokoll.count("HINWEIS   KI-Server nicht erreichbar - Weck-Signal gesendet"), 1)
        self.assertNotIn("WARNUNG", protokoll)
        ereignisse = [c.args[1] for c in dienst.anzeige.melde.call_args_list]
        self.assertEqual(ereignisse.count("server_wecken"), 3)
        self.assertNotIn("server_weg", ereignisse)

    def test_nach_dem_wecken_wird_abgelegt_und_entwarnt(self):
        dienst = self._weck_dienst()
        self._lege_pdf()
        with patch("ollama_client.is_reachable", return_value=False), patch("server_wecken.sende"):
            dienst.eine_runde()
        a, b, c = self._patch_pipeline()
        with a, b, c:
            self.assertEqual(dienst.eine_runde(), 1)
        self.assertTrue(any("nach dem Wecken erreichbar" in str(c) for c in self.app.logger.info.call_args_list))
        self.assertIn("OK        KI-Server wieder erreichbar", self._protokoll())
        self.assertEqual(dienst.naechste_wartezeit(), auto_pilot_service.PRUEF_INTERVALL)

    def test_gescheitertes_wecken_erst_nach_einer_stunde_wieder_und_einmal_im_protokoll(self):
        dienst = self._weck_dienst()
        self._lege_pdf()
        uhr = [1000.0]
        warten, pause = auto_pilot_service.WECK_WARTEN_S, auto_pilot_service.WECK_PAUSE_S
        with patch("ollama_client.is_reachable", return_value=False), patch("server_wecken.sende") as sende, \
                patch.object(auto_pilot_service.time, "monotonic", lambda: uhr[0]):
            dienst.eine_runde()                                   # Wecken
            for uhr[0] in (1000 + warten - 1, 1000 + warten + 1, 1000 + warten + 1 + pause - 1):
                dienst.eine_runde()                               # warten, scheitern, Pause läuft noch
            self.assertEqual(sende.call_count, 1)
            self.assertEqual(dienst.naechste_wartezeit(), auto_pilot_service.PRUEF_INTERVALL)
            uhr[0] = 1000 + warten + 1 + pause + 1
            dienst.eine_runde()                                   # eine Stunde später: wieder wecken
            self.assertEqual(sende.call_count, 2)
            uhr[0] += warten + 1
            dienst.eine_runde()                                   # scheitert wieder
        protokoll = self._protokoll()
        self.assertEqual(protokoll.count("HINWEIS   KI-Server nicht erreichbar - Weck-Signal gesendet"), 1)
        self.assertEqual(protokoll.count("WARNUNG   KI-Server auch nach dem Wecken nicht erreichbar"), 1)
        self.assertEqual(protokoll.count("WARNUNG"), 1)
        gescheitert = [c for c in self.app.logger.warning.call_args_list if "nach dem Wecken" in str(c)]
        self.assertEqual(len(gescheitert), 2)                    # im technischen Log jedes Mal

    def test_nach_wiederkehr_darf_sofort_wieder_geweckt_werden(self):
        dienst = self._weck_dienst()
        self._lege_pdf()
        uhr = [1000.0]
        with patch("server_wecken.sende") as sende, patch.object(auto_pilot_service.time, "monotonic", lambda: uhr[0]):
            with patch("ollama_client.is_reachable", return_value=False):
                dienst.eine_runde()
                uhr[0] += auto_pilot_service.WECK_WARTEN_S + 1
                dienst.eine_runde()                               # gescheitert, Pause beginnt
            with patch("ollama_client.is_reachable", return_value=True), _analyse(lambda p, *a: _entscheidung(p)), \
                    patch("auto_pilot.fuehre_entscheidung_aus", return_value={"erfolg": False, "neuer_pfad": None,
                                                                              "fehler": "kaputt"}):
                dienst.eine_runde()                               # Server war doch da (von Hand geweckt)
            self._lege_pdf("zweiter.pdf")
            uhr[0] += 60
            with patch("ollama_client.is_reachable", return_value=False):
                dienst.eine_runde()                               # schläft wieder: keine Stunde Pause mehr
        self.assertEqual(sende.call_count, 2)

    def test_kein_wecken_mit_oberflaeche_ohne_mac_oder_ohne_fertige_post(self):
        self.config["ki_wol_mac"] = "AA:BB:CC:11:22:33"
        mit_oberflaeche = AutoPilotService(self.app)
        ohne_mac = AutoPilotService(self.app, immer_an=True)
        with patch("ollama_client.is_reachable", return_value=False), patch("server_wecken.sende") as sende:
            self._weck_dienst().eine_runde()                      # Posteingang leer
            with patch.object(auto_pilot_service, "STABIL_MINDESTALTER", 3600.0):
                self._lege_pdf()
                self.dienst.eine_runde()                          # Scan noch nicht fertig geschrieben
            mit_oberflaeche.eine_runde()
            self.config["ki_wol_mac"] = "kein Wert"
            ohne_mac.eine_runde()
        sende.assert_not_called()
        self.assertEqual(self._protokoll().count("WARNUNG   KI-Server nicht erreichbar"), 2)   # wie bisher

    def test_signal_laesst_sich_nicht_senden(self):
        dienst = self._weck_dienst()
        self._lege_pdf()
        with patch("ollama_client.is_reachable", return_value=False), \
                patch("server_wecken.sende", side_effect=OSError("kein Netz")) as sende:
            dienst.eine_runde()
            dienst.eine_runde()
        self.assertEqual(sende.call_count, 1)                    # nicht jede Runde neu versuchen
        self.assertIn("WARNUNG   KI-Server nicht erreichbar", self._protokoll())
        self.assertEqual(dienst.naechste_wartezeit(), auto_pilot_service.PRUEF_INTERVALL)
        self.assertTrue(any("kein Netz" in str(c) for c in self.app.logger.warning.call_args_list))

    # ------------------------------------------------------------ Texterkennung im Dienst (Etappe 16 Schritt 5, N1)
    def _texterkennung(self, braucht=True, erfolg=True, ablauf=None):
        """Patcht Prüfung und Texterkennung; `ablauf` sammelt die Reihenfolge der Aufrufe."""
        def neu_erfassen(pfad, tessdata, **k):
            if ablauf is not None:
                ablauf.append(("texterkennung", os.path.basename(pfad)))
            return (True, "1 Scan-Seite(n) neu erfasst.", 1) if erfolg else (False, "PDF ist verschlüsselt", 0)
        return (patch("auto_pilot_service.PDFHandler.braucht_texterkennung", return_value=braucht),
                patch("auto_pilot_service.PDFHandler.recapture_document", side_effect=neu_erfassen))

    def test_dienst_ergaenzt_texterkennung_vor_dem_lesen(self):
        self.dienst = AutoPilotService(self.app, immer_an=True, anzeige=MagicMock())
        pfad = self._lege_pdf()
        ablauf = []
        pruefen, erfassen = self._texterkennung(ablauf=ablauf)
        a, b, c = self._patch_pipeline()
        with pruefen, erfassen as neu, a as lesen, b, c:
            lesen.side_effect = lambda p, *x, **k: ablauf.append(("lesen", os.path.basename(p))) or {
                "pdf_path": p, "png": b"png", "schreibschutz": None, "ki_antwort": {}}
            self.assertEqual(self.dienst.eine_runde(), 1)
        self.assertEqual(ablauf, [("texterkennung", "scan.pdf"), ("lesen", "scan.pdf")])
        self.assertEqual(neu.call_args.args[1], app_paths.tessdata_dir())
        melde = self.dienst.anzeige.melde.call_args_list
        texterkennung = [c for c in melde if c.args[1] == "texterkennung"]
        self.assertEqual(len(texterkennung), 1)
        self.assertEqual(texterkennung[0].kwargs["pfad"], pfad)
        self.assertTrue(any("Texterkennung für scan.pdf ergänzt" in str(c) for c in self.app.logger.info.call_args_list))

    def test_texterkennung_schon_waehrend_der_server_aufwacht_und_nur_einmal(self):
        self.config["ki_wol_mac"] = "AA:BB:CC:11:22:33"
        self.dienst = AutoPilotService(self.app, immer_an=True, anzeige=MagicMock())
        pfad = self._lege_pdf()
        pruefen, erfassen = self._texterkennung()
        with pruefen as braucht, erfassen as neu, patch("ollama_client.is_reachable", return_value=False), \
                patch("server_wecken.sende") as sende:
            self.dienst.eine_runde()
            self.dienst.eine_runde()
            self.assertEqual(neu.call_count, 1)
            self.assertEqual(braucht.call_count, 1)          # unveränderte Datei: nicht noch einmal prüfen
            with open(pfad, "ab") as f:
                f.write(b"neu eingescannt")
            self.dienst.eine_runde()
            self.assertEqual(braucht.call_count, 2)          # geänderte Datei: neu prüfen
        sende.assert_called_once()
        wecken = [c for c in self.dienst.anzeige.melde.call_args_list if c.args[1] == "server_wecken"]
        self.assertEqual(len(wecken), 3)
        self.assertEqual(wecken[0].kwargs, {"pfad": pfad, "gesamt": 1})   # Statusfenster zeigt die wartende Post

    def test_nach_eigener_texterkennung_sofort_fertig(self):
        """Die eigene Texterkennung ändert die Datei - sie gilt trotzdem gleich als fertig, ein Fremder nicht."""
        self.dienst = AutoPilotService(self.app, immer_an=True, anzeige=MagicMock())
        pfad = self._lege_pdf()
        with patch("ollama_client.is_reachable", return_value=False), \
                patch("auto_pilot_service.PDFHandler.braucht_texterkennung", return_value=False):
            self.dienst.eine_runde()
            with patch.object(auto_pilot_service, "STABIL_MINDESTALTER", 3600.0):
                self.dienst.eine_runde()
                self.assertEqual(self.dienst._unfertige, 0)
                with open(pfad, "ab") as f:
                    f.write(b"Scanner schreibt weiter")
                self.dienst.eine_runde()
                self.assertEqual(self.dienst._unfertige, 1)
        ereignisse = [c.args[1] for c in self.dienst.anzeige.melde.call_args_list]
        self.assertEqual(ereignisse[:2], ["server_weg", "server_weg"])

    def test_ohne_dienst_keine_texterkennung(self):
        self._lege_pdf()
        pruefen, erfassen = self._texterkennung()
        a, b, c = self._patch_pipeline()
        with pruefen as braucht, erfassen as neu, a, b, c:
            self.assertEqual(self.dienst.eine_runde(), 1)
        braucht.assert_not_called()
        neu.assert_not_called()

    def test_gescheiterte_texterkennung_legt_trotzdem_ab(self):
        self.dienst = AutoPilotService(self.app, immer_an=True, anzeige=MagicMock())
        self._lege_pdf()
        pruefen, erfassen = self._texterkennung(erfolg=False)
        a, b, c = self._patch_pipeline()
        with pruefen, erfassen, a, b, c:
            self.assertEqual(self.dienst.eine_runde(), 1)
        self.assertTrue(any("Texterkennung für scan.pdf nicht möglich" in str(c)
                            for c in self.app.logger.warning.call_args_list))

    def test_wartende_post_erscheint_im_statusfenster_auch_ohne_server(self):
        self.dienst = AutoPilotService(self.app, anzeige=MagicMock())
        pfad = self._lege_pdf()
        with patch("ollama_client.is_reachable", return_value=False):
            self.dienst.eine_runde()
        weg = [c for c in self.dienst.anzeige.melde.call_args_list if c.args[1] == "server_weg"]
        self.assertEqual(weg[0].kwargs, {"pfad": pfad, "gesamt": 1})

    def test_echte_texterkennung_im_dienst(self):
        """Ganz echt: Scan ohne Textebene im Posteingang, KI-Server weg - danach steht der Text in der Datei."""
        from pdf_handler import PDFHandler
        if not PDFHandler.is_supported() or not os.path.exists(os.path.join(app_paths.tessdata_dir(),
                                                                            "deu.traineddata")):
            self.skipTest("PyMuPDF oder Sprachdaten fehlen.")
        import fitz
        pfad = os.path.join(self.posteingang, "scan.pdf")
        with fitz.open() as doc, fitz.open() as vorlage:
            vorlage.new_page(width=595, height=842).insert_text(fitz.Point(72, 100), "Versichert nach dem "
                                                                 "Reinheitsgebot", fontsize=18)
            doc.new_page(width=595, height=842).insert_image(fitz.Rect(0, 0, 595, 842),
                                                             stream=vorlage[0].get_pixmap(dpi=150).tobytes("png"))
            doc.save(pfad)
        self.dienst = AutoPilotService(self.app, immer_an=True)
        with patch("ollama_client.is_reachable", return_value=False):
            self.dienst.eine_runde()
        with fitz.open(pfad) as doc:
            self.assertIn("Reinheitsgebot", doc[0].get_text())
        self.assertFalse(PDFHandler.braucht_texterkennung(pfad))

    def test_dienst_liest_ausschluesse_nur_aus_dem_spiegel(self):
        """Etappe 16 Schritt 5a: Der Dienst öffnet das Wiki nicht, das Windows-KID mit Oberfläche schon."""
        for immer_an, erwartet in ((True, False), (False, True)):
            with self.subTest(immer_an=immer_an):
                self.dienst = AutoPilotService(self.app, immer_an=immer_an)
                self._lege_pdf()
                a, b, c = self._patch_pipeline()
                with a, b, c, patch("wissen.ausgeschlossene_merkmale", return_value=[]) as aus:
                    self.dienst.eine_runde()
                self.assertEqual(aus.call_args.kwargs["aus_dem_wiki"], erwartet)

    def test_server_weg_steht_einmal_im_protokoll_und_entwarnung(self):
        """Betatest 25.10.2026: Ausfall stand nur im technischen Log - Angehörige sahen nicht, warum Post lag."""
        self._lege_pdf()
        with patch("ollama_client.is_reachable", return_value=False):
            self.dienst.eine_runde()
            self.dienst.eine_runde()
        protokoll = app_paths.protokoll_path(self.master)
        with open(protokoll, encoding="utf-8") as f:
            self.assertEqual(f.read().count("WARNUNG   KI-Server nicht erreichbar"), 1)
        a, b, c = self._patch_pipeline()
        with a, b, c:
            self.dienst.eine_runde()
        with open(protokoll, encoding="utf-8") as f:
            self.assertEqual(f.read().count("OK        KI-Server wieder erreichbar"), 1)

    def test_cpu_betrieb_pausiert_und_meldet_einmal(self):
        """FALLSTRICKE #67: Server erreichbar, Modell aber nicht im Grafikspeicher -> nichts anfassen, einmal warnen."""
        self._lege_pdf()
        a, b, c = self._patch_pipeline()
        with a as analyse, b, c, patch("ollama_client.gpu_status", return_value=("cpu", "0 GB im Grafikspeicher")):
            self.assertEqual(self.dienst.eine_runde(), 0)
            self.assertEqual(self.dienst.eine_runde(), 0)
            analyse.assert_not_called()
        self.assertEqual(self.app.logger.warning.call_count, 1)
        self.assertIn("ohne Grafikkarte", str(self.app.logger.warning.call_args))
        protokoll = app_paths.protokoll_path(self.master)
        with open(protokoll, encoding="utf-8") as f:
            inhalt = f.read()
        self.assertEqual(inhalt.count("WARNUNG   KI-Server rechnet ohne Grafikkarte"), 1)
        # Grafikkarte wieder da: Verarbeitung laeuft, Entwarnung im Log und Protokoll
        with a, b, c:
            self.assertEqual(self.dienst.eine_runde(), 1)
        self.assertTrue(any("wieder auf der Grafikkarte" in str(k) for k in self.app.logger.info.call_args_list))
        with open(protokoll, encoding="utf-8") as f:
            self.assertIn("OK        KI-Server rechnet wieder auf der Grafikkarte", f.read())

    def test_cpu_betrieb_zugelassen_verarbeitet_mit_einem_hinweis(self):
        """Einstellung ki_cpu_erlauben (Beta-Vorbereitung 13.09.2026): kein Pausieren, ein HINWEIS statt WARNUNG."""
        self.config["ki_cpu_erlauben"] = True
        self._lege_pdf("a.pdf")
        a, b, c = self._patch_pipeline()
        with a as analyse, b, c, patch("ollama_client.gpu_status", return_value=("cpu", "0 GB im Grafikspeicher")):
            self.assertEqual(self.dienst.eine_runde(), 1)
            self._lege_pdf("b.pdf")
            # gepatchtes Verschieben laesst a.pdf liegen -> Runde 2 verarbeitet beide
            self.assertGreaterEqual(self.dienst.eine_runde(), 1)
            self.assertGreaterEqual(analyse.call_count, 2)
        self.app.logger.warning.assert_not_called()
        hinweise = [str(k) for k in self.app.logger.info.call_args_list if "zugelassen" in str(k)]
        self.assertEqual(len(hinweise), 1)
        with open(app_paths.protokoll_path(self.master), encoding="utf-8") as f:
            inhalt = f.read()
        self.assertEqual(inhalt.count("HINWEIS   KI-Server rechnet ohne Grafikkarte"), 1)
        self.assertNotIn("WARNUNG   KI-Server rechnet ohne Grafikkarte", inhalt)
        # Grafikkarte wieder da: Entwarnung genau einmal
        self._lege_pdf("c.pdf")
        with a, b, c:
            self.assertGreaterEqual(self.dienst.eine_runde(), 1)
        with open(app_paths.protokoll_path(self.master), encoding="utf-8") as f:
            self.assertEqual(f.read().count("OK        KI-Server rechnet wieder auf der Grafikkarte"), 1)

    def test_teilweise_und_unbekannt_bremsen_nicht(self):
        for status in ("teilweise", "unbekannt"):
            self._lege_pdf(f"scan_{status}.pdf")
            a, b, c = self._patch_pipeline()
            with a, b, c, patch("ollama_client.gpu_status", return_value=(status, "?")):
                self.assertGreaterEqual(self.dienst.eine_runde(), 1)   # gepatchtes Verschieben laesst die Datei liegen
        self.app.logger.warning.assert_not_called()

    def test_fehler_bei_analyse_wird_nicht_in_dauerschleife_wiederholt(self):
        pfad = self._lege_pdf()
        with patch("ollama_client.is_reachable", return_value=True), \
                _analyse(RuntimeError("Remote end closed")) as analyse, \
                patch("auto_pilot.fuehre_entscheidung_aus") as ausfuehren:
            self.assertEqual(self.dienst.eine_runde(), 0)
            self.assertEqual(self.dienst.eine_runde(), 0)
            self.assertEqual(analyse.call_count, 1)  # zweite Runde: Datei ist erst in 10 min wieder fällig
            ausfuehren.assert_not_called()
        self.assertTrue(os.path.exists(pfad))
        self.assertGreater(self.dienst._naechster_versuch[pfad], time.monotonic())

    def test_fehlgeschlagene_ablage_landet_im_protokoll(self):
        self._lege_pdf()
        a, b, c = self._patch_pipeline(erfolg=False)
        with a, b, c:
            self.assertEqual(self.dienst.eine_runde(), 0)
        with open(app_paths.protokoll_path(self.master), encoding="utf-8") as f:
            self.assertIn("FEHLER    scan.pdf", f.read())

    def test_pause_bei_offenem_vorschaufenster(self):
        self._lege_pdf()
        self.dienst.pausieren()
        a, b, c = self._patch_pipeline()
        with a as analyse, b, c:
            self.assertEqual(self.dienst.eine_runde(), 0)
            analyse.assert_not_called()
            self.dienst.fortsetzen()
            self.assertEqual(self.dienst.eine_runde(), 1)

    def test_neuer_ordner_zaehlt_in_derselben_runde_als_vorhanden(self):
        self._lege_pdf("a.pdf")
        self._lege_pdf("b.pdf")
        gesehene_listen = []

        def analyse(pfad, known_tags, ordnerliste, *a, **k):
            gesehene_listen.append(list(ordnerliste))
            e = _entscheidung(pfad)
            e.update(zielordner="Telenetz", ordner_neu=True)
            return e

        with patch("ollama_client.is_reachable", return_value=True), \
                _analyse(analyse), \
                patch("auto_pilot.fuehre_entscheidung_aus",
                      return_value={"erfolg": True, "neuer_pfad": os.path.join(self.master, "Telenetz", "x.pdf"), "fehler": None}):
            self.assertEqual(self.dienst.eine_runde(), 2)
        self.assertNotIn("Telenetz", gesehene_listen[0])
        self.assertIn("Telenetz", gesehene_listen[1])

    def test_unsicher_vorgeschlagener_ordner_zaehlt_nicht_als_vorhanden(self):
        # Nachtlauf 28.10.2026: der nie angelegte Ordner stand in der Liste -> 15x "existiert nicht mehr"
        self._lege_pdf("a.pdf")
        self._lege_pdf("b.pdf")
        gesehene_listen = []

        def analyse(pfad, known_tags, ordnerliste, *a, **k):
            gesehene_listen.append(list(ordnerliste))
            e = _entscheidung(pfad)
            e.update(zielordner="Telenetz", ordner_neu=True, sicher=False, probleme=["Ähnlicher Ordner vorhanden: x"])
            return e

        with patch("ollama_client.is_reachable", return_value=True), \
                _analyse(analyse), \
                patch("auto_pilot.fuehre_entscheidung_aus",
                      return_value={"erfolg": True, "neuer_pfad": os.path.join(self.master, "0_Unsicher", "x.pdf"),
                                    "fehler": None}):
            self.assertEqual(self.dienst.eine_runde(), 2)
        self.assertNotIn("Telenetz", gesehene_listen[1])

    def _protokolliere_phasen(self):
        """Patcht Lesen, Zweitmeinung und Ablage so, dass jeder Aufruf in self.phasen landet."""
        self.phasen = []
        self.config["ki_entscheidungsmodell"] = "clef-flash:9b"

        def lesen(pfad, *a, **k):
            self.phasen.append(("lesen", os.path.basename(pfad)))
            return {"pdf_path": pfad, "png": b"png", "schreibschutz": None, "ki_antwort": {}}

        def zweitmeinung(gelesen, *a, **k):
            name = os.path.basename(gelesen["pdf_path"])
            self.phasen.append(("zweit", name))
            return [("Rangliste " + name, 0.9)]

        def entscheide(gelesen, *a, **k):
            if "rangliste" in k:   # Phase 3 (Phase 2 fragt nur vorab, ob eine Zweitmeinung nötig ist)
                self.phasen.append(("ablage", os.path.basename(gelesen["pdf_path"]), k["rangliste"]))
            return _entscheidung(gelesen["pdf_path"])

        stapel = ExitStack()
        stapel.enter_context(patch("ollama_client.is_reachable", return_value=True))
        stapel.enter_context(patch("auto_pilot.lies_dokument", side_effect=lesen))
        stapel.enter_context(patch("auto_pilot.hole_zweitmeinung", side_effect=zweitmeinung))
        stapel.enter_context(patch("auto_pilot.entscheide_gelesen", side_effect=entscheide))
        stapel.enter_context(patch("auto_pilot.fuehre_entscheidung_aus", return_value={
            "erfolg": True, "neuer_pfad": os.path.join(self.master, "Gentilia", "x.pdf"), "fehler": None}))
        return stapel

    def test_stapel_erst_lesen_dann_zweitmeinungen_dann_ablegen(self):
        # Stapelbetrieb je Modell (28.10.2026): Lese- und Entscheidungsmodell wechseln nicht mehr je Dokument
        for name in ("a.pdf", "b.pdf", "c.pdf"):
            self._lege_pdf(name)
        with self._protokolliere_phasen():
            self.assertEqual(self.dienst.eine_runde(), 3)
        arten = [p[0] for p in self.phasen]
        self.assertEqual(arten, ["lesen"] * 3 + ["zweit"] * 3 + ["ablage"] * 3)
        # Phase 3 bekommt die vorab geholte Rangliste des jeweiligen Dokuments
        self.assertEqual([p[2] for p in self.phasen if p[0] == "ablage"],
                         [[("Rangliste " + n, 0.9)] for n in ("a.pdf", "b.pdf", "c.pdf")])

    def test_stapel_grenze(self):
        for name in ("a.pdf", "b.pdf", "c.pdf"):
            self._lege_pdf(name)
        with self._protokolliere_phasen(), patch.object(auto_pilot_service, "STAPEL_GROESSE", 2):
            self.assertEqual(self.dienst.eine_runde(), 3)
        self.assertEqual([p[0] for p in self.phasen],
                         ["lesen", "lesen", "zweit", "zweit", "ablage", "ablage", "lesen", "zweit", "ablage"])

    def test_stapel_veraltete_zweitmeinung_bei_neuem_ordner_neu_holen(self):
        # Messlauf 28.10.2026: Dokument 1 legt "Versicherungskasse Musterland" an, Dokument 3 sicher
        # "Bayerische Vers.kammer" - dessen Zweitmeinung stammte von vor dem ersten neuen Ordner
        for name in ("a.pdf", "b.pdf", "c.pdf"):
            self._lege_pdf(name)
        ziele = {"a.pdf": ("Versicherungskasse Musterland", True), "b.pdf": ("Bayerische Vers.kammer", True),
                 "c.pdf": ("Gentilia", False)}
        with self._protokolliere_phasen():
            def entscheide(gelesen, *a, **k):
                name = os.path.basename(gelesen["pdf_path"])
                if "rangliste" in k:
                    self.phasen.append(("ablage", name, k["rangliste"]))
                e = _entscheidung(gelesen["pdf_path"])
                e.update(zielordner=ziele[name][0], ordner_neu=ziele[name][1])
                return e
            with patch("auto_pilot.entscheide_gelesen", side_effect=entscheide):
                self.assertEqual(self.dienst.eine_runde(), 3)
        ablage = {p[1]: p[2] for p in self.phasen if p[0] == "ablage"}
        self.assertIsNotNone(ablage["a.pdf"])   # erster neuer Ordner: Zweitmeinung ist aktuell
        self.assertIsNone(ablage["b.pdf"])      # zweiter neuer Ordner: mit aktueller Liste neu fragen
        self.assertIsNotNone(ablage["c.pdf"])   # vorhandener Ordner: vorab geholte bleibt

    def test_stapel_ohne_entscheidungsmodell_keine_zweitmeinung(self):
        self._lege_pdf("a.pdf")
        with self._protokolliere_phasen():
            self.config["ki_entscheidungsmodell"] = ""
            self.assertEqual(self.dienst.eine_runde(), 1)
        self.assertEqual([p[0] for p in self.phasen], ["lesen", "ablage"])
        self.assertIsNone(self.phasen[1][2])

    def test_zweitmeinung_standardmaessig_an_wenn_der_server_das_modell_hat(self):
        # 15.11.2026 (vor v0.9.30): ohne Eintrag in settings.json gilt clef-flash:9b - aber nur mit Modell auf dem Server
        pfad = self._lege_pdf("a.pdf")
        for modelle, erwartet in (([], ["lesen", "ablage"]),                                  # Server ohne Modell: aus
                                  (["qwen3.5:9b", "clef-flash:9b"], ["lesen", "zweit", "ablage"])):
            with self.subTest(modelle=modelle):
                phasen = self._protokolliere_phasen()
                self.config.pop("ki_entscheidungsmodell")                      # kein Eintrag in settings.json
                self.dienst._naechster_versuch.pop(pfad, None)
                with phasen, patch("ollama_client.list_models", return_value=modelle):
                    self.assertEqual(self.dienst.eine_runde(), 1)
                self.assertEqual([p[0] for p in self.phasen], erwartet)

    def test_hauptthread_timeout_liefert_none_statt_zu_haengen(self):
        self.app.root.after.side_effect = lambda ms, fn: None  # Hauptthread antwortet nie
        with patch.object(auto_pilot_service, "HAUPTTHREAD_TIMEOUT", 0.01):
            self.assertIsNone(self.dienst._vom_hauptthread(lambda: 42))

    def test_start_meldet_sich_beim_waechter_an_und_stop_beendet_thread(self):
        self.config["auto_pilot_enabled"] = False
        self.dienst.start()
        self.app.monitor.add_listener.assert_called_once_with(self.dienst.on_filesystem_event)
        self.assertTrue(self.dienst._thread.is_alive())
        self.dienst.stop()
        self.assertFalse(self.dienst._thread.is_alive())

    def test_erste_runde_gleich_nach_dem_start(self):
        """Betatest 25.10.2026: vorher wartete der Dienst nach dem Start erst PRUEF_INTERVALL (60 s)."""
        gelaufen = threading.Event()
        with patch.object(auto_pilot_service, "RUHEZEIT_NACH_EREIGNIS", 0.01), \
                patch.object(auto_pilot_service, "PRUEF_INTERVALL", 3600.0), \
                patch.object(self.dienst, "eine_runde", side_effect=lambda: gelaufen.set()):
            self.dienst.start()
            try:
                self.assertTrue(gelaufen.wait(2.0))
            finally:
                self.dienst.stop()

    def test_katalog_kommt_aus_tags_json_auch_wenn_das_hauptfenster_nicht_antwortet(self):
        """Etappe 10, Schritt 1: Bisher kam der Katalog über den Hauptthread (höchstens 5 s Warten). War das
        Hauptfenster beschäftigt - oder gibt es keins (Dienstmodus) -, lief die Runde still mit leerem Katalog."""
        with open(self.tags_json, "w", encoding="utf-8") as f:
            f.write('[{"text": "Dokumentart", "is_structural": true, "children": [{"text": "Rechnung"}]},'
                    ' {"text": "Objekte & Adressen", "is_structural": true, "children": [{"text": "Musterweg 1"},'
                    ' {"text": "Musterweg 3"}]}]')
        self.app.root.after.side_effect = lambda ms, fn: None      # Hauptthread antwortet nie
        self._lege_pdf()
        gesehen = {}

        def analyse(pfad, known_tags, ordnerliste, *a, **k):
            gesehen["known_tags"] = known_tags
            return _entscheidung(pfad)

        _, b, c = self._patch_pipeline()
        with patch.object(auto_pilot_service, "HAUPTTHREAD_TIMEOUT", 0.01), _analyse(analyse), b, c:
            self.assertEqual(self.dienst.eine_runde(), 1)
        self.assertEqual(gesehen["known_tags"], ["Rechnung", "Musterweg 1", "Musterweg 3"])

    def test_ohne_lesbaren_katalog_einmal_melden_und_den_baum_fragen(self):
        os.remove(self.tags_json)
        self.app.tag_manager.get_known_tags.return_value = ["Aus dem Baum"]
        self.assertEqual(self.dienst._lies_katalog(self.master)["known_tags"], ["Aus dem Baum"])
        self.dienst._lies_katalog(self.master)
        self.app.logger.warning.assert_called_once()

    # ------------------------------------------------------------ Vorgelesenes ohne KI-Server (Etappe 16 Schritt 7b-2)
    def _vorgelesenes_pdf(self, name="Scan_0001.pdf", ordner=None, rang=(("Gentilia", 0.95),)):
        """Echtes PDF mit einer Lesung vom NAS (vorgelesen.py); Rangliste zur Ordnerliste der Sammlung."""
        import fitz
        import auto_pilot
        import vorgelesen
        from pdf_handler import PDFHandler
        pfad = os.path.join(self.posteingang, name)
        with fitz.open() as doc:
            doc.new_page().insert_text((72, 72), "Gentilia Versicherung, Beitragsrechnung")
            doc.save(pfad)
        ki = {"title": "Beitragsrechnung Haftpflichtversicherung", "tags": ["Rechnung"], "absender": "Gentilia",
              "datum": "2026-06-18"}
        liste = auto_pilot.sammle_ordnerliste(self.master) if ordner is None else ordner
        feld = vorgelesen.verpacke(ki, list(rang), "qwen3.5:9b", "clef-flash:9b",
                                   vorgelesen.ordner_kennung(liste))
        self.assertTrue(PDFHandler.schreibe_gelesen(pfad, feld))
        return pfad

    def _ohne_ki(self, erreichbar=False):
        """Jede Anfrage an die KI ließe den Test scheitern."""
        stapel = ExitStack()
        stapel.enter_context(patch("ollama_client.is_reachable", return_value=erreichbar))
        stapel.enter_context(patch("ollama_client.suggest_filing", side_effect=AssertionError("KI gefragt")))
        stapel.enter_context(patch("ollama_client.waehle_ordner", side_effect=AssertionError("KI gefragt")))
        ausfuehren = stapel.enter_context(patch("auto_pilot.fuehre_entscheidung_aus", return_value={
            "erfolg": True, "neuer_pfad": os.path.join(self.master, "Gentilia", "x.pdf"), "fehler": None}))
        return stapel, ausfuehren

    def test_server_schlaeft_vorgelesenes_wird_ohne_ki_abgelegt(self):
        pfad = self._vorgelesenes_pdf()
        stapel, ausfuehren = self._ohne_ki()
        with stapel:
            self.assertEqual(self.dienst.eine_runde(), 1)
        ausfuehren.assert_called_once()
        entscheidung = ausfuehren.call_args[0][0]
        self.assertEqual(entscheidung["pdf_path"], pfad)
        self.assertEqual(entscheidung["zielordner"], "Gentilia")

    def test_ohne_server_zaehlt_die_mitgebrachte_zweitmeinung(self):
        # Die Zweitmeinung hält einen anderen Ordner für richtig: ohne sie läge das Dokument still in „Gentilia“
        os.makedirs(os.path.join(self.master, "Stadtwerke"))
        self._vorgelesenes_pdf(rang=(("Stadtwerke", 0.97), ("Gentilia", 0.02)))
        stapel, ausfuehren = self._ohne_ki()
        with stapel:
            self.dienst.eine_runde()
        entscheidung = ausfuehren.call_args[0][0]
        self.assertFalse(entscheidung["sicher"])
        self.assertTrue(any("Stadtwerke" in p for p in entscheidung["probleme"]), entscheidung["probleme"])

    def test_server_schlaeft_ohne_lesung_bleibt_alles_wie_bisher(self):
        # Eltern ohne NAS: nichts darf sich ändern - die Post wartet auf den Server
        self._lege_pdf()
        stapel, ausfuehren = self._ohne_ki()
        with stapel:
            self.assertEqual(self.dienst.eine_runde(), 0)
        ausfuehren.assert_not_called()

    def test_ohne_lesung_wird_nicht_jede_runde_neu_gelesen(self):
        # Der Server schläft oft Stunden: ein (kaputtes) PDF ohne Lesung nur einmal ansehen, bis es sich ändert
        pfad = self._lege_pdf()
        stapel, _ausfuehren = self._ohne_ki()
        with stapel, patch("auto_pilot_service.PDFHandler.lies_gelesen", return_value="") as lies:
            self.dienst.eine_runde()
            self.dienst.eine_runde()
            self.assertEqual(lies.call_count, 1)
            with open(pfad, "ab") as f:
                f.write(b" geaendert")
            os.utime(pfad, (time.time(), time.time() - 10))
            self.dienst.eine_runde()
            self.assertEqual(lies.call_count, 2)

    def test_rangliste_zu_anderer_ordnerliste_wartet_auf_den_server(self):
        self._vorgelesenes_pdf(ordner=["Gentilia", "Stadtwerke"])
        stapel, ausfuehren = self._ohne_ki()
        with stapel:
            self.assertEqual(self.dienst.eine_runde(), 0)
        ausfuehren.assert_not_called()

    def test_server_ohne_grafikkarte_vorgelesenes_ohne_ki(self):
        self._vorgelesenes_pdf()
        stapel, ausfuehren = self._ohne_ki(erreichbar=True)
        with stapel, patch("ollama_client.gpu_status", return_value=("cpu", "0 GB im Grafikspeicher")):
            self.assertEqual(self.dienst.eine_runde(), 1)
        ausfuehren.assert_called_once()

    def test_gemischt_vorgelesenes_geht_der_rest_wartet(self):
        self._vorgelesenes_pdf()
        ohne = self._lege_pdf("ohne_lesung.pdf")
        stapel, ausfuehren = self._ohne_ki()
        with stapel:
            self.assertEqual(self.dienst.eine_runde(), 1)
        self.assertEqual(len(ausfuehren.call_args_list), 1)
        self.assertNotEqual(ausfuehren.call_args[0][0]["pdf_path"], ohne)


class TestFolderMonitorListener(unittest.TestCase):
    def test_dispatch_ruft_callback_und_zuhoerer_auf_fehler_stoppen_nicht(self):
        from folder_monitor import FolderMonitor
        haupt = MagicMock()
        zuhoerer = MagicMock()
        monitor = FolderMonitor(haupt)
        monitor.add_listener(lambda: 1 / 0)
        monitor.add_listener(zuhoerer)
        monitor.add_listener(zuhoerer)  # doppelt anmelden -> einmal aufrufen
        monitor._dispatch()
        haupt.assert_called_once()
        zuhoerer.assert_called_once()
        monitor.remove_listener(zuhoerer)
        monitor._dispatch()
        zuhoerer.assert_called_once()


if __name__ == "__main__":
    unittest.main()


class TestPlatzhalterImDienst(unittest.TestCase):
    """Etappe 17 Schritt 1b Punkt 4: Vollautomatik, Ablage-Vorschau und „Begleitet erfassen“ reichen das
    Platzhalter-Datum aus den Einstellungen an die Entscheidung weiter (Musterdatum)."""

    def test_wert_aus_den_einstellungen(self):
        dienst = AutoPilotService.__new__(AutoPilotService)
        dienst.app = MagicMock()
        dienst.app.config.get.side_effect = lambda k, d=None: "1950-01-01" if k == "platzhalter_datum" else d
        self.assertEqual(dienst._platzhalter(), "1950-01-01")
        dienst.app.config.get.side_effect = None
        dienst.app.config.get.return_value = MagicMock()             # kein Text: aus
        self.assertEqual(dienst._platzhalter(), "")

    def test_alle_wege_reichen_ihn_durch(self):
        import inspect
        from tools.auto_filer import AutoFilerPreviewWindow
        from tools.begleitet_erfassen import BegleitetFenster
        quelle = inspect.getsource(AutoPilotService)
        self.assertEqual(quelle.count("platzhalter=self._platzhalter()"), 2)      # Phase 2 (Zweitmeinung) und 3
        self.assertIn("platzhalter=platzhalter)", inspect.getsource(AutoFilerPreviewWindow))
        self.assertIn("platzhalter=self.app.config.get(auto_pilot.EINSTELLUNG_PLATZHALTER",
                      inspect.getsource(BegleitetFenster._regeln))
