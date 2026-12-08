"""
Umzug von ecoDMS (Etappe 17 Schritt 5, KONZEPT_UMZUG_ECODMS, 06.12.2026): Was der Nutzer in ecoDMS selbst
entschieden hat, kommt in die KID-Sammlung mit - Dokumentenart als Tag, Status, Bemerkung als Titelzusatz.
Ordnung und Datum macht KID selbst (die ecoDMS-Ordner sind fast nur Absender und decken sich mit KIDs Ordnern).

Grundlage ist der ecoDMS-Export (`export.xml`, je Dokument Hauptordner, Ordner, Dokumentenart, Status, Bemerkung).
Die Verbindung zu einem Dokument der Sammlung ist die ecoDMS-Nummer im Originalnamen (`ecodms_docid_<n>`).

Regeln (Peter 06.12.2026):
- Tag: der Name der Dokumentenart; kein Tag für zu allgemeine Arten und „in arbeit…“; „Beleg / Quittung“ wird
  „Beleg“, „Auftrag / Bestellung“ wird „Bestellung“ (das andere Wort als Synonym im Katalog). Vorhandene Tags
  bleiben, Oberkategorien kommen wie beim Doppelklick im Tag-Baum dazu, fehlende Tags kommen in den Katalog unter
  „Dokumentart“.
- Status: nur das ecoDMS-Statusfeld (n.a. = keiner). Die Dokumentenart „in arbeit…“ und der Hauptordner
  „- in arbeit -“ bringen keinen Status - in ecoDMS ist nur ein Bruchteil davon wirklich in Arbeit. Ein Status, den
  das Dokument in KID schon hat, bleibt.
- Titel: KID-Titel bleibt; die Bemerkung kommt mit „ – “ dahinter, wenn sie etwas Neues sagt (höchstens ein Drittel
  ihrer Wörter steht schon im Titel), bereinigt und gekürzt.

- In ecoDMS gelöscht: kommt in KIDs Papierkorb (mit Herkunft, lässt sich in KID wiederherstellen).
- Auch unsicher Abgelegte bekommen Tags, Status und Titel - es sind die eigenen Entscheidungen des Nutzers, nicht
  die der KI (Peter 06.12.2026).

    python umzug_ecodms.py probe <export.xml oder Ordner darüber> <Sammlung> [--bericht=<datei.csv>]
    python umzug_ecodms.py anwenden <export.xml oder Ordner darüber> <Sammlung> [--ja] [--bericht=<datei.csv>]

`probe` schreibt nichts in die Sammlung und zeigt nur Zahlen; der Bericht (je Dokument, mit echten Titeln) ist
privat und gehört nicht ins Repo. `anwenden` zeigt ohne `--ja` dasselbe wie `probe`; mit `--ja` belegt es die
Sammlung (läuft KID darauf, bricht es ab), ergänzt den Tag-Katalog (vorher `tags.json.bak`), schreibt je PDF Tags,
Status und Titel in einem Zug über `pdf_handler` (geschützte PDFs bleiben unverändert und werden gezählt) und
legt in ecoDMS Gelöschtes in den Papierkorb. Ein zweiter Lauf ändert nichts mehr. Direkt nach dem Nachtlauf
ausführen, bevor Titel von Hand geändert werden.
"""
import copy
import csv
import html
import json
import os
import re
import sys

HIER = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HIER, "src"))
import app_paths  # noqa: E402
import dokumentstatus  # noqa: E402
import einzelstart  # noqa: E402
import ordner_tags  # noqa: E402
import papierkorb_herkunft  # noqa: E402
import sicher_speichern  # noqa: E402
import tag_katalog  # noqa: E402
from ordner_finden import POSTEINGANG_ORDNER, UNSICHER_ORDNER  # noqa: E402

FELDER = ("hauptordner", "ordner", "dokumentenart", "status", "bemerkung", "datum")
DOCID = re.compile(r"ecodms_docid_(\d+)")

