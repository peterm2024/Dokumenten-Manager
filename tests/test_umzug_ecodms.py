"""Tests für umzug_ecodms.py (Etappe 17 Schritt 5, 06.12.2026): Der Umzug übernimmt nur, was der Nutzer in ecoDMS
selbst entschieden hat - Dokumentenart als Tag, Status, Bemerkung als Titelzusatz - und überschreibt nichts, was
in KID schon gesetzt ist."""
import os
import tempfile
import unittest

import umzug_ecodms as u

EXPORT = """<?xml version='1.0' encoding='UTF-8'?>
<documents user='x'>
 <document docid='1'>
  <classifyInfos>
   <classifyInfo id='1' trashed='false'>
    <Version><revision>1</revision><hauptordner>M</hauptordner><ordner>Alt</ordner><dokumentenart>Info</dokumentenart>
     <status>n.a.</status><bemerkung>alt</bemerkung><datum>2020-01-01</datum></Version>
    <Version><revision>2</revision><hauptordner>M</hauptordner><ordner>Muster &amp; Partner</ordner>
     <dokumentenart>Rechnung</dokumentenart><status>Erledigt</status><bemerkung>Schrank &quot;Eiche&quot;</bemerkung>
     <datum>2020-01-02</datum>
     <></>
    </Version>
   </classifyInfo>
  </classifyInfos>
 </document>
 <document docid='2'>
  <classifyInfos>
   <classifyInfo id='2' trashed='true'>
    <Version><hauptordner>A</hauptordner><ordner>Weg</ordner><dokumentenart>Info</dokumentenart><status>n.a.</status>
     <bemerkung></bemerkung><datum></datum></Version>
   </classifyInfo>
  </classifyInfos>
 </document>
 <document docid='3'>
  <classifyInfos>
   <classifyInfo id='3' trashed='true'>
    <Version><hauptordner>B</hauptordner><ordner>Gelöscht</ordner><dokumentenart>Info</dokumentenart>
     <status>n.a.</status><bemerkung></bemerkung><datum></datum></Version>
   </classifyInfo>
   <classifyInfo id='4' trashed='false'>
    <Version><hauptordner>B</hauptordner><ordner>Aktiv</ordner><dokumentenart>Vertrag</dokumentenart>
     <status>n.a.</status><bemerkung></bemerkung><datum></datum></Version>
   </classifyInfo>
  </classifyInfos>
 </document>
 <document docid='5'>
  <classifyInfos>
   <classifyInfo id='5' trashed='false'>
    <Version><hauptordner>V</hauptordner><ordner>Neu</ordner><revision>1.10</revision>
     <dokumentenart>Vertrag</dokumentenart><status>eingereicht</status><bemerkung>neu</bemerkung><datum></datum></Version>
    <Version><hauptordner>V</hauptordner><ordner>Mitte</ordner><revision>1.9</revision>
     <dokumentenart>Rechnung</dokumentenart><status>Offen</status><bemerkung></bemerkung><datum></datum></Version>
    <Version><hauptordner>- in arbeit -</hauptordner><ordner>x</ordner><revision>1.0</revision>
     <dokumentenart>in arbeit...</dokumentenart><status>n.a.</status><bemerkung></bemerkung><datum></datum></Version>
   </classifyInfo>
  </classifyInfos>
 </document>
</documents>
"""


def eintrag(art="", status="n.a.", bemerkung="", hauptordner="M", geloescht=False):
    return {"hauptordner": hauptordner, "ordner": "x", "dokumentenart": art, "status": status,
            "bemerkung": bemerkung, "datum": "", "geloescht": geloescht}


def dokument(docid, tags=(), status="", titel="Rechnung Musterfirma", lage="abgelegt"):
    return {"rel": f"Ordner/{docid}.pdf", "docid": docid, "lage": lage, "tags": list(tags), "status": status,
            "titel": titel}


