"""
Gelesenes im PDF (Etappe 16 Schritt 7a, KONZEPT_NAS_DIENST.md „Entscheidung 29.11.2026“, Frage L1).

Der Dienst auf dem NAS liest Scans vor - Texterkennung, KI-Lesen (`auto_pilot.lies_dokument`), Zweitmeinung
(`auto_pilot.hole_zweitmeinung`) - und legt sie in seinen Ausgang; KID am PC holt sie, entscheidet mit dem aktuellen
Stand der Sammlung und legt ab. Was der PC dafür vom NAS braucht, steht als ein Feld im PDF selbst (`KID_GELESEN` im
subject, geschrieben über `PDFHandler.schreibe_gelesen`) - eine Datei, also ganz oder gar nicht, statt einer
Begleitdatei.

Im Feld steht nur, was die KI kostet: ihre Antwort und die Rangliste der Zweitmeinung. Merkmale, Daten, Wörter und
Ärztin rechnet der PC in Millisekunden selbst aus der Textebene nach (die Texterkennung hat der Dienst schon ins PDF
geschrieben), den Schreibschutz ebenso. Die Zweitmeinung holt der Dienst immer, denn ob sie nötig ist, hängt von
Aliasen und Gedächtnis ab, die nur der PC kennt; `ordner_kennung` sagt dem PC, ob sie mit derselben Ordnerliste geholt
wurde.

Das Feld überlebt kein späteres Speichern: `PDFHandler._merge_kid_metadata` übernimmt es nur, wenn es ausdrücklich
übergeben wird. Ändert also irgendwer das PDF, ist die Lesung von selbst weg und der PC liest notfalls selbst - eine
veraltete Lesung kann es so nicht geben.

Nur Standardbibliothek (tests/test_modulgrenzen.py).
"""
import base64
import binascii
import hashlib
import json

VERSION = 1
FELD = "GELESEN"            # im subject als 'KID_GELESEN:<Text>' (PDFHandler.parse_kid_feld)


def verpacke(ki_antwort, rangliste=None, lesemodell="", entscheidungsmodell="", ordner_kennung=""):
    """
    Feldtext für das PDF. Base64 (URL-Alphabet: Buchstaben, Ziffern, '-', '_', '='), weil das subject '|' als
    Trennzeichen und ':' nach dem Feldnamen nutzt - beides kann in einer KI-Antwort stehen.
    :param ki_antwort: dict aus `ollama_client.suggest_filing` (wie in `gelesen["ki_antwort"]`)
    :param rangliste: [(ordner, p), ...] aus `hole_zweitmeinung` oder None (keine bzw. gescheitert)
    :param ordner_kennung: `ordner_kennung(ordnerliste)` der Liste, mit der die Rangliste geholt wurde
    """
    daten = {"v": VERSION, "ki": ki_antwort, "rang": [[o, p] for o, p in rangliste] if rangliste else None,
             "lese": lesemodell or "", "entscheide": entscheidungsmodell or "", "ordner": ordner_kennung or ""}
    roh = json.dumps(daten, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    return base64.urlsafe_b64encode(roh).decode("ascii")


def entpacke(text):
    """
    Gegenstück zu `verpacke`. :return: {"ki_antwort", "rangliste" ([(ordner, p), ...] oder None), "lesemodell",
    "entscheidungsmodell", "ordner_kennung"} oder None, wenn das Feld fehlt, kaputt ist oder aus einer anderen Version
    stammt - dann liest der PC selbst, wie ohne NAS.
    """
    if not text:
        return None
    try:
        daten = json.loads(base64.urlsafe_b64decode(text.strip().encode("ascii")).decode("utf-8"))
    except (ValueError, UnicodeError, binascii.Error):
        return None
    if not isinstance(daten, dict) or daten.get("v") != VERSION or not isinstance(daten.get("ki"), dict):
        return None
    return {"ki_antwort": daten["ki"], "rangliste": _rangliste(daten.get("rang")),
            "lesemodell": str(daten.get("lese") or ""), "entscheidungsmodell": str(daten.get("entscheide") or ""),
            "ordner_kennung": str(daten.get("ordner") or "")}


def _rangliste(rang):
    """Nur eine Liste aus (Ordner-Text, Zahl) gilt; alles andere wie keine Zweitmeinung."""
    if not isinstance(rang, list) or not rang:
        return None
    ergebnis = []
    for eintrag in rang:
        if (not isinstance(eintrag, list) or len(eintrag) != 2 or not isinstance(eintrag[0], str)
                or isinstance(eintrag[1], bool) or not isinstance(eintrag[1], (int, float))):
            return None
        ergebnis.append((eintrag[0], float(eintrag[1])))
    return ergebnis


def ordner_kennung(ordnerliste):
    """Kurze Kennung einer Ordnerliste (Reihenfolge und Trenner egal) - gleich am NAS und am PC, wenn dieselben Ordner
    da sind. Relative Pfade wie in `auto_pilot.sammle_ordnerliste`."""
    normiert = sorted({o.replace("\\", "/").strip("/").lower() for o in ordnerliste or ()})
    return hashlib.sha256("\n".join(normiert).encode("utf-8")).hexdigest()[:16]