# ---------- Dokumentenart -> Tag ----------
ARTEN_OHNE_TAG = {"info", "tbd", "nicht zugeordnet", "in arbeit"}
# Art -> (Tag, Synonym im Katalog)
ARTEN_UMBENANNT = {"beleg quittung": ("Beleg", "Quittung"), "auftrag bestellung": ("Bestellung", "Auftrag")}
KATALOG_KATEGORIE = "Dokumentart"

# ---------- Status ----------
STATUS_KEINER = {"", "n.a.", "n.a", "na"}

# ---------- Titel ----------
FUELLWOERTER = {"und", "zur", "zum", "der", "die", "das", "den", "dem", "des", "für", "von", "mit", "vom", "bis",
                "per", "auf", "aus", "bei", "über", "ein", "eine"}
NICHTSSAGEND = {"information", "info", "au", "brief", "schreiben", "sonstiges", "unterlagen", "dokument", "scan",
                "rechnung", "mitteilung"}
WERTPAPIER_REST = [r"\bregistered shares\b.*$", r"\bvink\.?\s*namens-aktien\b.*$", r"\bo\.\s?n\.", r"\bDL[ -]*-?,\d+",
                   r"\bdepot\s+\d+"]
MAX_ANHANG = 45
TITEL_TRENNER = " – "


# ---------- Export lesen ----------

def finde_export(pfad):
    """Pfad zur export.xml: die Datei selbst oder die erste darunter."""
    if os.path.isfile(pfad):
        return pfad
    for wurzel, _, dateien in os.walk(pfad):
        if "export.xml" in dateien:
            return os.path.join(wurzel, "export.xml")
    raise FileNotFoundError("Keine export.xml unter dem angegebenen Pfad")


def _feld(version, name):
    m = re.search(rf"<{name}>(.*?)</{name}>", version, re.S)
    return html.unescape(m.group(1)).strip() if m else ""


def _revision(version):
    """„1.10“ -> (1, 10): als Zahlen vergleichen, sonst käme 1.9 nach 1.10. Ohne lesbare Revision ()."""
    try:
        return tuple(int(x) for x in _feld(version, "revision").split("."))
    except ValueError:
        return ()


def lies_export(pfad):
    """{docid: {hauptordner, ordner, dokumentenart, status, bemerkung, datum, geloescht}}.

    ecoDMS schreibt kein sauberes XML (leere Elemente `<></>`), darum per Muster wie in den Trockenlauf-Skripten.
    Maßgeblich ist die neueste Version (höchste Revision „1.0“, „1.1“ … „1.10“, bei Gleichstand die jüngste
    „letzte-änderung“) der ersten nicht gelöschten Klassifizierung - NICHT die letzte in der Datei: bei 599 von
    2.038 Dokumenten stehen die Versionen absteigend, die letzte ist dort die erste Klassifizierung nach dem Scannen
    (FALLSTRICKE #163). Gelöscht ist ein Dokument, wenn alle Klassifizierungen im Papierkorb liegen. Entitäten wie
    `&amp;` werden zurückgewandelt."""
    with open(finde_export(pfad), encoding="utf-8", errors="replace") as f:
        text = f.read()
    ergebnis = {}
    for docid, inhalt in re.findall(r"<document docid='(\d+)'>(.*?)</document>", text, re.S):
        infos = re.findall(r"<classifyInfo [^>]*trashed='(\w+)'[^>]*>(.*?)</classifyInfo>", inhalt, re.S)
        if not infos:
            continue
        geloescht = [t.lower() in ("true", "1") for t, _ in infos]
        aktiv = [ci for (_, ci), weg in zip(infos, geloescht) if not weg] or [infos[0][1]]
        versionen = re.findall(r"<Version>(.*?)</Version>", aktiv[0], re.S)
        if not versionen:
            continue
        neueste = max(versionen, key=lambda v: (_revision(v), _feld(v, "letzte-änderung")))
        eintrag = {feld: _feld(neueste, feld) for feld in FELDER}
        eintrag["geloescht"] = all(geloescht)
        ergebnis[int(docid)] = eintrag
    return ergebnis


def _norm(text):
    return " ".join(re.sub(r"[^\wäöüß]+", " ", (text or "").lower().replace("…", " ")).split())