class TestExportLesen(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        ordner = os.path.join(self.tmp.name, "entpackt", "unten")
        os.makedirs(ordner)
        with open(os.path.join(ordner, "export.xml"), "w", encoding="utf-8") as f:
            f.write(EXPORT)
        self.export = u.lies_export(os.path.join(self.tmp.name, "entpackt"))     # Ordner: sucht export.xml

    def test_letzte_version_mit_entitaeten(self):
        e = self.export[1]
        self.assertEqual(e["dokumentenart"], "Rechnung")
        self.assertEqual(e["status"], "Erledigt")
        self.assertEqual(e["ordner"], "Muster & Partner")
        self.assertEqual(e["bemerkung"], 'Schrank "Eiche"')
        self.assertFalse(e["geloescht"])

    def test_neueste_version_auch_wenn_sie_oben_steht(self):
        # ecoDMS schreibt die Versionen mal auf-, mal absteigend; „1.10“ ist neuer als „1.9“ (FALLSTRICKE #163)
        e = self.export[5]
        self.assertEqual((e["dokumentenart"], e["status"], e["ordner"]), ("Vertrag", "eingereicht", "Neu"))

    def test_geloescht_nur_wenn_alle_klassifizierungen_im_papierkorb(self):
        self.assertTrue(self.export[2]["geloescht"])
        self.assertFalse(self.export[3]["geloescht"])
        self.assertEqual(self.export[3]["dokumentenart"], "Vertrag")     # die aktive, nicht die gelöschte


class TestRegeln(unittest.TestCase):
    def test_tag_aus_dokumentenart(self):
        self.assertEqual(u.tag_fuer_art("Rechnung"), ("Rechnung", ""))
        self.assertEqual(u.tag_fuer_art("Beleg / Quittung"), ("Beleg", "Quittung"))
        self.assertEqual(u.tag_fuer_art("Auftrag / Bestellung"), ("Bestellung", "Auftrag"))
        for ohne in ("Info", "tbd", "nicht zugeordnet", "in arbeit...", "in arbeit…", ""):
            self.assertEqual(u.tag_fuer_art(ohne), ("", ""), ohne)

    def test_status(self):
        self.assertEqual(u.status_fuer(eintrag(status="erledigt")), "Erledigt")       # Schreibweise der Startliste
        self.assertEqual(u.status_fuer(eintrag(status="in arbeit")), "In Arbeit")
        self.assertEqual(u.status_fuer(eintrag(status="eingereicht")), "eingereicht")   # neuer Wert bleibt, wie er ist
        self.assertEqual(u.status_fuer(eintrag(art="in arbeit...", status="Einreichen")), "Einreichen")

    def test_markierungen_in_arbeit_bringen_keinen_status(self):
        # Peter 06.12.2026: nur das Statusfeld zählt (in ecoDMS sind nur 3 Dokumente wirklich in Arbeit)
        self.assertEqual(u.status_fuer(eintrag(art="in arbeit...")), "")
        self.assertEqual(u.status_fuer(eintrag(art="Rechnung", hauptordner="- in arbeit -")), "")

    def test_titel(self):
        titel = "Rechnung Musterapotheke"
        self.assertEqual(u.titel_mit_bemerkung(titel, "Hustensaft 100ml"),
                         ("Rechnung Musterapotheke – Hustensaft 100ml", "angehängt"))
        self.assertEqual(u.titel_mit_bemerkung("Kontoauszug Musterbank", "Kontoauszug 11/2020")[1], "sagt dasselbe")
        self.assertEqual(u.titel_mit_bemerkung(titel, "Information"), (titel, "nichtssagend"))
        self.assertEqual(u.titel_mit_bemerkung(titel, ""), (titel, "ohne Bemerkung"))
        self.assertEqual(u.titel_mit_bemerkung("", "Hustensaft"), ("Hustensaft", "angehängt"))

    def test_titel_bereinigt_und_gekuerzt(self):
        neu, _ = u.titel_mit_bemerkung("Gutschrift", "Ertrag MUSTER INC. Registered Shares DL -,01 Depot 1234567")
        self.assertEqual(neu, "Gutschrift – Ertrag MUSTER INC")
        self.assertEqual(u.bereinige_bemerkung("Vertrag Nr. 12345678 Strom"), "Vertrag Nr. Strom")   # Kontonummern
        neu, _ = u.titel_mit_bemerkung("Rechnung", "Akku Staubsauger mit zwei Aufsätzen und Ladestation, 2 Ah, grün")
        anhang = neu.split(u.TITEL_TRENNER, 1)[1]
        self.assertLessEqual(len(anhang), u.MAX_ANHANG + 1)
        self.assertTrue(anhang.endswith("…"))


class TestPlan(unittest.TestCase):
    def test_vorhandenes_bleibt(self):
        export = {1: eintrag(art="Rechnung", status="Erledigt", bemerkung="Schrank")}
        plan = u.plane(export, [dokument(1, tags=["Möbel"], status="Bezahlen")], {})
        p = plan[0]
        self.assertEqual(p["tags"], ["Möbel", "Rechnung"])          # dazu, nicht ersetzt
        self.assertIsNone(p["status"])                               # KID-Status bleibt
        self.assertEqual(p["titel"], "Rechnung Musterfirma – Schrank")

    def test_oberkategorien_und_keine_aenderung(self):
        export = {1: eintrag(art="Bescheid"), 2: eintrag(art="Rechnung")}
        plan = u.plane(export, [dokument(1), dokument(2, tags=["rechnung"])], {"bescheid": ["Amt"]})
        self.assertEqual(plan[0]["tags"], ["Amt", "Bescheid"])
        self.assertIsNone(plan[1]["tags"])                           # schon da (Groß/klein egal)
        self.assertIsNone(plan[1]["status"])

    def test_nur_dokumente_aus_dem_export(self):
        plan = u.plane({1: eintrag(art="Rechnung", geloescht=True)}, [dokument(1), dokument(9)], {})
        self.assertEqual([p["docid"] for p in plan], [1])
        self.assertTrue(plan[0]["geloescht"])

    def test_fehlende_katalog_eintraege(self):
        knoten = u.tag_katalog.bereinige([{"text": "Dokumentart", "is_structural": True,
                                           "children": [{"text": "Rechnung"}]}])
        export = {1: eintrag(art="Rechnung"), 2: eintrag(art="Beleg / Quittung"), 3: eintrag(art="Beleg / Quittung"),
                  4: eintrag(art="Urkunde", geloescht=True)}
        self.assertEqual(u.fehlende_katalog_eintraege(export, knoten), [("Beleg", "Quittung")])

    def test_synonym_im_katalog_wird_ziel_tag(self):
        plan = u.plane({1: eintrag(art="Beleg / Quittung")}, [dokument(1)], {}, {"beleg": "Kassenbon"})
        self.assertEqual(plan[0]["tags"], ["Kassenbon"])

    def test_katalog_ergaenzt(self):
        roh = [{"text": "Wohnen", "is_structural": True, "children": [{"text": "Quittung", "children": []}]}]
        neu = u.katalog_ergaenzt(roh, [("Beleg", "Quittung"), ("Urkunde", "")])
        self.assertEqual(len(roh), 1)                                           # Original unverändert
        self.assertEqual(neu[0]["text"], "Dokumentart")
        self.assertTrue(neu[0]["is_structural"])
        self.assertEqual([k["text"] for k in neu[0]["children"]], ["Beleg", "Urkunde"])
        self.assertEqual(neu[0]["children"][0]["children"], [])                # „Quittung“ gibt es schon
        neu2 = u.katalog_ergaenzt(neu, [("Antrag", "Gesuch")])
        self.assertEqual(len(neu2), 2)                                          # vorhandene Kategorie genutzt
        self.assertEqual(neu2[0]["children"][-1]["children"][0], {"text": "Gesuch", "children": [], "is_synonym": True})

    def test_lage(self):
        self.assertEqual(u.lage_von(os.path.join("0_Unsicher", "Datum", "a.pdf")), "unsicher")
        self.assertEqual(u.lage_von("0_Posteingang/a.pdf"), "Posteingang")
        self.assertEqual(u.lage_von(os.path.join("Musterbank", "a.pdf")), "abgelegt")


def export_xml(dokumente):
    """dokumente = {docid: (hauptordner, dokumentenart, status, bemerkung, gelöscht)}"""
    teile = ["<?xml version='1.0' encoding='UTF-8'?>\n<documents user='x'>"]
    for docid, (haupt, art, status, bem, weg) in dokumente.items():
        teile.append(f"<document docid='{docid}'><classifyInfos><classifyInfo id='{docid}' "
                     f"trashed='{'true' if weg else 'false'}'><Version><hauptordner>{haupt}</hauptordner>"
                     f"<ordner>x</ordner><dokumentenart>{art}</dokumentenart><status>{status}</status>"
                     f"<bemerkung>{bem}</bemerkung><datum>2024-01-01</datum></Version></classifyInfo>"
                     f"</classifyInfos></document>")
    return "\n".join(teile + ["</documents>"])


class TestAnwenden(unittest.TestCase):
    """Echte kleine PDFs in einer Temp-Sammlung."""

    def setUp(self):
        import fitz
        from pdf_handler import PDFHandler
        self.PDF = PDFHandler
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.master = os.path.join(self.tmp.name, "Sammlung")
        self.pdfs = {1: os.path.join(self.master, "Musterbank", "a_ecodms_docid_1.pdf"),
                     2: os.path.join(self.master, "Weg", "c_ecodms_docid_2.pdf"),
                     3: os.path.join(self.master, "0_Unsicher", "Datum", "b_ecodms_docid_3.pdf"),
                     4: os.path.join(self.master, "Musterbank", "d_ecodms_docid_4.pdf")}
        for docid, pfad in self.pdfs.items():
            os.makedirs(os.path.dirname(pfad), exist_ok=True)
            with fitz.open() as doc:
                doc.new_page()
                doc.save(pfad)
            felder = {"title": "Rechnung Musterfirma"}
            if docid == 4:
                felder["KID_Status"] = "Bezahlen"
            self.assertTrue(PDFHandler.write_custom_metadata(pfad, felder, still=True))
        self.export = os.path.join(self.tmp.name, "export.xml")
        with open(self.export, "w", encoding="utf-8") as f:
            f.write(export_xml({1: ("M", "Rechnung", "Erledigt", "Schrank Eiche", False),
                                2: ("W", "Rechnung", "n.a.", "", True),
                                3: ("B", "Beleg / Quittung", "n.a.", "", False),
                                4: ("M", "in arbeit...", "n.a.", "", False)}))

    def lauf(self, *zusatz):
        import contextlib
        import io
        with contextlib.redirect_stdout(io.StringIO()) as aus:
            code = u.main(["anwenden", self.export, self.master, *zusatz])
        return code, aus.getvalue()

    def meta(self, docid):
        return self.PDF.get_metadata(self.pdfs[docid])

    def test_ohne_ja_wird_nichts_geschrieben(self):
        code, _ = self.lauf()
        self.assertEqual(code, 0)
        self.assertEqual(self.meta(1)["keywords"], "")
        self.assertTrue(os.path.exists(self.pdfs[2]))
        self.assertFalse(os.path.exists(u.app_paths.tags_path(self.master)))

    def test_anwenden(self):
        code, aus = self.lauf("--ja")
        self.assertEqual(code, 0, aus)
        m1 = self.meta(1)
        self.assertEqual(m1["keywords"], "Rechnung")
        self.assertEqual(m1["KID_Status"], "Erledigt")
        self.assertEqual(m1["title"], "Rechnung Musterfirma – Schrank Eiche")
        m3 = self.meta(3)                                                 # unsicher: bekommt es trotzdem
        self.assertEqual(m3["keywords"], "Beleg")
        self.assertEqual(m3["KID_Status"], "")
        self.assertEqual(self.meta(4)["KID_Status"], "Bezahlen")         # vorhandener Status bleibt
        self.assertFalse(os.path.exists(self.pdfs[2]))                   # in ecoDMS gelöscht -> Papierkorb
        im_korb = os.path.join(u.app_paths.trash_dir(self.master), "c_ecodms_docid_2.pdf")
        self.assertTrue(os.path.exists(im_korb))
        self.assertEqual(os.path.normcase(os.path.abspath(u.papierkorb_herkunft.zielordner(self.master, im_korb))),
                         os.path.normcase(os.path.abspath(os.path.join(self.master, "Weg"))))
        knoten = u.tag_katalog.lade(u.app_paths.tags_path(self.master))
        self.assertIn("Beleg", u.tag_katalog.tags_in_kategorie(knoten, "Dokumentart"))
        self.assertEqual(u.tag_katalog.synonyme(knoten).get("quittung"), "Beleg")
        self.assertIn("Geschrieben: 2 PDFs, in den Papierkorb: 1, Fehler: 0", aus)      # Nr. 4 ändert sich nicht

    def test_rechte_sperre_wird_angehaengt_original_bleibt_vorne(self):
        """Seit 08.12.2026 (FALLSTRICKE #167): nur Besitzer-Passwort (lesbar, Ändern verboten) - die Felder kommen
        inkrementell dazu, die Originaldatei steht Byte für Byte vorne."""
        import fitz
        with fitz.open() as doc:
            doc.new_page()
            doc.save(self.pdfs[1], encryption=fitz.PDF_ENCRYPT_AES_256, owner_pw="x",
                     permissions=fitz.PDF_PERM_PRINT | fitz.PDF_PERM_COPY)
        with open(self.pdfs[1], "rb") as f:
            vorher = f.read()
        code, aus = self.lauf("--ja")
        self.assertEqual(code, 0, aus)
        self.assertIn("Geschrieben: 2 PDFs, in den Papierkorb: 1, Fehler: 0", aus)
        self.assertNotIn("geschützt, bleibt unverändert", aus)
        with open(self.pdfs[1], "rb") as f:
            self.assertEqual(f.read()[:len(vorher)], vorher)
        self.assertEqual(self.meta(1)["title"], "Schrank Eiche")      # neues PDF ohne KID-Titel: nur die Bemerkung

    def test_zweiter_lauf_aendert_nichts(self):
        self.lauf("--ja")
        code, aus = self.lauf("--ja")
        self.assertEqual(code, 0)
        self.assertIn("Katalog: 0 Tags ergänzt", aus)
        self.assertIn("Geschrieben: 0 PDFs, in den Papierkorb: 0, Fehler: 0", aus)
        self.assertEqual(self.meta(1)["title"], "Rechnung Musterfirma – Schrank Eiche")


if __name__ == "__main__":
    unittest.main()