# ---------- Regeln ----------

def tag_fuer_art(art):
    """(Tag, Synonym) für eine Dokumentenart; ("", "") = kein Tag."""
    n = _norm(art)
    if not n or n in ARTEN_OHNE_TAG:
        return "", ""
    if n in ARTEN_UMBENANNT:
        return ARTEN_UMBENANNT[n]
    return " ".join(art.split()), ""


def status_fuer(e):
    """Status aus dem ecoDMS-Statusfeld ("" = keiner), in der Schreibweise von KIDs Startliste."""
    if e["status"].strip().lower() not in STATUS_KEINER:
        return dokumentstatus.bereinige(e["status"], dokumentstatus.STARTLISTE)
    return ""


def bereinige_bemerkung(bem):
    """Bemerkung aufräumen: Wertpapier-Kennungen, lange Nummern (Konten, Depots), Leerraum."""
    b = bem
    for muster in WERTPAPIER_REST:
        b = re.sub(muster, "", b, flags=re.I)
    b = re.sub(r"\b\d{6,}\b", "", b)
    return re.sub(r"\s+", " ", b).strip(" .,;:-")


def _woerter(text):
    return [w for w in re.findall(r"[\wäöüß][\wäöüß./-]*", text.lower()) if len(w) >= 3 and w not in FUELLWOERTER]


def _schon_drin(wort, titel_woerter):
    """Wort steht im Titel - auch als Teil eines Wortes oder mit gleichem Anfang (ab 6 Zeichen)."""
    return any(wort in k or k in wort or (len(wort) >= 6 and len(k) >= 6 and wort[:6] == k[:6])
               for k in titel_woerter)


def _kuerze(text):
    if len(text) <= MAX_ANHANG:
        return text
    return text[:MAX_ANHANG].rsplit(" ", 1)[0].rstrip(" ,;:-") + "…"


def titel_mit_bemerkung(titel, bem):
    """(neuer Titel, Regel) - Regel: ohne Bemerkung, nichtssagend, sagt dasselbe, angehängt."""
    b = bereinige_bemerkung(bem or "")
    bw = _woerter(b)
    if not bw:
        return titel, "ohne Bemerkung"
    if len(bw) == 1 and (bw[0] in NICHTSSAGEND or len(b) <= 3):
        return titel, "nichtssagend"
    tw = _woerter(titel)
    if sum(1 for w in bw if _schon_drin(w, tw)) / len(bw) >= 1 / 3:
        return titel, "sagt dasselbe"
    return (f"{titel}{TITEL_TRENNER}{_kuerze(b)}" if titel.strip() else _kuerze(b)), "angehängt"


def plane(export, dokumente, eltern, synonyme=None):
    """
    Was `anwenden` schreiben würde. `dokumente` = [{rel, docid, lage, tags, status, titel}] aus der Sammlung,
    `eltern` = tag_katalog.tag_parents, `synonyme` = tag_katalog.synonyme (ist das Tag im Katalog ein Synonym, kommt
    sein Ziel-Tag). :return: [{rel, docid, lage, tags (vollständig) oder None, status oder None, titel oder None,
    titel_regel, status_alt}] - je Dokument mit ecoDMS-Eintrag, auch ohne Änderung.
    """
    plan = []
    for d in dokumente:
        e = export.get(d["docid"])
        if e is None:
            continue
        tag, _ = tag_fuer_art(e["dokumentenart"])
        tag = (synonyme or {}).get(tag.casefold(), tag)
        tags_neu, geaendert = ordner_tags.ergaenzt(d["tags"], ordner_tags.mit_oberkategorien([tag], eltern)
                                                   if tag else [])
        status = status_fuer(e)
        titel, regel = titel_mit_bemerkung(d["titel"], e["bemerkung"])
        plan.append({"rel": d["rel"], "docid": d["docid"], "lage": d["lage"], "geloescht": e["geloescht"],
                     "tags": tags_neu if geaendert else None, "tag": tag,
                     "status": status if status and not d["status"] else None,
                     "status_ecodms": status, "status_alt": d["status"],
                     "titel": titel if titel != d["titel"] else None, "titel_regel": regel})
    return plan


def fehlende_katalog_eintraege(export, knoten):
    """[(Tag, Synonym)] für Dokumentenarten, deren Tag der Katalog noch nicht kennt - weder als Tag noch als Synonym
    (Groß/klein egal)."""
    bekannt = {t.casefold() for t in tag_katalog.bekannte_tags(knoten)} | set(tag_katalog.synonyme(knoten))
    fehlend, gesehen = [], set()
    for e in export.values():
        tag, synonym = tag_fuer_art(e["dokumentenart"])
        if tag and not e["geloescht"] and tag.casefold() not in bekannt and tag.casefold() not in gesehen:
            gesehen.add(tag.casefold())
            fehlend.append((tag, synonym))
    return fehlend


def katalog_ergaenzt(roh, fehlend):
    """Katalog (Liste aus tags.json, unverändert gelassen) samt den fehlenden Tags unter der grauen Kategorie
    „Dokumentart“ (oben angelegt, falls es sie nicht gibt); ein Synonym nur, wenn sein Name noch nirgends vorkommt."""
    neu = copy.deepcopy(roh)
    knoten = tag_katalog.bereinige(neu)
    vorhanden = ({t.casefold() for t in tag_katalog.bekannte_tags(knoten)} | set(tag_katalog.synonyme(knoten))
                 | {k.casefold() for k in tag_katalog.kategorien(knoten)})
    kategorie = next((k for k in neu if isinstance(k, dict) and k.get("is_structural")
                      and str(k.get("text", "")).casefold() == KATALOG_KATEGORIE.casefold()), None)
    if kategorie is None:
        kategorie = {"text": KATALOG_KATEGORIE, "children": [], "is_structural": True}
        neu.insert(0, kategorie)
    kinder = kategorie.setdefault("children", [])
    for tag, synonym in fehlend:
        eintrag = {"text": tag, "children": []}
        if synonym and synonym.casefold() not in vorhanden:
            eintrag["children"].append({"text": synonym, "children": [], "is_synonym": True})
        kinder.append(eintrag)
    return neu


# ---------- Sammlung lesen ----------

def lage_von(rel):
    oben = rel.replace("\\", "/").split("/", 1)[0]
    return {POSTEINGANG_ORDNER: "Posteingang", UNSICHER_ORDNER: "unsicher"}.get(oben, "abgelegt")


def lies_sammlung(master):
    """[{rel, docid, lage, tags, status, titel}] je PDF mit ecoDMS-Nummer; dazu die Zahl der PDFs ohne Nummer."""
    from pdf_handler import PDFHandler
    dokumente, ohne = [], 0
    for wurzel, _, dateien in app_paths.begehe(master):
        for name in dateien:
            if not name.lower().endswith(".pdf"):
                continue
            pfad = os.path.join(wurzel, name)
            meta = PDFHandler.get_metadata(pfad) or {}
            m = DOCID.search(meta.get("KID_Originalname") or "") or DOCID.search(name)
            if not m:
                ohne += 1
                continue
            rel = os.path.relpath(pfad, master)
            tags = [t.strip() for t in (meta.get("keywords") or "").replace(";", ",").split(",") if t.strip()]
            dokumente.append({"rel": rel, "docid": int(m.group(1)), "lage": lage_von(rel), "tags": tags,
                              "status": meta.get("KID_Status") or "", "titel": meta.get("title") or ""})
    return dokumente, ohne


# ---------- Befehle ----------

def _zaehle(werte):
    z = {}
    for w in werte:
        z[w] = z.get(w, 0) + 1
    return sorted(z.items(), key=lambda x: (-x[1], str(x[0])))


def _lies_katalog_roh(master):
    """Katalog der Sammlung als Liste wie in tags.json; ohne lesbare Datei das Standardgerüst."""
    for pfad in (app_paths.tags_path(master), os.path.join(HIER, "tags_default.json")):
        try:
            with open(pfad, encoding="utf-8") as f:
                daten = json.load(f)
        except (OSError, ValueError):
            continue
        if isinstance(daten, list):
            return daten
    return []


def _vorbereiten(export_pfad, master):
    export = lies_export(export_pfad)
    roh = _lies_katalog_roh(master)
    knoten = tag_katalog.bereinige(roh)
    dokumente, ohne = lies_sammlung(master)
    plan = plane(export, dokumente, tag_katalog.tag_parents(knoten), tag_katalog.synonyme(knoten))
    return export, roh, knoten, dokumente, ohne, plan


def _zeige(export, knoten, dokumente, ohne, plan):
    aktiv = sum(1 for e in export.values() if not e["geloescht"])
    print(f"Export: {len(export)} Dokumente, aktiv {aktiv}, gelöscht {len(export) - aktiv}")
    print(f"Sammlung: {len(dokumente)} PDFs mit ecoDMS-Nummer ("
          + ", ".join(f"{lage} {n}" for lage, n in _zaehle(d["lage"] for d in dokumente)) + f"), ohne Nummer {ohne}")
    nummern = [d["docid"] for d in dokumente]
    print(f"  Nummer doppelt: {len(nummern) - len(set(nummern))}, Nummer nicht im Export: "
          f"{sum(1 for n in set(nummern) if n not in export)}, aktive Export-Dokumente ohne PDF: "
          f"{sum(1 for n, e in export.items() if not e['geloescht'] and n not in set(nummern))}")
    print(f"  in ecoDMS gelöscht, kommt in den Papierkorb: {sum(1 for p in plan if p['geloescht'])}")
    plan = [p for p in plan if not p["geloescht"]]
    print(f"Tags: {sum(1 for p in plan if p['tags'])} Dokumente bekommen ein Tag dazu: "
          + ", ".join(f"{t} {n}" for t, n in _zaehle(p["tag"] for p in plan if p["tags"])))
    fehlend = fehlende_katalog_eintraege(export, knoten)
    print(f"  neu im Katalog unter „{KATALOG_KATEGORIE}“: "
          + (", ".join(t + (f" (Synonym {s})" if s else "") for t, s in fehlend) or "keins"))
    print(f"Status: {sum(1 for p in plan if p['status'])} Dokumente bekommen einen: "
          + ", ".join(f"{s} {n}" for s, n in _zaehle(p["status"] for p in plan if p["status"])))
    anders = sum(1 for p in plan if p["status_ecodms"] and p["status_alt"] and p["status_alt"] != p["status_ecodms"])
    print(f"  schon gesetzt, bleibt: {sum(1 for p in plan if p['status_ecodms'] and p['status_alt'])} (davon anders "
          f"als in ecoDMS: {anders})")
    print("Titel: " + ", ".join(f"{r} {n}" for r, n in _zaehle(p["titel_regel"] for p in plan)))
    for lage in ("unsicher", "Posteingang"):
        teil = [p for p in plan if p["lage"] == lage]
        if teil:
            print(f"  davon {lage}: {len(teil)} Dokumente, Tag {sum(1 for p in teil if p['tags'])}, Status "
                  f"{sum(1 for p in teil if p['status'])}, Titel {sum(1 for p in teil if p['titel'])}")


def _schreibe_bericht(bericht, dokumente, plan):
    titel_alt = {d["rel"]: d["titel"] for d in dokumente}
    with open(bericht, "w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f, delimiter=";")
        w.writerow(["Datei", "ecoDMS-Nr", "Lage", "Papierkorb", "Tags neu", "Status neu", "Titel-Regel", "Titel alt",
                    "Titel neu"])
        for p in plan:
            w.writerow([p["rel"], p["docid"], p["lage"], "ja" if p["geloescht"] else "", ", ".join(p["tags"] or []),
                        p["status"] or "", p["titel_regel"], titel_alt[p["rel"]], p["titel"] or ""])
    print(f"Bericht je Dokument: {len(plan)} Zeilen")


def befehl_probe(export_pfad, master, bericht=None):
    export, _, knoten, dokumente, ohne, plan = _vorbereiten(export_pfad, master)
    _zeige(export, knoten, dokumente, ohne, plan)
    if bericht:
        _schreibe_bericht(bericht, dokumente, plan)
    return 0


def _freier_papierkorb_pfad(papierkorb, pfad):
    """Ziel im Papierkorb, das nichts überschreibt (wie file_operations, FALLSTRICKE #104)."""
    stamm, endung = os.path.splitext(os.path.basename(pfad))
    ziel, n = os.path.join(papierkorb, stamm + endung), 1
    while os.path.exists(ziel):
        n += 1
        ziel = os.path.join(papierkorb, f"{stamm} ({n}){endung}")
    return ziel


def befehl_anwenden(export_pfad, master, ja=False, bericht=None):
    from pdf_handler import PDFHandler
    if not ja:
        befehl_probe(export_pfad, master, bericht)
        print("Nichts geschrieben. Zum Schreiben mit --ja wiederholen (KID vorher schließen).")
        return 0
    if not einzelstart.belege(master):
        print("KID hat diese Sammlung offen - bitte schließen und erneut starten.")
        return 1
    try:
        export, roh, knoten, dokumente, ohne, plan = _vorbereiten(export_pfad, master)
        _zeige(export, knoten, dokumente, ohne, plan)
        if bericht:
            _schreibe_bericht(bericht, dokumente, plan)
        fehlend = fehlende_katalog_eintraege(export, knoten)
        if fehlend:
            pfad = app_paths.tags_path(master)
            os.makedirs(os.path.dirname(pfad), exist_ok=True)
            if os.path.exists(pfad):
                sicher_speichern.sichere_kopie(pfad, pfad + ".bak")
            sicher_speichern.schreibe_json(pfad, katalog_ergaenzt(roh, fehlend), indent=4, ensure_ascii=False)
        print(f"Katalog: {len(fehlend)} Tags ergänzt")
        geschrieben = fehler = papierkorb = geschuetzt = 0
        aenderungen = [p for p in plan if p["geloescht"] or p["tags"] or p["status"] or p["titel"]]
        for nr, p in enumerate(aenderungen, 1):
            quelle = os.path.join(master, p["rel"])
            if p["geloescht"]:
                ziel_ordner = app_paths.trash_dir(master)
                os.makedirs(ziel_ordner, exist_ok=True)
                ziel = _freier_papierkorb_pfad(ziel_ordner, quelle)
                try:
                    sicher_speichern.verschiebe(quelle, ziel)
                    papierkorb_herkunft.merke(master, ziel, quelle)
                    papierkorb += 1
                except OSError:
                    fehler += 1
            else:
                felder = {}
                if p["tags"]:
                    felder["keywords"] = ", ".join(p["tags"])
                if p["status"]:
                    felder["KID_Status"] = p["status"]
                if p["titel"]:
                    felder["title"] = p["titel"]
                if PDFHandler.get_write_protection(quelle) == "verschlüsselt":
                    geschuetzt += 1             # mit Öffnen-Passwort schreibt KID nie hinein (KONZEPT_PDF_ARTEN); eine
                    #                             bloße Rechte-Sperre beschreibt pdf_handler inkrementell (FALLSTRICKE #167)
                elif PDFHandler.write_custom_metadata(quelle, felder, still=True):
                    geschrieben += 1
                else:
                    fehler += 1
            if nr % 200 == 0:
                print(f"  … {nr} von {len(aenderungen)}", flush=True)
        print(f"Geschrieben: {geschrieben} PDFs, in den Papierkorb: {papierkorb}, Fehler: {fehler}")
        if geschuetzt:
            print(f"  geschützt, bleibt unverändert: {geschuetzt}")
        return 1 if fehler else 0
    finally:
        einzelstart.freigeben()


def main(argv):
    optionen = {a.split("=", 1)[0]: a.split("=", 1)[1] for a in argv if a.startswith("--") and "=" in a}
    rest = [a for a in argv if not a.startswith("--")]
    if len(rest) == 3 and rest[0] == "probe":
        return befehl_probe(rest[1], rest[2], optionen.get("--bericht"))
    if len(rest) == 3 and rest[0] == "anwenden":
        return befehl_anwenden(rest[1], rest[2], "--ja" in argv, optionen.get("--bericht"))
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
